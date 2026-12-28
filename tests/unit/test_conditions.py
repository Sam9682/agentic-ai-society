"""Condition AST tests. **Validates: Requirements 3.3, 3.4, 3.5**"""
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society.domain.architecture import NodeKind
from cli_agentic_society.registry.conditions import (
    ConditionError,
    evaluate,
    parse_condition,
    parse_condition_text,
    to_data,
)
from cli_agentic_society.registry.functions import (
    UnknownFunctionError,
    allowed_functions,
    resolve_function,
)

CTX = {
    "output_ready": True, "review_approved": False, "verdict": "ok", "message_type": "m",
    "event": "completed", "score": 0.9, "confidence": 0.5, "iteration": 2,
    "tokens_used": 10, "llm_calls": 1,
}


def test_text_and_dict_agree() -> None:
    node = parse_condition_text('score >= 0.8 and not (verdict == "bad") or iteration > 5')
    assert evaluate(node, CTX) is True
    assert parse_condition(to_data(node)) == node


@pytest.mark.parametrize(
    "bad",
    ["__import__('os')", "score.real > 1", "len(verdict) > 1", "score + 1 > 2",
     "unknown > 1", "verdict > 1", "output_ready < true", "score", "score >= 0.8 ;"],
)
def test_rejects_outside_grammar(bad: str) -> None:
    with pytest.raises(ConditionError):
        parse_condition_text(bad)


@pytest.mark.parametrize(
    "bad",
    [{"op": "~=", "left": {"field": "score"}, "right": {"literal": 1}},
     {"call": "eval"}, {"field": "nope"}, {"literal": [1]}, {"and": [{"field": "output_ready"}]},
     "score > 1"],
)
def test_rejects_bad_dicts(bad: object) -> None:
    with pytest.raises(ConditionError):
        parse_condition(bad)  # type: ignore[arg-type]


def test_missing_and_mistyped_fields_raise() -> None:
    node = parse_condition_text("score > 1")
    with pytest.raises(ConditionError):
        evaluate(node, {})
    with pytest.raises(ConditionError):
        evaluate(node, {"score": "x"})


def test_function_allowlist() -> None:
    assert "passthrough" in allowed_functions(NodeKind.DETERMINISTIC)
    route = resolve_function(NodeKind.ROUTER, "select_by_key")
    assert route({"k": "a"}, {"key": "k", "routes": {"a": 1}}) == 1
    with pytest.raises(UnknownFunctionError):
        resolve_function(NodeKind.DETERMINISTIC, "os.system")
    with pytest.raises(UnknownFunctionError):
        resolve_function(NodeKind.AGENT, "passthrough")


@settings(max_examples=100)
@given(
    a=st.floats(-1e6, 1e6, allow_nan=False),
    b=st.floats(-1e6, 1e6, allow_nan=False),
    op=st.sampled_from(["==", "!=", "<", "<=", ">", ">="]),
)
def test_cmp_deterministic_and_matches_python(a: float, b: float, op: str) -> None:
    node = parse_condition({"op": op, "left": {"field": "score"}, "right": {"literal": b}})
    ctx = {"score": a}
    expected = {"==": a == b, "!=": a != b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
    assert evaluate(node, ctx) is expected
    assert evaluate(node, ctx) is evaluate(node, ctx)
