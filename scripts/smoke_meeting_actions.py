"""在真实 Chromium 浏览器中验证会议纪要到项目任务的手工整理流程。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
ACTOR_ID = "mem_lin"
SOURCE_PASSAGES = (
    "林知夏整理服务监控面板的验收清单，并在发布前与测试团队核对。",
    "周牧野联系供应商确认备件到货窗口，避免影响上线排期。",
    "新版工单的验收指标留到下次会议讨论，本次暂不分派。",
)


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_url(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    last_error: OSError | URLError | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"服务提前退出，日志：{log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=5):
                return
        except (OSError, URLError) as exc:
            last_error = exc
            time.sleep(0.25)
    raise RuntimeError(
        f"服务未能启动，最后一次请求错误：{last_error!r}，日志：{log_path.read_text(errors='replace')}"
    )


def start_process(command: list[str], *, cwd: Path, env: dict[str, str], log_path: Path) -> subprocess.Popen[bytes]:
    log_file = log_path.open("wb")
    return subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def stop_process(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def api_request(url: str, method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(url, data=body, headers=headers, method=method)
    with urlopen(request, timeout=20) as response:
        raw = response.read().decode("utf-8")
        return json.loads(raw) if response.headers.get_content_type() == "application/json" else raw


def start_backend(api_port: int, db_path: Path, log_path: Path, *, with_model: bool) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["ORGFLOW_DB_PATH"] = str(db_path)
    python_paths = [str(ROOT)]
    if env.get("PYTHONPATH"):
        python_paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(python_paths)
    env.pop("ORGFLOW_LLM_BASE_URL", None)
    env.pop("ORGFLOW_LLM_API_KEY", None)
    env.pop("ORGFLOW_LLM_MODEL", None)
    if with_model:
        for key in ("ORGFLOW_LLM_BASE_URL", "ORGFLOW_LLM_API_KEY", "ORGFLOW_LLM_MODEL"):
            if key in os.environ:
                env[key] = os.environ[key]
    return start_process(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
        cwd=ROOT / "backend",
        env=env,
        log_path=log_path,
    )


async def connect_frontend(page: Any) -> None:
    gateway = page.locator(".gateway-switch select")
    if await gateway.input_value() != "fastapi":
        async with page.expect_response(
            lambda response: response.request.method == "GET"
            and response.url.endswith(f"/api/workspaces/{WORKSPACE_ID}/snapshot")
        ):
            await gateway.select_option("fastapi")
        await page.wait_for_function(
            "() => document.querySelector('.gateway-switch select')?.value === 'fastapi'"
        )
    await page.get_by_role("button", name="会议纪要行动项").click()


async def create_meeting(page: Any, *, title: str, notes: str, meeting_date: str) -> None:
    await page.get_by_role("button", name="会议纪要行动项").click()
    await page.get_by_role("button", name="新建会议纪要").click()
    await page.get_by_label("新纪要标题").fill(title)
    await page.get_by_label("新纪要日期").fill(meeting_date)
    await page.get_by_role("button", name="创建会议纪要").click()
    await page.get_by_label("新纪要标题").wait_for(state="detached")
    await page.get_by_label("纪要标题", exact=True).wait_for()
    await page.get_by_label("纪要标题", exact=True).fill(title)
    await page.get_by_label("会议日期", exact=True).fill(meeting_date)
    await page.get_by_label("会议纪要正文").fill(notes)
    await page.get_by_role("button", name="保存纪要").click()
    await page.get_by_role("status").filter(has_text="会议纪要已保存").wait_for()


async def select_passage(page: Any, passage: str) -> None:
    await page.locator('[data-testid="meeting-notes"]').evaluate(
        """(area, phrase) => {
          const start = area.value.indexOf(phrase);
          if (start < 0) throw new Error('纪要中找不到待选择原句');
          area.focus();
          area.setSelectionRange(start, start + phrase.length);
          document.dispatchEvent(new Event('selectionchange', { bubbles: true }));
        }""",
        passage,
    )
    await page.get_by_role("button", name="加入候选项").click()


async def run_manual_browser_flow(frontend_url: str, api_base: str, notes: str, title: str) -> str:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("请先安装 examples/meeting_finder/requirements.txt 中的浏览器验证依赖。") from exc

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            browser_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", str(ROOT / ".tmp" / "playwright-browsers"))
            raise RuntimeError(
                "找不到 Chromium。请先运行：PLAYWRIGHT_BROWSERS_PATH="
                f"{browser_path} python -m playwright install chromium"
            ) from exc
        page = await browser.new_page()
        page.set_default_timeout(15_000)
        page.set_default_navigation_timeout(60_000)
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        await page.goto(frontend_url, wait_until="domcontentloaded")
        await page.locator(".app-shell").wait_for()
        await connect_frontend(page)
        await create_meeting(page, title=title, notes=notes, meeting_date=date.today().isoformat())

        # 走真实的未配置模型响应，确认页面转入可用的手工选句路径。
        await page.get_by_role("button", name="用模型提取行动项").click()
        fallback = page.get_by_role("status").filter(has_text="尚未配置模型")
        await fallback.wait_for()
        if not await page.get_by_role("radio", name="手工选句").is_checked():
            raise RuntimeError("未配置模型时没有切换到手工选句模式")

        await page.get_by_role("radio", name="手工选句").check()
        for passage in SOURCE_PASSAGES:
            await select_passage(page, passage)
        if await page.get_by_test_id("action-candidate").count() != 3:
            raise RuntimeError("手工选句后没有得到三条候选项")

        today = date.today()
        due_dates = ((today + timedelta(days=7)).isoformat(), (today + timedelta(days=14)).isoformat())
        titles = ("整理服务监控验收清单", "确认备件到货安排")
        owners = ("mem_zhou", "mem_xu")
        for index in range(2):
            await page.get_by_label(f"行动项标题 {index + 1}").fill(titles[index])
            await page.get_by_label(f"负责人 {index + 1}").select_option(owners[index])
            await page.get_by_label(f"截止日期 {index + 1}").fill(due_dates[index])
            await page.get_by_role("checkbox", name=f"选择行动项 {index + 1}").check()

        if await page.get_by_role("checkbox", name="选择行动项 3").is_checked():
            raise RuntimeError("第三条行动项不应默认勾选")
        await page.get_by_role("button", name="确认创建 2 项任务").click()
        await page.get_by_role("region", name="创建结果").wait_for()
        await page.get_by_text("已创建 2 项项目任务", exact=False).wait_for()
        if await page.get_by_role("region", name="创建结果").get_by_role("link", name="打开任务链接").count() != 2:
            raise RuntimeError("创建结果没有为两项任务提供任务链接")

        api_meetings = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings")
        meeting = next((item for item in api_meetings if item["title"] == title), None)
        if meeting is None:
            saved_titles = [item["title"] for item in api_meetings]
            raise RuntimeError(f"确认后没有保存会议纪要 {title!r}；当前纪要标题：{saved_titles!r}")
        meeting_id = meeting["id"]
        saved_meeting = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings/{meeting_id}")
        if saved_meeting["notes"] != notes:
            raise RuntimeError("项目任务创建后，会议纪要正文没有保存")

        tasks = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
        meeting_tasks = [task for task in tasks if task["meetingId"] == meeting_id]
        if len(meeting_tasks) != 2:
            raise RuntimeError(f"该纪要应关联两项任务，实际为 {len(meeting_tasks)} 项")
        if any(task["sourcePassage"] == SOURCE_PASSAGES[2] for task in meeting_tasks):
            raise RuntimeError("未勾选的第三条行动项被创建成了项目任务")
        tasks_by_title = {task["title"]: task for task in meeting_tasks}
        if set(tasks_by_title) != set(titles):
            raise RuntimeError("确认后创建的任务标题与勾选项不符")
        created_results = page.get_by_role("region", name="创建结果")
        task_links = created_results.get_by_role("link", name="打开任务链接")
        if await task_links.count() != len(titles):
            raise RuntimeError("创建结果没有逐项显示任务链接")
        for index, task_title in enumerate(titles):
            task = tasks_by_title[task_title]
            await created_results.get_by_text(task_title, exact=True).wait_for()
            task_link = task_links.nth(index)
            if await task_link.get_attribute("href") != f"#project-task-{task['id']}":
                raise RuntimeError(f"{task_title} 的任务链接没有指向实际创建的项目任务")
        for task_title, owner, due_date in zip(titles, owners, due_dates, strict=True):
            task = tasks_by_title[task_title]
            if task["assigneeId"] != owner or task["dueDate"] != due_date:
                raise RuntimeError("已创建任务的负责人或截止日期与确认内容不符")

        await page.get_by_role("button", name="打开项目任务列表").click()
        task_rows = page.get_by_test_id("project-task")
        if await task_rows.count() != 2:
            raise RuntimeError(f"任务列表应只显示两项已确认任务，实际为 {await task_rows.count()} 项")
        for index, source in enumerate(SOURCE_PASSAGES[:2]):
            row = task_rows.filter(has_text=titles[index])
            await row.get_by_role("link", name=titles[index]).wait_for()
            await row.get_by_text(source, exact=True).wait_for()

        await page.reload(wait_until="domcontentloaded")
        await page.locator(".app-shell").wait_for()
        await connect_frontend(page)
        await page.locator(".meeting-list-item").filter(has_text=title).click()
        if await page.get_by_label("会议纪要正文").input_value() != notes:
            raise RuntimeError("刷新后会议纪要原文没有保留")
        await page.get_by_role("button", name="项目任务列表").click()
        task_rows = page.get_by_test_id("project-task")
        if await task_rows.count() != 2:
            raise RuntimeError("刷新后项目任务列表没有保留两项任务")
        for index, source in enumerate(SOURCE_PASSAGES[:2]):
            row = task_rows.filter(has_text=titles[index])
            await row.get_by_text(source, exact=True).wait_for()
            await row.get_by_role("button", name="查看纪要原文").wait_for()

        await task_rows.filter(has_text=titles[0]).get_by_role("button", name="查看纪要原文").click()
        await page.wait_for_function(
            """phrases => {
              const area = document.querySelector('[data-testid="meeting-notes"]');
              return area && phrases.includes(area.value.slice(area.selectionStart, area.selectionEnd));
            }""",
            arg=list(SOURCE_PASSAGES[:2]),
        )
        selected_source = await page.locator('[data-testid="meeting-notes"]').evaluate(
            "area => area.value.slice(area.selectionStart, area.selectionEnd)"
        )
        if selected_source not in SOURCE_PASSAGES[:2]:
            raise RuntimeError("任务没有定位回对应的会议纪要原文")
        if page_errors:
            raise RuntimeError(f"浏览器发生脚本错误：{page_errors[0]}")
        await browser.close()
        return meeting_id


async def run_optional_model_flow(frontend_url: str, notes: str, title: str) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(60_000)
        await page.goto(frontend_url, wait_until="domcontentloaded")
        await page.locator(".app-shell").wait_for()
        await connect_frontend(page)
        await create_meeting(page, title=title, notes=notes, meeting_date=date.today().isoformat())
        await page.get_by_role("button", name="用模型提取行动项").click()
        await page.get_by_test_id("action-candidate").first.wait_for(timeout=60_000)
        await page.get_by_role("status").filter(has_text="模型整理出").wait_for()
        await browser.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="启动应用并用真实浏览器验证会议纪要行动项流程。")
    return parser.parse_args()


def main() -> int:
    parse_args()
    tmp_root = ROOT / ".tmp"
    tmp_root.mkdir(exist_ok=True)
    browser_path = tmp_root / "playwright-browsers"
    os.environ["TMPDIR"] = str(tmp_root)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)
    fixture_path = ROOT / "orgflow_studio" / "meeting_actions" / "sample_notes.md"
    notes = "\n".join(line.strip() for line in fixture_path.read_text(encoding="utf-8").splitlines() if line.strip())
    if any(passage not in notes for passage in SOURCE_PASSAGES):
        print("会议纪要示例文件缺少 smoke 所需的原文句子。", file=sys.stderr)
        return 1

    api_port = free_port()
    frontend_port = free_port()
    api_base = f"http://127.0.0.1:{api_port}/api"
    frontend_url = f"http://127.0.0.1:{frontend_port}"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    manual_title = f"会议行动项手工 smoke {stamp}"
    model_title = f"会议行动项模型 smoke {stamp}"

    with tempfile.TemporaryDirectory(prefix="meeting-actions-", dir=tmp_root) as temp_dir:
        temp_path = Path(temp_dir)
        db_path = temp_path / "meeting-actions.sqlite3"
        backend_log = temp_path / "backend.log"
        frontend_log = temp_path / "frontend.log"
        api_process: subprocess.Popen[bytes] | None = None
        frontend_process: subprocess.Popen[bytes] | None = None
        try:
            api_process = start_backend(api_port, db_path, backend_log, with_model=False)
            wait_for_url(f"{api_base}/health", api_process, backend_log)
            frontend_env = os.environ.copy()
            frontend_env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            frontend_process = start_process(
                ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(frontend_port), "--strictPort"],
                cwd=ROOT,
                env=frontend_env,
                log_path=frontend_log,
            )
            wait_for_url(frontend_url, frontend_process, frontend_log)
            asyncio.run(run_manual_browser_flow(frontend_url, api_base, notes, manual_title))
            print("无密钥手工 smoke 通过：只创建两条已确认任务，原文关联在刷新后仍保留。")

            if os.environ.get("ORGFLOW_LLM_BASE_URL"):
                stop_process(api_process)
                api_process = start_backend(api_port, db_path, backend_log, with_model=True)
                wait_for_url(f"{api_base}/health", api_process, backend_log)
                asyncio.run(run_optional_model_flow(frontend_url, notes, model_title))
                print("已配置模型的提取路径通过。")
            else:
                print("未检测到模型配置，跳过在线模型提取验证。")
        except Exception as exc:  # noqa: BLE001 - include the service logs for any browser failure.
            details = ""
            for path in (backend_log, frontend_log):
                if path.exists():
                    content = path.read_text(errors="replace").strip()
                    if content:
                        details += f"\n{path.name}:\n{content[-4000:]}"
            print(f"会议行动项 smoke 失败：{exc}{details}", file=sys.stderr)
            return 1
        finally:
            stop_process(frontend_process)
            stop_process(api_process)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
