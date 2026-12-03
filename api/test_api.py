"""Focused API adapter check using synthetic events and a temporary database."""

import os
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException


ROOT = Path(__file__).resolve().parents[1]


class ReviewerEndpoint(unittest.TestCase):
    def test_override_separates_concurrency_token_from_audit_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            os.environ["REPLAY_DB"] = str(Path(directory) / "events.sqlite")
            from api import main

            main.DB = Path(os.environ["REPLAY_DB"])
            main.engine("import", str(ROOT / "sample" / "events.json"))
            change = main.Override(
                expectedSequence=8,
                criterionId="database",
                status="needs_review",
                reason="Check the isolation level",
                evidenceRefs=["ada-db"],
                reviewer="Test reviewer",
            )
            event = main.override("backend-engineer", "ada-rivera", change)
            self.assertEqual(event["sequence"], 9)
            self.assertNotIn("expectedSequence", event["payload"])
            with self.assertRaises(HTTPException) as rejected:
                main.override("backend-engineer", "ada-rivera", change)
            self.assertEqual(rejected.exception.status_code, 400)
            self.assertIn("History changed", rejected.exception.detail)
            self.assertEqual(len(main.events("backend-engineer", "ada-rivera")), 9)


if __name__ == "__main__":
    unittest.main()
