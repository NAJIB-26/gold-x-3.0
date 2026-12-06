"""سعر الذهب المباشر داخل التطبيق، حتى لا يتأخر السعر عند تعثر جدولة GitHub Actions.

دوال نقية بلا اعتماد على streamlit ليسهل اختبارها. التخزين المؤقت يتم في data_fetcher.py.
"""
import math
from datetime import datetime, timezone

import requests

TWELVE_DATA_PRICE_URL = "https://api.twelvedata.com/price"
# يُتجاهل أي سعر مباشر ينحرف أكثر من هذه النسبة عن لقطة GitHub (حماية من قراءة خاطئة).
MAX_LIVE_DEVIATION = 0.15


def fetch_twelve_price(api_key, http_get=None, timeout=(5, 10)):
    """آخر سعر XAU/USD من Twelve Data، أو None عند أي فشل. لا يرفع استثناءً ولا يكشف المفتاح."""
    if not api_key:
        return None
    http_get = http_get or requests.get
    try:
        response = http_get(
            TWELVE_DATA_PRICE_URL,
            params={"symbol": "XAU/USD", "apikey": api_key},
            timeout=timeout,
        )
        response.raise_for_status()
        price = float(response.json().get("price"))
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return None
    return price if math.isfinite(price) and price > 0 else None


def apply_live_price(data, price, fetched_at=None):
    """يطبّق السعر المباشر على لقطة البيانات ويعيد نسخة جديدة، أو اللقطة كما هي مع price_is_live=False."""
    data = dict(data)
    data["price_is_live"] = False
    if price is None:
        return data

    reference = data.get("current_price")
    if isinstance(reference, (int, float)) and reference > 0:
        if abs(price / reference - 1) > MAX_LIVE_DEVIATION:
            return data

    data["current_price"] = price
    previous_close = data.get("previous_close")
    if isinstance(previous_close, (int, float)) and math.isfinite(previous_close) and previous_close > 0:
        data["price_change"] = price / previous_close - 1

    sources = data.get("sources")
    sources = dict(sources) if isinstance(sources, dict) else {}
    sources["gold"] = "Twelve Data (XAU/USD) — سعر مباشر"
    data["sources"] = sources

    moment = fetched_at or datetime.now(timezone.utc)
    data["price_updated_at"] = moment.isoformat(timespec="seconds")
    data["price_is_live"] = True
    return data
