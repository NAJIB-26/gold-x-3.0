"""اختبارات الأمان والصلاحيات (auth.py): Fail-Closed، PBKDF2، Brute-Force، وXSS."""
import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import auth  # noqa: E402


class SecurityAuthTests(unittest.TestCase):
    def setUp(self):
        auth.reset_rate_limit_for_tests()

    def test_fail_closed_when_no_admin_secret_configured(self):
        state = {}
        with patch.dict(os.environ, {}, clear=True):
            with patch("auth.get_secret", return_value=""):
                self.assertFalse(auth.is_admin_configured())
                ok, msg = auth.attempt_admin_login("anything", state)
                self.assertFalse(ok)
                self.assertIn("Fail-Closed", msg)
                self.assertFalse(auth.is_admin_session(state))

    def test_pbkdf2_hash_and_verify(self):
        hashed = auth.hash_password("SuperStrongPass!2026")
        self.assertTrue(hashed.startswith("pbkdf2_sha256$"))
        self.assertTrue(auth.verify_password("SuperStrongPass!2026", hashed))
        self.assertFalse(auth.verify_password("WrongPass", hashed))

    def test_rate_limit_locks_after_max_attempts(self):
        state = {}
        hashed = auth.hash_password("CorrectPassword123")
        with patch("auth.get_configured_admin_secret", return_value=hashed):
            for idx in range(auth.MAX_LOGIN_ATTEMPTS):
                ok, _ = auth.attempt_admin_login("wrong", state, now=1000.0 + idx)
                self.assertFalse(ok)

            # حتى كلمة المرور الصحيحة تُرفض أثناء فترة الحظر
            ok, msg = auth.attempt_admin_login("CorrectPassword123", state, now=1010.0)
            self.assertFalse(ok)
            self.assertIn("انتظر", msg)

            # بعد انتهاء القفل يُسمح بالدخول الصحيح
            ok, _ = auth.attempt_admin_login(
                "CorrectPassword123",
                state,
                now=1000.0 + auth.LOCKOUT_SECONDS + 10.0,
            )
            self.assertTrue(ok)
            self.assertTrue(auth.is_admin_session(state, now=1000.0 + auth.LOCKOUT_SECONDS + 15.0))

    def test_session_expires_and_logout_clears_overrides(self):
        state = {"admin_session_overrides": {"overrides": {"vix": {"value": 25.0}}}}
        hashed = auth.hash_password("AdminSecret!99")
        with patch("auth.get_configured_admin_secret", return_value=hashed):
            ok, _ = auth.attempt_admin_login("AdminSecret!99", state, now=5000.0)
            self.assertTrue(ok)
            self.assertTrue(auth.is_admin_session(state, now=5100.0))
            self.assertFalse(
                auth.is_admin_session(state, now=5000.0 + auth.ADMIN_SESSION_TTL_SECONDS + 1.0)
            )
            self.assertEqual(state.get("role"), "Guest")
            self.assertNotIn("admin_session_overrides", state)

    def test_xss_escaping_and_url_sanitization(self):
        escaped = auth.safe_html('<img src=x onerror="alert(1)">')
        self.assertNotIn("<img", escaped)
        self.assertIn("&lt;img", escaped)

        self.assertIsNone(auth.safe_external_url("javascript:alert(1)"))
        self.assertIsNone(auth.safe_external_url("data:text/html,<script>"))
        self.assertEqual(
            auth.safe_external_url("https://www.gold.org/report"),
            "https://www.gold.org/report",
        )


if __name__ == "__main__":
    unittest.main()
