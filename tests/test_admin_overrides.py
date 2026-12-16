"""اختبارات أداة مدير النظام (admin_overrides.py) وتقرير صحة البيانات في updater.py."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import admin_overrides  # noqa: E402
import model  # noqa: E402
import updater  # noqa: E402


class AdminOverridesTests(unittest.TestCase):
    def test_apply_active_override_makes_input_live_in_model(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        payload = admin_overrides.build_overrides_payload(
            {
                "etf_outflow_ratio": {
                    "value": 0.05,
                    "ttl_hours": 48,
                    "note": "WGC outflow",
                    "updated_at": now.isoformat(),
                },
                "fed_stance": {
                    "value": -0.4,
                    "ttl_hours": 72,
                    "note": "FedWatch",
                    "updated_at": now.isoformat(),
                },
            },
            now=now,
        )
        base = {
            "current_price": 3800.0,
            "vix": 18.0,
            "dxy_change": 0.0,
            "sp500_change_5d": 0.0,
            "treasury_yield": 4.5,
            "sources": {"vix": "FRED", "dxy_change": "FRED", "nasdaq": "FRED"},
        }
        overridden = admin_overrides.apply_overrides(base, payload, now=now)
        prepared = model.prepare_model_inputs(overridden)

        self.assertEqual(prepared["etf_outflow_ratio"], 0.05)
        self.assertEqual(prepared["fed_stance"], -0.4)
        self.assertIn("etf_outflow_ratio", prepared["live_inputs"])
        self.assertIn("fed_stance", prepared["live_inputs"])
        self.assertEqual(set(prepared["active_overrides"]), {"etf_outflow_ratio", "fed_stance"})

    def test_expired_override_is_ignored_and_flagged(self):
        old_time = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
        now = old_time + timedelta(hours=100)
        payload = {
            "overrides": {
                "ai_bubble_score": {
                    "value": 0.9,
                    "ttl_hours": 24,
                    "updated_at": old_time.isoformat(),
                }
            }
        }
        base = {"current_price": 3800.0, "sources": {}}
        applied = admin_overrides.apply_overrides(base, payload, now=now)
        prepared = model.prepare_model_inputs(applied)

        self.assertEqual(prepared["ai_bubble_score"], 0.0)
        self.assertEqual(applied["expired_overrides"], ["ai_bubble_score"])
        self.assertEqual(applied["active_overrides"], [])


class HealthReportTests(unittest.TestCase):
    def test_health_report_flags_uncovered_failures_as_critical(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        report = updater.build_health_report(
            [("vix", "FRED VIXCLS: HTTP 503")],
            {"overrides": {}},
            now=now,
        )
        self.assertEqual(report["status"], "CRITICAL")
        self.assertEqual(len(report["failed_live_sources"]), 1)
        self.assertFalse(report["failed_live_sources"][0]["covered_by_manual"])

    def test_health_report_marks_covered_failure_as_not_critical(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        report = updater.build_health_report(
            [("vix", "FRED VIXCLS: HTTP 503")],
            {
                "overrides": {
                    "vix": {
                        "value": 22.0,
                        "ttl_hours": 24,
                        "updated_at": now.isoformat(),
                    }
                }
            },
            now=now,
        )
        self.assertNotEqual(report["status"], "CRITICAL")
        self.assertTrue(report["failed_live_sources"][0]["covered_by_manual"])


if __name__ == "__main__":
    unittest.main()
