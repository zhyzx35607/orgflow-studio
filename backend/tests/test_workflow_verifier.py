from copy import deepcopy

import pytest

from backend.app.workflow_verifier import verify_workflow


def template():
    return {
        "nodes": [
            {"id": "start", "kind": "start", "nextNodeId": "gate"},
            {
                "id": "gate",
                "kind": "condition_gateway",
                "defaultNextNodeId": "end",
                "branches": [{"expression": "amount > 10", "targetNodeId": "approval"}],
            },
            {
                "id": "approval",
                "kind": "parallel_countersign",
                "assigneeIds": ["member_a", "member_b"],
                "passRatio": 0.5,
                "nextNodeId": "end",
            },
            {"id": "end", "kind": "end"},
        ]
    }


def test_valid_workflow():
    assert verify_workflow(template()) == []


@pytest.mark.parametrize(
    ("index", "changes", "expected"),
    [
        (1, {"defaultNextNodeId": None}, "missing or unknown outgoing target"),
        (1, {"branches": [{"expression": "UNKNOWN_FN(1)", "targetNodeId": "approval"}]}, "built-in"),
        (2, {"nextNodeId": "gate"}, "gate -> approval -> gate"),
        (2, {"nextNodeId": "missing"}, "missing or unknown outgoing target"),
        (2, {"assigneeIds": []}, "distinct assignees"),
        (2, {"passRatio": 0}, "passRatio"),
        (2, {"passRatio": 1.1}, "passRatio"),
        (0, {"nextNodeId": "end"}, "Unreachable node: gate"),
    ],
)
def test_rejects_invalid_workflow(index, changes, expected):
    workflow = deepcopy(template())
    workflow["nodes"][index].update(changes)
    assert any(expected in error for error in verify_workflow(workflow))
