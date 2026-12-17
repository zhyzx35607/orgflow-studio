"""用真实 FastAPI、Vite 和 Chromium 验证任务评论与附件流程。"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import signal
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from orgflow_studio.task_timeline.smoke import (
    ROOT,
    api_request,
    free_port,
    stop,
    wait_for_server,
)


def chromium_executable(playwright: Any, browser_path: Path) -> Path:
    executable = Path(playwright.chromium.executable_path)
    if executable.is_file():
        return executable
    candidates = sorted(
        [
            *browser_path.glob("chromium-*/chrome-linux*/chrome"),
            *browser_path.glob("chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"),
            *browser_path.glob("chromium-*/chrome-win*/chrome.exe"),
            *browser_path.glob(
                "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"
            ),
        ],
        reverse=True,
    )
    return candidates[0] if candidates else executable


def plus_days(value: str, days: int) -> str:
    return (date.fromisoformat(value) + timedelta(days=days)).isoformat()


async def run_browser_flow(
    frontend_url: str,
    project_id: str,
    task_id: str,
    project_title: str,
    task_title: str,
    latest_comment_at: str,
    first_file_name: str,
    first_file_content: bytes,
    second_file_name: str,
    second_file_content: bytes,
) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("请在当前 Python 环境安装 Playwright，并运行 python -m playwright install chromium。") from exc

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).expanduser().resolve()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(
                executable_path=str(chromium_executable(playwright, browser_path)),
                headless=True,
                args=["--no-sandbox"],
            )
        except Exception as exc:
            raise RuntimeError(
                "未找到可用 Chromium。请将 PLAYWRIGHT_BROWSERS_PATH 指向已安装的浏览器缓存："
                f"{browser_path}。此冒烟不会下载浏览器。"
            ) from exc

        context = await browser.new_context(accept_downloads=True)
        page = await context.new_page()
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(60_000)
        browser_diagnostics: list[str] = []
        page.on("console", lambda message: browser_diagnostics.append(
            f"console.{message.type}: {message.text}"
        ))
        page.on("pageerror", lambda error: browser_diagnostics.append(f"pageerror: {error}"))
        page.on("requestfailed", lambda request: browser_diagnostics.append(
            f"requestfailed: {request.method} {request.url} ({request.failure})"
        ))
        page.on("response", lambda response: browser_diagnostics.append(
            f"response.{response.status}: {response.request.method} {response.url}"
        ) if response.status >= 400 else None)

        async def accept_dialog(dialog: Any) -> None:
            browser_diagnostics.append(f"dialog.{dialog.type}: {dialog.message}")
            await dialog.accept()

        page.on("dialog", accept_dialog)
        try:
            await page.goto(frontend_url, wait_until="commit")
            await page.locator(".app-shell").wait_for()
            gateway = page.locator(".gateway-switch select")
            if await gateway.input_value() != "fastapi":
                async with page.expect_response(
                    lambda response: response.url.endswith("/workspaces/ws_nebula/snapshot"),
                    timeout=15_000,
                ) as snapshot_response:
                    await gateway.select_option("fastapi")
                response = await snapshot_response.value
                if response.status != 200:
                    raise RuntimeError(f"切换 FastAPI 网关失败：HTTP {response.status}")

            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            project_filter = page.get_by_label("筛选项目")
            await project_filter.locator(f'option[value="{project_id}"]').wait_for(state="attached")
            await project_filter.select_option(project_id)
            task_row = page.get_by_test_id("project-task").filter(has_text=task_title)
            await task_row.wait_for()
            discussion_button = task_row.get_by_role(
                "button", name="讨论与附件，评论 1 条，附件 0 个，未读 1 条"
            )
            await discussion_button.wait_for()
            task_latest_comment = task_row.locator("time")
            if await task_latest_comment.get_attribute("datetime") != latest_comment_at:
                raise RuntimeError("任务列表没有显示最新评论时间。")
            discussion_region_id = f"task-discussion-{task_id}"
            await discussion_button.click()
            if await discussion_button.get_attribute("aria-expanded") != "true":
                raise RuntimeError("从任务列表打开讨论后，展开状态未更新。")
            discussion = page.locator(f"#{discussion_region_id}")
            await discussion.wait_for()
            await page.get_by_role("region", name=f"{task_title}的评论与附件").wait_for()

            seed_comment = "请评估需要跨团队确认的交付约束。"
            seed_comment_row = discussion.locator(".task-comment").filter(has_text=seed_comment)
            await seed_comment_row.wait_for()
            if await seed_comment_row.locator(".task-comment-meta strong").inner_text() != "周牧野":
                raise RuntimeError("预置评论未显示真实作者姓名。")
            if not await seed_comment_row.locator("time").get_attribute("datetime"):
                raise RuntimeError("预置评论未显示发布时间。")
            await task_row.get_by_role(
                "button", name="讨论与附件，评论 1 条，附件 0 个，未读 0 条"
            ).wait_for()
            await discussion.locator(".task-unread-count").wait_for(state="detached")

            comment_box = discussion.get_by_label("评论内容")
            await comment_box.fill("请确认交付范围和验收口径。")
            await discussion.get_by_role("button", name="发表评论").click()
            first_comment = discussion.locator(".task-comment").filter(
                has_text="请确认交付范围和验收口径。"
            )
            await first_comment.wait_for()
            await task_row.get_by_role(
                "button", name="讨论与附件，评论 2 条，附件 0 个，未读 0 条"
            ).wait_for()
            if await first_comment.locator(".task-comment-meta strong").inner_text() != "林知夏":
                raise RuntimeError("评论未显示当前作者姓名。")
            first_timestamp = await first_comment.locator("time").get_attribute("datetime")
            if not first_timestamp:
                raise RuntimeError("评论未显示发布时间。")

            # 连续发布两条评论，检查按创建时间排序，再验证作者可编辑和删除。
            comment_box = discussion.get_by_label("评论内容")
            await comment_box.fill("已与产品和研发完成范围对齐。")
            await discussion.get_by_role("button", name="发表评论").click()
            second_comment = discussion.locator(".task-comment").filter(
                has_text="已与产品和研发完成范围对齐。"
            )
            await second_comment.wait_for()
            await task_row.get_by_role(
                "button", name="讨论与附件，评论 3 条，附件 0 个，未读 0 条"
            ).wait_for()
            comment_rows = discussion.locator(".task-comment")
            comment_texts = [
                await comment_rows.nth(index).inner_text()
                for index in range(await comment_rows.count())
            ]
            expected_comment_order = [
                seed_comment,
                "请确认交付范围和验收口径。",
                "已与产品和研发完成范围对齐。",
            ]
            if [next(text for text in comment_texts if expected in text) for expected in expected_comment_order] != comment_texts:
                raise RuntimeError("评论没有按时间从早到晚显示。")

            # The comment text changes while editing, so keep a position-based
            # locator for the same list item after the content-based assertion
            # above.  Reusing ``first_comment`` would make Playwright reapply
            # its old-text filter and lose the row as soon as the edit starts.
            first_comment_container = discussion.locator(".task-comment").nth(1)
            await first_comment_container.get_by_role("button", name="编辑评论", exact=True).click()
            edit_box = first_comment_container.get_by_label("编辑评论内容")
            await edit_box.fill("请确认交付范围、验收口径和负责人。")
            await first_comment_container.get_by_role("button", name="保存评论").click()
            await first_comment_container.get_by_text("请确认交付范围、验收口径和负责人。", exact=True).wait_for()
            await first_comment_container.get_by_text("已编辑", exact=True).wait_for()
            await second_comment.get_by_role("button", name="删除评论", exact=True).click()
            await second_comment.wait_for(state="detached")
            await task_row.get_by_role(
                "button", name="讨论与附件，评论 2 条，附件 0 个，未读 0 条"
            ).wait_for()

            upload = discussion.get_by_label("上传任务附件")
            await upload.set_input_files({
                "name": first_file_name,
                "mimeType": "text/plain",
                "buffer": first_file_content,
            })
            await discussion.get_by_text(first_file_name, exact=True).wait_for()
            await upload.set_input_files({
                "name": second_file_name,
                "mimeType": "application/pdf",
                "buffer": second_file_content,
            })
            await discussion.get_by_text(second_file_name, exact=True).wait_for()

            first_download = discussion.get_by_role("link", name=f"下载{first_file_name}", exact=True)
            async with page.expect_download() as download_info:
                await first_download.click()
            download = await download_info.value
            if download.suggested_filename != first_file_name:
                raise RuntimeError(f"附件下载文件名不正确：{download.suggested_filename}")
            downloaded_path = await download.path()
            if downloaded_path is None or Path(downloaded_path).read_bytes() != first_file_content:
                raise RuntimeError("下载的附件内容与上传文件不一致。")

            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            project_filter = page.get_by_label("筛选项目")
            await project_filter.locator(f'option[value="{project_id}"]').wait_for(state="attached")
            await project_filter.select_option(project_id)
            task_row = page.get_by_test_id("project-task").filter(has_text=task_title)
            await task_row.wait_for()
            discussion_button = task_row.get_by_role(
                "button", name="讨论与附件，评论 2 条，附件 2 个，未读 0 条"
            )
            await discussion_button.click()
            discussion = page.locator(f"#{discussion_region_id}")
            edited_comment = discussion.locator(".task-comment").filter(
                has_text="请确认交付范围、验收口径和负责人。"
            )
            await edited_comment.wait_for()
            if await edited_comment.locator(".task-comment-meta strong").inner_text() != "林知夏":
                raise RuntimeError("刷新后没有保留已编辑评论的作者姓名。")
            await discussion.get_by_text("已编辑", exact=True).wait_for()
            persisted_seed_comment = discussion.locator(".task-comment").filter(
                has_text=seed_comment
            )
            await persisted_seed_comment.wait_for()
            if await persisted_seed_comment.locator(".task-comment-meta strong").inner_text() != "周牧野":
                raise RuntimeError("刷新后没有保留预置评论的作者姓名。")
            await discussion.get_by_text("已与产品和研发完成范围对齐。", exact=True).wait_for(state="detached")
            await discussion.get_by_text(first_file_name, exact=True).wait_for()
            await discussion.get_by_text(second_file_name, exact=True).wait_for()

            second_download = discussion.get_by_role("link", name=f"下载{second_file_name}", exact=True)
            async with page.expect_download() as download_info:
                await second_download.click()
            download = await download_info.value
            downloaded_path = await download.path()
            if (
                download.suggested_filename != second_file_name
                or downloaded_path is None
                or Path(downloaded_path).read_bytes() != second_file_content
            ):
                raise RuntimeError("刷新后附件不可正确下载。")

            await discussion.get_by_role("button", name=f"删除附件 {second_file_name}").click()
            await discussion.get_by_text(second_file_name, exact=True).wait_for(state="detached")

            await page.get_by_role("button", name="项目日历").click()
            await page.get_by_label("按项目筛选").locator(
                f'option[value="{project_id}"]'
            ).wait_for(state="attached")
            await page.get_by_label("按项目筛选").select_option(project_id)
            task_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_title)
            await task_bar.wait_for()
            await task_bar.click()
            task_detail = page.get_by_role("region", name="任务详情")
            await task_detail.get_by_text("请确认交付范围、验收口径和负责人。", exact=True).wait_for()
            await task_detail.get_by_text(first_file_name, exact=True).wait_for()
            await task_detail.get_by_text("附件 1", exact=True).wait_for()
            await task_detail.get_by_role("button", name="打开原任务").click()
            await page.locator(f"#{discussion_region_id}").get_by_text(
                "请确认交付范围、验收口径和负责人。", exact=True
            ).wait_for()

            print(
                f"已验证项目“{project_title}”中的任务评论新增、编辑、删除和时间排序，"
                "附件上传、下载、刷新恢复、删除及项目日历任务详情联动。"
            )
        except Exception:
            print("Chromium 浏览器诊断日志：", file=sys.stderr)
            print("\n".join(browser_diagnostics) or "（无浏览器诊断事件）", file=sys.stderr)
            raise
        finally:
            await page.close()
            await context.close()
            await browser.close()


def create_project_and_task(api_url: str) -> tuple[str, str, str, str, str]:
    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    project_title = f"评论附件冒烟项目 {stamp}"
    task_title = f"评论附件冒烟任务 {stamp}"
    today = date.today().isoformat()
    due_date = plus_days(today, 2)
    source_passage = "记录交付范围、验收口径与负责人。"
    project = api_request(
        api_url,
        "/workspaces/ws_nebula/meetings",
        "POST",
        {
            "title": project_title,
            "meetingDate": today,
            "notes": source_passage,
            "createdBy": "mem_lin",
        },
    )
    created = api_request(
        api_url,
        f"/workspaces/ws_nebula/meetings/{project['id']}/tasks",
        "POST",
        {
            "actorId": "mem_lin",
            "tasks": [{
                "title": task_title,
                "assigneeId": "mem_lin",
                "dueDate": due_date,
                "sourcePassage": source_passage,
            }],
        },
    )["created"][0]
    api_request(
        api_url,
        f"/workspaces/ws_nebula/tasks/{created['id']}",
        "PATCH",
        {
            "actorId": "mem_lin",
            "startDate": today,
            "endDate": due_date,
        },
    )
    return project["id"], created["id"], project_title, task_title, today


def run_smoke() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("请先在仓库根目录运行 npm ci。", file=sys.stderr)
        return 1

    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temp_root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="task-comments-attachments-", dir=temp_root))
    web_process = None
    api_process = None
    try:
        import subprocess

        api_port = free_port()
        web_port = free_port()
        api_log = run_dir / "api.log"
        web_log = run_dir / "vite.log"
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
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(api_port),
                ],
                cwd=ROOT / "backend",
                env=api_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        api_url = f"http://127.0.0.1:{api_port}"
        wait_for_server(f"{api_url}/api/health", api_process, api_log)
        project_id, task_id, project_title, task_title, today = create_project_and_task(api_url)
        seed_comment = api_request(
            api_url,
            f"/workspaces/ws_nebula/tasks/{task_id}/comments",
            "POST",
            {"actorId": "mem_zhou", "content": "请评估需要跨团队确认的交付约束。"},
        )
        if seed_comment.get("authorName") != "周牧野":
            raise RuntimeError("无法通过真实 API 创建周牧野的预置评论。")

        with web_log.open("wb") as log_handle:
            web_process = subprocess.Popen(
                [
                    "npm",
                    "run",
                    "dev",
                    "--",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(web_port),
                    "--strictPort",
                ],
                cwd=ROOT,
                env=web_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=(os.name == "posix"),
            )
        frontend_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(frontend_url, web_process, web_log)
        # Vite can serve its shell before the API proxy has accepted requests.
        # Confirm the proxy reaches this run's FastAPI before Chromium's startup
        # probe, so it cannot fall back to the offline gateway during startup.
        wait_for_server(f"{frontend_url}/api/health", web_process, web_log)

        first_file_name = "验收清单.txt"
        first_file_content = f"项目：{project_title}\n日期：{today}\n".encode()
        second_file_name = "验收记录.pdf"
        second_file_content = b"%PDF-1.1\nOrgflow attachment smoke\n%%EOF\n"
        asyncio.run(run_browser_flow(
            frontend_url,
            project_id,
            task_id,
            project_title,
            task_title,
            seed_comment["updatedAt"],
            first_file_name,
            first_file_content,
            second_file_name,
            second_file_content,
        ))

        tasks = api_request(api_url, "/workspaces/ws_nebula/tasks?actorId=mem_lin")
        persisted_task = next(task for task in tasks if task["id"] == task_id)
        if persisted_task.get("commentCount") != 2 or persisted_task.get("attachmentCount") != 1:
            raise RuntimeError("刷新和删除后，任务评论或附件计数没有同步到数据库。")
        if persisted_task.get("unreadCommentCount") != 0:
            raise RuntimeError("查看评论后的未读数没有清零。")
        print("后端确认任务评论数为 2、附件数为 1，且已读提示已清零。")
        return 0
    except Exception as exc:  # noqa: BLE001 - report smoke startup and browser failures
        print(f"任务评论和附件浏览器冒烟失败：{exc}", file=sys.stderr)
        for service_name, log_name in (("FastAPI", "api.log"), ("Vite", "vite.log")):
            log_path = run_dir / log_name
            if log_path.exists():
                print(f"{service_name} 完整日志：", file=sys.stderr)
                print(log_path.read_text(errors="replace"), file=sys.stderr)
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


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m orgflow_studio.task_comments_attachments.smoke",
        description=(
            "在临时数据库中启动 FastAPI 和 Vite 服务，使用真实 Chromium 验证任务评论与附件。"
        ),
        epilog=(
            "验证流程包括评论新增、编辑、删除、时间排序与未读状态，附件上传、下载、刷新恢复和删除，"
            "以及项目日历任务详情联动。运行前请安装后端依赖、npm 依赖和 Playwright Chromium。"
        ),
        add_help=False,
    )
    options = parser.add_argument_group("选项")
    options.add_argument("-h", "--help", action="help", help="显示此帮助信息并退出")
    parser.parse_args()
    return run_smoke()


if __name__ == "__main__":
    raise SystemExit(main())
