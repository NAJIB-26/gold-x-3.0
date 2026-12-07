"""Streamlit page for the standalone gold-risk radar."""

import requests
import streamlit as st


REPO = "https://raw.githubusercontent.com/NAJIB-26/gold-x-3.0"
RISK_URL = f"{REPO}/gh-pages/risk.json"
DATA_URL = f"{REPO}/main/data.json"

st.set_page_config(page_title="رادار مخاطر الذهب | GOLD-X", page_icon="📡", layout="wide")
st.markdown(
    """
    <style>
    .stApp { direction: rtl; }
    [data-testid="stMarkdownContainer"] { text-align: right; }
    .risk-card { padding: 1.25rem; border-radius: 14px; background: rgba(184,134,11,.10); }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("📡 رادار مخاطر الذهب")
st.caption("تقدير تاريخي لاحتمال هبوط الذهب 5% أو أكثر خلال 20 جلسة تداول. لا يتنبأ بالسعر ولا يقدم توصية استثمارية.")

@st.cache_data(ttl=300, show_spinner=False)
def load_json(url):
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("البيانات المستلمة ليست بصيغة صحيحة")
    return payload

try:
    risk = load_json(RISK_URL)
except (requests.RequestException, ValueError) as exc:
    risk = None
    st.error(f"تعذر تحميل بيانات رادار المخاطر المنشورة: {exc}")

try:
    live = load_json(DATA_URL)
except (requests.RequestException, ValueError):
    live = {}

if live.get("current_price") is not None:
    try:
        st.metric("سعر الذهب الحالي (XAU/USD)", f"${float(live['current_price']):,.2f}")
        if live.get("updated_at"):
            st.caption(f"آخر تحديث لبيانات السعر: {live['updated_at']}")
    except (TypeError, ValueError):
        st.info("بيانات السعر الحالية غير متاحة مؤقتاً.")
else:
    st.info("تعذر تحميل السعر الحالي؛ يمكنك الاطلاع على بقية بيانات المخاطر أدناه.")

if risk:
    st.subheader("مستوى الخطر")
    if not risk.get("gate_passed") or not risk.get("level"):
        st.warning("لا توجد إشارة موثوقة وفق اختبار التحقق الحالي؛ لا نعرض مستوى خطر.")
    else:
        high = risk["level"] == "مرتفع"
        left, right = st.columns(2)
        with left:
            st.metric("التصنيف", "🔴 مرتفع" if high else "🟢 عادي")
            probability = risk.get("probability")
            if probability is not None:
                st.metric("احتمال النموذج", f"{float(probability):.1%}")
        with right:
            st.metric("آخر تاريخ في بيانات الرادار", str(risk.get("as_of", "غير متاح")))
            st.metric("المتوسط التاريخي العام", f"{float(risk.get('base_rate', 0)):.1%}")

        levels = risk.get("levels", [])
        if levels:
            st.subheader("المعايرة التاريخية")
            st.caption("كم مرة حدث هبوط 5% أو أكثر خلال 20 جلسة بعد ظهور كل مستوى في الاختبار الرجعي المتدرج.")
            st.dataframe(
                [
                    {
                        "المستوى": item.get("level", "—"),
                        "معدل الهبوط الفعلي": f"{float(item.get('event_rate', 0)):.1%}",
                        "متوسط احتمال النموذج": f"{float(item.get('mean_prob', 0)):.1%}",
                        "عدد الأيام": item.get("n", "—"),
                    }
                    for item in levels
                ],
                hide_index=True,
                use_container_width=True,
            )

    evaluation = risk.get("evaluation", {})
    with st.expander("منهجية المؤشر وحدوده"):
        st.markdown(
            """
            - يعتمد المؤشر على حركة السعر التاريخية، ويقدّر خطر هبوط **5% أو أكثر** خلال **20 جلسة**.
            - نتائج المعايرة اختبار رجعي؛ الأداء السابق لا يضمن نتائج مستقبلية.
            - الإشارة محدودة وليست أداة تنبؤ مؤكدة أو توصية شراء/بيع.
            """
        )
        if evaluation:
            if evaluation.get("auc") is not None:
                st.write(f"AUC: {float(evaluation['auc']):.2f} (0.50 يعادل الصدفة تقريباً).")
            if evaluation.get("test_range"):
                st.write("نطاق الاختبار: " + " – ".join(map(str, evaluation["test_range"])))
        st.write(f"النموذج: {risk.get('model', 'غير محدد')}")

st.divider()
st.caption("بيانات المؤشر تُحدّث عبر نشر GitHub Pages؛ قد يختلف تاريخها عن تاريخ السعر الحي. هذا المحتوى للتوعية فقط وليس نصيحة استثمارية.")
