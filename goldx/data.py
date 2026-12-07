"""تحميل التاريخ اليومي للذهب كمصفوفات numpy، بلا شموع عطلة نهاية الأسبوع."""
import datetime
import json

import numpy as np


def load_chart(path):
    """يقرأ chart_data.json ويعيد (dates, close) مرتبة زمنياً بأيام العمل فقط وبلا قيم غير صالحة."""
    with open(path, encoding="utf-8") as file:
        chart = json.load(file)
    rows = {}
    for day, close in zip(chart["dates"], chart["close"]):
        try:
            parsed = datetime.date.fromisoformat(str(day)[:10])
            value = float(close)
        except (ValueError, TypeError):
            continue
        if parsed.weekday() >= 5 or not np.isfinite(value) or value <= 0:
            continue
        rows[parsed.isoformat()] = value
    dates = sorted(rows)
    return dates, np.array([rows[d] for d in dates], dtype=float)
