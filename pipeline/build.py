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
import alerts  # noqa: E402
import grades  # noqa: E402
import metrics  # noqa: E402
import peers  # noqa: E402
import prices  # noqa: E402
import sec  # noqa: E402
import technicals  # noqa: E402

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


INDEXES = [("^DJI", "Dow Jones"), ("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq Composite")]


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


def clean_tree(v):
    if isinstance(v, dict):
        return {k: clean_tree(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean_tree(x) for x in v]
    if isinstance(v, (np.bool_,)):
        return bool(v)
    return clean(v)


def columnar(df: pd.DataFrame, cols: list[str]) -> dict:
    cols = [c for c in cols if c in df.columns]
    return {c: [clean(x) for x in df[c].tolist()] for c in cols}


def last_valid(df: pd.DataFrame, col: str):
    if df.empty or col not in df:
        return None
    s = df[col].dropna()
    return clean(s.iloc[-1]) if not s.empty else None


def read_groups() -> list[dict]:
    """Parse watchlist.txt: `[Group name]` lines start a group, other lines are tickers."""
    groups: list[dict] = []
    current = None
    for line in (ROOT / "watchlist.txt").read_text(encoding="utf-8").splitlines():
        text = line.split("#", 1)[0].strip()
        if not text:
            continue
        if text.startswith("[") and text.endswith("]"):
            name = text[1:-1].strip() or "Ungrouped"
            current = next((g for g in groups if g["name"] == name), None)
            if current is None:
                current = {"name": name, "tickers": []}
                groups.append(current)
            continue
        if current is None:
            current = {"name": "Ungrouped", "tickers": []}
            groups.append(current)
        t = text.upper()
        if t not in current["tickers"]:
            current["tickers"].append(t)
    return [g for g in groups if g["tickers"]]


def read_watchlist() -> list[str]:
    out: list[str] = []
    for g in read_groups():
        out += [t for t in g["tickers"] if t not in out]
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


def build_one(ticker: str, universe: pd.DataFrame | None = None) -> dict:
    print(f"[{ticker}]")
    flags: list[str] = []
    info = prices.quote_info(ticker)
    close, splits, source, ohlcv = prices.history(ticker)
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

    tech = {}
    try:
        tech = clean_tree(technicals.summary(ohlcv))
        (DATA / "ohlc").mkdir(exist_ok=True)
        payload = {**technicals.ohlc_payload(ohlcv), "levels": tech.get("levels", []),
                   "float_shares": info.get("float_shares") or info.get("shares_outstanding") or latest.get("shares")}
        (DATA / "ohlc" / f"{ticker}.json").write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        print(f"  technicals failed for {ticker}: {e}")

    stats5 = {k: {sk: clean(sv) for sk, sv in metrics.stats(dd[k]).items()}
              for k in ["pe", "ps", "pb", "pfcf", "ev_ebitda", "div_yield"] if k in dd}

    g = {}
    if universe is not None and lk:
        try:
            L = latest
            own = {"pe": L.get("pe"), "ps": L.get("ps"), "pfcf": L.get("pfcf"),
                   "ev_ebitda": L.get("ev_ebitda"), "pb": L.get("pb"),
                   "rev_growth": L.get("ttm_revenue_yoy"), "eps_growth": L.get("ttm_eps_yoy"),
                   "fcf_growth": L.get("ttm_fcf_yoy"), "gross_margin": L.get("gross_margin"),
                   "op_margin": L.get("op_margin"), "net_margin": L.get("net_margin"),
                   "fcf_margin": L.get("fcf_margin")}
            # Negative TTM earnings/FCF -> the ratio is "worst", not missing.
            if (L.get("ttm_eps") or 0) <= 0 and L.get("ttm_eps") is not None:
                own["pe"] = float("inf")
            if (L.get("ttm_fcf") or 0) <= 0 and L.get("ttm_fcf") is not None and not financial:
                own["pfcf"] = float("inf")
            g = clean_tree(grades.grade(lk["cik"], universe, grades.revisions(ticker), own))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            print(f"  grading failed for {ticker}: {e}")
    fac = g.get("factors", {})

    snap_row = {"date": as_of, "price": round(price, 4),
                "forward_pe": info.get("forward_pe"), "pe": latest.get("pe"),
                "target_price": info.get("target_price"), "forward_eps": info.get("forward_eps"),
                "quant_score": g.get("score"),
                **{f"{f}_score": (fac.get(f) or {}).get("score") for f in grades.FACTOR_ORDER}}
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
        "grades": g,
        "technical": tech,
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
            "pe_5y_median": stats5.get("pe", {}).get("median"),
            "quant_score": g.get("score"), "quant_label": g.get("label"),
            **{f"t_{k}": tech.get(k) for k in ["trend", "rsi14", "vs_sma50", "vs_sma200", "support",
                                               "resistance", "macd_state", "from_high_52w"]},
            **{f"g_{f}": (fac.get(f) or {}).get("grade") for f in grades.FACTOR_ORDER}, **latest}


def build_indexes(previous: list[dict]) -> list[dict]:
    """Level, day change and ~3 months of closes for each index card.

    If an index can't be fetched, its previous entry is kept; the card shows its date.
    """
    old = {i["symbol"]: i for i in previous}
    out = []
    for symbol, name in INDEXES:
        try:
            close = prices.history(symbol)[0]
            if len(close) < 2:
                raise RuntimeError("no price history")
            last, prev = float(close.iloc[-1]), float(close.iloc[-2])
            recent = close[close.index >= close.index[-1] - pd.DateOffset(months=3)]
            out.append({"symbol": symbol, "name": name, "price": round(last, 2),
                        "change": round(last - prev, 2), "change_pct": round(last / prev - 1, 6),
                        "as_of": close.index[-1].strftime("%Y-%m-%d"),
                        "history": [round(float(v), 2) for v in recent]})
        except Exception as e:  # noqa: BLE001
            print(f"  !! index {symbol} failed: {e}")
            if symbol in old:
                out.append(old[symbol])
    return out


def main(argv: list[str]) -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    tickers = [t.upper() for t in argv] or read_watchlist()
    summary_path = DATA / "summary.json"
    previous = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    old = {r["ticker"]: r for r in previous.get("stocks", [])} if argv else {}
    rows, errors = dict(old), {}
    universe = None
    try:
        print("[peer universe]")
        extra = [lk["cik"] for t in tickers if (lk := sec.lookup(t))]
        universe = peers.derive_metrics(peers.add_prices(peers.build_universe(extra)))
        print(f"  {len(universe)} companies")
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        print(f"  !! peer universe failed, grades skipped: {e}")
    for t in tickers:
        try:
            rows[t] = build_one(t, universe)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            errors[t] = str(e)
            print(f"  !! {t} failed: {e}")
    watch = read_watchlist()
    ordered = [rows[t] for t in watch if t in rows]
    was = {r["ticker"]: r.get("buy") for r in previous.get("stocks", [])}
    for r in ordered:
        r["buy"] = alerts.evaluate(r, was.get(r["ticker"]))
    summary = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
               "indexes": build_indexes(previous.get("indexes", [])),
               "groups": read_groups(),
               "stocks": ordered, "errors": errors}
    summary_path.write_text(json.dumps(summary, default=clean, indent=1), encoding="utf-8")
    # Remove data for tickers no longer on the watchlist.
    for f in list(DATA.glob("*.json")) + list((DATA / "ohlc").glob("*.json")):
        if f.stem not in watch and f.name != "summary.json":
            f.unlink()
    print(f"done: {len(ordered)} ok, {len(errors)} failed")
    return 0 if ordered else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
