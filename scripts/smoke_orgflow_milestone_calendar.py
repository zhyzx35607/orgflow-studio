"""通过真实 FastAPI、Vite 和 Chromium 验证近期里程碑与到期任务。"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

if __package__:
    from . import smoke_task_calendar as smoke
else:
    import smoke_task_calendar as smoke


def seed_projects(api_url: str, today: date) -> dict[str, Any]:
    projects = {}
    tasks = {}
    for key, title, offset, specifications in (
        ("alpha", "蓝杉平台交付（虚构）", 3, [
            ("today", "接口联调（虚构）", 0, smoke.ACTOR_ID),
            ("boundary", "验收文档（虚构）", 6, "mem_zhou"),
            ("next_week", "发布演练（虚构）", 7, smoke.ACTOR_ID),
        ]),
        ("beta", "青禾应用交付（虚构）", 12, [
            ("month_end", "月底回归（虚构）", 29, smoke.ACTOR_ID),
        ]),
    ):
        project = smoke.request_json(
            f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings", "POST",
            {"title": title, "meetingDate": (today + timedelta(days=offset)).isoformat(),
             "notes": "本地合成项目：虚构项目交付事项，仅用于近期交付冒烟。",
             "createdBy": smoke.ACTOR_ID},
        )
        result = smoke.request_json(
            f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings/{project['id']}/tasks",
            "POST",
            {"actorId": smoke.ACTOR_ID, "tasks": [
                {"title": task_title, "assigneeId": assignee,
                 "dueDate": (today + timedelta(days=days)).isoformat(),
                 "sourcePassage": "虚构项目交付事项"}
                for _, task_title, days, assignee in specifications
            ]},
        )
        created = result["created"]
        if len(created) != len(specifications):
            raise RuntimeError(f"合成任务数量错误：{result}")
        projects[key] = project
        tasks.update({spec[0]: task for spec, task in zip(specifications, created)})
    smoke.request_json(
        f"{api_url}{smoke.TASKS_PATH}/{tasks['boundary']['id']}", "PATCH",
        {"actorId": smoke.ACTOR_ID, "status": "completed"},
    )
    print("已通过真实 API 创建 2 个虚构项目和 4 条任务，覆盖今天、7 天边界及 30 天边界。")
    return {"projects": projects, "tasks": tasks}


async def run_browser_flow(
    frontend_url: str, api_url: str, browser_executable: Path | None,
    today: date, seeded: dict[str, Any],
) -> None:
    from playwright.async_api import async_playwright, expect

    errors: dict[str, list[str]] = {"console.error": [], "pageerror": [], "HTTP 5xx": []}
    projects, tasks = seeded["projects"], seeded["tasks"]
    expect.set_options(timeout=30_000)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path=str(smoke.find_browser(playwright, browser_executable)),
            headless=True, args=["--no-sandbox"],
        )
        try:
            context = await browser.new_context(
                timezone_id="UTC", viewport={"width": 1440, "height": 1100},
            )
            context.on("response", lambda response: errors["HTTP 5xx"].append(
                f"{response.status} {response.url}") if response.status >= 500 else None)
            page = await context.new_page()
            page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
            page.on("console", lambda message: errors["console.error"].append(message.text)
                    if message.type == "error" else None)
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            await page.locator(".gateway-switch select").select_option("fastapi")
            await page.get_by_role("button", name="项目日历", exact=True).click()
            panel = page.get_by_role("region", name="近期里程碑与到期任务", exact=True)
            milestones = panel.get_by_role("region", name="近期项目里程碑", exact=True)
            due_tasks = panel.get_by_role("region", name="近期到期任务", exact=True)
            project_filter = page.get_by_label("按项目筛选", exact=True)
            await expect(project_filter.get_by_role(
                "option", name=projects["alpha"]["title"], exact=True,
            )).to_have_count(1)
            await project_filter.select_option(projects["alpha"]["id"])
            alpha = milestones.get_by_role(
                "article", name=f"里程碑：{projects['alpha']['title']}", exact=True,
            )
            await expect(alpha).to_contain_text(projects["alpha"]["meetingDate"])
            await expect(alpha).to_contain_text("已完成 1 / 3 项")
            await expect(alpha.get_by_role("button", name=re.compile("^查看关联任务："))).to_have_count(3)
            await expect(panel).to_contain_text(
                f"{today.isoformat()} 至 {(today + timedelta(days=6)).isoformat()}",
            )
            await expect(due_tasks.get_by_role("button")).to_have_count(2)
            for key, status in (("today", "进行中"), ("boundary", "已完成")):
                row = due_tasks.get_by_role(
                    "button", name=f"查看到期任务：{tasks[key]['title']}", exact=True,
                ).locator("..")
                await expect(row).to_contain_text(tasks[key]["dueDate"])
                await expect(row).to_contain_text(status)
            await expect(due_tasks.get_by_role(
                "button", name=f"查看到期任务：{tasks['next_week']['title']}", exact=True,
            )).to_have_count(0)
            await page.get_by_label("按负责人筛选", exact=True).select_option("mem_zhou")
            await expect(due_tasks.get_by_role("button")).to_have_count(1)
            await expect(alpha).to_contain_text("已完成 1 / 3 项")
            await page.get_by_label("按负责人筛选", exact=True).select_option("all")

            await panel.get_by_role("button", name="近 30 天", exact=True).click()
            await expect(panel).to_contain_text(
                f"{today.isoformat()} 至 {(today + timedelta(days=29)).isoformat()}",
            )
            await expect(due_tasks.get_by_role("button")).to_have_count(3)
            await project_filter.select_option(projects["beta"]["id"])
            await expect(milestones.get_by_role("article")).to_have_count(1)
            await expect(milestones).to_contain_text(projects["beta"]["title"])
            await expect(due_tasks.get_by_role("button")).to_have_count(1)
            await expect(due_tasks).to_contain_text(tasks["month_end"]["dueDate"])
            await project_filter.select_option(projects["alpha"]["id"])
            single_day = tasks["next_week"]["dueDate"]
            await page.get_by_label("筛选开始日期", exact=True).fill(single_day)
            await page.get_by_label("筛选结束日期", exact=True).fill(single_day)
            await expect(milestones).to_contain_text("所选范围内暂无项目里程碑。")
            await expect(due_tasks.get_by_role("button")).to_have_count(1)
            await expect(due_tasks).to_contain_text(tasks["next_week"]["title"])
            await page.get_by_label("筛选开始日期", exact=True).fill(
                (today + timedelta(days=8)).isoformat(),
            )
            await expect(panel).to_contain_text("请调整起止日期后查看近期交付。")

            await panel.get_by_role("button", name="近 30 天", exact=True).click()
            await page.get_by_label("按状态筛选", exact=True).select_option("completed")
            await expect(due_tasks.get_by_role("button")).to_have_count(1)
            await expect(alpha).to_contain_text("已完成 1 / 3 项")
            smoke.request_json(
                f"{api_url}{smoke.TASKS_PATH}/{tasks['next_week']['id']}", "PATCH",
                {"actorId": smoke.ACTOR_ID, "status": "completed"},
            )
            await page.get_by_role("button", name="刷新", exact=True).click()
            await expect(alpha).to_contain_text("已完成 2 / 3 项")
            await expect(due_tasks.get_by_role("button")).to_have_count(2)
            await due_tasks.get_by_role(
                "button", name=f"查看到期任务：{tasks['boundary']['title']}", exact=True,
            ).click()
            await expect(page.locator(f"#project-task-{tasks['boundary']['id']}")).to_be_visible()
            await expect(page.locator(f"#task-discussion-{tasks['boundary']['id']}")).to_be_visible()
            await page.get_by_role("button", name="项目日历", exact=True).click()
            await panel.get_by_role("button", name="近 30 天", exact=True).click()
            await project_filter.select_option(projects["beta"]["id"])
            await milestones.get_by_role(
                "button", name=f"打开里程碑项目：{projects['beta']['title']}", exact=True,
            ).click()
            await expect(page.get_by_label("纪要标题", exact=True)).to_have_value(projects["beta"]["title"])
            smoke.ensure_reference_date(today)
            if any(errors.values()):
                raise RuntimeError(f"浏览器错误：{errors}")
            print("7/30 天、项目/负责人/状态筛选、自定义日期、完成率刷新及原项目/任务导航全部通过。")
            print("console.error=0，pageerror=0，HTTP 5xx=0。")
        finally:
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-executable", type=Path, help="复用现有 Chromium 可执行文件")
    args = parser.parse_args()
    temporary_root = Path(os.environ.get("TMPDIR", smoke.ROOT / ".tmp"))
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orgflow-milestones-", dir=temporary_root) as directory:
        run_dir = Path(directory)
        processes = []
        try:
            api_port, web_port = smoke.free_port(), smoke.free_port()
            while api_port == web_port:
                web_port = smoke.free_port()
            api_url, frontend_url = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"
            env = {
                **os.environ, "TMPDIR": str(run_dir), "PYTHONDONTWRITEBYTECODE": "1",
                "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
                "ORGFLOW_DB_PATH": str(run_dir / "orgflow.sqlite3"),
                "ORGFLOW_API_TARGET": api_url,
                "PYTHONPATH": os.pathsep.join(filter(None, [str(smoke.ROOT), os.environ.get("PYTHONPATH")])),
            }
            for command, cwd, url, log_name in (
                ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                  "--port", str(api_port)], smoke.ROOT / "backend", f"{api_url}/api/health", "backend.log"),
                (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port),
                  "--strictPort"], smoke.ROOT, frontend_url, "vite.log"),
            ):
                log_path = run_dir / log_name
                with log_path.open("wb") as log_handle:
                    process = subprocess.Popen(
                        command, cwd=cwd, env=env, stdout=log_handle,
                        stderr=subprocess.STDOUT, start_new_session=True,
                    )
                processes.append(process)
                smoke.wait_for_server(url, process, log_path)
            today = datetime.now(UTC).date()
            seeded = seed_projects(api_url, today)
            asyncio.run(run_browser_flow(frontend_url, api_url, args.browser_executable, today, seeded))
        finally:
            for process in reversed(processes):
                smoke.stop(process)
    print("近期里程碑与到期任务 smoke 通过；浏览器、临时数据库和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
