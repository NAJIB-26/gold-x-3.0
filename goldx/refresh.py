"""تحديث سلاسل FRED اليومية الكاملة (منذ 2000) إلى data/fred بنفس صيغة الملفات الحالية.

يقرأ FRED_API_KEY من البيئة. التشغيل:  python -m goldx.refresh
"""
import csv
import os
import sys

import requests

FRED_URL = "https://api.stlouisfed.org/fred/series/observations"
SERIES = ("VIXCLS", "DTWEXBGS", "DFII10", "DGS10", "DGS2")
START = "2000-01-01"
MIN_ROWS = 1000


class RefreshError(Exception):
    pass


def fetch_series(series_id, api_key, http_get=None, start=START):
    """يعيد قائمة (تاريخ، قيمة) صالحة من FRED. لا يطبع المفتاح ولا يسرّبه في الأخطاء."""
    http_get = http_get or requests.get
    try:
        response = http_get(
            FRED_URL,
            params={"series_id": series_id, "api_key": api_key, "file_type": "json", "observation_start": start},
            timeout=(5, 30),
        )
        response.raise_for_status()
        observations = response.json()["observations"]
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        raise RefreshError(f"{series_id}: {type(exc).__name__}") from None

    rows = []
    for item in observations:
        try:
            value = float(item["value"])
        except (ValueError, KeyError, TypeError):
            continue  # FRED يضع "." للأيام الفارغة
        rows.append((item["date"], value))
    if len(rows) < MIN_ROWS:
        raise RefreshError(f"{series_id}: عدد المشاهدات غير كافٍ ({len(rows)})")
    return rows


def write_series(path, series_id, rows):
    """كتابة ذرّية: ملف مؤقت ثم استبدال، فلا يبقى ملف نصف مكتوب عند الفشل."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["observation_date", series_id])
        writer.writerows(rows)
    os.replace(tmp, path)


def refresh_all(out_dir, api_key, http_get=None):
    """يحدّث كل السلاسل؛ إذا فشلت إحداها تبقى ملفاتها القديمة كما هي ويُرفع خطأ في النهاية."""
    os.makedirs(out_dir, exist_ok=True)
    failures = []
    for series_id in SERIES:
        try:
            rows = fetch_series(series_id, api_key, http_get)
            write_series(os.path.join(out_dir, f"fred_{series_id}.csv"), series_id, rows)
            print(f"{series_id}: {len(rows)} rows, last {rows[-1][0]}")
        except RefreshError as exc:
            failures.append(str(exc))
            print(f"FAILED {exc}", file=sys.stderr)
    if failures:
        raise RefreshError("; ".join(failures))


def main():
    api_key = os.environ.get("FRED_API_KEY", "").strip()
    if not api_key:
        print("FRED_API_KEY is not configured.", file=sys.stderr)
        return 1
    try:
        refresh_all(os.path.join("data", "fred"), api_key)
    except RefreshError:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
