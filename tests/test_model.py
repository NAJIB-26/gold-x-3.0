"""اختبارات وحدة لنموذج GOLD-X 3.0 وإعداد المدخلات والتحليل الفني."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import model  # noqa: E402


class PrepareModelInputsTests(unittest.TestCase):
    def test_replaces_hardcoded_biases_with_neutral_values(self):
        raw = {
            "current_price": 3800.0,
            "vix": 18.5,
            "dxy_change": 0.003,
            "sp500_change_5d": 0.002,
            "treasury_yield": 4.8,
            "fed_stance": -0.8,
            "ai_bubble_score": 0.75,
            "open_interest_ratio": 1.5,
            "gold_equity_corr": 0.45,
            "sources": {
                "vix": "FRED",
                "dxy_change": "FRED — DTWEXBGS (تغير 5 جلسات)",
                "nasdaq": "FRED — NASDAQCOM",
            },
        }
        prepared = model.prepare_model_inputs(raw)
        self.assertEqual(prepared["fed_stance"], 0.0)
        self.assertEqual(prepared["ai_bubble_score"], 0.0)
        self.assertEqual(prepared["open_interest_ratio"], 1.0)
        self.assertEqual(prepared["gold_equity_corr"], 0.0)
        self.assertFalse(prepared["corr_is_live"])
        self.assertEqual(set(prepared["live_inputs"]), {"vix", "dxy_change", "sp500_change_5d"})

    def test_keeps_live_tip_cpi_and_computed_correlation(self):
        raw = {
            "current_price": 3800.0,
            "vix": 18.5,
            "dxy_change": 0.002,
            "sp500_change_5d": 0.001,
            "tip_change": -0.0015,
            "cpi_change": 0.001,
            "gold_equity_corr": 0.32,
            "sources": {
                "vix": "FRED",
                "dxy_change": "FRED",
                "nasdaq": "FRED",
                "tip_change": "FRED — DFII10 (تغير 5 جلسات)",
                "cpi_change": "FRED — T10YIE (تغير 5 جلسات)",
                "gold_equity_corr": "محسوب — ارتباط عوائد 60 جلسة",
            },
        }
        prepared = model.prepare_model_inputs(raw)
        self.assertTrue(prepared["corr_is_live"])
        self.assertEqual(prepared["gold_equity_corr"], 0.32)
        self.assertEqual(prepared["tip_change"], -0.0015)
        self.assertEqual(prepared["cpi_change"], 0.001)
        self.assertIn("tip_change", prepared["live_inputs"])
        self.assertIn("cpi_change", prepared["live_inputs"])


class ModelBehaviorTests(unittest.TestCase):
    def test_calm_live_snapshot_stays_normal_and_near_neutral(self):
        raw = model.prepare_model_inputs({
            "current_price": 3812.28,
            "vix": 18.46,
            "dxy_change": 0.003747,
            "sp500_change_5d": 0.002374,
            "treasury_yield": 5.08,
            "sources": {"vix": "FRED", "dxy_change": "FRED", "nasdaq": "FRED"},
        })
        res = model.gold_x_model(raw)
        self.assertEqual(res["regime"], "normal")
        self.assertGreater(res["change_pct"], -1.0)
        self.assertLess(res["change_pct"], 1.0)

    def test_fed_stance_is_scaled_to_decimal_range(self):
        econ = model.economic_model(0.0, 0.0, 0.0, -0.8, model.MarketRegime.STRESS)
        self.assertAlmostEqual(econ, 0.15 * -0.8 * model.FED_STANCE_SCALE)

    def test_confidence_decreases_under_stress_and_crisis(self):
        base = {
            "current_price": 3800.0,
            "dxy_change": -0.05,
            "tip_change": 0.0,
            "cpi_change": 0.0,
            "fed_stance": 0.0,
            "volume_spike": 1.0,
            "etf_outflow_ratio": 0.0,
            "ai_bubble_score": 0.0,
            "ai_earnings_surprise": 0.0,
            "ipo_sentiment": 0.0,
            "gold_ai_correlation": 0.0,
            "treasury_yield": 4.2,
            "live_inputs": list(model.MODEL_INPUTS),
        }
        normal = dict(base, vix=15.0, sp500_change_5d=0.01, gold_equity_corr=0.0, algo_intensity=0.0, open_interest_ratio=1.0)
        crisis = dict(base, vix=40.0, sp500_change_5d=-0.06, gold_equity_corr=0.5, algo_intensity=0.8, open_interest_ratio=2.0)
        res_normal = model.gold_x_model(normal)
        res_crisis = model.gold_x_model(crisis)
        self.assertEqual(res_normal["regime"], "normal")
        self.assertEqual(res_crisis["regime"], "crisis")
        self.assertGreater(res_normal["confidence"], res_crisis["confidence"])

    def test_technical_rsi_brake_dampens_bearish_forecast_when_oversold(self):
        # سلسلة هابطة متصلة تنتج RSI منخفضاً (< 30)
        closes = [4000.0 - i * 15.0 for i in range(60)]
        raw = model.prepare_model_inputs({
            "current_price": closes[-1],
            "vix": 19.0,
            "dxy_change": 0.03,
            "sp500_change_5d": 0.0,
            "treasury_yield": 4.5,
            "sources": {"vix": "FRED", "dxy_change": "FRED", "nasdaq": "FRED"},
        })
        without_tech = model.gold_x_model(raw)
        with_tech = model.gold_x_model(raw, chart_closes=closes)
        self.assertLessEqual(with_tech["technical"]["rsi_14"], 30.0)
        self.assertLess(with_tech["breakdown"]["brake_multiplier"], 1.0)
        self.assertGreater(with_tech["change_pct"], without_tech["change_pct"])


if __name__ == "__main__":
    unittest.main()
