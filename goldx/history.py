"""تحميل تاريخ الذهب (CSV بصيغة timestamp بالميلي ثانية) وسلاسل FRED اليومية، ومحاذاتها بلا تسرّب."""
import csv
import datetime

import numpy as np


def load_gold_csv(path):
    """يعيد dict بمفاتيح dates وopen وhigh وlow وclose (أيام العمل فقط، مرتبة، بلا تكرار)."""
    rows = {}
    with open(path, encoding="utf-8") as file:
        for row in csv.DictReader(file):
            try:
                day = datetime.datetime.fromtimestamp(int(row["timestamp"]) / 1000, datetime.timezone.utc).date()
                values = [float(row[k]) for k in ("open", "high", "low", "close")]
            except (KeyError, ValueError, TypeError):
                continue
            if day.weekday() >= 5 or min(values) <= 0 or not np.all(np.isfinite(values)):
                continue
            rows[day] = values
    days = sorted(rows)
    arr = np.array([rows[d] for d in days], dtype=float)
    return {"dates": days, "open": arr[:, 0], "high": arr[:, 1], "low": arr[:, 2], "close": arr[:, 3]}


def load_fred_csv(path):
    """يقرأ ملف FRED (date,value) ويعيد dict تاريخ->قيمة، متخطياً القيم الفارغة."""
    series = {}
    with open(path, encoding="utf-8") as file:
        reader = csv.reader(file)
        next(reader, None)
        for row in reader:
            if len(row) < 2:
                continue
            try:
                series[datetime.date.fromisoformat(row[0][:10])] = float(row[1])
            except (ValueError, TypeError):
                continue
    return series


def align_lagged(dates, series, lag=1):
    """قيمة السلسلة على تواريخ الذهب مع ملء أمامي ثم تأخير lag جلسة (لا نستخدم قيمة اليوم نفسه).

    يعيد مصفوفة بطول dates، وقيم nan قبل أول مشاهدة.
    """
    keys = sorted(series)
    out = np.full(len(dates), np.nan)
    j = -1
    for i, day in enumerate(dates):
        while j + 1 < len(keys) and keys[j + 1] <= day:
            j += 1
        if j >= 0:
            out[i] = series[keys[j]]
    if lag > 0:
        out = np.concatenate([np.full(lag, np.nan), out[:-lag]])
    return out
