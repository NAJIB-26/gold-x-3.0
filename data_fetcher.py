import json
import math
import time

import requests
import streamlit as st

from model import prepare_model_inputs


# Cache a single snapshot for 30 minutes to limit network traffic and memory use.
@st.cache_data(ttl=1800, max_entries=1)
def fetch_all_data():
    """Fetch the latest published market snapshot from the repository."""
    try:
        # Change the URL cache key every 30 minutes to avoid stale intermediary copies.
        cache_buster = int(time.time() // 1800)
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
