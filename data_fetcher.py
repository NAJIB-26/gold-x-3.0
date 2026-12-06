import json
import math
import os
import time

import requests
import streamlit as st

from live_price import apply_live_price, fetch_twelve_price
from model import prepare_model_inputs

SNAPSHOT_TTL_SECONDS = 300
LIVE_PRICE_TTL_SECONDS = 300


# Cache a single snapshot for 5 minutes to limit network traffic and memory use.
@st.cache_data(ttl=SNAPSHOT_TTL_SECONDS, max_entries=1)
def _fetch_snapshot():
    """Fetch the latest published market snapshot from the repository."""
    try:
        # Change the URL cache key every 5 minutes to avoid stale intermediary copies.
        cache_buster = int(time.time() // SNAPSHOT_TTL_SECONDS)
        url = (
            "https://raw.githubusercontent.com/NAJIB-26/gold-x-3.0/main/data.json"
            f"?v={cache_buster}"
        )
        response = requests.get(
            url,
            timeout=15,
            headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("ملف البيانات ليس بصيغة JSON متوقعة")
        try:
            price = float(data.get("current_price"))
        except (TypeError, ValueError):
            raise ValueError("سعر الذهب غير صالح في ملف البيانات") from None
        if not math.isfinite(price) or price <= 0:
            raise ValueError("سعر الذهب غير صالح في ملف البيانات")

        # تنظيف القيم غير المحدودة القادمة من أي مصدر.
        for key, value in list(data.items()):
            if isinstance(value, (int, float)) and not math.isfinite(value):
                data[key] = 0.0

        defaults = {
            "price_change": 0.0,
            "dxy_change": 0.0,
            "sp500_change_5d": 0.0,
            "vix": 20.0,
            "treasury_yield": 4.92,
            "dxy_value": 104.3,
            "nasdaq_value": 22000.0,
        }
        for key, value in defaults.items():
            if data.get(key) is None:
                data[key] = value

        # المدخلات التي لا مصدر حياً لها تُضبط على قيم محايدة (لا ثوابت تحرّك التوقع)،
        # وتُحدَّد المدخلات الحية ليُعرض للمستخدم عددها الحقيقي.
        return prepare_model_inputs(data)
    except (requests.RequestException, ValueError, json.JSONDecodeError) as exc:
        st.error(f"فشل جلب أحدث ملف أسعار من GitHub: {exc}")
        # لا نضع وقت تحديث حديثًا لقيمة احتياطية؛ حتى تظهر حالة البيانات بوضوح.
        return prepare_model_inputs({
            "current_price": 3628.0,
            "price_change": 0.0,
            "dxy_change": 0.0,
            "dxy_value": 104.3,
            "sp500_change_5d": 0.0,
            "nasdaq_value": 22000.0,
            "vix": 20.0,
            "treasury_yield": 4.92,
            "sources": {
                "gold": "⚠️ احتياطي — تعذر جلب data.json من GitHub",
                "vix": "⚠️ احتياطي",
                "dxy": "⚠️ احتياطي — مصدر DTWEXBGS غير متاح",
                "dxy_change": "⚠️ احتياطي — تغير 5 جلسات غير محسوب من FRED",
                "nasdaq": "⚠️ احتياطي",
                "treasury": "⚠️ احتياطي",
            },
        })


def _twelve_data_api_key():
    """مفتاح Twelve Data من أسرار Streamlit أو متغير بيئة؛ فارغ إذا لم يُضبط."""
    try:
        key = st.secrets.get("TWELVE_DATA_API_KEY", "")
    except Exception:  # لا يوجد ملف أسرار
        key = ""
    return str(key or os.environ.get("TWELVE_DATA_API_KEY", "")).strip()


# الاستدعاء كل 5 دقائق كحد أقصى لكل خادم (≈288 يومياً) كي لا نستهلك حصة Twelve Data المجانية.
@st.cache_data(ttl=LIVE_PRICE_TTL_SECONDS, max_entries=1, show_spinner=False)
def _fetch_live_price():
    return fetch_twelve_price(_twelve_data_api_key())


def fetch_all_data():
    """لقطة السوق من GitHub مع سعر الذهب المباشر إن توفر مفتاح Twelve Data.

    إذا تعطلت جدولة التحديث تبقى المؤشرات اليومية (FRED) كما هي، ويبقى السعر الذي يبني عليه
    النموذج توقعه حديثاً. وعند غياب المفتاح أو فشل الاستدعاء تُستخدم لقطة GitHub كما كانت.
    """
    return apply_live_price(_fetch_snapshot(), _fetch_live_price())
