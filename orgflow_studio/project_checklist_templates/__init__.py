"""活动筹备与版本发布的项目清单模板示例。"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any


def load_example_templates() -> list[dict[str, Any]]:
    """读取可用于初始化模板存储的中文示例，不带任务状态或讨论记录。"""
    path = Path(__file__).with_name("examples.json")
    return deepcopy(json.loads(path.read_text(encoding="utf-8"))["templates"])


__all__ = ["load_example_templates"]
