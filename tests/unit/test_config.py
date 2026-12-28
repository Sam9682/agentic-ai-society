from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cli_agentic_society.config import ConfigError, load_config, load_policy
from cli_agentic_society.enums import EnforcementMode, ExitCode, RuntimeMode
from cli_agentic_society.ids import new_id, parse_iso, to_iso, utc_now, utc_now_iso

ROOT = Path(__file__).resolve().parents[2]


def test_exit_codes():
    assert [int(c) for c in ExitCode] == [0, 2, 3, 4, 5, 6]


def test_shipped_example_loads():
    cfg = load_config(ROOT / "config" / "local.example.yaml")
    assert cfg.runtime is RuntimeMode.MOCK
    assert cfg.policy.mode is EnforcementMode.STRICT
    assert cfg.resolve_model("mock-small").backend == "mock"


def test_strict_policy_loads():
    assert load_policy(ROOT / "config" / "policies" / "strict.yaml").name == "strict"


def test_runtime_override_and_required(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("policy: {name: x, max_total_tokens: 5}\n")
    with pytest.raises(ConfigError):
        load_config(p)
    assert load_config(p, runtime="real").runtime is RuntimeMode.REAL


def test_unsafe_yaml_tag_rejected(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("runtime: !!python/object/apply:os.system ['x']\n")
    with pytest.raises(ConfigError):
        load_config(p)


def test_unknown_field_and_model_ref(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("runtime: mock\nbogus: 1\npolicy: {name: x, max_total_tokens: 5}\n")
    with pytest.raises(ConfigError):
        load_config(p)


@given(st.text(alphabet="abcdefghij", min_size=1, max_size=10))
def test_ids_opaque_and_unique(prefix):
    a, b = new_id(prefix), new_id(prefix)
    assert a != b and a.startswith(prefix + "_")


def test_time_roundtrip():
    s = utc_now_iso()
    assert s.endswith("Z")
    assert to_iso(parse_iso(s)) == s
    with pytest.raises(ValueError):
        to_iso(utc_now().replace(tzinfo=None))
