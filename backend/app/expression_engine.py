"""
Safe deterministic expression & form evaluation engine for OrgFlow Studio backend.
Uses Python's `ast` syntax tree walker over a strict whitelist — never calls builtin eval/exec.
"""

from __future__ import annotations

import ast
import math
import re
from typing import Any

from .formula_functions import extra_builtin, read_column, same, scalar_text

FORBIDDEN_NAMES = frozenset({"tostring", "valueof", "hasownproperty",
    "__proto__", "prototype", "constructor", "__class__", "__dict__", "__globals__", "window", "globalThis", "document", "Function", "eval", "process"})


class SafeExpressionError(ValueError):
    """Raised when an expression contains disallowed syntax or identifiers."""


def _normalize_js_expr(expr: str) -> str:
    """Translates JS-style logical tokens (`&&`, `||`, `!`, `true`, `false`, `null`) to Python AST."""
    out: list[str] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                cur = expr[i]
                out.append(cur)
                if cur == "\\" and i + 1 < n:
                    i += 1
                    out.append(expr[i])
                elif cur == quote:
                    i += 1
                    break
                i += 1
            continue
        word = re.match(r"[A-Za-z_][A-Za-z_0-9]*", expr[i:])
        if word:
            token = word[0]
            out.append({"true": "True", "false": "False", "null": "None"}.get(token, token))
            i += len(token)
            continue
        if expr[i : i + 3] == "===":
            out.append("==")
            i += 3
            continue
        if expr[i : i + 3] == "!==":
            out.append("!=")
            i += 3
            continue
        if expr[i : i + 2] == "&&":
            out.append(" and ")
            i += 2
            continue
        if expr[i : i + 2] == "||":
            out.append(" or ")
            i += 2
            continue
        if ch == "!" and expr[i : i + 2] != "!=":
            out.append(" not ")
            i += 1
            continue
        out.append(ch)
        i += 1

    return "".join(out)

def _to_num(val: Any) -> float:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else 0.0
    if isinstance(val, str) and val.strip():
        try:
            return float(val) if math.isfinite(float(val)) else 0.0
        except ValueError:
            return 0.0
    return 0.0


def _extract_series(args: list[Any]) -> list[float]:
    if not args:
        return []
    if isinstance(args[0], list) and len(args) >= 2 and isinstance(args[1], str):
        col = args[1]
        if col in FORBIDDEN_NAMES or col.startswith("_"):
            return []
        return [
            _to_num(row.get(col, 0))
            for row in args[0]
            if isinstance(row, dict)
        ]
    nums: list[float] = []
    for item in args:
        if isinstance(item, list):
            nums.extend(_to_num(x) for x in item)
        else:
            nums.append(_to_num(item))
    return nums


def _call_builtin(name: str, args: list[Any]) -> Any:
    upper = name.upper()
    if upper == "REGEX_MATCH":
        from .formula_functions import PATTERN

        return (isinstance(args[0], str) and len(args[0]) <= 4096 and isinstance(args[1], str)
                and bool(PATTERN.fullmatch(args[1])) and re.search(args[1], args[0]) is not None) if len(args) >= 2 else False
    if upper == "SUM":
        return sum(_extract_series(args))
    if upper == "AVG":
        s = _extract_series(args)
        return (sum(s) / len(s)) if s else 0.0
    if upper == "MIN":
        s = _extract_series(args)
        return min(s) if s else 0.0
    if upper == "MAX":
        s = _extract_series(args)
        return max(s) if s else 0.0
    if upper == "COUNT":
        if args and isinstance(args[0], list):
            if len(args) > 1 and isinstance(args[1], str):
                return sum(read_column(row, args[1]) not in (None, "") for row in args[0])
            return len(args[0])
        return sum(1 for x in args if x not in (None, ""))
    if upper == "ROUND":
        val = _to_num(args[0]) if args else 0.0
        digits = int(_to_num(args[1])) if len(args) > 1 else 2
        digits = max(0, min(8, digits))
        factor = 10 ** digits
        result = math.floor((val + 2.220446049250313e-16) * factor + 0.5) / factor
        return int(result) if result == int(result) else result
    if upper == "ABS":
        return abs(_to_num(args[0])) if args else 0.0
    if upper == "IF":
        cond = bool(args[0]) if args else False
        return (args[1] if len(args) > 1 else None) if cond else (args[2] if len(args) > 2 else None)
    if upper in ("INCLUDES", "CONTAINS"):
        container = args[0] if args else None
        needle = args[1] if len(args) > 1 else None
        if isinstance(container, list):
            return any(same(item, needle) for item in container)
        if isinstance(container, str):
            return scalar_text(needle) in container
        return False
    if upper == "LEN":
        target = args[0] if args else None
        return len(target) if isinstance(target, (list, str)) else 0
    return extra_builtin(upper, args, _to_num)


def _truth(value):
    return True if isinstance(value, (list, dict)) else bool(value)


def _eval_node(node: ast.AST, scope: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, scope)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in FORBIDDEN_NAMES or node.id.startswith("__"):
            raise SafeExpressionError(f"Forbidden identifier '{node.id}'")
        return scope.get(node.id)
    if isinstance(node, ast.Attribute):
        if node.attr in FORBIDDEN_NAMES or node.attr.startswith("_"):
            raise SafeExpressionError(f"Forbidden attribute '{node.attr}'")
        target = _eval_node(node.value, scope)
        if isinstance(target, dict):
            return target.get(node.attr)
        if isinstance(target, list):
            return [row.get(node.attr) if isinstance(row, dict) else None for row in target]
        return None
    if isinstance(node, ast.Subscript):
        target = _eval_node(node.value, scope)
        idx = _eval_node(node.slice, scope)
        if isinstance(target, list) and isinstance(idx, int) and 0 <= idx < len(target):
            return target[idx]
        if isinstance(target, dict) and isinstance(idx, str) and not idx.startswith("_") and idx not in FORBIDDEN_NAMES:
            return target.get(idx)
        return None
    if isinstance(node, ast.List):
        return [_eval_node(el, scope) for el in node.elts]
    if isinstance(node, ast.UnaryOp):
        val = _eval_node(node.operand, scope)
        if isinstance(node.op, ast.USub):
            return -_to_num(val)
        if isinstance(node.op, ast.UAdd):
            return _to_num(val)
        if isinstance(node.op, ast.Not):
            return not _truth(val)
        raise SafeExpressionError("Unsupported unary operator")
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            for v in node.values:
                if not _truth(_eval_node(v, scope)):
                    return False
            return True
        if isinstance(node.op, ast.Or):
            for v in node.values:
                if _truth(_eval_node(v, scope)):
                    return True
            return False
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, scope)
        right = _eval_node(node.right, scope)
        if isinstance(node.op, ast.Add):
            if isinstance(left, str) and isinstance(right, str):
                return left + right
            res = _to_num(left) + _to_num(right)
            return int(res) if res == int(res) else res
        if isinstance(node.op, ast.Sub):
            res = _to_num(left) - _to_num(right)
            return int(res) if res == int(res) else res
        if isinstance(node.op, ast.Mult):
            res = _to_num(left) * _to_num(right)
            return int(res) if res == int(res) else res
        if isinstance(node.op, ast.Div):
            denom = _to_num(right)
            return 0.0 if denom == 0 else _to_num(left) / denom
        if isinstance(node.op, ast.Mod):
            denom = _to_num(right)
            return 0.0 if denom == 0 else math.fmod(_to_num(left), denom)
        raise SafeExpressionError("Unsupported binary operator")
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, scope)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval_node(comparator, scope)
            if isinstance(op, ast.Eq):
                ok = same(left, right)
            elif isinstance(op, ast.NotEq):
                ok = not same(left, right)
            elif isinstance(op, ast.Gt):
                ok = _to_num(left) > _to_num(right)
            elif isinstance(op, ast.GtE):
                ok = _to_num(left) >= _to_num(right)
            elif isinstance(op, ast.Lt):
                ok = _to_num(left) < _to_num(right)
            elif isinstance(op, ast.LtE):
                ok = _to_num(left) <= _to_num(right)
            else:
                raise SafeExpressionError("Unsupported comparison operator")
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return (
            _eval_node(node.body, scope)
            if _truth(_eval_node(node.test, scope))
            else _eval_node(node.orelse, scope)
        )
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise SafeExpressionError("Only direct whitelisted function calls are allowed")
        if node.func.id.upper() == "IF":
            index = 1 if node.args and _truth(_eval_node(node.args[0], scope)) else 2
            return _eval_node(node.args[index], scope) if index < len(node.args) else None
        args = [_eval_node(a, scope) for a in node.args]
        return _call_builtin(node.func.id, args)

    raise SafeExpressionError(f"Disallowed AST construct: {type(node).__name__}")


BUILTINS = frozenset(["SUM", "AVG", "MIN", "MAX", "COUNT", "ROUND", "ABS", "IF", "INCLUDES", "CONTAINS", "LEN", "CONCAT", "UPPER", "LOWER", "REGEX_MATCH", "DAYS_BETWEEN", "ADD_DAYS", "COALESCE", "IN", "ALL", "ANY", "SUM_IF", "COUNT_IF", "UNIQUE_COUNT"])


def validate_expression(expression: str) -> ast.Expression:
    """Validate the entire tree, including branches that will not execute."""
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 2048:
        raise SafeExpressionError("Expected a nonempty expression of at most 2048 characters")
    try:
        tree = ast.parse(_normalize_js_expr(expression).strip(), mode="eval")
    except (SyntaxError, RecursionError) as exc:
        raise SafeExpressionError(f"Invalid expression syntax: {exc}") from exc
    allowed = (
        ast.Expression, ast.Constant, ast.Name, ast.Attribute, ast.Subscript, ast.List,
        ast.UnaryOp, ast.BoolOp, ast.BinOp, ast.Compare, ast.IfExp, ast.Call, ast.Load,
        ast.UAdd, ast.USub, ast.Not, ast.And, ast.Or, ast.Add, ast.Sub, ast.Mult, ast.Div,
        ast.Mod, ast.Eq, ast.NotEq, ast.Gt, ast.GtE, ast.Lt, ast.LtE,
    )
    pending = [(tree, 0)]
    while pending:
        node, depth = pending.pop()
        if depth > 48 or not isinstance(node, allowed):
            raise SafeExpressionError(f"Disallowed expression construct: {type(node).__name__}")
        name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
        if name and (name in FORBIDDEN_NAMES or name.startswith("_")):
            raise SafeExpressionError(f"Forbidden name: {name}")
        if (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
                and (node.slice.value.startswith("_") or node.slice.value.lower() in FORBIDDEN_NAMES)):
            raise SafeExpressionError(f"Forbidden key: {node.slice.value}")
        if isinstance(node, ast.Constant) and type(node.value) not in (bool, int, float, str, type(None)):
            raise SafeExpressionError("Unsupported literal")
        if isinstance(node, ast.Call) and (
            not isinstance(node.func, ast.Name) or node.func.id.upper() not in BUILTINS or node.keywords
        ):
            raise SafeExpressionError("Only direct calls to built-in formula functions are allowed")
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id.upper() == "REGEX_MATCH" and len(node.args) > 1
                and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
            from .formula_functions import PATTERN
            if not PATTERN.fullmatch(node.args[1].value):
                raise SafeExpressionError("Unsupported or unbounded regular expression")
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            key = node.slice.value
            if isinstance(key, str) and (key.startswith("_") or key in FORBIDDEN_NAMES):
                raise SafeExpressionError(f"Forbidden key: {key}")
        pending.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    return tree


def evaluate_safe_expression(expression: str, scope: dict[str, Any]) -> Any:
    if not expression or not expression.strip():
        return None
    return _eval_node(validate_expression(expression), scope)


def formula_roots(expression, row=False):
    tree = validate_expression(expression)
    calls = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    roots = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and id(node) not in calls}
    if row:
        roots -= {"row", "rowIndex"}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.value, ast.Name):
                if node.value.id != "row":
                    continue
                if isinstance(node, ast.Attribute):
                    roots.add(node.attr)
                elif isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                    roots.add(node.slice.value)
                else:
                    raise SafeExpressionError("Row formula keys must be static")
    return roots


def formula_order(fields, roots):
    by_key = {field["key"]: field for field in fields}
    done, path, ordered = set(), [], []

    def visit(key):
        if key in done or key not in by_key:
            return
        if key in path:
            raise SafeExpressionError("Formula cycle: " + " -> ".join(path[path.index(key):] + [key]))
        path.append(key)
        for dep in sorted(roots(by_key[key])):
            visit(dep)
        path.pop()
        done.add(key)
        ordered.append(by_key[key])

    for key in by_key:
        visit(key)
    return ordered


def compile_form(schema):
    fields = schema.get("fields")
    if not isinstance(fields, list) or len(fields) > 200:
        raise SafeExpressionError("Expected at most 200 fields")
    plans, deps = {}, {}

    def check_fields(items, types):
        if not isinstance(items, list) or len(items) > 200:
            raise SafeExpressionError("Invalid field list")
        seen = set()
        for item in items:
            key = item.get("key") if isinstance(item, dict) else None
            if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z_0-9]*", key)
                    or key in FORBIDDEN_NAMES or key in seen or item.get("type") not in types
                    or not isinstance(item.get("label"), str)):
                raise SafeExpressionError(f"Invalid or duplicate form field: {key}")
            seen.add(key)
        return seen

    check_fields(fields, ("text", "number", "currency", "date", "select", "multiselect", "member", "subtable", "attachment"))
    for field in fields:
        key = field["key"]
        deps[key] = formula_roots(field["computedExpr"]) if field.get("computedExpr") else set()
        if field.get("visibleWhen"):
            validate_expression(field["visibleWhen"])
        if field["type"] == "subtable":
            cols = field.get("columns", [])
            local = check_fields(cols, ("text", "number", "currency", "select"))
            roots = {col["key"]: formula_roots(col["computedExpr"], True) if col.get("computedExpr") else set()
                     for col in cols}
            plans[key] = formula_order(cols, lambda item: roots[item["key"]])
            deps[key].update(set().union(*roots.values()) - local)
    rules = schema.get("crossFieldRules", [])
    if not isinstance(rules, list) or len(rules) > 200:
        raise SafeExpressionError("Invalid cross-field rule list")
    for rule in rules:
        validate_expression(rule.get("conditionExpr") if isinstance(rule, dict) else None)
    return formula_order(fields, lambda field: deps[field["key"]]), plans


def evaluate_and_validate_form(schema: dict[str, Any], raw_values: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    values: dict[str, Any] = dict(raw_values)
    fields: list[dict[str, Any]] = schema.get("fields", [])

    for f in fields:
        key = f["key"]
        if key not in values:
            if "defaultValue" in f and f["defaultValue"] is not None:
                values[key] = f["defaultValue"]
            elif f["type"] in ("number", "currency"):
                values[key] = 0
            elif f["type"] in ("multiselect", "subtable"):
                values[key] = []
            else:
                values[key] = ""

    ordered, plans = compile_form(schema)
    for field in ordered:
        key = field["key"]
        if field.get("computedExpr"):
            values[key] = evaluate_safe_expression(field["computedExpr"], values)
        if key in plans and isinstance(values.get(key), list):
            next_rows = []
            for index, row in enumerate(values[key]):
                row_copy = dict(row) if isinstance(row, dict) else {}
                for col in plans[key]:
                    if col.get("computedExpr"):
                        row_scope = {**values, **row_copy, "row": row_copy, "rowIndex": index}
                        row_copy[col["key"]] = evaluate_safe_expression(col["computedExpr"], row_scope)
                next_rows.append(row_copy)
            values[key] = next_rows

    errors: list[str] = []
    for f in fields:
        vis_expr = f.get("visibleWhen")
        visible = True if not vis_expr else bool(evaluate_safe_expression(vis_expr, values))
        if not visible:
            continue
        val = values.get(f["key"])
        is_empty = val is None or (isinstance(val, str) and not val.strip()) or (
            f["type"] in ("multiselect", "subtable") and (not isinstance(val, list) or len(val) == 0)
        )
        if f.get("required") and is_empty:
            errors.append(f"字段「{f['label']}」为必填项")
            continue
        if not is_empty and f["type"] in ("number", "currency"):
            try:
                if isinstance(val, (list, dict)) or not math.isfinite(float(val)):
                    raise ValueError("not a finite number")
                num = float(val)
            except (ValueError, TypeError, OverflowError):
                errors.append(f"字段「{f['label']}」必须为有效数字")
                continue
            if f.get("min") is not None and num < f["min"]:
                errors.append(f"字段「{f['label']}」不能小于 {f['min']}")
            if f.get("max") is not None and num > f["max"]:
                errors.append(f"字段「{f['label']}」不能大于 {f['max']}")

    for rule in schema.get("crossFieldRules", []):
        cond = rule.get("conditionExpr")
        if cond and not bool(evaluate_safe_expression(cond, values)):
            errors.append(rule.get("errorMessage", "跨字段校验未通过"))

    return values, errors
