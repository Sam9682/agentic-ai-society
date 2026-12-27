"""Restricted condition AST for edge conditions (Requirements 3.4, 3.5).

Grammar (plain-data form, as stored in `Edge.condition`):

    expr    := {"and": [expr, ...]} | {"or": [expr, ...]} | {"not": expr}
             | {"op": "==|!=|<|<=|>|>=", "left": operand, "right": operand}
             | {"field": name}                      (bool-typed field used as a predicate)
             | {"literal": bool|int|float|str}      (bool literal only as a predicate)
    operand := {"field": name} | {"literal": value}

An equivalent text form is accepted by `parse_condition_text`, for example
`score >= 0.8 and not (verdict == "reject")`.

Evaluation is a pure tree walk. There is no `eval`, `exec`, attribute access, call or shell.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

ALLOWED_CMP_OPS = ("==", "!=", "<", "<=", ">", ">=")
MAX_DEPTH = 32

FieldType = Literal["bool", "int", "float", "str"]

# Typed fields available to edge conditions.
DEFAULT_FIELDS: dict[str, FieldType] = {
    "output_ready": "bool",
    "review_approved": "bool",
    "verdict": "str",
    "message_type": "str",
    "event": "str",
    "score": "float",
    "confidence": "float",
    "iteration": "int",
    "tokens_used": "int",
    "llm_calls": "int",
}


class ConditionError(ValueError):
    """Raised when a condition is outside the allowed grammar or fails to evaluate."""


# ---------------------------------------------------------------- AST nodes


@dataclass(frozen=True)
class Field:
    name: str
    type: FieldType


@dataclass(frozen=True)
class Literal_:
    value: bool | int | float | str


@dataclass(frozen=True)
class Cmp:
    op: str
    left: Field | Literal_
    right: Field | Literal_


@dataclass(frozen=True)
class And:
    args: tuple[Node, ...]


@dataclass(frozen=True)
class Or:
    args: tuple[Node, ...]


@dataclass(frozen=True)
class Not:
    arg: Node


Node = Field | Literal_ | Cmp | And | Or | Not


# ---------------------------------------------------------------- typing helpers


def _literal_type(value: object) -> FieldType:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    raise ConditionError(f"literal of unsupported type {type(value).__name__}")


def _operand_type(node: Field | Literal_) -> FieldType:
    return node.type if isinstance(node, Field) else _literal_type(node.value)


def _comparable(a: FieldType, b: FieldType, op: str) -> bool:
    numeric = {"int", "float"}
    if a in numeric and b in numeric:
        return True
    if a != b:
        return False
    if op in ("==", "!="):
        return True
    return a == "str"  # ordering is allowed for numbers and strings, not bools


# ---------------------------------------------------------------- dict parser


def parse_condition(
    data: Mapping[str, Any], fields: Mapping[str, FieldType] | None = None
) -> Node:
    """Parse the plain-data AST; reject anything outside the grammar."""
    schema = DEFAULT_FIELDS if fields is None else fields
    node = _parse(data, schema, 0)
    if _result_type(node) != "bool":
        raise ConditionError("condition must evaluate to a boolean")
    return node


def _result_type(node: Node) -> FieldType:
    if isinstance(node, Field):
        return node.type
    if isinstance(node, Literal_):
        return _literal_type(node.value)
    return "bool"


def _parse_operand(data: Any, schema: Mapping[str, FieldType], depth: int) -> Field | Literal_:
    node = _parse(data, schema, depth)
    if not isinstance(node, Field | Literal_):
        raise ConditionError("comparison operands must be a field or a literal")
    return node


def _parse(data: Any, schema: Mapping[str, FieldType], depth: int) -> Node:
    if depth > MAX_DEPTH:
        raise ConditionError("condition too deeply nested")
    if not isinstance(data, Mapping):
        raise ConditionError(f"condition node must be an object, got {type(data).__name__}")
    keys = set(data)
    if keys == {"field"}:
        name = data["field"]
        if not isinstance(name, str) or name not in schema:
            raise ConditionError(f"unknown field {name!r}")
        return Field(name, schema[name])
    if keys == {"literal"}:
        value = data["literal"]
        _literal_type(value)
        return Literal_(value)
    if keys == {"not"}:
        arg = _parse(data["not"], schema, depth + 1)
        _require_bool(arg)
        return Not(arg)
    if keys in ({"and"}, {"or"}):
        kind = "and" if "and" in keys else "or"
        items = data[kind]
        if not isinstance(items, list) or len(items) < 2:
            raise ConditionError(f"'{kind}' needs a list of at least two expressions")
        args = tuple(_parse(i, schema, depth + 1) for i in items)
        for a in args:
            _require_bool(a)
        return And(args) if kind == "and" else Or(args)
    if keys == {"op", "left", "right"}:
        op = data["op"]
        if op not in ALLOWED_CMP_OPS:
            raise ConditionError(f"operator {op!r} is not allowed")
        left = _parse_operand(data["left"], schema, depth + 1)
        right = _parse_operand(data["right"], schema, depth + 1)
        if not _comparable(_operand_type(left), _operand_type(right), op):
            raise ConditionError(
                f"cannot compare {_operand_type(left)} {op} {_operand_type(right)}"
            )
        return Cmp(op, left, right)
    raise ConditionError(f"unsupported condition construct with keys {sorted(map(str, keys))}")


def _require_bool(node: Node) -> None:
    if _result_type(node) != "bool":
        raise ConditionError("logical operators require boolean operands")


# ---------------------------------------------------------------- text parser

_TOKEN = re.compile(
    r"""\s*(?:
        (?P<num>\d+\.\d+|\d+)
      | (?P<str>"[^"\\]*"|'[^'\\]*')
      | (?P<op>==|!=|<=|>=|<|>|\(|\))
      | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
    )""",
    re.VERBOSE,
)


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ConditionError(f"unexpected character at position {pos}: {text[pos:pos+10]!r}")
        pos = m.end()
        kind = m.lastgroup or ""
        tokens.append((kind, m.group(kind)))
    return tokens


class _TextParser:
    def __init__(self, tokens: list[tuple[str, str]], schema: Mapping[str, FieldType]) -> None:
        self.t = tokens
        self.i = 0
        self.schema = schema

    def peek(self) -> tuple[str, str] | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise ConditionError("unexpected end of condition")
        self.i += 1
        return tok

    def _kw(self, word: str) -> bool:
        tok = self.peek()
        return tok is not None and tok[0] == "name" and tok[1] == word

    def or_(self, depth: int) -> Node:
        if depth > MAX_DEPTH:
            raise ConditionError("condition too deeply nested")
        parts = [self.and_(depth)]
        while self._kw("or"):
            self.take()
            parts.append(self.and_(depth))
        return parts[0] if len(parts) == 1 else Or(tuple(parts))

    def and_(self, depth: int) -> Node:
        parts = [self.not_(depth)]
        while self._kw("and"):
            self.take()
            parts.append(self.not_(depth))
        return parts[0] if len(parts) == 1 else And(tuple(parts))

    def not_(self, depth: int) -> Node:
        if self._kw("not"):
            self.take()
            arg = self.not_(depth + 1)
            _require_bool(arg)
            return Not(arg)
        return self.cmp_(depth)

    def cmp_(self, depth: int) -> Node:
        left = self.atom(depth)
        tok = self.peek()
        if tok is not None and tok[0] == "op" and tok[1] in ALLOWED_CMP_OPS:
            self.take()
            right = self.atom(depth)
            if not isinstance(left, Field | Literal_) or not isinstance(right, Field | Literal_):
                raise ConditionError("comparison operands must be a field or a literal")
            if not _comparable(_operand_type(left), _operand_type(right), tok[1]):
                raise ConditionError(
                    f"cannot compare {_operand_type(left)} {tok[1]} {_operand_type(right)}"
                )
            return Cmp(tok[1], left, right)
        return left

    def atom(self, depth: int) -> Node:
        kind, val = self.take()
        if kind == "op" and val == "(":
            node = self.or_(depth + 1)
            if self.take() != ("op", ")"):
                raise ConditionError("expected ')'")
            return node
        if kind == "num":
            return Literal_(float(val) if "." in val else int(val))
        if kind == "str":
            return Literal_(val[1:-1])
        if kind == "name":
            if val in ("true", "false"):
                return Literal_(val == "true")
            if val in ("and", "or", "not"):
                raise ConditionError(f"unexpected keyword {val!r}")
            if val not in self.schema:
                raise ConditionError(f"unknown field {val!r}")
            return Field(val, self.schema[val])
        raise ConditionError(f"unexpected token {val!r}")


def parse_condition_text(text: str, fields: Mapping[str, FieldType] | None = None) -> Node:
    schema = DEFAULT_FIELDS if fields is None else fields
    parser = _TextParser(_tokenize(text), schema)
    node = parser.or_(0)
    if parser.peek() is not None:
        raise ConditionError(f"unexpected trailing token {parser.peek()[1]!r}")  # type: ignore[index]
    if _result_type(node) != "bool":
        raise ConditionError("condition must evaluate to a boolean")
    return node


# ---------------------------------------------------------------- evaluator


def _value(node: Field | Literal_, ctx: Mapping[str, Any]) -> Any:
    if isinstance(node, Literal_):
        return node.value
    if node.name not in ctx:
        raise ConditionError(f"field {node.name!r} missing from evaluation context")
    v = ctx[node.name]
    ok = {
        "bool": isinstance(v, bool),
        "int": isinstance(v, int) and not isinstance(v, bool),
        "float": isinstance(v, int | float) and not isinstance(v, bool),
        "str": isinstance(v, str),
    }[node.type]
    if not ok:
        raise ConditionError(f"field {node.name!r} expected {node.type}, got {type(v).__name__}")
    return v


def evaluate(node: Node, ctx: Mapping[str, Any]) -> bool:
    """Pure tree walk over a validated AST."""
    if isinstance(node, Field | Literal_):
        return bool(_value(node, ctx))
    if isinstance(node, Not):
        return not evaluate(node.arg, ctx)
    if isinstance(node, And):
        return all(evaluate(a, ctx) for a in node.args)
    if isinstance(node, Or):
        return any(evaluate(a, ctx) for a in node.args)
    a, b = _value(node.left, ctx), _value(node.right, ctx)
    match node.op:
        case "==":
            return bool(a == b)
        case "!=":
            return bool(a != b)
        case "<":
            return bool(a < b)
        case "<=":
            return bool(a <= b)
        case ">":
            return bool(a > b)
        case ">=":
            return bool(a >= b)
    raise ConditionError(f"operator {node.op!r} is not allowed")  # unreachable


def to_data(node: Node) -> dict[str, Any]:
    """Serialize an AST back to the plain-data form (inverse of `parse_condition`)."""
    if isinstance(node, Field):
        return {"field": node.name}
    if isinstance(node, Literal_):
        return {"literal": node.value}
    if isinstance(node, Not):
        return {"not": to_data(node.arg)}
    if isinstance(node, And):
        return {"and": [to_data(a) for a in node.args]}
    if isinstance(node, Or):
        return {"or": [to_data(a) for a in node.args]}
    return {"op": node.op, "left": to_data(node.left), "right": to_data(node.right)}
