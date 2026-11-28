import csv
import io
import json
import math
import os
import tempfile
from datetime import datetime, timezone

import requests

TWELVE_DATA_BASE = "https://api.twelvedata.com"
XAUS_BASE = "https://xaus.com/api/v1"
REQUEST_TIMEOUT = (5, 15)
REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/csv, */*",
}

# قيم مساعدة فقط عند عدم وجود لقطة سابقة. ستظهر كمؤشرات احتياطية في التطبيق.
INDICATOR_DEFAULTS = {
    "dxy_value": 104.3,
    "dxy_change": 0.0,
    "nasdaq_value": 22000.0,
    "sp500_change_5d": 0.0,
    "vix": 20.0,
    "treasury_yield": 4.92,
    "gold_equity_corr": 0.45,
    "gold_ai_correlation": 0.45,
    "volume_spike": 1.0,
}
SOURCE_KEYS = ("gold", "vix", "dxy", "nasdaq", "treasury")
STOOQ_INDICATORS = {
    "dxy_value": ("https://stooq.com/q/l/?s=^dxy&f=sd2t2ohlcv&h&e=csv", "dxy"),
    "nasdaq_value": ("https://stooq.com/q/l/?s=^ndq&f=sd2t2ohlcv&h&e=csv", "nasdaq"),
    "vix": ("https://stooq.com/q/l/?s=^vix&f=sd2t2ohlcv&h&e=csv", "vix"),
    "treasury_yield": ("https://stooq.com/q/l/?s=10yusy.b&f=sd2t2ohlcv&h&e=csv", "treasury"),
}
CONVEXTRADE_INDICATORS = {
    "vix": ("https://convextrade.com/api/public/metrics/vixcls", "vixcls", "vix"),
    "treasury_yield": (
        "https://convextrade.com/api/public/metrics/dgs10",
        "dgs10",
        "treasury",
    ),
}


class DataSourceError(Exception):
    """خطأ مصدر بيانات برسالة آمنة لا تكشف مفاتيح API."""


def _get_json(url, params=None):
    try:
        response = requests.get(
            url,
            params=params,
            timeout=REQUEST_TIMEOUT,
            headers=REQUEST_HEADERS,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.HTTPError as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", "unknown")
        raise DataSourceError(f"HTTP {status_code}") from None
    except requests.RequestException as exc:
        # تجنب طباعة عنوان الطلب، فقد يحتوي على مفتاح API ضمن query string.
        raise DataSourceError(type(exc).__name__) from None
    except ValueError:
        raise DataSourceError("invalid JSON response") from None
    return payload


def _positive_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _date_string(value):
    """تحويل أوقات XAUS الرقمية أو النصية إلى صيغة يقبلها مخطط Streamlit."""
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        timestamp = float(value)
        if abs(timestamp) > 100_000_000_000:
            timestamp /= 1000.0
        try:
            return datetime.fromtimestamp(timestamp, tz=timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None

    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.date().isoformat()
    except ValueError:
        # Twelve Data daily bars are normally YYYY-MM-DD; retain that date only.
        return text[:10] if len(text) >= 10 else None


def _normalise_bars(points, date_key, open_key, high_key, low_key, close_key):
    if not isinstance(points, list):
        return None

    rows = {}
    for point in points:
        if not isinstance(point, dict):
            continue
        date = _date_string(point.get(date_key))
        open_price = _positive_number(point.get(open_key))
        high_price = _positive_number(point.get(high_key))
        low_price = _positive_number(point.get(low_key))
        close_price = _positive_number(point.get(close_key))
        if not date or None in (open_price, high_price, low_price, close_price):
            continue
        if low_price > min(open_price, close_price) or high_price < max(open_price, close_price):
            continue
        if low_price > high_price:
            continue
        rows[date] = (open_price, high_price, low_price, close_price)

    if len(rows) < 2:
        return None

    dates = sorted(rows)
    return {
        "dates": dates,
        "open": [round(rows[date][0], 6) for date in dates],
        "high": [round(rows[date][1], 6) for date in dates],
        "low": [round(rows[date][2], 6) for date in dates],
        "close": [round(rows[date][3], 6) for date in dates],
    }


def fetch_twelve_data():
    """جلب السعر والشموع اليومية من Twelve Data، أو الإرجاع دون تغيير الملفات."""
    api_key = os.environ.get("TWELVE_DATA_API_KEY", "").strip()
    if not api_key:
        print("Twelve Data skipped: TWELVE_DATA_API_KEY is not configured.")
        return None, None

    try:
        chart_response = _get_json(
            f"{TWELVE_DATA_BASE}/time_series",
            {
                "symbol": "XAU/USD",
                "interval": "1day",
                "outputsize": 500,
                "order": "desc",
                "apikey": api_key,
            },
        )
        if not isinstance(chart_response, dict):
            raise DataSourceError("time_series returned an unexpected response format")
        if chart_response.get("status") != "ok":
            raise DataSourceError("time_series did not return status=ok")

        chart_data = _normalise_bars(
            chart_response.get("values"), "datetime", "open", "high", "low", "close"
        )
        if chart_data is None:
            raise DataSourceError("time_series returned no valid OHLC bars")

        price_response = _get_json(
            f"{TWELVE_DATA_BASE}/price",
            {"symbol": "XAU/USD", "apikey": api_key},
        )
        if not isinstance(price_response, dict):
            raise DataSourceError("price endpoint returned an unexpected response format")
        current_price = _positive_number(price_response.get("price"))
        if current_price is None:
            raise DataSourceError("price endpoint returned no valid price")

        previous_close = chart_data["close"][-2]
        price_change = current_price / previous_close - 1 if previous_close else 0.0
        live_data = {
            "current_price": current_price,
            "price_change": price_change,
            "source_name": "Twelve Data (XAU/USD)",
        }
        return live_data, chart_data
    except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
        print(f"Twelve Data failed: {exc}")
        return None, None


def _fetch_stooq_close(url):
    try:
        response = requests.get(
            url,
            timeout=REQUEST_TIMEOUT,
            headers=REQUEST_HEADERS,
        )
        response.raise_for_status()
    except requests.HTTPError as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", "unknown")
        raise DataSourceError(f"HTTP {status_code}") from None
    reader = csv.DictReader(io.StringIO(response.text.lstrip("\ufeff").strip()))
    if not reader.fieldnames:
        raise DataSourceError("Stooq returned an empty CSV")

    close_column = next(
        (name for name in reader.fieldnames if name.strip().strip('"').lower() == "close"),
        None,
    )
    if close_column is None:
        raise DataSourceError("Stooq CSV has no Close column")

    rows = list(reader)
    if not rows:
        raise DataSourceError("Stooq CSV has no data rows")
    close = _positive_number(rows[-1].get(close_column))
    if close is None:
        raise DataSourceError("Stooq returned an invalid Close value")
    return close


def fetch_stooq_macro():
    """جلب DXY وناسداك وVIX وعائد 10 سنوات من نقاط Stooq بصيغة CSV."""
    values = {}
    sources = {}

    for data_key, (url, source_key) in STOOQ_INDICATORS.items():
        try:
            values[data_key] = _fetch_stooq_close(url)
            sources[source_key] = "Stooq"
            print(f"Indicator updated from Stooq: {source_key}.")
        except (DataSourceError, requests.RequestException, csv.Error, ValueError, TypeError) as exc:
            values[data_key] = None
            sources[source_key] = None
            error = str(exc) if isinstance(exc, DataSourceError) else type(exc).__name__
            print(f"Stooq unavailable for {source_key}; fallback will be used ({error}).")

    return values, sources


def _extract_metric_value(payload, metric_key):
    """استخراج آخر قيمة رقمية من استجابات JSON عامة ومهيكلة."""
    if isinstance(payload, dict):
        preferred_keys = (metric_key, "value", "close", "price", "latest", "last")
        lower_keys = {str(key).lower(): key for key in payload}
        for preferred in preferred_keys:
            actual_key = lower_keys.get(preferred.lower())
            if actual_key is None:
                continue
            item = payload[actual_key]
            value = _positive_number(item)
            if value is not None:
                return value
            nested = _extract_metric_value(item, metric_key)
            if nested is not None:
                return nested

        for container in ("observations", "data", "results", "values", "series"):
            actual_key = lower_keys.get(container)
            if actual_key is not None:
                value = _extract_metric_value(payload[actual_key], metric_key)
                if value is not None:
                    return value
        return None

    if isinstance(payload, list):
        rows = payload
        if all(isinstance(row, dict) for row in rows):
            rows = sorted(
                rows,
                key=lambda row: str(row.get("date", row.get("datetime", ""))),
            )
        for item in reversed(rows):
            value = _extract_metric_value(item, metric_key)
            if value is not None:
                return value
        return None

    return _positive_number(payload)


def fetch_convextrade_metric(url, metric_key):
    """جلب قيمة احتياطية من واجهة ConvexTrade العامة."""
    payload = _get_json(url)
    value = _extract_metric_value(payload, metric_key)
    if value is None:
        raise DataSourceError("ConvexTrade response contains no valid metric value")
    return value


def fetch_xaus_api():
    """مصدر احتياطي بلا مفتاح باستخدام مسار XAUS الموثق للشموع اليومية."""
    try:
        response = _get_json(
            f"{XAUS_BASE}/chart",
            {"symbol": "xau", "range": "2y", "interval": "1d"},
        )
        if not isinstance(response, dict):
            raise DataSourceError("chart endpoint returned an unexpected response format")
        chart_data = _normalise_bars(
            response.get("points"), "t", "o", "h", "l", "c"
        )
        if chart_data is None:
            raise DataSourceError("chart endpoint returned no valid OHLC bars")

        current_price = chart_data["close"][-1]
        previous_close = chart_data["close"][-2]
        price_change = current_price / previous_close - 1 if previous_close else 0.0
        state = response.get("data_state")
        state = state if isinstance(state, dict) else {}
        is_stale = state.get("status") == "stale" or response.get("stale") is True
        source_name = "⚠️ XAUS (بيانات مخزنة مؤقتًا)" if is_stale else "XAUS (XAU/USD)"
        return {
            "current_price": current_price,
            "price_change": price_change,
            "source_name": source_name,
        }, chart_data
    except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
        print(f"XAUS failed: {exc}")
        return None, None


def _read_previous_data():
    try:
        with open("data.json", "r", encoding="utf-8") as file:
            result = json.load(file)
        return result if isinstance(result, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _build_data(previous_data, gold_data):
    data = dict(previous_data)
    sources = previous_data.get("sources")
    sources = dict(sources) if isinstance(sources, dict) else {}

    data["current_price"] = gold_data["current_price"]
    data["price_change"] = gold_data["price_change"]
    sources["gold"] = gold_data["source_name"]

    # لا نستبدل المؤشرات الأخرى بأرقام ثابتة عند نجاح جلب الذهب فقط.
    # نحتفظ بآخر قيمة سليمة ونبيّن بوضوح أنها ليست تحديثًا جديدًا.
    for key, default_value in INDICATOR_DEFAULTS.items():
        value = _positive_number(previous_data.get(key))
        if value is None and key in ("dxy_change", "sp500_change_5d", "gold_equity_corr", "gold_ai_correlation"):
            try:
                candidate = float(previous_data.get(key))
                value = candidate if math.isfinite(candidate) else None
            except (TypeError, ValueError):
                value = None
        if value is None:
            data[key] = default_value
        else:
            data[key] = value

    for key in SOURCE_KEYS:
        if key == "gold":
            continue
        sources[key] = "⚠️ احتياطي — قيمة محفوظة مسبقًا، وقد تكون افتراضية"

    data["sources"] = sources
    data["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # منع قيم NaN أو Infinity القديمة من جعل ملف JSON غير صالح.
    for key, value in list(data.items()):
        if isinstance(value, float) and not math.isfinite(value):
            data.pop(key)
    return data


def _atomic_save(data, chart_data):
    """كتابة الملفات المؤقتة أولاً ثم استبدال الملفات الأصلية ذريًا."""
    payloads = (("data.json", data), ("chart_data.json", chart_data))
    temporary_files = []
    try:
        for destination, payload in payloads:
            directory = os.path.dirname(os.path.abspath(destination))
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=directory,
                prefix=f".{os.path.basename(destination)}.",
                suffix=".tmp",
                delete=False,
            ) as file:
                json.dump(payload, file, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                file.flush()
                os.fsync(file.fileno())
                temporary_files.append((file.name, destination))

        for temporary_path, destination in temporary_files:
            os.replace(temporary_path, destination)
    finally:
        for temporary_path, _ in temporary_files:
            if os.path.exists(temporary_path):
                os.unlink(temporary_path)


def fetch_and_save():
    print("Starting gold data update (Twelve Data -> XAUS fallback)...")
    previous_data = _read_previous_data()

    gold_data, chart_data = fetch_twelve_data()
    if not gold_data or not chart_data:
        print("Trying XAUS as the fallback gold data source...")
        gold_data, chart_data = fetch_xaus_api()

    if not gold_data or not chart_data:
        print("CRITICAL: All gold data sources failed. Keeping existing JSON files unchanged.")
        return False

    try:
        indicator_values, indicator_sources = fetch_stooq_macro()
        for data_key, fallback_value in (
            ("dxy_value", INDICATOR_DEFAULTS["dxy_value"]),
            ("nasdaq_value", INDICATOR_DEFAULTS["nasdaq_value"]),
            ("vix", INDICATOR_DEFAULTS["vix"]),
            ("treasury_yield", INDICATOR_DEFAULTS["treasury_yield"]),
        ):
            if indicator_values.get(data_key) is not None:
                continue

            source_key = next(
                source_key
                for field, (_, source_key) in STOOQ_INDICATORS.items()
                if field == data_key
            )
            convex_config = CONVEXTRADE_INDICATORS.get(data_key)
            if convex_config:
                url, metric_key, convex_source_key = convex_config
                try:
                    indicator_values[data_key] = fetch_convextrade_metric(url, metric_key)
                    indicator_sources[convex_source_key] = "ConvexTrade"
                    print(f"Indicator updated from ConvexTrade: {metric_key}.")
                    continue
                except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
                    error = str(exc) if isinstance(exc, DataSourceError) else type(exc).__name__
                    print(f"ConvexTrade unavailable for {metric_key}; using fallback ({error}).")

            indicator_values[data_key] = fallback_value
            indicator_sources[source_key] = f"⚠️ احتياطي — تعذر جلب {data_key} من المصادر"
            print(f"Indicator using default fallback: {data_key}.")

        data = _build_data(previous_data, gold_data)
        data.update(indicator_values)
        data["sources"].update(indicator_sources)
        _atomic_save(data, chart_data)
    except (OSError, TypeError, ValueError) as exc:
        print(f"CRITICAL: Could not save updated files: {type(exc).__name__}")
        return False

    print(f"Files updated successfully. Gold source: {gold_data['source_name']}.")
    return True


if __name__ == "__main__":
    if not fetch_and_save():
        raise SystemExit(1)
