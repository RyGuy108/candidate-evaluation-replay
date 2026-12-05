"""Synthetic, label-backed quality report over pinned evaluation histories."""

import hashlib
import json
from collections.abc import Callable


def digest(value: object) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def scores(true_positive: int, false_positive: int, false_negative: int) -> dict:
    predicted = true_positive + false_positive
    expected = true_positive + false_negative
    return {
        "truePositive": true_positive,
        "falsePositive": false_positive,
        "falseNegative": false_negative,
        "precision": true_positive / predicted if predicted else None,
        "recall": true_positive / expected if expected else None,
    }


def build_report(job_id: str, benchmark: dict, read: Callable[..., object]) -> dict:
    if benchmark.get("jobId") != job_id:
        raise ValueError("No benchmark labels exist for this job")
    cohort = benchmark.get("cohort")
    if not isinstance(cohort, list) or not cohort:
        raise ValueError("Benchmark cohort is empty")

    evidence_tp = evidence_fp = evidence_fn = 0
    criterion_tp = criterion_fp = criterion_fn = correct = total = 0
    override_events = 0
    overridden = set()
    versions = {}
    reproducibility = []
    seen_candidates = set()

    for case in cohort:
        candidate_id = case["candidateId"]
        if candidate_id in seen_candidates:
            raise ValueError("Benchmark candidate is duplicated")
        seen_candidates.add(candidate_id)
        history = read("history", job_id, candidate_id)
        if not history:
            raise ValueError(f"No history for benchmark candidate {candidate_id}")
        sequence = history[-1]["sequence"]
        state = read("state", job_id, candidate_id, str(sequence))
        repeated = read("state", job_id, candidate_id, str(sequence))
        if state is None or repeated is None:
            raise ValueError(f"No replay state for {candidate_id}")
        if case.get("criteriaVersion") != state["criteriaVersion"] or case.get("criteria") != state["criteria"]:
            raise ValueError(f"Benchmark criteria definition does not match {candidate_id}")
        if versions and str(state["criteriaVersion"]) not in versions:
            raise ValueError("A benchmark cannot pool different criteria versions")

        expected_criteria = case["demonstratedCriteria"]
        criteria = {item["id"] for item in state["criteria"]}
        if set(expected_criteria) != criteria or any(type(v) is not bool for v in expected_criteria.values()):
            raise ValueError(f"Benchmark labels do not cover every criterion for {candidate_id}")
        if not state["completed"] or set(state["findings"]) != criteria:
            raise ValueError(f"Evaluation is incomplete for {candidate_id}")

        expected_evidence = set(case["expectedEvidence"])
        if len(expected_evidence) != len(case["expectedEvidence"]):
            raise ValueError(f"Duplicate expected evidence for {candidate_id}")
        actual_evidence = set(state["evidence"])
        evidence_tp += len(actual_evidence & expected_evidence)
        evidence_fp += len(actual_evidence - expected_evidence)
        evidence_fn += len(expected_evidence - actual_evidence)

        for criterion_id, expected in expected_criteria.items():
            predicted = state["findings"][criterion_id]["ai"]["status"] in {"strong", "partial"}
            correct += predicted == expected
            total += 1
            criterion_tp += predicted and expected
            criterion_fp += predicted and not expected
            criterion_fn += not predicted and expected

        overrides = [event for event in history if event["type"] == "reviewer_override"]
        override_events += len(overrides)
        overridden.update((candidate_id, event["payload"]["criterionId"]) for event in overrides)
        version = state["criteriaVersion"]
        versions[str(version)] = versions.get(str(version), 0) + 1
        logical_history = [{key: value for key, value in event.items() if key != "timestampMs"}
                           for event in history]
        reproducibility.append({
            "candidateId": candidate_id,
            "historySha256": digest(logical_history),
            "stateSha256": digest(state),
            "verified": state == repeated,
        })

    return {
        "scope": "synthetic-label-benchmark",
        "jobId": job_id,
        "cohortSize": len(cohort),
        "criteriaVersions": versions,
        "evidenceExtraction": scores(evidence_tp, evidence_fp, evidence_fn),
        "criterionEvaluation": {
            **scores(criterion_tp, criterion_fp, criterion_fn),
            "agreement": correct / total,
            "labeledCriteria": total,
        },
        "reviewerOverrides": {
            "events": override_events,
            "criteriaTouched": len(overridden),
            "evaluatedCriteria": total,
            "rate": len(overridden) / total,
        },
        "reproducibility": {
            "verified": all(item["verified"] for item in reproducibility),
            "candidates": reproducibility,
        },
        "unavailable": {
            "processingTime": "Submission/import timestamps do not measure actual processing time.",
            "pipelineFailureRate": "The demo records completed histories, not all processing attempts.",
            "evaluationConsistency": "Recorded-event replay is reproducible; repeated model evaluations are not available.",
        },
    }
