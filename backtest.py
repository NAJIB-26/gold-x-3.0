"""Walk-forward backtest for GOLD-X 3.0 (recent chart_data.json + 2000–2026 summary)."""
import json
import math
from datetime import date as date_type, timedelta

from calibration import evaluate_return_ridge, load_gold_csv, predict_tail_risk_20d
from model import gold_x_model, prepare_model_inputs


def _merge_weekend_bars(chart_data):
    """Merge Saturday/Sunday bars into Friday so 5-session windows match trading days."""
    merged = {}
    for day, o, h, l, c in zip(
        chart_data["dates"],
        chart_data["open"],
        chart_data["high"],
        chart_data["low"],
        chart_data["close"],
    ):
        parsed = date_type.fromisoformat(day)
        target = day
        if parsed.weekday() >= 5:
            target = (parsed - timedelta(days=parsed.weekday() - 4)).isoformat()
        if target in merged:
            prev_o, prev_h, prev_l, _ = merged[target]
            merged[target] = (prev_o, max(prev_h, h), min(prev_l, l), c)
        else:
            merged[target] = (o, h, l, c)
    dates = sorted(merged)
    return dates, [merged[d][3] for d in dates]


def run_backtest(chart_path="chart_data.json", horizon=5, min_history=60):
    with open(chart_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    dates, closes = _merge_weekend_bars(raw)
    if len(closes) <= min_history + horizon:
        raise ValueError("Not enough bars for backtest")

    actual_returns = []
    baseline_preds = []
    legacy_hardcoded_preds = []
    fixed_tech_preds = []
    range_hits = 0

    for i in range(min_history, len(closes) - horizon):
        actual_pct = (closes[i + horizon] / closes[i] - 1.0) * 100.0
        actual_returns.append(actual_pct)
        baseline_preds.append(0.0)

        legacy_econ = -0.90 * 0.002 + 0.70 * 0.004 + 0.15 * (-0.8)
        legacy_flow = -((1.5 - 1.0) * 0.4 + 0.01 * 0.3) * 0.08
        legacy_ai = -0.75 * 0.05 + (-0.02) * 0.03
        legacy_change = (0.40 * legacy_econ + 0.35 * legacy_flow + 0.25 * legacy_ai) * 100.0
        legacy_hardcoded_preds.append(legacy_change)

        clean_data = prepare_model_inputs({
            "current_price": closes[i],
            "vix": 20.0,
            "dxy_change": 0.0,
            "sp500_change_5d": 0.0,
            "treasury_yield": 4.5,
            "sources": {"vix": "FRED", "dxy_change": "FRED", "nasdaq": "FRED"},
        })
        res = gold_x_model(clean_data, chart_closes=closes[: i + 1], include_tail_risk=False)
        fixed_tech_preds.append(res["change_pct"])
        if res["predicted_low"] <= closes[i + horizon] <= res["predicted_high"]:
            range_hits += 1

    def metrics(preds):
        n = len(actual_returns)
        mae = sum(abs(p - a) for p, a in zip(preds, actual_returns)) / n
        rmse = math.sqrt(sum((p - a) ** 2 for p, a in zip(preds, actual_returns)) / n)
        bias = sum(p - a for p, a in zip(preds, actual_returns)) / n
        dir_hits = sum(
            1 for p, a in zip(preds, actual_returns)
            if (p > 0 and a > 0) or (p < 0 and a < 0)
        )
        non_zero = sum(1 for p in preds if p != 0)
        dir_acc = (dir_hits / non_zero * 100.0) if non_zero else 0.0
        return {"mae": mae, "rmse": rmse, "bias": bias, "dir_acc": dir_acc, "n": n}

    long_gold = load_gold_csv()
    ridge_5d = evaluate_return_ridge(long_gold["close"], horizon=5)
    tail_20d = predict_tail_risk_20d(chart_closes=closes)

    return {
        "bars": len(closes),
        "window": f"{dates[min_history]} -> {dates[-1 - horizon]}",
        "baseline_zero": metrics(baseline_preds),
        "legacy_hardcoded": metrics(legacy_hardcoded_preds),
        "upgraded_model": metrics(fixed_tech_preds),
        "range_1sigma_coverage_pct": round(range_hits / len(actual_returns) * 100.0, 2),
        "long_26y_ridge_5d": ridge_5d,
        "long_26y_tail_risk_20d": {
            k: tail_20d.get(k)
            for k in ("ok", "gate_passed", "auc", "brier_skill_score", "base_rate", "probability", "level", "n_test", "test_range")
        },
    }


if __name__ == "__main__":
    summary = run_backtest()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
