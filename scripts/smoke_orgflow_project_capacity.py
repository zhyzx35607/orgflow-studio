"""通过真实 FastAPI、Vite 和 Chromium 验证项目日历的近期成员工时面板。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import urlopen

if __package__:
    from . import smoke_task_calendar as smoke
else:
    import smoke_task_calendar as smoke


WORKSPACE_PATH = f"/api/workspaces/{smoke.WORKSPACE_ID}"


def ensure(condition: Any, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def get_json(url: str) -> Any:
    with urlopen(url, timeout=20) as response:
        return json.load(response)


def ensure_reference_date(reference_date: date) -> None:
    current_date = datetime.now(UTC).date()
    ensure(
        current_date == reference_date,
        f"工时 smoke 执行期间跨越 UTC 日期：种子日期 {reference_date.isoformat()}，"
        f"当前日期 {current_date.isoformat()}；请重新运行。",
    )


def seed_capacity(api_url: str, run_dir: Path, today: date) -> dict[str, Any]:
    ensure_reference_date(today)
    suffix = run_dir.name
    passage = f"虚构项目近期工时冒烟测试数据，禁止用于真实业务：{suffix}"
    projects: dict[str, dict[str, Any]] = {}
    for key, title in (
        ("alpha", f"虚构近期工时项目甲 {suffix}"),
        ("beta", f"虚构近期工时项目乙 {suffix}"),
    ):
        project = smoke.request_json(
            f"{api_url}{WORKSPACE_PATH}/meetings",
            "POST",
            {
                "title": title,
                "meetingDate": today.isoformat(),
                "notes": passage,
                "createdBy": smoke.ACTOR_ID,
            },
        )
        ensure(project.get("id"), f"虚构项目创建失败：{project!r}")
        projects[key] = project

    entry_specs = [
        {"key": "alpha_lin_today", "project": "alpha", "member": "mem_lin", "offset": 0,
         "minutes": 75, "running": False},
        {"key": "alpha_zhou_2d", "project": "alpha", "member": "mem_zhou", "offset": -2,
         "minutes": 30, "running": False},
        {"key": "alpha_lin_6d", "project": "alpha", "member": "mem_lin", "offset": -6,
         "minutes": 20, "running": False},
        {"key": "alpha_lin_boundary", "project": "alpha", "member": "mem_lin", "offset": -7,
         "minutes": 49, "running": False},
        {"key": "beta_zhou_today", "project": "beta", "member": "mem_zhou", "offset": 0,
         "minutes": 45, "running": False},
        {"key": "beta_lin_3d", "project": "beta", "member": "mem_lin", "offset": -3,
         "minutes": 90, "running": False},
        {"key": "beta_zhou_running", "project": "beta", "member": "mem_zhou", "offset": 0,
         "minutes": 0, "running": True},
    ]
    tasks_by_key: dict[str, dict[str, Any]] = {}
    for project_key, project in projects.items():
        project_specs = [spec for spec in entry_specs if spec["project"] == project_key]
        created = smoke.request_json(
            f"{api_url}{WORKSPACE_PATH}/meetings/{project['id']}/tasks",
            "POST",
            {
                "actorId": smoke.ACTOR_ID,
                "tasks": [
                    {
                        "title": f"虚构近期工时任务 {spec['key']} {suffix}",
                        "assigneeId": spec["member"],
                        "dueDate": today.isoformat(),
                        "sourcePassage": passage,
                    }
                    for spec in project_specs
                ],
            },
        ).get("created", [])
        ensure(len(created) == len(project_specs), f"虚构任务数量不正确：{created!r}")
        for spec, task in zip(project_specs, created):
            expected_title = f"虚构近期工时任务 {spec['key']} {suffix}"
            ensure(task.get("title") == expected_title, f"虚构任务内容不正确：{task!r}")
            tasks_by_key[spec["key"]] = task

    created_entries: dict[str, dict[str, Any]] = {}
    for spec in entry_specs:
        work_date = today + timedelta(days=spec["offset"])
        if spec["running"]:
            entry = smoke.request_json(
                f"{api_url}{WORKSPACE_PATH}/time-entries/start",
                "POST",
                {"actorId": spec["member"], "taskId": tasks_by_key[spec["key"]]["id"]},
            )
        else:
            entry = smoke.request_json(
                f"{api_url}{WORKSPACE_PATH}/time-entries",
                "POST",
                {
                    "actorId": spec["member"],
                    "taskId": tasks_by_key[spec["key"]]["id"],
                    "date": work_date.isoformat(),
                    "durationMinutes": spec["minutes"],
                    "description": f"虚构说明：近期工时核对 {spec['key']} {suffix}",
                },
            )
        expected_status = "running" if spec["running"] else "completed"
        ensure(
            entry.get("status") == expected_status
            and entry.get("projectId") == projects[spec["project"]]["id"]
            and entry.get("taskId") == tasks_by_key[spec["key"]]["id"]
            and entry.get("memberId") == spec["member"]
            and entry.get("date") == work_date.isoformat()
            and entry.get("durationMinutes") == spec["minutes"],
            f"虚构工时创建结果不正确：{entry!r}",
        )
        created_entries[spec["key"]] = entry

    ensure_reference_date(today)
    print("已通过公开 API 准备 2 个虚构项目、7 项任务、6 条已完成工时和 1 条计时中记录。", flush=True)
    return {"projects": projects, "tasks": tasks_by_key, "entries": created_entries}


def read_workspace_entries_from_database(database_path: Path) -> dict[str, dict[str, Any]]:
    with sqlite3.connect(f"{database_path.as_uri()}?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT entry.id, entry.workspace_id, entry.project_id, project.title AS project_name,
                   entry.task_id, task.title AS task_title, entry.member_id, member.name AS member_name,
                   entry.work_date, entry.duration_minutes, entry.description, entry.status
            FROM time_entries AS entry
            JOIN meetings AS project
              ON project.id = entry.project_id AND project.workspace_id = entry.workspace_id
            JOIN (
                SELECT id, workspace_id, meeting_id, title FROM project_tasks
                UNION ALL
                SELECT id, workspace_id, meeting_id, title FROM meeting_actions
            ) AS task
              ON task.id = entry.task_id AND task.workspace_id = entry.workspace_id
                 AND task.meeting_id = entry.project_id
            JOIN members AS member
              ON member.id = entry.member_id AND member.workspace_id = entry.workspace_id
            WHERE entry.workspace_id = ?
            """,
            (smoke.WORKSPACE_ID,),
        ).fetchall()
    return {row["id"]: dict(row) for row in rows}


def fetch_and_validate_source_data(
    api_url: str, database_path: Path, today: date, seeded: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    snapshot = get_json(f"{api_url}{WORKSPACE_PATH}/snapshot")
    members = snapshot.get("members", [])
    workspace_members = [member for member in members if member.get("workspaceId") == smoke.WORKSPACE_ID]
    member_ids = {member["id"] for member in workspace_members}
    ensure({"mem_lin", "mem_zhou"} <= member_ids, f"workspace snapshot 缺少冒烟成员：{member_ids}")

    query = urlencode({"actorId": smoke.ACTOR_ID})
    api_entries = get_json(f"{api_url}{WORKSPACE_PATH}/time-entries?{query}")
    ensure(isinstance(api_entries, list), "工时 API 未返回列表")
    ensure(
        all(entry.get("workspaceId") == smoke.WORKSPACE_ID for entry in api_entries),
        "工时 API 返回了其他工作空间的记录",
    )
    database_entries = read_workspace_entries_from_database(database_path)
    api_by_id = {entry["id"]: entry for entry in api_entries}
    ensure(len(api_by_id) == len(api_entries), "工时 API 返回重复记录编号")
    ensure(
        set(api_by_id) == set(database_entries),
        "workspace 工时 API 与 SQLite 记录编号集合不一致："
        f"API={sorted(api_by_id)} SQLite={sorted(database_entries)}",
    )
    for entry_id, entry in api_by_id.items():
        row = database_entries[entry_id]
        expected = {
            "id": entry.get("id"),
            "workspace_id": entry.get("workspaceId"),
            "project_id": entry.get("projectId"),
            "project_name": entry.get("projectName"),
            "task_id": entry.get("taskId"),
            "task_title": entry.get("taskTitle"),
            "member_id": entry.get("memberId"),
            "member_name": entry.get("memberName"),
            "work_date": entry.get("date"),
            "duration_minutes": entry.get("durationMinutes"),
            "description": entry.get("description"),
            "status": entry.get("status"),
        }
        ensure(row == expected, f"工时 API 与 SQLite 关联字段不一致：{entry_id}: {expected!r} != {row!r}")

    fixture_entries = seeded["entries"]
    by_id = {entry["id"]: entry for entry in api_entries}
    for key, fixture in fixture_entries.items():
        ensure(fixture["id"] in by_id, f"新建工时未出现在 workspace API 中：{key}")
        ensure(
            by_id[fixture["id"]]["projectId"] == fixture["projectId"]
            and by_id[fixture["id"]]["taskId"] == fixture["taskId"]
            and by_id[fixture["id"]]["memberId"] == fixture["memberId"],
            f"新建工时 API 关联不匹配：{key}",
        )

    boundary = fixture_entries["alpha_lin_boundary"]
    ensure(boundary["date"] == (today - timedelta(days=7)).isoformat(), "边界记录未落在今天之前第 7 天")
    ensure(
        not (today - timedelta(days=6)).isoformat() <= boundary["date"] <= today.isoformat(),
        "today - 7 边界记录错误地进入近 7 天窗口",
    )
    recent_entries = [
        entry for entry in api_entries
        if (today - timedelta(days=6)).isoformat() <= entry["date"] <= today.isoformat()
    ]
    fixture_recent = [
        entry for entry in fixture_entries.values()
        if (today - timedelta(days=6)).isoformat() <= entry["date"] <= today.isoformat()
    ]
    ensure(len(fixture_recent) == 6, f"虚构近 7 天记录数量错误：{len(fixture_recent)}")
    ensure(
        sum(entry["durationMinutes"] for entry in fixture_recent if entry["status"] == "completed") == 260,
        "虚构近 7 天已完成工时总量错误",
    )
    print(
        f"已核对 {len(api_entries)} 条 workspace 工时 API/SQLite 联表记录；"
        f"近 7 天 {len(recent_entries)} 条，包含虚构记录 6 条。",
        flush=True,
    )
    return workspace_members, recent_entries


def entry_accessible_name(entry: dict[str, Any]) -> str:
    duration = "计时中" if entry["status"] == "running" else f"{entry['durationMinutes']} 分钟"
    return f"{entry['memberName']}，{entry['date']}，{entry['taskTitle']}，{duration}"


def totals(entries: list[dict[str, Any]]) -> tuple[int, int]:
    return len(entries), sum(
        entry["durationMinutes"] for entry in entries if entry["status"] == "completed"
    )


async def assert_panel(
    panel: Any,
    expected_entries: list[dict[str, Any]],
    all_members: list[dict[str, Any]],
    visible_entries: list[dict[str, Any]] | None = None,
) -> None:
    from playwright.async_api import expect

    record_buttons = panel.locator(".timeline-hours-record")
    expected_visible_entries = expected_entries if visible_entries is None else visible_entries
    expected_names = [entry_accessible_name(entry) for entry in expected_visible_entries]
    await expect(record_buttons).to_have_count(len(expected_names))
    actual_names = await record_buttons.evaluate_all(
        "buttons => buttons.map(button => button.getAttribute('aria-label'))"
    )
    ensure(
        len(actual_names) == len(expected_names) and set(actual_names) == set(expected_names),
        f"近期工时记录列表不匹配：actual={actual_names!r} expected={expected_names!r}",
    )

    all_count, _ = totals(expected_entries)
    all_summary = panel.get_by_role("button", name="查看所有成员的近期工时", exact=True)
    ensure(await all_summary.locator("small").inner_text() == f"{all_count} 条记录",
           "全员近期工时记录数不正确")
    for member in all_members:
        member_entries = [entry for entry in expected_entries if entry["memberId"] == member["id"]]
        count, minutes = totals(member_entries)
        button = panel.get_by_role("button", name=f"查看{member['name']}的近期工时", exact=True)
        expected_text = f"{minutes / 60:.2f} 小时 · {count} 条"
        ensure(
            await button.locator("small").inner_text() == expected_text,
            f"{member['name']}近期工时汇总错误：期望 {expected_text}",
        )


async def run_browser_flow(
    frontend_url: str,
    browser_executable: Path | None,
    today: date,
    workspace_members: list[dict[str, Any]],
    recent_entries: list[dict[str, Any]],
    seeded: dict[str, Any],
) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请在 Python 虚拟环境安装 examples/team_time_off/requirements.txt。") from exc

    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []
    expect.set_options(timeout=30_000)

    async with async_playwright() as playwright:
        executable = smoke.find_browser(playwright, browser_executable)
        print(f"复用现有 Chromium：{executable}")
        browser = await playwright.chromium.launch(
            executable_path=str(executable), headless=True, args=["--no-sandbox"]
        )
        try:
            ensure_reference_date(today)
            context = await browser.new_context(
                timezone_id="UTC", viewport={"width": 1440, "height": 1100}
            )
            context.on(
                "response",
                lambda response: http_errors.append(f"HTTP {response.status}: {response.url}")
                if response.status >= 500 else None,
            )
            page = await context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on(
                "console",
                lambda message: console_errors.append(
                    f"{message.text} ({message.location.get('url', '')})"
                ) if message.type == "error" else None,
            )
            page.set_default_timeout(30_000)
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            await page.locator(".gateway-switch select").select_option("fastapi")
            await page.get_by_role("button", name="项目日历", exact=True).click()
            panel = page.get_by_role("region", name="近期成员工时", exact=True)
            await expect(panel).to_be_visible()
            await assert_panel(panel, recent_entries, workspace_members)

            project_a_id = seeded["projects"]["alpha"]["id"]
            project_a_entries = [entry for entry in recent_entries if entry["projectId"] == project_a_id]
            await page.get_by_label("按项目筛选", exact=True).select_option(project_a_id)
            await assert_panel(panel, project_a_entries, workspace_members)

            await page.get_by_label("按项目筛选", exact=True).select_option("all")
            zhou = next(member for member in workspace_members if member["id"] == "mem_zhou")
            zhou_button = panel.get_by_role(
                "button", name=f"查看{zhou['name']}的近期工时", exact=True
            )
            await zhou_button.click()
            zhou_entries = [entry for entry in recent_entries if entry["memberId"] == zhou["id"]]
            actual_zhou_names = await panel.locator(".timeline-hours-record").evaluate_all(
                "buttons => buttons.map(button => button.getAttribute('aria-label'))"
            )
            ensure(
                len(actual_zhou_names) == len(zhou_entries)
                and set(actual_zhou_names) == {entry_accessible_name(entry) for entry in zhou_entries},
                f"成员筛选后的近期工时记录不匹配：{actual_zhou_names!r}",
            )
            await assert_panel(
                panel, recent_entries, workspace_members, visible_entries=zhou_entries
            )

            detail_entry = next(
                entry for entry in recent_entries
                if entry["id"] == seeded["entries"]["alpha_zhou_2d"]["id"]
            )
            await panel.get_by_role(
                "button", name=entry_accessible_name(detail_entry), exact=True
            ).click()
            detail = panel.get_by_role("article", name="工时记录详情", exact=True)
            await expect(detail).to_be_visible()
            detail_text = await detail.inner_text()
            for expected_text in (
                detail_entry["memberName"], detail_entry["date"],
                f"{detail_entry['durationMinutes']} 分钟", detail_entry["projectName"],
                detail_entry["taskTitle"], detail_entry["description"],
            ):
                ensure(expected_text in detail_text, f"工时详情缺少 {expected_text!r}：{detail_text!r}")
            ensure(
                not await panel.get_by_role("textbox").count(),
                "近期工时详情错误地显示可编辑输入框",
            )
            await panel.get_by_role(
                "button", name="打开关联任务：" + detail_entry["taskTitle"], exact=True
            ).click()
            task_row = page.locator(f"#project-task-{detail_entry['taskId']}")
            await expect(task_row).to_be_visible()
            await expect(
                task_row.get_by_role("link", name=detail_entry["taskTitle"], exact=True)
            ).to_be_visible()
            await expect(page.locator(f"#task-discussion-{detail_entry['taskId']}")).to_be_visible()

            ensure_reference_date(today)
            ensure(not console_errors, f"浏览器 console.error：{console_errors!r}")
            ensure(not page_errors, f"浏览器 pageerror：{page_errors!r}")
            ensure(not http_errors, f"浏览器 HTTP 5xx：{http_errors!r}")
            print("全员汇总、项目筛选、成员筛选、只读详情及关联任务导航均与 API/SQLite 预期一致。")
            print("console.error=0，pageerror=0，HTTP 5xx=0。")
        finally:
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动真实应用并核对近期成员工时面板的 API、SQLite、筛选及详情。"
    )
    parser.add_argument(
        "--browser-executable", type=Path, help="复用现有 Chromium；默认自动查找 Playwright 缓存"
    )
    args = parser.parse_args()
    if not (smoke.ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行近期成员工时 smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orgflow-project-capacity-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = smoke.free_port()
            web_port = smoke.free_port()
            while web_port == api_port:
                web_port = smoke.free_port()
            env = {
                **os.environ,
                "TMPDIR": str(run_dir),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
            }
            env["PYTHONPATH"] = os.pathsep.join(
                filter(None, [str(smoke.ROOT), env.get("PYTHONPATH")])
            )
            database_path = run_dir / "orgflow.sqlite3"
            env["ORGFLOW_DB_PATH"] = str(database_path)
            env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            commands = [
                (
                    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                     "--port", str(api_port)],
                    smoke.ROOT / "backend",
                    f"http://127.0.0.1:{api_port}/api/health",
                    "backend.log",
                ),
                (
                    ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port),
                     "--strictPort"],
                    smoke.ROOT,
                    f"http://127.0.0.1:{web_port}",
                    "vite.log",
                ),
            ]
            for command, cwd, url, log_name in commands:
                log_path = run_dir / log_name
                with log_path.open("wb") as log_handle:
                    process = subprocess.Popen(
                        command,
                        cwd=cwd,
                        env=env,
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                processes.append(process)
                smoke.wait_for_server(url, process, log_path)

            reference_date = datetime.now(UTC).date()
            api_url = f"http://127.0.0.1:{api_port}"
            seeded = seed_capacity(api_url, run_dir, reference_date)
            workspace_members, recent_entries = fetch_and_validate_source_data(
                api_url, database_path, reference_date, seeded
            )
            asyncio.run(
                run_browser_flow(
                    f"http://127.0.0.1:{web_port}", args.browser_executable,
                    reference_date, workspace_members, recent_entries, seeded,
                )
            )
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError) as exc:
            print(f"近期成员工时 smoke 失败：{exc}", file=sys.stderr)
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(
                        f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}",
                        file=sys.stderr,
                    )
            return 1
        finally:
            for process in reversed(processes):
                smoke.stop(process)
    print("近期成员工时 smoke 通过；浏览器、临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
