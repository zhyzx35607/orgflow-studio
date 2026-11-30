import ast
import json
from pathlib import Path

import pytest
from app.expression_engine import evaluate_safe_expression

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = json.loads((ROOT / "fixtures/formula-contract.json").read_text())


@pytest.mark.parametrize("case", CONTRACT["cases"], ids=lambda case: case["expression"])
def test_formula_contract(case):
    actual = evaluate_safe_expression(case["expression"], CONTRACT["scope"])
    expected = case["expected"]
    assert actual == expected
    if isinstance(expected, bool):
        assert actual is expected


@pytest.mark.parametrize("module", ["expression_engine", "formula_functions"])
def test_formula_interpreter_has_no_dynamic_execution(module):
    tree = ast.parse((ROOT / f"backend/app/{module}.py").read_text())
    assert not {
        node.func.id for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    } & {"eval", "exec", "compile"}
