"""Turn SEC facts + prices into quarterly/annual tables and daily valuation history."""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from sec import PER_SHARE, SHARE_COUNTS

FLOW_KEYS = ["revenue", "gross_profit", "cost_of_revenue", "op_income", "net_income", "eps",
             "ocf", "capex", "da", "dividends", "buybacks"]
TTM_KEYS = ["revenue", "gross_profit", "op_income", "net_income", "eps", "ocf", "capex",
            "fcf", "ebitda", "dividends", "buybacks"]
TAX_RATE = 0.21


def _split_factor(splits: pd.Series):
    """f(filed_date) -> cumulative split ratio for splits after that date."""
    items = [(pd.Timestamp(d).date(), float(r)) for d, r in splits.items() if r and r != 1]

    def f(filed: date) -> float:
        x = 1.0
        for d, r in items:
            if d > filed:
                x *= r
        return x
    return f


def _adj(metric: str, rec: dict, sf) -> float:
    v = float(rec["val"])
    if metric in PER_SHARE:
        return v / sf(rec["filed"])
    if metric in SHARE_COUNTS:
        return v * sf(rec["filed"])
    return v


def _nearest(instants: dict, end: date, after_days: int = 0, before_days: int = 7):
    best = None
    for e, rec in instants.items():
        delta = (e - end).days
        if -before_days <= delta <= after_days and (best is None or abs(delta) < abs((best[0] - end).days)):
            best = (e, rec)
    return best[1] if best else None


def _balance(ext: dict, end: date, sf) -> dict:
    inst = ext["instant"]
    out = {}
    for k in ["cash", "st_investments", "lt_debt_total", "lt_debt_noncurrent", "lt_debt_current",
              "st_borrowings", "equity", "assets", "current_assets", "current_liabilities"]:
        r = _nearest(inst.get(k, {}), end)
        out[k] = float(r["val"]) if r else np.nan
    if not math.isnan(out["lt_debt_total"]):
        debt = out["lt_debt_total"]
    else:
        parts = [out["lt_debt_noncurrent"], out["lt_debt_current"]]
        debt = np.nansum(parts) if not all(math.isnan(p) for p in parts) else np.nan
    if not math.isnan(out["st_borrowings"]):
        debt = (0 if math.isnan(debt) else debt) + out["st_borrowings"]
    out["debt"] = debt
    so = _nearest(inst.get("shares_outstanding", {}), end, after_days=120, before_days=7)
    out["shares"] = _adj("shares_outstanding", so, sf) if so else np.nan
    return out


def quarterly_table(ext: dict, splits: pd.Series) -> pd.DataFrame:
    sf = _split_factor(splits)
    q = ext["quarterly"]
    ends = sorted(set(q.get("revenue", {})) | set(q.get("net_income", {})) | set(q.get("ocf", {})))
    rows = []
    for e in ends:
        row = {"end": pd.Timestamp(e)}
        knowns = []
        for m in FLOW_KEYS + ["diluted_shares"]:
            rec = q.get(m, {}).get(e)
            row[m] = _adj(m, rec, sf) if rec else np.nan
            if rec and m in ("revenue", "net_income", "eps", "ocf"):
                knowns.append(rec["known"])
        row["known"] = pd.Timestamp(max(knowns)) if knowns else pd.Timestamp(e) + pd.Timedelta(days=45)
        row.update(_balance(ext, e, sf))
        if math.isnan(row["shares"]):
            row["shares"] = row["diluted_shares"]
        rows.append(row)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.sort_values("end").reset_index(drop=True)
    gp_missing = df["gross_profit"].isna()
    df.loc[gp_missing, "gross_profit"] = df["revenue"] - df["cost_of_revenue"]
    df["fcf"] = df["ocf"] - df["capex"]
    df["ebitda"] = df["op_income"] + df["da"]

    # TTM only when the 4 quarters are contiguous (~1 year span).
    span = (df["end"] - df["end"].shift(3)).dt.days
    contiguous = span.between(250, 300)
    for k in TTM_KEYS:
        df[f"ttm_{k}"] = df[k].rolling(4, min_periods=4).sum().where(contiguous)
    yr = (df["end"] - df["end"].shift(4)).dt.days.between(350, 380)
    qq = (df["end"] - df["end"].shift(1)).dt.days.between(75, 105)

    def growth(a, b):
        return ((a - b) / b.abs()).where(b.abs() > 0)

    for k in ["revenue", "eps", "fcf", "net_income", "op_income"]:
        df[f"{k}_yoy"] = growth(df[k], df[k].shift(4)).where(yr)
        df[f"{k}_qoq"] = growth(df[k], df[k].shift(1)).where(qq)
        df[f"ttm_{k}_yoy"] = growth(df[f"ttm_{k}"], df[f"ttm_{k}"].shift(4)).where(yr)

    rev = df["ttm_revenue"].where(df["ttm_revenue"] > 0)
    df["gross_margin"] = df["ttm_gross_profit"] / rev
    df["op_margin"] = df["ttm_op_income"] / rev
    df["net_margin"] = df["ttm_net_income"] / rev
    df["fcf_margin"] = df["ttm_fcf"] / rev
    df["net_debt"] = df["debt"].fillna(0) - df["cash"].fillna(0)
    df.loc[df["debt"].isna() & df["cash"].isna(), "net_debt"] = np.nan
    eq = df["equity"].where(df["equity"] > 0)
    df["debt_to_equity"] = df["debt"] / eq
    df["current_ratio"] = df["current_assets"] / df["current_liabilities"]
    avg_eq = ((df["equity"] + df["equity"].shift(4)) / 2).where(yr)
    df["roe"] = df["ttm_net_income"] / avg_eq.where(avg_eq > 0)
    invested = df["debt"].fillna(0) + df["equity"] - df["cash"].fillna(0)
    df["roic"] = df["ttm_op_income"] * (1 - TAX_RATE) / invested.where(invested > 0)
    df["shares_yoy"] = growth(df["shares"], df["shares"].shift(4)).where(yr)
    return df


def annual_table(ext: dict, splits: pd.Series) -> pd.DataFrame:
    sf = _split_factor(splits)
    a = ext["annual"]
    ends = sorted(set(a.get("revenue", {})) | set(a.get("net_income", {})))
    rows = []
    for e in ends:
        row = {"end": pd.Timestamp(e)}
        for m in FLOW_KEYS:
            rec = a.get(m, {}).get(e)
            row[m] = _adj(m, rec, sf) if rec else np.nan
        row.update(_balance(ext, e, sf))
        rows.append(row)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.sort_values("end").reset_index(drop=True)
    gp_missing = df["gross_profit"].isna()
    df.loc[gp_missing, "gross_profit"] = df["revenue"] - df["cost_of_revenue"]
    df["fcf"] = df["ocf"] - df["capex"]
    df["ebitda"] = df["op_income"] + df["da"]
    rev = df["revenue"].where(df["revenue"] > 0)
    df["gross_margin"] = df["gross_profit"] / rev
    df["op_margin"] = df["op_income"] / rev
    df["net_margin"] = df["net_income"] / rev
    df["fcf_margin"] = df["fcf"] / rev
    yr = (df["end"] - df["end"].shift(1)).dt.days.between(340, 390)
    for k in ["revenue", "eps", "fcf", "net_income"]:
        prev = df[k].shift(1)
        df[f"{k}_yoy"] = ((df[k] - prev) / prev.abs()).where(yr & (prev.abs() > 0))
    df["net_debt"] = df["debt"].fillna(0) - df["cash"].fillna(0)
    df["debt_to_equity"] = df["debt"] / df["equity"].where(df["equity"] > 0)
    df["current_ratio"] = df["current_assets"] / df["current_liabilities"]
    df["roe"] = df["net_income"] / df["equity"].where(df["equity"] > 0)
    return df


def daily_valuation(close: pd.Series, qdf: pd.DataFrame, financial: bool) -> pd.DataFrame:
    d = pd.DataFrame({"date": close.index, "price": close.values}).sort_values("date")
    if qdf.empty:
        return d
    cols = ["known", "ttm_eps", "ttm_revenue", "ttm_fcf", "ttm_ebitda", "ttm_dividends",
            "equity", "debt", "cash", "shares"]
    q = qdf[cols].dropna(subset=["known"]).sort_values("known")
    # Carry forward the latest available balance/share values for gaps.
    q[["equity", "debt", "cash", "shares"]] = q[["equity", "debt", "cash", "shares"]].ffill()
    m = pd.merge_asof(d, q, left_on="date", right_on="known", direction="backward")
    m["mcap"] = m["price"] * m["shares"]
    pos = lambda s: s.where(s > 0)  # noqa: E731
    m["pe"] = m["price"] / pos(m["ttm_eps"])
    m["ps"] = m["mcap"] / pos(m["ttm_revenue"])
    m["pb"] = m["mcap"] / pos(m["equity"])
    m["div_yield"] = m["ttm_dividends"].abs() / m["mcap"]
    m["ev"] = m["mcap"] + m["debt"].fillna(0) - m["cash"].fillna(0)
    if financial:
        m["pfcf"] = np.nan
        m["ev_ebitda"] = np.nan
    else:
        m["pfcf"] = m["mcap"] / pos(m["ttm_fcf"])
        m["ev_ebitda"] = m["ev"] / pos(m["ttm_ebitda"])
    return m[["date", "price", "mcap", "ev", "pe", "ps", "pb", "pfcf", "ev_ebitda", "div_yield"]]


def downsample(daily: pd.DataFrame, recent_days: int = 730) -> pd.DataFrame:
    if daily.empty:
        return daily
    cutoff = daily["date"].max() - pd.Timedelta(days=recent_days)
    old = daily[daily["date"] < cutoff]
    new = daily[daily["date"] >= cutoff]
    if not old.empty:
        old = old.groupby(old["date"].dt.to_period("W")).tail(1)
    return pd.concat([old, new], ignore_index=True)


def stats(series: pd.Series, years: int = 5) -> dict:
    """Average / median / min / max of a dated series over the trailing N years."""
    s = series.dropna()
    if s.empty:
        return {}
    s = s[s.index >= s.index.max() - pd.DateOffset(years=years)]
    return {"avg": float(s.mean()), "median": float(s.median()),
            "min": float(s.min()), "max": float(s.max())}
