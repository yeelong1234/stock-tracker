# Stock Watchlist

A personal, Seeking-Alpha-style tracker for the US stocks you choose. It updates itself every weekday and is hosted free on GitHub Pages.

- **Watchlist page**: a sortable table with price, day change, P/E, forward P/E, 5-year median P/E, P/FCF, EV/EBITDA, FCF margin, revenue growth, ROIC, net debt and dividend yield.
- **Index cards**: Dow Jones, S&P 500 and Nasdaq Composite at the top of the watchlist, with the level, day change and a 3-month trend line.
- **Stock page**: price history and history charts for every metric, with 1Y/3Y/5Y/10Y/Max ranges and Quarterly/TTM/Annual views. Metrics are grouped into four tabs:
  - **Valuation**: P/E, P/S, P/FCF, EV/EBITDA, P/B, dividend yield, market cap, forward P/E
  - **Cash flow & profit**: revenue, gross profit, operating income, net income, EPS, OCF, capex, FCF, EBITDA, margins, ROE, ROIC
  - **Growth**: YoY and QoQ growth, share-count change
  - **Balance sheet**: cash, debt, net debt, equity, D/E, current ratio, shares, buybacks, dividends

## Quant grades
Each stock gets an A+ to F grade for five factors, plus an overall score from 1 to 5. The scores map to labels from Very weak to Very strong.

| Factor | Metrics | How it's graded |
|---|---|---|
| Valuation | P/E, P/S, P/FCF, EV/EBITDA, P/B | Cheaper than sector peers grades higher. Loss-makers rank as most expensive. |
| Growth | Revenue, EPS and operating income growth (TTM YoY); FCF growth (fiscal year) | Faster than sector peers grades higher. |
| Profitability | Gross, operating, net and FCF margin; ROE; ROA | Higher than sector peers grades higher. |
| Momentum | 3-, 6- and 12-month return; price vs 200-day average | Stronger than sector peers grades higher. |
| EPS revisions | 90-day change in analyst EPS estimates; up vs down revisions | Absolute scale, from Yahoo. |

How the grading works:
- **Peers** are the ~1,500 largest US-GAAP SEC filers plus your watchlist. Each company's sector comes from its SEC SIC code, and the codes are cached in `pipeline/cache/sic.json`.
- **Metric grade:** each metric becomes a percentile rank within the sector, and that rank maps to a grade (A+ ≥ 92nd percentile … F < 8th).
- **Factor grade:** the average of its metric ranks.
- **Overall score:** 1 + 4 × the average of the factor ranks.
- **Banks and insurers** skip FCF, EBITDA and margin metrics.
- These grades are rules-based and relative to each sector. They aren't investment advice.

## Buying-point alerts
When you open the watchlist, a pop-up lists the stocks that look like a possible buying point. The **Buy alerts** button reopens it, and those stocks carry a **Buy zone** tag in the table.

| Check | Rule | |
|---|---|---|
| Trend | Price above the 200-day average | Required |
| Quality | Quant score of 3.0 or more | Required |
| Entry | Within 3% above support, or within 2% of the 50-day average in an uptrend, or RSI of 35 or less | Required |
| Value | P/E below the stock's own 5-year median | At least one of these two |
| Momentum | MACD above its signal line | At least one of these two |

A stock that passes all five is a **Strong match**. The thresholds are at the top of `pipeline/alerts.py`. Stocks without a quant score or 200 days of prices can't trigger an alert. This is a rules-based screen on closing prices, not investment advice.

**How well does it work?** A check in December 2026 on about four years of this watchlist's prices (weekly samples, without the quant rule, which has no history) found no clear edge: the average return over the next three months was 8.6% after an alert and 9.8% across all days. Treat an alert as a prompt to research the stock.

## Technical tab
The Technical tab draws 5 years of daily candlesticks using [Lightweight Charts](https://github.com/tradingview/lightweight-charts).

**On the chart**
- **Moving averages:** MA20, MA50 and MA200.
- **Bollinger Bands:** 20-day, 2 standard deviations.
- **Volume** bars.
- **RSI(14)** and **MACD(12,26,9)** panels below the chart, synced to the same time range.
- **Display options:** log scale, and red = up colours if you prefer that convention.

**Support / resistance**
- Swing highs and lows from the last year (the highest or lowest point within ±5 days) are grouped when they're within 1.5% of each other.
- The strongest nearby levels are drawn on the chart. The `×n` label is the number of touches.

**Chip distribution (筹码分布)** estimates the price at which today's shares were last bought.
- Each day, a share of the holdings equal to the turnover rate (volume ÷ float) changes hands. That day's volume is spread across its high–low range.
- The panel shows the % of holders in profit (获利比例), the average cost, and the 70% and 90% cost ranges with how concentrated they are.
- Hover the chart to see the distribution on any past day.

**Volume profile:** total volume traded at each price over the visible range. The point of control is the most-traded price.

**Signals table:** trend (price vs MA50/MA200), last golden or death cross, RSI and MACD state, nearest support/resistance, distance from the 52-week high and low, and ATR volatility.

## Add, remove and group stocks
Edit [`watchlist.txt`](watchlist.txt) on github.com (the pencil icon) and commit. The site refreshes in about 5 minutes.

```
[Big Tech]
AAPL
MSFT

[Dividend]
KO
MSFT      # a ticker can be in more than one group
```

- A line like `[Group name]` starts a group. The tickers below it belong to that group until the next `[...]` line.
- Groups appear on the watchlist in the same order as in the file.
- Each group can be collapsed, and its header shows the average day change, the number of stocks up and down, and the average quant score.
- **Group by** switches between your groups, sectors, or one flat list.

The table keeps only the key columns:
- Price and day change
- 52-week range
- Market cap
- P/E and forward P/E
- Quant score
- Trend

Click a row to expand its details: valuation, growth & quality, quant grades, and technicals. Click the ticker to open the full analysis page. On a phone, the 52-week range, market cap and trend columns are hidden.

## One-time setup
1. Create a **public** GitHub repository and push this folder to it.
2. **Settings → Secrets and variables → Actions → New repository secret**:
   - Name: `SEC_USER_AGENT`
   - Value: an app name plus your contact email, e.g. `MyStockTracker you@example.com`.
   - The SEC requires this header for automated access.
3. **Settings → Pages → Build and deployment → Source: GitHub Actions**.
4. **Actions → Update stock data → Run workflow**.
   - Your site is then at `https://<your-username>.github.io/<repo-name>/`.

After that, the workflow runs every weekday at 22:30 UTC, after the US market close.

## Run locally
```bash
pip install -r pipeline/requirements.txt
python pipeline/build.py            # whole watchlist
python pipeline/build.py AAPL MSFT  # just these
python -m http.server -d site 8000  # then open http://localhost:8000
```

## Where the numbers come from
- **Prices**: Yahoo Finance via `yfinance`, split-adjusted. If Yahoo fails, the pipeline falls back to Stooq. Forward P/E and the analyst target also come from Yahoo.
- **Fundamentals**: SEC EDGAR XBRL "company facts", from 10-K and 10-Q filings back to about 2009.
  - Q4 is derived as the full year minus 9 months.
  - Cash-flow quarters are derived from the year-to-date figures.
- **TTM** is the sum of the last 4 reported quarters.
- **Historical ratios**: each day's price is paired with the fundamentals that had been *filed* by that day, so there is no look-ahead.
  - Market cap = price × shares outstanding.
  - EV = market cap + debt − cash.
  - ROIC ≈ TTM operating income × (1 − 21%) / (debt + equity − cash).
- **Forward P/E** has no free history source, so it's saved every day to `site/data/snapshots/` and the history builds up from now on.

## Known limitations
- The fundamentals update when the 10-Q/10-K is filed with the SEC. That's usually a few days to a few weeks after the earnings press release, so P/E can differ slightly from Yahoo's for a while.
- Foreign filers (20-F/IFRS, e.g. TSM, ASML) get prices only. They're flagged on the page.
- Banks and insurers: P/FCF and EV/EBITDA are hidden because they aren't meaningful for financials.
- A company that changes its XBRL tags can have gaps in individual metrics.
- This is for personal research only, not investment advice.
