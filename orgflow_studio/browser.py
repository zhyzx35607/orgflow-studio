"""Shared helpers for launching real Playwright Chromium browsers."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from playwright.async_api import Error as PlaywrightError

logger = logging.getLogger(__name__)


def chromium_executable_candidates(playwright: Any, browser_cache: Path) -> list[Path]:
    candidates: list[Path] = []
    configured_path = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH")
    if configured_path:
        candidates.append(Path(configured_path).expanduser().resolve())
    candidates.append(Path(playwright.chromium.executable_path).expanduser().resolve())
    for pattern in (
        "chromium-*/chrome-linux*/chrome",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-win*/chrome.exe",
        "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-headless-shell-mac*/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-headless-shell-win*/chrome-headless-shell.exe",
    ):
        candidates.extend(sorted(browser_cache.glob(pattern), reverse=True))

    available: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        if candidate not in seen and candidate.is_file():
            seen.add(candidate)
            available.append(candidate)
    return available


async def launch_chromium(playwright: Any, browser_cache: Path) -> Any:
    candidates = chromium_executable_candidates(playwright, browser_cache)
    if not candidates:
        raise RuntimeError(f"No Chromium executable files found in browser cache: {browser_cache}")

    failures: list[str] = []
    for candidate in candidates:
        try:
            browser = await playwright.chromium.launch(
                executable_path=str(candidate),
                headless=True,
                args=["--no-sandbox"],
            )
        except PlaywrightError as exc:
            failures.append(f"{candidate}: {exc}")
            continue
        if failures:
            logger.warning(
                "Chromium candidate failed to launch; a later cached candidate started successfully: %s",
                " | ".join(failures),
            )
        return browser

    raise RuntimeError(
        "Chromium executable files were found, but every candidate failed to launch: "
        + " | ".join(failures)
    )
