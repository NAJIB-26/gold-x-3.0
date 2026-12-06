import json
import math
import os
import tempfile
from datetime import date as date_type, datetime, timedelta, timezone

import requests

TWELVE_DATA_BASE = "https://api.twelvedata.com"
XAUS_BASE = "https://xaus.com/api/v1"
FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"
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
    "gold_equity_corr": 0.0,
    "gold_ai_correlation": 0.0,
    "volume_spike": 1.0,
}
# نافذة حساب الارتباط (عدد الجلسات) والحد الأدنى من العوائد المشتركة لقبول النتيجة.
CORRELATION_WINDOW = 60
MIN_CORRELATION_RETURNS = 30
SOURCE_KEYS = ("gold", "vix", "dxy", "nasdaq", "treasury")
FRED_INDICATORS = {
    "dxy_value": ("DTWEXBGS", "dxy"),
    "nasdaq_value": ("NASDAQCOM", "nasdaq"),
    "vix": ("VIXCLS", "vix"),
    "treasury_yield": ("DGS10", "treasury"),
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


def _fred_observations(series_id, observation_count=1):
    """أحدث (تاريخ، قيمة) صالحة من FRED، الأحدث أولاً، مع تخطي المشاهدات الفارغة."""
    api_key = os.environ.get("FRED_API_KEY", "").strip()
    if not api_key:
        raise DataSourceError("FRED_API_KEY is not configured")

    if observation_count < 1:
        raise ValueError("observation_count must be positive")
    # اطلب صفوفاً إضافية لأن FRED قد يعيد قيماً فارغة مثل "." ضمن الحدث اليومي.
    api_limit = min(1000, max(2, observation_count * 3))
    payload = _get_json(
        FRED_OBSERVATIONS_URL,
        {
            "series_id": series_id,
            "api_key": api_key,
            "file_type": "json",
            "sort_order": "desc",
            "limit": api_limit,
        },
    )
    if not isinstance(payload, dict):
        raise DataSourceError("FRED returned an unexpected response format")

    observations = payload.get("observations")
    if not isinstance(observations, list):
        raise DataSourceError("FRED response has no observations list")

    valid_values = []
    for observation in observations:
        if not isinstance(observation, dict):
            continue
        raw_value = observation.get("value")
        if raw_value is None or str(raw_value).strip() in ("", "."):
            continue
        value = _positive_number(raw_value)
        if value is not None:
            valid_values.append((str(observation.get("date") or ""), value))
            if len(valid_values) == observation_count:
                break

    if len(valid_values) < observation_count:
        raise DataSourceError(
            f"FRED returned fewer than {observation_count} valid observations for {series_id}"
        )
    return valid_values


def fetch_fred(series_id, observation_count=1):
    """جلب أحدث عدد مطلوب من القراءات الصالحة، مع تخطي المشاهدات الفارغة."""
    values = [value for _, value in _fred_observations(series_id, observation_count)]
    return values if observation_count > 1 else values[0]


def fetch_fred_series(series_id, observation_count):
    """آخر القراءات الصالحة مع تواريخها، مرتبة من الأقدم إلى الأحدث."""
    return list(reversed(_fred_observations(series_id, observation_count)))


def _pearson(xs, ys):
    count = len(xs)
    if count < 2 or count != len(ys):
        return None
    mean_x = sum(xs) / count
    mean_y = sum(ys) / count
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)
    if var_x <= 0 or var_y <= 0:
        return None
    covariance = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    result = covariance / math.sqrt(var_x * var_y)
    return result if math.isfinite(result) else None


def compute_return_correlation(gold_chart, other_series, window=CORRELATION_WINDOW):
    """ارتباط بيرسون بين العوائد اللوغاريتمية للذهب وسلسلة أخرى على التواريخ المشتركة.

    gold_chart: قاموس الشموع (dates, close). other_series: قائمة (تاريخ، قيمة).
    تُحسب العوائد بين التواريخ المشتركة المتتالية فقط، فتتوافق الفترة لدى السلسلتين.
    يعيد None إذا لم تتوفر بيانات كافية.
    """
    gold = dict(zip(gold_chart.get("dates", []), gold_chart.get("close", [])))
    other = {day: value for day, value in other_series if day}
    common = sorted(set(gold) & set(other))

    gold_returns, other_returns = [], []
    for previous, current in zip(common, common[1:]):
        if min(gold[previous], gold[current], other[previous], other[current]) <= 0:
            continue
        gold_returns.append(math.log(gold[current] / gold[previous]))
        other_returns.append(math.log(other[current] / other[previous]))

    gold_returns = gold_returns[-window:]
    other_returns = other_returns[-window:]
    if len(gold_returns) < MIN_CORRELATION_RETURNS:
        return None
    return _pearson(gold_returns, other_returns)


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


def _merge_weekend_rows(rows):
    """دمج شموع السبت والأحد في آخر يوم عمل سابق (الجمعة).

    السوق لا يعمل جلسات حقيقية في العطلة، فتظهر شموع شبه ثابتة تُفسد المتوسطات وعدّ
    «5 جلسات». الدمج يحافظ على بيانات العطلة (أعلى/أدنى/إغلاق) دون جلسات وهمية.
    """
    merged = {}
    for day in sorted(rows):
        row = rows[day]
        try:
            parsed = date_type.fromisoformat(day)
        except ValueError:
            merged[day] = row
            continue

        target = day
        if parsed.weekday() >= 5:
            target = (parsed - timedelta(days=parsed.weekday() - 4)).isoformat()

        if target == day:
            merged[day] = row
        elif target in merged:
            open_price, high_price, low_price, _ = merged[target]
            merged[target] = (
                open_price,
                max(high_price, row[1]),
                min(low_price, row[2]),
                row[3],
            )
        else:
            merged[target] = row
    return merged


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

    rows = _merge_weekend_rows(rows)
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
            "previous_close": previous_close,
            "source_name": "Twelve Data (XAU/USD)",
        }
        return live_data, chart_data
    except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
        print(f"Twelve Data failed: {exc}")
        return None, None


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
            "previous_close": previous_close,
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
    previous_close = _positive_number(gold_data.get("previous_close"))
    if previous_close is not None:
        data["previous_close"] = previous_close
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
        indicator_values = {}
        indicator_sources = {}
        for data_key, (series_id, source_key) in FRED_INDICATORS.items():
            try:
                if series_id in ("DTWEXBGS", "NASDAQCOM"):
                    # القيم مرتبة من الأحدث إلى الأقدم؛ العنصر السادس هو قبل 5 جلسات.
                    values = fetch_fred(series_id, observation_count=6)
                    latest_value = values[0]
                    value_before_five_sessions = values[5]
                    change_key = (
                        "dxy_change" if series_id == "DTWEXBGS" else "sp500_change_5d"
                    )
                    change_value = latest_value / value_before_five_sessions - 1
                    indicator_values[data_key] = latest_value
                    indicator_values[change_key] = change_value

                    if series_id == "DTWEXBGS":
                        indicator_sources[source_key] = (
                            "FRED — DTWEXBGS (المؤشر الاسمي الواسع)"
                        )
                        indicator_sources["dxy_change"] = (
                            "FRED — DTWEXBGS (تغير 5 جلسات)"
                        )
                    else:
                        # وفق طلب المستخدم، NASDAQCOM يحسب الحقل التوافقي sp500_change_5d.
                        indicator_sources[source_key] = (
                            "FRED — NASDAQCOM (ناسداك المركب؛ مصدر sp500_change_5d)"
                        )
                    print(
                        f"Indicator updated from FRED: {series_id}; "
                        f"{change_key}={change_value:.8f}."
                    )
                else:
                    indicator_values[data_key] = fetch_fred(series_id)
                    indicator_sources[source_key] = "FRED"
                    print(f"Indicator updated from FRED: {series_id}.")
            except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
                indicator_values[data_key] = INDICATOR_DEFAULTS[data_key]
                indicator_sources[source_key] = f"احتياطي — تعذرت قراءة {series_id}"
                if series_id == "DTWEXBGS":
                    indicator_values["dxy_change"] = INDICATOR_DEFAULTS["dxy_change"]
                    indicator_sources["dxy_change"] = "احتياطي — تعذرت قراءة DTWEXBGS"
                elif series_id == "NASDAQCOM":
                    indicator_values["sp500_change_5d"] = INDICATOR_DEFAULTS["sp500_change_5d"]
                error = str(exc) if isinstance(exc, DataSourceError) else type(exc).__name__
                print(f"FRED unavailable for {series_id}; using fallback ({error}).")

        # الارتباط الحي بين عوائد الذهب وناسداك (آخر 60 جلسة مشتركة).
        correlation = None
        try:
            nasdaq_series = fetch_fred_series("NASDAQCOM", CORRELATION_WINDOW + 20)
            correlation = compute_return_correlation(chart_data, nasdaq_series)
        except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
            error = str(exc) if isinstance(exc, DataSourceError) else type(exc).__name__
            print(f"Correlation not computed ({error}); using neutral value.")

        data = _build_data(previous_data, gold_data)
        data.update(indicator_values)
        data["sources"].update(indicator_sources)

        if correlation is not None:
            data["gold_equity_corr"] = round(correlation, 4)
            data["sources"]["gold_equity_corr"] = (
                f"محسوب — ارتباط عوائد {CORRELATION_WINDOW} جلسة (الذهب مقابل NASDAQCOM)"
            )
        else:
            data["gold_equity_corr"] = 0.0
            data["sources"]["gold_equity_corr"] = "غير محسوب — قيمة محايدة"
        # لا مصدر حياً لهذين المدخلين بعد؛ قيم محايدة بدل ثوابت تحرّك التوقع.
        data["gold_ai_correlation"] = 0.0
        data["volume_spike"] = 1.0
        _atomic_save(data, chart_data)
    except (OSError, TypeError, ValueError) as exc:
        print(f"CRITICAL: Could not save updated files: {type(exc).__name__}")
        return False

    print(f"Files updated successfully. Gold source: {gold_data['source_name']}.")
    return True


if __name__ == "__main__":
    if not fetch_and_save():
        raise SystemExit(1)
