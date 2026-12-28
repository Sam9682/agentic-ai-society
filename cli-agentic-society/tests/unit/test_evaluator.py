from __future__ import annotations

import os

import pytest

from cli_agentic_society.bench.generators import generate_tasks
from cli_agentic_society.bench.splits import FreezeError, FreezeGate
from cli_agentic_society.evaluator.core import Evaluator, HiddenStore, worker_feedback
from cli_agentic_society.evaluator.sandbox import SandboxLimits, run_python_tests


@pytest.fixture
def setup(tmp_path):
    agent = tmp_path / "runs"
    agent.mkdir()
    store = HiddenStore(tmp_path / "hidden", agent_volumes=[agent])
    tasks = {f: generate_tasks(f, 1, 7, 2) for f in ("logic", "python", "planning", "cloud")}
    for ts in tasks.values():
        for t in ts:
            store.save(t)
    return store, tasks, tmp_path


def test_hidden_store_rejects_agent_volume(tmp_path):
    from cli_agentic_society.storage.secure import SecureDirError

    with pytest.raises(SecureDirError):
        HiddenStore(tmp_path / "runs" / "h", agent_volumes=[tmp_path / "runs"])


def test_logic_and_cloud(setup):
    store, tasks, _ = setup
    ev = Evaluator(store)
    t = tasks["logic"][0]
    assert ev.evaluate(t.task_id, f"the answer is {t.hidden['answer']}").success
    assert not ev.evaluate(t.task_id, "none").success
    c = tasks["cloud"][0]
    r = ev.evaluate(c.task_id, {k: c.hidden[k] for k in ("root_cause", "fault", "remediation")})
    assert r.success and r.score == 1.0
    assert worker_feedback(r) == {"task_id": c.task_id, "evaluated": True}


def test_planning_feasibility_before_objective(setup):
    store, tasks, _ = setup
    ev = Evaluator(store)
    t = tasks["planning"][0]
    free = [0] * t.public["workers"]  # reference holds (start, end); assign workers greedily
    sched = {}
    for name, (start, end) in sorted(t.hidden["reference_schedule"].items(), key=lambda kv: kv[1]):
        w = next(i for i, f in enumerate(free) if f <= start)
        free[w] = end
        sched[name] = [start, w]
    good = ev.evaluate(t.task_id, {"schedule": sched})
    assert good.success and good.details["feasible"]
    bad = ev.evaluate(t.task_id, {k: [0, 0] for k in t.hidden["reference_schedule"]})
    if t.public["prerequisites"]:
        assert not bad.details["feasible"] and bad.score == 0.0
        assert "makespan" not in bad.details


@pytest.mark.skipif(os.name != "posix", reason="POSIX sandbox")
def test_python_sandbox(setup):
    store, tasks, _ = setup
    ev = Evaluator(store)
    t = tasks["python"][0]
    assert ev.evaluate(t.task_id, "```python\n" + t.hidden["reference_source"] + "```").success
    assert not ev.evaluate(t.task_id, "def nope(:").success


@pytest.mark.skipif(os.name != "posix", reason="POSIX sandbox")
def test_sandbox_isolation():
    tests = [{"input": 1, "expected": 1}]
    secret = "import os\ndef f(x):\n    return int('CAS_SECRET' in os.environ)\n"
    os.environ["CAS_SECRET"] = "x"
    assert run_python_tests(secret, "f", [{"input": 1, "expected": 0}]).passed == (True,)
    net = "import socket\ndef f(x):\n    socket.socket()\n    return 1\n"
    assert run_python_tests(net, "f", tests).passed == (False,)
    loop = "def f(x):\n    while True: pass\n"
    res = run_python_tests(loop, "f", tests, SandboxLimits(wall_seconds=3, cpu_seconds=1))
    assert not res.ok and res.error in ("timeout", "no_result")
    mem = "def f(x):\n    return len(bytearray(2*10**9))\n"
    assert run_python_tests(mem, "f", tests).passed == (False,)


def test_judge_is_secondary_and_test_split_gated(setup):
    store, tasks, tmp = setup
    t = tasks["logic"][0]
    ev = Evaluator(store, freeze_gate=FreezeGate(tmp / "run"), judge=lambda p, a: 0.9)
    r = ev.evaluate(t.task_id, "wrong", split="validation")
    assert not r.success and r.score == 0.0
    assert r.secondary == {"judge": "llm", "judge_id": "llm-judge", "secondary": True, "value": 0.9}
    with pytest.raises(FreezeError):
        ev.evaluate(t.task_id, "1", split="test")
    FreezeGate(tmp / "run").freeze(["cfg"])
    ev.evaluate(t.task_id, "1", split="test")
