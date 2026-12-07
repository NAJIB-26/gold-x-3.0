"""اختبارات رادار المخاطر: التسمية، عدم التسرّب، AUC، والانحدار اللوجستي، ومحاذاة FRED."""
import datetime
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from goldx import history, risk  # noqa: E402


class LabelTests(unittest.TestCase):
    def test_forward_drawdown_label(self):
        close = np.array([100, 101, 94, 99, 100, 100, 100, 100], dtype=float)
        y = risk.forward_drawdown_label(close, horizon=3, drop=0.05)
        self.assertEqual(y[0], 1.0)   # 94 خلال 3 جلسات = −6%
        self.assertEqual(y[3], 0.0)
        self.assertTrue(np.isnan(y[-1]) and np.isnan(y[-3]))  # بلا تسمية كاملة في النهاية

    def test_features_ignore_the_future(self):
        rng = np.random.default_rng(1)
        close = 1000 * np.exp(np.cumsum(rng.normal(0, 0.01, 500)))
        altered = close.copy()
        altered[400:] *= 2.0
        a, b = risk.price_feature_matrix(close), risk.price_feature_matrix(altered)
        keep = 400 - risk.WARMUP
        np.testing.assert_allclose(a[:keep], b[:keep])


class MetricTests(unittest.TestCase):
    def test_auc_known_values(self):
        y = np.array([0, 0, 1, 1])
        self.assertEqual(risk.auc_score(y, np.array([0.1, 0.2, 0.8, 0.9])), 1.0)
        self.assertEqual(risk.auc_score(y, np.array([0.9, 0.8, 0.2, 0.1])), 0.0)
        self.assertEqual(risk.auc_score(y, np.array([0.5, 0.5, 0.5, 0.5])), 0.5)
        self.assertTrue(np.isnan(risk.auc_score(np.zeros(4), np.arange(4.0))))

    def test_logistic_learns_signal(self):
        rng = np.random.default_rng(2)
        X = rng.normal(size=(2000, 2))
        y = (rng.random(2000) < 1 / (1 + np.exp(-(1.5 * X[:, 0] - 0.5)))).astype(float)
        params = risk.fit_logistic(X, y, l2=1.0)
        p = risk.predict_logistic(params, X)
        self.assertGreater(risk.auc_score(y, p), 0.75)
        self.assertAlmostEqual(float(p.mean()), float(y.mean()), delta=0.03)

    def test_gate_rejects_noise_labels(self):
        rng = np.random.default_rng(3)
        X = rng.normal(size=(2500, 4))
        y = (rng.random(2500) < 0.15).astype(float)
        result = risk.evaluate(X, y, horizon=5)
        self.assertTrue(result["ok"])
        self.assertFalse(result["gate_passed"])

    def test_gate_accepts_real_signal(self):
        rng = np.random.default_rng(4)
        X = rng.normal(size=(2500, 3))
        y = (rng.random(2500) < 1 / (1 + np.exp(-(2.0 * X[:, 0] - 1.5)))).astype(float)
        result = risk.evaluate(X, y, horizon=5)
        self.assertTrue(result["gate_passed"], msg=str(result))
        self.assertGreater(result["brier_skill_score"], 0.05)

    def test_not_enough_events_is_reported(self):
        X = np.random.default_rng(5).normal(size=(1200, 2))
        y = np.zeros(1200)
        self.assertFalse(risk.evaluate(X, y, horizon=5)["ok"])


class HistoryTests(unittest.TestCase):
    def test_align_lagged_uses_previous_session_value(self):
        dates = [datetime.date(2024, 1, d) for d in (2, 3, 4, 5)]
        series = {datetime.date(2024, 1, 2): 10.0, datetime.date(2024, 1, 4): 12.0}
        out = history.align_lagged(dates, series, lag=1)
        self.assertTrue(np.isnan(out[0]))
        self.assertEqual(list(out[1:]), [10.0, 10.0, 12.0])  # قيمة 4 يناير لا تظهر قبل 5 يناير

    def test_repo_data_loads_without_weekends(self):
        gold = history.load_gold_csv(os.path.join(ROOT, "data", "xauusd_d1_bid_2000_2026.csv"))
        self.assertGreater(len(gold["dates"]), 6000)
        self.assertTrue(all(d.weekday() < 5 for d in gold["dates"]))
        self.assertEqual(len(set(gold["dates"])), len(gold["dates"]))


if __name__ == "__main__":
    unittest.main()
