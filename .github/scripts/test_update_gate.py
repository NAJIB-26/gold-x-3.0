import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from update_gate import (
    GateError,
    RUNS_PER_PAGE,
    evaluate_gate,
    find_last_updater_attempt,
    recent_updater_attempt,
)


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

    def test_api_cooldown_boundary_is_exactly_thirty_minutes(self):
        should_update, reason = evaluate_gate(
            "2026-12-08T11:20:00Z",
            self.now,
            False,
            "2026-12-08T11:30:01Z",
        )
        self.assertFalse(should_update)
        self.assertIn("cooldown", reason)

        should_update, reason = evaluate_gate(
            "2026-12-08T11:20:00Z",
            self.now,
            False,
            "2026-12-08T11:30:00Z",
        )
        self.assertTrue(should_update)
        self.assertIn("stale", reason)

    def test_api_datetime_attempt_is_accepted_without_bypassing_cooldown(self):
        should_update, reason = evaluate_gate(
            "2026-12-08T11:20:00Z",
            self.now,
            True,
            datetime(2026, 12, 8, 11, 45, tzinfo=timezone.utc),
        )
        self.assertFalse(should_update)
        self.assertIn("cooldown", reason)

        with self.assertRaisesRegex(GateError, "must include a timezone"):
            evaluate_gate(
                "2026-12-08T11:20:00Z",
                self.now,
                False,
                datetime(2026, 12, 8, 11, 45),
            )

    def test_invalid_or_future_snapshot_timestamp_fails_clearly(self):
        for timestamp in (None, "not-a-time", "2026-12-08T11:00:00"):
            with self.subTest(timestamp=timestamp):
                with self.assertRaisesRegex(GateError, "updated_at"):
                    evaluate_gate(timestamp, self.now, False)
        with self.assertRaisesRegex(GateError, "future"):
            evaluate_gate("2026-12-08T12:01:00Z", self.now, True)

    def test_finds_latest_started_updater_and_ignores_current_or_other_events(self):
        runs = [
            self.workflow_run(12, "2026-12-08T11:30:00Z"),
            self.workflow_run(14, "2026-12-08T11:55:00Z"),
            self.workflow_run(13, "2026-12-08T11:45:00Z", event="push"),
            self.workflow_run(15, "2026-12-08T11:59:00Z"),
        ]
        jobs_by_run = {
            12: self.updater_jobs("2026-12-08T11:30:00Z", "success"),
            14: self.updater_jobs(
                "2026-12-08T11:55:00Z", "skipped"
            ),
        }
        calls = []

        def fetch_jobs(run_id):
            calls.append(run_id)
            return jobs_by_run[run_id]

        attempt = find_last_updater_attempt(runs, 15, fetch_jobs)
        self.assertEqual(
            attempt,
            datetime(2026, 12, 8, 11, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(calls, [14, 12])

    def test_missing_timestamp_on_completed_updater_fails_closed(self):
        runs = [self.workflow_run(12, "2026-12-08T11:50:00Z")]

        def fetch_jobs(_run_id):
            return self.updater_jobs(None, "failure")

        with self.assertRaisesRegex(GateError, "without a valid start timestamp"):
            find_last_updater_attempt(runs, 14, fetch_jobs)

    def test_skipped_attempt_rows_from_actions_are_ignored_by_execution_time(self):
        runs = [
            self.workflow_run(
                48146563112,
                "2026-12-08T19:49:19Z",
                created_at="2026-12-08T19:49:19Z",
            ),
            self.workflow_run(
                48014160985,
                "2026-12-08T19:52:43Z",
                created_at="2026-12-08T07:50:49Z",
            ),
            self.workflow_run(
                47815198936,
                "2026-12-07T11:57:40Z",
                created_at="2026-12-07T11:57:40Z",
            ),
        ]
        jobs_by_run = {
            48146563112: self.updater_jobs("2026-12-08T19:49:37Z", "skipped"),
            48014160985: self.updater_jobs("2026-12-08T19:52:59Z", "skipped"),
            47815198936: self.updater_jobs("2026-12-07T11:58:15Z", "success"),
        }
        calls = []

        def fetch_jobs(run_id):
            calls.append(run_id)
            return jobs_by_run[run_id]

        attempt = find_last_updater_attempt(runs, "499", fetch_jobs)
        self.assertEqual(
            attempt,
            datetime(2026, 12, 7, 11, 58, 15, tzinfo=timezone.utc),
        )
        self.assertEqual(calls, [48014160985, 48146563112, 47815198936])
        should_update, reason = evaluate_gate(
            "2026-12-07T11:58:00Z",
            datetime(2026, 12, 8, 20, 0, tzinfo=timezone.utc),
            False,
            attempt,
        )
        self.assertTrue(should_update)
        self.assertIn("stale", reason)

    def test_skipped_step_without_start_is_ignored_and_in_progress_is_counted(self):
        runs = [
            self.workflow_run(12, "2026-12-08T11:50:00Z"),
            self.workflow_run(11, "2026-12-08T11:40:00Z"),
        ]
        jobs_by_run = {
            12: self.updater_jobs(None, "skipped"),
            11: self.updater_jobs(
                "2026-12-08T11:40:10+00:00", None, status="in_progress"
            ),
        }
        attempt = find_last_updater_attempt(
            runs, 14, lambda run_id: jobs_by_run[run_id]
        )
        self.assertEqual(
            attempt,
            datetime(2026, 12, 8, 11, 40, 10, tzinfo=timezone.utc),
        )

    def test_missing_or_unexpected_timestamp_on_real_attempt_fails_closed(self):
        runs = [self.workflow_run(12, "2026-12-08T11:50:00Z")]
        for timestamp in (
            None,
            "not-a-time",
            "2026-12-08T11:50:00",
            {"value": "2026-12-08T11:50:00Z"},
        ):
            with self.subTest(timestamp=timestamp):
                with self.assertRaises(GateError):
                    find_last_updater_attempt(
                        runs,
                        14,
                        lambda _run_id: self.updater_jobs(timestamp, "failure"),
                    )

    def test_queued_updater_without_start_is_not_a_completed_attempt(self):
        runs = [self.workflow_run(12, "2026-12-08T11:50:00Z")]
        jobs = [
            {
                "steps": [
                    {
                        "name": "Run updater",
                        "status": "queued",
                        "conclusion": None,
                        "started_at": None,
                    }
                ]
            }
        ]
        self.assertIsNone(find_last_updater_attempt(runs, 14, lambda _run_id: jobs))

    def test_missing_step_conclusion_or_invalid_step_status_fails_clearly(self):
        runs = [self.workflow_run(12, "2026-12-08T11:50:00Z")]
        malformed_steps = (
            {
                "name": "Run updater",
                "status": "completed",
                "started_at": "2026-12-08T11:50:00Z",
            },
            {
                "name": "Run updater",
                "status": "unexpected",
                "conclusion": "success",
                "started_at": "2026-12-08T11:50:00Z",
            },
            {
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-08T11:50:00Z",
            },
        )
        expected_errors = (
            "no conclusion field",
            "invalid status",
            "without a valid name",
        )
        for step, expected_error in zip(malformed_steps, expected_errors):
            with self.subTest(step=step):
                with self.assertRaisesRegex(GateError, expected_error):
                    find_last_updater_attempt(
                        runs, 14, lambda _run_id: [{"steps": [step]}]
                    )

    def test_recent_attempt_scans_all_workflow_run_pages(self):
        first_page = [
            {
                "id": run_id,
                "event": "push",
                "created_at": "2026-12-08T11:00:00Z",
                "run_started_at": "2026-12-08T11:00:00Z",
                "status": "completed",
                "conclusion": "success",
            }
            for run_id in range(1000, 1000 + RUNS_PER_PAGE)
        ]
        second_page = [self.workflow_run(12, "2026-12-08T11:50:00Z")]
        responses = [
            {"workflow_runs": first_page},
            {"workflow_runs": second_page},
            {"jobs": self.updater_jobs("2026-12-08T11:50:10Z", "success")},
        ]
        with patch("update_gate.github_json", side_effect=responses) as api:
            attempt = recent_updater_attempt(
                "token", "owner/repo", "14", "https://api.github.com"
            )

        self.assertEqual(
            attempt,
            datetime(2026, 12, 8, 11, 50, 10, tzinfo=timezone.utc),
        )
        self.assertEqual(api.call_count, 3)
        self.assertIn("page=1", api.call_args_list[0].args[0])
        self.assertIn("page=2", api.call_args_list[1].args[0])
        self.assertIn("/actions/runs/12/jobs", api.call_args_list[2].args[0])

    @staticmethod
    def workflow_run(run_id, run_started_at, event="schedule", created_at=None):
        return {
            "id": run_id,
            "event": event,
            "created_at": created_at or run_started_at,
            "run_started_at": run_started_at,
            "status": "completed",
            "conclusion": "success",
        }

    @staticmethod
    def updater_jobs(started_at, conclusion, status="completed"):
        return [
            {
                "steps": [
                    {
                        "name": "Run updater",
                        "status": status,
                        "conclusion": conclusion,
                        "started_at": started_at,
                    }
                ]
            }
        ]


if __name__ == "__main__":
    unittest.main()
