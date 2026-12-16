"""معايرة Walk-Forward ونموذج مخاطر الهبوط الحاد (2000–2026) بلغة بايثون القياسية."""
import csv
import datetime
import json
import math
import os
import random
from functools import lru_cache

WARMUP = 252
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_GOLD_CSV = os.path.join(BASE_DIR, "data", "xauusd_d1_bid_2000_2026.csv")
DEFAULT_FRED_DIR = os.path.join(BASE_DIR, "data", "fred")
DEFAULT_BUNDLE_JSON = os.path.join(BASE_DIR, "data", "tail_risk_bundle.json")


def load_gold_csv(path=DEFAULT_GOLD_CSV):
    """تحميل بيانات الذهب التاريخية (أيام العمل فقط، مرتبة، بلا تكرار)."""
    rows = {}
    with open(path, encoding="utf-8") as file:
        for row in csv.DictReader(file):
            try:
                day = datetime.datetime.fromtimestamp(int(row["timestamp"]) / 1000, datetime.timezone.utc).date()
                values = [float(row[k]) for k in ("open", "high", "low", "close")]
            except (KeyError, ValueError, TypeError):
                continue
            if day.weekday() >= 5 or min(values) <= 0 or not all(math.isfinite(v) for v in values):
                continue
            rows[day] = values
    days = sorted(rows)
    return {
        "dates": days,
        "open": [rows[d][0] for d in days],
        "high": [rows[d][1] for d in days],
        "low": [rows[d][2] for d in days],
        "close": [rows[d][3] for d in days],
    }


def load_fred_csv(path):
    """قراءة سلسلة FRED من CSV وإرجاع dict من التاريخ إلى القيمة."""
    series = {}
    with open(path, encoding="utf-8") as file:
        reader = csv.reader(file)
        next(reader, None)
        for row in reader:
            if len(row) < 2:
                continue
            try:
                val = float(row[1])
                if math.isfinite(val):
                    series[datetime.date.fromisoformat(row[0][:10])] = val
            except (ValueError, TypeError):
                continue
    return series


def align_lagged(dates, series, lag=1):
    """محاذاة السلسلة على تواريخ الذهب مع تأخير lag جلسة لمنع تسرب المستقبل."""
    keys = sorted(series)
    out = [None] * len(dates)
    j = -1
    for i, day in enumerate(dates):
        while j + 1 < len(keys) and keys[j + 1] <= day:
            j += 1
        if j >= 0:
            out[i] = series[keys[j]]
    if lag > 0:
        out = ([None] * lag) + out[:-lag]
    return out


def _rsi_at(close, t, period=14):
    gains = 0.0
    losses = 0.0
    for k in range(t - period + 1, t + 1):
        diff = close[k] - close[k - 1]
        if diff > 0:
            gains += diff
        elif diff < 0:
            losses -= diff
    gains /= period
    losses /= period
    if losses == 0.0:
        return 1.0 if gains > 0.0 else 0.5
    return (100.0 - 100.0 / (1.0 + gains / losses)) / 100.0


def _std(values):
    n = len(values)
    if n < 2:
        return 0.0
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(max(0.0, var))


def price_features_at(close, logp, daily_rets, t):
    """ميزات السعر عند الزمن t (بيانات حتى t فقط، بلا تسرب مستقبلي)."""
    vol20 = _std(daily_rets[t - 19 : t + 1])
    vol60 = _std(daily_rets[t - 59 : t + 1])
    ma50 = sum(close[t - 49 : t + 1]) / 50.0
    ma200 = sum(close[t - 199 : t + 1]) / 200.0
    peak252 = max(logp[t - 251 : t + 1])
    return [
        vol20,
        vol20 / vol60 if vol60 > 0 else 1.0,
        logp[t] - logp[t - 20],
        logp[t] - logp[t - 60],
        logp[t] - math.log(ma50),
        logp[t] - math.log(ma200),
        logp[t] - peak252,
        _rsi_at(close, t),
    ]


def price_feature_matrix(close):
    """بناء مصفوفة الميزات التاريخية لجميع النقاط t >= WARMUP."""
    logp = [math.log(c) for c in close]
    daily_rets = [0.0] + [logp[i] - logp[i - 1] for i in range(1, len(logp))]
    return [price_features_at(close, logp, daily_rets, t) for t in range(WARMUP, len(close))]


def _solve_linear_system(A, b):
    """حل نظام خطي Ax = b بطريقة الحذف الغاوسي مع تبديل الصفوف."""
    m = len(b)
    mat = [list(A[i]) + [b[i]] for i in range(m)]
    for col in range(m):
        pivot = max(range(col, m), key=lambda r: abs(mat[r][col]))
        mat[col], mat[pivot] = mat[pivot], mat[col]
        diag = mat[col][col]
        if abs(diag) < 1e-12:
            diag = 1e-12
        for j in range(col, m + 1):
            mat[col][j] /= diag
        for r in range(m):
            if r == col:
                continue
            factor = mat[r][col]
            if factor == 0.0:
                continue
            for j in range(col, m + 1):
                mat[r][j] -= factor * mat[col][j]
    return [mat[i][m] for i in range(m)]


def _standardize_fit(X):
    n = len(X)
    d = len(X[0])
    mean = [sum(row[j] for row in X) / n for j in range(d)]
    std = []
    for j in range(d):
        var = sum((row[j] - mean[j]) ** 2 for row in X) / n
        s = math.sqrt(var)
        std.append(s if s > 0 else 1.0)
    return mean, std


def fit_ridge(X, y, alpha=500.0):
    """تدريب انحدار Ridge ببايثون القياسية."""
    n = len(X)
    d = len(X[0])
    mean, std = _standardize_fit(X)
    intercept = sum(y) / n

    Z = [[(row[j] - mean[j]) / std[j] for j in range(d)] for row in X]
    A = [[0.0] * d for _ in range(d)]
    rhs = [0.0] * d
    for i in range(n):
        zi = Z[i]
        yi = y[i] - intercept
        for j in range(d):
            rhs[j] += zi[j] * yi
            for k in range(j, d):
                A[j][k] += zi[j] * zi[k]
    for j in range(d):
        A[j][j] += alpha
        for k in range(j):
            A[j][k] = A[k][j]
    weights = _solve_linear_system(A, rhs)
    return mean, std, weights, intercept


def predict_ridge(params, row):
    mean, std, weights, intercept = params
    return intercept + sum(((row[j] - mean[j]) / std[j]) * weights[j] for j in range(len(weights)))


def fit_logistic(X, y, l2=100.0, iterations=25):
    """تدريب انحدار لوجستي منتظم L2 بطريقة Newton-Raphson."""
    n = len(X)
    d = len(X[0])
    mean, std = _standardize_fit(X)
    Z = [[1.0] + [(row[j] - mean[j]) / std[j] for j in range(d)] for row in X]
    m = d + 1
    w = [0.0] * m

    for _ in range(iterations):
        grad = [0.0] * m
        hess = [[0.0] * m for _ in range(m)]
        for i in range(n):
            zi = Z[i]
            dot = sum(zi[j] * w[j] for j in range(m))
            dot = max(-30.0, min(30.0, dot))
            p = 1.0 / (1.0 + math.exp(-dot))
            err = p - y[i]
            weight = p * (1.0 - p)
            for j in range(m):
                grad[j] += zi[j] * err
                for k in range(j, m):
                    hess[j][k] += zi[j] * zi[k] * weight
        for j in range(m):
            if j > 0:
                grad[j] += l2 * w[j]
                hess[j][j] += l2
            hess[j][j] += 1e-8
            for k in range(j):
                hess[j][k] = hess[k][j]
        step = _solve_linear_system(hess, grad)
        for j in range(m):
            w[j] -= step[j]
        if max(abs(s) for s in step) < 1e-7:
            break
    return mean, std, w


def predict_logistic(params, row):
    mean, std, w = params
    dot = w[0] + sum(((row[j] - mean[j]) / std[j]) * w[j + 1] for j in range(len(mean)))
    dot = max(-30.0, min(30.0, dot))
    return 1.0 / (1.0 + math.exp(-dot))


def diebold_mariano(err_model, err_base, horizon):
    """اختبار Diebold-Mariano بخطأ مربع وتصحيح Newey-West للنوافذ المتداخلة."""
    n = len(err_model)
    if n < 10:
        return float("nan"), float("nan")
    d = [em * em - eb * eb for em, eb in zip(err_model, err_base)]
    mean_d = sum(d) / n
    dc = [val - mean_d for val in d]
    lags = max(horizon - 1, 0)
    long_run = sum(v * v for v in dc) / n
    for lag in range(1, lags + 1):
        weight = 1.0 - lag / (lags + 1.0)
        cov = sum(dc[i] * dc[i - lag] for i in range(lag, n)) / n
        long_run += 2.0 * weight * cov
    if long_run <= 0:
        return float("nan"), float("nan")
    stat = mean_d / math.sqrt(long_run / n)
    p_val = math.erfc(abs(stat) / math.sqrt(2.0))
    return stat, p_val


def auc_score(y, p):
    pos = int(sum(y))
    neg = len(y) - pos
    if pos == 0 or neg == 0:
        return float("nan")
    indexed = sorted(range(len(p)), key=lambda i: p[i])
    ranks = [0.0] * len(p)
    i = 0
    while i < len(p):
        j = i
        while j + 1 < len(p) and p[indexed[j + 1]] == p[indexed[i]]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k]] = avg_rank
        i = j + 1
    rank_sum_pos = sum(ranks[idx] for idx in range(len(y)) if y[idx] == 1)
    return (rank_sum_pos - pos * (pos + 1) / 2.0) / (pos * neg)


def block_bootstrap_auc_lower(y, p, seed=0, block=20, reps=250):
    n = len(y)
    rng = random.Random(seed)
    starts_max = max(n - block, 1)
    aucs = []
    blocks_needed = math.ceil(n / block)
    for _ in range(reps):
        idx = []
        for _ in range(blocks_needed):
            s = rng.randrange(0, starts_max)
            idx.extend(range(s, min(s + block, n)))
        idx = idx[:n]
        a = auc_score([y[i] for i in idx], [p[i] for i in idx])
        if not math.isnan(a):
            aucs.append(a)
    if not aucs:
        return float("nan")
    aucs.sort()
    pos = int(0.05 * (len(aucs) - 1))
    return aucs[pos]


def evaluate_return_ridge(close, horizon=5, min_train=750, retrain_every=60, alpha=500.0):
    """اختبار Walk-Forward لنموذج Ridge على عوائد الذهب، مع بوابة Diebold-Mariano."""
    logp = [math.log(c) for c in close]
    daily_rets = [0.0] + [logp[i] - logp[i - 1] for i in range(1, len(logp))]
    X, y = [], []
    for t in range(WARMUP, len(close) - horizon):
        X.append(price_features_at(close, logp, daily_rets, t))
        y.append(logp[t + horizon] - logp[t])

    n = len(y)
    if n <= min_train + horizon + 30:
        return {"ok": False, "reason": "بيانات غير كافية"}

    actual, preds = [], []
    params = None
    last_fit = None
    for i in range(min_train + horizon, n):
        if params is None or i - last_fit >= retrain_every:
            params = fit_ridge(X[: i - horizon], y[: i - horizon], alpha=alpha)
            last_fit = i
        actual.append(y[i])
        preds.append(predict_ridge(params, X[i]))

    err_model = [a - p for a, p in zip(actual, preds)]
    err_zero = actual
    sse_m = sum(e * e for e in err_model)
    sse_z = sum(e * e for e in err_zero)
    r2_oos = 1.0 - sse_m / sse_z if sse_z > 0 else 0.0
    stat, p_val = diebold_mariano(err_model, err_zero, horizon)
    nonzero = [i for i, a in enumerate(actual) if a != 0]
    dir_acc = (
        sum(1 for i in nonzero if (preds[i] > 0 and actual[i] > 0) or (preds[i] < 0 and actual[i] < 0))
        / len(nonzero)
    )
    passed = bool(r2_oos > 0.0 and not math.isnan(p_val) and p_val < 0.05 and stat < 0)
    return {
        "ok": True,
        "horizon": horizon,
        "n_test": len(actual),
        "mae_model_pct": sum(abs(e) for e in err_model) / len(actual) * 100.0,
        "mae_no_change_pct": sum(abs(e) for e in err_zero) / len(actual) * 100.0,
        "r2_oos": r2_oos,
        "dm_stat": None if math.isnan(stat) else stat,
        "dm_p_value": None if math.isnan(p_val) else p_val,
        "dir_acc_pct": dir_acc * 100.0,
        "gate_passed": passed,
    }


@lru_cache(maxsize=2)
def fit_tail_risk_bundle(gold_csv=DEFAULT_GOLD_CSV, horizon=20, drop=0.05, l2=100.0, min_train=750, retrain_every=60):
    """تدريب ومعايرة رادار الهبوط الحاد (≥5% خلال 20 جلسة) على بيانات 2000–2026."""
    if not os.path.exists(gold_csv):
        return {"ok": False, "reason": "ملف البيانات التاريخية غير متاح"}

    gold = load_gold_csv(gold_csv)
    close = gold["close"]
    dates = gold["dates"][WARMUP:]
    X_all = price_feature_matrix(close)

    # تسمية الهبوط الحاد: أدنى إغلاق خلال horizon جلسة قادمة <= (1 - drop) * إغلاق اليوم
    X, y, valid_dates = [], [], []
    for idx, t in enumerate(range(WARMUP, len(close) - horizon)):
        future_min = min(close[t + 1 : t + horizon + 1])
        label = 1.0 if (future_min / close[t] - 1.0) <= -drop else 0.0
        X.append(X_all[idx])
        y.append(label)
        valid_dates.append(dates[idx])

    n = len(y)
    if n <= min_train + horizon + 200:
        return {"ok": False, "reason": "بيانات غير كافية"}

    pm, pb, actual, test_idx = [], [], [], []
    params = None
    base = None
    last_fit = None
    for i in range(min_train + horizon, n):
        if params is None or i - last_fit >= retrain_every:
            end = i - horizon
            params = fit_logistic(X[:end], y[:end], l2=l2)
            base = sum(y[:end]) / len(y[:end])
            last_fit = i
        pm.append(predict_logistic(params, X[i]))
        pb.append(base)
        actual.append(y[i])
        test_idx.append(i)

    brier_model = sum((p - a) ** 2 for p, a in zip(pm, actual)) / len(actual)
    brier_base = sum((p - a) ** 2 for p, a in zip(pb, actual)) / len(actual)
    bss = 1.0 - brier_model / brier_base if brier_base > 0 else 0.0
    auc = auc_score(actual, pm)
    auc_low = block_bootstrap_auc_lower(actual, pm, seed=0)
    gate_passed = bool(bss > 0.0 and not math.isnan(auc_low) and auc_low > 0.5)

    sorted_pm = sorted(pm)
    cut = sorted_pm[int((2 / 3) * (len(sorted_pm) - 1))]
    levels = []
    for b, label in ((0, "عادي"), (1, "مرتفع")):
        subset = [i for i, p in enumerate(pm) if (1 if p > cut else 0) == b]
        levels.append({
            "level": label,
            "event_rate": sum(actual[i] for i in subset) / len(subset) if subset else 0.0,
            "mean_prob": sum(pm[i] for i in subset) / len(subset) if subset else 0.0,
            "n": len(subset),
        })

    final_params = fit_logistic(X, y, l2=l2)
    return {
        "ok": True,
        "horizon": horizon,
        "drop": drop,
        "model": f"انحدار لوجستي منتظم على ميزات السعر (L2={int(l2)})",
        "params": final_params,
        "cut": cut,
        "base_rate": sum(actual) / len(actual),
        "n_test": len(actual),
        "events": int(sum(actual)),
        "brier_skill_score": bss,
        "auc": auc,
        "auc_lower5": auc_low,
        "gate_passed": gate_passed,
        "test_range": [str(valid_dates[test_idx[0]]), str(valid_dates[test_idx[-1]])],
        "levels": levels,
        "as_of": str(gold["dates"][-1]),
        "latest_prob": predict_logistic(final_params, X_all[-1]),
    }


@lru_cache(maxsize=2)
def load_or_fit_tail_risk_bundle(bundle_path=DEFAULT_BUNDLE_JSON, gold_csv=DEFAULT_GOLD_CSV):
    """تحميل حزمة المعايرة الجاهزة (أقل من 1 مللي ثانية) أو تدريبها عند غيابها."""
    if os.path.exists(bundle_path):
        try:
            with open(bundle_path, "r", encoding="utf-8") as file:
                data = json.load(file)
            if isinstance(data, dict) and data.get("ok") and data.get("params"):
                return data
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    return fit_tail_risk_bundle(gold_csv=gold_csv)


def save_tail_risk_bundle(bundle_path=DEFAULT_BUNDLE_JSON, gold_csv=DEFAULT_GOLD_CSV):
    """حفظ نتائج المعايرة التاريخية (2000–2026) للاستخدام السريع في التطبيق والاختبارات."""
    bundle = fit_tail_risk_bundle(gold_csv=gold_csv)
    if bundle.get("ok"):
        os.makedirs(os.path.dirname(bundle_path), exist_ok=True)
        with open(bundle_path, "w", encoding="utf-8") as file:
            json.dump(bundle, file, ensure_ascii=False, indent=2)
    return bundle


def predict_tail_risk_20d(chart_closes=None):
    """حساب خطر الهبوط الحاد 5%+ خلال 20 جلسة على آخر إغلاقات حية أو التاريخية."""
    bundle = load_or_fit_tail_risk_bundle()
    if not bundle.get("ok"):
        return bundle

    prob = bundle["latest_prob"]
    if chart_closes and len(chart_closes) > WARMUP:
        clean = [float(c) for c in chart_closes if c is not None and math.isfinite(float(c)) and float(c) > 0]
        if len(clean) > WARMUP:
            feats = price_feature_matrix(clean)[-1]
            prob = predict_logistic(bundle["params"], feats)

    level = "مرتفع" if prob > bundle["cut"] else "عادي"
    return {
        "ok": True,
        "horizon": bundle["horizon"],
        "drop": bundle["drop"],
        "probability": prob,
        "level": level,
        "cut": bundle["cut"],
        "base_rate": bundle["base_rate"],
        "auc": bundle["auc"],
        "auc_lower5": bundle["auc_lower5"],
        "brier_skill_score": bundle["brier_skill_score"],
        "gate_passed": bundle["gate_passed"],
        "n_test": bundle["n_test"],
        "test_range": bundle["test_range"],
        "levels": bundle["levels"],
        "model": bundle["model"],
        "as_of": bundle["as_of"],
    }
