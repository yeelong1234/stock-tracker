"""Daily prices (split-adjusted, not dividend-adjusted) and a Yahoo quote snapshot."""
from __future__ import annotations

import io
import time

import pandas as pd
import requests


def yahoo_symbol(ticker: str) -> str:
    """Yahoo uses '-' for share classes (BRK-B), many sites use '.' (BRK.B)."""
    return ticker.upper().replace(".", "-")


OHLCV = ["Open", "High", "Low", "Close", "Volume"]


def history(ticker: str) -> tuple[pd.Series, pd.Series, str, pd.DataFrame]:
    """Return (close series indexed by date, splits series, source name, OHLCV frame)."""
    try:
        import yfinance as yf
        t = yf.Ticker(yahoo_symbol(ticker))
        for attempt in range(3):
            h = t.history(period="max", auto_adjust=False, actions=True)
            if not h.empty:
                break
            time.sleep(3 * (attempt + 1))
        if not h.empty:
            h.index = pd.to_datetime(h.index).tz_localize(None).normalize()
            close = h["Close"].dropna()
            splits = h.get("Stock Splits", pd.Series(dtype=float))
            splits = splits[splits > 0]
            return close, splits, "yahoo", h[OHLCV].dropna(subset=["Close"])
    except Exception as e:  # noqa: BLE001
        print(f"  yahoo history failed for {ticker}: {e}")
    df = _stooq(ticker)
    return df["Close"], pd.Series(dtype=float), "stooq", df


def _stooq(ticker: str) -> pd.DataFrame:
    sym = ticker.lower().replace(".", "-") + ".us"
    r = requests.get(f"https://stooq.com/q/d/l/?s={sym}&i=d", timeout=60,
                     headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code != 200 or not r.text.startswith("Date"):
        raise RuntimeError(f"no price data for {ticker} (Yahoo and Stooq both failed)")
    df = pd.read_csv(io.StringIO(r.text), parse_dates=["Date"]).set_index("Date")
    return df[[c for c in OHLCV if c in df]].dropna(subset=["Close"])


QUOTE_FIELDS = {
    "longName": "name", "sector": "sector", "industry": "industry", "currency": "currency",
    "forwardPE": "forward_pe", "trailingPE": "yahoo_trailing_pe", "pegRatio": "peg",
    "targetMeanPrice": "target_price", "recommendationKey": "recommendation",
    "beta": "beta", "fiftyTwoWeekHigh": "high_52w", "fiftyTwoWeekLow": "low_52w",
    "dividendYield": "yahoo_div_yield", "floatShares": "float_shares",
    "sharesOutstanding": "shares_outstanding", "forwardEps": "forward_eps", "quoteType": "quote_type",
}


def quote_info(ticker: str) -> dict:
    try:
        import yfinance as yf
        info = yf.Ticker(yahoo_symbol(ticker)).info or {}
    except Exception as e:  # noqa: BLE001
        print(f"  yahoo info failed for {ticker}: {e}")
        return {}
    return {v: info.get(k) for k, v in QUOTE_FIELDS.items() if info.get(k) is not None}
