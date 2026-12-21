"""复用现有 Chromium，逐字执行工作流验证命令并记录本地准备差异。"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import yaml

BROWSER_INSTALL_COMMAND = "python -m playwright install --with-deps chromium"


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


def existing_chromium(browser_cache: Path) -> Path:
    for pattern in (
        "chromium-*/chrome-linux*/chrome",
        "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell",
    ):
        for executable in sorted(browser_cache.glob(pattern), reverse=True):
            if executable.is_file() and os.access(executable, os.X_OK):
                with executable.open("rb") as binary:
                    if binary.read(4) == b"\x7fELF":
                        return executable.resolve()
    raise ValueError(f"缓存中没有可执行的 Linux Chromium：{browser_cache}。本工具不会安装浏览器。")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--job", action="append")
    parser.add_argument(
        "--isolate-fixed-port", action="store_true",
        help="仅将固定 8000 端口的重启冒烟放入独立 Linux 网络命名空间，需 unshare/ip 权限。",
    )
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output_dir.resolve()
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    if not output.is_relative_to(temp_root):
        parser.error(f"输出目录需位于当前 TMPDIR 内：{temp_root}")
    workflow_path = repo / ".github/workflows/ci.yml"
    workflow = yaml.safe_load(workflow_path.read_text())
    selected_jobs = args.job or list(workflow["jobs"])
    if set(selected_jobs) - workflow["jobs"].keys():
        parser.error("未知工作流 job。")
    browser_cache = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache/ms-playwright"
    ).expanduser().resolve()
    browser_executable = None
    if any(
        step.get("run", "").strip() == BROWSER_INSTALL_COMMAND
        for job_id in selected_jobs for step in workflow["jobs"][job_id]["steps"]
    ):
        try:
            browser_executable = existing_chromium(browser_cache)
        except ValueError as exc:
            parser.error(str(exc))
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("输出目录必须为空，避免覆盖既有日志。")
    runner_temp = output / "runner-temp"
    runner_temp.mkdir()
    cache_root = output / "cache"
    local_environment = {
        "TMPDIR": str(temp_root),
        "PLAYWRIGHT_BROWSERS_PATH": str(browser_cache),
        "npm_config_cache": str(cache_root / "npm"),
        "NPM_CONFIG_CACHE": str(cache_root / "npm"),
        "PIP_CACHE_DIR": str(cache_root / "pip"),
        "XDG_CACHE_HOME": str(cache_root / "xdg"),
        "RUFF_CACHE_DIR": str(cache_root / "ruff"),
        "PYTHONPYCACHEPREFIX": str(cache_root / "python"),
        "NODE_COMPILE_CACHE": str(cache_root / "node"),
        "UV_CACHE_DIR": str(cache_root / "uv"),
        "PYTEST_ADDOPTS": (
            os.environ.get("PYTEST_ADDOPTS", "")
            + " -o cache_dir=" + shlex.quote(str(cache_root / "pytest"))
        ).strip(),
    }

    def git(*arguments: str) -> str:
        return subprocess.check_output(["git", "-C", str(repo), *arguments], text=True).strip()

    def environment(values: dict[str, str]) -> dict[str, str]:
        translated = {}
        for key, value in values.items():
            value = str(value).replace("${{ github.workspace }}", str(repo))
            value = value.replace("${{ runner.temp }}", str(runner_temp))
            if "${{" in value:
                raise ValueError(f"无法在本地展开的环境表达式：{key}")
            translated[key] = value
        return translated

    result = {
        "startedAt": timestamp(),
        "head": git("rev-parse", "HEAD"),
        "statusBefore": git("status", "--porcelain"),
        "workflowBlob": git("hash-object", ".github/workflows/ci.yml"),
        "versions": {},
        "steps": [],
        "scope": "validation run commands unchanged. Chromium installation replaced by existing-browser preflight. Hosted actions and conditional Pages retry are outside local execution.",
        "isolateFixedPort": args.isolate_fixed_port,
        "localEnvironment": local_environment,
        "preparationDifferences": [
            "Workflow TMPDIR and PLAYWRIGHT_BROWSERS_PATH are replaced by the caller's existing locations.",
            "Chromium preparation reuses an executable cached ELF binary before running any selected job that installs Chromium in CI.",
            "npm, pip, XDG, Ruff, Python, Node, uv and pytest caches are directed into this output directory. Original Vite cache locations remain controlled by the unchanged application and smoke configuration.",
            "The original run command strings are retained. Local shell invocation uses bash --noprofile --norc -e -o pipefail.",
        ],
    }
    for tool, command in {
        "node": ["node", "--version"], "npm": ["npm", "--version"],
        "python": ["python", "--version"],
    }.items():
        result["versions"][tool] = subprocess.check_output(
            command, env={**os.environ, **local_environment}, text=True,
        ).strip()
    with (output / "complete.log.txt").open("w") as complete:
        def emit(text: str) -> None:
            print(text, end="", flush=True)
            complete.write(text)
            complete.flush()

        emit(json.dumps({key: value for key, value in result.items() if key != "steps"}, ensure_ascii=False, indent=2) + "\n")
        for job_id in selected_jobs:
            job = workflow["jobs"][job_id]
            env = {**os.environ, "RUNNER_TEMP": str(runner_temp), "GITHUB_WORKSPACE": str(repo)}
            workflow_job_env = environment(job.get("env", {}))
            env.update(workflow_job_env)
            env.update(local_environment)
            job_failed = False
            for index, step in enumerate(job["steps"], 1):
                label = step.get("name", step.get("run", step.get("uses", ""))).splitlines()[0]
                record = {"job": job_id, "step": index, "name": label}
                result["steps"].append(record)
                if "run" not in step:
                    record.update(status="hosted-action-not-run", uses=step["uses"])
                    continue
                command = step["run"]
                workflow_step_env = environment(step.get("env", {}))
                workflow_env = {**workflow_job_env, **workflow_step_env}
                step_env = {**env, **workflow_step_env, **local_environment}
                record.update(
                    command=command, env=workflow_step_env, workflowEnv=workflow_env,
                    effectiveEnv={key: step_env[key] for key in workflow_env.keys() | local_environment.keys()},
                )
                if step.get("if"):
                    record.update(status="conditional-not-applicable", condition=step["if"])
                    continue
                if job_failed:
                    record["status"] = "skipped-after-failure"
                    continue
                if command.strip() == BROWSER_INSTALL_COMMAND:
                    record.update(
                        status="preparation-reused", executed=False,
                        preparation="existing-browser-reused", browserExecutable=str(browser_executable),
                    )
                    emit(f"\n=== {job_id}/{index}: {label} ===\npreparation=existing-browser-reused\nChromium installation command not executed: {command.strip()}\nCached executable: {browser_executable}\n")
                    continue
                record.update(startedAt=timestamp(), executed=True)
                invocation = ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", command]
                if args.isolate_fixed_port and label == "Run Meeting Actions route smoke across restart":
                    invocation = [
                        "unshare", "--net", "--", "bash", "-e", "-c",
                        'ip link set lo up; exec "$@"', "--", *invocation,
                    ]
                    record["networkNamespace"] = "private-loopback-only"
                log_name = f"{job_id}-{index:02d}.log.txt"
                record["log"] = log_name
                emit(f"\n=== {job_id}/{index}: {label} [{record['startedAt']}] ===\n$ {command}\n")
                with (output / log_name).open("w") as log:
                    process = subprocess.Popen(
                        invocation,
                        cwd=repo, env=step_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True,
                    )
                    for line in process.stdout:
                        log.write(line)
                        emit(line)
                    returncode = process.wait()
                record.update(exitCode=returncode, endedAt=timestamp(), status="passed" if returncode == 0 else "failed")
                emit(f"=== exit={returncode} [{record['endedAt']}] ===\n")
                job_failed = returncode != 0
        result.update(endedAt=timestamp(), statusAfter=git("status", "--porcelain"))
        result["passed"] = not any(step["status"] == "failed" for step in result["steps"])
        emit(f"\nLOCAL_SHELL_STEPS_PASSED={result['passed']}\n")
    (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
