"""وحدة المصادقة، الصلاحيات (RBAC)، والحماية من الهجمات الشائعة في GOLD-X 3.0."""
import hashlib
import hmac
import html
import os
import secrets
import time
from urllib.parse import urlparse

MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_SECONDS = 300
ADMIN_SESSION_TTL_SECONDS = 7200
PBKDF2_ITERATIONS = 260_000

# مخزن محاولات الدخول الفاشلة على مستوى العملية لتقييد التخمين حتى عند إعادة تحميل الجلسة.
_FAILED_LOGINS = {"count": 0, "locked_until": 0.0}


def safe_html(value):
    """تهريب أي نص ديناميكي قبل إدراجه داخل HTML لمنع XSS."""
    return html.escape(str(value or ""), quote=True)


def safe_external_url(url):
    """السماح فقط بروابط http/https الصالحة ومنع javascript: أو data:."""
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned or cleaned == "#":
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return cleaned


def hash_password(password, salt=None):
    """توليد بصمة كلمة مرور آمنة بصيغة pbkdf2_sha256$<salt>$<hex>."""
    if not password:
        raise ValueError("Password must not be empty")
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(entered_password, stored_secret):
    """التحقق من كلمة المرور بزمن ثابت سواء أكانت بصمة PBKDF2 أو نصاً مباشراً."""
    if not entered_password or not stored_secret:
        return False
    stored = str(stored_secret).strip()
    if stored.startswith("pbkdf2_sha256$"):
        parts = stored.split("$")
        if len(parts) != 3:
            return False
        _, salt, expected_hex = parts
        candidate = hash_password(entered_password, salt=salt).split("$")[2]
        return hmac.compare_digest(candidate, expected_hex)
    return hmac.compare_digest(str(entered_password), stored)


def get_secret(name):
    """قراءة سر من متغيرات البيئة أو st.secrets دون كشفه أو رفع استثناء."""
    env_val = os.environ.get(name, "").strip()
    if env_val:
        return env_val
    try:
        import streamlit as st

        val = st.secrets.get(name, "")
        return str(val or "").strip()
    except Exception:
        return ""


def get_configured_admin_secret():
    """تُفضَّل بصمة ADMIN_PASSWORD_HASH على كلمة المرور النصية ADMIN_PASSWORD."""
    return get_secret("ADMIN_PASSWORD_HASH") or get_secret("ADMIN_PASSWORD")


def is_admin_configured():
    """Fail-closed: يجب ضبط كلمة مرور/بصمة صالحة قبل السماح بدخول الإدارة."""
    return bool(get_configured_admin_secret())


def check_rate_limit(state, now=None):
    """فحص حالة الحظر المؤقت؛ يعيد (مسموح, ثواني_الحظر_المتبقية)."""
    current = time.time() if now is None else float(now)
    session_locked = float(state.get("admin_locked_until", 0.0) or 0.0)
    global_locked = float(_FAILED_LOGINS.get("locked_until", 0.0) or 0.0)
    locked_until = max(session_locked, global_locked)
    if current < locked_until:
        return False, int(locked_until - current) + 1
    return True, 0


def attempt_admin_login(entered_password, state, now=None):
    """محاولة تسجيل دخول المدير مع الحماية من التخمين (Brute-Force) وFail-Closed."""
    current = time.time() if now is None else float(now)
    secret_val = get_configured_admin_secret()
    if not secret_val:
        return False, "تم تعطيل دخول الإدارة لعدم ضبط `ADMIN_PASSWORD_HASH` أو `ADMIN_PASSWORD` في الأسرار (Fail-Closed)."

    allowed, remaining = check_rate_limit(state, now=current)
    if not allowed:
        return False, f"تم قفل المحاولات مؤقتاً بعد تكرار الخطأ. انتظر {remaining} ثانية."

    if verify_password(entered_password, secret_val):
        state["role"] = "Admin"
        state["admin_authenticated"] = True
        state["admin_login_at"] = current
        state["admin_failed_attempts"] = 0
        state["admin_locked_until"] = 0.0
        _FAILED_LOGINS["count"] = 0
        _FAILED_LOGINS["locked_until"] = 0.0
        return True, "تم تسجيل الدخول بصلاحية مدير النظام."

    session_fails = int(state.get("admin_failed_attempts", 0) or 0) + 1
    state["admin_failed_attempts"] = session_fails
    _FAILED_LOGINS["count"] += 1

    if session_fails >= MAX_LOGIN_ATTEMPTS or _FAILED_LOGINS["count"] >= MAX_LOGIN_ATTEMPTS:
        lock_until = current + LOCKOUT_SECONDS
        state["admin_locked_until"] = lock_until
        _FAILED_LOGINS["locked_until"] = lock_until
        return False, f"تجاوزت الحد المسموح ({MAX_LOGIN_ATTEMPTS} محاولات). تم القفل لمدة {LOCKOUT_SECONDS // 60} دقائق."

    remaining_tries = MAX_LOGIN_ATTEMPTS - max(session_fails, _FAILED_LOGINS["count"])
    return False, f"كلمة المرور غير صحيحة. المحاولات المتبقية: {max(1, remaining_tries)}."


def is_admin_session(state, now=None):
    """التحقق من صلاحية الجلسة النشطة وعدم انتهاء مهلتها."""
    if not is_admin_configured():
        return False
    if state.get("role") != "Admin" or not state.get("admin_authenticated"):
        return False
    current = time.time() if now is None else float(now)
    login_at = float(state.get("admin_login_at", 0.0) or 0.0)
    if login_at <= 0 or (current - login_at) > ADMIN_SESSION_TTL_SECONDS:
        logout_admin(state)
        return False
    return True


def logout_admin(state):
    """إنهاء جلسة مدير النظام وإرجاع الصلاحية إلى زائر عام."""
    state["role"] = "Guest"
    state["admin_authenticated"] = False
    state.pop("admin_login_at", None)
    state.pop("admin_session_overrides", None)


def require_admin():
    """حارس دفاعي داخل الصفحات المقيدة: يوقف التنفيذ فوراً إذا لم يكن المستخدم مديراً."""
    import streamlit as st

    if not is_admin_session(st.session_state):
        st.error("⛔ غير مصرح لك بالوصول إلى هذه الصفحة. هذه المساحة مخصصة لمدير النظام فقط.")
        st.stop()


def reset_rate_limit_for_tests():
    """إعادة ضبط عداد المحاولات الفاشلة داخل اختبارات الوحدة فقط."""
    _FAILED_LOGINS["count"] = 0
    _FAILED_LOGINS["locked_until"] = 0.0
