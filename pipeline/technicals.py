"""Classic technical indicators + support/resistance levels from daily OHLCV.

The site recomputes the chart overlays in the browser; this module produces the
summary numbers (watchlist columns, signal table) and the support/resistance levels.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100.0).where(up.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, sig: int = 9):
    m = ema(close, fast) - ema(close, slow)
    s = m.ewm(span=sig, adjust=False, min_periods=sig).mean()
    return m, s, m - s


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def _f(v):
    if v is None:
        return None
    v = float(v)
    return None if math.isnan(v) or math.isinf(v) else v


def levels(df: pd.DataFrame, lookback: int = 252, window: int = 5, tol: float = 0.015,
           max_each: int = 3) -> list[dict]:
    """Support/resistance from clustered swing highs/lows over the last `lookback` bars.

    A swing high is the highest high within +/- `window` bars (swing low likewise).
    Swing points within `tol` (1.5%) of each other are merged; a level's strength is
    its number of touches, weighted toward recent ones. Returns the strongest levels
    nearest the current price: up to `max_each` below (support) and above (resistance).
    """
    d = df.tail(lookback).reset_index()
    if len(d) < 2 * window + 5:
        return []
    hi, lo = d["High"].to_numpy(), d["Low"].to_numpy()
    n = len(d)
    pts = []
    for i in range(window, n - window):
        seg_h, seg_l = hi[i - window:i + window + 1], lo[i - window:i + window + 1]
        w = 1 + i / n  # recent touches count up to 2x
        if hi[i] == seg_h.max():
            pts.append((hi[i], w, i))
        if lo[i] == seg_l.min():
            pts.append((lo[i], w, i))
    if not pts:
        return []
    pts.sort()
    clusters: list[list] = []
    for p in pts:
        if clusters and abs(p[0] - np.mean([x[0] for x in clusters[-1]])) / p[0] <= tol:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    price = float(d["Close"].iloc[-1])
    date_col = d.columns[0]
    out = []
    for c in clusters:
        lvl = float(np.average([x[0] for x in c], weights=[x[1] for x in c]))
        out.append({"price": round(lvl, 2), "touches": len(c), "strength": round(sum(x[1] for x in c), 2),
                    "last": d[date_col].iloc[max(x[2] for x in c)].strftime("%Y-%m-%d")})
    sup = sorted([x for x in out if x["price"] < price * 0.997], key=lambda x: -x["price"])
    res = sorted([x for x in out if x["price"] > price * 1.003], key=lambda x: x["price"])

    def pick(lst, kind):
        # Prefer levels touched at least twice; fall back to single swing points.
        strong = [x for x in lst if x["touches"] >= 2] or lst
        return [{**x, "kind": kind} for x in strong[:max_each]]
    return pick(sup, "support") + pick(res, "resistance")


def summary(df: pd.DataFrame) -> dict:
    c = df["Close"]
    if len(c) < 30:
        return {}
    price = float(c.iloc[-1])
    s20, s50, s200 = sma(c, 20), sma(c, 50), sma(c, 200)
    m, sig, hist = macd(c)
    r = rsi(c)
    out = {"price": price, "sma20": _f(s20.iloc[-1]), "sma50": _f(s50.iloc[-1]), "sma200": _f(s200.iloc[-1]),
           "rsi14": _f(r.iloc[-1]), "macd": _f(m.iloc[-1]), "macd_signal": _f(sig.iloc[-1]),
           "macd_hist": _f(hist.iloc[-1]), "atr14_pct": _f(atr(df).iloc[-1] / price)}
    for k in ["sma20", "sma50", "sma200"]:
        out[f"vs_{k}"] = (price / out[k] - 1) if out[k] else None
    if out["sma50"] and out["sma200"]:
        if price > out["sma50"] > out["sma200"]:
            out["trend"] = "Uptrend"
        elif price < out["sma50"] < out["sma200"]:
            out["trend"] = "Downtrend"
        else:
            out["trend"] = "Mixed"
        diff = (s50 - s200).dropna()
        cross = diff.gt(0).astype(int).diff().fillna(0)
        last = cross[cross != 0]
        if not last.empty:
            out["ma_cross"] = "Golden cross" if last.iloc[-1] > 0 else "Death cross"
            out["ma_cross_date"] = last.index[-1].strftime("%Y-%m-%d")
    if out["macd"] is not None and out["macd_signal"] is not None:
        out["macd_state"] = "Bullish" if out["macd"] > out["macd_signal"] else "Bearish"
    if out["rsi14"] is not None:
        out["rsi_state"] = "Overbought" if out["rsi14"] >= 70 else "Oversold" if out["rsi14"] <= 30 else "Neutral"
    yr = df.tail(252)
    out["high_52w"], out["low_52w"] = float(yr["High"].max()), float(yr["Low"].min())
    out["from_high_52w"] = price / out["high_52w"] - 1
    out["from_low_52w"] = price / out["low_52w"] - 1
    lv = levels(df)
    sup = [x for x in lv if x["kind"] == "support"]
    res = [x for x in lv if x["kind"] == "resistance"]
    out["support"] = sup[0]["price"] if sup else None
    out["resistance"] = res[0]["price"] if res else None
    out["levels"] = lv
    return out


def ohlc_payload(df: pd.DataFrame, years: int = 5) -> dict:
    d = df[df.index >= df.index.max() - pd.DateOffset(years=years)]
    r = lambda s: [None if pd.isna(x) else round(float(x), 4) for x in s]  # noqa: E731
    return {"t": [x.strftime("%Y-%m-%d") for x in d.index], "o": r(d["Open"]), "h": r(d["High"]),
            "l": r(d["Low"]), "c": r(d["Close"]),
            "v": [None if pd.isna(x) else int(x) for x in d.get("Volume", pd.Series(index=d.index, dtype=float))]}
