"""صفحة رادار مخاطر الذهب (احتمال هبوط >= 5% خلال 20 جلسة، معاير على 2000–2026)."""
import requests
import streamlit as st

from auth import safe_html
from calibration import predict_tail_risk_20d
from data_fetcher import fetch_all_data, fetch_repo_json

GH_PAGES_RISK_URL = "https://raw.githubusercontent.com/NAJIB-26/gold-x-3.0/gh-pages/risk.json"


@st.cache_data(ttl=300, show_spinner=False)
def _load_published_risk():
    try:
        response = requests.get(GH_PAGES_RISK_URL, timeout=10)
        if response.status_code == 200:
            payload = response.json()
            if isinstance(payload, dict) and payload.get("ok") or payload.get("gate_passed") is not None:
                return payload
    except (requests.RequestException, ValueError):
        pass
    return None


def render_risk_radar():
    st.title("📡 رادار مخاطر الذهب (20 جلسة)")
    st.caption("تقدير إحصائي لاحتمال هبوط الذهب 5% أو أكثر خلال 20 جلسة تداول، معاير على بيانات 2000–2026.")

    live = fetch_all_data()
    if live.get("current_price") is not None:
        st.metric("سعر الذهب الحالي (XAU/USD)", f"${float(live['current_price']):,.2f}")
        if live.get("updated_at"):
            st.caption(f"آخر تحديث لبيانات السعر: {safe_html(live['updated_at'])}")

    chart_raw = fetch_repo_json("chart_data.json", timeout=10)
    closes = chart_raw.get("close") if isinstance(chart_raw, dict) else None

    # أولوية للحساب المباشر على أحدث إغلاقات الشارت عبر حزمة المعايرة المحلية، مع بديل gh-pages.
    risk = predict_tail_risk_20d(chart_closes=closes)
    if not isinstance(risk, dict) or not risk.get("ok"):
        risk = _load_published_risk()

    if not risk:
        st.error("تعذر تحميل بيانات رادار المخاطر حالياً.")
        return

    st.subheader("مستوى الخطر خلال 20 جلسة")
    if not risk.get("gate_passed") or not risk.get("level"):
        st.warning("لا توجد إشارة موثوقة وفق اختبار التحقق الحالي؛ لا نعرض مستوى خطر.")
    else:
        high = risk["level"] == "مرتفع"
        left, right = st.columns(2)
        with left:
            st.metric("التصنيف", "🔴 مرتفع" if high else "🟢 عادي")
            probability = risk.get("probability")
            if probability is not None:
                st.metric("احتمال هبوط 5%+", f"{float(probability):.1%}")
        with right:
            st.metric("آخر تاريخ معايرة", str(risk.get("as_of", "غير متاح")))
            st.metric("المتوسط التاريخي العام", f"{float(risk.get('base_rate', 0)):.1%}")

        levels = risk.get("levels", [])
        if levels:
            st.subheader("المعايرة التاريخية (Walk-Forward 2004–2026)")
            st.caption("معدل حدوث هبوط ≥5% فعلياً خلال 20 جلسة بعد ظهور كل مستوى في الاختبار المتدرج.")
            table_lines = [
                "| المستوى | معدل الهبوط الفعلي | متوسط احتمال النموذج | عدد الأيام |",
                "| :--- | :---: | :---: | :---: |",
            ]
            for item in levels:
                table_lines.append(
                    f"| {safe_html(item.get('level', '—'))} | "
                    f"{float(item.get('event_rate', 0)):.1%} | "
                    f"{float(item.get('mean_prob', 0)):.1%} | "
                    f"{item.get('n', '—')} |"
                )
            st.markdown("\n".join(table_lines))

    with st.expander("منهجية المؤشر وحدوده الإحصائية"):
        st.markdown(
            """
            - يقدّر خطر هبوط **5% أو أكثر** خلال **20 جلسة تداول** باستخدام انحدار لوجستي منتظم (L2=100) على ميزات التقلب والزخم والارتداد.
            - تم التحقق من المعايرة عبر اختبار **Walk-Forward** مع فجوة زمنية تمنع تسرب المستقبل.
            - الإشارة تكميلية لدعم القرار وليست توصية شراء أو بيع.
            """
        )
        auc_val = risk.get("auc") or (risk.get("evaluation") or {}).get("auc")
        bss_val = risk.get("brier_skill_score") or (risk.get("evaluation") or {}).get("brier_skill_score")
        test_range = risk.get("test_range") or (risk.get("evaluation") or {}).get("test_range")
        if auc_val is not None:
            st.write(f"AUC: `{float(auc_val):.3f}` | Brier Skill Score: `{float(bss_val or 0):.4f}`")
        if test_range:
            st.write("نطاق الاختبار التاريخي: " + " – ".join(map(str, test_range)))
        st.write(f"النموذج: {risk.get('model', 'غير محدد')}")
