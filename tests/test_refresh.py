"""اختبارات goldx.refresh بشبكة محاكاة (لا اتصال حقيقياً ولا مفتاح)."""
import datetime
import os
import sys
import tempfile
import unittest

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from goldx import history, refresh  # noqa: E402


class Resp:
    def __init__(self, payload=None, status=200):
        self.payload, self.status = payload, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError("HTTP error with secret-key-123 in url")

    def json(self):
        return self.payload


def observations(n=1200, blanks=3):
    start = datetime.date(2000, 1, 1)
    items = [{"date": (start + datetime.timedelta(days=i)).isoformat(), "value": str(10 + i)} for i in range(n)]
    for i in range(blanks):
        items[i]["value"] = "."
    return {"observations": items}


class RefreshTests(unittest.TestCase):
    def test_fetch_skips_blank_values(self):
        rows = refresh.fetch_series("VIXCLS", "k", http_get=lambda *a, **k: Resp(observations()))
        self.assertEqual(len(rows), 1197)

    def test_too_few_rows_is_an_error(self):
        with self.assertRaises(refresh.RefreshError):
            refresh.fetch_series("VIXCLS", "k", http_get=lambda *a, **k: Resp(observations(n=50, blanks=0)))

    def test_error_message_does_not_leak_key(self):
        def bad(*a, **k):
            return Resp(status=500)

        with self.assertRaises(refresh.RefreshError) as ctx:
            refresh.fetch_series("VIXCLS", "secret-key-123", http_get=bad)
        self.assertNotIn("secret-key-123", str(ctx.exception))

    def test_written_files_load_with_history_loader(self):
        with tempfile.TemporaryDirectory() as folder:
            refresh.refresh_all(folder, "k", http_get=lambda *a, **k: Resp(observations()))
            series = history.load_fred_csv(os.path.join(folder, "fred_VIXCLS.csv"))
            self.assertGreater(len(series), 100)

    def test_failed_series_keeps_old_file_and_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            old = os.path.join(folder, "fred_DGS2.csv")
            with open(old, "w", encoding="utf-8") as file:
                file.write("observation_date,DGS2\n2020-01-02,1.5\n")

            def get(url, params=None, timeout=None):
                return Resp(status=500) if params["series_id"] == "DGS2" else Resp(observations())

            with self.assertRaises(refresh.RefreshError):
                refresh.refresh_all(folder, "k", http_get=get)
            self.assertIn("1.5", open(old, encoding="utf-8").read())
            self.assertFalse(any(name.endswith(".tmp") for name in os.listdir(folder)))


if __name__ == "__main__":
    unittest.main()
