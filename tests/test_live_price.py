"""اختبارات السعر المباشر (live_price.py) وتخزين previous_close في المُحدّث."""
import os
import sys
import unittest
from datetime import datetime, timezone

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import live_price  # noqa: E402
import updater  # noqa: E402


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def fake_get(payload, status=200):
    calls = []

    def _get(url, params=None, timeout=None):
        calls.append((url, params))
        return FakeResponse(payload, status)

    _get.calls = calls
    return _get


class FetchTwelvePriceTests(unittest.TestCase):
    def test_returns_price(self):
        get = fake_get({"price": "3800.50"})
        self.assertEqual(live_price.fetch_twelve_price("key", http_get=get), 3800.5)
        self.assertEqual(get.calls[0][1]["symbol"], "XAU/USD")

    def test_missing_key_makes_no_request(self):
        get = fake_get({"price": "3800.50"})
        self.assertIsNone(live_price.fetch_twelve_price("", http_get=get))
        self.assertEqual(get.calls, [])

    def test_provider_error_payload(self):
        get = fake_get({"code": 429, "message": "limit", "status": "error"})
        self.assertIsNone(live_price.fetch_twelve_price("key", http_get=get))

    def test_http_error_and_network_error(self):
        self.assertIsNone(live_price.fetch_twelve_price("key", http_get=fake_get({}, status=500)))

        def boom(*args, **kwargs):
            raise requests.ConnectionError("down")

        self.assertIsNone(live_price.fetch_twelve_price("key", http_get=boom))

    def test_rejects_invalid_numbers_and_non_dict_payload(self):
        for payload in ({"price": "-1"}, {"price": "nan"}, {"price": "abc"}, ["x"], ValueError("bad json")):
            self.assertIsNone(
                live_price.fetch_twelve_price("key", http_get=fake_get(payload)), msg=str(payload)
            )


class ApplyLivePriceTests(unittest.TestCase):
    def snapshot(self):
        return {
            "current_price": 3793.53,
            "previous_close": 3760.0,
            "price_change": 0.0,
            "sources": {"gold": "Twelve Data (XAU/USD)", "vix": "FRED"},
        }

    def test_overrides_price_and_recomputes_change(self):
        moment = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
        data = live_price.apply_live_price(self.snapshot(), 3800.0, moment)
        self.assertTrue(data["price_is_live"])
        self.assertEqual(data["current_price"], 3800.0)
        self.assertAlmostEqual(data["price_change"], 3800.0 / 3760.0 - 1)
        self.assertEqual(data["price_updated_at"], "2026-12-07T00:00:00+00:00")
        self.assertIn("مباشر", data["sources"]["gold"])
        self.assertEqual(data["sources"]["vix"], "FRED")

    def test_does_not_mutate_input(self):
        original = self.snapshot()
        live_price.apply_live_price(original, 3800.0)
        self.assertEqual(original["current_price"], 3793.53)
        self.assertEqual(original["sources"]["gold"], "Twelve Data (XAU/USD)")

    def test_no_price_keeps_snapshot(self):
        data = live_price.apply_live_price(self.snapshot(), None)
        self.assertFalse(data["price_is_live"])
        self.assertEqual(data["current_price"], 3793.53)

    def test_implausible_deviation_is_ignored(self):
        data = live_price.apply_live_price(self.snapshot(), 3793.53 * 1.5)
        self.assertFalse(data["price_is_live"])
        self.assertEqual(data["current_price"], 3793.53)


class UpdaterPreviousCloseTests(unittest.TestCase):
    def test_build_data_keeps_previous_close(self):
        gold = {"current_price": 3800.0, "price_change": 0.01, "previous_close": 3762.0, "source_name": "x"}
        self.assertEqual(updater._build_data({}, gold)["previous_close"], 3762.0)

    def test_build_data_without_previous_close(self):
        gold = {"current_price": 3800.0, "price_change": 0.01, "source_name": "x"}
        self.assertNotIn("previous_close", updater._build_data({}, gold))


if __name__ == "__main__":
    unittest.main()
