"""اختبارات وحدة للمعايرة الإحصائية (calibration.py) والتدفق ثنائي الاتجاه."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import calibration  # noqa: E402
import model  # noqa: E402
import updater  # noqa: E402


class CalibrationTests(unittest.TestCase):
    def test_ridge_recovers_linear_signal(self):
        X = [[float(i), float((i * 3) % 7)] for i in range(1, 50)]
        y = [2.0 * row[0] - 0.5 * row[1] + 1.0 for row in X]
        params = calibration.fit_ridge(X, y, alpha=0.01)
        pred = calibration.predict_ridge(params, [10.0, 4.0])
        self.assertAlmostEqual(pred, 2.0 * 10.0 - 0.5 * 4.0 + 1.0, places=1)

    def test_diebold_mariano_flags_superior_model(self):
        err_good = [0.005 if i % 2 == 0 else -0.005 for i in range(80)]
        err_bad = [0.03 if i % 2 == 0 else -0.03 for i in range(80)]
        stat, p_val = calibration.diebold_mariano(err_good, err_bad, horizon=5)
        self.assertLess(stat, -2.0)
        self.assertLess(p_val, 0.05)

    def test_tail_risk_bundle_loads_fast_and_validates(self):
        res = calibration.predict_tail_risk_20d()
        self.assertTrue(res["ok"])
        self.assertTrue(res["gate_passed"])
        self.assertGreater(res["auc"], 0.60)
        self.assertGreater(res["brier_skill_score"], 0.0)
        self.assertIn(res["level"], ("عادي", "مرتفع"))


class TwoSidedFlowAndRangeTests(unittest.TestCase):
    def test_flow_model_can_output_positive_on_inflow(self):
        pos_flow = model.flow_model(
            open_interest_ratio=0.9,
            volume_spike=1.8,
            etf_outflow_ratio=-0.05,
            regime=model.MarketRegime.NORMAL,
            gld_signed_flow=1.2,
        )
        self.assertGreater(pos_flow, 0.0)

    def test_soft_regime_weights_blend_smoothly(self):
        s_low = model.soft_regime_stress(18.0, 0.01, 0.1, 0.0, 1.0)
        s_high = model.soft_regime_stress(35.0, -0.05, 0.5, 0.8, 1.9)
        self.assertLess(s_low, s_high)
        w_low = model.dynamic_weights(model.MarketRegime.NORMAL, stress_score=s_low)
        w_high = model.dynamic_weights(model.MarketRegime.CRISIS, stress_score=s_high)
        self.assertGreater(w_low["economic"], w_high["economic"])
        self.assertLess(w_low["flow"], w_high["flow"])
        self.assertAlmostEqual(sum(w_low.values()), 1.0, places=3)
        self.assertAlmostEqual(sum(w_high.values()), 1.0, places=3)

    def test_gld_signed_flow_positive_on_up_volume(self):
        rows = [
            {"close": 350.0, "volume": 2000},
            {"close": 345.0, "volume": 1500},
            {"close": 340.0, "volume": 1200},
            {"close": 338.0, "volume": 1100},
            {"close": 335.0, "volume": 1000},
        ] + [{"close": 330.0, "volume": 1000} for _ in range(15)]
        vol_spike, signed = updater.compute_gld_flow_metrics(rows)
        self.assertGreater(vol_spike, 1.5)
        self.assertGreater(signed, 0.5)

    def test_model_returns_confidence_interval_range(self):
        data = model.prepare_model_inputs({
            "current_price": 3622.0,
            "vix": 22.0,
            "dxy_change": 0.0,
            "sp500_change_5d": 0.0,
            "treasury_yield": 4.8,
            "sources": {"vix": "FRED", "dxy_change": "FRED", "nasdaq": "FRED"},
        })
        res = model.gold_x_model(data, include_tail_risk=False)
        self.assertLess(res["predicted_low"], res["predicted_price"])
        self.assertGreater(res["predicted_high"], res["predicted_price"])


if __name__ == "__main__":
    unittest.main()
