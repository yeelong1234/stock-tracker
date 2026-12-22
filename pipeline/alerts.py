"""Rules-based "possible buying point" check for one watchlist row.

Three checks are required, and at least one of the two supporting checks:
  required    trend    price above the 200-day average (avoids catching a falling stock)
  required    quality  quant score of at least MIN_QUANT
  required    entry    just above support, at the 50-day average in an uptrend, or RSI pulled back
  supporting  value    P/E below the stock's own 5-year median
  supporting  momentum MACD above its signal line
All five passing is a "Strong" match.
"""
from __future__ import annotations

MIN_QUANT = 3.0
NEAR_SUPPORT = 0.03   # up to 3% above support
NEAR_MA50 = 0.02      # within 2% of the 50-day average
PULLBACK_RSI = 35


def entry_reasons(row: dict) -> list[str]:
    price, support = row.get("price"), row.get("t_support")
    ma50, rsi = row.get("t_vs_sma50"), row.get("t_rsi14")
    out = []
    if price and support and 0 <= price / support - 1 <= NEAR_SUPPORT:
        out.append(f"{(price / support - 1) * 100:.1f}% above support at ${support:,.2f}")
    if row.get("t_trend") == "Uptrend" and ma50 is not None and abs(ma50) <= NEAR_MA50:
        out.append("pulled back to its 50-day average")
    if rsi is not None and rsi <= PULLBACK_RSI:
        out.append(f"RSI {rsi:.0f}, near oversold")
    return out


def evaluate(row: dict, previous: dict | None = None) -> dict | None:
    """Return the alert for a summary row, or None. `previous` is its last alert, if any."""
    ma200, quant = row.get("t_vs_sma200"), row.get("quant_score")
    entry = entry_reasons(row)
    if ma200 is None or ma200 <= 0 or quant is None or quant < MIN_QUANT or not entry:
        return None
    pe, median = row.get("pe"), row.get("pe_5y_median")
    value = bool(pe and median and 0 < pe < median)
    momentum = row.get("t_macd_state") == "Bullish"
    if not (value or momentum):
        return None
    checks = [
        {"name": "Entry", "ok": True, "text": "; ".join(entry)},
        {"name": "Trend", "ok": True, "text": f"{ma200 * 100:.1f}% above its 200-day average"},
        {"name": "Quality", "ok": True, "text": f"quant score {quant:.2f} of 5"},
        {"name": "Value", "ok": value,
         "text": f"P/E {pe:.1f} vs 5-year median {median:.1f}" if pe and median else "no P/E history to compare"},
        {"name": "Momentum", "ok": momentum, "text": f"MACD {'bullish' if momentum else 'still bearish'}"},
    ]
    return {"strong": value and momentum, "passed": sum(c["ok"] for c in checks), "checks": checks,
            "since": (previous or {}).get("since") or row.get("as_of")}
