"""اختبارات الإصلاح السريع لنموذج GOLD-X 3.0.

التشغيل من جذر المستودع:  python -m unittest discover -s tests -v
(لا تحتاج streamlit ولا اتصالاً بالإنترنت).
"""
import datetime
import json
import math
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import model  # noqa: E402
import updater  # noqa: E402

LIVE_SOURCES = {
    "gold": "Twelve Data (XAU/USD)",
    "vix": "FRED",
    "dxy": "FRED — DTWEXBGS (المؤشر الاسمي الواسع)",
    "dxy_change": "FRED — DTWEXBGS (تغير 5 جلسات)",
    "nasdaq": "FRED — NASDAQCOM (ناسداك المركب؛ مصدر sp500_change_5d)",
    "treasury": "FRED",
}


def snapshot(**overrides):
    data = {
        "current_price": 3793.53,
        "price_change": 0.0,
        "dxy_change": 0.0037,
        "sp500_change_5d": 0.0024,
        "vix": 18.46,
        "treasury_yield": 5.08,
        "sources": dict(LIVE_SOURCES),
    }
    data.update(overrides)
    return data


def weekday_dates(count, start=datetime.date(2026, 1, 5)):
    dates, day = [], start
    while len(dates) < count:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day += datetime.timedelta(days=1)
    return dates


class ModelInputsTests(unittest.TestCase):
    def test_hardcoded_inputs_no_longer_force_stress(self):
        result = model.gold_x_model(model.prepare_model_inputs(snapshot()))
        self.assertEqual(result["regime"], "normal")
        self.assertLess(abs(result["change_pct"]), 1.0)

    def test_current_repo_data_json(self):
        with open(os.path.join(ROOT, "data.json"), encoding="utf-8") as file:
            data = json.load(file)
        result = model.gold_x_model(model.prepare_model_inputs(data))
        self.assertEqual(result["regime"], "normal")
        self.assertLess(abs(result["change_pct"]), 1.0)
        self.assertEqual(result["live_inputs_count"], 3)

    def test_live_inputs_can_still_move_the_regime(self):
        data = model.prepare_model_inputs(snapshot(vix=40.0, sp500_change_5d=-0.06))
        self.assertEqual(model.gold_x_model(data)["regime"], "stress")

    def test_fed_stance_is_scaled_to_fraction_units(self):
        value = model.economic_model(0.0, 0.0, 0.0, -0.8, model.MarketRegime.NORMAL)
        self.assertLess(abs(value), 0.002)

    def test_confidence_is_capped_by_live_coverage(self):
        data = model.prepare_model_inputs(snapshot(dxy_change=0.2))
        result = model.gold_x_model(data)
        self.assertLessEqual(result["confidence"], 10 * result["coverage"] + 1e-9)
        self.assertLessEqual(result["confidence"], 2.0 + 1e-9)

    def test_fallback_sources_are_not_live(self):
        sources = dict(LIVE_SOURCES, vix="⚠️ احتياطي", dxy_change="⚠️ احتياطي — تعذرت القراءة")
        data = model.prepare_model_inputs(snapshot(sources=sources))
        self.assertNotIn("vix", data["live_inputs"])
        self.assertNotIn("dxy_change", data["live_inputs"])
        self.assertIn("sp500_change_5d", data["live_inputs"])

    def test_correlation_is_live_only_when_computed(self):
        stale = model.prepare_model_inputs(snapshot(gold_equity_corr=0.45))
        self.assertFalse(stale["corr_is_live"])
        self.assertEqual(stale["gold_equity_corr"], 0.0)

        sources = dict(LIVE_SOURCES, gold_equity_corr="محسوب — ارتباط عوائد 60 جلسة")
        fresh = model.prepare_model_inputs(snapshot(gold_equity_corr=0.45, sources=sources))
        self.assertTrue(fresh["corr_is_live"])
        self.assertEqual(fresh["gold_equity_corr"], 0.45)
        self.assertIn("gold_equity_corr", fresh["live_inputs"])


class UpdaterTests(unittest.TestCase):
    def test_weekend_rows_merge_into_friday(self):
        rows = {
            "2026-12-04": (100, 110, 95, 105),
            "2026-12-05": (105, 108, 104, 106),
            "2026-12-06": (106, 112, 106, 111),
            "2026-12-07": (111, 113, 110, 112),
        }
        merged = updater._merge_weekend_rows(rows)
        self.assertEqual(sorted(merged), ["2026-12-04", "2026-12-07"])
        self.assertEqual(merged["2026-12-04"], (100, 112, 95, 111))
        self.assertEqual(merged["2026-12-07"], (111, 113, 110, 112))

    def test_normalise_bars_has_no_weekend_dates(self):
        points = [
            {"datetime": d, "open": 100, "high": 101, "low": 99, "close": 100}
            for d in ("2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07")
        ]
        bars = updater._normalise_bars(points, "datetime", "open", "high", "low", "close")
        for day in bars["dates"]:
            self.assertLess(datetime.date.fromisoformat(day).weekday(), 5)
        self.assertEqual(len(bars["dates"]), 3)

    def _series(self, count=100):
        rng = random.Random(1)
        dates = weekday_dates(count)
        gold, level = [], 2000.0
        for _ in dates:
            level *= math.exp(rng.gauss(0, 0.01))
            gold.append(level)
        return dates, gold

    def test_correlation_positive_negative_and_insufficient(self):
        dates, gold = self._series()
        chart = {"dates": dates, "close": gold}
        same = list(zip(dates, [value * 3 for value in gold]))
        inverse = list(zip(dates, [1.0 / value for value in gold]))
        self.assertAlmostEqual(updater.compute_return_correlation(chart, same), 1.0, places=6)
        self.assertAlmostEqual(updater.compute_return_correlation(chart, inverse), -1.0, places=6)
        self.assertIsNone(updater.compute_return_correlation(chart, same[:20]))
        flat = [(day, 100.0) for day in dates]
        self.assertIsNone(updater.compute_return_correlation(chart, flat))


if __name__ == "__main__":
    unittest.main()
