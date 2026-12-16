"""صفحة تسجيل دخول مدير النظام (محمية بتقييد المحاولات وسياسة Fail-Closed)."""
import streamlit as st

from auth import (
    attempt_admin_login,
    is_admin_configured,
    is_admin_session,
    logout_admin,
)


def render_admin_login():
    st.title("🔐 دخول مدير النظام")
    st.caption("هذه البوابة مخصصة لمدير النظام فقط لإدارة تنبيهات البيانات والتعديلات اليدوية.")

    if is_admin_session(st.session_state):
        st.success("✅ أنت مسجل الدخول حالياً بصلاحية **مدير النظام (Admin)**.")
        st.info("يمكنك الانتقال إلى صفحة **«إدارة البيانات»** من القائمة الجانبية.")
        if st.button("🚪 تسجيل الخروج", type="primary"):
            logout_admin(st.session_state)
            st.rerun()
        return

    if not is_admin_configured():
        st.error(
            "⛔ **دخول الإدارة معطّل لأسباب أمنية (Fail-Closed):**\n\n"
            "لم يتم ضبط `ADMIN_PASSWORD_HASH` أو `ADMIN_PASSWORD` في أسرار التطبيق (`Streamlit Secrets` أو متغيرات البيئة)."
        )
        return

    with st.form("admin_login_form"):
        entered = st.text_input("كلمة مرور مدير النظام", type="password")
        submitted = st.form_submit_button("دخول", type="primary")

    if submitted:
        ok, msg = attempt_admin_login(entered, st.session_state)
        if ok:
            st.success(msg)
            st.rerun()
        else:
            st.error(f"❌ {msg}")
