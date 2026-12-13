"""Bounded formula functions with JSON-compatible inputs and outputs."""

import re
from datetime import date, timedelta

# This regular expression dialect accepts literals, anchors, and single-character dots.
# Bounded input and no repetition or alternation keep match time predictable.
PATTERN = re.compile(r"(?:\^)?[\w .@:/-]{0,128}(?:\$)?")
ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


def scalar_text(value):
    if value is None or isinstance(value, (list, dict)):
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def same(left, right):
    if isinstance(left, (dict, list)) or isinstance(right, (dict, list)):
        return left is right
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    return left == right


def date_value(value):
    if not isinstance(value, str) or not ISO.fullmatch(value):
        raise ValueError("Expected an ISO calendar date")
    return date.fromisoformat(value)


def read_column(row, key):
    if isinstance(row, dict) and isinstance(key, str) and not key.startswith("_") and key not in {
        "constructor", "prototype", "window", "globalThis", "document", "Function", "eval", "process",
    }:
        return row.get(key)
    return None


def extra_builtin(name, args, number):
    def arg(index):
        return args[index] if index < len(args) else None

    first, second = arg(0), arg(1)
    series = first if isinstance(first, list) else args
    if name == "CONCAT":
        return "".join(map(scalar_text, args))
    if name == "UPPER":
        return scalar_text(first).upper()
    if name == "LOWER":
        return scalar_text(first).lower()
    if name == "REGEX_MATCH":
        return (
            isinstance(first, str) and len(first) <= 4096
            and isinstance(second, str) and bool(PATTERN.fullmatch(second))
            and re.search(second, first) is not None
        )
    if name in {"DAYS_BETWEEN", "ADD_DAYS"}:
        try:
            start = date_value(first)
            if name == "DAYS_BETWEEN":
                return (date_value(second) - start).days
            return (start + timedelta(days=int(number(second)))).isoformat()
        except (ValueError, OverflowError):
            return None
    if name == "COALESCE":
        return next((item for item in args if item is not None and item != ""), None)
    if name == "IN":
        candidates = second if isinstance(second, list) and len(args) == 2 else args[1:]
        return any(same(first, item) for item in candidates)
    if name in {"ALL", "ANY"}:
        truth = (True if isinstance(item, (list, dict)) else bool(item) for item in series)
        return all(truth) if name == "ALL" else any(truth)
    if name in {"COUNT_IF", "SUM_IF"}:
        rows = [row for row in series if isinstance(row, dict) and same(read_column(row, second), arg(2))]
        return len(rows) if name == "COUNT_IF" else sum(number(read_column(row, arg(3))) for row in rows)
    if name == "UNIQUE_COUNT":
        unique = set()
        for item in series:
            value = read_column(item, second) if isinstance(first, list) and isinstance(second, str) else item
            if isinstance(value, (str, int, float)) and value != "":
                unique.add(("bool" if isinstance(value, bool) else "scalar", value))
        return len(unique)
    raise ValueError(f"Unknown function: {name}")
