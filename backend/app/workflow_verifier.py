"""Validate the forward graph of an approval template before publishing it."""

from .expression_engine import SafeExpressionError, validate_expression


def verify_workflow(workflow: dict) -> list[str]:
    nodes = workflow.get("nodes")
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 500:
        return ["A workflow must contain between 1 and 500 nodes"]
    graph: dict[str, list[str]] = {}
    errors: list[str] = []
    starts: list[str] = []
    ends: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"]:
            return ["Every node needs a nonempty string ID"]
        key = node["id"]
        if key in graph:
            return [f"Duplicate node: {key}"]
        kind = node.get("kind")
        targets = []
        graph[key] = targets
        if node.get("autoSkipExpr") is not None:
            if kind not in ("serial_approval", "parallel_countersign"):
                errors.append(f"{key}: autoSkipExpr is only allowed on approval nodes")
            try:
                validate_expression(node["autoSkipExpr"])
            except SafeExpressionError as exc:
                errors.append(f"{key}: {exc}")
        if kind == "end":
            ends.add(key)
            if node.get("nextNodeId") or node.get("defaultNextNodeId") or node.get("branches"):
                errors.append(f"{key}: end node has outgoing transitions")
            continue
        if kind == "start":
            starts.append(key)
        if kind == "condition_gateway":
            targets.append(node.get("defaultNextNodeId"))
            branches = node.get("branches", [])
            if not isinstance(branches, list):
                errors.append(f"{key}: branches must be a list")
                continue
            for branch in branches:
                if not isinstance(branch, dict):
                    errors.append(f"{key}: invalid branch")
                    continue
                if type(branch.get("priority", 99)) is not int:
                    errors.append(f"{key}: priority must be an integer")
                targets.append(branch.get("targetNodeId"))
                try:
                    validate_expression(branch.get("expression"))
                except SafeExpressionError as exc:
                    errors.append(f"{key}: {exc}")
        else:
            targets.append(node.get("nextNodeId"))
            if kind not in {"start", "serial_approval", "parallel_countersign"}:
                errors.append(f"{key}: unknown node kind")
            if kind in {"serial_approval", "parallel_countersign"}:
                assignees = node.get("assigneeIds")
                if not isinstance(assignees, list) or not assignees or not all(
                    isinstance(member, str) and member for member in assignees
                ) or len(set(assignees)) != len(assignees):
                    errors.append(f"{key}: approval requires distinct assignees")
            if kind == "parallel_countersign":
                ratio = node.get("passRatio", 1)
                if type(ratio) not in (int, float) or not 0 < ratio <= 1:
                    errors.append(f"{key}: passRatio must be in (0, 1]")
                if node.get("countersignPolicy", "unanimous") not in ("unanimous", "ratio"):
                    errors.append(f"{key}: unknown countersign policy")
    if len(starts) != 1:
        errors.append("Exactly one start node is required")
    for key, targets in graph.items():
        for target in targets:
            if not isinstance(target, str) or target not in graph:
                errors.append(f"{key}: missing or unknown outgoing target {target!r}")
    if errors:
        return errors
    visited: set[str] = set()
    path: list[str] = []

    def visit(key: str) -> None:
        if key in path:
            errors.append("Cycle: " + " -> ".join([*path[path.index(key):], key]))
        elif key not in visited:
            visited.add(key)
            path.append(key)
            for target in graph[key]:
                visit(target)
            path.pop()

    visit(starts[0])
    if not visited & ends:
        errors.append("No reachable end node")
    errors.extend(f"Unreachable node: {key}" for key in graph if key not in visited)
    return errors
