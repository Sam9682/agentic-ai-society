import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cli_agentic_society.bench.splits import FreezeError, FreezeGate
from cli_agentic_society.search.ranking import (
    ScoredCandidate,
    build_archive,
    dominates,
    freeze_selection,
    is_eligible,
    rank,
    shortlist,
)


def mk(h, method="random", s=0.5, c=1.0, p=1.0, n=2, e=1, v=0, ok=True):
    return ScoredCandidate(h, method, s, c, p, n, e, v, ok)


def test_ordering_and_tiebreaks():
    cs = [mk("b"), mk("a"), mk("c", n=1, e=0), mk("d", s=0.9), mk("e", c=0.5)]
    assert [c.candidate_hash for c in rank(cs)] == ["d", "e", "c", "a", "b"]


def test_exclusions():
    cs = [mk("a", v=1), mk("b", ok=False), mk("c")]
    assert [c.candidate_hash for c in rank(cs)] == ["c"]
    assert not is_eligible(cs[0])


def test_shortlist_three_per_method():
    cs = [mk(f"r{i}", "random", s=i / 10) for i in range(5)] + [mk("e1", "evo")]
    sl = shortlist(cs)
    assert [c.candidate_hash for c in sl if c.method == "random"] == ["r4", "r3", "r2"]
    assert len(sl) == 4


def test_freeze_written_before_test_access(tmp_path):
    gate = FreezeGate(tmp_path)
    with pytest.raises(FreezeError):
        gate.load()
    data = freeze_selection(gate, [mk("a"), mk("b", s=0.9)], search_cost={"tokens": 10})
    saved = json.loads((tmp_path / "freeze.json").read_text())
    assert saved["selected_configurations"] == ["b"] == data["selected_configurations"]
    assert saved["rules"]["shortlist"]["per_method"] == 3


cand = st.builds(
    ScoredCandidate,
    st.text("abcdef", min_size=1, max_size=3),
    st.sampled_from(["random", "evo"]),
    st.integers(0, 3).map(lambda x: x / 3),
    st.integers(0, 3).map(float),
    st.integers(0, 3).map(float),
    st.integers(1, 3),
    st.integers(0, 3),
    st.integers(0, 1),
    st.booleans(),
)


@given(st.lists(cand, max_size=15))
def test_ranking_and_archive_properties(cs):
    """**Validates: Requirements 13.7, 13.8, 13.9**"""
    ranked = rank(cs)
    keys = [
        (-c.success, c.mean_cost, c.p95_latency, c.n_nodes + c.n_edges, c.candidate_hash)
        for c in ranked
    ]
    assert keys == sorted(keys)
    arch = build_archive(cs)
    for a in arch:
        assert not any(dominates(b, a) for b in arch if b is not a)
    members = {a.candidate_hash for a in arch}
    for c in ranked:
        if c.candidate_hash not in members:
            assert any(dominates(a, c) for a in arch)
