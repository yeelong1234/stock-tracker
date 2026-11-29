// Stock detail page: price, valuation history and fundamentals charts.
const T = new URLSearchParams(location.search).get("t")?.toUpperCase();
const state = { years: 5, period: "t", tab: "valuation" };
let D = null;
let charts = [];

// Metric catalog. Daily metrics use the `daily` series; fundamentals pick a key per period.
const DAILY = (key, title, f) => ({ src: "daily", key, title, f, type: "line", median: true });
const FUND = (keys, title, f, type = "bar") => ({ src: "fund", keys, title, f, type });
const TABS = {
  valuation: [
    DAILY("pe", "P/E (TTM)", fmt.x), DAILY("ps", "Price / Sales", fmt.x),
    DAILY("pfcf", "Price / FCF", fmt.x), DAILY("ev_ebitda", "EV / EBITDA", fmt.x),
    DAILY("pb", "Price / Book", fmt.x), DAILY("div_yield", "Dividend yield", v => fmt.pct(v, 2)),
    DAILY("mcap", "Market cap", fmt.money),
    { src: "snap", key: "forward_pe", title: "Forward P/E (daily snapshots)", f: fmt.x, type: "line" },
  ],
  profit: [
    FUND({ q: "revenue", t: "ttm_revenue", a: "revenue" }, "Revenue", fmt.money),
    FUND({ q: "gross_profit", t: "ttm_gross_profit", a: "gross_profit" }, "Gross profit", fmt.money),
    FUND({ q: "op_income", t: "ttm_op_income", a: "op_income" }, "Operating income", fmt.money),
    FUND({ q: "net_income", t: "ttm_net_income", a: "net_income" }, "Net income", fmt.money),
    FUND({ q: "eps", t: "ttm_eps", a: "eps" }, "EPS (diluted)", v => fmt.price(v)),
    FUND({ q: "ocf", t: "ttm_ocf", a: "ocf" }, "Operating cash flow", fmt.money),
    FUND({ q: "capex", t: "ttm_capex", a: "capex" }, "Capex", fmt.money),
    FUND({ q: "fcf", t: "ttm_fcf", a: "fcf" }, "Free cash flow", fmt.money),
    FUND({ q: "ebitda", t: "ttm_ebitda", a: "ebitda" }, "EBITDA", fmt.money),
    FUND({ q: "gross_margin", t: "gross_margin", a: "gross_margin" }, "Gross margin", fmt.pct, "line"),
    FUND({ q: "op_margin", t: "op_margin", a: "op_margin" }, "Operating margin", fmt.pct, "line"),
    FUND({ q: "net_margin", t: "net_margin", a: "net_margin" }, "Net margin", fmt.pct, "line"),
    FUND({ q: "fcf_margin", t: "fcf_margin", a: "fcf_margin" }, "FCF margin", fmt.pct, "line"),
    FUND({ q: "roe", t: "roe", a: "roe" }, "Return on equity", fmt.pct, "line"),
    FUND({ q: "roic", t: "roic" }, "Return on invested capital", fmt.pct, "line"),
  ],
  growth: [
    FUND({ q: "revenue_yoy", t: "ttm_revenue_yoy", a: "revenue_yoy" }, "Revenue growth (YoY)", v => fmt.signedPct(v, 1)),
    FUND({ q: "eps_yoy", t: "ttm_eps_yoy", a: "eps_yoy" }, "EPS growth (YoY)", v => fmt.signedPct(v, 1)),
    FUND({ q: "fcf_yoy", t: "ttm_fcf_yoy", a: "fcf_yoy" }, "FCF growth (YoY)", v => fmt.signedPct(v, 1)),
    FUND({ q: "revenue_qoq", t: "revenue_qoq" }, "Revenue growth (QoQ)", v => fmt.signedPct(v, 1)),
    FUND({ q: "eps_qoq", t: "eps_qoq" }, "EPS growth (QoQ)", v => fmt.signedPct(v, 1)),
    FUND({ q: "shares_yoy", t: "shares_yoy" }, "Share count change (YoY)", v => fmt.signedPct(v, 1)),
  ],
  balance: [
    FUND({ q: "cash", t: "cash", a: "cash" }, "Cash & equivalents", fmt.money),
    FUND({ q: "debt", t: "debt", a: "debt" }, "Total debt", fmt.money),
    FUND({ q: "net_debt", t: "net_debt", a: "net_debt" }, "Net debt (debt − cash)", fmt.money),
    FUND({ q: "equity", t: "equity", a: "equity" }, "Shareholders' equity", fmt.money),
    FUND({ q: "debt_to_equity", t: "debt_to_equity", a: "debt_to_equity" }, "Debt / equity", v => fmt.num(v), "line"),
    FUND({ q: "current_ratio", t: "current_ratio", a: "current_ratio" }, "Current ratio", v => fmt.num(v), "line"),
    FUND({ q: "shares", t: "shares", a: "shares" }, "Shares outstanding", fmt.count, "line"),
    FUND({ q: "buybacks", t: "ttm_buybacks", a: "buybacks" }, "Share buybacks", fmt.money),
    FUND({ q: "dividends", t: "ttm_dividends", a: "dividends" }, "Dividends paid", fmt.money),
  ],
};
const PERIOD_NAME = { q: "quarterly", t: "TTM", a: "annual" };

function cutoff() {
  if (!state.years) return "0000";
  const d = new Date(D.quote.as_of);
  d.setFullYear(d.getFullYear() - state.years);
  return d.toISOString().slice(0, 10);
}

function series(m) {
  const from = cutoff();
  let dates, vals;
  if (m.src === "daily") { dates = D.daily.date; vals = D.daily[m.key]; }
  else if (m.src === "snap") { dates = D.snapshots.date || []; vals = D.snapshots[m.key] || []; }
  else {
    const key = m.keys[state.period];
    const tbl = state.period === "a" ? D.annual : D.quarterly;
    if (!key || !tbl[key]) return null;
    dates = tbl.end; vals = tbl[key];
  }
  if (!vals) return null;
  const out = { labels: [], values: [] };
  dates.forEach((d, i) => { if (d >= from) { out.labels.push(d); out.values.push(vals[i] ?? null); } });
  // Trim leading nulls so charts start where data starts.
  const first = out.values.findIndex(v => v != null);
  if (first < 0) return null;
  out.labels = out.labels.slice(first); out.values = out.values.slice(first);
  return out;
}

function median(arr) {
  const a = arr.filter(v => v != null).sort((x, y) => x - y);
  if (!a.length) return null;
  const mid = Math.floor(a.length / 2);
  return a.length % 2 ? a[mid] : (a[mid - 1] + a[mid]) / 2;
}

// Daily data is weekly before the last 2 years; thin to one point per week so the
// median weights every period equally.
function weekly(s) {
  const out = []; let lastT = -Infinity;
  s.labels.forEach((d, i) => { const t = Date.parse(d); if (t - lastT >= 6.5 * 864e5) { out.push(s.values[i]); lastT = t; } });
  return out;
}

function baseOptions(f, labels) {
  const grid = cssVar("--grid"), text = cssVar("--text-2"), axis = cssVar("--axis");
  return {
    responsive: true, maintainAspectRatio: false, animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: cssVar("--surface"), titleColor: cssVar("--text"), bodyColor: cssVar("--text"),
        borderColor: cssVar("--border"), borderWidth: 1, padding: 8, displayColors: true, boxPadding: 4,
        callbacks: { label: c => ` ${c.dataset.label}: ${f(c.parsed.y)}` },
      },
    },
    scales: {
      x: {
        grid: { display: false }, border: { color: axis },
        ticks: { color: text, maxRotation: 0, autoSkip: true, maxTicksLimit: 6,
          callback: (v, i) => { const l = labels[i]; return l ? l.slice(0, 7) : ""; } },
      },
      y: { grid: { color: grid }, border: { display: false }, ticks: { color: text, maxTicksLimit: 5, callback: v => f(v) } },
    },
  };
}

function drawChart(canvas, m, s, opts = {}) {
  const color = cssVar("--series-1");
  const datasets = [{
    label: m.title, data: s.values, borderColor: color, backgroundColor: color,
    borderWidth: 2, pointRadius: m.type === "line" && s.values.length < 40 ? 3 : 0, pointHoverRadius: 5,
    spanGaps: m.src !== "fund", borderRadius: 4, maxBarThickness: 18, categoryPercentage: 0.85, barPercentage: 0.9,
  }];
  if (opts.median != null) {
    datasets.push({ type: "line", label: "Median (range)", data: s.values.map(() => opts.median),
      borderColor: cssVar("--muted"), borderDash: [5, 4], borderWidth: 1.5, pointRadius: 0, pointHoverRadius: 0 });
  }
  const c = new Chart(canvas, { type: m.type, data: { labels: s.labels, datasets }, options: baseOptions(m.f, s.labels) });
  charts.push(c);
}

function card(m, wide) {
  const el = document.createElement("div");
  el.className = "card chart" + (wide ? " wide" : "");
  const s = series(m);
  const last = s ? [...s.values].reverse().find(v => v != null) : null;
  const med = s && m.median ? median(weekly(s)) : null;
  const sub = m.src === "fund" ? ` · ${PERIOD_NAME[state.period]}` : "";
  el.innerHTML = `<h3>${esc(m.title)}</h3>
    <div class="now">${s ? `Latest <b>${m.f(last)}</b>${med != null ? ` · median ${m.f(med)}` : ""}${sub}` : ""}</div>
    ${s && s.values.length > 1 ? `<div class="box"><canvas aria-label="${esc(m.title)} chart" role="img"></canvas></div>`
      : `<div class="empty">${m.src === "snap" ? "Builds up as the daily update runs" : "No data for this period"}</div>`}`;
  return { el, s, med };
}

function renderCharts() {
  charts.forEach(c => c.destroy()); charts = [];
  // Price
  const pc = document.getElementById("price-card");
  pc.innerHTML = "";
  const pm = { src: "daily", key: "price", title: "Share price", f: fmt.price, type: "line" };
  const p = card(pm, true);
  pc.replaceWith(p.el); p.el.id = "price-card";
  if (p.s && p.s.values.length > 1) drawChart(p.el.querySelector("canvas"), pm, p.s);

  const box = document.getElementById("charts");
  box.innerHTML = "";
  for (const m of TABS[state.tab]) {
    const c = card(m, false);
    box.appendChild(c.el);
    const cv = c.el.querySelector("canvas");
    if (cv) drawChart(cv, m, c.s, { median: c.med });
  }
  renderTable();
}

function renderTable() {
  const metrics = TABS[state.tab].filter(m => m.src !== "snap");
  let cols, valueAt;
  if (state.tab === "valuation") {
    // Valuation at each quarter end (latest daily value on or before that date).
    const ends = (D.quarterly.end || []).slice(-12);
    cols = ends;
    valueAt = (m, end) => {
      const dates = D.daily.date; let idx = -1;
      for (let i = 0; i < dates.length && dates[i] <= end; i++) idx = i;
      return idx >= 0 ? D.daily[m.key][idx] : null;
    };
  } else {
    const tbl = state.period === "a" ? D.annual : D.quarterly;
    cols = (tbl.end || []).slice(-12);
    valueAt = (m, end) => {
      const key = m.keys[state.period]; if (!key || !tbl[key]) return null;
      return tbl[key][tbl.end.indexOf(end)];
    };
  }
  const html = `<table><thead><tr><th>Metric</th>${cols.map(c => `<th>${c.slice(0, 7)}</th>`).join("")}</tr></thead>
    <tbody>${metrics.map(m => `<tr><td>${esc(m.title)}</td>${cols.map(c => `<td>${m.f(valueAt(m, c))}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  document.getElementById("data-table").innerHTML = cols.length ? html : `<p class="muted">No fundamentals available.</p>`;
}

function renderHeader() {
  const q = D.quote, L = D.latest, s5 = D.stats5y || {};
  document.title = `${D.ticker} · Stock Detail`;
  document.getElementById("hero").innerHTML = `
    <div><h1>${esc(D.name)} <span class="muted">${esc(D.ticker)}</span></h1>
      <div class="sub">${esc([D.sector, D.industry].filter(Boolean).join(" · "))}</div></div>
    <div style="text-align:right"><div class="price">${fmt.price(q.price)}</div>
      <div class="${signClass(q.change_pct)}">${arrow(q.change_pct)}${fmt.signedPct(q.change_pct)} <span class="muted">· close ${esc(q.as_of)}</span></div></div>`;
  document.getElementById("flags").innerHTML = (D.flags || []).map(f => `<span class="flag">⚠ ${esc(f)}</span>`).join("");
  const vs = (v, k) => s5[k]?.median != null && v != null ? `5y median ${fmt.x(s5[k].median)}` : "";
  const tiles = [
    ["P/E (TTM)", fmt.x(L.pe), vs(L.pe, "pe")],
    ["Forward P/E", fmt.x(q.forward_pe), q.forward_eps != null ? `fwd EPS ${fmt.price(q.forward_eps)}` : ""],
    ["P/FCF", fmt.x(L.pfcf), vs(L.pfcf, "pfcf")],
    ["EV/EBITDA", fmt.x(L.ev_ebitda), vs(L.ev_ebitda, "ev_ebitda")],
    ["Market cap", fmt.money(L.mcap), `EV ${fmt.money(L.ev)}`],
    ["FCF (TTM)", fmt.money(L.ttm_fcf), `margin ${fmt.pct(L.fcf_margin)}`],
    ["Revenue growth", fmt.signedPct(L.ttm_revenue_yoy, 1), "TTM vs year ago"],
    ["ROIC", fmt.pct(L.roic), `ROE ${fmt.pct(L.roe)}`],
    ["Net debt", fmt.money(L.net_debt), `D/E ${fmt.num(L.debt_to_equity)}`],
    ["Analyst target", fmt.price(q.target_price), q.recommendation ? esc(q.recommendation) : ""],
  ];
  document.getElementById("tiles").innerHTML = tiles.map(([l, v, c]) =>
    `<div class="card tile"><div class="lbl">${l}</div><div class="val">${v}</div><div class="ctx">${c}</div></div>`).join("");
  document.getElementById("foot").innerHTML =
    `Fundamentals as of last SEC filing ${esc(L.last_filed || "–")} (quarter ended ${esc(L.last_quarter || "–")}). ` +
    `Prices from ${esc(D.price_source)}. Data updated ${esc(D.updated)}. Not investment advice.`;
}

function bindSeg(id, attr, onPick) {
  const el = document.getElementById(id);
  el.addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    el.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
    onPick(b.dataset[attr]);
  });
}

bindSeg("range", "y", y => { state.years = Number(y); renderCharts(); });
bindSeg("period", "p", p => { state.period = p; renderCharts(); });
document.getElementById("tabs").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  document.querySelectorAll("#tabs button").forEach(x => x.setAttribute("aria-selected", String(x === b)));
  state.tab = b.dataset.tab;
  try { localStorage.setItem("st-tab", state.tab); } catch (err) { /* ignore */ }
  renderCharts();
});
initThemeToggle(document.getElementById("theme"));
document.addEventListener("themechange", () => D && renderCharts());

try {
  const saved = localStorage.getItem("st-tab");
  if (saved && TABS[saved]) {
    state.tab = saved;
    document.querySelectorAll("#tabs button").forEach(x => x.setAttribute("aria-selected", String(x.dataset.tab === saved)));
  }
} catch (err) { /* ignore */ }

if (!T) document.getElementById("hero").textContent = "No ticker given.";
else fetch(`data/${encodeURIComponent(T)}.json`, { cache: "no-cache" })
  .then(r => { if (!r.ok) throw new Error(); return r.json(); })
  .then(d => { D = d; renderHeader(); renderCharts(); })
  .catch(() => { document.getElementById("hero").innerHTML = `<span>No data for ${esc(T)}. Is it on the watchlist?</span>`; });
