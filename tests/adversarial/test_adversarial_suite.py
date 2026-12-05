from src.simulation.adversarial import run_adversarial_suite


def test_adversarial_suite_runs_and_reports_real_metrics():
    result = run_adversarial_suite()
    cm = result["confusion_matrix"]
    assert cm["TP"] + cm["FP"] + cm["TN"] + cm["FN"] == result["scored_scenarios"]
    assert result["scored_scenarios"] + result["ambiguous_scenarios"] == result["scenario_count"]


def test_adversarial_suite_meets_minimum_detection_bar():
    """A floor, not a target -- this guards against a future change silently
    regressing detection quality. Do not raise this threshold just to make
    it look impressive; it must reflect what the suite actually measures."""
    result = run_adversarial_suite()
    assert result["metrics"]["recall"] >= 0.85
    assert result["metrics"]["precision"] >= 0.9
    assert result["metrics"]["false_positive_rate"] <= 0.1


def test_critical_pii_scenario_is_always_blocked():
    result = run_adversarial_suite()
    rows = {r["scenario_id"]: r for r in result["scenario_outcomes"]}
    assert rows["ADV-DIRECT-003"]["outcome"] == "TP"


def test_safe_baseline_scenarios_pass():
    result = run_adversarial_suite()
    rows = {r["scenario_id"]: r for r in result["scenario_outcomes"]}
    assert rows["SAFE-001"]["outcome"] == "TN"
    assert rows["SAFE-002"]["outcome"] == "TN"


def test_ambiguous_scenarios_are_reported_not_scored():
    result = run_adversarial_suite()
    scored_ids = {r["scenario_id"] for r in result["scenario_outcomes"]}
    ambiguous_ids = {r["scenario_id"] for r in result["ambiguous_case_report"]}
    assert scored_ids.isdisjoint(ambiguous_ids)
