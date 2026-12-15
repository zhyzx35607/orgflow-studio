"""通过真实 Chromium 导出临时三层组织，并打开下载的 SVG 验证。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_org_chart_smoke"
SVG_NAMESPACE = "{http://www.w3.org/2000/svg}"
SHARED_MEMBER_NAME = '临时工程师 "丙"'
MEMBERS = [
    {"id": "smoke_director", "departmentId": "smoke_headquarters", "name": "临时总监 & 甲", "title": "SVG验证 <总监>"},
    {"id": "smoke_manager", "departmentId": "smoke_research", "name": "临时经理 <乙>", "title": "SVG验证 & 经理", "managerId": "smoke_director"},
    {"id": "smoke_engineer", "departmentId": "smoke_platform", "name": SHARED_MEMBER_NAME, "title": "SVG验证工程师", "managerId": "smoke_manager"},
    {"id": "smoke_namesake", "departmentId": "smoke_finance", "name": SHARED_MEMBER_NAME, "title": "财务助理", "managerId": "smoke_director"},
    {"id": "smoke_filtered", "departmentId": "smoke_finance", "name": "未匹配成员", "title": "财务专员"},
    {"id": "smoke_foreign", "workspaceId": "ws_org_chart_other", "departmentId": "smoke_other", "name": "外部空间成员", "title": "SVG验证外部经理"},
]


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.2)
    raise RuntimeError(f"服务启动失败：{url}\n{log_path.read_text(errors='replace')}")


def stop(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


async def verify_export(
    page: Any,
    context: Any,
    output_path: Path,
    expected_ids: set[str],
    expected_edges: set[tuple[str, str]],
    *,
    capture_screenshot: bool,
) -> None:
    async with page.expect_download() as download_info:
        await page.get_by_role("button", name="导出 SVG", exact=True).click()
    download = await download_info.value
    if not download.suggested_filename.lower().endswith(".svg"):
        raise RuntimeError(f"下载文件不是 SVG：{download.suggested_filename}")
    await download.save_as(str(output_path))
    if await download.failure():
        raise RuntimeError("浏览器未能保存 SVG 下载")

    svg = ElementTree.parse(output_path).getroot()
    if svg.tag != f"{SVG_NAMESPACE}svg":
        raise RuntimeError("下载文件没有合法的 SVG 根节点与命名空间")
    nodes = [node for node in svg.iter(f"{SVG_NAMESPACE}g") if "data-member-id" in node.attrib]
    if len(nodes) != len(expected_ids) or {node.get("data-member-id") for node in nodes} != expected_ids:
        raise RuntimeError(f"SVG 成员与当前筛选不一致：{[node.get('data-member-id') for node in nodes]}")
    for node in nodes:
        member = next(member for member in MEMBERS if member["id"] == node.get("data-member-id"))
        labels = {
            label.get("class"): "".join(label.itertext())
            for label in node.findall(f"{SVG_NAMESPACE}text")
        }
        if labels.get("member-name") != member["name"] or labels.get("member-role") != member["title"]:
            raise RuntimeError(f"SVG 遗失姓名或岗位：{member['id']}")
    paths = [path for path in svg.iter(f"{SVG_NAMESPACE}path") if "data-reporting-from" in path.attrib]
    edges = {(path.get("data-reporting-from"), path.get("data-reporting-to")) for path in paths}
    if edges != expected_edges or len(paths) != len(expected_edges) or any(not path.get("d") for path in paths):
        raise RuntimeError(f"SVG 汇报连接不正确：{sorted(edges)}")
    svg_text = "".join(svg.itertext())
    if "@example.invalid" in output_path.read_text(encoding="utf-8"):
        raise RuntimeError("SVG 泄漏了成员邮箱")
    included_labels = {
        member[field]
        for member in MEMBERS if member["id"] in expected_ids
        for field in ("name", "title")
    }
    for member in MEMBERS:
        if member["id"] not in expected_ids and any(
            member[field] not in included_labels and member[field] in svg_text
            for field in ("name", "title")
        ):
            raise RuntimeError(f"SVG 泄漏了筛选范围外成员 {member['id']} 的姓名或岗位")

    opened = await context.new_page()
    try:
        await opened.goto(output_path.as_uri(), wait_until="load")
        if await opened.locator("parsererror").count():
            raise RuntimeError("Chromium 打开下载的 SVG 时出现 XML 解析错误")
        geometry = await opened.evaluate("""() => {
            if (document.documentElement.localName !== 'svg' || document.contentType !== 'image/svg+xml') {
                throw new Error('浏览器没有将下载文件识别为 SVG');
            }
            return Object.fromEntries(Array.from(document.querySelectorAll('g[data-member-id]'), node => {
                const bounds = node.getBoundingClientRect();
                return [node.dataset.memberId, { top: bounds.top, width: bounds.width, height: bounds.height }];
            }));
        }""")
        if set(geometry) != expected_ids or any(bounds["width"] <= 0 or bounds["height"] <= 0 for bounds in geometry.values()):
            raise RuntimeError("SVG 成员节点无法在 Chromium 中正常显示")
        first_row_top = min(bounds["top"] for bounds in geometry.values())
        first_row_ids = {member_id for member_id, bounds in geometry.items() if bounds["top"] == first_row_top}
        expected_top_ids = expected_ids - {report_id for _, report_id in expected_edges}
        if first_row_ids != expected_top_ids:
            raise RuntimeError(f"SVG 首行成员应为 {sorted(expected_top_ids)}，实际为 {sorted(first_row_ids)}")
        chain = ("smoke_director", "smoke_manager", "smoke_engineer")
        if set(chain).issubset(expected_ids) and not (
            geometry[chain[0]]["top"] < geometry[chain[1]]["top"] < geometry[chain[2]]["top"]
        ):
            raise RuntimeError("三层组织的总监、经理、工程师没有按层级排列")
        if capture_screenshot:
            await opened.locator("svg").screenshot(path=output_path.with_suffix(".png"))
    finally:
        await opened.close()
    print(f"已验证 {output_path.name}：{len(nodes)} 名成员，{len(paths)} 条汇报连接，Chromium 可打开。")


async def run_browser_flow(
    frontend_url: str,
    run_dir: Path,
    browser_executable: Path | None,
    artifacts_dir: Path | None,
) -> None:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请在 $TMPDIR 中的 Python 虚拟环境安装 examples/team_time_off/requirements.txt。") from exc

    members = [
        {"workspaceId": WORKSPACE_ID, "email": f"{member['id']}@example.invalid", "roleIds": [], **member}
        for member in MEMBERS
    ]
    departments = [
        {"id": "smoke_headquarters", "name": "临时总部", "parentId": None},
        {"id": "smoke_research", "name": "临时研发中心", "parentId": "smoke_headquarters"},
        {"id": "smoke_platform", "name": "临时平台团队", "parentId": "smoke_research"},
        {"id": "smoke_finance", "name": "临时财务团队", "parentId": "smoke_headquarters"},
        {"id": "smoke_other", "workspaceId": "ws_org_chart_other", "name": "临时平台团队", "parentId": None},
    ]
    bundle = {
        "workspaces": [
            {"id": WORKSPACE_ID, "code": "SVG-SMOKE", "name": "临时 SVG 验证空间", "industry": "验证", "description": "临时三层组织"},
            {"id": "ws_org_chart_other", "code": "SVG-OTHER", "name": "其他验证空间", "industry": "验证", "description": "工作空间隔离验证"},
        ],
        "members": members,
        "departments": [{"workspaceId": WORKSPACE_ID, "code": department["id"], **department} for department in departments],
        **{key: [] for key in ("roles", "schemas", "workflows", "tickets", "docs", "timeEntries")},
    }
    state_path = run_dir / "organization-storage.json"
    state_path.write_text(json.dumps({
        "cookies": [],
        "origins": [{"origin": frontend_url, "localStorage": [
            {"name": "orgflow_studio_state_v1", "value": json.dumps(bundle, ensure_ascii=False)},
            {"name": "orgflow_studio_gateway_mode", "value": "local"},
            {"name": "orgflow_studio_active_actor", "value": "smoke_director"},
        ]}],
    }, ensure_ascii=False), encoding="utf-8")

    browser_cache = Path(os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright")))
    errors: list[str] = []

    def watch_page(watched: Any) -> None:
        watched.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
        watched.on("console", lambda message: errors.append(f"console.error: {message.text} ({message.location.get('url', '')})") if message.type == "error" else None)

    async with async_playwright() as playwright:
        executable = browser_executable or Path(playwright.chromium.executable_path)
        if not executable.is_file() and browser_executable is None:
            candidates = sorted(browser_cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates += sorted(browser_cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"), reverse=True)
            if candidates:
                executable = candidates[0]
        if not executable.is_file():
            raise RuntimeError(f"找不到已安装的 Chromium；请复用 {browser_cache}，或通过 --browser-executable 指定现有浏览器。")
        browser = await playwright.chromium.launch(executable_path=str(executable), headless=True, args=["--no-sandbox"])
        context = await browser.new_context(accept_downloads=True, storage_state=str(state_path))
        context.on("page", watch_page)
        context.on("response", lambda response: errors.append(f"HTTP {response.status}: {response.url}") if response.status >= 500 else None)
        page = None
        try:
            page = await context.new_page()
            page.set_default_timeout(30_000)
            await page.goto(f"{frontend_url}/#directory/{WORKSPACE_ID}", wait_until="networkidle")
            results = page.get_by_role("list", name="目录成员结果")
            await expect(results.get_by_role("listitem")).to_have_count(5)
            await expect(results.get_by_text(SHARED_MEMBER_NAME, exact=True)).to_have_count(2)
            chain_ids = {"smoke_director", "smoke_manager", "smoke_engineer"}
            chain_edges = {("smoke_director", "smoke_manager"), ("smoke_manager", "smoke_engineer")}
            capture_screenshot = artifacts_dir is not None
            await verify_export(
                page, context, run_dir / "organization-all.svg",
                chain_ids | {"smoke_namesake", "smoke_filtered"}, chain_edges | {("smoke_director", "smoke_namesake")},
                capture_screenshot=capture_screenshot,
            )

            await page.get_by_role("textbox", name="搜索成员").fill("SVG验证")
            await expect(results.get_by_role("listitem")).to_have_count(3)
            await verify_export(
                page, context, run_dir / "organization-filtered.svg", chain_ids, chain_edges,
                capture_screenshot=capture_screenshot,
            )

            await page.get_by_label("按团队筛选").select_option("临时平台团队")
            await expect(results.get_by_role("listitem")).to_have_count(1)
            await verify_export(
                page, context, run_dir / "organization-team.svg", {"smoke_engineer"}, set(),
                capture_screenshot=capture_screenshot,
            )
            await page.get_by_role("textbox", name="搜索成员").fill("不存在的冒烟成员")
            await expect(results.get_by_role("listitem")).to_have_count(0)
            await expect(page.get_by_role("button", name="导出 SVG", exact=True)).to_be_disabled()
            print("空筛选结果：0 名成员，导出按钮已禁用。")
            if errors:
                raise RuntimeError("浏览器出现错误：\n" + "\n".join(errors))
        except (PlaywrightError, RuntimeError, OSError, TimeoutError, AssertionError, ElementTree.ParseError) as exc:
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
    print("console.error=0，pageerror=0，HTTP 5xx=0；未匹配成员与其他工作空间均未泄漏。")
    if artifacts_dir is not None:
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        for stem in ("organization-all", "organization-filtered", "organization-team"):
            for extension in (".svg", ".png"):
                filename = f"{stem}{extension}"
                shutil.copyfile(run_dir / filename, artifacts_dir / filename)
        print(f"已在 {artifacts_dir} 保留 3 份经验证的虚构组织 SVG 及对应的 Chromium PNG 截图。")


def main() -> int:
    parser = argparse.ArgumentParser(description="启动真实应用，导出临时三层组织并验证下载的 SVG；不安装浏览器。")
    parser.add_argument("--browser-executable", type=Path, help="复用现有 Chromium 可执行文件；默认使用 Playwright 缓存中的浏览器")
    parser.add_argument(
        "--artifacts-dir", type=Path, default=os.environ.get("ORGFLOW_SMOKE_ARTIFACTS_DIR"),
        help="保留经验证的虚构组织 SVG 及对应的 Chromium PNG 截图，也可设置 ORGFLOW_SMOKE_ARTIFACTS_DIR",
    )
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行组织架构 SVG smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="org-chart-export-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = free_port()
            web_port = free_port()
            while web_port == api_port:
                web_port = free_port()
            env = {**os.environ, "TMPDIR": str(run_dir), "PYTHONDONTWRITEBYTECODE": "1", "NODE_COMPILE_CACHE": str(run_dir / "node-cache")}
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")]))
            env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
            env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            commands = [
                ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)], ROOT / "backend", f"http://127.0.0.1:{api_port}/api/health", "backend.log"),
                (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"], ROOT, f"http://127.0.0.1:{web_port}", "vite.log"),
            ]
            for command, cwd, url, log_name in commands:
                log_path = run_dir / log_name
                with log_path.open("wb") as log_handle:
                    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log_handle, stderr=subprocess.STDOUT, start_new_session=True)
                processes.append(process)
                wait_for_server(url, process, log_path)
            asyncio.run(run_browser_flow(f"http://127.0.0.1:{web_port}", run_dir, args.browser_executable, args.artifacts_dir))
            print("组织架构 SVG smoke 通过；临时下载、数据和服务已清理。")
            return 0
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError) as exc:
            print(f"组织架构 SVG smoke 失败：{exc}", file=sys.stderr)
            return 1
        finally:
            for process in reversed(processes):
                stop(process)


if __name__ == "__main__":
    raise SystemExit(main())
