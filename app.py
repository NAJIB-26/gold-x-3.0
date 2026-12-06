"""
GOLD-X 3.0 — المنصة الاستثمارية المتكاملة
يتضمن: النموذج + الأخبار + دليل المؤشرات
"""
import streamlit as st
import plotly.graph_objects as go
import requests
import pandas as pd
from datetime import datetime, timezone
from data_fetcher import fetch_all_data
from model import gold_x_model
from news_fetcher import get_news, is_live, FEEDS


@st.cache_data(ttl=300)
def get_historical_data(timeframe="يومي (1D)"):
    """Load and validate historical OHLC data published in chart_data.json."""
    url = "https://raw.githubusercontent.com/NAJIB-26/gold-x-3.0/main/chart_data.json"
    try:
        response = requests.get(url, timeout=15)
        response.raise_for_status()
        raw_data = response.json()
        required = ("dates", "open", "high", "low", "close")
        if not isinstance(raw_data, dict) or any(key not in raw_data for key in required):
            return None
        lengths = {len(raw_data[key]) for key in required}
        if len(lengths) != 1 or not lengths or next(iter(lengths)) == 0:
            return None

        df = pd.DataFrame(
            {
                "Open": raw_data["open"],
                "High": raw_data["high"],
                "Low": raw_data["low"],
                "Close": raw_data["close"],
            },
            index=pd.to_datetime(raw_data["dates"], errors="coerce"),
        )
        df = df.replace([float("inf"), float("-inf")], float("nan"))
        df = df.apply(pd.to_numeric, errors="coerce").dropna()
        df = df.loc[~df.index.isna()].sort_index()
        df = df[~df.index.duplicated(keep="last")]
        if df.empty:
            return None

        if timeframe == "أسبوعي (1W)":
            df = df.resample("W").agg(
                {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
            ).dropna()
        elif timeframe == "شهري (1M)":
            df = df.resample("ME").agg(
                {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
            ).dropna()
        return df if not df.empty else None
    except Exception:
        return None


DATA_STALE_AFTER_SECONDS = 2 * 60 * 60


def _parse_updated_at(value):
    """Parse the UTC timestamp published with the data snapshot."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _format_update_age(value):
    updated_at = _parse_updated_at(value)
    if updated_at is None:
        return "وقت التحديث غير متاح", True

    age_seconds = max(0, (datetime.now(timezone.utc) - updated_at).total_seconds())
    if age_seconds < 60:
        age_text = "الآن"
    elif age_seconds < 3600:
        minutes = int(age_seconds // 60)
        age_text = "منذ دقيقة" if minutes == 1 else "منذ دقيقتين" if minutes == 2 else f"منذ {minutes} دقيقة"
    elif age_seconds < 86400:
        hours = int(age_seconds // 3600)
        age_text = "منذ ساعة" if hours == 1 else "منذ ساعتين" if hours == 2 else f"منذ {hours} ساعة"
    else:
        days = int(age_seconds // 86400)
        age_text = "منذ يوم" if days == 1 else "منذ يومين" if days == 2 else f"منذ {days} يومًا"

    is_stale = age_seconds > DATA_STALE_AFTER_SECONDS
    absolute_time = updated_at.strftime("%Y-%m-%d %H:%M UTC")
    freshness = " · بيانات متأخرة" if is_stale else ""
    return f"{age_text} ({absolute_time}){freshness}", is_stale


def _source_status(source, data_is_stale):
    source_text = str(source or "").lower()
    if "احتياطي" in source_text or "fallback" in source_text or "غير محدد" in source_text:
        return "🔴", "قيمة احتياطية"
    if data_is_stale or "متأخر" in source_text or "مخزنة مؤقتًا" in source_text:
        return "🟡", "متأخر"
    return "🟢", "محدّث"


def _neutral_recommendation(recommendation):
    """Render the model output as a directional signal, not investment advice."""
    text = str(recommendation or "")
    if any(term in text for term in ("لا تشتر", "بيع قسري", "لا تشترِ")):
        return "📉 يميل النموذج إلى الانخفاض"
    if "شراء" in text:
        return "📈 يميل النموذج إلى الارتفاع"
    if "انتظار" in text or "حياد" in text:
        return "⏸️ حياد / انتظار"
    return text


# ═══════════════════════════════════════════════════
# إعدادات الصفحة
# ═══════════════════════════════════════════════════
st.set_page_config(
    page_title="GOLD-X 3.0 | منصة توقع الذهب",
    page_icon="🥇",
    layout="wide",
    initial_sidebar_state="expanded"
)


# ═══════════════════════════════════════════════════
# CSS احترافي
# ═══════════════════════════════════════════════════
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;900&display=swap');
    
    html, body, [class*="css"] {
        font-family: 'Cairo', 'Segoe UI', sans-serif;
        direction: rtl;
    }
    
    .main-title {
        font-size: 3rem; font-weight: 900;
        background: linear-gradient(90deg, #FFD700 0%, #FFA500 50%, #FF8C00 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        text-align: center;
        margin-bottom: 0.5rem;
        letter-spacing: -1px;
    }
    
    .subtitle {
        text-align: center;
        color: #B0B8D4;
        font-size: 1.1rem;
        margin-bottom: 2rem;
    }
    
    .metric-card {
        background: linear-gradient(135deg, #151A3A 0%, #1E2545 100%);
        border: 1px solid #2A3463;
        border-radius: 16px;
        padding: 1.5rem;
        text-align: center;
        box-shadow: 0 4px 20px rgba(0,0,0,0.3);
        transition: transform 0.3s ease;
    }
    .metric-card:hover {
        transform: translateY(-4px);
        border-color: #FFD700;
    }
    .metric-label { color: #8892B0; font-size: 0.9rem; font-weight: 600; margin-bottom: 0.5rem; }
    .metric-value { color: #FFFFFF; font-size: 2rem; font-weight: 900; }
    .metric-delta-pos { color: #00E676; font-size: 1rem; font-weight: 700; }
    .metric-delta-neg { color: #FF5252; font-size: 1rem; font-weight: 700; }
    .metric-meta { color: #AAB3CE; font-size: 0.78rem; line-height: 1.5; margin-top: 0.2rem; }
    
    .recommendation-card {
        background: linear-gradient(135deg, #1a1f3a 0%, #0f1429 100%);
        border-right: 6px solid #FFD700;
        border-radius: 12px;
        padding: 1.5rem 2rem;
        margin: 1rem 0;
        font-size: 1.3rem;
        font-weight: 700;
        color: #FFFFFF;
    }
    
    .regime-normal { background: linear-gradient(90deg, #00C853 0%, #00E676 100%);
        padding: 0.8rem 1.5rem; border-radius: 50px; color: #000; font-weight: 900; display: inline-block; }
    .regime-stress { background: linear-gradient(90deg, #FF9800 0%, #FFC107 100%);
        padding: 0.8rem 1.5rem; border-radius: 50px; color: #000; font-weight: 900; display: inline-block; }
    .regime-crisis { background: linear-gradient(90deg, #D32F2F 0%, #FF5252 100%);
        padding: 0.8rem 1.5rem; border-radius: 50px; color: #FFF; font-weight: 900; display: inline-block; }
    
    .news-card {
        background: linear-gradient(135deg, #151A3A 0%, #1E2545 100%);
        border-radius: 12px;
        padding: 1.2rem 1.5rem;
        margin: 1rem 0;
        border-right: 4px solid #FFD700;
        box-shadow: 0 2px 10px rgba(0,0,0,0.2);
    }
    .news-title {
        font-weight: 700;
        font-size: 1.1rem;
        color: #FFD700;
        margin-bottom: 0.5rem;
    }
    .news-summary { color: #B0B8D4; font-size: 0.95rem; line-height: 1.6; }
    .news-date { color: #6B7BA8; font-size: 0.8rem; margin-top: 0.5rem; }
    
    .explainer-box {
        background: rgba(30, 37, 69, 0.6);
        border-right: 4px solid #2196F3;
        border-radius: 8px;
        padding: 1rem 1.5rem;
        margin: 0.5rem 0;
        color: #B0B8D4;
        line-height: 1.7;
    }
    .explainer-box strong { color: #FFD700; }
    
    hr {
        border: none;
        height: 2px;
        background: linear-gradient(90deg, transparent, #FFD700, transparent);
        margin: 2rem 0;
    }
        [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0A0E27 0%, #151A3A 100%);
    }
    
        /* إصلاح الشريط الجانبي على الجوال */
    @media (max-width: 768px) {
        section[data-testid="stSidebar"] {
            width: 100vw !important; /* يأخذ عرض الشاشة بالكامل */
            min-width: 100vw !important;
            left: 0 !important;
            right: 0 !important;
            z-index: 999999 !important;
        }
        
        /* إجبار النصوص على العرض الأفقي */
        section[data-testid="stSidebar"] p,
        section[data-testid="stSidebar"] div,
        section[data-testid="stSidebar"] span,
        section[data-testid="stSidebar"] label {
            writing-mode: horizontal-tb !important;
            text-orientation: mixed !important;
            white-space: normal !important;
            word-wrap: break-word !important;
        }
    }
</style>
""", unsafe_allow_html=True)


# ═══════════════════════════════════════════════════
# العنوان الرئيسي
# ═══════════════════════════════════════════════════
st.markdown('<h1 class="main-title">🥇 GOLD-X 3.0</h1>', unsafe_allow_html=True)
st.markdown('<p class="subtitle">منصة متكاملة لتوقع أسعار الذهب | نموذج + أخبار + تحليل</p>',
            unsafe_allow_html=True)


# ═══════════════════════════════════════════════════
# جلب البيانات
# ═══════════════════════════════════════════════════
with st.spinner("⏳ جاري جلب البيانات والأخبار..."):
    try:
        data = fetch_all_data()
    except Exception as e:
        st.error(f"❌ فشل جلب البيانات: {e}")
        st.stop()

result = gold_x_model(data)
last_update_text, data_is_stale = _format_update_age(data.get("updated_at"))
if data.get("price_is_live"):
    _price_age_text, _ = _format_update_age(data.get("price_updated_at"))
    price_meta = f"🟢 سعر مباشر — {_price_age_text}"
else:
    price_meta = f"{'🟡' if data_is_stale else '🟢'} سعر اللقطة — {last_update_text}"


# ═══════════════════════════════════════════════════
# التبويبات الرئيسية
# ═══════════════════════════════════════════════════
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "📊 النموذج والتوقع",
    "🏛️ الفيدرالي",
    "🥇 مجلس الذهب العالمي",
    "📊 المحللون",
    "📈 أخبار الأسواق"
])


# ═════════════════════════════════════════════════════
# TAB 1: النموذج والتوقع
# ═════════════════════════════════════════════════════
with tab1:
    # ─── بطاقات السعر والتوقع وقوة الإشارة ───
    col1, col2, col3 = st.columns(3)

    with col1:
        st.markdown(f"""
        <div class="metric-card">
            <div class="metric-label">💰 السعر الحالي</div>
            <div class="metric-value">${data['current_price']:,.0f}</div>
            <div class="{'metric-delta-pos' if data['price_change'] >= 0 else 'metric-delta-neg'}">
                {data['price_change']*100:+.2f}%
            </div>
            <div class="metric-meta">{price_meta}</div>
        </div>""", unsafe_allow_html=True)

    with col2:
        dc = 'metric-delta-pos' if result['change_pct'] >= 0 else 'metric-delta-neg'
        st.markdown(f"""
        <div class="metric-card">
            <div class="metric-label">🎯 السعر المتوقع</div>
            <div class="metric-value">${result['predicted_price']:,.0f}</div>
            <div class="{dc}">{result['change_pct']:+.2f}%</div>
            <div class="metric-meta">خلال 5 جلسات تداول</div>
            <div class="metric-meta">آخر تحديث: {last_update_text}</div>
        </div>""", unsafe_allow_html=True)

    with col3:
        conf = result['confidence']
        color = "#00E676" if conf > 6 else "#FFC107" if conf > 3 else "#FF5252"
        st.markdown(f"""
        <div class="metric-card">
            <div class="metric-label">💪 قوة الإشارة (Signal Strength)</div>
            <div class="metric-value" style="color:{color}">{conf:.1f}/10</div>
            <div class="metric-meta">مقياس داخلي من 10، وليس ضماناً للدقة</div>
        </div>""", unsafe_allow_html=True)

    st.caption(
        f"🔌 يعتمد التوقع حالياً على {result['live_inputs_count']} من "
        f"{result['model_inputs_count']} مدخلاً حياً؛ بقية المدخلات قيم محايدة "
        "لا تؤثر في التوقع لأنه لا توجد لها مصادر بيانات حية بعد."
    )

    st.markdown("<hr>", unsafe_allow_html=True)

    # ─── حالة السوق والتوصية ───
    col_left, col_right = st.columns([1, 2])

    with col_left:
        regime_map = {
            'normal': ('regime-normal', '🟢 NORMAL', 'السوق طبيعي'),
            'stress': ('regime-stress', '🟠 STRESS', 'توتر - حذر'),
            'crisis': ('regime-crisis', '🔴 CRISIS', 'أزمة - بيع قسري')
        }
        css, label, desc = regime_map[result['regime']]
        st.markdown(f"""
        <div style="text-align:center;padding:1rem 0;">
            <div style="color:#8892B0;font-size:0.9rem;margin-bottom:0.5rem">حالة السوق</div>
            <div class="{css}">{label}</div>
            <div style="color:#B0B8D4;margin-top:0.5rem;font-size:0.9rem">{desc}</div>
        </div>""", unsafe_allow_html=True)

    with col_right:
        neutral_recommendation = _neutral_recommendation(result['recommendation'])
        st.markdown(f"""
        <div style="color:#8892B0;font-size:0.9rem;margin-bottom:0.5rem">اتجاه النموذج — إشارة معلوماتية وليست توصية استثمارية</div>
        <div class="recommendation-card">{neutral_recommendation}</div>
        """, unsafe_allow_html=True)

    st.markdown("<hr>", unsafe_allow_html=True)

    # ─── رادار + إنذارات ───
    col_radar, col_warn = st.columns(2)

    with col_radar:
        st.markdown("### 📡 رادار البيع القسري")
        radar = result['radar']
        if radar['status'] == "CRITICAL":
            st.error(f"{radar['msg']}\n\n**الدرجة: {radar['score']}/10**")
        elif radar['status'] == "WARNING":
            st.warning(f"{radar['msg']}\n\n**الدرجة: {radar['score']}/10**")
        else:
            st.success(f"{radar['msg']}\n\n**الدرجة: {radar['score']}/10**")

    with col_warn:
        st.markdown("### ⚠️ الإنذارات المبكرة")
        if result['warnings']:
            for w in result['warnings']:
                st.warning(w)
        else:
            st.success("✅ لا توجد إنذارات حالياً")

    with st.expander("📊 مؤشر إضافي: الركود التضخمي (تقدير غير حي)"):
        st.metric("القيمة الحالية", f"{result['stagflation_probability']}%")
        st.caption("هذا مؤشر تقديري يعتمد في الإصدار الحالي على مدخلات افتراضية/ثابتة، وليس احتمالاً إحصائياً أو قراءة اقتصادية مباشرة.")

    st.markdown("<hr>", unsafe_allow_html=True)

    # ─── الشارت التفاعلي (بدل تفصيل العوامل) ───
    st.markdown("### 📉 التحليل الفني وحركة السعر (الشارت)")

    timeframe = st.radio(
        "اختر الإطار الزمني:",
        ("يومي (1D)", "أسبوعي (1W)", "شهري (1M)"),
        horizontal=True,
        label_visibility="collapsed",
    )

    with st.spinner("جاري تحميل الشارت..."):
        df_chart = get_historical_data(timeframe)

    if df_chart is not None and not df_chart.empty:
        df_chart = df_chart.copy()
        df_chart["MA50"] = df_chart["Close"].rolling(window=50, min_periods=50).mean()
        df_chart["MA200"] = df_chart["Close"].rolling(window=200, min_periods=200).mean()

        fig_chart = go.Figure()
        fig_chart.add_trace(go.Candlestick(
            x=df_chart.index,
            open=df_chart["Open"],
            high=df_chart["High"],
            low=df_chart["Low"],
            close=df_chart["Close"],
            name="الذهب",
            increasing_line_color="#00E676",
            decreasing_line_color="#FF5252",
        ))

        if len(df_chart) >= 50:
            fig_chart.add_trace(go.Scatter(
                x=df_chart.index, y=df_chart["MA50"],
                line=dict(color="#FFC107", width=1.5), name="متوسط 50",
            ))
        if len(df_chart) >= 200:
            fig_chart.add_trace(go.Scatter(
                x=df_chart.index, y=df_chart["MA200"],
                line=dict(color="#2196F3", width=1.5), name="متوسط 200",
            ))

        forecast_date = df_chart.index[-1] + pd.offsets.BDay(5)
        fig_chart.add_trace(go.Scatter(
            x=[forecast_date],
            y=[result["predicted_price"]],
            mode="markers",
            marker=dict(symbol="star", size=18, color="#FFD700", line=dict(color="#FFFFFF", width=1)),
            name="توقع النموذج (5 جلسات)",
            hovertemplate="توقع النموذج بعد 5 جلسات<br>%{x|%Y-%m-%d}<br>$%{y:,.2f}<extra></extra>",
        ))

        fig_chart.update_layout(
            template="plotly_dark",
            plot_bgcolor="rgba(10,14,39,0.9)",
            paper_bgcolor="rgba(10,14,39,0.9)",
            font=dict(family="Cairo", size=14, color="#FFFFFF"),
            xaxis_rangeslider_visible=False,
            height=450,
            margin=dict(l=20, r=20, t=20, b=20),
            yaxis=dict(gridcolor="#2A3463", title="السعر ($)"),
            xaxis=dict(gridcolor="#2A3463"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig_chart, use_container_width=True)
    else:
        st.warning("⚠️ تعذر جلب بيانات الشارت حالياً. تأكد من تحديث الروبوت (Action) لإنشاء ملف chart_data.json.")

    st.markdown("<hr>", unsafe_allow_html=True)

    # ═══════════════════════════════════════════════════
    # دليل المؤشرات (التوضيحات)
    # ═══════════════════════════════════════════════════
    st.markdown("## 📚 دليل المؤشرات (ماذا تعني؟)")
    st.markdown("<p style='color:#B0B8D4;'>اضغط على أي مؤشر لقراءة شرحه</p>", unsafe_allow_html=True)

    # 1. عائد السندات
    with st.expander("🏛️ عائد السندات (10 سنوات) — القيمة الحالية: " + f"{data['treasury_yield']:.2f}%"):
        st.markdown(f"""
        <div class="explainer-box">
        <strong>ما هو؟</strong> هو العائد الذي تدفعه الحكومة الأمريكية لحاملي سنداتها لأجل 10 سنوات.<br><br>
        <strong>لماذا يهم الذهب؟</strong> الذهب لا يدر عائداً. عندما يرتفع عائد السندات، يصبح الاستثمار في السندات أكثر جاذبية، فيبيع المستثمرون الذهب لشراء السندات.<br><br>
        <strong>العلاقة:</strong> عكسية. كلما ارتفع العائد، انخفض الذهب (عادةً).<br><br>
        <strong>القيمة الحالية ({data['treasury_yield']:.2f}%):</strong> 
        {'⚠️ أعلى من 5% — منطقة ضغط شديد على الذهب' if data['treasury_yield'] > 5.0 else 
         '✅ أقل من 5% — ضغط معتدل' if data['treasury_yield'] > 4.0 else 
         '🟢 منخفض — داعم للذهب'}
        </div>
        """, unsafe_allow_html=True)

    # 2. الدولار
    dxy_change = data.get('dxy_change', 0.0)
    dxy_sources = data.get('sources') if isinstance(data.get('sources'), dict) else {}
    dxy_change_source = str(dxy_sources.get('dxy_change', 'احتياطي'))
    if 'احتياطي' in dxy_change_source:
        dxy_change_status = '⚠️ تغير 5 جلسات غير محسوب من FRED؛ لا يمكن استنتاج اتجاهه.'
    elif dxy_change > 0:
        dxy_change_status = '⚠️ مؤشر الدولار الواسع يقوى — ضغط محتمل على الذهب.'
    elif dxy_change < 0:
        dxy_change_status = '🟢 مؤشر الدولار الواسع يضعف — دعم محتمل للذهب.'
    else:
        dxy_change_status = 'لا يوجد تغير مسجل خلال 5 جلسات.'

    with st.expander("💵 مؤشر الدولار الأمريكي الواسع (DTWEXBGS، ليس ICE DXY) — القيمة الحالية: " + f"{data['dxy_value']:.2f}"):
        st.markdown(f"""
        <div class="explainer-box">
        <strong>ما هو؟</strong> سلسلة DTWEXBGS من الاحتياطي الفيدرالي، وتقيس القيمة الاسمية للدولار مقابل سلة واسعة مرجحة تجارياً من الشركاء التجاريين للولايات المتحدة. ليست مؤشر ICE DXY ذي السلة الثابتة والأوزان المختلفة.<br><br>
        <strong>لماذا يهم الذهب؟</strong> الذهب مسعّر بالدولار. عندما يقوى الدولار، يصبح الذهب أكثر تكلفة لحاملي العملات الأخرى، فينخفض الطلب.<br><br>
        <strong>العلاقة:</strong> عكسية. ارتفاع الدولار = ضغط على الذهب.<br><br>
        <strong>التغير في 5 جلسات:</strong> {dxy_change*100:+.2f}% ({dxy_change_source})<br>
        {dxy_change_status}
        </div>
        """, unsafe_allow_html=True)

    # 3. VIX
    with st.expander("📊 مؤشر الخوف (VIX) — القيمة الحالية: " + f"{data['vix']:.2f}"):
        st.markdown(f"""
        <div class="explainer-box">
        <strong>ما هو؟</strong> مؤشر يقيس تقلبات السوق المتوقعة. كلما ارتفع، زاد الخوف في الأسواق.<br><br>
        <strong>لماذا يهم الذهب؟</strong> عادةً، ارتفاع VIX يدعم الذهب كملاذ آمن. لكن إذا ارتفع بشدة (فوق 35)، فقد يبيع المستثمرون كل شيء (بما فيه الذهب) لتوفير سيولة.<br><br>
        <strong>القيم:</strong><br>
        • 0-15: هدوء شديد (قد يكون مؤقتاً)<br>
        • 15-25: طبيعي<br>
        • 25-35: توتر<br>
        • 35+: ذعر (خطر بيع قسري)<br><br>
        <strong>القيمة الحالية ({data['vix']:.2f}):</strong> 
        {'🔴 ذعر — خطر بيع قسري' if data['vix'] > 35 else 
         '🟠 توتر — حذر' if data['vix'] > 25 else 
         '🟢 طبيعي'}
        </div>
        """, unsafe_allow_html=True)

    # 4. الارتباط بالأسهم
    corr_is_live = bool(data.get('corr_is_live'))
    corr_text = f"{data['gold_equity_corr']:.2f}" if corr_is_live else "غير محسوب"
    if not corr_is_live:
        corr_status = '⏸️ لم يُحسب بعد من بيانات حية؛ يُستخدم قيمة محايدة لا تؤثر في التوقع.'
    elif data['gold_equity_corr'] > 0.5:
        corr_status = '🔴 مرتفع جداً — الذهب رهينة للأسهم'
    elif data['gold_equity_corr'] > 0.3:
        corr_status = '🟠 مرتفع — حذر'
    else:
        corr_status = '🟢 منخفض — الذهب ملاذ آمن حقيقي'

    with st.expander("🔗 ارتباط الذهب بالأسهم — القيمة الحالية: " + corr_text):
        st.markdown(f"""
        <div class="explainer-box">
        <strong>ما هو؟</strong> يقيس كيف يتحرك الذهب مع أسهم التكنولوجيا (ناسداك). يتراوح بين -1 و +1.<br><br>
        <strong>لماذا يهم؟</strong><br>
        • <strong>ارتباط منخفض (&lt; 0.2):</strong> الذهب يتحرك مستقلاً — هذا هو الوضع الطبيعي (ملاذ آمن حقيقي).<br>
        • <strong>ارتباط مرتفع (&gt; 0.5):</strong> الذهب يتحرك مع الأسهم — خطر! يعني أن البيع القسري للأسهم سيسحب الذهب للأسفل معه.<br><br>
        <strong>العلاقة:</strong> كلما زاد الارتباط، قلّت حصانة الذهب أمام انهيار الأسهم.<br><br>
        <strong>القيمة الحالية ({corr_text}):</strong>
        {corr_status}
        </div>
        """, unsafe_allow_html=True)

    # 5. رادار البيع القسري
    with st.expander("📡 رادار البيع القسري — الدرجة الحالية: " + f"{result['radar']['score']}/10"):
        st.markdown(f"""
        <div class="explainer-box">
        <strong>ما هو؟</strong> مؤشر يخبرك إذا كان الهبوط الحالي بسبب "بيع قسري" (مضاربون مُجبرون على البيع) أو "بيع اختياري" (قرار استثماري).<br><br>
        <strong>كيف يُحسب؟</strong> يعتمد على:<br>
        • حجم التداول (إذا كان 2x+ من المتوسط)<br>
        • تغير السعر (إذا كان هبوطاً حاداً)<br>
        • انهيار الأسهم (مصدر الضغط)<br>
        • المراكز المفتوحة (الوقود)<br><br>
        <strong>المستويات:</strong><br>
        • <strong>0-3 (CLEAR):</strong> السوق مستقر — يمكن التفكير في الشراء.<br>
        • <strong>4-6 (WARNING):</strong> ضغط بيع محتمل — راقب.<br>
        • <strong>7-10 (CRITICAL):</strong> بيع قسري نشط — لا تشترِ، انتظر 48-72 ساعة.<br><br>
        <strong>الدرجة الحالية ({result['radar']['score']}/10):</strong> 
        {'🔴 حرج — لا تشترِ' if result['radar']['score'] >= 7 else 
         '🟠 تحذير — راقب' if result['radar']['score'] >= 4 else 
         '🟢 آمن'}
        </div>
        """, unsafe_allow_html=True)

    # 6. قوة الإشارة
    with st.expander("💪 قوة الإشارة (Signal Strength) — القيمة الحالية: " + f"{result['confidence']:.1f}/10"):
        st.markdown(f"""
        <div class="explainer-box">
        <strong>ما هي؟</strong> مقياس داخلي من 10 لحجم الإشارة التي ينتجها النموذج، وليس احتمالاً إحصائياً أو ضماناً للدقة.<br><br>
        <strong>لماذا تنخفض؟</strong><br>
        • في حالة CRISIS، تنخفض الثقة تلقائياً لأن السوق غير عقلاني.<br>
        • إذا كان التغير المتوقع صغيراً (مثلاً 0.5%)، تنخفض الثقة.<br>
        • لا تتجاوز القيمة نسبة المدخلات الحية من إجمالي مدخلات النموذج.<br><br>
        <strong>المستويات:</strong><br>
        • <strong>0-3:</strong> قوة إشارة منخفضة.<br>
        • <strong>4-6:</strong> قوة إشارة متوسطة.<br>
        • <strong>7-10:</strong> قوة إشارة مرتفعة.<br><br>
        <strong>القيمة الحالية ({result['confidence']:.1f}/10):</strong>
        {'🟢 مرتفعة' if result['confidence'] > 6 else
         '🟡 متوسطة' if result['confidence'] > 3 else 
         '🔴 منخفضة'}
        </div>
        """, unsafe_allow_html=True)

    # 7. الركود التضخمي
    with st.expander("📊 مؤشر الركود التضخمي — تقدير غير حي: " + f"{result['stagflation_probability']}%"):
        st.markdown(f"""
        <div class="explainer-box">
        <strong>ما هو؟</strong> مقياس استكشافي يجمع مؤشرات مرتبطة بالتضخم والنمو والبطالة والفائدة والنفط.<br><br>
        <strong>حدود القراءة:</strong> القيم التي تدخل في هذا المؤشر ثابتة/افتراضية في الإصدار الحالي، لذلك لا تمثل بيانات اقتصادية حية ولا احتمالاً إحصائياً لحدوث الركود التضخمي. عُرض هنا بحجم ثانوي لهذا السبب.<br><br>
        <strong>القيمة الحالية ({result['stagflation_probability']}%):</strong> تُعرض كقيمة المؤشر فقط، ولا ينبغي تفسيرها كتوقع مؤكد.
        </div>
        """, unsafe_allow_html=True)

    # 8. حالة السوق
    with st.expander("🚦 حالة السوق (Regime) — الحالية: " + result['regime'].upper()):
        st.markdown(f"""
        <div class="explainer-box">
        <strong>ما هو؟</strong> تصنيف السوق حسب درجة الخطر: NORMAL أو STRESS أو CRISIS.<br><br>
        <strong>كيف يُحدد؟</strong> من خلال 5 مؤشرات: VIX، تغير ناسداك، الارتباط، كثافة الخوارزميات، والمراكز المفتوحة.<br><br>
        <strong>كل حالة تعني:</strong><br>
        • <strong>NORMAL (طبيعي):</strong> الأساسيات تحكم السوق. النموذج الاقتصادي هو الأهم (60%).<br>
        • <strong>STRESS (توتر):</strong> الارتباطات تتغير. نعطي وزناً أكبر للتدفقات (35%).<br>
        • <strong>CRISIS (أزمة):</strong> البيع القسري يحكم. التدفقات هي الأهم (60%).<br><br>
        <strong>حالتك الحالية: {result['regime'].upper()}</strong>
        </div>
        """, unsafe_allow_html=True)


# ═════════════════════════════════════════════════════
# TAB 2-5: الأخبار
# ═════════════════════════════════════════════════════
def render_news_tab(category):
    """دالة مساعدة لعرض تبويب أخبار"""
    news = get_news(category)
    live = is_live(category)
    
    if live:
        st.success("🟢 الأخبار محدثة مباشرة من المصدر")
    else:
        st.info("📌 المصادر الحية غير متاحة حالياً — يتم عرض محتوى احتياطي محدث")
    
    if not news:
        st.warning("⚠️ لا توجد أخبار متاحة حالياً")
        return
    
    for item in news:
        date_str = item.get('date', '')[:10] if item.get('date') else ''
        summary = item.get('summary', '')
        # تنظيف HTML من summary
        import re
        summary = re.sub(r'<[^>]+>', '', summary)[:300]
        
        st.markdown(f"""
        <div class="news-card">
            <div class="news-title">{item['title']}</div>
            <div class="news-summary">{summary}...</div>
            <div class="news-date">📅 {date_str}</div>
        </div>
        """, unsafe_allow_html=True)
        
        if item.get('link') and item['link'] != '#':
            st.markdown(f"[🔗 اقرأ المزيد]({item['link']})")
        st.markdown("")


with tab2:
    st.markdown("## 🏛️ الاحتياطي الفيدرالي")
    st.markdown("<p style='color:#B0B8D4;'>آخر تصريحات وقرارات الفيدرالي الأمريكي</p>", unsafe_allow_html=True)
    st.markdown("<hr>", unsafe_allow_html=True)
    render_news_tab("fed")

with tab3:
    st.markdown("## 🥇 مجلس الذهب العالمي")
    st.markdown("<p style='color:#B0B8D4;'>أحدث تقارير وإحصائيات مجلس الذهب العالمي</p>", unsafe_allow_html=True)
    st.markdown("<hr>", unsafe_allow_html=True)
    render_news_tab("gold")

with tab4:
    st.markdown("## 📊 آراء المحللين الاقتصاديين")
    st.markdown("<p style='color:#B0B8D4;'>توقعات وآراء كبار المحللين والبنوك الاستثمارية</p>", unsafe_allow_html=True)
    st.markdown("<hr>", unsafe_allow_html=True)
    render_news_tab("analysts")

with tab5:
    st.markdown("## 📈 آخر أخبار الأسواق")
    st.markdown("<p style='color:#B0B8D4;'>تطورات الأسهم والسندات والنفط والعملات</p>", unsafe_allow_html=True)
    st.markdown("<hr>", unsafe_allow_html=True)
    render_news_tab("markets")


# ═══════════════════════════════════════════════════
# الشريط الجانبي
# ═══════════════════════════════════════════════════
with st.sidebar:
    st.markdown("## 📚 مصادر البيانات")
    sources = data['sources']
    _, sources_are_stale = _format_update_age(data.get("updated_at"))
    for key, label in [('gold','🥇 الذهب'), ('vix','📊 VIX'),
                        ('dxy','💵 الدولار الواسع DTWEXBGS'),
                        ('dxy_change','📉 تغير الدولار 5 جلسات'),
                        ('nasdaq','📈 ناسداك'),
                        ('treasury','🏛️ السندات')]:
        source = str(sources.get(key, "⚠️ احتياطي — مصدر غير محدد"))
        gold_is_live = key == 'gold' and data.get('price_is_live')
        icon, status_label = _source_status(source, False if gold_is_live else sources_are_stale)
        st.markdown(f"{icon} **{label} — {status_label}:** {source}")
    
    st.markdown("---")
    st.markdown("## 📊 المؤشرات الحية")
    st.metric("VIX", f"{data['vix']:.2f}")
    st.metric("الدولار الواسع (DTWEXBGS)", f"{data['dxy_value']:.2f}")
    st.metric("عائد 10 سنوات", f"{data['treasury_yield']:.2f}%")
    st.metric("ناسداك", f"{data['nasdaq_value']:,.0f}")
    st.metric("الارتباط بالأسهم (60 جلسة)", corr_text)
    
    st.markdown("---")
    if st.button("🔄 تحديث البيانات والأخبار", use_container_width=True):
        st.cache_data.clear()
        st.rerun()
    st.caption("⏱️ البيانات: 5 دقائق | الأخبار: 30 دقيقة")


# ═══════════════════════════════════════════════════
# التذييل
# ═══════════════════════════════════════════════════
st.markdown("<hr>", unsafe_allow_html=True)
st.markdown("""
<div style="text-align:center;color:#8892B0;font-size:0.85rem;padding:1rem;">
    ⚠️ <strong>تنبيه:</strong> هذه المنصة أداة مساعدة للتفكير وليست نصيحة استثمارية.<br>
    المحتوى الإخباري مُجمّع من مصادر عامة، يُرجى التحقق من المصادر الأصلية.<br>
    GOLD-X 3.0 © 2026
</div>
""", unsafe_allow_html=True)
