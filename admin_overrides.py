"""إدارة التعديلات اليدوية لمدير النظام وتقارير نقص البيانات."""
import base64
import json
import math
from datetime import datetime, timedelta, timezone

import requests

DEFAULT_REPO = "NAJIB-26/gold-x-3.0"
DEFAULT_BRANCH = "main"
OVERRIDES_PATH = "manual_overrides.json"

# تعريف الحقول القابلة للإدخال اليدوي مع حدودها وإرشادات المصدر لمدير النظام.
FIELD_SPECS = {
    "fed_stance": {
        "label": "موقف الفيدرالي (Fed Stance)",
        "layer": "النموذج الاقتصادي",
        "min": -1.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.0,
        "ttl_hours": 168,
        "hint": "من -1 (تشديد قوي/رفع فائدة) إلى +1 (تيسير/خفض فائدة). مثال: إذا كانت أداة CME FedWatch تتوقع تثبيتاً متشدداً أدخل -0.3.",
    },
    "dxy_change": {
        "label": "تغير الدولار خلال 5 جلسات (كسري)",
        "layer": "النموذج الاقتصادي",
        "min": -0.15,
        "max": 0.15,
        "step": 0.001,
        "default": 0.0,
        "ttl_hours": 48,
        "hint": "نسبة عشرية: +0.01 تعني ارتفاع الدولار +1%. يُستخدم عند تأخر مؤشر FRED DTWEXBGS.",
    },
    "tip_change": {
        "label": "تغير عائد السندات الحقيقي TIPS (كسري)",
        "layer": "النموذج الاقتصادي",
        "min": -0.05,
        "max": 0.05,
        "step": 0.0005,
        "default": 0.0,
        "ttl_hours": 72,
        "hint": "الفرق خلال 5 جلسات مقسوماً على 100. مثال: ارتفاع 20 نقطة أساس (0.20%) = +0.002.",
    },
    "cpi_change": {
        "label": "تغير التضخم المتوقع / CPI (كسري)",
        "layer": "النموذج الاقتصادي",
        "min": -0.05,
        "max": 0.05,
        "step": 0.0005,
        "default": 0.0,
        "ttl_hours": 168,
        "hint": "مثال: تغير +0.20% يُكتب +0.002.",
    },
    "open_interest_ratio": {
        "label": "نسبة المراكز المفتوحة (Open Interest Ratio)",
        "layer": "نموذج التدفقات",
        "min": 0.3,
        "max": 3.0,
        "step": 0.05,
        "default": 1.0,
        "ttl_hours": 168,
        "hint": "نسبة العقود المفتوحة الحالية لمتوسط 20 فترة (1.0 = محايد، > 1.5 = تضخم مراكز).",
    },
    "volume_spike": {
        "label": "طفرة حجم التداول (Volume Spike)",
        "layer": "نموذج التدفقات",
        "min": 0.2,
        "max": 5.0,
        "step": 0.1,
        "default": 1.0,
        "ttl_hours": 48,
        "hint": "نسبة حجم تداول اليوم إلى متوسط 20 يوماً لصندوق GLD أو عقود COMEX (1.0 = طبيعي، > 2.0 = ذروة).",
    },
    "etf_outflow_ratio": {
        "label": "نسبة تدفقات صناديق ETF الخارجة",
        "layer": "نموذج التدفقات",
        "min": -0.2,
        "max": 0.5,
        "step": 0.005,
        "default": 0.0,
        "ttl_hours": 168,
        "hint": "موجب = خروج سيولة من صناديق الذهب (مثل 0.02 = خروج 2%)، 0.0 = محايد. المصدر: مجلس الذهب العالمي أو تدفقات GLD.",
    },
    "ai_bubble_score": {
        "label": "مؤشر فقاعة التكنولوجيا والذكاء الاصطناعي",
        "layer": "طبقة AI والسيولة",
        "min": 0.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.0,
        "ttl_hours": 168,
        "hint": "من 0.0 (لا فقاعة) إلى 1.0 (تضخم شديد وخطر تصحيح حاد في ناسداك).",
    },
    "ai_earnings_surprise": {
        "label": "مفاجأة أرباح شركات AI",
        "layer": "طبقة AI والسيولة",
        "min": -0.5,
        "max": 0.5,
        "step": 0.01,
        "default": 0.0,
        "ttl_hours": 336,
        "hint": "سالب إذا خيبت أرباح كبرى شركات التكنولوجيا التوقعات (مثل -0.05)، وموجب إذا فاقتها.",
    },
    "ipo_sentiment": {
        "label": "زخم الطروحات والمضاربة (IPO Sentiment)",
        "layer": "طبقة AI والسيولة",
        "min": -1.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.0,
        "ttl_hours": 336,
        "hint": "من -1 إلى +1 (0.0 = محايد).",
    },
    "algo_intensity": {
        "label": "كثافة التداول الخوارزمي (Algo Intensity)",
        "layer": "كاشف حالة السوق",
        "min": 0.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.0,
        "ttl_hours": 72,
        "hint": "من 0.0 (طبيعي) إلى 1.0 (هيمنة عالية للخوارزميات؛ > 0.75 يرفع نقاط التوتر).",
    },
    "gold_equity_corr": {
        "label": "ارتباط الذهب بالأسهم (نازداك)",
        "layer": "كاشف حالة السوق",
        "min": -1.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.0,
        "ttl_hours": 168,
        "hint": "من -1 إلى +1. إذا تجاوز +0.40 يعني أن الذهب قد يُسحب مع هبوط الأسهم.",
    },
    "gold_ai_correlation": {
        "label": "ارتباط الذهب بأسهم AI",
        "layer": "طبقة AI والسيولة",
        "min": -1.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.0,
        "ttl_hours": 168,
        "hint": "من -1 إلى +1 (0.0 = محايد).",
    },
    "vix": {
        "label": "مؤشر الخوف (VIX)",
        "layer": "كاشف حالة السوق",
        "min": 8.0,
        "max": 90.0,
        "step": 0.5,
        "default": 20.0,
        "ttl_hours": 48,
        "hint": "تحت 20 طبيعي، 25-35 توتر، فوق 35 ذعر.",
    },
    "sp500_change_5d": {
        "label": "تغير الأسهم/ناسداك خلال 5 جلسات (كسري)",
        "layer": "كاشف حالة السوق",
        "min": -0.30,
        "max": 0.30,
        "step": 0.005,
        "default": 0.0,
        "ttl_hours": 48,
        "hint": "مثال: هبوط -3% يُكتب -0.03.",
    },
    "treasury_yield": {
        "label": "عائد سندات 10 سنوات (%)",
        "layer": "النموذج الاقتصادي",
        "min": 0.5,
        "max": 12.0,
        "step": 0.05,
        "default": 4.5,
        "ttl_hours": 72,
        "hint": "النسبة المئوية للعائد الاسمي (مثل 4.25).",
    },
    "core_pce": {
        "label": "التضخم الأساسي Core PCE السنوي (%)",
        "layer": "وحدة الركود التضخمي",
        "min": 0.0,
        "max": 15.0,
        "step": 0.1,
        "default": 2.8,
        "ttl_hours": 720,
        "hint": "التغير السنوي لمؤشر PCEPILFE من FRED أو BEA.",
    },
    "gdp_growth": {
        "label": "نمو الناتج المحلي الحقيقي (%)",
        "layer": "وحدة الركود التضخمي",
        "min": -10.0,
        "max": 15.0,
        "step": 0.1,
        "default": 2.5,
        "ttl_hours": 720,
        "hint": "نمو الناتج الحقيقي السنوي أو الفصلي المُسنّن (GDPC1 / A191RL1Q225SBEA).",
    },
    "unemployment_change": {
        "label": "تغير البطالة خلال 3 أشهر (نقطة مئوية)",
        "layer": "وحدة الركود التضخمي",
        "min": -3.0,
        "max": 5.0,
        "step": 0.1,
        "default": 0.0,
        "ttl_hours": 720,
        "hint": "الفرق في معدل البطالة UNRATE مقارنة بقبل 3 أشهر.",
    },
    "real_rate": {
        "label": "العائد الحقيقي 10 سنوات (%)",
        "layer": "وحدة الركود التضخمي",
        "min": -3.0,
        "max": 6.0,
        "step": 0.05,
        "default": 1.5,
        "ttl_hours": 72,
        "hint": "قراءة DFII10 من FRED.",
    },
    "oil_price": {
        "label": "سعر خام غرب تكساس (دولار/برميل)",
        "layer": "وحدة الركود التضخمي",
        "min": 20.0,
        "max": 250.0,
        "step": 0.5,
        "default": 75.0,
        "ttl_hours": 72,
        "hint": "قراءة DCOILWTICO من FRED.",
    },
}


def _parse_iso(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def is_override_expired(entry, now=None):
    """التحقق مما إذا انتهت صلاحية الإدخال اليدوي حسب TTL الخاص به."""
    if not isinstance(entry, dict):
        return True
    ttl_hours = entry.get("ttl_hours")
    if ttl_hours is None or ttl_hours <= 0:
        return False
    updated = _parse_iso(entry.get("updated_at"))
    if updated is None:
        return False
    current = now or datetime.now(timezone.utc)
    return current > updated + timedelta(hours=float(ttl_hours))


def _clamp_override_value(field, value):
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    spec = FIELD_SPECS.get(field)
    if spec:
        num = max(spec["min"], min(spec["max"], num))
    return num


def apply_overrides(data, overrides_payload, now=None):
    """تطبيق التعديلات اليدوية السارية على لقطة البيانات وتحديث sources."""
    data = dict(data)
    sources = data.get("sources")
    sources = dict(sources) if isinstance(sources, dict) else {}

    if not isinstance(overrides_payload, dict):
        data["sources"] = sources
        data["active_overrides"] = []
        data["expired_overrides"] = []
        return data

    entries = overrides_payload.get("overrides", overrides_payload)
    if not isinstance(entries, dict):
        data["sources"] = sources
        data["active_overrides"] = []
        data["expired_overrides"] = []
        return data

    active = []
    expired = []
    source_key_map = {
        "dxy_value": "dxy",
        "nasdaq_value": "nasdaq",
        "sp500_change_5d": "nasdaq",
        "treasury_yield": "treasury",
    }

    for field, entry in entries.items():
        if field not in FIELD_SPECS or not isinstance(entry, dict):
            continue
        if is_override_expired(entry, now=now):
            expired.append(field)
            continue
        value = _clamp_override_value(field, entry.get("value"))
        if value is None:
            continue

        data[field] = value
        note = str(entry.get("note") or "").strip()
        note_suffix = f" ({note})" if note else ""
        label = f"إدخال يدوي — مدير النظام{note_suffix}"
        sources[field] = label
        if field in source_key_map:
            sources[source_key_map[field]] = label
        active.append(field)

    data["sources"] = sources
    data["active_overrides"] = active
    data["expired_overrides"] = expired
    return data


def build_overrides_payload(entries, updated_by="admin", now=None):
    """بناء ملف JSON منظم لحفظ manual_overrides.json."""
    moment = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    clean_entries = {}
    for field, entry in (entries or {}).items():
        if field not in FIELD_SPECS or not isinstance(entry, dict):
            continue
        value = _clamp_override_value(field, entry.get("value"))
        if value is None:
            continue
        ttl_hours = entry.get("ttl_hours", FIELD_SPECS[field]["ttl_hours"])
        try:
            ttl_hours = int(ttl_hours)
        except (TypeError, ValueError):
            ttl_hours = FIELD_SPECS[field]["ttl_hours"]
        clean_entries[field] = {
            "value": round(value, 6),
            "updated_at": str(entry.get("updated_at") or moment),
            "ttl_hours": max(1, ttl_hours),
            "note": str(entry.get("note") or "").strip()[:160],
        }

    return {
        "updated_at": moment,
        "updated_by": str(updated_by or "admin"),
        "overrides": clean_entries,
    }


def save_overrides_to_github(
    payload,
    token,
    repo=DEFAULT_REPO,
    branch=DEFAULT_BRANCH,
    path=OVERRIDES_PATH,
    commit_message="Admin update: manual market overrides",
):
    """نشر manual_overrides.json مباشرة إلى مستودع GitHub عبر REST API."""
    if not token:
        return False, "لم يتم إعداد رمز GITHUB_TOKEN في أسرار التطبيق."

    api_url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    try:
        current = requests.get(api_url, params={"ref": branch}, headers=headers, timeout=15)
        sha = current.json().get("sha") if current.status_code == 200 else None

        content_str = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        encoded = base64.b64encode(content_str.encode("utf-8")).decode("ascii")
        body = {
            "message": commit_message,
            "content": encoded,
            "branch": branch,
        }
        if sha:
            body["sha"] = sha

        resp = requests.put(api_url, headers=headers, json=body, timeout=15)
        if resp.status_code in (200, 201):
            return True, "تم حفظ التعديلات اليدوية ونشرها على GitHub بنجاح."
        return False, f"رفض GitHub التحديث (HTTP {resp.status_code}): {resp.text[:200]}"
    except requests.RequestException as exc:
        return False, f"تعذر الاتصال بـ GitHub API: {type(exc).__name__}"


def get_or_infer_health_report(data):
    """إرجاع health_report المخزّن في data.json أو استنتاجه من مصادر اللقطة الحالية."""
    health = data.get("health_report")
    if isinstance(health, dict):
        return health

    sources = data.get("sources") if isinstance(data.get("sources"), dict) else {}
    inferred_missing = [
        {"field": field, "label": spec["label"], "layer": spec["layer"], "hint": spec["hint"]}
        for field, spec in FIELD_SPECS.items()
        if not str(sources.get(field, ""))
        or "احتياطي" in str(sources.get(field, ""))
        or "غير محسوب" in str(sources.get(field, ""))
    ]
    return {
        "status": "WARNING" if inferred_missing else "OK",
        "message": f"📌 {len(inferred_missing)} حقول بدون مصدر حي مسجل حالياً.",
        "failed_live_sources": [],
        "manual_needed": inferred_missing,
        "expired_overrides": [
            {"field": f, "label": FIELD_SPECS.get(f, {}).get("label", f)}
            for f in data.get("expired_overrides", [])
        ],
    }
