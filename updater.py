import json
import math
import os
import tempfile
from datetime import date as date_type, datetime, timedelta, timezone

import requests

from admin_overrides import FIELD_SPECS, is_override_expired

TWELVE_DATA_BASE = "https://api.twelvedata.com"
XAUS_BASE = "https://xaus.com/api/v1"
FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"
CFTC_COT_URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
REQUEST_TIMEOUT = (5, 15)
REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/csv, */*",
}

# قيم مساعدة محايدة فقط عند عدم وجود قراءة حية.
INDICATOR_DEFAULTS = {
    "dxy_value": 104.3,
    "dxy_change": 0.0,
    "nasdaq_value": 22000.0,
    "sp500_change_5d": 0.0,
    "vix": 20.0,
    "treasury_yield": 4.92,
    "tip_change": 0.0,
    "cpi_change": 0.0,
    "fed_stance": 0.0,
    "fed_stance_change": 0.0,
    "open_interest_ratio": 1.0,
    "gold_equity_corr": 0.0,
    "gold_ai_correlation": 0.0,
    "volume_spike": 1.0,
    "gld_signed_flow": 0.0,
}
CORRELATION_WINDOW = 60
MIN_CORRELATION_RETURNS = 30
SOURCE_KEYS = ("gold", "vix", "dxy", "nasdaq", "treasury")
MANUAL_RECOMMENDED_FIELDS = (
    "etf_outflow_ratio",
    "ai_bubble_score",
    "ai_earnings_surprise",
    "ipo_sentiment",
    "algo_intensity",
)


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


def _finite_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _fred_observations(series_id, observation_count=1, allow_non_positive=False):
    """أحدث (تاريخ، قيمة) صالحة من FRED، الأحدث أولاً، مع تخطي المشاهدات الفارغة."""
    api_key = os.environ.get("FRED_API_KEY", "").strip()
    if not api_key:
        raise DataSourceError("FRED_API_KEY is not configured")

    if observation_count < 1:
        raise ValueError("observation_count must be positive")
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

    parser = _finite_number if allow_non_positive else _positive_number
    valid_values = []
    for observation in observations:
        if not isinstance(observation, dict):
            continue
        raw_value = observation.get("value")
        if raw_value is None or str(raw_value).strip() in ("", "."):
            continue
        value = parser(raw_value)
        if value is not None:
            valid_values.append((str(observation.get("date") or ""), value))
            if len(valid_values) == observation_count:
                break

    if len(valid_values) < observation_count:
        raise DataSourceError(
            f"FRED returned fewer than {observation_count} valid observations for {series_id}"
        )
    return valid_values


def fetch_fred(series_id, observation_count=1, allow_non_positive=False):
    """جلب أحدث عدد مطلوب من القراءات الصالحة، مع تخطي المشاهدات الفارغة."""
    values = [
        value
        for _, value in _fred_observations(
            series_id, observation_count, allow_non_positive=allow_non_positive
        )
    ]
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
    """ارتباط بيرسون بين العوائد اللوغاريتمية للذهب وسلسلة أخرى على التواريخ المشتركة."""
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
        return text[:10] if len(text) >= 10 else None


def _merge_weekend_rows(rows):
    """دمج شموع السبت والأحد في آخر يوم عمل سابق (الجمعة) لمنع الجلسات الوهمية."""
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


def _fetch_twelvedata_series(symbol, outputsize=30):
    api_key = os.environ.get("TWELVE_DATA_API_KEY", "").strip()
    if not api_key:
        raise DataSourceError("TWELVE_DATA_API_KEY is not configured")
    payload = _get_json(
        f"{TWELVE_DATA_BASE}/time_series",
        {"symbol": symbol, "interval": "1day", "outputsize": outputsize, "order": "desc", "apikey": api_key},
    )
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise DataSourceError(f"{symbol} time_series unavailable")
    rows = payload.get("values")
    if not isinstance(rows, list) or len(rows) < 2:
        raise DataSourceError(f"{symbol} returned insufficient bars")
    return rows


def fetch_twelve_data():
    """جلب السعر والشموع اليومية من Twelve Data، أو الإرجاع دون تغيير الملفات."""
    api_key = os.environ.get("TWELVE_DATA_API_KEY", "").strip()
    if not api_key:
        print("Twelve Data skipped: TWELVE_DATA_API_KEY is not configured.")
        return None, None

    try:
        rows = _fetch_twelvedata_series("XAU/USD", outputsize=500)
        chart_data = _normalise_bars(rows, "datetime", "open", "high", "low", "close")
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


def compute_gld_flow_metrics(rows):
    """حساب volume_spike والتدفق الموقّع (ثنائي الاتجاه) من صفوف صندوق GLD (الأحدث أولاً)."""
    parsed = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        close_val = _positive_number(row.get("close"))
        vol_val = _positive_number(row.get("volume"))
        if close_val is not None and vol_val is not None:
            parsed.append((close_val, vol_val))

    if len(parsed) < 10:
        raise DataSourceError("insufficient GLD OHLCV observations")

    baseline_vols = [vol for _, vol in parsed[1:21]]
    avg_vol = sum(baseline_vols) / len(baseline_vols)
    if avg_vol <= 0:
        raise DataSourceError("invalid GLD baseline volume")

    volume_spike = round(parsed[0][1] / avg_vol, 4)

    # تدفق موقّع لآخر 5 جلسات: موجب عند الصعود بحجم تداول مرتفع، وسالب عند الهبوط بحجم مرتفع.
    signed_terms = []
    for i in range(min(5, len(parsed) - 1)):
        c_now, v_now = parsed[i]
        c_prev, _ = parsed[i + 1]
        ret = (c_now / c_prev) - 1.0
        direction = 1.0 if ret > 0 else (-1.0 if ret < 0 else 0.0)
        signed_terms.append(direction * min(3.0, v_now / avg_vol))
    gld_signed_flow = round(sum(signed_terms) / len(signed_terms), 4) if signed_terms else 0.0
    return volume_spike, gld_signed_flow


def fetch_gld_flow_metrics():
    """جلب بيانات GLD من Twelve Data وحساب volume_spike والتدفق الموقّع."""
    rows = _fetch_twelvedata_series("GLD", outputsize=25)
    return compute_gld_flow_metrics(rows)


def fetch_uup_5d_change():
    """مؤشر الدولار المتزامن (UUP ETF) كبديل فوري دون تأخر FRED."""
    rows = _fetch_twelvedata_series("UUP", outputsize=10)
    closes = [c for row in rows if isinstance(row, dict) for c in [_positive_number(row.get("close"))] if c is not None]
    if len(closes) < 6:
        raise DataSourceError("insufficient UUP bars")
    return round(closes[0] / closes[5] - 1.0, 6)


def fetch_qqq_series():
    """سلسلة QQQ اليومية من Twelve Data لحساب التغير والارتباط المتزامن مع الذهب."""
    rows = _fetch_twelvedata_series("QQQ", outputsize=85)
    series = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        day = _date_string(row.get("datetime"))
        close_val = _positive_number(row.get("close"))
        if day and close_val is not None:
            series.append((day, close_val))
    if len(series) < 35:
        raise DataSourceError("insufficient QQQ bars")
    latest_5d = series[0][1] / series[5][1] - 1.0
    series_asc = list(reversed(series))
    return round(latest_5d, 6), series_asc


def fetch_cftc_open_interest_ratio():
    """جلب تقرير CFTC COT العام لعقود الذهب لحساب نسبة المراكز المفتوحة دون مفتاح API."""
    payload = _get_json(
        CFTC_COT_URL,
        {
            "$where": "market_and_exchange_names like '%GOLD - COMMODITY EXCHANGE%'",
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": 21,
        },
    )
    if not isinstance(payload, list):
        raise DataSourceError("CFTC returned unexpected response format")
    ois = [
        oi
        for row in payload
        if isinstance(row, dict)
        for oi in [_positive_number(row.get("open_interest_all"))]
        if oi is not None
    ]
    if len(ois) < 5:
        raise DataSourceError("insufficient CFTC open interest records")

    latest_oi = ois[0]
    avg_oi = sum(ois[1:]) / len(ois[1:])
    if avg_oi <= 0:
        raise DataSourceError("invalid CFTC baseline open interest")
    return round(latest_oi / avg_oi, 4)


def fetch_xaus_api():
    """مصدر احتياطي بلا مفتاح باستخدام مسار XAUS الموثق للشموع اليومية."""
    try:
        response = _get_json(
            f"{XAUS_BASE}/chart",
            {"symbol": "xau", "range": "2y", "interval": "1d"},
        )
        if not isinstance(response, dict):
            raise DataSourceError("chart endpoint returned an unexpected response format")
        chart_data = _normalise_bars(response.get("points"), "t", "o", "h", "l", "c")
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


def _read_json_file(path):
    try:
        with open(path, "r", encoding="utf-8") as file:
            result = json.load(file)
        return result if isinstance(result, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _compute_realized_vol_20d(closes):
    """حساب التقلب اليومي المحقق لآخر 20 جلسة من الإغلاقات."""
    if not closes or len(closes) < 21:
        return None
    tail = closes[-21:]
    rets = [math.log(tail[i] / tail[i - 1]) for i in range(1, len(tail)) if tail[i] > 0 and tail[i - 1] > 0]
    if len(rets) < 10:
        return None
    mean_r = sum(rets) / len(rets)
    var = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
    return round(math.sqrt(var), 6)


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

    for key, default_value in INDICATOR_DEFAULTS.items():
        value = _positive_number(previous_data.get(key))
        if value is None and key in (
            "dxy_change",
            "sp500_change_5d",
            "tip_change",
            "cpi_change",
            "fed_stance",
            "fed_stance_change",
            "gold_equity_corr",
            "gold_ai_correlation",
            "gld_signed_flow",
        ):
            value = _finite_number(previous_data.get(key))
        data[key] = default_value if value is None else value

    for key in SOURCE_KEYS:
        if key == "gold":
            continue
        sources[key] = "⚠️ احتياطي — قيمة محفوظة مسبقًا، وقد تكون افتراضية"

    data["sources"] = sources
    data["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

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


def _fetch_fred_all():
    """جلب موحّد لجميع سلاسل FRED الاقتصادية ومؤشرات الركود عبر جدول تعريف."""
    values = {}
    sources = {}
    failures = []

    specs = [
        ("dxy_value", "DTWEXBGS", 6, False, lambda v: (v[0], "FRED — DTWEXBGS (المؤشر الاسمي الواسع)"), "dxy"),
        ("vix", "VIXCLS", 1, False, lambda v: (v, "FRED"), "vix"),
        ("treasury_yield", "DGS10", 1, False, lambda v: (v, "FRED"), "treasury"),
        ("nasdaq_value", "NASDAQCOM", 6, False, lambda v: (v[0], "FRED — NASDAQCOM"), "nasdaq"),
        ("tip_change", "DFII10", 6, True, lambda v: (round((v[0] - v[5]) / 100.0, 6), "FRED — DFII10 (تغير 5 جلسات)"), "tip_change"),
        ("real_rate", "DFII10", 1, True, lambda v: (round(v, 4), "FRED — DFII10 (العائد الحقيقي TIPS)"), "real_rate"),
        ("cpi_change", "T10YIE", 6, True, lambda v: (round((v[0] - v[5]) / 100.0, 6), "FRED — T10YIE (تغير 5 جلسات)"), "cpi_change"),
        ("oil_price", "DCOILWTICO", 1, False, lambda v: (round(v, 2), "FRED — DCOILWTICO (النفط)"), "oil_price"),
        ("core_pce", "PCEPILFE", 13, False, lambda v: (round((v[0] / v[12] - 1.0) * 100.0, 2), "FRED — PCEPILFE (Core PCE السنوي)"), "core_pce"),
        ("gdp_growth", "GDPC1", 5, False, lambda v: (round((v[0] / v[4] - 1.0) * 100.0, 2), "FRED — GDPC1 (نمو الناتج السنوي)"), "gdp_growth"),
        ("unemployment_change", "UNRATE", 4, False, lambda v: (round(v[0] - v[3], 2), "FRED — UNRATE (تغير البطالة 3 أشهر)"), "unemployment_change"),
    ]

    raw_cache = {}
    for field, series_id, count, allow_np, transform, src_key in specs:
        try:
            cache_key = (series_id, count, allow_np)
            if cache_key not in raw_cache:
                raw_cache[cache_key] = fetch_fred(series_id, observation_count=count, allow_non_positive=allow_np)
            val, src_label = transform(raw_cache[cache_key])
            values[field] = val
            sources[src_key] = src_label
        except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
            if field in INDICATOR_DEFAULTS:
                values[field] = INDICATOR_DEFAULTS[field]
                sources[src_key] = f"احتياطي — تعذرت قراءة {series_id}"
            failures.append((field, f"FRED {series_id}: {exc}"))

    # حساب التغير الخمسي لـ DTWEXBGS وNASDAQCOM كاحتياطي إن لم تتوفر UUP/QQQ.
    if ("DTWEXBGS", 6, False) in raw_cache:
        dxy_vals = raw_cache[("DTWEXBGS", 6, False)]
        values["dxy_change"] = dxy_vals[0] / dxy_vals[5] - 1.0
        sources["dxy_change"] = "FRED — DTWEXBGS (تغير 5 جلسات)"
    else:
        values["dxy_change"] = INDICATOR_DEFAULTS["dxy_change"]
        sources["dxy_change"] = "احتياطي — تعذرت قراءة DTWEXBGS"

    if ("NASDAQCOM", 6, False) in raw_cache:
        nq_vals = raw_cache[("NASDAQCOM", 6, False)]
        values["sp500_change_5d"] = nq_vals[0] / nq_vals[5] - 1.0
    else:
        values["sp500_change_5d"] = INDICATOR_DEFAULTS["sp500_change_5d"]

    # موقف الفيدرالي السوقي + تغيره خلال 5 جلسات (DFF vs DGS2).
    try:
        dff_vals = fetch_fred("DFF", observation_count=6, allow_non_positive=True)
        dgs2_vals = fetch_fred("DGS2", observation_count=6, allow_non_positive=True)
        spread_now = max(-1.0, min(1.0, dff_vals[0] - dgs2_vals[0]))
        spread_prev = max(-1.0, min(1.0, dff_vals[5] - dgs2_vals[5]))
        values["fed_stance"] = round(spread_now, 4)
        values["fed_stance_change"] = round(spread_now - spread_prev, 4)
        sources["fed_stance"] = "FRED — DFF/DGS2 (توقعات الفائدة السوقية)"
        sources["fed_stance_change"] = "FRED — DFF/DGS2 (تغير 5 جلسات)"
    except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
        values["fed_stance"] = INDICATOR_DEFAULTS["fed_stance"]
        values["fed_stance_change"] = INDICATOR_DEFAULTS["fed_stance_change"]
        sources["fed_stance"] = f"احتياطي — تعذرت قراءة DFF/DGS2 ({exc})"
        failures.append(("fed_stance", f"FRED DFF/DGS2: {exc}"))

    return values, sources, failures


def build_health_report(failures, overrides_payload, now=None):
    """تقرير صحة البيانات الناقصة والمصادر المتعطلة لعرضه على مدير النظام وإرسال التنبيهات."""
    entries = overrides_payload.get("overrides", {}) if isinstance(overrides_payload, dict) else {}
    failed_items = []
    for field, reason in failures:
        spec = FIELD_SPECS.get(field, {})
        has_active_override = field in entries and not is_override_expired(entries[field], now=now)
        failed_items.append({
            "field": field,
            "label": spec.get("label", field),
            "layer": spec.get("layer", "البيانات الحية"),
            "reason": reason,
            "covered_by_manual": has_active_override,
        })

    manual_needed = []
    expired_overrides = []
    for field in MANUAL_RECOMMENDED_FIELDS:
        spec = FIELD_SPECS.get(field, {})
        entry = entries.get(field)
        if isinstance(entry, dict):
            if is_override_expired(entry, now=now):
                expired_overrides.append({"field": field, "label": spec.get("label", field), "layer": spec.get("layer", "")})
        else:
            manual_needed.append({
                "field": field,
                "label": spec.get("label", field),
                "layer": spec.get("layer", ""),
                "hint": spec.get("hint", ""),
            })

    uncovered_failures = [item for item in failed_items if not item["covered_by_manual"]]
    if uncovered_failures:
        status = "CRITICAL"
        msg = f"⚠️ تعذر جلب {len(uncovered_failures)} مصدر حي؛ يرجى مراجعة لوحة مدير النظام."
    elif expired_overrides or manual_needed:
        status = "WARNING"
        msg = (
            f"📌 {len(manual_needed)} مؤشرات دون مصدر حي"
            + (f" و{len(expired_overrides)} تعديل يدوي منتهي الصلاحية" if expired_overrides else "")
            + "."
        )
    else:
        status = "OK"
        msg = "✅ جميع المصادر الحية والتعديلات اليدوية محدثة."

    return {
        "status": status,
        "message": msg,
        "failed_live_sources": failed_items,
        "manual_needed": manual_needed,
        "expired_overrides": expired_overrides,
        "checked_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
    }


def dispatch_admin_alerts(health_report):
    """إرسال تنبيه تلقائي لمدير النظام (Telegram أو Webhook) فقط عند فشل مصدر حي أو انتهاء صلاحية تعديل يدوي."""
    failed = [item for item in health_report.get("failed_live_sources", []) if not item.get("covered_by_manual")]
    expired = health_report.get("expired_overrides", [])
    if not failed and not expired:
        return False

    lines = ["🚨 *تنبيه بيانات GOLD-X 3.0*"]
    if failed:
        lines.append("\n*مصادر حية فشل تحديثها:*")
        for item in failed:
            lines.append(f"• {item['label']} (`{item['field']}`): {item['reason']}")
    if expired:
        lines.append("\n*تعديلات يدوية انتهت صلاحيتها:*")
        for item in expired:
            lines.append(f"• {item['label']} (`{item['field']}`)")
    lines.append("\nيرجى فتح تبويب *إدارة البيانات* لإدخال القيم يدوياً عند الحاجة.")
    text = "\n".join(lines)

    sent = False
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if bot_token and chat_id:
        try:
            requests.post(
                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
                timeout=10,
            )
            sent = True
        except requests.RequestException:
            pass

    webhook_url = os.environ.get("ALERT_WEBHOOK_URL", "").strip()
    if webhook_url:
        try:
            requests.post(webhook_url, json={"content": text, "text": text}, timeout=10)
            sent = True
        except requests.RequestException:
            pass

    return sent


def fetch_and_save():
    print("Starting gold data update (Twelve Data -> XAUS fallback)...")
    previous_data = _read_json_file("data.json")
    overrides_payload = _read_json_file("manual_overrides.json")

    gold_data, chart_data = fetch_twelve_data()
    if not gold_data or not chart_data:
        print("Trying XAUS as the fallback gold data source...")
        gold_data, chart_data = fetch_xaus_api()

    if not gold_data or not chart_data:
        print("CRITICAL: All gold data sources failed. Keeping existing JSON files unchanged.")
        return False

    try:
        indicator_values, indicator_sources, failures = _fetch_fred_all()

        # بدائل متزامنة يومية من Twelve Data (UUP للدولار، QQQ للأسهم) دون تأخر FRED.
        try:
            indicator_values["dxy_change"] = fetch_uup_5d_change()
            indicator_sources["dxy_change"] = "Twelve Data — UUP (تغير الدولار المتزامن 5 جلسات)"
        except (DataSourceError, requests.RequestException, ValueError, TypeError):
            pass

        correlation = None
        try:
            qqq_5d, qqq_series = fetch_qqq_series()
            indicator_values["sp500_change_5d"] = qqq_5d
            indicator_sources["nasdaq"] = "Twelve Data — QQQ (متزامن 5 جلسات)"
            correlation = compute_return_correlation(chart_data, qqq_series)
            if correlation is not None:
                indicator_sources["gold_equity_corr"] = f"محسوب — ارتباط {CORRELATION_WINDOW} جلسة (الذهب مقابل QQQ)"
        except (DataSourceError, requests.RequestException, ValueError, TypeError):
            try:
                nasdaq_series = fetch_fred_series("NASDAQCOM", CORRELATION_WINDOW + 20)
                correlation = compute_return_correlation(chart_data, nasdaq_series)
                if correlation is not None:
                    indicator_sources["gold_equity_corr"] = f"محسوب — ارتباط {CORRELATION_WINDOW} جلسة (الذهب مقابل NASDAQCOM)"
            except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
                failures.append(("gold_equity_corr", f"Correlation: {exc}"))

        # CFTC COT Open Interest Ratio
        try:
            indicator_values["open_interest_ratio"] = fetch_cftc_open_interest_ratio()
            indicator_sources["open_interest_ratio"] = "CFTC COT — COMEX Gold Open Interest"
        except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
            indicator_values["open_interest_ratio"] = INDICATOR_DEFAULTS["open_interest_ratio"]
            indicator_sources["open_interest_ratio"] = f"احتياطي — تعذرت قراءة CFTC ({exc})"
            failures.append(("open_interest_ratio", f"CFTC COT: {exc}"))

        # Twelve Data GLD ETF Volume Spike + التدفق الموقّع ثنائي الاتجاه
        try:
            vol_spike, signed_flow = fetch_gld_flow_metrics()
            indicator_values["volume_spike"] = vol_spike
            indicator_values["gld_signed_flow"] = signed_flow
            indicator_sources["volume_spike"] = "Twelve Data — GLD ETF Volume"
            indicator_sources["gld_signed_flow"] = "Twelve Data — GLD Signed Flow"
        except (DataSourceError, requests.RequestException, ValueError, TypeError) as exc:
            indicator_values["volume_spike"] = INDICATOR_DEFAULTS["volume_spike"]
            indicator_values["gld_signed_flow"] = INDICATOR_DEFAULTS["gld_signed_flow"]
            indicator_sources["volume_spike"] = f"احتياطي — تعذرت قراءة حجم GLD ({exc})"
            failures.append(("volume_spike", f"Twelve Data GLD: {exc}"))

        data = _build_data(previous_data, gold_data)
        data.update(indicator_values)
        data["sources"].update(indicator_sources)

        vol_20d = _compute_realized_vol_20d(chart_data["close"])
        if vol_20d is not None:
            data["vol_20d"] = vol_20d

        if correlation is not None:
            data["gold_equity_corr"] = round(correlation, 4)
        else:
            data["gold_equity_corr"] = 0.0
            data["sources"]["gold_equity_corr"] = "غير محسوب — قيمة محايدة"

        data["gold_ai_correlation"] = 0.0
        data["health_report"] = build_health_report(failures, overrides_payload)
        _atomic_save(data, chart_data)
        dispatch_admin_alerts(data["health_report"])
    except (OSError, TypeError, ValueError) as exc:
        print(f"CRITICAL: Could not save updated files: {type(exc).__name__}")
        return False

    print(f"Files updated successfully. Gold source: {gold_data['source_name']}.")
    return True


if __name__ == "__main__":
    if not fetch_and_save():
        raise SystemExit(1)
