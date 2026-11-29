"""SEC EDGAR fundamentals: ticker->CIK lookup and XBRL companyfacts extraction.

Produces per-concept quarterly flow series (derived from 10-Q/10-K duration facts,
including YTD subtraction so Q4 = FY - 9M) and point-in-time balance-sheet series.
Every value carries `known`: the first date it was publicly filed, so valuation
history can be joined without look-ahead bias.
"""
from __future__ import annotations

import os
import time
from datetime import date

import requests

UA = os.environ.get("SEC_USER_AGENT") or "PersonalStockTracker contact@example.com"
_session = requests.Session()
_session.headers.update({"User-Agent": UA, "Accept-Encoding": "gzip, deflate"})
_last = [0.0]

FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A", "10-KT", "10-QT"}

# Flow (duration) concepts: metric -> list of XBRL tags in priority order.
FLOWS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
                "SalesRevenueGoodsNet", "RevenuesNetOfInterestExpense"],
    "gross_profit": ["GrossProfit"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
    "op_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsForCapitalImprovements"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
           "DepreciationAmortizationAndAccretionNet", "Depreciation"],
    "dividends": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}

# Instant (balance sheet) concepts.
INSTANTS = {
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"],
    "st_investments": ["MarketableSecuritiesCurrent", "ShortTermInvestments",
                       "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "lt_debt_total": ["LongTermDebt", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities"],
    "lt_debt_noncurrent": ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"],
    "lt_debt_current": ["LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"],
    "st_borrowings": ["ShortTermBorrowings", "CommercialPaper"],
    "equity": ["StockholdersEquity",
               "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "assets": ["Assets"],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
}

PER_SHARE = {"eps"}
SHARE_COUNTS = {"diluted_shares", "shares_outstanding"}


def _get(url: str) -> requests.Response:
    # SEC fair-access policy: max 10 requests/second.
    wait = 0.15 - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    for attempt in range(4):
        r = _session.get(url, timeout=60)
        _last[0] = time.time()
        if r.status_code == 200:
            return r
        if r.status_code in (429, 500, 502, 503):
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
    r.raise_for_status()
    return r


_ticker_map: dict | None = None


def ticker_map() -> dict:
    """Ticker -> {cik, name}. SEC uses '-' for class shares (BRK-B)."""
    global _ticker_map
    if _ticker_map is None:
        data = _get("https://www.sec.gov/files/company_tickers.json").json()
        _ticker_map = {}
        for row in data.values():
            _ticker_map[row["ticker"].upper()] = {"cik": int(row["cik_str"]), "name": row["title"]}
    return _ticker_map


def lookup(ticker: str) -> dict | None:
    m = ticker_map()
    t = ticker.upper()
    return m.get(t) or m.get(t.replace(".", "-")) or m.get(t.replace("-", "."))


def company_facts(cik: int) -> dict:
    return _get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json").json()


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _facts(taxonomy: dict, tag: str) -> list[dict]:
    node = taxonomy.get(tag)
    if not node:
        return []
    units = node["units"]
    unit = "USD" if "USD" in units else ("USD/shares" if "USD/shares" in units else
                                         ("shares" if "shares" in units else next(iter(units))))
    return [f for f in units[unit] if f.get("form") in FORMS]


def _flow_quarters(facts: list[dict]) -> dict[date, dict]:
    """Return {quarter_end: {start, end, val, known, filed}} from duration facts."""
    # Collapse to one value per (start, end): latest filing value, earliest filed date.
    per: dict[tuple, dict] = {}
    for f in facts:
        if "start" not in f:
            continue
        k = (_d(f["start"]), _d(f["end"]))
        filed = _d(f["filed"])
        cur = per.get(k)
        if cur is None:
            per[k] = {"val": f["val"], "known": filed, "filed": filed}
        else:
            if filed > cur["filed"]:
                cur["val"], cur["filed"] = f["val"], filed
            cur["known"] = min(cur["known"], filed)

    quarters: dict[date, dict] = {}
    # 1) Direct quarterly facts.
    for (s, e), v in per.items():
        if 75 <= (e - s).days <= 105:
            quarters[e] = {"start": s, "end": e, **v}
    # 2) Derive quarters from YTD / annual by subtracting the previous YTD with the same start.
    by_start: dict[date, list] = {}
    for (s, e), v in per.items():
        by_start.setdefault(s, []).append((e, v))
    for s, lst in by_start.items():
        lst.sort(key=lambda x: x[0])
        for i in range(1, len(lst)):
            e, v = lst[i]
            pe, pv = lst[i - 1]
            gap = (e - pe).days
            if 75 <= gap <= 105 and e not in quarters and (e - s).days > 105:
                quarters[e] = {"start": pe, "end": e, "val": v["val"] - pv["val"],
                               "known": max(v["known"], pv["known"]), "filed": v["filed"]}
    return quarters


def _flow_annual(facts: list[dict]) -> dict[date, dict]:
    out: dict[date, dict] = {}
    for f in facts:
        if "start" not in f:
            continue
        s, e = _d(f["start"]), _d(f["end"])
        if not 340 <= (e - s).days <= 380:
            continue
        filed = _d(f["filed"])
        cur = out.get(e)
        if cur is None or filed > cur["filed"]:
            out[e] = {"start": s, "end": e, "val": f["val"], "filed": filed,
                      "known": min(filed, cur["known"]) if cur else filed, "fy": f.get("fy")}
        else:
            cur["known"] = min(cur["known"], filed)
    return out


def _instants(facts: list[dict]) -> dict[date, dict]:
    out: dict[date, dict] = {}
    for f in facts:
        if "start" in f:
            continue
        e, filed = _d(f["end"]), _d(f["filed"])
        cur = out.get(e)
        if cur is None:
            out[e] = {"end": e, "val": f["val"], "known": filed, "filed": filed}
        else:
            if filed > cur["filed"]:
                cur["val"], cur["filed"] = f["val"], filed
            cur["known"] = min(cur["known"], filed)
    return out


def _merge(series_list: list[dict]) -> dict:
    """Combine tag fallbacks: earlier tags win for any period they cover."""
    out: dict = {}
    for s in reversed(series_list):
        out.update(s)
    return out


def extract(cf: dict) -> dict:
    """Return {'quarterly': {metric: {end: rec}}, 'annual': {...}, 'instant': {...}, 'taxonomy': str}."""
    facts = cf.get("facts", {})
    gaap = facts.get("us-gaap")
    result = {"quarterly": {}, "annual": {}, "instant": {}, "taxonomy": "us-gaap" if gaap else
              ("ifrs-full" if "ifrs-full" in facts else "none")}
    if not gaap:
        return result
    for metric, tags in FLOWS.items():
        q = [_flow_quarters(_facts(gaap, t)) for t in tags]
        a = [_flow_annual(_facts(gaap, t)) for t in tags]
        result["quarterly"][metric] = _merge(q)
        result["annual"][metric] = _merge(a)
    for metric, tags in INSTANTS.items():
        result["instant"][metric] = _merge([_instants(_facts(gaap, t)) for t in tags])
    dei = facts.get("dei", {})
    result["instant"]["shares_outstanding"] = _instants(_facts(dei, "EntityCommonStockSharesOutstanding"))
    return result
