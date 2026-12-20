#!/usr/bin/env python3

"""通过真实 Chromium 验证组织仓库清单与 CSV，仅使用临时目录中的本地 API 数据。"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
CSV_HEADERS = [
    "组织", "仓库标识", "仓库名称", "完整名称", "描述", "主要语言", "星标数", "分叉数",
    "默认分支", "可见性", "归档状态", "禁用状态", "是否分叉", "最近推送时间", "仓库链接",
]
TABLE_HEADERS = ["完整名称", "描述", "主要语言", "星标数", "分叉数", "默认分支", "归档状态", "最近推送时间"]


def write_repository_fixture(run_dir: Path, organization: str) -> tuple[Path, list[dict[str, Any]]]:
    """Write a two-page API fixture and return its flat repository rows."""

    repositories = [
        {
            "id": 910001,
            "name": "alpha-tools",
            "full_name": f"{organization}/alpha-tools",
            "description": '跨团队工具, 支持 "CSV"\n用于 smoke fixture',
            "language": "TypeScript",
            "stargazers_count": 123,
            "forks_count": 12,
            "default_branch": "main",
            "private": False,
            "archived": False,
            "disabled": False,
            "fork": False,
            "pushed_at": "2026-12-18T08:15:00Z",
            "html_url": f"https://github.com/{organization}/alpha-tools",
        },
        {
            "id": 910002,
            "name": "data-labs",
            "full_name": f"{organization}/data-labs",
            "description": None,
            "language": "Python",
            "stargazers_count": 45,
            "forks_count": 6,
            "default_branch": "main",
            "private": False,
            "archived": True,
            "disabled": False,
            "fork": False,
            "pushed_at": None,
            "html_url": f"https://github.com/{organization}/data-labs",
        },
        {
            "id": 910003,
            "name": "event-hooks",
            "full_name": f"{organization}/event-hooks",
            "description": "用于接收事件的轻量脚本",
            "language": None,
            "stargazers_count": 8,
            "forks_count": 2,
            "default_branch": "trunk",
            "private": False,
            "archived": False,
            "disabled": True,
            "fork": True,
            "pushed_at": "2026-10-01T12:00:00Z",
            "html_url": f"https://github.com/{organization}/event-hooks",
        },
        {
            "id": 910004,
            "name": "zeta-dashboard",
            "full_name": f"{organization}/zeta-dashboard",
            "description": "分页响应中的第四个仓库",
            "language": "Go",
            "stargazers_count": 0,
            "forks_count": 0,
            "default_branch": "main",
            "private": False,
            "archived": False,
            "disabled": False,
            "fork": False,
            "pushed_at": "2026-09-20T06:30:00Z",
            "html_url": f"https://github.com/{organization}/zeta-dashboard",
        },
    ]
    fixture = {
        "organization": organization,
        "pages": [repositories[:2], repositories[2:]],
    }
    fixture_path = run_dir / "repositories.json"
    fixture_path.write_text(
        json.dumps(fixture, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return fixture_path, repositories


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def start_process(
    command: list[str], *, cwd: Path, env: dict[str, str], log_path: Path
) -> subprocess.Popen[bytes]:
    with log_path.open("wb") as log_file:
        return subprocess.Popen(
            command, cwd=cwd, env=env, stdout=log_file, stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"服务提前退出：{url}\n{log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=2):
                return
        except (OSError, URLError):
            time.sleep(0.2)
    raise RuntimeError(f"服务启动超时：{url}\n{log_path.read_text(errors='replace')}")


def stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def expected_csv_rows(organization: str, repositories: list[dict[str, Any]]) -> list[list[str]]:
    return [
        [
            organization, str(repository["id"]), repository["name"], repository["full_name"],
            repository.get("description") or "", repository.get("language") or "",
            str(repository["stargazers_count"]), str(repository["forks_count"]),
            repository["default_branch"], "私有" if repository["private"] else "公开",
            "已归档" if repository["archived"] else "活跃",
            "是" if repository["disabled"] else "否", "是" if repository["fork"] else "否",
            repository.get("pushed_at") or "", repository["html_url"],
        ]
        for repository in repositories
    ]


def has_next_page(link_header: str | None) -> bool:
    if not link_header:
        return False
    return any(
        "next" in relation.group(1).split()
        for relation in re.finditer(r';\s*rel="?([^";]+)"?', link_header)
    )


async def save_and_verify_csv(
    page: Any,
    run_dir: Path,
    filename: str,
    organization: str,
    repositories: list[dict[str, Any]],
) -> None:
    output_path = run_dir / filename
    async with page.expect_download() as download_info:
        await page.get_by_role("button", name="导出 CSV", exact=True).click()
    download = await download_info.value
    if download.suggested_filename != f"orgflow-{organization}-repositories.csv":
        raise RuntimeError(f"CSV 文件名不符：{download.suggested_filename}")
    await download.save_as(str(output_path))
    if await download.failure():
        raise RuntimeError(f"浏览器未能保存 CSV：{download.failure()}")

    raw_csv = output_path.read_bytes()
    if not raw_csv.startswith(b"\xef\xbb\xbf"):
        raise RuntimeError("CSV 文件缺少 UTF-8 BOM")
    with output_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.reader(csv_file)
        actual_headers = next(reader, [])
        actual_rows = list(reader)
    expected_rows = expected_csv_rows(organization, repositories)
    if actual_headers != CSV_HEADERS:
        raise RuntimeError(f"CSV 列名不符：{actual_headers}")
    if actual_rows != expected_rows:
        index = next(
            (row for row in range(max(len(actual_rows), len(expected_rows)))
             if row >= len(actual_rows) or row >= len(expected_rows)
             or actual_rows[row] != expected_rows[row]),
            None,
        )
        actual = actual_rows[index] if index is not None and index < len(actual_rows) else "<缺失>"
        expected = expected_rows[index] if index is not None and index < len(expected_rows) else "<无对应仓库>"
        raise RuntimeError(f"{filename} 的 CSV 行与 fixture API 数据不符，行 {index + 1 if index is not None else '?'}\n期望：{expected}\n实际：{actual}")
    print(f"已验证 {filename}：BOM、15 列、{len(actual_rows)} 行与 fixture API 响应完全一致。")


async def run_browser_flow(
    frontend_url: str,
    run_dir: Path,
    screenshot_dir: Path,
    organization: str,
    fixture_path: Path,
    browser_executable: Path | None,
) -> None:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError(
            "缺少 Playwright Python 包，请安装 examples/meeting_finder/requirements.txt 中的依赖。"
        ) from exc

    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    encoded_org = quote(organization, safe="")
    expected_path = f"/orgs/{encoded_org}/repos"
    expected_query = {
        "type": ["public"],
        "per_page": ["100"],
        "sort": ["full_name"],
        "direction": ["asc"],
    }
    cors_headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "Accept, X-GitHub-Api-Version",
        "Access-Control-Expose-Headers": "Link",
    }
    errors: list[str] = []
    responses: dict[int, Any] = {}
    response_changed = asyncio.Event()
    fixture_request_count = 0

    def is_organization_response(response: Any) -> bool:
        url = urlsplit(response.url)
        return (
            response.request.method == "GET"
            and url.scheme == "https"
            and url.netloc == "api.github.com"
            and url.path == expected_path
        )

    async def fulfill_local_github_fixture(route: Any) -> None:
        nonlocal fixture_request_count
        request = route.request
        url = urlsplit(request.url)
        query = parse_qs(url.query)
        if url.scheme != "https" or url.netloc != "api.github.com" or url.path != expected_path:
            errors.append(f"已拦截非预期的 API 地址：{request.url}")
            await route.abort("failed")
            return
        if request.method == "OPTIONS":
            if query != expected_query | {"page": ["1"]}:
                errors.append(f"已拦截非预期的 API 预检：{request.url}")
                await route.abort("failed")
                return
            await route.fulfill(status=204, headers=cors_headers, body="")
            return
        if request.method != "GET":
            errors.append(f"已拦截非预期的 API 方法：{request.method} {request.url}")
            await route.abort("failed")
            return
        page_numbers = query.pop("page", [])
        if query != expected_query or page_numbers not in (["1"], ["2"]):
            errors.append(f"Unexpected API query was blocked: {request.url}")
            await route.abort("failed")
            return

        page_number = int(page_numbers[0])
        fixture_request_count += 1
        response_headers = dict(cors_headers)
        if page_number == 1:
            next_url = (
                f"https://api.github.com{expected_path}?type=public&per_page=100"
                f"&sort=full_name&direction=asc&page=2"
            )
            response_headers["Link"] = f'<{next_url}>; rel="next"'
        await route.fulfill(
            status=200,
            headers=response_headers,
            json=fixture["pages"][page_number - 1],
        )

    def watch_page(watched: Any) -> None:
        watched.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
        watched.on(
            "console",
            lambda message: errors.append(f"console.error: {message.text}")
            if message.type == "error" else None,
        )
        watched.on(
            "response",
            lambda response: errors.append(f"HTTP {response.status}: {response.url}")
            if response.status >= 500 else None,
        )
        watched.on(
            "response",
            lambda response: record_fixture_response(response) if is_organization_response(response) else None,
        )

    def record_fixture_response(response: Any) -> None:
        params = parse_qs(urlsplit(response.url).query)
        try:
            page_number = int(params.get("page", [""])[0])
        except ValueError:
            errors.append(f"fixture API 请求缺少有效页码：{response.url}")
            return
        responses[page_number] = response
        response_changed.set()

    async def response_for_page(page_number: int) -> Any:
        deadline = asyncio.get_running_loop().time() + 90
        while page_number not in responses:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError(f"浏览器 90 秒内未收到 fixture API 第 {page_number} 页响应。")
            response_changed.clear()
            if page_number in responses:
                break
            await asyncio.wait_for(response_changed.wait(), timeout=remaining)
        return responses[page_number]

    browser_cache = Path(os.environ.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright")
    ))
    async with async_playwright() as playwright:
        executable = browser_executable or Path(playwright.chromium.executable_path)
        if browser_executable is None:
            candidates = sorted(
                browser_cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"),
                reverse=True,
            )
            if not executable.is_file():
                candidates += sorted(browser_cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            if candidates:
                executable = candidates[0]
        if not executable.is_file():
            raise RuntimeError(f"找不到已安装的 Chromium：{browser_cache}，或使用 --browser-executable 指定浏览器。")
        browser = await playwright.chromium.launch(
            executable_path=str(executable), headless=True, args=["--no-sandbox"]
        )
        context = await browser.new_context(accept_downloads=True)
        context.on("page", watch_page)
        await context.route("https://api.github.com/**", fulfill_local_github_fixture)
        page = None
        try:
            page = await context.new_page()
            page.set_default_timeout(30_000)
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.get_by_role("button", name="组织仓库", exact=True).click()
            organization_input = page.get_by_role("textbox", name="GitHub 组织名", exact=True)
            if await organization_input.input_value() != "octokit":
                raise RuntimeError("GitHub 组织名输入框默认值应为 octokit。")
            await organization_input.fill(organization)

            async with page.expect_response(
                lambda response: is_organization_response(response) and parse_qs(urlsplit(response.url).query).get("page") == ["1"],
                timeout=90_000,
            ) as first_response_info:
                await page.get_by_role("button", name="加载仓库", exact=True).click()
            first_response = await first_response_info.value
            if first_response.status != 200:
                try:
                    detail = await first_response.text()
                except PlaywrightError:
                    detail = "（无法读取 fixture API 响应正文）"
                raise RuntimeError(f"fixture API 请求失败：HTTP {first_response.status}，{detail[:1_000]}")

            repositories: list[dict[str, Any]] = []
            page_number = 1
            while True:
                response = await response_for_page(page_number)
                if response.status != 200:
                    try:
                        detail = await response.text()
                    except PlaywrightError:
                        detail = "（无法读取 fixture API 响应正文）"
                    raise RuntimeError(f"fixture API 第 {page_number} 页请求失败：HTTP {response.status}，{detail[:1_000]}")
                page_repositories = await response.json()
                if not isinstance(page_repositories, list):
                    raise TypeError(f"fixture API 第 {page_number} 页响应不是仓库列表。")
                repositories.extend(page_repositories)
                headers = await response.all_headers()
                if not has_next_page(headers.get("link")):
                    break
                page_number += 1

            if sorted(responses) != [1, 2] or fixture_request_count != 2:
                raise RuntimeError(
                    f"预期恰好收到 fixture API 两页，实际页码为 {sorted(responses)}，"
                    f"GET 请求数为 {fixture_request_count}。"
                )
            if any(response.status != 200 for response in responses.values()):
                raise RuntimeError("fixture API 的分页响应必须全部为 HTTP 200。")

            unique_repositories = list({repo["id"]: repo for repo in repositories}.values())
            table = page.get_by_role("table", name="组织仓库清单", exact=True)
            header_cells = await table.locator("thead th").all_inner_texts()
            if header_cells != TABLE_HEADERS:
                raise RuntimeError(f"表格列名不符：{header_cells}")
            table_rows = table.locator("tbody tr")
            await expect(table_rows).to_have_count(len(unique_repositories), timeout=90_000)
            if not unique_repositories:
                raise RuntimeError(f"fixture API 没有为组织 {organization} 返回仓库，无法验证非空导出。")
            await verify_table(table, unique_repositories)
            loaded_screenshot = screenshot_dir / "repositories-loaded.png"
            await page.screenshot(path=str(loaded_screenshot), full_page=True)
            if not loaded_screenshot.is_file() or loaded_screenshot.stat().st_size == 0:
                raise RuntimeError("加载后的截图未生成。")
            request_count_before_export = fixture_request_count
            await save_and_verify_csv(page, run_dir, "repositories-all.csv", organization, unique_repositories)
            if fixture_request_count != request_count_before_export:
                raise RuntimeError("导出全部仓库时重新请求了 fixture API，未复用已加载数据。")

            query = unique_repositories[0]["full_name"]
            await page.get_by_role("searchbox", name="搜索仓库", exact=True).fill(query)
            filtered_repositories = [repo for repo in unique_repositories if query.casefold() in " ".join(
                [repo["name"], repo["full_name"], repo.get("description") or ""]
            ).casefold()]
            await expect(table_rows).to_have_count(len(filtered_repositories))
            if not filtered_repositories:
                raise RuntimeError("完整名称搜索应返回至少一个仓库。")
            await verify_table(table, filtered_repositories)
            request_count_before_export = fixture_request_count
            await save_and_verify_csv(
                page, run_dir, "repositories-filtered.csv", organization, filtered_repositories
            )
            if fixture_request_count != request_count_before_export:
                raise RuntimeError("导出筛选结果时重新请求了 fixture API，未复用已加载数据。")
            filtered_screenshot = screenshot_dir / "repositories-filtered.png"
            await page.screenshot(path=str(filtered_screenshot), full_page=True)
            if not filtered_screenshot.is_file() or filtered_screenshot.stat().st_size == 0:
                raise RuntimeError("筛选结果的截图未生成。")

            await page.get_by_role("searchbox", name="搜索仓库", exact=True).fill("orgflow-smoke-no-match-7f35ca95")
            await expect(table_rows).to_have_count(0)
            await expect(page.get_by_text("没有符合筛选条件的仓库。", exact=True)).to_be_visible()
            await expect(page.get_by_role("button", name="导出 CSV", exact=True)).to_be_disabled()
            no_match_screenshot = screenshot_dir / "repositories-no-match.png"
            await page.screenshot(path=str(no_match_screenshot), full_page=True)
            if not no_match_screenshot.is_file() or no_match_screenshot.stat().st_size == 0:
                raise RuntimeError("无匹配结果的截图未生成。")
            if errors:
                raise RuntimeError("浏览器错误：\n" + "\n".join(errors))
        except (PlaywrightError, RuntimeError, OSError, TimeoutError, AssertionError) as exc:
            diagnostics = [str(exc)]
            if page is not None:
                diagnostics.append(f"页面 URL：{page.url}")
                try:
                    diagnostics.append(f"页面内容：{(await page.locator('body').inner_text(timeout=5_000))[:4_000]}")
                except PlaywrightError as diagnostic_error:
                    diagnostics.append(f"无法读取页面内容：{diagnostic_error}")
            for page_number, response in sorted(responses.items()):
                if response.status != 200:
                    try:
                        detail = await response.text()
                    except PlaywrightError:
                        detail = "（无法读取响应正文）"
                    diagnostics.append(
                        f"fixture API 第 {page_number} 页 HTTP {response.status}：{detail[:1_000]}"
                    )
            if errors:
                diagnostics.append("浏览器错误：\n" + "\n".join(errors))
            raise RuntimeError("\n".join(diagnostics)) from exc
        finally:
            await context.close()
            await browser.close()
    print(f"fixture API 组织：{organization}，完整仓库行数：{len(unique_repositories)}。")
    print("空筛选结果：0 行，提示可见，导出按钮已禁用。")
    print("console.error=0，pageerror=0，HTTP 5xx=0；GitHub API 请求全部由本地 fixture 响应。")


async def verify_table(table: Any, repositories: list[dict[str, Any]]) -> None:
    rows = await table.locator("tbody tr").all()
    if len(rows) != len(repositories):
        raise RuntimeError(f"表格行数 {len(rows)} 与预期 {len(repositories)} 不符。")
    for row, repository in zip(rows, repositories):
        cells = await row.locator("th, td").all_inner_texts()
        expected = [
            repository["full_name"], repository.get("description") or "—",
            repository.get("language") or "—", str(repository["stargazers_count"]),
            str(repository["forks_count"]), repository["default_branch"],
            "已归档" if repository["archived"] else "活跃", repository.get("pushed_at") or "—",
        ]
        if cells != expected:
            raise RuntimeError(f"表格仓库 {repository['full_name']} 与 fixture API 响应不符：{cells}")
        href = await row.get_by_role("link", name=repository["full_name"], exact=True).get_attribute("href")
        if href != repository["html_url"]:
            raise RuntimeError(f"表格仓库链接不符：{repository['full_name']} -> {href}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="通过临时 FastAPI、Vite 和真实 Chromium 加载本地 GitHub API fixture 并验证 CSV。"
    )
    parser.add_argument(
        "--browser-executable", type=Path,
        help="复用已安装的 Chromium；默认从 PLAYWRIGHT_BROWSERS_PATH 查找。",
    )
    parser.add_argument(
        "--output-dir", type=Path,
        help="保存验证截图的持久目录；默认依次使用 ORGFLOW_SMOKE_SCREENSHOT_DIR、RUNNER_TEMP 或 TMPDIR 下的 org-repo-inventory-smoke。",
    )
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行组织仓库 CSV smoke。", file=sys.stderr)
        return 1

    organization = os.environ.get("ORGFLOW_SMOKE_GITHUB_ORG", "octokit").strip()
    if not organization:
        print("ORGFLOW_SMOKE_GITHUB_ORG 不能为空。", file=sys.stderr)
        return 1
    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    if args.output_dir is not None:
        screenshot_dir = args.output_dir.expanduser()
    elif os.environ.get("ORGFLOW_SMOKE_SCREENSHOT_DIR"):
        screenshot_dir = Path(os.environ["ORGFLOW_SMOKE_SCREENSHOT_DIR"]).expanduser()
    elif os.environ.get("RUNNER_TEMP"):
        screenshot_dir = Path(os.environ["RUNNER_TEMP"]).expanduser() / "org-repo-inventory-smoke"
    else:
        screenshot_dir = tmp_root / "org-repo-inventory-smoke"
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="org-repo-inventory-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        fixture_path, _ = write_repository_fixture(run_dir, organization)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = free_port()
            web_port = free_port()
            while web_port == api_port:
                web_port = free_port()
            env = {key: value for key, value in os.environ.items() if key != "GITHUB_TOKEN"}
            env.update({
                "TMPDIR": str(run_dir), "PYTHONDONTWRITEBYTECODE": "1",
                "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
                "ORGFLOW_DB_PATH": str(run_dir / "orgflow.sqlite3"),
                "ORGFLOW_API_TARGET": f"http://127.0.0.1:{api_port}",
            })
            python_paths = [str(ROOT)]
            if env.get("PYTHONPATH"):
                python_paths.append(env["PYTHONPATH"])
            env["PYTHONPATH"] = os.pathsep.join(python_paths)
            commands = [
                (
                    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                    ROOT / "backend", f"http://127.0.0.1:{api_port}/api/health", "backend.log",
                ),
                (
                    ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                    ROOT, f"http://127.0.0.1:{web_port}", "vite.log",
                ),
            ]
            for command, cwd, url, log_name in commands:
                process = start_process(command, cwd=cwd, env=env, log_path=run_dir / log_name)
                processes.append(process)
                wait_for_server(url, process, run_dir / log_name)
            asyncio.run(run_browser_flow(
                f"http://127.0.0.1:{web_port}", run_dir, screenshot_dir, organization, fixture_path,
                args.browser_executable,
            ))
            print(f"持久截图目录：{screenshot_dir}")
            print("组织仓库 CSV Chromium smoke 通过，临时数据库、下载、日志和服务已清理。")
            return 0
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError) as exc:
            print(f"组织仓库 CSV Chromium smoke 失败：{exc}", file=sys.stderr)
            return 1
        finally:
            for process in reversed(processes):
                stop_process(process)


if __name__ == "__main__":
    raise SystemExit(main())
