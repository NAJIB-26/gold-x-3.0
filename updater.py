import json
import math
import os
import tempfile
from datetime import datetime

import yfinance as yf


DATA_DEFAULTS = {
    "current_price": 3628.0,
    "price_change": 0.0,
    "dxy_value": 104.3,
    "dxy_change": 0.0,
    "nasdaq_value": 22000.0,
    "sp500_change_5d": 0.0,
    "vix": 20.0,
    "treasury_yield": 4.92,
    "gold_equity_corr": 0.45,
    "gold_ai_correlation": 0.45,
    "volume_spike": 1.0,
    "sources": {
        "gold": "احتياطي",
        "vix": "احتياطي",
        "dxy": "احتياطي",
        "nasdaq": "احتياطي",
        "treasury": "احتياطي",
    },
}
CHART_DEFAULTS = {"dates": [], "open": [], "high": [], "low": [], "close": []}


def _finite_number(value):
    """Convert a value to a finite float, or return None for invalid values."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as file:
            value = json.load(file)
        return value if isinstance(value, dict) else default.copy()
    except (OSError, json.JSONDecodeError, TypeError):
        return default.copy()


def _write_json_atomically(path, value, *, indent=None):
    """Write JSON atomically so a job interruption cannot leave a partial file."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, temp_path = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, indent=indent, allow_nan=False)
            file.write("\n")
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def fetch_ticker(ticker, period="5d", interval="1d"):
    """Fetch one ticker; return None for network/provider errors or empty data."""
    try:
        history = yf.Ticker(ticker).history(period=period, interval=interval)
        if history is not None and not history.empty and "Close" in history.columns:
            return history
    except Exception as exc:
        print(f"Could not fetch {ticker}: {exc}")
    return None


def _valid_closes(history):
    if history is None or "Close" not in history.columns:
        return []
    values = []
    for value in history["Close"].tolist():
        number = _finite_number(value)
        if number is not None:
            values.append(number)
    return values


def _chart_from_history(history):
    if history is None:
        return None
    required = ("Open", "High", "Low", "Close")
    if any(column not in history.columns for column in required):
        return None

    clean = history.loc[:, list(required)].copy()
    clean = clean.replace([float("inf"), float("-inf")], float("nan")).dropna()
    if clean.empty:
        return None

    chart = {
        "dates": [timestamp.strftime("%Y-%m-%d") for timestamp in clean.index],
        "open": [round(float(value), 2) for value in clean["Open"]],
        "high": [round(float(value), 2) for value in clean["High"]],
        "low": [round(float(value), 2) for value in clean["Low"]],
        "close": [round(float(value), 2) for value in clean["Close"]],
    }
    if not chart["dates"] or len({len(values) for values in chart.values()}) != 1:
        return None
    return chart


def fetch_and_save():
    print("Fetching live market data...")

    # Begin with the last valid snapshot; the app remains usable during Yahoo outages.
    previous = _read_json("data.json", {})
    data = {**DATA_DEFAULTS, "sources": dict(DATA_DEFAULTS["sources"])}
    for key in DATA_DEFAULTS:
        if key == "sources":
            continue
        number = _finite_number(previous.get(key))
        if number is not None:
            data[key] = number
    previous_sources = previous.get("sources")
    if isinstance(previous_sources, dict):
        data["sources"].update(previous_sources)

    tickers = {
        "gold": ("GC=F", "current_price"),
        "dxy": ("DX-Y.NYB", "dxy_value"),
        "nasdaq": ("^IXIC", "nasdaq_value"),
        "vix": ("^VIX", "vix"),
        "treasury": ("^TNX", "treasury_yield"),
    }
    histories = {}
    fresh_ticker_count = 0
    for source, (ticker, value_key) in tickers.items():
        history = fetch_ticker(ticker)
        histories[source] = history
        closes = _valid_closes(history)
        if closes:
            fresh_ticker_count += 1
            data[value_key] = closes[-1]
            data["sources"][source] = "Yahoo"
        elif _finite_number(previous.get(value_key)) is not None:
            data["sources"][source] = "آخر بيانات محفوظة (احتياطي)"
        else:
            data["sources"][source] = "احتياطي"

    gold_closes = _valid_closes(histories.get("gold"))
    if len(gold_closes) >= 2:
        data["price_change"] = gold_closes[-1] / gold_closes[-2] - 1
    dxy_closes = _valid_closes(histories.get("dxy"))
    if len(dxy_closes) >= 5:
        data["dxy_change"] = dxy_closes[-1] / dxy_closes[-5] - 1
    nasdaq_closes = _valid_closes(histories.get("nasdaq"))
    if len(nasdaq_closes) >= 5:
        data["sp500_change_5d"] = nasdaq_closes[-1] / nasdaq_closes[-5] - 1

    if fresh_ticker_count:
        data["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _write_json_atomically("data.json", data, indent=4)
    else:
        print("No fresh Yahoo ticker data; leaving data.json unchanged.")

    print("Fetching two years of daily chart data...")
    try:
        chart_history = fetch_ticker("GC=F", period="2y", interval="1d")
        chart_data = _chart_from_history(chart_history)
    except Exception as exc:
        print(f"Chart processing failed: {exc}")
        chart_data = None
    if chart_data is None:
        # Preserve the last good chart instead of replacing it with empty data.
        chart_data = _read_json("chart_data.json", CHART_DEFAULTS)
        print("Chart fetch failed or was incomplete; preserved the existing chart data.")
    else:
        print(f"Fetched {len(chart_data['dates'])} daily chart rows.")

    _write_json_atomically("chart_data.json", chart_data)
    print("data.json and chart_data.json updated successfully.")


if __name__ == "__main__":
    fetch_and_save()
