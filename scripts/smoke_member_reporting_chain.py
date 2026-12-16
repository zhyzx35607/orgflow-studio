"""通过真实 Chromium 验证成员汇报链及异常关系提示。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

from smoke_org_chart_export import MEMBERS as BASE_MEMBERS
from smoke_org_chart_export import (
    SHARED_MEMBER_NAME,
    WORKSPACE_ID,
    free_port,
    stop,
    wait_for_server,
)

ROOT = Path(__file__).resolve().parents[1]
OTHER_WORKSPACE_ID = "ws_org_chart_other"
MEMBERS = [
    *BASE_MEMBERS,
    {
        "id": "smoke_missing_manager",
        "departmentId": "smoke_finance",
        "name": "缺失负责人测试成员",
        "title": "汇报链缺失负责人测试",
        "managerId": "smoke_unknown_manager",
    },
    {
        "id": "smoke_cycle_a",
        "departmentId": "smoke_research",
        "name": "循环关系成员甲",
        "title": "汇报链循环测试甲",
        "managerId": "smoke_cycle_b",
    },
    {
        "id": "smoke_cycle_b",
        "departmentId": "smoke_platform",
        "name": "循环关系成员乙",
        "title": "汇报链循环测试乙",
        "managerId": "smoke_cycle_a",
    },
    {
        "id": "smoke_foreign_manager_report",
        "departmentId": "smoke_finance",
        "name": "跨工作空间负责人测试成员",
        "title": "汇报链跨空间测试",
        "managerId": "smoke_foreign",
    },
]
LOCAL_MEMBER_COUNT = sum(member.get("workspaceId", WORKSPACE_ID) == WORKSPACE_ID for member in MEMBERS)
CHAIN_MEMBER_IDS = ("smoke_director", "smoke_manager", "smoke_engineer")
WORKSPACES = (
    (WORKSPACE_ID, "CHAIN-SMOKE", "临时汇报链验证空间", "验证", "临时成员汇报链"),
    (OTHER_WORKSPACE_ID, "CHAIN-OTHER", "其他验证空间", "验证", "工作空间隔离验证"),
)
DEPARTMENTS = (
    ("smoke_headquarters", WORKSPACE_ID, "临时总部", "HQ", None),
    ("smoke_research", WORKSPACE_ID, "临时研发中心", "RND", "smoke_headquarters"),
    ("smoke_platform", WORKSPACE_ID, "临时平台团队", "PLAT", "smoke_research"),
    ("smoke_finance", WORKSPACE_ID, "临时财务团队", "FIN", "smoke_headquarters"),
    ("smoke_other", OTHER_WORKSPACE_ID, "其他临时团队", "OTHER", None),
)
SCREENSHOT_NAMES = (
    "reporting-chain-engineer.png",
    "reporting-chain-namesake.png",
    "reporting-chain-director.png",
    "reporting-chain-missing-manager.png",
    "reporting-chain-cycle.png",
    "reporting-chain-other-workspace.png",
)


def seed_reporting_fixture(database_path: Path) -> None:
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.executemany(
            "INSERT INTO workspaces (id, code, name, industry, description) VALUES (?, ?, ?, ?, ?)",
            WORKSPACES,
        )
        connection.executemany(
            "INSERT INTO departments (id, workspace_id, name, code, parent_id) VALUES (?, ?, ?, ?, ?)",
            DEPARTMENTS,
        )
        connection.executemany(
            """
            INSERT INTO members (id, workspace_id, department_id, name, title, email, role_ids_json, manager_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (
                    member["id"],
                    member.get("workspaceId", WORKSPACE_ID),
                    member["departmentId"],
                    member["name"],
                    member["title"],
                    f"{member['id']}@example.invalid",
                    "[]",
                    member.get("managerId"),
                )
                for member in MEMBERS
            ),
        )


def build_storage_state(frontend_url: str, run_dir: Path) -> Path:
    """Start the browser in FastAPI mode with the temporary smoke actor selected."""
    state_path = run_dir / "member-reporting-chain-storage.json"
    state_path.write_text(
        json.dumps(
            {
                "cookies": [],
                "origins": [
                    {
                        "origin": frontend_url,
                        "localStorage": [
                            {"name": "orgflow_studio_gateway_mode", "value": "fastapi"},
                            {"name": "orgflow_studio_active_actor", "value": "smoke_director"},
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return state_path


async def verify_snapshot(response: Any, workspace_id: str) -> None:
    if not response.ok:
        raise RuntimeError(f"工作区 {workspace_id!r} 的快照请求返回 HTTP {response.status}。")
    snapshot = await response.json()
    expected = {
        member["id"]: member.get("managerId")
        for member in MEMBERS
        if member.get("workspaceId", WORKSPACE_ID) == workspace_id
    }
    expected_foreign_manager_ids = sorted({
        member["managerId"]
        for member in MEMBERS
        if member.get("workspaceId", WORKSPACE_ID) == workspace_id
        and member.get("managerId")
        and any(
            other_member["id"] == member["managerId"]
            and other_member.get("workspaceId", WORKSPACE_ID) != workspace_id
            for other_member in MEMBERS
        )
    })
    members = snapshot["members"]
    actual = {member["id"]: member["managerId"] for member in members}
    if (
        snapshot["workspace"]["id"] != workspace_id
        or actual != expected
        or len(members) != len(expected)
        or any(member["workspaceId"] != workspace_id for member in members)
        or snapshot.get("foreignManagerIds") != expected_foreign_manager_ids
    ):
        raise RuntimeError(
            f"工作区 {workspace_id!r} 应返回成员及关系 {expected!r}，并仅提供外部经理 ID "
            f"{expected_foreign_manager_ids!r}；实际成员为 {actual!r}，外部经理 ID 为 "
            f"{snapshot.get('foreignManagerIds')!r}。"
        )


async def select_profile_by_role(page: Any, role: str, name: str) -> None:
    results = page.get_by_role("list", name="目录成员结果")
    row = (
        results.get_by_role("listitem")
        .filter(has=page.get_by_text(role, exact=True))
        .filter(has=page.get_by_text(name, exact=True))
    )
    await row.get_by_role("button").click()
    await page.locator(".directory-profile-panel").get_by_role("heading", name=name, exact=True).wait_for()


async def verify_lineage(page: Any, expected_ids: tuple[str, ...], selected_id: str) -> Any:
    lineage = page.get_by_role("region", name="成员汇报链", exact=True).locator(".directory-chart-lineage")
    await lineage.wait_for(state="visible")
    nodes = lineage.locator("[data-reporting-chain-member-id]")
    actual_ids = tuple(await nodes.evaluate_all("(nodes) => nodes.map((node) => node.dataset.reportingChainMemberId)"))
    if actual_ids != expected_ids:
        raise RuntimeError(f"汇报链应为 {expected_ids!r}，实际为 {actual_ids!r}。")
    for index, member_id in enumerate(expected_ids):
        node = nodes.nth(index)
        classes = (await node.get_attribute("class")) or ""
        if "is-reporting-chain" not in classes.split():
            raise RuntimeError(f"汇报链成员 {member_id!r} 没有高亮标记。")
        current = await node.get_attribute("aria-current")
        if (current == "true") != (member_id == selected_id):
            raise RuntimeError(f"汇报链成员 {member_id!r} 的当前成员标记不正确。")
    return lineage


async def capture_chart(page: Any, path: Path) -> None:
    await page.locator(".directory-chart-panel").screenshot(path=str(path))


async def verify_warning(
    page: Any,
    role: str,
    name: str,
    message: str,
    expected_ids: tuple[str, ...],
    screenshot_path: Path,
) -> None:
    await select_profile_by_role(page, role, name)
    lineage = await verify_lineage(page, expected_ids, expected_ids[-1])
    if await lineage.get_by_text("组织顶层", exact=True).count():
        raise RuntimeError(f"成员 {name!r} 的异常汇报链显示了组织顶层标记。")
    warning = page.locator(".directory-chart-warning[role='alert']")
    await warning.wait_for(state="visible")
    actual = (await warning.inner_text()).strip()
    if message not in actual:
        raise RuntimeError(f"成员 {name!r} 的汇报关系提示应包含 {message!r}，实际为 {actual!r}。")
    await capture_chart(page, screenshot_path)
    print(actual)


async def run_browser_flow(
    frontend_url: str,
    run_dir: Path,
    artifacts_dir: Path,
    browser_executable: Path | None,
) -> None:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请在 Python 环境中安装 examples/team_time_off/requirements.txt。") from exc

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    state_path = build_storage_state(frontend_url, run_dir)
    browser_cache = Path(os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright")))
    errors: list[str] = []

    def watch_page(watched: Any) -> None:
        watched.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
        watched.on(
            "console",
            lambda message: errors.append(f"console.error: {message.text} ({message.location.get('url', '')})")
            if message.type == "error"
            else None,
        )

    async with async_playwright() as playwright:
        api_context = await playwright.request.new_context()
        try:
            for workspace_id in (WORKSPACE_ID, OTHER_WORKSPACE_ID):
                response = await api_context.get(f"{frontend_url}/api/workspaces/{workspace_id}/snapshot")
                await verify_snapshot(response, workspace_id)
        finally:
            await api_context.dispose()

        executable = browser_executable or Path(playwright.chromium.executable_path)
        if not executable.is_file() and browser_executable is None:
            candidates = sorted(browser_cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates += sorted(
                browser_cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"),
                reverse=True,
            )
            if candidates:
                executable = candidates[0]
        if not executable.is_file():
            raise RuntimeError(f"找不到已安装的 Chromium；请复用 {browser_cache}，或通过 --browser-executable 指定浏览器。")
        browser = await playwright.chromium.launch(executable_path=str(executable), headless=True, args=["--no-sandbox"])
        context = await browser.new_context(storage_state=str(state_path), viewport={"width": 1440, "height": 1100})
        context.on("page", watch_page)
        context.on(
            "response",
            lambda response: errors.append(f"HTTP {response.status}: {response.url}") if response.status >= 500 else None,
        )
        page = None
        try:
            page = await context.new_page()
            page.set_default_timeout(30_000)
            await page.goto(f"{frontend_url}/#directory/{WORKSPACE_ID}", wait_until="networkidle")
            results = page.get_by_role("list", name="目录成员结果")
            await expect(results.get_by_role("listitem")).to_have_count(LOCAL_MEMBER_COUNT)
            await expect(results.get_by_text(SHARED_MEMBER_NAME, exact=True)).to_have_count(2)

            search = page.get_by_role("textbox", name="搜索成员")
            await search.fill("不存在的汇报链成员")
            await expect(results.get_by_role("listitem")).to_have_count(0)
            await expect(page.locator(".directory-empty-results")).to_be_visible()
            print("无结果搜索：成员列表为空，并显示空结果状态。")
            await search.fill("")
            await expect(results.get_by_role("listitem")).to_have_count(LOCAL_MEMBER_COUNT)

            await select_profile_by_role(page, "SVG验证工程师", SHARED_MEMBER_NAME)
            await verify_lineage(page, CHAIN_MEMBER_IDS, "smoke_engineer")
            await capture_chart(page, artifacts_dir / SCREENSHOT_NAMES[0])
            print("三层汇报链已按总监、经理、工程师顺序显示，链路成员已高亮。")

            await select_profile_by_role(page, "财务助理", SHARED_MEMBER_NAME)
            await verify_lineage(page, ("smoke_director", "smoke_namesake"), "smoke_namesake")
            await capture_chart(page, artifacts_dir / SCREENSHOT_NAMES[1])
            print("同名成员按独立成员 ID 显示各自汇报链。")

            await select_profile_by_role(page, "SVG验证 <总监>", "临时总监 & 甲")
            director_lineage = await verify_lineage(page, ("smoke_director",), "smoke_director")
            await expect(director_lineage.get_by_text("组织顶层", exact=True)).to_be_visible()
            await capture_chart(page, artifacts_dir / SCREENSHOT_NAMES[2])
            print("顶层成员显示组织顶层状态。")

            await verify_warning(
                page,
                "汇报链缺失负责人测试",
                "缺失负责人测试成员",
                "找不到直属经理",
                ("smoke_missing_manager",),
                artifacts_dir / SCREENSHOT_NAMES[3],
            )
            await verify_warning(
                page,
                "汇报链循环测试甲",
                "循环关系成员甲",
                "检测到循环关系",
                ("smoke_cycle_b", "smoke_cycle_a"),
                artifacts_dir / SCREENSHOT_NAMES[4],
            )
            await verify_warning(
                page,
                "汇报链跨空间测试",
                "跨工作空间负责人测试成员",
                "属于其他工作区",
                ("smoke_foreign_manager_report",),
                artifacts_dir / SCREENSHOT_NAMES[5],
            )
            if errors:
                raise RuntimeError("浏览器出现错误：\n" + "\n".join(errors))
        except (PlaywrightError, RuntimeError, OSError, TimeoutError, AssertionError) as exc:
            diagnostics = [str(exc)]
            if page is not None:
                diagnostics.append(f"页面 URL：{page.url}")
                try:
                    diagnostics.append(f"页面内容：{(await page.locator('body').inner_text(timeout=5_000))[:4_000]}")
                except PlaywrightError as diagnostic_error:
                    diagnostics.append(f"无法读取页面内容：{diagnostic_error}")
            if errors:
                diagnostics.append("浏览器错误：\n" + "\n".join(errors))
            raise RuntimeError("\n".join(diagnostics)) from exc
        finally:
            await context.close()
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="启动真实应用和 Chromium，验证临时成员的汇报链、成员高亮及异常提示。")
    parser.add_argument("--browser-executable", type=Path, help="复用现有 Chromium 可执行文件；默认使用 Playwright 缓存中的浏览器")
    parser.add_argument(
        "--artifacts-dir",
        type=Path,
        default=Path(os.environ.get("ORGFLOW_REPORTING_CHAIN_ARTIFACTS_DIR", ROOT / ".tmp/member-reporting-chain-smoke")),
        help="保存汇报链与异常关系的浏览器截图，默认保存在 .tmp/member-reporting-chain-smoke",
    )
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行成员汇报链 smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="member-reporting-chain-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = free_port()
            web_port = free_port()
            while web_port == api_port:
                web_port = free_port()
            env = {
                **os.environ,
                "TMPDIR": str(run_dir),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
            }
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")]))
            env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
            env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            commands = [
                (
                    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                    ROOT / "backend",
                    f"http://127.0.0.1:{api_port}/api/health",
                    "backend.log",
                ),
                (
                    ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                    ROOT,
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
                wait_for_server(url, process, log_path)
            seed_reporting_fixture(Path(env["ORGFLOW_DB_PATH"]))
            asyncio.run(
                run_browser_flow(
                    f"http://127.0.0.1:{web_port}",
                    run_dir,
                    args.artifacts_dir.resolve(),
                    args.browser_executable,
                )
            )
            print(f"成员汇报链 smoke 通过；截图保存在 {args.artifacts_dir.resolve()}。")
            return 0
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError) as exc:
            print(f"成员汇报链 smoke 失败：{exc}", file=sys.stderr)
            return 1
        finally:
            for process in reversed(processes):
                stop(process)


if __name__ == "__main__":
    raise SystemExit(main())
