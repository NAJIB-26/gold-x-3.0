"""لوحة تحكم مدير النظام (محمية بـ require_admin داخل الصفحة وst.navigation في app.py)."""
import json
from datetime import datetime, timezone

import streamlit as st

from admin_overrides import (
    FIELD_SPECS,
    apply_overrides,
    build_overrides_payload,
    get_or_infer_health_report,
    save_overrides_to_github,
)
from auth import get_secret, hash_password, logout_admin, require_admin
from data_fetcher import (
    _fetch_manual_overrides,
    fetch_all_data,
    fetch_auto_snapshot,
)
from model import gold_x_model, prepare_model_inputs


def render_admin_panel():
    # حارس دفاعي مزدوج: يمنع التنفيذ تماماً لأي جلسة غير مصرح لها.
    require_admin()

    st.title("🛠️ لوحة تحكم مدير النظام — تنبيهات البيانات والإدخال اليدوي")
    top_l, top_r = st.columns([4, 1])
    with top_l:
        st.caption("راقب المؤشرات الناقصة أو المتعطلة، وأدخل القيم الحقيقية يدوياً للحصول على تنبؤ واقعي.")
    with top_r:
        if st.button("🚪 تسجيل الخروج", use_container_width=True):
            logout_admin(st.session_state)
            st.rerun()

    auto_data = fetch_auto_snapshot()
    current_data = fetch_all_data()
    repo_overrides = _fetch_manual_overrides()
    session_overrides = st.session_state.get("admin_session_overrides") or {}
    combined_entries = {}
    if isinstance(repo_overrides.get("overrides"), dict):
        combined_entries.update(repo_overrides["overrides"])
    if isinstance(session_overrides.get("overrides"), dict):
        combined_entries.update(session_overrides["overrides"])

    # 1. صندوق تنبيهات البيانات الناقصة
    st.markdown("## 📬 صندوق تنبيهات البيانات الناقصة")
    health = get_or_infer_health_report(current_data)

    status = health.get("status", "WARNING")
    if status == "CRITICAL":
        st.error(health.get("message", "تعذر جلب بعض المصادر الحية."))
    elif status == "WARNING":
        st.warning(health.get("message", "توجد مؤشرات تحتاج متابعة أو إدخالاً يدوياً."))
    else:
        st.success(health.get("message", "جميع المؤشرات محدثة."))

    failed_sources = health.get("failed_live_sources", [])
    expired_list = health.get("expired_overrides", [])
    manual_needed = health.get("manual_needed", [])

    col_a, col_b, col_c = st.columns(3)
    col_a.metric("🔴 مصادر حية متعطلة", len(failed_sources))
    col_b.metric("🟡 تعديلات يدوية منتهية", len(expired_list))
    col_c.metric("🟠 حقول بدون API حي", len(manual_needed))

    if failed_sources:
        with st.expander("🔴 تفاصيل المصادر الحية التي فشل تحديثها", expanded=True):
            for item in failed_sources:
                covered = "✅ مغطى بإدخال يدوي" if item.get("covered_by_manual") else "⛔ غير مغطى"
                st.markdown(
                    f"- **{item.get('label')}** (`{item.get('field')}`) — {item.get('layer')} | "
                    f"`{item.get('reason')}` | {covered}"
                )

    if expired_list:
        with st.expander("🟡 تعديلات يدوية انتهت صلاحيتها وتحتاج تجديداً", expanded=True):
            for item in expired_list:
                st.markdown(f"- **{item.get('label')}** (`{item.get('field')}`)")

    if manual_needed:
        with st.expander("🟠 مؤشرات متاحة للإدخال اليدوي (لتعزيز دقة التوقع)", expanded=False):
            for item in manual_needed:
                st.markdown(
                    f"- **{item.get('label')}** (`{item.get('field')}`) — *{item.get('layer')}*: "
                    f"{item.get('hint', '')}"
                )

    st.divider()

    # 2. حقول الإدخال اليدوي والمعاينة الفورية
    st.markdown("## ✏️ الإدخال اليدوي وتعديل المؤشرات")
    st.caption("فعّل فقط المؤشرات التي تريد تعديلها يدوياً؛ بقية المؤشرات تبقى على قراءتها الحية التلقائية.")

    layers = []
    for spec in FIELD_SPECS.values():
        if spec["layer"] not in layers:
            layers.append(spec["layer"])

    draft_entries = {}
    tabs = st.tabs(layers)
    sources_map = current_data.get("sources") if isinstance(current_data.get("sources"), dict) else {}

    for tab, layer_name in zip(tabs, layers):
        with tab:
            layer_fields = [(k, v) for k, v in FIELD_SPECS.items() if v["layer"] == layer_name]
            for field, spec in layer_fields:
                existing_entry = combined_entries.get(field) if isinstance(combined_entries.get(field), dict) else None
                is_enabled_default = existing_entry is not None
                auto_val = auto_data.get(field, spec["default"])
                try:
                    auto_val = float(auto_val)
                except (TypeError, ValueError):
                    auto_val = float(spec["default"])
                start_val = float(existing_entry["value"]) if existing_entry and "value" in existing_entry else auto_val
                start_val = max(float(spec["min"]), min(float(spec["max"]), start_val))
                start_ttl = int(existing_entry.get("ttl_hours", spec["ttl_hours"])) if existing_entry else int(spec["ttl_hours"])
                start_note = str(existing_entry.get("note", "")) if existing_entry else ""

                src_text = str(sources_map.get(field, "محايد/غير متوفر"))
                c1, c2, c3, c4 = st.columns([1.4, 1.3, 0.9, 1.4])
                with c1:
                    enabled = st.checkbox(
                        spec["label"],
                        value=is_enabled_default,
                        key=f"enable_{field}",
                        help=f"{spec['hint']}\nالمصدر الحالي: {src_text}",
                    )
                    st.caption(f"المصدر الحالي: `{src_text}`")
                with c2:
                    val = st.number_input(
                        f"القيمة ({field})",
                        min_value=float(spec["min"]),
                        max_value=float(spec["max"]),
                        value=start_val,
                        step=float(spec["step"]),
                        format="%.4f" if spec["step"] < 0.01 else "%.2f",
                        key=f"val_{field}",
                        disabled=not enabled,
                    )
                with c3:
                    ttl = st.number_input(
                        "الصلاحية (ساعة)",
                        min_value=1,
                        max_value=2160,
                        value=start_ttl,
                        step=12,
                        key=f"ttl_{field}",
                        disabled=not enabled,
                    )
                with c4:
                    note = st.text_input(
                        "ملاحظة/مرجع",
                        value=start_note,
                        key=f"note_{field}",
                        placeholder="مثال: تقرير CFTC أو WGC",
                        disabled=not enabled,
                    )

                if enabled:
                    draft_entries[field] = {
                        "value": val,
                        "ttl_hours": ttl,
                        "note": note,
                        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    }

    st.divider()
    st.markdown("## 📊 معاينة أثر التعديلات على التوقع")

    preview_payload = build_overrides_payload(draft_entries)
    preview_data = prepare_model_inputs(apply_overrides(auto_data, preview_payload))
    res_auto = gold_x_model(auto_data)
    res_preview = gold_x_model(preview_data)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric(
        "السعر المتوقع (مع التعديلات)",
        f"${res_preview['predicted_price']:,.0f}",
        delta=f"{res_preview['change_pct'] - res_auto['change_pct']:+.2f}% عن التلقائي",
    )
    m2.metric(
        "نسبة التغير المتوقعة",
        f"{res_preview['change_pct']:+.2f}%",
        delta=f"التلقائي: {res_auto['change_pct']:+.2f}%",
    )
    m3.metric("حالة السوق", res_preview["regime"].upper(), delta=f"التلقائي: {res_auto['regime'].upper()}")
    m4.metric(
        "تغطية المدخلات الحية",
        f"{res_preview['live_inputs_count']}/{res_preview['model_inputs_count']}",
        delta=f"ثقة الإشارة: {res_preview['confidence']:.1f}/10",
    )
    st.info(f"**التوصية الناتجة:** {res_preview['recommendation']}")

    btn1, btn2, btn3, btn4 = st.columns(4)
    with btn1:
        if st.button("💾 تطبيق فوري في الجلسة", use_container_width=True, type="primary"):
            st.session_state["admin_session_overrides"] = preview_payload
            st.success(f"تم تفعيل {len(preview_payload['overrides'])} تعديل(ات) في الجلسة الحالية.")

    with btn2:
        if st.button("🚀 نشر إلى GitHub للجميع", use_container_width=True):
            gh_token = get_secret("GITHUB_TOKEN")
            ok, msg = save_overrides_to_github(preview_payload, gh_token)
            if ok:
                st.session_state["admin_session_overrides"] = preview_payload
                st.cache_data.clear()
                st.success(msg)
            else:
                st.error(msg)

    with btn3:
        st.download_button(
            "📥 تنزيل manual_overrides.json",
            data=json.dumps(preview_payload, ensure_ascii=False, indent=2),
            file_name="manual_overrides.json",
            mime="application/json",
            use_container_width=True,
        )

    with btn4:
        if st.button("🗑️ مسح تعديلات الجلسة", use_container_width=True):
            st.session_state.pop("admin_session_overrides", None)
            st.info("تم مسح تعديلات الجلسة الحالية.")

    st.divider()
    with st.expander("🔑 أداة الأمان: توليد بصمة كلمة مرور مشفرة (PBKDF2) لأسرار Streamlit"):
        st.caption("استخدم البصمة الناتجة كقيمة لـ `ADMIN_PASSWORD_HASH` بدلاً من حفظ كلمة المرور كنص صريح.")
        new_pw = st.text_input("أدخل كلمة مرور جديدة لتوليد بصمتها", type="password", key="hash_gen_pw")
        if st.button("توليد البصمة"):
            if len(new_pw) < 10:
                st.warning("يُفضل أن لا تقل كلمة المرور عن 10 أحرف.")
            if new_pw:
                st.code(f'ADMIN_PASSWORD_HASH = "{hash_password(new_pw)}"', language="toml")
