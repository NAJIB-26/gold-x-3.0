"""اختبارات الدرجة الحالية وصفحة الموقع الثابتة."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "site"))

import build  # noqa: E402

from goldx import score  # noqa: E402
from goldx.history import load_gold_csv  # noqa: E402

GOLD = os.path.join(ROOT, "data", "xauusd_d1_bid_2000_2026.csv")

BASE = {
    "as_of": "2026-12-01", "horizon": 20, "drop": 0.05, "gate_passed": True, "level": "مرتفع",
    "level_index": 1, "probability": 0.32, "base_rate": 0.159,
    "levels": [{"level": "عادي", "event_rate": 0.115, "n": 3956}, {"level": "مرتفع", "event_rate": 0.246, "n": 1978}],
    "evaluation": {"auc": 0.633, "test_range": ["2004-01-08", "2026-11-03"]},
}


class ScoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = score.current_risk(load_gold_csv(GOLD))

    def test_has_two_levels_and_probability(self):
        r = self.result
        self.assertEqual([x["level"] for x in r["levels"]], list(score.LEVELS))
        self.assertTrue(0.0 < r["probability"] < 1.0)
        self.assertIn(r["level"], score.LEVELS)
        self.assertEqual(r["evaluation"]["test_range"][1] > r["evaluation"]["test_range"][0], True)

    def test_high_level_has_higher_historical_event_rate(self):
        normal, high = self.result["levels"]
        self.assertGreater(high["event_rate"], normal["event_rate"])


class RenderTests(unittest.TestCase):
    def test_renders_level_and_escapes(self):
        page = build.render(dict(BASE, as_of="<script>x</script>"))
        self.assertIn("مرتفع", page)
        self.assertNotIn("<script>x</script>", page)
        self.assertNotIn("__", page.replace("__proto__", ""))  # لا بقايا placeholders

    def test_gate_closed_shows_no_signal(self):
        page = build.render(dict(BASE, gate_passed=False))
        self.assertIn("لا توجد إشارة موثوقة", page)
        self.assertNotIn('class="badge high"', page)

    def test_build_writes_files_without_touching_repo(self):
        with tempfile.TemporaryDirectory() as folder:
            build.main(["--out", folder])
            self.assertTrue(os.path.exists(os.path.join(folder, "index.html")))
            self.assertTrue(os.path.exists(os.path.join(folder, ".nojekyll")))


if __name__ == "__main__":
    unittest.main()
