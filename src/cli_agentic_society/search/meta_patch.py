"""Meta-designer JSON Patch validator (Requirements 10.7, 13.12).

The Meta_Agent output is data. A patch (RFC 6902) is accepted only when:
- every operation path (and `from` for move/copy) lies under /nodes, /edges or /coordination;
- the patched Architecture keeps every protected field unchanged (limits included, so a limit
  can never be raised) and passes the normal validator against the experiment limits;
- the separate meta budget still has room.
An invalid patch is never returned as an Architecture, so it cannot be launched.
`meta_context` builds the Meta_Agent input and refuses hidden-solution material.
"""
from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from cli_agentic_society.domain.architecture import Architecture, Limits
from cli_agentic_society.registry.validation import (
    ArchitectureValidationError,
    Catalog,
    validate,
)

ALLOWED_ROOTS = frozenset({"nodes", "edges", "coordination"})
SUPPORTED_OPS = frozenset({"add", "remove", "replace", "move", "copy", "test"})
# Keys that may be shown to the Meta_Agent. Anything else is dropped; hidden keys are refused.
CONTEXT_ALLOWED_KEYS = frozenset({"architecture", "search_metrics", "train_results", "catalog"})
HIDDEN_KEY_MARKERS = ("hidden", "test", "solution", "expected", "answer", "gold")


class PatchRejected(ValueError):
    pass


@dataclass
class MetaBudget:
    """Budget for meta-designer proposals, separate from the search budget."""

    max_proposals: int
    token_ceiling: int
    proposals_used: int = 0
    tokens_used: int = 0

    def can_afford(self, tokens: int = 0) -> bool:
        return (
            self.proposals_used < self.max_proposals
            and self.tokens_used + tokens <= self.token_ceiling
        )

    def charge(self, tokens: int = 0) -> None:
        self.proposals_used += 1
        self.tokens_used += max(tokens, 0)


@dataclass(frozen=True)
class PatchResult:
    accepted: bool
    architecture: Architecture | None
    errors: list[ArchitectureValidationError]


def _err(code: str, message: str, path: str = "") -> ArchitectureValidationError:
    return ArchitectureValidationError(code, message, path)


def parse_pointer(pointer: str) -> list[str]:
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise PatchRejected(f"invalid JSON pointer {pointer!r}")
    return [s.replace("~1", "/").replace("~0", "~") for s in pointer[1:].split("/")]


def path_allowed(pointer: Any) -> bool:
    if not isinstance(pointer, str):
        return False
    try:
        parts = parse_pointer(pointer)
    except PatchRejected:
        return False
    return bool(parts) and parts[0] in ALLOWED_ROOTS


# --- minimal RFC 6902 application (on a deep copy) ---------------------------------------------


def _index(container: list[Any], token: str, *, allow_end: bool) -> int:
    if token == "-" and allow_end:
        return len(container)
    if not token.isdigit() or (len(token) > 1 and token[0] == "0"):
        raise PatchRejected(f"invalid array index {token!r}")
    i = int(token)
    if i > len(container) or (i == len(container) and not allow_end):
        raise PatchRejected(f"array index {i} out of range")
    return i


def _walk(doc: Any, parts: list[str]) -> Any:
    cur = doc
    for tok in parts:
        if isinstance(cur, dict):
            if tok not in cur:
                raise PatchRejected(f"path component {tok!r} not found")
            cur = cur[tok]
        elif isinstance(cur, list):
            cur = cur[_index(cur, tok, allow_end=False)]
        else:
            raise PatchRejected(f"cannot descend into scalar at {tok!r}")
    return cur


def _get(doc: Any, pointer: str) -> Any:
    return _walk(doc, parse_pointer(pointer))


def _add(doc: Any, pointer: str, value: Any) -> None:
    parts = parse_pointer(pointer)
    parent = _walk(doc, parts[:-1])
    tok = parts[-1]
    if isinstance(parent, dict):
        parent[tok] = value
    elif isinstance(parent, list):
        parent.insert(_index(parent, tok, allow_end=True), value)
    else:
        raise PatchRejected(f"cannot add into scalar at {pointer!r}")


def _remove(doc: Any, pointer: str) -> Any:
    parts = parse_pointer(pointer)
    parent = _walk(doc, parts[:-1])
    tok = parts[-1]
    if isinstance(parent, dict):
        if tok not in parent:
            raise PatchRejected(f"path {pointer!r} not found")
        return parent.pop(tok)
    if isinstance(parent, list):
        return parent.pop(_index(parent, tok, allow_end=False))
    raise PatchRejected(f"cannot remove from scalar at {pointer!r}")


def _apply_op(doc: dict[str, Any], op: Mapping[str, Any]) -> None:
    kind = op["op"]
    path = op["path"]
    if kind in ("add", "replace", "test") and "value" not in op:
        raise PatchRejected(f"{kind} requires 'value'")
    if kind == "add":
        _add(doc, path, copy.deepcopy(op["value"]))
    elif kind == "remove":
        _remove(doc, path)
    elif kind == "replace":
        _get(doc, path)
        _remove(doc, path)
        _add(doc, path, copy.deepcopy(op["value"]))
    elif kind == "test":
        if _get(doc, path) != op["value"]:
            raise PatchRejected(f"test failed at {path!r}")
    elif kind in ("move", "copy"):
        src = op.get("from")
        if not isinstance(src, str):
            raise PatchRejected(f"{kind} requires 'from'")
        value = _remove(doc, src) if kind == "move" else copy.deepcopy(_get(doc, src))
        _add(doc, path, value)


def _screen(patch: Any) -> list[ArchitectureValidationError]:
    errors: list[ArchitectureValidationError] = []
    if not isinstance(patch, list) or not patch:
        return [_err("patch_malformed", "patch must be a non-empty list of operations")]
    for i, op in enumerate(patch):
        where = f"patch[{i}]"
        if not isinstance(op, dict) or op.get("op") not in SUPPORTED_OPS:
            errors.append(_err("patch_malformed", "unsupported or malformed operation", where))
            continue
        if not isinstance(op.get("path"), str):
            errors.append(_err("patch_malformed", "operation needs a string 'path'", where))
            continue
        if not path_allowed(op["path"]):
            errors.append(
                _err("patch_path_denied", f"path {op['path']!r} is not modifiable", where)
            )
        if op["op"] in ("move", "copy") and not path_allowed(op.get("from")):
            errors.append(
                _err("patch_path_denied", f"source {op.get('from')!r} is not modifiable", where)
            )
    return errors


def _protected(arch_dict: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in arch_dict.items() if k not in ALLOWED_ROOTS}


def validate_patch(
    base: Architecture,
    patch: Any,
    catalog: Catalog,
    experiment_limits: Limits,
    budget: MetaBudget | None = None,
    *,
    tokens: int = 0,
) -> PatchResult:
    """Validate and apply `patch`. The result architecture is set only when accepted.

    A proposal consumes meta budget whether or not it is accepted.
    """
    if budget is not None:
        if not budget.can_afford(tokens):
            return PatchResult(
                False, None, [_err("meta_budget_exhausted", "meta-designer budget exhausted")]
            )
        budget.charge(tokens)
    errors = _screen(patch)
    if errors:
        return PatchResult(False, None, errors)

    original = base.model_dump(by_alias=True, mode="json")
    doc = copy.deepcopy(original)
    try:
        for op in patch:
            _apply_op(doc, op)
    except (PatchRejected, KeyError, TypeError) as exc:
        return PatchResult(False, None, [_err("patch_apply_failed", str(exc))])

    if _protected(doc) != _protected(original):
        return PatchResult(
            False, None, [_err("patch_protected_changed", "protected state was modified")]
        )
    try:
        patched = Architecture.model_validate(doc)
    except ValidationError as exc:
        return PatchResult(False, None, [_err("patch_schema_invalid", str(exc))])
    problems = validate(patched, catalog, experiment_limits)
    if problems:
        return PatchResult(False, None, problems)
    return PatchResult(True, patched, [])


def meta_context(context: Mapping[str, Any]) -> dict[str, Any]:
    """Build the Meta_Agent input: allowlisted keys only, never hidden-solution material."""
    out: dict[str, Any] = {}
    for key, value in context.items():
        if key in CONTEXT_ALLOWED_KEYS:
            out[key] = copy.deepcopy(value)
        elif any(m in str(key).lower() for m in HIDDEN_KEY_MARKERS):
            raise PatchRejected(f"meta context may not include {key!r}")
    return out
