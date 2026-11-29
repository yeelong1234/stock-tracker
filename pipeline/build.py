"""Entry point: read watchlist.txt, fetch data, write site/data/*.json.

Usage:  python pipeline/build.py [TICKER ...]   (no args = whole watchlist)
"""
from __future__ import annotations

import json
import math
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import metrics  # noqa: E402
import prices  # noqa: E402
import sec  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "site" / "data"
SNAP = DATA / "snapshots"

Q_COLS = ["end", "known", "revenue", "gross_profit", "op_income", "net_income", "eps", "ocf",
          "capex", "fcf", "ebitda", "da", "dividends", "buybacks",
          "ttm_revenue", "ttm_net_income", "ttm_eps", "ttm_ocf", "ttm_fcf", "ttm_ebitda", "ttm_dividends", "ttm_gross_profit", "ttm_op_income", "ttm_capex", "ttm_buybacks",
          "gross_margin", "op_margin", "net_margin", "fcf_margin", "roe", "roic",
          "revenue_yoy", "revenue_qoq", "eps_yoy", "eps_qoq", "fcf_yoy", "fcf_qoq",
          "ttm_revenue_yoy", "ttm_eps_yoy", "ttm_fcf_yoy",
          "cash", "st_investments", "debt", "net_debt", "equity", "assets",
          "current_assets", "current_liabilities", "debt_to_equity", "current_ratio",
          "shares", "shares_yoy"]
A_COLS = ["end", "revenue", "gross_profit", "op_income", "net_income", "eps", "ocf", "capex",
          "fcf", "ebitda", "dividends", "buybacks", "gross_margin", "op_margin", "net_margin",
          "fcf_margin", "revenue_yoy", "eps_yoy", "fcf_yoy", "cash", "debt", "net_debt", "equity",
          "debt_to_equity", "current_ratio", "roe", "shares"]
D_COLS = ["date", "price", "mcap", "ev", "pe", "ps", "pb", "pfcf", "ev_ebitda", "div_yield"]


def clean(v):
    if v is None:
        return None
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, (np.floating, float)):
        if math.isnan(v) or math.isinf(v):
            return None
        v = float(v)
        return round(v) if abs(v) >= 1e4 else round(v, 4)
    if isinstance(v, np.integer):
        return int(v)
    return v


def columnar(df: pd.DataFrame, cols: list[str]) -> dict:
    cols = [c for c in cols if c in df.columns]
    return {c: [clean(x) for x in df[c].tolist()] for c in cols}


def last_valid(df: pd.DataFrame, col: str):
    if df.empty or col not in df:
        return None
    s = df[col].dropna()
    return clean(s.iloc[-1]) if not s.empty else None


def read_watchlist() -> list[str]:
    out = []
    for line in (ROOT / "watchlist.txt").read_text(encoding="utf-8").splitlines():
        t = line.split("#", 1)[0].strip().upper()
        if t and t not in out:
            out.append(t)
    return out


def update_snapshot(ticker: str, row: dict) -> pd.DataFrame:
    SNAP.mkdir(parents=True, exist_ok=True)
    path = SNAP / f"{ticker}.csv"
    df = pd.read_csv(path) if path.exists() else pd.DataFrame()
    new = pd.DataFrame([row])
    df = pd.concat([df[df["date"] != row["date"]] if not df.empty else df, new], ignore_index=True)
    df = df.sort_values("date")
    df.to_csv(path, index=False)
    return df


def build_one(ticker: str) -> dict:
    print(f"[{ticker}]")
    flags: list[str] = []
    info = prices.quote_info(ticker)
    close, splits, source = prices.history(ticker)
    if close.empty:
        raise RuntimeError("no price history")

    lk = sec.lookup(ticker)
    ext = {"quarterly": {}, "annual": {}, "instant": {}, "taxonomy": "none"}
    if lk:
        ext = sec.extract(sec.company_facts(lk["cik"]))
        if ext["taxonomy"] != "us-gaap":
            flags.append("foreign-filer: fundamentals from SEC XBRL not available (IFRS/20-F)")
    else:
        flags.append("not found in SEC ticker list: price data only")

    financial = (info.get("sector") == "Financial Services")
    if financial:
        flags.append("financial company: FCF and EV/EBITDA are not meaningful")

    q = metrics.quarterly_table(ext, splits)
    a = metrics.annual_table(ext, splits)
    daily = metrics.daily_valuation(close, q, financial)
    dd = daily.set_index("date")

    price = float(close.iloc[-1])
    prev = float(close.iloc[-2]) if len(close) > 1 else None
    as_of = close.index[-1].strftime("%Y-%m-%d")
    latest = {k: last_valid(daily.tail(1), k) for k in ["mcap", "ev", "pe", "ps", "pb", "pfcf",
                                                         "ev_ebitda", "div_yield"]}
    for k in ["ttm_revenue", "ttm_eps", "ttm_fcf", "ttm_net_income", "gross_margin", "op_margin",
              "net_margin", "fcf_margin", "roe", "roic", "ttm_revenue_yoy", "ttm_eps_yoy",
              "ttm_fcf_yoy", "revenue_yoy", "net_debt", "debt", "cash", "debt_to_equity",
              "current_ratio", "shares", "shares_yoy"]:
        latest[k] = last_valid(q, k)
    latest["last_quarter"] = last_valid(q, "end")
    if not q.empty and q["known"].notna().any():
        latest["last_filed"] = clean(q["known"].max())

    stats5 = {k: {sk: clean(sv) for sk, sv in metrics.stats(dd[k]).items()}
              for k in ["pe", "ps", "pb", "pfcf", "ev_ebitda", "div_yield"] if k in dd}

    snap_row = {"date": as_of, "price": round(price, 4),
                "forward_pe": info.get("forward_pe"), "pe": latest.get("pe"),
                "target_price": info.get("target_price"), "forward_eps": info.get("forward_eps")}
    snaps = update_snapshot(ticker, snap_row)

    name = info.get("name") or (lk["name"] if lk else ticker)
    doc = {
        "ticker": ticker, "name": name, "sector": info.get("sector"),
        "industry": info.get("industry"), "cik": lk["cik"] if lk else None,
        "flags": flags, "price_source": source,
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "quote": {"price": round(price, 4), "prev_close": prev, "as_of": as_of,
                  "change_pct": clean((price / prev - 1)) if prev else None,
                  **{k: clean(v) if isinstance(v, float) else v for k, v in info.items()
                     if k not in ("name", "sector", "industry")}},
        "latest": latest,
        "stats5y": stats5,
        "daily": columnar(metrics.downsample(daily), D_COLS),
        "quarterly": columnar(q, Q_COLS) if not q.empty else {},
        "annual": columnar(a, A_COLS) if not a.empty else {},
        "snapshots": columnar(snaps, list(snaps.columns)),
    }
    (DATA / f"{ticker}.json").write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")

    hi = close[close.index >= close.index[-1] - pd.Timedelta(days=365)]
    return {"ticker": ticker, "name": name, "sector": info.get("sector"), "flags": flags,
            "price": round(price, 2), "change_pct": doc["quote"]["change_pct"], "as_of": as_of,
            "high_52w": clean(hi.max()), "low_52w": clean(hi.min()),
            "forward_pe": clean(info.get("forward_pe")),
            "pe_5y_median": stats5.get("pe", {}).get("median"), **latest}


def main(argv: list[str]) -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    tickers = [t.upper() for t in argv] or read_watchlist()
    summary_path = DATA / "summary.json"
    old = {}
    if summary_path.exists() and argv:
        old = {r["ticker"]: r for r in json.loads(summary_path.read_text(encoding="utf-8"))["stocks"]}
    rows, errors = dict(old), {}
    for t in tickers:
        try:
            rows[t] = build_one(t)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            errors[t] = str(e)
            print(f"  !! {t} failed: {e}")
    watch = read_watchlist()
    ordered = [rows[t] for t in watch if t in rows]
    summary = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
               "stocks": ordered, "errors": errors}
    summary_path.write_text(json.dumps(summary, default=clean, indent=1), encoding="utf-8")
    # Remove data for tickers no longer on the watchlist.
    for f in DATA.glob("*.json"):
        if f.stem not in watch and f.name != "summary.json":
            f.unlink()
    print(f"done: {len(ordered)} ok, {len(errors)} failed")
    return 0 if ordered else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
