"""通过真实 FastAPI、SQLite、Vite 和 Chromium 验证个人今日清单。"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from orgflow_studio.task_timeline.smoke import (
    api_request,
    free_port,
    stop,
    wait_for_server,
)

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ID = "ws_nebula"
ACTOR_ID = "mem_lin"


def create_example_projects(api_url: str) -> tuple[str, dict[str, dict[str, str]]]:
    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    today = datetime.now(UTC).date()
    project_titles = [f"个人清单冒烟项目 {stamp}-{index}" for index in (1, 2)]
    task_specs = [
        ("逾期任务", 0, ACTOR_ID, -2),
        ("今天任务", 0, ACTOR_ID, 0),
        ("近期任务", 1, ACTOR_ID, 4),
        ("远期任务", 1, ACTOR_ID, 20),
        ("其他成员任务", 1, "mem_zhou", 1),
    ]
    task_titles = {
        key: f"{label} {stamp}"
        for label, _, _, _ in task_specs
        for key in [label]
    }
    project_ids: list[str] = []
    task_ids: dict[str, str] = {}

    for project_index, project_title in enumerate(project_titles):
        project_specs = [spec for spec in task_specs if spec[1] == project_index]
        passages = [f"{task_titles[label]} 需要按期跟进。" for label, _, _, _ in project_specs]
        meeting = api_request(api_url, f"/workspaces/{WORKSPACE_ID}/meetings", "POST", {
            "title": project_title,
            "meetingDate": today.isoformat(),
            "notes": "\n".join(passages),
            "createdBy": ACTOR_ID,
        })
        project_ids.append(meeting["id"])
        result = api_request(
            api_url,
            f"/workspaces/{WORKSPACE_ID}/meetings/{meeting['id']}/tasks",
            "POST",
            {
                "actorId": ACTOR_ID,
                "tasks": [
                    {
                        "title": task_titles[label],
                        "assigneeId": assignee_id,
                        "dueDate": (today + timedelta(days=offset)).isoformat(),
                        "sourcePassage": passage,
                    }
                    for (label, _, assignee_id, offset), passage in zip(project_specs, passages, strict=True)
                ],
            },
        )
        task_ids.update({task["title"]: task["id"] for task in result["created"]})

    return project_ids[0], {
        "titles": task_titles,
        "ids": task_ids,
        "projects": {"first": project_titles[0], "second": project_titles[1]},
    }


async def run_browser_flow(frontend_url: str, api_url: str, example: dict[str, Any]) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("当前 Python 环境未安装 Playwright。") from exc

    browser_cache = Path(os.environ.get("TMPDIR", ROOT / ".tmp")) / "playwright-browsers"
    browser_path = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", browser_cache)).resolve()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)
    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            raise RuntimeError(
                "未找到 Chromium，请运行 `python -m playwright install chromium`。"
            ) from exc

        page = await browser.new_page()
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        diagnostics: list[str] = []
        page.on("pageerror", lambda error: diagnostics.append(f"pageerror: {error}"))
        page.on("response", lambda response: diagnostics.append(
            f"HTTP {response.status}: {response.request.method} {response.url}"
        ) if response.status >= 400 else None)
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            gateway = page.locator(".gateway-switch select")
            if await gateway.input_value() != "fastapi":
                async with page.expect_response(
                    lambda response: response.url.endswith(f"/workspaces/{WORKSPACE_ID}/snapshot"),
                ) as snapshot_response:
                    await gateway.select_option("fastapi")
                if (await snapshot_response.value).status != 200:
                    raise RuntimeError("切换 FastAPI 网关失败。")

            current_member = page.get_by_label("当前成员")
            await current_member.select_option(ACTOR_ID)
            if await current_member.input_value() != ACTOR_ID:
                raise RuntimeError("未能切换到冒烟任务所属的当前成员。")

            await page.get_by_role("button", name="个人今日清单").click()
            overdue = page.locator(".personal-agenda-overdue")
            today = page.locator(".personal-agenda-today")
            upcoming = page.locator(".personal-agenda-upcoming")
            titles = example["titles"]
            await expect(overdue.locator(".personal-agenda-task")).to_contain_text(titles["逾期任务"])
            await expect(today.locator(".personal-agenda-task")).to_contain_text(titles["今天任务"])
            await expect(
                upcoming.locator(".personal-agenda-task").filter(
                    has_text=titles["近期任务"],
                ),
            ).to_have_count(1)
            await expect(page.locator(".personal-agenda-task")).to_have_count(3)
            await expect(page.get_by_text(titles["远期任务"], exact=True)).to_have_count(0)
            await expect(page.get_by_text(titles["其他成员任务"], exact=True)).to_have_count(0)
            await expect(page.get_by_role("button", name=example["projects"]["second"])).to_have_count(1)

            today_id = example["ids"][titles["今天任务"]]
            async with page.expect_response(
                lambda response: response.request.method == "PATCH"
                and response.url.endswith(f"/workspaces/{WORKSPACE_ID}/tasks/{today_id}"),
            ) as completion_response:
                await page.get_by_role("button", name=f"完成任务：{titles['今天任务']}").click()
            if (await completion_response.value).status != 200:
                raise RuntimeError("从个人清单完成今天任务失败。")
            await expect(today.locator(".personal-agenda-task")).to_have_count(0)

            overdue_id = example["ids"][titles["逾期任务"]]
            new_due_date = (datetime.now(UTC).date() + timedelta(days=3)).isoformat()
            await page.get_by_label(f"为任务“{titles['逾期任务']}”选择新截止日期").fill(new_due_date)
            async with page.expect_response(
                lambda response: response.request.method == "PATCH"
                and response.url.endswith(f"/workspaces/{WORKSPACE_ID}/tasks/{overdue_id}"),
            ) as reschedule_response:
                await overdue.get_by_role("button", name="改期").click()
            if (await reschedule_response.value).status != 200:
                raise RuntimeError("从个人清单改期任务失败。")
            await expect(overdue.locator(".personal-agenda-task")).to_have_count(0)
            await expect(
                upcoming.locator(".personal-agenda-task").filter(
                    has_text=titles["逾期任务"],
                ),
            ).to_have_count(1)

            stored = {
                task["id"]: task
                for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")
            }
            if stored[today_id]["status"] != "completed":
                raise RuntimeError("清单中的完成操作未保存到后端项目任务。")
            if stored[overdue_id]["dueDate"] != new_due_date:
                raise RuntimeError("清单中的改期操作未保存到后端项目任务。")

            await upcoming.locator(".personal-agenda-task").filter(
                has_text=titles["逾期任务"],
            ).get_by_role("button", name=example["projects"]["first"]).click()
            completed_row = page.locator(f"#project-task-{today_id}")
            rescheduled_row = page.locator(f"#project-task-{overdue_id}")
            await expect(completed_row).to_contain_text("状态：已完成")
            await expect(rescheduled_row).to_contain_text(f"截止日期：{new_due_date}")
        except Exception:
            print("Chromium 诊断：", "; ".join(diagnostics) or "无浏览器错误响应", file=sys.stderr)
            raise
        finally:
            await page.close()
            await browser.close()

    print("PASS 真实端到端冒烟：跨两个项目分类任务、排除其他成员与远期任务、完成和改期后项目任务同步。")


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("请先在仓库根目录运行 npm ci", file=sys.stderr)
        return 1

    temp_root = Path(os.environ.get("TMPDIR", ROOT / ".tmp"))
    temp_root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="personal-agenda-", dir=temp_root))
    api_process: subprocess.Popen[bytes] | None = None
    web_process: subprocess.Popen[bytes] | None = None
    try:
        api_port, web_port = free_port(), free_port()
        api_log, web_log = run_dir / "api.log", run_dir / "vite.log"
        api_env = os.environ.copy()
        api_env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
        python_paths = [str(ROOT)]
        if api_env.get("PYTHONPATH"):
            python_paths.append(api_env["PYTHONPATH"])
        api_env["PYTHONPATH"] = os.pathsep.join(python_paths)
        web_env = os.environ.copy()
        web_env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
        with api_log.open("wb") as log_handle:
            api_process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT / "backend", env=api_env, stdout=log_handle, stderr=subprocess.STDOUT,
            )
        api_url = f"http://127.0.0.1:{api_port}"
        wait_for_server(f"{api_url}/api/health", api_process, api_log)
        _, example = create_example_projects(api_url)
        with web_log.open("wb") as log_handle:
            web_process = subprocess.Popen(
                ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                cwd=ROOT, env=web_env, stdout=log_handle, stderr=subprocess.STDOUT,
                start_new_session=(os.name == "posix"),
            )
        frontend_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(frontend_url, web_process, web_log)
        wait_for_server(f"{frontend_url}/api/health", web_process, web_log)
        asyncio.run(run_browser_flow(frontend_url, api_url, example))
        return 0
    except Exception as exc:  # noqa: BLE001 - report real-service smoke failures
        print(f"个人今日清单浏览器冒烟失败：{exc}", file=sys.stderr)
        for name, path in (("FastAPI", run_dir / "api.log"), ("Vite", run_dir / "vite.log")):
            if path.exists():
                print(f"{name} 日志尾部：", file=sys.stderr)
                print("\n".join(path.read_text(errors="replace").splitlines()[-40:]), file=sys.stderr)
        return 1
    finally:
        if web_process is not None and web_process.poll() is None and os.name == "posix":
            try:
                os.killpg(web_process.pid, signal.SIGTERM)
                web_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(web_process.pid, signal.SIGKILL)
                web_process.wait(timeout=5)
        else:
            stop(web_process)
        stop(api_process)
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
