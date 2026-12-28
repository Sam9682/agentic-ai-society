"""Architecture loader and canonical SHA256 hash (Requirements 3.1, 3.2)."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from cli_agentic_society.domain.architecture import Architecture
from cli_agentic_society.domain.lineage import Lineage


class ArchitectureLoadError(ValueError):
    """Raised when an architecture file cannot be read, parsed or validated."""


def _parse_text(text: str, suffix: str) -> Any:
    try:
        if suffix == ".json":
            return json.loads(text)
        return yaml.safe_load(text)  # never yaml.load: no arbitrary object construction
    except (yaml.YAMLError, json.JSONDecodeError) as exc:
        raise ArchitectureLoadError(f"invalid {suffix or 'yaml'} document: {exc}") from exc


def load_data(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if p.suffix.lower() not in {".yaml", ".yml", ".json"}:
        raise ArchitectureLoadError(f"unsupported architecture file extension: {p.suffix!r}")
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ArchitectureLoadError(f"cannot read {p}: {exc}") from exc
    data = _parse_text(text, p.suffix.lower())
    if not isinstance(data, dict):
        raise ArchitectureLoadError(f"{p}: top-level document must be a mapping")
    return data


def parse_architecture(data: dict[str, Any]) -> Architecture:
    try:
        return Architecture.model_validate(data)
    except ValidationError as exc:
        raise ArchitectureLoadError(str(exc)) from exc


def load(path: str | Path) -> Architecture:
    """Load a YAML or JSON file into a validated Architecture model."""
    return parse_architecture(load_data(path))


def load_lineage(data: dict[str, Any] | None) -> Lineage:
    """Build a Lineage from an optional mapping (e.g. a ``lineage`` section)."""
    try:
        return Lineage.model_validate(data or {})
    except ValidationError as exc:
        raise ArchitectureLoadError(str(exc)) from exc


def _normalize(value: Any) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite number cannot be canonicalized")
        # 1.0 and 1 hash identically; -0.0 becomes 0.
        return int(value) if value == int(value) else value
    if isinstance(value, dict):
        return {str(k): _normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    raise TypeError(f"unsupported type for canonical JSON: {type(value).__name__}")


def canonical_json(arch: Architecture | dict[str, Any]) -> bytes:
    """Sorted keys, no insignificant whitespace, UTF-8, normalized numbers."""
    data = arch.model_dump(mode="json", by_alias=True) if isinstance(arch, Architecture) else arch
    return json.dumps(
        _normalize(data),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def canonical_hash(arch: Architecture | dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(arch)).hexdigest()
