"""
GOLD-X 3.0 — نقطة الدخول الرئيسية وإدارة الصلاحيات (RBAC Router)
يفصل بين الواجهة العامة لمتصفحي الموقع ولوحة التحكم المحمية لمدير النظام.
"""
import streamlit as st

from auth import is_admin_session, logout_admin
from views.admin_login import render_admin_login
from views.admin_panel import render_admin_panel
from views.dashboard import render_dashboard
from views.gold_calculator import render_calculator
from views.risk_radar import render_risk_radar

st.set_page_config(
    page_title="GOLD-X 3.0 | منصة توقع الذهب",
    page_icon="🥇",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
        html, body, [class*="css"] { direction: rtl; }
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0A0E27 0%, #151A3A 100%);
        }
        @media (max-width: 768px) {
            section[data-testid="stSidebar"] {
                width: 100vw !important;
                min-width: 100vw !important;
                left: 0 !important;
                right: 0 !important;
                z-index: 999999 !important;
            }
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
    """,
    unsafe_allow_html=True,
)

is_admin = is_admin_session(st.session_state)

# صفحات متاحة للعامة (متصفحي الموقع)
public_pages = [
    st.Page(render_dashboard, title="التوقعات والتحليل", icon="🥇", default=True, url_path="dashboard"),
    st.Page(render_risk_radar, title="رادار المخاطر (20 جلسة)", icon="📡", url_path="risk-radar"),
    st.Page(render_calculator, title="حاسبة الذهب", icon="⚖️", url_path="calculator"),
]

# بوابة الدخول تظهر في قسم الإدارة؛ ولوحة التحكم لا تُسجَّل أصلاً إلا بعد المصادقة.
admin_pages = []
if is_admin:
    admin_pages.append(
        st.Page(render_admin_panel, title="إدارة البيانات الناقصة", icon="🛠️", url_path="admin-panel")
    )
    admin_pages.append(
        st.Page(render_admin_login, title="جلسة الإدارة", icon="🔐", url_path="admin-session")
    )
else:
    admin_pages.append(
        st.Page(render_admin_login, title="دخول الإدارة", icon="🔐", url_path="admin-login")
    )

navigation_tree = {
    "المنصة العامة": public_pages,
    "الإدارة": admin_pages,
}

with st.sidebar:
    if is_admin:
        st.success("🛡️ الصلاحية: مدير النظام")
        if st.button("🚪 خروج الإدارة", use_container_width=True, key="router_logout"):
            logout_admin(st.session_state)
            st.rerun()
    else:
        st.caption("👤 التصفح بصلاحية الزائر العام")
    st.markdown("---")

current_page = st.navigation(navigation_tree)
current_page.run()
