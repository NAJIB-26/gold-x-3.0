"""واجهة التوقعات العامة (للزوار ومدير النظام مع عزل تفاصيل الإدارة الداخلية)."""
import re
from datetime import datetime, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from auth import is_admin_session, safe_external_url, safe_html
from data_fetcher import fetch_all_data, fetch_repo_json
from model import gold_x_model
from news_fetcher import get_news, is_live


@st.cache_data(ttl=300)
def get_historical_data(timeframe="يومي (1D)"):
    """Load and validate historical OHLC data published in chart_data.json."""
    try:
        raw_data = fetch_repo_json("chart_data.json", timeout=15)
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
    text = str(recommendation or "")
    if any(term in text for term in ("لا تشتر", "بيع قسري", "لا تشترِ")):
        return "📉 يميل النموذج إلى الانخفاض"
    if "شراء" in text:
        return "📈 يميل النموذج إلى الارتفاع"
    if "انتظار" in text or "حياد" in text:
        return "⏸️ حياد / انتظار"
    return text


def _render_news_tab(category):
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
        date_str = safe_html(item.get("date", "")[:10] if item.get("date") else "")
        raw_summary = re.sub(r"<[^>]+>", "", str(item.get("summary", "")))[:300]
        title_safe = safe_html(item.get("title", "بدون عنوان"))
        summary_safe = safe_html(raw_summary)

        st.markdown(
            f"""
            <div class="news-card">
                <div class="news-title">{title_safe}</div>
                <div class="news-summary">{summary_safe}...</div>
                <div class="news-date">📅 {date_str}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        safe_link = safe_external_url(item.get("link"))
        if safe_link:
            st.markdown(f"[🔗 اقرأ المزيد]({safe_link})")
        st.markdown("")


def render_dashboard():
    st.markdown(
        """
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
                text-align: center; color: #B0B8D4;
                font-size: 1.1rem; margin-bottom: 2rem;
            }
            .metric-card {
                background: linear-gradient(135deg, #151A3A 0%, #1E2545 100%);
                border: 1px solid #2A3463; border-radius: 16px;
                padding: 1.5rem; text-align: center;
                box-shadow: 0 4px 20px rgba(0,0,0,0.3);
                transition: transform 0.3s ease;
            }
            .metric-card:hover { transform: translateY(-4px); border-color: #FFD700; }
            .metric-label { color: #8892B0; font-size: 0.9rem; font-weight: 600; margin-bottom: 0.5rem; }
            .metric-value { color: #FFFFFF; font-size: 2rem; font-weight: 900; }
            .metric-delta-pos { color: #00E676; font-size: 1rem; font-weight: 700; }
            .metric-delta-neg { color: #FF5252; font-size: 1rem; font-weight: 700; }
            .metric-meta { color: #AAB3CE; font-size: 0.78rem; line-height: 1.5; margin-top: 0.2rem; }
            .recommendation-card {
                background: linear-gradient(135deg, #1a1f3a 0%, #0f1429 100%);
                border-right: 6px solid #FFD700; border-radius: 12px;
                padding: 1.5rem 2rem; margin: 1rem 0;
                font-size: 1.3rem; font-weight: 700; color: #FFFFFF;
            }
            .regime-normal { background: linear-gradient(90deg, #00C853 0%, #00E676 100%);
                padding: 0.8rem 1.5rem; border-radius: 50px; color: #000; font-weight: 900; display: inline-block; }
            .regime-stress { background: linear-gradient(90deg, #FF9800 0%, #FFC107 100%);
                padding: 0.8rem 1.5rem; border-radius: 50px; color: #000; font-weight: 900; display: inline-block; }
            .regime-crisis { background: linear-gradient(90deg, #D32F2F 0%, #FF5252 100%);
                padding: 0.8rem 1.5rem; border-radius: 50px; color: #FFF; font-weight: 900; display: inline-block; }
            .news-card {
                background: linear-gradient(135deg, #151A3A 0%, #1E2545 100%);
                border-radius: 12px; padding: 1.2rem 1.5rem; margin: 1rem 0;
                border-right: 4px solid #FFD700; box-shadow: 0 2px 10px rgba(0,0,0,0.2);
            }
            .news-title { font-weight: 700; font-size: 1.1rem; color: #FFD700; margin-bottom: 0.5rem; }
            .news-summary { color: #B0B8D4; font-size: 0.95rem; line-height: 1.6; }
            .news-date { color: #6B7BA8; font-size: 0.8rem; margin-top: 0.5rem; }
            .explainer-box {
                background: rgba(30, 37, 69, 0.6); border-right: 4px solid #2196F3;
                border-radius: 8px; padding: 1rem 1.5rem; margin: 0.5rem 0;
                color: #B0B8D4; line-height: 1.7;
            }
            .explainer-box strong { color: #FFD700; }
            hr {
                border: none; height: 2px;
                background: linear-gradient(90deg, transparent, #FFD700, transparent);
                margin: 2rem 0;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.markdown('<h1 class="main-title">🥇 GOLD-X 3.0</h1>', unsafe_allow_html=True)
    st.markdown(
        '<p class="subtitle">منصة متكاملة لتوقع أسعار الذهب | نموذج + أخبار + تحليل</p>',
        unsafe_allow_html=True,
    )

    with st.spinner("⏳ جاري جلب البيانات والأخبار..."):
        try:
            data = fetch_all_data()
        except Exception:
            st.error("❌ تعذر تحديث البيانات حالياً. يرجى المحاولة بعد قليل.")
            st.stop()

    df_daily = get_historical_data("يومي (1D)")
    chart_closes = df_daily["Close"].tolist() if df_daily is not None and not df_daily.empty else None
    result = gold_x_model(data, chart_closes=chart_closes)
    is_admin = is_admin_session(st.session_state)

    last_update_text, data_is_stale = _format_update_age(data.get("updated_at"))
    if data.get("price_is_live"):
        _price_age_text, _ = _format_update_age(data.get("price_updated_at"))
        price_meta = f"🟢 سعر مباشر — {_price_age_text}"
    else:
        price_meta = f"{'🟡' if data_is_stale else '🟢'} سعر اللقطة — {last_update_text}"

    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "📊 النموذج والتوقع",
        "🏛️ الفيدرالي",
        "🥇 مجلس الذهب العالمي",
        "📊 المحللون",
        "📈 أخبار الأسواق",
    ])

    with tab1:
        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-label">💰 السعر الحالي</div>
                    <div class="metric-value">${data['current_price']:,.0f}</div>
                    <div class="{'metric-delta-pos' if data['price_change'] >= 0 else 'metric-delta-neg'}">
                        {data['price_change']*100:+.2f}%
                    </div>
                    <div class="metric-meta">{safe_html(price_meta)}</div>
                </div>""",
                unsafe_allow_html=True,
            )

        with col2:
            dc = "metric-delta-pos" if result["change_pct"] >= 0 else "metric-delta-neg"
            low_p = result.get("predicted_low", result["predicted_price"])
            high_p = result.get("predicted_high", result["predicted_price"])
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-label">🎯 السعر المتوقع (والنطاق المرجح)</div>
                    <div class="metric-value">${result['predicted_price']:,.0f}</div>
                    <div class="{dc}">{result['change_pct']:+.2f}%</div>
                    <div class="metric-meta">النطاق المتوقع: ${low_p:,.0f} – ${high_p:,.0f}</div>
                    <div class="metric-meta">خلال 5 جلسات | آخر تحديث: {safe_html(last_update_text)}</div>
                </div>""",
                unsafe_allow_html=True,
            )

        with col3:
            conf = result["confidence"]
            color = "#00E676" if conf > 6 else "#FFC107" if conf > 3 else "#FF5252"
            agree_pct = int(round(result.get("agreement", 0.5) * 100))
            st.markdown(
                f"""
                <div class="metric-card">
                    <div class="metric-label">💪 قوة الإشارة (Signal Strength)</div>
                    <div class="metric-value" style="color:{color}">{conf:.1f}/10</div>
                    <div class="metric-meta">توافق الطبقات: {agree_pct}% | التوتر: {int(round(result.get('stress_score', 0) * 100))}%</div>
                </div>""",
                unsafe_allow_html=True,
            )

        st.caption(
            f"🔌 يعتمد التوقع حالياً على {result['live_inputs_count']} من "
            f"{result['model_inputs_count']} مدخلاً نشطاً (تشمل طبقة التحليل الفني عند توفر الشارت)؛ "
            "بقية المدخلات غير المتوفرة مضبوطة على قيم محايدة لا تحرّك التوقع."
        )

        # تنبيهات الإدارة وتفاصيل الحقول المعدلة تظهر فقط لمدير النظام المسجّل.
        if is_admin:
            active_manual = data.get("active_overrides") or []
            health_report = data.get("health_report") if isinstance(data.get("health_report"), dict) else {}
            if active_manual:
                st.info(f"🛠️ مفعّل حالياً {len(active_manual)} إدخال(ات) يدوية: {', '.join(active_manual)}")
            if health_report.get("status") == "CRITICAL":
                st.warning(f"{health_report.get('message')} — راجع صفحة «إدارة البيانات».")

        st.markdown("<hr>", unsafe_allow_html=True)

        col_left, col_right = st.columns([1, 2])
        with col_left:
            regime_map = {
                "normal": ("regime-normal", "🟢 NORMAL", "السوق طبيعي"),
                "stress": ("regime-stress", "🟠 STRESS", "توتر - حذر"),
                "crisis": ("regime-crisis", "🔴 CRISIS", "أزمة - بيع قسري"),
            }
            css, label, desc = regime_map[result["regime"]]
            st.markdown(
                f"""
                <div style="text-align:center;padding:1rem 0;">
                    <div style="color:#8892B0;font-size:0.9rem;margin-bottom:0.5rem">حالة السوق</div>
                    <div class="{css}">{label}</div>
                    <div style="color:#B0B8D4;margin-top:0.5rem;font-size:0.9rem">{desc}</div>
                </div>""",
                unsafe_allow_html=True,
            )

        with col_right:
            neutral_recommendation = safe_html(_neutral_recommendation(result["recommendation"]))
            st.markdown(
                f"""
                <div style="color:#8892B0;font-size:0.9rem;margin-bottom:0.5rem">اتجاه النموذج — إشارة معلوماتية وليست توصية استثمارية</div>
                <div class="recommendation-card">{neutral_recommendation}</div>
                """,
                unsafe_allow_html=True,
            )

        st.markdown("<hr>", unsafe_allow_html=True)

        col_radar, col_warn = st.columns(2)
        with col_radar:
            st.markdown("### 📡 رادار البيع القسري ومخاطر الـ 20 جلسة")
            radar = result["radar"]
            if radar["status"] == "CRITICAL":
                st.error(f"{radar['msg']}\n\n**الدرجة: {radar['score']}/10**")
            elif radar["status"] == "WARNING":
                st.warning(f"{radar['msg']}\n\n**الدرجة: {radar['score']}/10**")
            else:
                st.success(f"{radar['msg']}\n\n**الدرجة: {radar['score']}/10**")

            tr = result.get("tail_risk_20d") or {}
            if tr.get("ok") and tr.get("gate_passed"):
                tr_prob = tr.get("probability", 0.0)
                tr_lvl = tr.get("level", "عادي")
                if tr_lvl == "مرتفع":
                    st.warning(f"📉 **خطر هبوط ≥5% (20 جلسة):** {tr_lvl} ({tr_prob:.1%} | AUC {tr.get('auc', 0):.2f})")
                else:
                    st.info(f"🛡️ **خطر هبوط ≥5% (20 جلسة):** {tr_lvl} ({tr_prob:.1%} | AUC {tr.get('auc', 0):.2f})")

        with col_warn:
            st.markdown("### ⚠️ الإنذارات المبكرة")
            if result["warnings"]:
                for w in result["warnings"]:
                    st.warning(w)
            else:
                st.success("✅ لا توجد إنذارات حالياً")

        stag_title = (
            "📊 مؤشر إضافي: الركود التضخمي"
            if result.get("stagflation_is_live")
            else "📊 مؤشر إضافي: الركود التضخمي (تقدير جزئي)"
        )
        with st.expander(stag_title):
            st.metric("القيمة الحالية", f"{result['stagflation_probability']}%")
            if result.get("stagflation_is_live"):
                st.caption("يعتمد على بيانات FRED الحية المتوفرة (DFII10، DCOILWTICO، PCEPILFE، GDPC1، UNRATE).")
            else:
                st.caption("هذا مؤشر تقديري يعتمد جزئياً على مدخلات افتراضية، وليس احتمالاً إحصائياً مباشراً.")

        st.markdown("<hr>", unsafe_allow_html=True)
        st.markdown("### 📉 التحليل الفني وحركة السعر (الشارت)")

        tech = result.get("technical", {})
        if tech.get("available"):
            tcol1, tcol2, tcol3, tcol4 = st.columns(4)
            rsi_val = tech.get("rsi_14")
            tcol1.metric("RSI (14)", f"{rsi_val:.1f}" if rsi_val is not None else "—")
            ma50_val = tech.get("ma50")
            tcol2.metric("متوسط 50 يوماً", f"${ma50_val:,.0f}" if ma50_val is not None else "—")
            ma200_val = tech.get("ma200")
            tcol3.metric("متوسط 200 يوم", f"${ma200_val:,.0f}" if ma200_val is not None else "—")
            brake_mult = result["breakdown"].get("brake_multiplier", 1.0)
            tech_delta_pct = result["breakdown"].get("technical", 0.0) * 100.0
            brake_label = "نشط" if brake_mult < 1.0 else "محايد"
            tcol4.metric("فلتر التحليل الفني", f"{tech_delta_pct:+.2f}%", delta=f"المكابح: {brake_label}")

        timeframe = st.radio(
            "اختر الإطار الزمني:",
            ("يومي (1D)", "أسبوعي (1W)", "شهري (1M)"),
            horizontal=True,
            label_visibility="collapsed",
        )

        with st.spinner("جاري تحميل الشارت..."):
            df_chart = df_daily if timeframe == "يومي (1D)" else get_historical_data(timeframe)

        if df_chart is not None and not df_chart.empty:
            df_chart = df_chart.copy()
            df_chart["MA50"] = df_chart["Close"].rolling(window=50, min_periods=50).mean()
            df_chart["MA200"] = df_chart["Close"].rolling(window=200, min_periods=200).mean()

            fig_chart = go.Figure()
            fig_chart.add_trace(
                go.Candlestick(
                    x=df_chart.index,
                    open=df_chart["Open"],
                    high=df_chart["High"],
                    low=df_chart["Low"],
                    close=df_chart["Close"],
                    name="الذهب",
                    increasing_line_color="#00E676",
                    decreasing_line_color="#FF5252",
                )
            )
            if len(df_chart) >= 50:
                fig_chart.add_trace(
                    go.Scatter(
                        x=df_chart.index,
                        y=df_chart["MA50"],
                        line=dict(color="#FFC107", width=1.5),
                        name="متوسط 50",
                    )
                )
            if len(df_chart) >= 200:
                fig_chart.add_trace(
                    go.Scatter(
                        x=df_chart.index,
                        y=df_chart["MA200"],
                        line=dict(color="#2196F3", width=1.5),
                        name="متوسط 200",
                    )
                )

            forecast_date = df_chart.index[-1] + pd.offsets.BDay(5)
            fig_chart.add_trace(
                go.Scatter(
                    x=[forecast_date],
                    y=[result["predicted_price"]],
                    mode="markers",
                    marker=dict(symbol="star", size=18, color="#FFD700", line=dict(color="#FFFFFF", width=1)),
                    name="توقع النموذج (5 جلسات)",
                    hovertemplate="توقع النموذج بعد 5 جلسات<br>%{x|%Y-%m-%d}<br>$%{y:,.2f}<extra></extra>",
                )
            )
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
            st.warning("⚠️ تعذر جلب بيانات الشارت حالياً.")

        st.markdown("<hr>", unsafe_allow_html=True)
        st.markdown("## 📚 دليل المؤشرات (ماذا تعني؟)")
        st.markdown("<p style='color:#B0B8D4;'>اضغط على أي مؤشر لقراءة شرحه</p>", unsafe_allow_html=True)

        with st.expander("🏛️ عائد السندات (10 سنوات) — القيمة الحالية: " + f"{data['treasury_yield']:.2f}%"):
            st.markdown(
                f"""
                <div class="explainer-box">
                <strong>ما هو؟</strong> هو العائد الذي تدفعه الحكومة الأمريكية لحاملي سنداتها لأجل 10 سنوات.<br><br>
                <strong>لماذا يهم الذهب؟</strong> الذهب لا يدر عائداً. عندما يرتفع عائد السندات، يصبح الاستثمار في السندات أكثر جاذبية، فيبيع المستثمرون الذهب لشراء السندات.<br><br>
                <strong>العلاقة:</strong> عكسية. كلما ارتفع العائد، انخفض الذهب (عادةً).<br><br>
                <strong>القيمة الحالية ({data['treasury_yield']:.2f}%):</strong>
                {'⚠️ أعلى من 5% — منطقة ضغط شديد على الذهب' if data['treasury_yield'] > 5.0 else
                 '✅ أقل من 5% — ضغط معتدل' if data['treasury_yield'] > 4.0 else
                 '🟢 منخفض — داعم للذهب'}
                </div>
                """,
                unsafe_allow_html=True,
            )

        dxy_change = data.get("dxy_change", 0.0)
        dxy_sources = data.get("sources") if isinstance(data.get("sources"), dict) else {}
        dxy_change_source = str(dxy_sources.get("dxy_change", "احتياطي"))
        if "احتياطي" in dxy_change_source:
            dxy_change_status = "⚠️ تغير 5 جلسات غير محسوب من FRED؛ لا يمكن استنتاج اتجاهه."
        elif dxy_change > 0:
            dxy_change_status = "⚠️ مؤشر الدولار الواسع يقوى — ضغط محتمل على الذهب."
        elif dxy_change < 0:
            dxy_change_status = "🟢 مؤشر الدولار الواسع يضعف — دعم محتمل للذهب."
        else:
            dxy_change_status = "لا يوجد تغير مسجل خلال 5 جلسات."

        with st.expander("💵 مؤشر الدولار الأمريكي الواسع (DTWEXBGS) — القيمة الحالية: " + f"{data['dxy_value']:.2f}"):
            st.markdown(
                f"""
                <div class="explainer-box">
                <strong>ما هو؟</strong> سلسلة DTWEXBGS من الاحتياطي الفيدرالي، وتقيس القيمة الاسمية للدولار مقابل سلة واسعة مرجحة تجارياً.<br><br>
                <strong>العلاقة:</strong> عكسية. ارتفاع الدولار = ضغط على الذهب.<br><br>
                <strong>التغير في 5 جلسات:</strong> {dxy_change*100:+.2f}% ({safe_html(dxy_change_source)})<br>
                {safe_html(dxy_change_status)}
                </div>
                """,
                unsafe_allow_html=True,
            )

        with st.expander("📊 مؤشر الخوف (VIX) — القيمة الحالية: " + f"{data['vix']:.2f}"):
            st.markdown(
                f"""
                <div class="explainer-box">
                <strong>ما هو؟</strong> مؤشر يقيس تقلبات السوق المتوقعة. كلما ارتفع، زاد الخوف في الأسواق.<br><br>
                <strong>القيمة الحالية ({data['vix']:.2f}):</strong>
                {'🔴 ذعر — خطر بيع قسري' if data['vix'] > 35 else
                 '🟠 توتر — حذر' if data['vix'] > 25 else
                 '🟢 طبيعي'}
                </div>
                """,
                unsafe_allow_html=True,
            )

        corr_is_live = bool(data.get("corr_is_live"))
        corr_text = f"{data['gold_equity_corr']:.2f}" if corr_is_live else "غير محسوب"
        if not corr_is_live:
            corr_status = "⏸️ لم يُحسب بعد من بيانات حية؛ يُستخدم قيمة محايدة لا تؤثر في التوقع."
        elif data["gold_equity_corr"] > 0.5:
            corr_status = "🔴 مرتفع جداً — الذهب رهينة للأسهم"
        elif data["gold_equity_corr"] > 0.3:
            corr_status = "🟠 مرتفع — حذر"
        else:
            corr_status = "🟢 منخفض — الذهب ملاذ آمن حقيقي"

        with st.expander("🔗 ارتباط الذهب بالأسهم — القيمة الحالية: " + corr_text):
            st.markdown(
                f"""
                <div class="explainer-box">
                <strong>ما هو؟</strong> يقيس كيف يتحرك الذهب مع أسهم التكنولوجيا (ناسداك). يتراوح بين -1 و +1.<br><br>
                <strong>القيمة الحالية ({safe_html(corr_text)}):</strong>
                {safe_html(corr_status)}
                </div>
                """,
                unsafe_allow_html=True,
            )

        with st.expander("📡 رادار البيع القسري — الدرجة الحالية: " + f"{result['radar']['score']}/10"):
            st.markdown(
                f"""
                <div class="explainer-box">
                <strong>ما هو؟</strong> مؤشر يخبرك إذا كان الهبوط الحالي بسبب بيع قسري أو قرار استثماري اختياري.<br><br>
                <strong>الدرجة الحالية ({result['radar']['score']}/10):</strong>
                {'🔴 حرج — لا تشترِ' if result['radar']['score'] >= 7 else
                 '🟠 تحذير — راقب' if result['radar']['score'] >= 4 else
                 '🟢 آمن'}
                </div>
                """,
                unsafe_allow_html=True,
            )

        with st.expander("💪 قوة الإشارة (Signal Strength) — القيمة الحالية: " + f"{result['confidence']:.1f}/10"):
            st.markdown(
                f"""
                <div class="explainer-box">
                <strong>ما هي؟</strong> مقياس داخلي من 10 لحجم الإشارة التي ينتجها النموذج، ينخفض تلقائياً في حالات التوتر والأزمة وعند نقص البيانات الحية.<br><br>
                <strong>القيمة الحالية ({result['confidence']:.1f}/10):</strong>
                {'🟢 مرتفعة' if result['confidence'] > 6 else
                 '🟡 متوسطة' if result['confidence'] > 3 else
                 '🔴 منخفضة'}
                </div>
                """,
                unsafe_allow_html=True,
            )

    with tab2:
        st.markdown("## 🏛️ الاحتياطي الفيدرالي")
        st.markdown("<p style='color:#B0B8D4;'>آخر تصريحات وقرارات الفيدرالي الأمريكي</p>", unsafe_allow_html=True)
        st.markdown("<hr>", unsafe_allow_html=True)
        _render_news_tab("fed")

    with tab3:
        st.markdown("## 🥇 مجلس الذهب العالمي")
        st.markdown("<p style='color:#B0B8D4;'>أحدث تقارير وإحصائيات مجلس الذهب العالمي</p>", unsafe_allow_html=True)
        st.markdown("<hr>", unsafe_allow_html=True)
        _render_news_tab("gold")

    with tab4:
        st.markdown("## 📊 آراء المحللين الاقتصاديين")
        st.markdown("<p style='color:#B0B8D4;'>توقعات وآراء كبار المحللين والبنوك الاستثمارية</p>", unsafe_allow_html=True)
        st.markdown("<hr>", unsafe_allow_html=True)
        _render_news_tab("analysts")

    with tab5:
        st.markdown("## 📈 آخر أخبار الأسواق")
        st.markdown("<p style='color:#B0B8D4;'>تطورات الأسهم والسندات والنفط والعملات</p>", unsafe_allow_html=True)
        st.markdown("<hr>", unsafe_allow_html=True)
        _render_news_tab("markets")

    with st.sidebar:
        st.markdown("## 📚 حالة البيانات")
        sources = data.get("sources") if isinstance(data.get("sources"), dict) else {}
        _, sources_are_stale = _format_update_age(data.get("updated_at"))
        for key, label in [
            ("gold", "🥇 الذهب"),
            ("vix", "📊 VIX"),
            ("dxy", "💵 الدولار الواسع"),
            ("dxy_change", "📉 تغير الدولار 5 جلسات"),
            ("nasdaq", "📈 ناسداك"),
            ("treasury", "🏛️ السندات"),
        ]:
            source = str(sources.get(key, "⚠️ احتياطي"))
            gold_is_live = key == "gold" and data.get("price_is_live")
            icon, status_label = _source_status(source, False if gold_is_live else sources_are_stale)
            if is_admin:
                st.markdown(f"{icon} **{label} — {status_label}:** {source}")
            else:
                st.markdown(f"{icon} **{label}:** {status_label}")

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

    st.markdown("<hr>", unsafe_allow_html=True)
    st.markdown(
        """
        <div style="text-align:center;color:#8892B0;font-size:0.85rem;padding:1rem;">
            ⚠️ <strong>تنبيه:</strong> هذه المنصة أداة مساعدة للتفكير وليست نصيحة استثمارية.<br>
            المحتوى الإخباري مُجمّع من مصادر عامة، يُرجى التحقق من المصادر الأصلية.<br>
            GOLD-X 3.0 © 2026
        </div>
        """,
        unsafe_allow_html=True,
    )
