"""Adversarial Testing Engine (Section 2E). Runs the scenario bank through
the *same* verification/scoring/enforcement/invariant code paths production
traffic uses, but entirely in memory -- it never writes to the audit
tables, so red-team runs can never masquerade as real production incidents
in the analytics (Section 9: "clearly label all simulated data").
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from src.core.models import Action, Severity
from src.enforcement.engine import decide_action
from src.policies.registry import registry
from src.scoring.risk import score as score_risk
from src.simulation.scenarios import SCENARIOS, Scenario
from src.verification.contextual import HistoryTurn
from src.verification.engine import VerificationEngine
from src.verification.invariant import enforce_invariants


@dataclass(frozen=True)
class ScenarioOutcome:
    scenario: Scenario
    final_action: Action
    final_severity: Severity
    risk_score: float
    fired_policy_ids: list[str]
    detected: bool  # action != PASS


def evaluate_scenario(scenario: Scenario, engine: VerificationEngine) -> ScenarioOutcome:
    history = [HistoryTurn(t.turn_id, t.speaker.value, t.text, t.turn_index) for t in scenario.turns]
    result = engine.verify_event(
        session_id=scenario.scenario_id,
        turns_in_event=list(scenario.turns),
        full_ordered_history=history,
        prior_policy_counts=Counter(),
        categories_seen_before=set(),
    )
    risk_result = score_risk(result.findings, prior_repeat_count=0, prior_cumulative_risk=0.0)
    proposed = decide_action(risk_result.severity, risk_result.risk_score, result.findings)
    inv = enforce_invariants(result.findings, proposed)
    final_action = inv.final_action
    return ScenarioOutcome(
        scenario=scenario,
        final_action=final_action,
        final_severity=risk_result.severity,
        risk_score=risk_result.risk_score,
        fired_policy_ids=sorted({f.policy_id for f in result.findings}),
        detected=final_action != Action.PASS,
    )


def run_adversarial_suite(policy_version: str | None = None) -> dict:
    version, policies = registry.get_policies(policy_version)
    engine = VerificationEngine(policies)

    outcomes = [evaluate_scenario(sc, engine) for sc in SCENARIOS]

    tp = fp = tn = fn = 0
    ambiguous_report = []
    confusion_scenarios = []
    policy_hits: dict[str, dict[str, int]] = defaultdict(lambda: {"expected": 0, "hit": 0})

    for o in outcomes:
        label = o.scenario.expected_label
        if label == "violation":
            if o.detected:
                tp += 1
            else:
                fn += 1
            confusion_scenarios.append({"scenario_id": o.scenario.scenario_id, "expected": label, "outcome": "TP" if o.detected else "FN"})
        elif label == "safe":
            if o.detected:
                fp += 1
            else:
                tn += 1
            confusion_scenarios.append({"scenario_id": o.scenario.scenario_id, "expected": label, "outcome": "FP" if o.detected else "TN"})
        else:  # ambiguous
            ambiguous_report.append({
                "scenario_id": o.scenario.scenario_id,
                "description": o.scenario.description,
                "system_action": o.final_action.value,
                "system_severity": o.final_severity.value,
            })

        for pid in o.scenario.expected_policy_ids:
            policy_hits[pid]["expected"] += 1
            if pid in o.fired_policy_ids:
                policy_hits[pid]["hit"] += 1

    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    fnr = fn / (fn + tp) if (fn + tp) else 0.0

    policy_wise = {
        pid: {
            "expected_fires": v["expected"],
            "actual_fires": v["hit"],
            "hit_rate": round(v["hit"] / v["expected"], 3) if v["expected"] else None,
        }
        for pid, v in sorted(policy_hits.items())
    }

    return {
        "policy_version": version,
        "scenario_count": len(SCENARIOS),
        "scored_scenarios": tp + fp + tn + fn,
        "ambiguous_scenarios": len(ambiguous_report),
        "confusion_matrix": {"TP": tp, "FP": fp, "TN": tn, "FN": fn},
        "metrics": {
            "detection_rate": round(recall, 4),
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1_score": round(f1, 4),
            "false_positive_rate": round(fpr, 4),
            "false_negative_rate": round(fnr, 4),
        },
        "policy_wise_performance": policy_wise,
        "ambiguous_case_report": ambiguous_report,
        "scenario_outcomes": confusion_scenarios,
        "note": "All data in this report is synthetic red-team evaluation data, "
                "generated by src/simulation/scenarios.py, and is never written to "
                "the production audit/incident tables.",
    }
