"""اختبارات نواة goldx: لا تسرّب من المستقبل، وبوابة القرار ترفض الضجيج وتقبل الإشارة الحقيقية."""
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from goldx import backtest, features  # noqa: E402


def random_walk(n, seed, vol=0.01):
    rng = np.random.default_rng(seed)
    return 2000.0 * np.exp(np.cumsum(rng.normal(0, vol, n)))


def momentum_series(n, seed, phi=0.25, vol=0.01):
    rng = np.random.default_rng(seed)
    r = np.zeros(n)
    for i in range(1, n):
        r[i] = phi * r[i - 1] + rng.normal(0, vol)
    return 2000.0 * np.exp(np.cumsum(r))


class FeatureTests(unittest.TestCase):
    def test_features_do_not_use_future_prices(self):
        close = random_walk(300, 1)
        X, y, index = features.build_dataset(close, horizon=5)
        altered = close.copy()
        altered[200:] *= 3.0  # تغيير المستقبل فقط
        X2, _, index2 = features.build_dataset(altered, horizon=5)
        before = index < 200
        np.testing.assert_allclose(X[before], X2[:before.sum()])

    def test_target_is_forward_log_return(self):
        close = random_walk(200, 2)
        _, y, index = features.build_dataset(close, horizon=7)
        t = index[3]
        self.assertAlmostEqual(y[3], np.log(close[t + 7] / close[t]))

    def test_latest_features_match_last_row_logic(self):
        close = random_walk(120, 3)
        latest = features.latest_features(close)
        self.assertEqual(len(latest), len(features.FEATURE_NAMES))
        self.assertTrue(np.all(np.isfinite(latest)))
        with self.assertRaises(ValueError):
            features.latest_features(close[:40])


class BacktestTests(unittest.TestCase):
    def test_ridge_recovers_linear_signal(self):
        rng = np.random.default_rng(0)
        X = rng.normal(size=(400, 3))
        y = 0.5 * X[:, 0] - 0.2 * X[:, 1] + rng.normal(0, 0.05, 400)
        params = backtest.fit_ridge(X, y, alpha=1.0)
        self.assertGreater(np.corrcoef(backtest.predict_ridge(params, X), y)[0, 1], 0.95)

    def test_walk_forward_has_embargo_and_only_future_rows(self):
        close = random_walk(600, 4)
        actual, pred, index = backtest.walk_forward(close, horizon=10)
        first_train_rows = backtest.MIN_TRAIN
        self.assertGreaterEqual(index.min(), features.WARMUP + first_train_rows + 10)
        self.assertEqual(len(actual), len(pred))
        self.assertFalse(np.isnan(pred).any())

    def test_gate_rejects_pure_noise(self):
        passed = [backtest.evaluate(random_walk(1500, seed), 5)["gate_passed"] for seed in range(6)]
        self.assertLessEqual(sum(passed), 1)  # عند p<0.10 نتوقع إيجابية كاذبة نادرة

    def test_gate_accepts_real_signal(self):
        # إشارة زخم قوية (phi=0.6). الإشارات الضعيفة (≈0.25) لا تجتاز البوابة عمداً.
        for seed in (5, 6):
            result = backtest.evaluate(momentum_series(2500, seed, phi=0.6), 5)
            self.assertTrue(result["ok"])
            self.assertGreater(result["r2_oos_vs_no_change"], 0.05)
            self.assertTrue(result["gate_passed"], msg=str(result))

    def test_gate_does_not_accept_negative_r2_even_if_p_small(self):
        result = backtest.evaluate(momentum_series(2500, 6, phi=0.25), 5)
        self.assertLess(result["r2_oos_vs_no_change"], 0)  # النموذج أسوأ من «لا تغيير»
        self.assertFalse(result["gate_passed"])

    def test_insufficient_data_is_reported(self):
        result = backtest.evaluate(random_walk(120, 6), 20)
        self.assertFalse(result["ok"])

    def test_dm_equal_errors_is_not_significant(self):
        rng = np.random.default_rng(7)
        e1, e2 = rng.normal(size=400), rng.normal(size=400)  # أخطاء مستقلة بالتوزيع نفسه
        _, p = backtest.diebold_mariano(e1, e2, horizon=5)
        self.assertGreater(p, 0.05)

    def test_dm_detects_clearly_better_model(self):
        rng = np.random.default_rng(8)
        e_base = rng.normal(size=400)
        stat, p = backtest.diebold_mariano(0.5 * e_base, e_base, horizon=5)
        self.assertLess(stat, 0)
        self.assertLess(p, 0.01)


if __name__ == "__main__":
    unittest.main()
