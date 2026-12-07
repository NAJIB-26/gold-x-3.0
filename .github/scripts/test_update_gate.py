import unittest
from datetime import datetime, timezone

from update_gate import GateError, evaluate_gate, find_last_updater_attempt


class UpdateGateTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    def test_fresh_snapshot_skips_scheduled_update(self):
        should_update, reason = evaluate_gate(
            "2026-12-08T11:30:00+00:00", self.now, False
        )
        self.assertFalse(should_update)
        self.assertIn("fresh", reason)

    def test_stale_snapshot_allows_update_when_cooldown_passed(self):
        should_update, reason = evaluate_gate(
            "2026-12-08T11:20:00Z",
            self.now,
            False,
            "2026-12-08T11:30:00Z",
        )
        self.assertTrue(should_update)
        self.assertIn("stale", reason)

    def test_manual_dispatch_bypasses_freshness_but_not_api_cooldown(self):
        fresh_time = "2026-12-08T11:55:00Z"
        should_update, reason = evaluate_gate(
            fresh_time,
            self.now,
            True,
            "2026-12-08T11:40:00Z",
        )
        self.assertFalse(should_update)
        self.assertIn("cooldown", reason)

        should_update, reason = evaluate_gate(
            fresh_time,
            self.now,
            True,
            "2026-12-08T11:20:00Z",
        )
        self.assertTrue(should_update)
        self.assertIn("Manual workflow_dispatch", reason)

    def test_invalid_or_future_snapshot_timestamp_fails_clearly(self):
        for timestamp in (None, "not-a-time", "2026-12-08T11:00:00"):
            with self.subTest(timestamp=timestamp):
                with self.assertRaisesRegex(GateError, "updated_at"):
                    evaluate_gate(timestamp, self.now, False)
        with self.assertRaisesRegex(GateError, "future"):
            evaluate_gate("2026-12-08T12:01:00Z", self.now, True)

    def test_finds_latest_started_updater_and_ignores_current_or_other_events(self):
        runs = [
            {"id": 14, "event": "schedule"},
            {"id": 13, "event": "push"},
            {"id": 12, "event": "workflow_dispatch"},
        ]
        jobs_by_run = {
            14: [{"steps": [{"name": "Run updater", "started_at": None}]}],
            12: [
                {
                    "steps": [
                        {
                            "name": "Run updater",
                            "started_at": "2026-12-08T11:45:00Z",
                        }
                    ]
                }
            ],
        }
        calls = []

        def fetch_jobs(run_id):
            calls.append(run_id)
            return jobs_by_run[run_id]

        attempt = find_last_updater_attempt(runs, 14, fetch_jobs)
        self.assertEqual(
            attempt,
            datetime(2026, 12, 8, 11, 45, tzinfo=timezone.utc),
        )
        self.assertEqual(calls, [12])

    def test_missing_timestamp_on_completed_updater_fails_closed(self):
        runs = [{"id": 12, "event": "schedule"}]

        def fetch_jobs(_run_id):
            return [{"steps": [{"name": "Run updater", "started_at": None, "conclusion": "failure"}]}]

        with self.assertRaisesRegex(GateError, "without a start timestamp"):
            find_last_updater_attempt(runs, 14, fetch_jobs)


if __name__ == "__main__":
    unittest.main()
