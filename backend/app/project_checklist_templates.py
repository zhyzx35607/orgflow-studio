"""日期转换和快照工具，用于可复用项目清单模板。"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def relative_day_offset(project_start: date, due_date: date | None) -> int | None:
    """返回任务截止日相对项目开始日的天数；无截止日时保留为空。"""
    if due_date is None:
        return None
    return (due_date - project_start).days


def date_from_offset(project_start: date, offset_days: int | None) -> date | None:
    """按相对天数计算截止日，负数表示开始日前。"""
    if offset_days is None:
        return None
    return project_start + timedelta(days=offset_days)


def normalize_checklist_items(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]
