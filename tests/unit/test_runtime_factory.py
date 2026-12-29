"""build_runtime_factory: validation, no mock fallback, CAO adapter wiring."""
from __future__ import annotations

from pathlib import Path

import pytest

from cli_agentic_society.config import Config, ConfigError, load_config
from cli_agentic_society.data import AUDIT_PATH
from cli_agentic_society.runtime.audit import load_audit
from cli_agentic_society.runtime.cao import CaoRuntime
from cli_agentic_society.runtime.factory import build_runtime_factory
from cli_agentic_society.runtime.selection import select_backend

ROOT = Path(__file__).parents[2]
AUDIT_PATH = AUDIT_PATH
POLICY = {"name": "p", "mode": "observational", "max_total_tokens": 1000}


def _cfg(cao: dict | None) -> Config:
    data = {"runtime": "real", "policy": POLICY, "models": {}}
    if cao is not None:
        data["cao"] = cao
    return Config.model_validate(data)


GOOD = {"provider": "prov", "profiles": {"solver": "cas-solver"}}


def _call(cfg, env, audit=None):
    audit = audit or load_audit(AUDIT_PATH)
    return build_runtime_factory(cfg, env=env, audit=audit)(select_backend(cfg, audit))


def test_missing_cao_section():
    with pytest.raises(ConfigError, match="cao"):
        _call(_cfg(None), {"CAO_BASE_URL": "http://h"})


@pytest.mark.parametrize("url", [None, "", "ftp://h", "file:///etc/passwd", "http://"])
def test_bad_url(url):
    env = {} if url is None else {"CAO_BASE_URL": url}
    with pytest.raises(ConfigError, match="CAO_BASE_URL"):
        _call(_cfg(GOOD), env)


def test_builds_cao_runtime():
    audit = load_audit(AUDIT_PATH)
    cfg = _cfg(GOOD)
    factory = build_runtime_factory(
        cfg, env={"CAO_BASE_URL": "http://127.0.0.1:9889", "CAO_API_TOKEN": "t"}, audit=audit
    )
    rt = factory(select_backend(cfg, audit))
    assert isinstance(rt, CaoRuntime)


def test_example_config_loads(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(
        "runtime: real\npolicy:\n  name: p\n  mode: observational\n  max_total_tokens: 10\n"
        "cao:\n  provider: x\n  profiles: {a: b}\n"
    )
    assert load_config(p).cao is not None
