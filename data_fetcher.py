import json
import math
import os
import time

import requests
import streamlit as st

from admin_overrides import apply_overrides
from auth import get_secret
from live_price import apply_live_price, fetch_twelve_price
from model import prepare_model_inputs

SNAPSHOT_TTL_SECONDS = 300
LIVE_PRICE_TTL_SECONDS = 300
REPO_RAW_BASE = "https://raw.githubusercontent.com/NAJIB-26/gold-x-3.0/main"
LOCAL_REPO_DIR = os.path.dirname(os.path.abspath(__file__))


def _github_raw_headers():
    """ترويسات طلب ملفات GitHub مع دعم المستودعات الخاصة عبر التوكن دون كشفه."""
    headers = {"Cache-Control": "no-cache", "Pragma": "no-cache"}
    token = get_secret("GITHUB_READ_TOKEN") or get_secret("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_repo_json(filename, timeout=15):
    """جلب ملف JSON من GitHub (عام أو خاص)، مع بديل محلي آمن داخل نفس المستودع."""
    cache_buster = int(time.time() // SNAPSHOT_TTL_SECONDS)
    url = f"{REPO_RAW_BASE}/{filename}?v={cache_buster}"
    try:
        response = requests.get(
            url,
            timeout=timeout,
            headers=_github_raw_headers(),
        )
        if response.status_code == 200:
            payload = response.json()
            if isinstance(payload, dict):
                return payload
    except (requests.RequestException, ValueError, json.JSONDecodeError):
        pass

    local_path = os.path.join(LOCAL_REPO_DIR, filename)
    try:
        with open(local_path, "r", encoding="utf-8") as file:
            payload = json.load(file)
        if isinstance(payload, dict):
            return payload
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return None


@st.cache_data(ttl=SNAPSHOT_TTL_SECONDS, max_entries=1, show_spinner=False)
def _fetch_manual_overrides():
    """Fetch published admin manual overrides from GitHub/local repo."""
    payload = fetch_repo_json("manual_overrides.json", timeout=10)
    return payload if isinstance(payload, dict) else {}


# Cache a single snapshot for 5 minutes to limit network traffic and memory use.
@st.cache_data(ttl=SNAPSHOT_TTL_SECONDS, max_entries=1)
def _fetch_snapshot():
    """Fetch the latest published market snapshot from the repository."""
    data = fetch_repo_json("data.json", timeout=15)
    if isinstance(data, dict):
        try:
            price = float(data.get("current_price"))
        except (TypeError, ValueError):
            price = None
        if price is not None and math.isfinite(price) and price > 0:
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
            return data

    # لا نعرض تفاصيل الشبكة أو الاستثناءات للمتصفحين؛ نعيد حالة احتياطية واضحة وآمنة.
    return {
        "current_price": 3628.0,
        "price_change": 0.0,
        "dxy_change": 0.0,
        "dxy_value": 104.3,
        "sp500_change_5d": 0.0,
        "nasdaq_value": 22000.0,
        "vix": 20.0,
        "treasury_yield": 4.92,
        "sources": {
            "gold": "⚠️ احتياطي — تعذر جلب data.json",
            "vix": "⚠️ احتياطي",
            "dxy": "⚠️ احتياطي — مصدر DTWEXBGS غير متاح",
            "dxy_change": "⚠️ احتياطي — تغير 5 جلسات غير محسوب من FRED",
            "nasdaq": "⚠️ احتياطي",
            "treasury": "⚠️ احتياطي",
        },
    }


def _twelve_data_api_key():
    """مفتاح Twelve Data من أسرار Streamlit أو متغير بيئة؛ فارغ إذا لم يُضبط."""
    return get_secret("TWELVE_DATA_API_KEY")


# الاستدعاء كل 5 دقائق كحد أقصى لكل خادم كي لا نستهلك حصة Twelve Data المجانية.
@st.cache_data(ttl=LIVE_PRICE_TTL_SECONDS, max_entries=1, show_spinner=False)
def _fetch_live_price():
    return fetch_twelve_price(_twelve_data_api_key())


def fetch_auto_snapshot():
    """لقطة السوق التلقائية فقط (قبل التعديلات اليدوية) للمقارنة في لوحة المدير."""
    return prepare_model_inputs(apply_live_price(_fetch_snapshot(), _fetch_live_price()))


def fetch_all_data():
    """لقطة السوق مع السعر المباشر ثم تطبيق تعديلات مدير النظام المنشورة والمحلية."""
    data = apply_live_price(_fetch_snapshot(), _fetch_live_price())
    repo_overrides = _fetch_manual_overrides()
    data = apply_overrides(data, repo_overrides)

    session_overrides = st.session_state.get("admin_session_overrides")
    if isinstance(session_overrides, dict) and session_overrides:
        data = apply_overrides(data, session_overrides)

    return prepare_model_inputs(data)
