"""اختبارات وحدة لدمج شموع العطلة وحساب الارتباط في updater.py."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import updater  # noqa: E402


class MergeWeekendRowsTests(unittest.TestCase):
    def test_merges_saturday_and_sunday_into_friday(self):
        bars = [
            {"t": "2026-12-04", "o": 3780, "h": 3795, "l": 3775, "c": 3790},  # Friday
            {"t": "2026-12-05", "o": 3790, "h": 3802, "l": 3788, "c": 3794},  # Saturday
            {"t": "2026-12-06", "o": 3794, "h": 3796, "l": 3770, "c": 3795},  # Sunday
            {"t": "2026-12-07", "o": 3795, "h": 3815, "l": 3792, "c": 3810},  # Monday
        ]
        norm = updater._normalise_bars(bars, "t", "o", "h", "l", "c")
        self.assertEqual(norm["dates"], ["2026-12-04", "2026-12-07"])
        self.assertEqual(norm["open"][0], 3780)
        self.assertEqual(norm["high"][0], 3802)
        self.assertEqual(norm["low"][0], 3770)
        self.assertEqual(norm["close"][0], 3795)


class ReturnCorrelationTests(unittest.TestCase):
    def test_positive_correlation_on_aligned_series(self):
        dates = [f"2026-01-{day:02d}" for day in range(1, 45)]
        # تقليص لتواريخ صالحة متتالية عبر 40 يوماً
        from datetime import date, timedelta
        start = date(2026, 1, 1)
        dates = [(start + timedelta(days=i)).isoformat() for i in range(45)]
        gold_closes = [3000.0 * (1.005 if i % 2 == 0 else 0.998) ** (i + 1) for i in range(45)]
        # سلسلة متطابقة الاتجاه مع ضوضاء طفيفة
        nasdaq_series = [(d, 20000.0 * (c / 3000.0)) for d, c in zip(dates, gold_closes)]
        corr = updater.compute_return_correlation({"dates": dates, "close": gold_closes}, nasdaq_series)
        self.assertIsNotNone(corr)
        self.assertGreater(corr, 0.99)


if __name__ == "__main__":
    unittest.main()
