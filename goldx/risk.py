"""رادار المخاطر: احتمال هبوط كبير للذهب خلال أفق قادم، مقيس مقابل معدل الهبوط التاريخي.

الهدف y_t = 1 إذا كان أدنى إغلاق خلال الجلسات horizon القادمة <= (1 - drop) من إغلاق اليوم.
النموذج: انحدار لوجستي منتظم (L2). خط الأساس: نسبة الهبوط في نافذة التدريب نفسها (احتمال ثابت).
التشغيل:  python -m goldx.risk --horizon 20 --drop 0.05
"""
import argparse
import json
import math
import os

import numpy as np

from .history import align_lagged, load_fred_csv, load_gold_csv

MIN_TRAIN = 750
RETRAIN_EVERY = 60
L2 = 5.0
BOOT_BLOCK = 20
BOOT_REPS = 300
GATE_MIN_BSS = 0.0
GATE_MIN_AUC_LOWER = 0.5

PRICE_FEATURES = ("vol20", "vol_ratio", "ret20", "ret60", "dist_ma50", "dist_ma200", "drawdown_252", "rsi14")
MACRO_FEATURES = ("vix", "vix_chg5", "usd_chg20", "real_yield_chg20", "curve_10y_2y")
FRED_FILES = {
    "vix": "fred_VIXCLS.csv", "usd": "fred_DTWEXBGS.csv", "real": "fred_DFII10.csv",
    "d10": "fred_DGS10.csv", "d2": "fred_DGS2.csv",
}
WARMUP = 252


def _rsi(close, t, period=14):
    diffs = np.diff(close[t - period:t + 1])
    gains = diffs[diffs > 0].sum() / period
    losses = -diffs[diffs < 0].sum() / period
    return 0.5 if losses == 0 and gains == 0 else (1.0 if losses == 0 else (100 - 100 / (1 + gains / losses)) / 100)


def price_feature_matrix(close):
    """ميزات السعر لكل t >= WARMUP، تستخدم بيانات حتى t فقط."""
    logp = np.log(close)
    daily = np.diff(logp, prepend=logp[0])
    rows = []
    for t in range(WARMUP, len(close)):
        vol20 = daily[t - 19:t + 1].std(ddof=1)
        vol60 = daily[t - 59:t + 1].std(ddof=1)
        rows.append([
            vol20,
            vol20 / vol60 if vol60 > 0 else 1.0,
            logp[t] - logp[t - 20],
            logp[t] - logp[t - 60],
            logp[t] - math.log(close[t - 49:t + 1].mean()),
            logp[t] - math.log(close[t - 199:t + 1].mean()),
            logp[t] - logp[t - 251:t + 1].max(),
            _rsi(close, t),
        ])
    return np.array(rows)


def macro_feature_matrix(dates, fred_dir):
    """ميزات FRED مؤخّرة جلسة واحدة ومحاذاة على تواريخ الذهب (لكل التواريخ، nan عند غياب البيانات)."""
    raw = {k: align_lagged(dates, load_fred_csv(os.path.join(fred_dir, f)), lag=1) for k, f in FRED_FILES.items()}
    n = len(dates)

    def change(x, k, relative):
        out = np.full(n, np.nan)
        out[k:] = (x[k:] / x[:-k] - 1.0) if relative else (x[k:] - x[:-k])
        return out

    cols = [raw["vix"], change(raw["vix"], 5, True), change(raw["usd"], 20, True),
            change(raw["real"], 20, False), raw["d10"] - raw["d2"]]
    return np.column_stack(cols)


def forward_drawdown_label(close, horizon, drop):
    """y[t] = 1 إذا هبط أدنى إغلاق خلال t+1..t+horizon إلى drop أو أكثر عن إغلاق t. nan في نهاية السلسلة."""
    n = len(close)
    y = np.full(n, np.nan)
    for t in range(n - horizon):
        y[t] = 1.0 if close[t + 1:t + horizon + 1].min() / close[t] - 1.0 <= -drop else 0.0
    return y


def fit_logistic(X, y, l2=L2, iterations=25):
    mean, std = X.mean(axis=0), X.std(axis=0)
    std[std == 0] = 1.0
    Z = np.column_stack([np.ones(len(X)), (X - mean) / std])
    w = np.zeros(Z.shape[1])
    penalty = l2 * np.eye(Z.shape[1])
    penalty[0, 0] = 0.0
    for _ in range(iterations):
        p = 1.0 / (1.0 + np.exp(-np.clip(Z @ w, -30, 30)))
        gradient = Z.T @ (p - y) + penalty @ w
        hessian = (Z.T * (p * (1 - p))) @ Z + penalty + 1e-8 * np.eye(Z.shape[1])
        step = np.linalg.solve(hessian, gradient)
        w -= step
        if np.max(np.abs(step)) < 1e-7:
            break
    return mean, std, w


def predict_logistic(params, X):
    mean, std, w = params
    Z = np.column_stack([np.ones(len(np.atleast_2d(X))), (np.atleast_2d(X) - mean) / std])
    return 1.0 / (1.0 + np.exp(-np.clip(Z @ w, -30, 30)))


def auc_score(y, p):
    """AUC بالرتب (Mann-Whitney)، يعيد nan إذا غاب أحد الصنفين."""
    pos, neg = int(y.sum()), int(len(y) - y.sum())
    if pos == 0 or neg == 0:
        return float("nan")
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p))
    sorted_p = p[order]
    i = 0
    while i < len(p):
        j = i
        while j + 1 < len(p) and sorted_p[j + 1] == sorted_p[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2.0) / (pos * neg))


def block_bootstrap_auc_lower(y, p, rng, block=BOOT_BLOCK, reps=BOOT_REPS):
    """الحد الأدنى (5%) لـ AUC بإعادة سحب كتل متتالية للحفاظ على الارتباط الزمني للنوافذ المتداخلة."""
    n = len(y)
    starts_max = max(n - block, 1)
    values = []
    for _ in range(reps):
        idx = np.concatenate([np.arange(s, min(s + block, n)) for s in rng.integers(0, starts_max, size=math.ceil(n / block))])[:n]
        auc = auc_score(y[idx], p[idx])
        if not math.isnan(auc):
            values.append(auc)
    return float(np.percentile(values, 5)) if values else float("nan")


def walk_forward(X, y, horizon, min_train=MIN_TRAIN, retrain_every=RETRAIN_EVERY, l2=L2):
    """تدريب توسعي مع فجوة horizon. يعيد (index, p_model, p_base) للصفوف المختبَرة."""
    n = len(y)
    idx, pm, pb = [], [], []
    params, base, last_fit = None, None, None
    for i in range(min_train + horizon, n):
        if params is None or i - last_fit >= retrain_every:
            end = i - horizon
            params = fit_logistic(X[:end], y[:end], l2)
            base = float(y[:end].mean())
            last_fit = i
        idx.append(i)
        pm.append(float(predict_logistic(params, X[i])[0]))
        pb.append(base)
    return np.array(idx), np.array(pm), np.array(pb)


def evaluate(X, y, horizon, seed=0, **kwargs):
    index, pm, pb = walk_forward(X, y, horizon, **kwargs)
    actual = y[index]
    if len(actual) < 200 or actual.sum() < 10:
        return {"ok": False, "reason": "بيانات أو أحداث غير كافية", "n_test": int(len(actual)), "events": int(actual.sum())}
    brier_model = float(np.mean((pm - actual) ** 2))
    brier_base = float(np.mean((pb - actual) ** 2))
    bss = 1.0 - brier_model / brier_base
    auc = auc_score(actual, pm)
    lower = block_bootstrap_auc_lower(actual, pm, np.random.default_rng(seed))
    passed = bool(bss > GATE_MIN_BSS and lower > GATE_MIN_AUC_LOWER)

    quint = np.quantile(pm, [0.2, 0.4, 0.6, 0.8])
    bucket = np.searchsorted(quint, pm)
    calibration = [{"bucket": int(b) + 1, "mean_pred": float(pm[bucket == b].mean()),
                    "event_rate": float(actual[bucket == b].mean()), "n": int((bucket == b).sum())}
                   for b in range(5) if (bucket == b).any()]
    return {
        "ok": True, "n_test": int(len(actual)), "events": int(actual.sum()),
        "base_rate": float(actual.mean()), "brier_model": brier_model, "brier_base": brier_base,
        "brier_skill_score": bss, "auc": auc, "auc_lower5": lower, "gate_passed": passed,
        "gate_rule": f"BSS>{GATE_MIN_BSS} و الحد الأدنى 5% لـ AUC (bootstrap بالكتل) > {GATE_MIN_AUC_LOWER}",
        "calibration_by_quintile": calibration,
        "first_test_index": int(index[0]),
    }


def build_inputs(gold, fred_dir, horizon, drop, use_macro):
    """يبني (X, y, dates) محاذاة على تواريخ t >= WARMUP، ويحذف الصفوف التي فيها nan أو بلا تسمية."""
    close = gold["close"]
    X = price_feature_matrix(close)
    dates = gold["dates"][WARMUP:]
    if use_macro:
        X = np.column_stack([X, macro_feature_matrix(gold["dates"], fred_dir)[WARMUP:]])
    y = forward_drawdown_label(close, horizon, drop)[WARMUP:]
    keep = ~(np.isnan(X).any(axis=1) | np.isnan(y))
    return X[keep], y[keep], [d for d, k in zip(dates, keep) if k]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", default="data/xauusd_d1_bid_2000_2026.csv")
    parser.add_argument("--fred", default="data/fred")
    parser.add_argument("--horizon", type=int, default=20)
    parser.add_argument("--drop", type=float, default=0.05)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)

    gold = load_gold_csv(args.gold)
    report = {"horizon": args.horizon, "drop": args.drop, "gold_range": [str(gold["dates"][0]), str(gold["dates"][-1])], "runs": {}}
    for name, use_macro in (("price_only", False), ("price_plus_macro", True)):
        X, y, dates = build_inputs(gold, args.fred, args.horizon, args.drop, use_macro)
        result = evaluate(X, y, args.horizon)
        if result.get("ok"):
            result["test_range"] = [str(dates[result["first_test_index"]]), str(dates[-1])]
        report["runs"][name] = result
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as file:
            file.write(text)
    print(text)
    return report


if __name__ == "__main__":
    main()
