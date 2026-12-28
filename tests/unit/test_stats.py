from cli_agentic_society.evaluator.stats import classify_gain, paired_bootstrap


def test_identical_arms_interval_contains_zero():
    a = {"t1": [0.0, 1.0], "t2": [1.0], "t3": [0.0]}
    r = paired_bootstrap(a, a, n_resamples=200, seed=1)
    assert r.ci_low <= 0 <= r.ci_high


def test_constant_shift_and_determinism():
    a = {f"t{i}": [i % 2, 1.0] for i in range(6)}
    b = {k: [v + 0.25 for v in vs] for k, vs in a.items()}
    r1 = paired_bootstrap(b, a, n_resamples=200, seed=3)
    r2 = paired_bootstrap(b, a, n_resamples=200, seed=3)
    assert r1 == r2
    assert abs(r1.ci_low - 0.25) < 1e-9 and abs(r1.ci_high - 0.25) < 1e-9


def test_stratified_runs():
    a = {"x": [1.0], "y": [0.0], "z": [1.0]}
    b = {"x": [0.0], "y": [0.0], "z": [0.0]}
    r = paired_bootstrap(a, b, n_resamples=100, seed=2, strata={"x": "s", "y": "s", "z": "u"})
    assert r.n_tasks == 3


def test_classify_gain():
    assert classify_gain((0.02, 0.1), True, 1.0, 1.0, mean_diff=0.06) == "robust"
    assert classify_gain((-0.01, 0.1), True, 1.0, 1.0) == "inconclusive"
    assert classify_gain((0.02, 0.1), False, 1.0, 1.0) == "inconclusive"
    assert classify_gain((0.01, 0.03), True, 1.0, 1.0) == "exploratory"
    assert classify_gain((0.04, 0.1), True, 1.0, 1.5) == "exploratory"
