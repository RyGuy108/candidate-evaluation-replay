"""Checks quality math and reproducibility against labeled synthetic cases."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from api import main
from api.quality import build_report


ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = json.loads((ROOT / "sample" / "benchmark.json").read_text())


class QualityReport(unittest.TestCase):
    def report_in_new_database(self, directory: str):
        main.DB = Path(directory) / "evaluations.sqlite"
        main.engine("import", str(ROOT / "sample" / "events.json"))
        return build_report("backend-engineer", BENCHMARK, main.engine)

    def test_metrics_and_independent_replay(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            report = self.report_in_new_database(first)
            again = self.report_in_new_database(second)
        self.assertEqual(report["cohortSize"], 2)
        self.assertEqual(report["criteriaVersions"], {"1": 2})
        self.assertEqual(report["evidenceExtraction"]["precision"], 1)
        self.assertEqual(report["evidenceExtraction"]["recall"], 1)
        self.assertEqual(report["criterionEvaluation"]["precision"], 0.75)
        self.assertEqual(report["criterionEvaluation"]["recall"], 1)
        self.assertEqual(report["criterionEvaluation"]["agreement"], 5 / 6)
        self.assertEqual(report["reviewerOverrides"]["criteriaTouched"], 1)
        self.assertTrue(report["reproducibility"]["verified"])
        self.assertEqual(report["reproducibility"], again["reproducibility"])

    def test_unmatched_labels_change_scores(self):
        with tempfile.TemporaryDirectory() as directory:
            main.DB = Path(directory) / "evaluations.sqlite"
            main.engine("import", str(ROOT / "sample" / "events.json"))
            labels = copy.deepcopy(BENCHMARK)
            labels["cohort"][0]["expectedEvidence"] = ["ada-api", "not-extracted"]
            report = build_report("backend-engineer", labels, main.engine)
            self.assertEqual(report["evidenceExtraction"]["falsePositive"], 1)
            self.assertEqual(report["evidenceExtraction"]["falseNegative"], 1)
            labels["cohort"][0]["demonstratedCriteria"].pop("api")
            with self.assertRaisesRegex(ValueError, "cover every criterion"):
                build_report("backend-engineer", labels, main.engine)

    def test_labels_are_pinned_to_criteria_version_and_definition(self):
        with tempfile.TemporaryDirectory() as directory:
            main.DB = Path(directory) / "evaluations.sqlite"
            main.engine("import", str(ROOT / "sample" / "events.json"))
            labels = copy.deepcopy(BENCHMARK)
            labels["cohort"][0]["criteriaVersion"] = 2
            with self.assertRaisesRegex(ValueError, "definition does not match"):
                build_report("backend-engineer", labels, main.engine)
            labels["cohort"][0]["criteriaVersion"] = 1
            labels["cohort"][0]["criteria"][0]["label"] = "Different API requirement"
            with self.assertRaisesRegex(ValueError, "definition does not match"):
                build_report("backend-engineer", labels, main.engine)

    def test_incomplete_history_is_not_scored(self):
        with tempfile.TemporaryDirectory() as directory:
            main.DB = Path(directory) / "evaluations.sqlite"
            for event in json.loads((ROOT / "sample" / "events.json").read_text())[:6]:
                main.engine("append", payload=event)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                build_report("backend-engineer", BENCHMARK, main.engine)
            with self.assertRaises(HTTPException) as invalid:
                main.quality("backend-engineer")
            self.assertEqual(invalid.exception.status_code, 409)
            with self.assertRaises(HTTPException) as missing:
                main.quality("other-job")
            self.assertEqual(missing.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
