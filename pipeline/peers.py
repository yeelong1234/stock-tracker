"""Sector peer universe built entirely from SEC data + Yahoo prices.

Universe = the ~1,500 largest SEC filers (company_tickers.json is ordered by market cap)
that report in US-GAAP, plus every watchlist company. Sectors come from each company's
SIC code (cached in pipeline/cache/sic.json so it is fetched only once per company).
Fundamentals come from SEC XBRL "frames" (one request returns one concept for all filers).
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

import sec

UNIVERSE_SIZE = 1500
CACHE_DIR = Path(__file__).parent / "cache"
SIC_CACHE = CACHE_DIR / "sic.json"

Q_FLOWS = {  # quarterly + annual frames
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"],
    "gross_profit": ["GrossProfit"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
    "op_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss"],
    "eps": ["EarningsPerShareDiluted"],
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}
A_FLOWS = {  # cash-flow items are reported year-to-date, so only annual frames are reliable
    "ocf": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
           "DepreciationAmortizationAndOther", "DepreciationAmortizationAndAccretionNet", "Depreciation"],
}
INSTANTS = {
    "equity": ["StockholdersEquity"],
    "assets": ["Assets"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "lt_debt_total": ["LongTermDebt"],
    "lt_debt_noncurrent": ["LongTermDebtNoncurrent"],
    "lt_debt_current": ["LongTermDebtCurrent"],
}
UNITS = {"eps": "USD-per-shares", "diluted_shares": "shares"}

SECTORS = ["Information Technology", "Health Care", "Financials", "Consumer Discretionary",
           "Consumer Staples", "Communication Services", "Industrials", "Energy", "Materials",
           "Utilities", "Real Estate"]


def sic_to_sector(sic: int | None) -> str | None:
    """Map a 4-digit SIC code to a GICS-like sector."""
    if sic is None or sic != sic or not sic:  # None / NaN / 0
        return None
    s = int(sic)
    rules = [
        (1311, 1389, "Energy"), (2900, 2999, "Energy"), (4920, 4925, "Utilities"),
        (2830, 2836, "Health Care"), (3841, 3851, "Health Care"), (8000, 8099, "Health Care"),
        (5122, 5122, "Health Care"), (8731, 8731, "Health Care"),
        (2840, 2844, "Consumer Staples"), (2000, 2199, "Consumer Staples"),
        (5140, 5149, "Consumer Staples"), (5400, 5499, "Consumer Staples"),
        (5912, 5912, "Consumer Staples"), (100, 999, "Consumer Staples"),
        (3570, 3579, "Information Technology"), (3600, 3629, "Information Technology"),
        (3640, 3699, "Information Technology"), (3820, 3829, "Information Technology"),
        (3861, 3861, "Information Technology"), (7370, 7379, "Information Technology"),
        (5045, 5045, "Information Technology"),
        (3630, 3639, "Consumer Discretionary"), (3711, 3716, "Consumer Discretionary"),
        (3751, 3751, "Consumer Discretionary"), (2200, 2399, "Consumer Discretionary"),
        (2500, 2599, "Consumer Discretionary"), (3900, 3999, "Consumer Discretionary"),
        (5200, 5999, "Consumer Discretionary"), (7000, 7099, "Consumer Discretionary"),
        (7200, 7299, "Consumer Discretionary"), (7990, 7999, "Consumer Discretionary"),
        (2700, 2799, "Communication Services"), (4800, 4899, "Communication Services"),
        (7800, 7989, "Communication Services"),
        (4900, 4999, "Utilities"),
        (6500, 6553, "Real Estate"), (6798, 6798, "Real Estate"),
        (6000, 6799, "Financials"),
        (1000, 1499, "Materials"), (2400, 2499, "Materials"), (2600, 2699, "Materials"),
        (2800, 2899, "Materials"), (3000, 3399, "Materials"),
    ]
    for lo, hi, sector in rules:
        if lo <= s <= hi:
            return sector
    return "Industrials"


def _frame(taxonomy: str, tag: str, unit: str, period: str, _cache: dict = {}) -> dict:
    key = (taxonomy, tag, unit, period)
    if key not in _cache:
        url = f"https://data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json"
        try:
            data = sec._get(url).json()["data"]
        except Exception:  # noqa: BLE001  (404 = no data for that period)
            data = []
        _cache[key] = {r["cik"]: r for r in data}
    return _cache[key]


def _quarters_back(n: int, today: date) -> list[tuple[int, int]]:
    y, q = today.year, (today.month - 1) // 3 + 1
    out = []
    for _ in range(n):
        out.append((y, q))
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    return out


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _company_quarters(qrecs: list[dict], arecs: list[dict]) -> list[dict]:
    """Merge direct quarterly records with quarters derived as annual minus 3 quarters."""
    qs = {(_d(r["start"]), _d(r["end"])): r["val"] for r in qrecs}
    for a in arecs:
        s, e = _d(a["start"]), _d(a["end"])
        inside = [(k, v) for k, v in qs.items() if k[0] >= s - timedelta(days=7) and k[1] <= e + timedelta(days=7)]
        if len(inside) == 3:
            last_end = max(k[1] for k, _ in inside)
            if 75 <= (e - last_end).days <= 105:
                qs[(last_end + timedelta(days=1), e)] = a["val"] - sum(v for _, v in inside)
    return [{"start": k[0], "end": k[1], "val": v} for k, v in sorted(qs.items(), key=lambda x: x[0][1])]


def _ttm(quarters: list[dict], offset: int = 0) -> float | None:
    """Sum of 4 contiguous quarters ending `offset` quarters before the latest."""
    if len(quarters) < 4 + offset:
        return None
    window = quarters[len(quarters) - 4 - offset: len(quarters) - offset]
    if not 330 <= (window[-1]["end"] - window[0]["start"]).days <= 400:
        return None
    return float(sum(r["val"] for r in window))


def load_sic(ciks: list[int]) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = json.loads(SIC_CACHE.read_text()) if SIC_CACHE.exists() else {}
    missing = [c for c in ciks if str(c) not in cache]
    if missing:
        print(f"  fetching SIC codes for {len(missing)} companies (cached after first run)")
    for i, c in enumerate(missing):
        try:
            j = sec._get(f"https://data.sec.gov/submissions/CIK{c:010d}.json").json()
            cache[str(c)] = {"sic": int(j["sic"]) if j.get("sic") else None, "industry": j.get("sicDescription")}
        except Exception as e:  # noqa: BLE001
            print(f"  sic lookup failed for {c}: {e}")
        if i % 200 == 199:
            SIC_CACHE.write_text(json.dumps(cache))
    SIC_CACHE.write_text(json.dumps(cache))
    return cache


def build_universe(extra_ciks: list[int], today: date | None = None) -> pd.DataFrame:
    """Return one row per company with fundamentals, sector and ticker (no prices yet)."""
    today = today or date.today()
    tickers = sec.ticker_map()
    # company_tickers.json is ordered by size; keep first ticker per CIK.
    ordered: dict[int, str] = {}
    for t, v in tickers.items():
        ordered.setdefault(v["cik"], t)

    quarters = _quarters_back(13, today)
    years = sorted({y for y, _ in quarters} | {today.year - 3})

    # Fiscal-year frames to identify US-GAAP reporters.
    gaap = set()
    for y in years[-3:]:
        gaap |= set(_frame("us-gaap", "NetIncomeLoss", "USD", f"CY{y}"))
    universe = [c for c in ordered if c in gaap][:UNIVERSE_SIZE]
    universe = list(dict.fromkeys(universe + [c for c in extra_ciks if c]))
    uset = set(universe)

    rows = {c: {"cik": c, "ticker": ordered.get(c)} for c in universe}

    def collect(tags: list[str], unit: str, periods: list[str]) -> dict[int, list[dict]]:
        """Records per company merged across fallback tags; per period the first tag wins,
        so a company that switched tags over time still gets a continuous series."""
        out: dict[int, dict] = {}
        for tag in tags:
            for p in periods:
                for c, r in _frame("us-gaap", tag, unit, p).items():
                    if c in uset:
                        out.setdefault(c, {}).setdefault((r.get("start"), r["end"]), r)
        return {c: list(v.values()) for c, v in out.items()}

    qperiods = [f"CY{y}Q{q}" for y, q in quarters]
    aperiods = [f"CY{y}" for y in years]
    for metric, tags in Q_FLOWS.items():
        unit = UNITS.get(metric, "USD")
        qd, ad = collect(tags, unit, qperiods), collect(tags, unit, aperiods)
        for c, recs in qd.items():
            if metric == "diluted_shares":  # weighted averages can't be subtracted
                rows[c]["shares"] = float(max(recs, key=lambda r: r["end"])["val"])
                continue
            qs = _company_quarters(recs, ad.get(c, []))
            cur, prev = _ttm(qs), _ttm(qs, 4)
            if cur is None:
                continue
            rows[c][f"ttm_{metric}"], rows[c][f"ttm_{metric}_prev"] = cur, prev
            rows[c][f"{metric}_end"] = qs[-1]["end"].isoformat()

    for metric, tags in list(A_FLOWS.items()) + [("revenue_annual", Q_FLOWS["revenue"])]:
        for c, recs in collect(tags, "USD", aperiods).items():
            recs = sorted(recs, key=lambda r: r["end"])
            rows[c][f"a_{metric}"] = float(recs[-1]["val"])
            if len(recs) > 1:
                rows[c][f"a_{metric}_prev"] = float(recs[-2]["val"])

    iperiods = [f"CY{y}Q{q}I" for y, q in quarters[:3]]
    for metric, tags in INSTANTS.items():
        done = set()
        for tag in tags:
            for p in reversed(iperiods):  # older first so newest overwrites
                for c, r in _frame("us-gaap", tag, "USD", p).items():
                    if c in uset and c not in done:
                        rows[c][metric] = float(r["val"])
            done |= {c for c in uset if metric in rows[c]}
    df = pd.DataFrame(rows.values())

    sic = load_sic(universe)
    df["sic"] = df["cik"].map(lambda c: (sic.get(str(c)) or {}).get("sic"))
    df["industry"] = df["cik"].map(lambda c: (sic.get(str(c)) or {}).get("industry"))
    df["sector"] = df["sic"].map(sic_to_sector)
    df = df[df["sic"] != 6770]  # blank-check shells
    return df


def add_prices(df: pd.DataFrame) -> pd.DataFrame:
    """Batch-download 1y of prices for all peers; add price and momentum columns."""
    import yfinance as yf
    tick = [t for t in df["ticker"].dropna().unique()]
    closes = []
    for i in range(0, len(tick), 250):
        chunk = tick[i:i + 250]
        try:
            px = yf.download(chunk, period="1y", auto_adjust=True, progress=False, threads=True)["Close"]
            closes.append(px)
        except Exception as e:  # noqa: BLE001
            print(f"  peer price batch failed: {e}")
    if not closes:
        return df
    px = pd.concat(closes, axis=1).ffill()
    px = px.loc[:, ~px.columns.duplicated()]
    last = px.iloc[-1]

    def ret(days: int) -> pd.Series:
        idx = px.index[-1] - pd.Timedelta(days=days)
        base = px[px.index <= idx]
        return last / base.iloc[-1] - 1 if not base.empty else pd.Series(dtype=float)

    mom = pd.DataFrame({"price": last, "r3m": ret(91), "r6m": ret(182), "r12m": ret(364),
                        "vs_200d": last / px.tail(200).mean() - 1})
    return df.merge(mom, left_on="ticker", right_index=True, how="left")


def derive_metrics(df: pd.DataFrame) -> pd.DataFrame:
    """Compute the ratio metrics used for grading. Valuation ratios with a non-positive
    denominator become +inf (worst), so loss-makers rank as most expensive."""
    d = df.copy()
    for c in ["ttm_revenue", "ttm_gross_profit", "ttm_cost_of_revenue", "ttm_op_income", "ttm_net_income", "ttm_eps",
              "ttm_revenue_prev", "ttm_eps_prev", "ttm_op_income_prev", "a_ocf", "a_capex", "a_da",
              "a_ocf_prev", "a_capex_prev", "a_revenue_annual", "equity", "assets", "cash",
              "lt_debt_total", "lt_debt_noncurrent", "lt_debt_current", "shares", "price",
              "r3m", "r6m", "r12m", "vs_200d"]:
        if c not in d:
            d[c] = np.nan
    debt = d["lt_debt_total"].fillna(d["lt_debt_noncurrent"].fillna(0) + d["lt_debt_current"].fillna(0))
    d["mcap"] = d["price"] * d["shares"]
    d["fcf"] = d["a_ocf"] - d["a_capex"].fillna(0)
    d["fcf_prev"] = d["a_ocf_prev"] - d["a_capex_prev"].fillna(0)
    d["ebitda"] = d["ttm_op_income"] + d["a_da"]
    ev = d["mcap"] + debt - d["cash"].fillna(0)

    def val(num, den):
        r = num / den
        return r.where(den > 0, np.inf).where(num.notna() & den.notna())

    d["pe"] = val(d["price"], d["ttm_eps"])
    d["ps"] = val(d["mcap"], d["ttm_revenue"])
    d["pfcf"] = val(d["mcap"], d["fcf"])
    d["ev_ebitda"] = val(ev, d["ebitda"])
    d["pb"] = val(d["mcap"], d["equity"])

    def growth(cur, prev):
        return ((cur - prev) / prev.abs()).where(prev.abs() > 0)

    d["rev_growth"] = growth(d["ttm_revenue"], d["ttm_revenue_prev"])
    d["eps_growth"] = growth(d["ttm_eps"], d["ttm_eps_prev"])
    d["op_growth"] = growth(d["ttm_op_income"], d["ttm_op_income_prev"])
    d["fcf_growth"] = growth(d["fcf"], d["fcf_prev"])

    rev = d["ttm_revenue"].where(d["ttm_revenue"] > 0)
    gross = d["ttm_gross_profit"].fillna(d["ttm_revenue"] - d["ttm_cost_of_revenue"])
    d["gross_margin"] = gross / rev
    d["op_margin"] = d["ttm_op_income"] / rev
    d["net_margin"] = d["ttm_net_income"] / rev
    d["fcf_margin"] = d["fcf"] / d["a_revenue_annual"].where(d["a_revenue_annual"] > 0)
    d["roe"] = d["ttm_net_income"] / d["equity"].where(d["equity"] > 0)
    d["roa"] = d["ttm_net_income"] / d["assets"].where(d["assets"] > 0)

    # Cash-flow / EBITDA / margin metrics are not meaningful for banks and insurers.
    fin = d["sector"] == "Financials"
    d.loc[fin, ["pfcf", "ev_ebitda", "gross_margin", "op_margin", "fcf_margin", "fcf_growth", "op_growth"]] = np.nan
    return d
