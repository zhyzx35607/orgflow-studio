import pytest
from app.expression_engine import (
    SafeExpressionError,
    compile_form,
    evaluate_safe_expression,
    validate_expression,
)
from app.nl_compiler import compile_policy
from app.studio_tools import audit_snapshot, schema_diff
from app.workflow_verifier import verify_workflow


@pytest.mark.parametrize("expr", [
    "x.constructor", "x.__proto__", "x['constructor']", "x['__class__']",
    "constructor('x')", "__import__('os')", "eval('x')", "Function('x')",
    "window.location", "globalThis.process", "document.cookie", "process.env",
    "x['prototype']", "x.__globals__", "x.constructor.name", "x['toString']",
    "x['__dict__']", "[].constructor", "x[0].constructor", "row['prototype']",
    "REGEX_MATCH('abc', '(a+)+$')", "REGEX_MATCH('abc', '.*')",
    "REGEX_MATCH('abc', '(a|b)')", "REGEX_MATCH('abc', '(?=a)')",
    "REGEX_MATCH('abc', '\\w+')", "REGEX_MATCH('abc', '(a){2}')",
])
def test_attack_prototypes_rejected(expr):
    with pytest.raises(SafeExpressionError):
        validate_expression(expr)


def test_formula_function_library_and_lazy_if():
    assert evaluate_safe_expression("CONCAT(UPPER('hi'), LOWER('THERE'))", {}) == "HIthere"
    assert evaluate_safe_expression("DAYS_BETWEEN('2026-01-01', '2026-01-04')", {}) == 3
    assert evaluate_safe_expression("ADD_DAYS('2026-01-01', 4)", {}) == "2026-01-05"
    assert evaluate_safe_expression("IN('b', ['a', 'b']) && ALL([true, 1]) && ANY([false, true])", {}) is True
    assert evaluate_safe_expression("IF(true, 8, 1 / 0)", {}) == 8


def test_subtable_aggregate_functions():
    rows = [{"kind": "a", "amount": 4, "person": "m1"},
            {"kind": "b", "amount": 8, "person": "m1"},
            {"kind": "a", "amount": 7, "person": "m2"}]
    assert evaluate_safe_expression("SUM_IF(rows, 'kind', 'a', 'amount')", {"rows": rows}) == 11
    assert evaluate_safe_expression("COUNT_IF(rows, 'kind', 'a')", {"rows": rows}) == 2
    assert evaluate_safe_expression("UNIQUE_COUNT(rows, 'person')", {"rows": rows}) == 2


def test_field_formula_dependency_order_and_cycle_path():
    order, _ = compile_form({"fields": [
        {"key": "total", "type": "number", "label": "Total", "computedExpr": "tax + 1"},
        {"key": "tax", "type": "number", "label": "Tax", "computedExpr": "base * 0.1"},
        {"key": "base", "type": "number", "label": "Base"},
    ]})
    assert [f["key"] for f in order] == ["base", "tax", "total"]
    with pytest.raises(SafeExpressionError, match="a -> b -> a"):
        compile_form({"fields": [
            {"key": "a", "type": "number", "label": "A", "computedExpr": "b"},
            {"key": "b", "type": "number", "label": "B", "computedExpr": "a"},
        ]})


def test_workflow_static_dead_end_cycle_and_unsafe_gateway():
    base = {"nodes": [
        {"id": "s", "kind": "start", "nextNodeId": "g"},
        {"id": "g", "kind": "condition_gateway", "branches": [
            {"expression": "amount > 1", "targetNodeId": "e"}], "defaultNextNodeId": "e"},
        {"id": "e", "kind": "end"},
    ]}
    assert verify_workflow(base) == []
    base["nodes"][1]["defaultNextNodeId"] = None
    assert any("missing" in e for e in verify_workflow(base))
    base["nodes"][1]["defaultNextNodeId"] = "e"
    base["nodes"][0]["nextNodeId"] = "s"
    assert any("Cycle" in e for e in verify_workflow(base))


def test_offline_policy_compile_generates_eight_checked_boundary_cases():
    result = compile_policy("采购超过 5 万需财务和法务 2/3 并行会签，独家来源必须上传说明，折扣不得高于 30%")
    assert result["publishable"]
    assert result["workflow"]["nodes"][2]["passRatio"] == pytest.approx(2 / 3)
    assert len(result["boundaryCases"]) == 8
    assert {"amount", "exclusiveSource", "sourceReason", "discount"} <= {
        f["key"] for f in result["schema"]["fields"]
    }


def test_schema_diff_and_audit_export_formats():
    before = {"fields": [{"key": "a", "label": "old"}]}
    after = {"fields": [{"key": "a", "label": "new"}, {"key": "b"}]}
    assert len(schema_diff(before, after)["fields"]) == 2
    ticket = {"id": "t1", "auditLogs": [{"action": "submit"}]}
    assert "Audit snapshot" in audit_snapshot(ticket, "md")[0] and "t1" in audit_snapshot(ticket, "md")[0]
    assert "audit" in audit_snapshot(ticket, "csv")[0]
    assert '"id": "t1"' in audit_snapshot(ticket, "json")[0]


def test_openai_compatible_adapter_shape_and_fallback(monkeypatch):
    import app.nl_compiler as compiler
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {"choices":[{"message":{"content":"{}"}}]}
    def fake_post(url, **kwargs):
        assert url == "https://llm.example/v1/chat/completions"
        assert kwargs["json"]["response_format"] == {"type":"json_object"}
        return Response()
    monkeypatch.setattr(compiler.httpx, "post", fake_post)
    monkeypatch.setenv("ORGFLOW_LLM_BASE_URL", "https://llm.example/v1")
    assert compiler.compile_policy("采购申请", llm=compiler.openai_policy_adapter)["publishable"]


@pytest.mark.parametrize("ratio", [0, -0.1, 1.01, True, "0.5"])
def test_compiler_rejects_invalid_ratio(ratio):
    from app.nl_compiler import _validate
    result = compile_policy("采购申请")
    result["workflow"]["nodes"][2]["passRatio"] = ratio
    with pytest.raises(ValueError):
        _validate(result, "ws_nebula")


def test_compiler_sandbox_checks_boundary_expectations():
    from app.nl_compiler import _validate
    result = compile_policy("采购超过 5 万需财务和法务 2/3 并行会签，独家来源必须上传说明，折扣不得高于 30%")
    result["boundaryCases"][0]["expectedValid"] = False
    with pytest.raises(ValueError, match="unexpected validation"):
        _validate(result, "ws_nebula")
    assert result["gates"] == {"schema": True, "ast": True, "dag": True}


@pytest.mark.parametrize("foreign", ["constructor", "prototype", "toString", "window", "globalThis", "document", "process", "__proto__", "__class__", "__dict__"])
def test_formula_dynamic_property_access_forbidden(foreign):
    with pytest.raises(SafeExpressionError):
        evaluate_safe_expression(f"record['{foreign}']", {"record": {"x": 1}})


def test_every_formula_contract_has_parity_value_type():
    import json
    from pathlib import Path
    contract=json.loads((Path(__file__).resolve().parents[2]/"fixtures/formula-contract.json").read_text())
    for case in contract["cases"]:
        value=evaluate_safe_expression(case["expression"],contract["scope"])
        expected = case["expected"]
        assert (isinstance(value, (int, float)) and not isinstance(value, bool) and
                isinstance(expected, (int, float)) and not isinstance(expected, bool)) or type(value) is type(expected)


@pytest.mark.parametrize("use_adapter", [False, True], ids=["deterministic", "mocked-llm"])
def test_all_eight_policy_sandbox_results(use_adapter):
    from copy import deepcopy

    policy = "采购超过 5 万需财务和法务 2/3 并行会签，独家来源必须上传说明，折扣不得高于 30%"
    deterministic = compile_policy(policy)
    candidate = deepcopy(deterministic)
    candidate["schema"]["title"] = "Mocked adapter draft"
    result = compile_policy(policy, llm=(lambda _: candidate) if use_adapter else None)
    if use_adapter:
        assert result["schema"]["title"] == "Mocked adapter draft"
    assert result["gates"] == {"schema": True, "ast": True, "dag": True}
    assert result["publishable"] is True
    expected_nodes = ["end", "end", "countersign", None, None, "end", None, "end"]
    assert [case["initialNode"] for case in result["boundaryCases"]] == expected_nodes
    for case, node in zip(result["boundaryCases"], expected_nodes, strict=True):
        assert bool(case["errors"]) is (node is None)
        assert case["status"] == ("invalid" if node is None else "approved")
        assert case["auditActions"] == {
            None: [], "end": ["submit"], "countersign": ["submit", "approve", "approve"],
        }[node]

    if use_adapter:
        del candidate["boundaryCases"][-1]["values"]["sourceReason"]
        fallback = compile_policy(policy, llm=lambda _: candidate)
        assert fallback["schema"]["title"] == deterministic["schema"]["title"]
        assert fallback["boundaryCases"] == deterministic["boundaryCases"]
