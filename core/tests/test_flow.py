import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ENGINE = Path(sys.argv[1])
SAMPLE = Path(__file__).resolve().parents[2] / "sample" / "events.json"
sys.argv = sys.argv[:1]


class ReplayFlow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "events.sqlite"

    def tearDown(self):
        self.temp.cleanup()

    def call(self, command, *args, input=None, ok=True):
        result = subprocess.run(
            [str(ENGINE), str(self.db), command, *map(str, args)],
            input=json.dumps(input) if input is not None else None,
            text=True,
            capture_output=True,
            check=False,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def test_replay_and_restart(self):
        self.call("import", SAMPLE)
        history = self.call("history", "backend-engineer", "ada-rivera")
        self.assertEqual([e["sequence"] for e in history], list(range(1, 9)))
        before = self.call("state", "backend-engineer", "ada-rivera", 7)
        after = self.call("state", "backend-engineer", "ada-rivera")
        self.assertEqual(before["findings"]["database"]["effective"]["status"], "partial")
        self.assertEqual(after["findings"]["database"]["effective"]["status"], "needs_review")
        self.assertEqual(after["findings"]["database"]["ai"]["status"], "partial")
        self.assertEqual(len(self.call("candidates", "backend-engineer")), 2)
        self.call("import", SAMPLE)
        self.assertEqual(len(self.call("history", "backend-engineer", "ada-rivera")), 8)
        self.assertEqual(self.call("state", "backend-engineer", "ada-rivera"), after)

    def test_same_candidate_in_two_jobs_has_independent_history(self):
        self.call("import", SAMPLE)
        other = {
            "eventId": "second-job-submission",
            "candidateId": "ada-rivera",
            "jobId": "platform-engineer",
            "type": "candidate_submitted",
            "payload": {
                "candidateName": "Ada Rivera · sample",
                "roleTitle": "Platform Engineer · sample",
                "criteria": [{"id": "systems", "label": "Systems design"}],
            },
        }
        appended = self.call("append", input=other)
        self.assertEqual(appended["sequence"], 1)
        self.assertEqual(len(self.call("history", "platform-engineer", "ada-rivera")), 1)
        self.assertEqual(len(self.call("history", "backend-engineer", "ada-rivera")), 8)
        self.assertEqual(self.call("state", "platform-engineer", "ada-rivera")["roleTitle"],
                         "Platform Engineer · sample")
        self.assertEqual(len(self.call("candidates", "platform-engineer")), 1)

    def test_stale_reviewer_change_never_appends(self):
        self.call("import", SAMPLE)
        event = {
            "eventId": "review-with-sequence",
            "candidateId": "ada-rivera",
            "jobId": "backend-engineer",
            "type": "reviewer_override",
            "expectedSequence": 8,
            "payload": {
                "criterionId": "database",
                "status": "needs_review",
                "reason": "A second reviewer wants a closer look",
                "evidenceRefs": [],
                "reviewer": "Tester",
            },
        }
        self.assertEqual(self.call("append", input=event)["sequence"], 9)
        event["eventId"] = "stale-review"
        self.assertIn("History changed", self.call("append", input=event, ok=False))
        self.assertEqual(len(self.call("history", "backend-engineer", "ada-rivera")), 9)

    def test_snapshot_survives_restart_and_replays_later_events(self):
        self.call("import", SAMPLE)
        saved = self.call("snapshot", "backend-engineer", "ada-rivera", 5)
        self.assertEqual(saved["state"], self.call("state", "backend-engineer", "ada-rivera", 5))
        self.assertEqual(saved, self.call("snapshot", "backend-engineer", "ada-rivera", 5))
        self.assertEqual(self.call("restore", "backend-engineer", "ada-rivera", 5, 7),
                         self.call("state", "backend-engineer", "ada-rivera", 7))
        self.assertEqual(self.call("restore", "backend-engineer", "ada-rivera", 5),
                         self.call("state", "backend-engineer", "ada-rivera"))
        self.assertIn("precedes snapshot", self.call(
            "restore", "backend-engineer", "ada-rivera", 5, 4, ok=False))
        self.assertIn("beyond", self.call(
            "restore", "backend-engineer", "ada-rivera", 5, 999, ok=False))
        self.assertIn("beyond", self.call(
            "state", "backend-engineer", "ada-rivera", 999, ok=False))
        self.assertIn("unsigned integer", self.call(
            "snapshot", "backend-engineer", "ada-rivera", "5garbage", ok=False))
        self.assertIn("unsigned integer", self.call(
            "restore", "backend-engineer", "ada-rivera", "-1", ok=False))
        self.assertIn("Snapshot not found", self.call(
            "restore", "backend-engineer", "morgan-lee", 5, ok=False))
        self.assertIn("beyond", self.call(
            "snapshot", "backend-engineer", "ada-rivera", 99, ok=False))
        self.assertEqual(len(self.call("history", "backend-engineer", "ada-rivera")), 8)

    def test_snapshot_rows_are_immutable(self):
        self.call("import", SAMPLE)
        self.call("snapshot", "backend-engineer", "ada-rivera", 5)
        with sqlite3.connect(self.db) as conn:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                conn.execute("UPDATE evaluation_snapshots SET state='{}'")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                conn.execute("DELETE FROM evaluation_snapshots")

    def test_restore_rejects_snapshot_that_disagrees_with_history(self):
        self.call("import", SAMPLE)
        state = self.call("state", "backend-engineer", "ada-rivera", 5)
        state["completed"] = True
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                "INSERT INTO evaluation_snapshots VALUES (?, ?, ?, ?, ?)",
                ("backend-engineer", "ada-rivera", 5, "sample-ada-5", json.dumps(state)),
            )
        self.assertIn("differs from replayed history", self.call(
            "restore", "backend-engineer", "ada-rivera", 5, ok=False))

    def test_criteria_versions_keep_job_definitions_stable(self):
        self.call("import", SAMPLE)
        event = {
            "eventId": "versioned-submission",
            "candidateId": "new-candidate",
            "jobId": "backend-engineer",
            "type": "candidate_submitted",
            "payload": {
                "candidateName": "New Candidate · sample",
                "roleTitle": "Backend Engineer · sample",
                "criteriaVersion": 1,
                "criteria": [{"id": "api", "label": "Changed label"}],
            },
        }
        self.assertIn("same definition", self.call("append", input=event, ok=False))
        self.assertEqual(self.call("history", "backend-engineer", "new-candidate"), [])
        event["payload"]["criteriaVersion"] = 2
        self.assertEqual(self.call("append", input=event)["sequence"], 1)
        self.assertEqual(self.call("state", "backend-engineer", "new-candidate")["criteriaVersion"], 2)
        self.assertEqual(self.call("state", "backend-engineer", "ada-rivera")["criteriaVersion"], 1)

    def test_invalid_citation_never_appends(self):
        self.call("import", SAMPLE)
        event = {
            "eventId": "invalid-override",
            "candidateId": "morgan-lee",
            "jobId": "backend-engineer",
            "type": "reviewer_override",
            "payload": {
                "criterionId": "api",
                "status": "strong",
                "reason": "Unsupported claim",
                "evidenceRefs": ["missing-evidence"],
                "reviewer": "Tester",
            },
        }
        self.assertIn("does not exist", self.call("append", input=event, ok=False))
        self.assertEqual(len(self.call("history", "backend-engineer", "morgan-lee")), 7)

    def test_database_refuses_update_and_delete(self):
        self.call("import", SAMPLE)
        with sqlite3.connect(self.db) as conn:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                conn.execute("UPDATE evaluation_events SET event_type='x'")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                conn.execute("DELETE FROM evaluation_events")

    def test_legacy_database_is_rejected_without_modification(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE evaluation_events (candidate_id TEXT, sequence INTEGER, "
                         "UNIQUE(candidate_id, sequence))")
            conn.execute("INSERT INTO evaluation_events VALUES ('ada-rivera', 1)")
        self.assertIn("Legacy event database", self.call("candidates", ok=False))
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT * FROM evaluation_events").fetchall(),
                             [("ada-rivera", 1)])


if __name__ == "__main__":
    unittest.main()
