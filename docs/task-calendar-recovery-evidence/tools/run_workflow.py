"""逐字执行工作流的本地 shell 步骤；GitHub 托管动作不伪装成本地执行。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import yaml


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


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
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("输出目录必须为空，避免覆盖既有日志。")
    runner_temp = output / "runner-temp"
    runner_temp.mkdir()
    workflow_path = repo / ".github/workflows/ci.yml"
    workflow = yaml.safe_load(workflow_path.read_text())
    selected_jobs = args.job or list(workflow["jobs"])
    if set(selected_jobs) - workflow["jobs"].keys():
        parser.error("未知工作流 job。")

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
        "scope": "shell steps only; hosted actions and conditional Pages retry are not run locally",
        "isolateFixedPort": args.isolate_fixed_port,
    }
    for tool, command in {
        "node": ["node", "--version"], "npm": ["npm", "--version"],
        "python": ["python", "--version"],
    }.items():
        result["versions"][tool] = subprocess.check_output(command, text=True).strip()
    with (output / "complete.log.txt").open("w") as complete:
        def emit(text: str) -> None:
            print(text, end="", flush=True)
            complete.write(text)
            complete.flush()

        emit(json.dumps({key: value for key, value in result.items() if key != "steps"}, ensure_ascii=False, indent=2) + "\n")
        for job_id in selected_jobs:
            job = workflow["jobs"][job_id]
            env = {**os.environ, "RUNNER_TEMP": str(runner_temp), "GITHUB_WORKSPACE": str(repo)}
            env.update(environment(job.get("env", {})))
            job_failed = False
            for index, step in enumerate(job["steps"], 1):
                label = step.get("name", step.get("run", step.get("uses", ""))).splitlines()[0]
                record = {"job": job_id, "step": index, "name": label}
                result["steps"].append(record)
                if "run" not in step:
                    record.update(status="hosted-action-not-run", uses=step["uses"])
                    continue
                if step.get("if"):
                    record.update(status="conditional-not-applicable", condition=step["if"])
                    continue
                if job_failed:
                    record["status"] = "skipped-after-failure"
                    continue
                command = step["run"]
                step_env = {**env, **environment(step.get("env", {}))}
                record.update(command=command, env=environment(step.get("env", {})), startedAt=timestamp())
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
