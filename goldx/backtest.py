"""اختبار رجعي متدرج لنموذج Ridge مقابل «لا تغيير»، مع بوابة قرار.

التشغيل:  python -m goldx.backtest --data chart_data.json --horizon 20
"""
import argparse
import json
import math

import numpy as np

from .data import load_chart
from .features import FEATURE_NAMES, build_dataset

MIN_TRAIN = 150
RETRAIN_EVERY = 20
RIDGE_ALPHA = 10.0
GATE_MIN_R2 = 0.0
GATE_MAX_P = 0.10


def fit_ridge(X, y, alpha=RIDGE_ALPHA):
    """Ridge مع توحيد الميزات؛ يعيد (mean, std, weights, intercept)."""
    mean = X.mean(axis=0)
    std = X.std(axis=0)
    std[std == 0] = 1.0
    Z = (X - mean) / std
    intercept = y.mean()
    weights = np.linalg.solve(Z.T @ Z + alpha * np.eye(Z.shape[1]), Z.T @ (y - intercept))
    return mean, std, weights, intercept


def predict_ridge(params, X):
    mean, std, weights, intercept = params
    return ((np.atleast_2d(X) - mean) / std) @ weights + intercept


def _normal_two_sided_p(z):
    return math.erfc(abs(z) / math.sqrt(2.0))


def diebold_mariano(err_model, err_base, horizon):
    """اختبار Diebold‑Mariano بخطأ مربع مع تصحيح Newey‑West للنوافذ المتداخلة.

    يعيد (stat, p). stat < 0 يعني أن النموذج أفضل من خط الأساس.
    """
    d = err_model ** 2 - err_base ** 2
    n = len(d)
    if n < 10:
        return float("nan"), float("nan")
    d_centered = d - d.mean()
    lags = max(horizon - 1, 0)
    long_run = float(d_centered @ d_centered) / n
    for lag in range(1, lags + 1):
        weight = 1.0 - lag / (lags + 1.0)
        long_run += 2.0 * weight * float(d_centered[lag:] @ d_centered[:-lag]) / n
    if long_run <= 0:
        return float("nan"), float("nan")
    stat = d.mean() / math.sqrt(long_run / n)
    return stat, _normal_two_sided_p(stat)


def walk_forward(close, horizon, min_train=MIN_TRAIN, retrain_every=RETRAIN_EVERY, alpha=RIDGE_ALPHA):
    """تدريب على الماضي فقط مع فجوة horizon بين آخر هدف تدريب وأول اختبار (النوافذ متداخلة)."""
    X, y, index = build_dataset(close, horizon)
    n = len(y)
    preds = np.full(n, np.nan)
    params = None
    last_fit = None
    for i in range(min_train + horizon, n):
        if params is None or i - last_fit >= retrain_every:
            train_end = i - horizon  # آخر هدف تدريب يُغلق قبل أن نعرف نتيجة الاختبار
            params = fit_ridge(X[:train_end], y[:train_end], alpha)
            last_fit = i
        preds[i] = predict_ridge(params, X[i])[0]
    mask = ~np.isnan(preds)
    return y[mask], preds[mask], index[mask]


def evaluate(close, horizon, **kwargs):
    actual, pred, index = walk_forward(close, horizon, **kwargs)
    if len(actual) < 30:
        return {"horizon": horizon, "ok": False, "reason": "بيانات غير كافية للاختبار", "n_test": int(len(actual))}

    err_model = actual - pred
    err_zero = actual  # خط الأساس: لا تغيير
    sse_model = float(err_model @ err_model)
    sse_zero = float(err_zero @ err_zero)
    r2_oos = 1.0 - sse_model / sse_zero
    stat, p_value = diebold_mariano(err_model, err_zero, horizon)
    nonzero = actual != 0
    hit = float(np.mean(np.sign(pred[nonzero]) == np.sign(actual[nonzero])))
    base_up = float(np.mean(actual[nonzero] > 0))

    passed = bool(r2_oos > GATE_MIN_R2 and not math.isnan(p_value) and p_value < GATE_MAX_P and stat < 0)
    return {
        "horizon": horizon,
        "ok": True,
        "n_test": int(len(actual)),
        "mae_model_pct": float(np.mean(np.abs(err_model)) * 100),
        "mae_no_change_pct": float(np.mean(np.abs(err_zero)) * 100),
        "r2_oos_vs_no_change": r2_oos,
        "dm_stat": None if math.isnan(stat) else stat,
        "dm_p_value": None if math.isnan(p_value) else p_value,
        "direction_hit": hit,
        "share_up_in_test": base_up,
        "gate_passed": passed,
        "gate_rule": f"R2_oos>{GATE_MIN_R2} و p<{GATE_MAX_P} (Diebold-Mariano) و النموذج أفضل من «لا تغيير»",
        "note": "نوافذ الهدف متداخلة؛ عدد العيّنات المستقلة الفعلي ≈ n_test / horizon.",
    }


def train_final(close, horizon, alpha=RIDGE_ALPHA):
    """معاملات النموذج على كل البيانات المتاحة (تُحفظ فقط إذا اجتاز البوابة)."""
    X, y, _ = build_dataset(close, horizon)
    mean, std, weights, intercept = fit_ridge(X, y, alpha)
    return {
        "features": list(FEATURE_NAMES),
        "mean": mean.tolist(), "std": std.tolist(),
        "weights": weights.tolist(), "intercept": float(intercept),
        "horizon": horizon, "alpha": alpha, "n_train": int(len(y)),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="chart_data.json")
    parser.add_argument("--horizon", type=int, nargs="+", default=[5, 20])
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)

    dates, close = load_chart(args.data)
    report = {"data_range": [dates[0], dates[-1]], "n_bars": int(len(close)), "results": []}
    for horizon in args.horizon:
        result = evaluate(close, horizon)
        if result.get("gate_passed"):
            result["params"] = train_final(close, horizon)
        report["results"].append(result)

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as file:
            file.write(text)
    print(text)
    return report


if __name__ == "__main__":
    main()
