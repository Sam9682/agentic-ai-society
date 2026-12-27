"""Unit tests for the architecture loader, canonical JSON and hash."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from cli_agentic_society.domain.lineage import Lineage
from cli_agentic_society.registry.loader import (
    ArchitectureLoadError,
    canonical_hash,
    canonical_json,
    load,
    load_lineage,
)

DOC = """
schema_version: 1
id: a0
version: "0.1.0"
family: single
model_ref: m
entrypoints: [solve]
outputs: [final]
limits: {max_nodes: 2, max_steps: 4, max_revision_rounds: 0, total_tokens: 1000,
  max_llm_calls: 2, timeout_ms: 1000, max_parallel_agents: 1}
nodes:
  - {id: solve, kind: agent, role: solver, skills: [solver], params: {t: 1.0}}
edges: []
coordination: {kind: single}
"""


def _write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_yaml_and_json_load_to_same_hash(tmp_path: Path) -> None:
    y = _write(tmp_path, "a.yaml", DOC)
    j = _write(tmp_path, "a.json", json.dumps(yaml.safe_load(DOC), indent=4))
    assert canonical_hash(load(y)) == canonical_hash(load(j))
    assert canonical_hash(load(y)).startswith("sha256:")


def test_canonical_json_is_compact_sorted_and_normalizes_numbers(tmp_path: Path) -> None:
    arch = load(_write(tmp_path, "a.yaml", DOC))
    out = canonical_json(arch).decode("utf-8")
    assert " " not in out.replace("a0", "")
    assert '"params":{"t":1}' in out and '"t":1.0' not in out
    keys = list(json.loads(out))
    assert keys == sorted(keys)


def test_key_order_and_explicit_defaults_do_not_change_hash(tmp_path: Path) -> None:
    data = yaml.safe_load(DOC)
    reordered = dict(reversed(list(data.items())))
    assert canonical_hash(data) == canonical_hash(reordered)
    a = load(_write(tmp_path, "a.yaml", DOC))
    data["description"] = ""
    b = load(_write(tmp_path, "b.yaml", yaml.safe_dump(data)))
    assert canonical_hash(a) == canonical_hash(b)


def test_content_change_changes_hash(tmp_path: Path) -> None:
    a = load(_write(tmp_path, "a.yaml", DOC))
    b = load(_write(tmp_path, "b.yaml", DOC.replace("total_tokens: 1000", "total_tokens: 1001")))
    assert canonical_hash(a) != canonical_hash(b)


def test_non_ascii_is_utf8_not_escaped(tmp_path: Path) -> None:
    arch = load(_write(tmp_path, "a.yaml", DOC.replace("family: single", "family: résumé")))
    assert "résumé".encode() in canonical_json(arch)


def test_safe_load_rejects_python_tags(tmp_path: Path) -> None:
    p = _write(tmp_path, "evil.yaml", "x: !!python/object/apply:os.system ['echo hi']\n")
    with pytest.raises(ArchitectureLoadError):
        load(p)


def test_load_errors(tmp_path: Path) -> None:
    with pytest.raises(ArchitectureLoadError):
        load(tmp_path / "missing.yaml")
    with pytest.raises(ArchitectureLoadError):
        load(_write(tmp_path, "a.txt", DOC))
    with pytest.raises(ArchitectureLoadError):
        load(_write(tmp_path, "list.yaml", "- 1\n"))
    with pytest.raises(ArchitectureLoadError):
        load(_write(tmp_path, "bad.json", "{"))
    with pytest.raises(ArchitectureLoadError):
        load(_write(tmp_path, "inv.yaml", DOC.replace("total_tokens: 1000", "total_tokens: 0")))


def test_non_finite_numbers_rejected() -> None:
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


def test_lineage_fields_and_hash_independence(tmp_path: Path) -> None:
    lin = load_lineage(
        {
            "parents": ["sha256:abc"],
            "mutation": {"operator": "add_node", "params": {"node": "critic"}},
            "seed": 7,
            "generation": 2,
            "skill_versions": {"solver": "1.0.0"},
            "policy_versions": {"strict": "1"},
        }
    )
    assert lin.generation == 2 and lin.mutation is not None
    assert load_lineage(None) == Lineage()
    with pytest.raises(ArchitectureLoadError):
        load_lineage({"generation": -1})
