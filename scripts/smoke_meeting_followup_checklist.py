"""在隔离 FastAPI、Vite 和真实 Chromium 中验证会议跟进清单。"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from smoke_meeting_share_summary import (
    ROOT,
    WORKSPACE_ID,
    api_request,
    connect_frontend,
    free_port,
    start_backend,
    start_process,
    stop_process,
    wait_for_url,
)

FIRST_OWNER_ID = "mem_zhou"
SECOND_OWNER_ID = "mem_xu"
CHECKLIST_HEADING = "## 跟进清单\n"
ACTION_TITLES = (
    "核对测试交付清单",
    "确认测试验收安排",
    "补充测试联络记录",
    "整理待分配测试事项",
)
SOURCE_PASSAGES = tuple(f"会议确认需要{title}。" for title in ACTION_TITLES)
ASSERTIONS = (
    "twoOwnerGroups",
    "unassignedAndMissingDeadline",
    "draftEditsAndExclusion",
    "clipboardMatchesPreview",
    "manualCopyFallback",
    "selectionResetAndRestore",
    "emptyMeetingCopy",
    "sourceDataUnchanged",
    "noBrowserErrorsOrWrites",
)


def seed_meetings(api_base: str, stamp: str) -> tuple[dict[str, Any], dict[str, Any]]:
    meetings_url = f"{api_base}/workspaces/{WORKSPACE_ID}/meetings"
    populated = api_request(
        meetings_url,
        method="POST",
        payload={
            "title": f"跟进清单合成验证 {stamp}",
            "meetingDate": date.today().isoformat(),
            "notes": "\n".join(SOURCE_PASSAGES),
            "createdBy": "mem_lin",
        },
    )
    empty = api_request(
        meetings_url,
        method="POST",
        payload={
            "title": f"空跟进清单合成验证 {stamp}",
            "meetingDate": date.today().isoformat(),
            "notes": "",
            "createdBy": "mem_lin",
        },
    )
    for index, (title, passage) in enumerate(zip(ACTION_TITLES, SOURCE_PASSAGES, strict=True)):
        api_request(
            f"{meetings_url}/{populated['id']}/actions",
            method="POST",
            payload={
                "actorId": "mem_lin",
                "title": title,
                "sourcePassage": passage,
                "assigneeId": FIRST_OWNER_ID if index % 2 == 0 else SECOND_OWNER_ID,
                "dueDate": None if index == 2 else (date.today() + timedelta(days=index + 3)).isoformat(),
            },
        )
    return api_request(f"{meetings_url}/{populated['id']}"), empty


def source_snapshots(api_base: str, meetings: tuple[dict[str, Any], ...]) -> dict[str, Any]:
    return {
        "meetings": {
            meeting["id"]: api_request(
                f"{api_base}/workspaces/{WORKSPACE_ID}/meetings/{meeting['id']}"
            )
            for meeting in meetings
        },
        "tasks": api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks"),
    }


def snapshot_digest(snapshot: dict[str, Any]) -> str:
    serialized = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def verify_source_unchanged(
    api_base: str,
    meetings: tuple[dict[str, Any], ...],
    before_snapshot: dict[str, Any],
    stage: str,
    review: dict[str, Any],
) -> None:
    snapshot = source_snapshots(api_base, meetings)
    review["sourceSnapshotCheckpointsSha256"][stage] = snapshot_digest(snapshot)
    if snapshot != before_snapshot:
        raise RuntimeError(f"{stage} 改写了源会议、源行动项或任务")


def checklist_section(summary: str) -> str:
    if CHECKLIST_HEADING not in summary:
        raise RuntimeError("摘要缺少 Markdown 跟进清单标题")
    return summary.split(CHECKLIST_HEADING, 1)[1]


def verify_checklist(
    summary: str,
    meeting: dict[str, Any],
    expected_actions: list[dict[str, Any]],
    *,
    excluded_title: str | None = None,
) -> None:
    checklist = re.sub(r"\\([\\`*_{}\[\]()#+.!|>~<-])", r"\1", checklist_section(summary))
    checkbox_lines = re.findall(r"^- \[ \] .+$", checklist, flags=re.MULTILINE)
    if len(checkbox_lines) != len(expected_actions):
        raise RuntimeError(f"Markdown 跟进清单条数不符：{checkbox_lines!r}")
    for action in expected_actions:
        matching_lines = [line for line in checkbox_lines if action["title"] in line]
        if len(matching_lines) != 1:
            raise RuntimeError(f"跟进清单没有唯一保留行动项 {action['title']!r}")
        owner = action["assigneeName"] or "未分配（待确认）"
        due_date = action["dueDate"] or "待确认"
        for expected in (f"负责人：{owner}", f"截止时间：{due_date}"):
            if expected not in matching_lines[0]:
                raise RuntimeError(f"行动项 {action['title']!r} 缺少 {expected!r}")
        for expected in (
            f"来源原句：{action['sourcePassage']}",
            "来源定位：已保存纪要原句",
            f"来源会议：{meeting['title']}（会议 ID：{meeting['id']}）",
            f"行动项 ID：{action['id']}",
        ):
            if expected not in checklist:
                raise RuntimeError(f"行动项来源信息缺少 {expected!r}")
    if excluded_title and excluded_title in checklist:
        raise RuntimeError(f"取消选择的行动项仍在跟进清单中：{excluded_title}")


async def open_preview(page: Any, title: str) -> tuple[Any, Any, Any]:
    await page.locator(".meeting-list-item").filter(
        has=page.get_by_text(title, exact=True)
    ).click()
    panel = page.get_by_role("region", name="会后摘要分享", exact=True)
    preview = panel.get_by_role("textbox", name="分享摘要预览", exact=True)
    if not await preview.is_visible():
        await panel.get_by_role("button", name="预览分享摘要", exact=True).click()
    await preview.wait_for()
    groups = panel.get_by_role("region", name="按负责人分组的行动项预览", exact=True)
    return panel, preview, groups


async def copy_summary(page: Any, panel: Any, preview: Any) -> str:
    expected = await preview.input_value()
    await panel.get_by_role("button", name="复制摘要", exact=True).click()
    await panel.get_by_text("摘要已复制，可直接粘贴分享。", exact=True).wait_for()
    copied = await page.evaluate("navigator.clipboard.readText()")
    if copied != expected:
        raise RuntimeError("系统剪贴板内容与跟进清单预览不一致")
    return copied


async def verify_manual_copy(page: Any, panel: Any, preview: Any, output_dir: Path) -> None:
    expected = await preview.input_value()
    await page.evaluate(
        """() => {
          window.__followupSmokeClipboard = navigator.clipboard;
          Object.defineProperty(navigator, 'clipboard', {
            configurable: true,
            value: { writeText: async () => { throw new Error('Synthetic clipboard rejection'); } },
          });
        }"""
    )
    try:
        await panel.get_by_role("button", name="复制摘要", exact=True).click()
        await panel.get_by_text(
            "当前浏览器无法直接复制，请手动选择下方摘要并复制。", exact=True
        ).wait_for()
        if not await preview.evaluate("element => element.readOnly"):
            raise RuntimeError("复制失败后的摘要文本框应为只读")
        await preview.evaluate("element => element.select()")
        selected = await preview.evaluate(
            "element => element.value.slice(element.selectionStart, element.selectionEnd)"
        )
        if selected != expected:
            raise RuntimeError("writeText 失败后无法手动选中完整跟进清单")
        await panel.screenshot(path=str(output_dir / "manual-copy.png"))
    finally:
        await page.evaluate(
            """() => {
              Object.defineProperty(navigator, 'clipboard', {
                configurable: true, value: window.__followupSmokeClipboard,
              });
              delete window.__followupSmokeClipboard;
            }"""
        )


def browser_path(playwright: Any, requested: Path | None) -> Path:
    if requested is not None:
        executable = requested.expanduser()
    else:
        executable = Path(playwright.chromium.executable_path)
        if not executable.is_file():
            cache = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / ".cache/ms-playwright"))
            candidates = sorted(cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates += sorted(
                cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"),
                reverse=True,
            )
            if candidates:
                executable = candidates[0]
    if not executable.is_file():
        raise RuntimeError("找不到现有 Chromium，请设置 PLAYWRIGHT_BROWSERS_PATH 或 --browser-executable。")
    return executable


async def run_browser_flow(
    frontend_url: str,
    populated: dict[str, Any],
    empty: dict[str, Any],
    api_base: str,
    before_snapshot: dict[str, Any],
    output_dir: Path,
    requested_browser: Path | None,
    review: dict[str, Any],
) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请安装 examples/team_time_off/requirements.txt 中的浏览器验证依赖。") from exc

    async with async_playwright() as playwright:
        executable = browser_path(playwright, requested_browser)
        review["browser"] = "Chromium"
        with tempfile.TemporaryDirectory(
            prefix="pw-", dir=os.environ.get("TMPDIR", tempfile.gettempdir())
        ) as profile_dir:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=profile_dir,
                executable_path=str(executable),
                headless=True,
                args=["--no-sandbox"],
                viewport={"width": 1440, "height": 1100},
            )
            try:
                await context.grant_permissions(["clipboard-read", "clipboard-write"], origin=frontend_url)
                page = await context.new_page()
                page.set_default_timeout(20_000)
                page.set_default_navigation_timeout(60_000)
                expect.set_options(timeout=20_000)
                page.on("pageerror", lambda error: review["pageErrors"].append(str(error)))
                page.on(
                    "console",
                    lambda message: review["consoleErrors"].append(message.text)
                    if message.type == "error" else None,
                )
                context.on(
                    "response",
                    lambda response: review["http5xx"].append(
                        f"{response.status} {response.request.method} {response.url}"
                    ) if response.status >= 500 else None,
                )
                context.on(
                    "request",
                    lambda request: review["browserWriteRequests"].append(
                        f"{request.method} {request.url}"
                    ) if "/api/" in request.url and request.method not in {"GET", "HEAD", "OPTIONS"} else None,
                )
                await page.goto(frontend_url, wait_until="domcontentloaded")
                await page.locator(".app-shell").wait_for()
                await connect_frontend(page)
                panel, preview, groups = await open_preview(page, populated["title"])
                actions_by_title = {action["title"]: action for action in populated["actions"]}
                actions = [actions_by_title[title] for title in ACTION_TITLES]
                first_owner = actions[0]["assigneeName"]
                second_owner = actions[1]["assigneeName"]
                if not first_owner or not second_owner or first_owner == second_owner:
                    raise RuntimeError("合成数据应包含两名不同负责人")
    
                for action in actions:
                    await expect(panel.get_by_role("checkbox", name=f"加入分享摘要：{action['title']}", exact=True)).to_be_checked()
                await expect(groups.get_by_test_id("share-action-group")).to_have_count(2)
                await expect(groups.get_by_role("heading", name=f"负责人：{first_owner}", exact=True)).to_be_visible()
                await expect(groups.get_by_role("heading", name=f"负责人：{second_owner}", exact=True)).to_be_visible()
                verify_checklist(await preview.input_value(), populated, actions)
                review["assertions"]["twoOwnerGroups"] = True
                verify_source_unchanged(api_base, (populated, empty), before_snapshot, "afterPreview", review)
    
                await panel.get_by_label(f"分享摘要中 {ACTION_TITLES[3]} 的负责人", exact=True).select_option("")
                await panel.get_by_label(f"分享摘要中 {ACTION_TITLES[3]} 的截止日期", exact=True).fill("")
                await expect(groups.get_by_test_id("share-action-group")).to_have_count(3)
                await expect(groups.get_by_role("heading", name="负责人：未分配（待确认）", exact=True)).to_be_visible()
                await expect(groups.get_by_text("截止时间：待确认", exact=True)).to_have_count(2)
                actions[3] = {**actions[3], "assigneeId": "", "assigneeName": "", "dueDate": None}
                verify_checklist(await preview.input_value(), populated, actions)
                review["assertions"]["unassignedAndMissingDeadline"] = True
                await panel.screenshot(path=str(output_dir / "grouped.png"))
    
                changed_date = (date.today() + timedelta(days=12)).isoformat()
                await panel.get_by_label(f"分享摘要中 {ACTION_TITLES[0]} 的负责人", exact=True).select_option(SECOND_OWNER_ID)
                await panel.get_by_label(f"分享摘要中 {ACTION_TITLES[0]} 的截止日期", exact=True).fill(changed_date)
                actions[0] = {**actions[0], "assigneeId": SECOND_OWNER_ID, "assigneeName": second_owner, "dueDate": changed_date}
                owner_group = groups.get_by_test_id("share-action-group").filter(
                    has=page.get_by_role("heading", name=f"负责人：{second_owner}", exact=True)
                )
                await expect(owner_group.get_by_text(ACTION_TITLES[0], exact=True)).to_be_visible()
                await expect(owner_group.get_by_text(f"截止时间：{changed_date}", exact=True)).to_be_visible()
                await panel.get_by_role("checkbox", name=f"加入分享摘要：{ACTION_TITLES[1]}", exact=True).uncheck()
                selected_actions = [actions[index] for index in (0, 2, 3)]
                await expect(groups.get_by_text(ACTION_TITLES[1], exact=True)).to_have_count(0)
                selected_summary = await preview.input_value()
                verify_checklist(selected_summary, populated, selected_actions, excluded_title=ACTION_TITLES[1])
                review["assertions"]["draftEditsAndExclusion"] = True
                verify_source_unchanged(api_base, (populated, empty), before_snapshot, "beforeCopy", review)
                copied_summary = await copy_summary(page, panel, preview)
                review["assertions"]["clipboardMatchesPreview"] = True
                verify_source_unchanged(api_base, (populated, empty), before_snapshot, "afterCopy", review)
                (output_dir / "checklist.md").write_text(copied_summary, encoding="utf-8")
                await panel.screenshot(path=str(output_dir / "selected.png"))
                await verify_manual_copy(page, panel, preview, output_dir)
                review["assertions"]["manualCopyFallback"] = True
                verify_source_unchanged(api_base, (populated, empty), before_snapshot, "afterManualCopy", review)
    
                await panel.get_by_role("button", name="清空选择", exact=True).click()
                await expect(groups.get_by_text("尚未选择行动项。", exact=True)).to_be_visible()
                await expect(groups.get_by_test_id("share-action-group")).to_have_count(0)
                if re.search(r"^- \[ \] ", checklist_section(await preview.input_value()), flags=re.MULTILINE):
                    raise RuntimeError("清空选择后仍有 Markdown 跟进清单条目")
                await panel.screenshot(path=str(output_dir / "no-selection.png"))
                await panel.get_by_role("button", name="全选行动项", exact=True).click()
                for action in actions:
                    await expect(panel.get_by_role("checkbox", name=f"加入分享摘要：{action['title']}", exact=True)).to_be_checked()
                verify_checklist(await preview.input_value(), populated, actions)
                review["assertions"]["selectionResetAndRestore"] = True
    
                empty_panel, empty_preview, empty_groups = await open_preview(page, empty["title"])
                await expect(empty_groups.get_by_text("暂无行动事项。", exact=True)).to_be_visible()
                await expect(empty_panel.get_by_role("checkbox")).to_have_count(0)
                empty_summary = await copy_summary(page, empty_panel, empty_preview)
                if "暂无行动事项。" not in checklist_section(empty_summary):
                    raise RuntimeError("空会议可复制摘要缺少明确空状态")
                (output_dir / "empty-checklist.md").write_text(empty_summary, encoding="utf-8")
                review["assertions"]["emptyMeetingCopy"] = True
                verify_source_unchanged(api_base, (populated, empty), before_snapshot, "afterEmptyMeetingCopy", review)
                await empty_panel.screenshot(path=str(output_dir / "empty.png"))
                await page.wait_for_load_state("networkidle")
            finally:
                await context.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="截图、Markdown、JSON 和服务日志目录，也可设置 ORGFLOW_FOLLOWUP_SMOKE_OUTPUT_DIR")
    parser.add_argument("--browser-executable", type=Path, help="复用指定 Chromium，也可设置 PLAYWRIGHT_EXECUTABLE_PATH")
    args = parser.parse_args()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    configured_output = args.output_dir or os.environ.get("ORGFLOW_FOLLOWUP_SMOKE_OUTPUT_DIR")
    output_dir = Path(configured_output).expanduser() if configured_output else Path(
        os.environ.get("TMPDIR", tempfile.gettempdir())
    ) / f"orgflow-meeting-followup-checklist-{stamp}"
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    requested_browser = args.browser_executable
    if requested_browser is None and os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
        requested_browser = Path(os.environ["PLAYWRIGHT_EXECUTABLE_PATH"])
    review: dict[str, Any] = {
        "result": "running",
        "fixtureDescription": "临时数据库中的合成会议与仓库内置演示成员，截图限定为分享摘要区域。",
        "assertions": {assertion: False for assertion in ASSERTIONS},
        "consoleErrors": [],
        "pageErrors": [],
        "http5xx": [],
        "browserWriteRequests": [],
        "sourceSnapshotCheckpointsSha256": {},
    }
    backend_process: subprocess.Popen[bytes] | None = None
    frontend_process: subprocess.Popen[bytes] | None = None
    backend_log = output_dir / "backend.log"
    frontend_log = output_dir / "frontend.log"
    try:
        with tempfile.TemporaryDirectory(prefix="meeting-followup-checklist-") as temp_dir:
            api_port = free_port()
            frontend_port = free_port()
            while frontend_port == api_port:
                frontend_port = free_port()
            api_base = f"http://127.0.0.1:{api_port}/api"
            frontend_url = f"http://127.0.0.1:{frontend_port}"
            backend_process = start_backend(api_port, Path(temp_dir) / "isolated.sqlite3", backend_log)
            wait_for_url(f"{api_base}/health", backend_process, backend_log)
            populated, empty = seed_meetings(api_base, stamp)
            meetings = (populated, empty)
            before_snapshot = source_snapshots(api_base, meetings)
            review["sourceSnapshotBeforeSha256"] = snapshot_digest(before_snapshot)
            frontend_env = os.environ.copy()
            frontend_env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            frontend_process = start_process(
                ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(frontend_port), "--strictPort"],
                cwd=ROOT,
                env=frontend_env,
                log_path=frontend_log,
            )
            wait_for_url(frontend_url, frontend_process, frontend_log)
            try:
                asyncio.run(run_browser_flow(
                    frontend_url, populated, empty, api_base, before_snapshot, output_dir, requested_browser, review
                ))
            finally:
                after_snapshot = source_snapshots(api_base, meetings)
                review["sourceSnapshotAfterSha256"] = snapshot_digest(after_snapshot)
                review["sourceDataUnchanged"] = before_snapshot == after_snapshot
                review["assertions"]["sourceDataUnchanged"] = review["sourceDataUnchanged"]
            if not review["sourceDataUnchanged"]:
                raise RuntimeError("分享、预览或复制修改了源会议、源行动项或任务的完整快照")
            for key in ("consoleErrors", "pageErrors", "http5xx", "browserWriteRequests"):
                if review[key]:
                    raise RuntimeError(f"浏览器验证出现 {key}：{review[key]!r}")
            review["assertions"]["noBrowserErrorsOrWrites"] = True
            review["result"] = "passed"
        print(f"会议跟进清单 smoke 通过，验证分组、待确认、编辑与选择、Markdown 来源、系统剪贴板、手动复制、空状态及源数据不变。输出目录 {output_dir}")
        return 0
    except Exception as exc:  # noqa: BLE001 - preserve failure details and browser evidence.
        review["result"] = "failed"
        print(f"会议跟进清单 smoke 失败 {exc}\n输出目录 {output_dir}", file=sys.stderr)
        for log_path in (backend_log, frontend_log):
            if log_path.is_file():
                print(f"{log_path.name}\n{log_path.read_text(errors='replace')[-4000:]}", file=sys.stderr)
        return 1
    finally:
        stop_process(frontend_process)
        stop_process(backend_process)
        (output_dir / "review.json").write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
