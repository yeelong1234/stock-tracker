"""Quant-style factor grades: each metric is ranked against same-sector peers (percentile),
metric percentiles are averaged into a factor score, and factor scores into an overall score.

Grades are relative: an "A" valuation means cheaper than most sector peers, not "cheap".
EPS revisions are scored on an absolute scale (peer estimate data is not fetched).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

# factor -> [(metric key, label, higher_is_better, format)]
FACTORS = {
    "valuation": [("pe", "P/E (TTM)", False, "x"), ("ps", "Price / Sales", False, "x"),
                  ("pfcf", "Price / FCF", False, "x"), ("ev_ebitda", "EV / EBITDA", False, "x"),
                  ("pb", "Price / Book", False, "x")],
    "growth": [("rev_growth", "Revenue growth (TTM YoY)", True, "pct"),
               ("eps_growth", "EPS growth (TTM YoY)", True, "pct"),
               ("op_growth", "Operating income growth", True, "pct"),
               ("fcf_growth", "FCF growth (YoY)", True, "pct")],
    "profitability": [("gross_margin", "Gross margin", True, "pct"),
                      ("op_margin", "Operating margin", True, "pct"),
                      ("net_margin", "Net margin", True, "pct"),
                      ("fcf_margin", "FCF margin", True, "pct"),
                      ("roe", "Return on equity", True, "pct"),
                      ("roa", "Return on assets", True, "pct")],
    "momentum": [("r3m", "3-month return", True, "pct"), ("r6m", "6-month return", True, "pct"),
                 ("r12m", "12-month return", True, "pct"),
                 ("vs_200d", "Price vs 200-day average", True, "pct")],
}
FACTOR_ORDER = ["valuation", "growth", "profitability", "momentum", "revisions"]
GRADES = [(0.92, "A+"), (0.85, "A"), (0.77, "A-"), (0.69, "B+"), (0.62, "B"), (0.54, "B-"),
          (0.46, "C+"), (0.38, "C"), (0.31, "C-"), (0.23, "D+"), (0.15, "D"), (0.08, "D-"), (0.0, "F")]
MIN_PEERS = 10
FIN_EXCLUDED = {"pfcf", "ev_ebitda", "gross_margin", "op_margin", "fcf_margin", "fcf_growth", "op_growth"}


def letter(p: float | None) -> str | None:
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return None
    return next(g for t, g in GRADES if p >= t)


def label(score: float) -> str:
    return ("Very strong" if score >= 4.5 else "Strong" if score >= 3.5 else
            "Neutral" if score >= 2.5 else "Weak" if score >= 1.5 else "Very weak")


def _num(v):
    if v is None:
        return None
    v = float(v)
    if math.isnan(v):
        return None
    return v


def percentile(x: float, values: pd.Series, higher_better: bool) -> float | None:
    v = values.dropna()
    if x is None or (isinstance(x, float) and math.isnan(x)) or len(v) < MIN_PEERS:
        return None
    if higher_better:
        below, equal = (v < x).sum(), (v == x).sum()
    else:
        below, equal = (v > x).sum(), (v == x).sum()
    return float((below + 0.5 * equal) / len(v))


def revisions(ticker: str) -> dict:
    """Score analyst EPS-estimate revisions from Yahoo (absolute scale, 0..1)."""
    try:
        import yfinance as yf
        t = yf.Ticker(ticker.upper().replace(".", "-"))
        trend, rev = t.eps_trend, t.eps_revisions
    except Exception as e:  # noqa: BLE001
        print(f"  revisions unavailable for {ticker}: {e}")
        return {}
    metrics, parts = [], []
    for period, name in [("0y", "current year"), ("+1y", "next year")]:
        try:
            cur, old = float(trend.loc[period, "current"]), float(trend.loc[period, "90daysAgo"])
            if old and not math.isnan(cur) and not math.isnan(old):
                chg = (cur - old) / abs(old)
                # +/-10% estimate change over 90 days maps to the top/bottom of the scale.
                p = float(np.clip(0.5 + chg * 5, 0, 1))
                metrics.append({"key": f"eps_est_chg_{period}", "label": f"EPS estimate change, 90d ({name})",
                                "value": chg, "fmt": "pct", "pct": p, "grade": letter(p)})
                parts.append(p)
        except Exception:  # noqa: BLE001
            pass
        try:
            up, down = float(rev.loc[period, "upLast30days"]), float(rev.loc[period, "downLast30days"])
            if up + down > 0:
                p = (up - down) / (up + down) / 2 + 0.5
                metrics.append({"key": f"rev_breadth_{period}", "label": f"Analysts revising up vs down, 30d ({name})",
                                "value": f"{int(up)} up / {int(down)} down", "fmt": "text", "pct": p, "grade": letter(p)})
                parts.append(p)
        except Exception:  # noqa: BLE001
            pass
    if not parts:
        return {}
    s = float(np.mean(parts))
    return {"score": s, "grade": letter(s), "metrics": metrics,
            "note": "Absolute scale from analyst estimate changes (not peer-relative)."}


def grade(cik: int, universe: pd.DataFrame, revision: dict, own: dict | None = None) -> dict:
    """`own` overrides the stock's peer-table values with its own (TTM-based) metrics so the
    grade table matches the rest of the stock page."""
    me = universe[universe["cik"] == cik]
    if me.empty:
        return {}
    me = me.iloc[0].copy()
    skip = FIN_EXCLUDED if me.get("sector") == "Financials" else set()
    for k, v in (own or {}).items():
        if v is not None and k not in skip:
            me[k] = v
    sector = me["sector"]
    peers = universe[(universe["sector"] == sector) & (universe["cik"] != cik)]
    out = {"sector": sector, "industry": me.get("industry"), "peer_count": int(len(peers)),
           "factors": {}}
    scores = []
    for factor, metrics in FACTORS.items():
        rows, ps = [], []
        for key, lbl, hib, f in metrics:
            x = me.get(key)
            x = None if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)
            vals = peers[key].replace([np.inf, -np.inf], np.nan) if key in peers else pd.Series(dtype=float)
            # Rank infinities (loss-makers on valuation) as worst by keeping them in the series.
            p = percentile(x, peers[key], hib) if key in peers else None
            med = vals.median() if vals.notna().sum() >= MIN_PEERS else None
            rows.append({"key": key, "label": lbl, "fmt": f,
                         "value": None if x is None or math.isinf(x) else x,
                         "negative": bool(x is not None and math.isinf(x)),
                         "median": _num(med), "pct": p, "grade": letter(p)})
            if p is not None:
                ps.append(p)
        s = float(np.mean(ps)) if len(ps) >= 2 else None
        out["factors"][factor] = {"score": s, "grade": letter(s), "metrics": rows}
        if s is not None:
            scores.append(s)
    if revision:
        out["factors"]["revisions"] = revision
        scores.append(revision["score"])
    if len(scores) >= 3:
        avg = float(np.mean(scores))
        out["score"] = round(1 + 4 * avg, 2)
        out["label"] = label(out["score"])
    return out
