from cli_agentic_society.evaluator.kpis import (
    cost_per_success,
    costs_by_currency,
    latency_percentile,
    measurement_coverage,
    success_rate,
    total_cost,
)


def test_success_rate_counts_missing_tasks():
    assert success_rate(3, 10) == 0.3
    assert success_rate(0, 0) is None


def test_cost_per_success_null_on_zero_successes():
    assert cost_per_success(5.0, 0) is None
    assert cost_per_success(6.0, 3) == 2.0


def test_latency_includes_timeouts():
    assert latency_percentile([1.0, 2.0, 3.0, 100.0], 50) == 2.5
    assert latency_percentile([], 95) is None


def test_coverage():
    assert measurement_coverage(3, 4) == 0.75


def test_currencies_never_summed():
    costs = [(1.0, "USD"), (2.0, "EUR"), (3.0, "USD"), (None, "USD")]
    assert costs_by_currency(costs) == {"USD": 4.0, "EUR": 2.0}
    assert total_cost(costs) == (None, None)
    assert total_cost([(1.0, "USD"), (2.0, "USD")]) == (3.0, "USD")
