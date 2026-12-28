"""Allowlisted function registry for deterministic, memory and router nodes (Req 3.3, 3.5).

Node `function` names resolve only through this registry. Nothing is imported or executed
from a manifest string.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from cli_agentic_society.domain.architecture import NodeKind

NodeFunction = Callable[[Mapping[str, Any], Mapping[str, Any]], Any]


class UnknownFunctionError(KeyError):
    """Function name is not in the allowlist for the node kind."""


def _passthrough(inputs: Mapping[str, Any], params: Mapping[str, Any]) -> Any:
    return dict(inputs)


def _json_validate(inputs: Mapping[str, Any], params: Mapping[str, Any]) -> Any:
    text = inputs.get("text", "")
    try:
        json.loads(text)
    except (TypeError, ValueError):
        return {"valid": False}
    return {"valid": True}


def _select_by_key(inputs: Mapping[str, Any], params: Mapping[str, Any]) -> Any:
    key = params.get("key", "")
    routes = params.get("routes", {})
    return routes.get(str(inputs.get(key, "")), params.get("default"))


def _memory_read(inputs: Mapping[str, Any], params: Mapping[str, Any]) -> Any:
    return {"key": params.get("key"), "op": "read"}


def _memory_write(inputs: Mapping[str, Any], params: Mapping[str, Any]) -> Any:
    return {"key": params.get("key"), "op": "write", "value": inputs.get("value")}


_REGISTRY: dict[NodeKind, dict[str, NodeFunction]] = {
    NodeKind.DETERMINISTIC: {"passthrough": _passthrough, "json_validate": _json_validate},
    NodeKind.MEMORY: {"read": _memory_read, "write": _memory_write},
    NodeKind.ROUTER: {"select_by_key": _select_by_key},
}


def allowed_functions(kind: NodeKind) -> frozenset[str]:
    return frozenset(_REGISTRY.get(kind, {}))


def resolve_function(kind: NodeKind, name: str) -> NodeFunction:
    try:
        return _REGISTRY[kind][name]
    except KeyError:
        msg = f"function {name!r} is not allowlisted for {kind.value}"
        raise UnknownFunctionError(msg) from None
