"""项目任务模板共用的相对日期逻辑。"""

from datetime import date, timedelta


def relative_day_offset(project_start: date, due_date: date | None) -> int | None:
    """返回截止日相对项目开始日的天数；没有截止日时返回空值。"""
    return (due_date - project_start).days if due_date else None


def date_from_offset(project_start: date, offset_days: int | None) -> date | None:
    """按项目开始日和相对天数计算截止日。"""
    return project_start + timedelta(days=offset_days) if offset_days is not None else None
