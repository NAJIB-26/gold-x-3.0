"""ميزات الأسعار وهدف التنبؤ. كل ميزة عند الزمن t تستخدم بيانات حتى t فقط (بلا تسرّب من المستقبل)."""
import numpy as np

FEATURE_NAMES = ("ret1", "ret5", "ret20", "vol20", "rsi14", "dist_ma50")
WARMUP = 50  # أقل عدد شموع قبل أن تكتمل كل الميزات


def _rsi(close, t, period=14):
    diffs = np.diff(close[t - period:t + 1])
    gains = diffs[diffs > 0].sum() / period
    losses = -diffs[diffs < 0].sum() / period
    if losses == 0:
        return 100.0 if gains > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + gains / losses)


def build_dataset(close, horizon):
    """يعيد (X, y, t_index): ميزات الزمن t وهدف = لوغاريتم العائد على horizon جلسة قادمة.

    الصفوف التي ليس لها هدف كامل (آخر horizon شمعة) تُستبعد من التدريب والاختبار،
    ويمكن الحصول على ميزات آخر نقطة من latest_features().
    """
    close = np.asarray(close, dtype=float)
    logp = np.log(close)
    rows, targets, index = [], [], []
    for t in range(WARMUP, len(close) - horizon):
        rows.append(_row(close, logp, t))
        targets.append(logp[t + horizon] - logp[t])
        index.append(t)
    return np.array(rows), np.array(targets), np.array(index)


def _row(close, logp, t):
    daily = np.diff(logp[t - 20:t + 1])
    ma50 = close[t - 49:t + 1].mean()
    return [
        logp[t] - logp[t - 1],
        logp[t] - logp[t - 5],
        logp[t] - logp[t - 20],
        daily.std(ddof=1),
        _rsi(close, t) / 100.0,
        logp[t] - np.log(ma50),
    ]


def latest_features(close):
    """ميزات آخر نقطة (للتوقع الحي)."""
    close = np.asarray(close, dtype=float)
    if len(close) <= WARMUP:
        raise ValueError(f"نحتاج أكثر من {WARMUP} شمعة")
    return np.array(_row(close, np.log(close), len(close) - 1))
