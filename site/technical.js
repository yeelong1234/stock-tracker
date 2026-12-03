// Technical tab: candlesticks, MAs, Bollinger, volume, RSI, MACD, support/resistance,
// chip distribution (筹码分布, cost distribution) and volume profile.
const TECH = {
  data: null, charts: [], opts: null,
  defaults: { ma20: true, ma50: true, ma200: true, boll: false, levels: true, overlay: "chips", redUp: false, log: true },
};
(function loadOpts() {
  TECH.opts = { ...TECH.defaults };
  try { Object.assign(TECH.opts, JSON.parse(localStorage.getItem("st-tech") || "{}")); } catch (e) { /* ignore */ }
})();
function saveTechOpts() { try { localStorage.setItem("st-tech", JSON.stringify(TECH.opts)); } catch (e) { /* ignore */ } }

// ---------- indicator math (mirrors pipeline/technicals.py) ----------
function smaArr(a, n) {
  const out = new Array(a.length).fill(null); let s = 0;
  for (let i = 0; i < a.length; i++) { s += a[i]; if (i >= n) s -= a[i - n]; if (i >= n - 1) out[i] = s / n; }
  return out;
}
function emaArr(a, n) {
  const out = new Array(a.length).fill(null), k = 2 / (n + 1); let e = null;
  for (let i = 0; i < a.length; i++) {
    if (i === n - 1) { e = a.slice(0, n).reduce((x, y) => x + y, 0) / n; out[i] = e; }
    else if (i >= n) { e = a[i] * k + e * (1 - k); out[i] = e; }
  }
  return out;
}
function stdArr(a, n, mean) {
  return a.map((_, i) => {
    if (mean[i] == null) return null;
    let s = 0; for (let j = i - n + 1; j <= i; j++) s += (a[j] - mean[i]) ** 2;
    return Math.sqrt(s / n);
  });
}
function rsiArr(c, n = 14) {
  const out = new Array(c.length).fill(null); let up = 0, dn = 0;
  for (let i = 1; i < c.length; i++) {
    const d = c[i] - c[i - 1], u = Math.max(d, 0), w = Math.max(-d, 0);
    if (i <= n) { up += u / n; dn += w / n; if (i === n) out[i] = dn === 0 ? 100 : 100 - 100 / (1 + up / dn); }
    else { up = (up * (n - 1) + u) / n; dn = (dn * (n - 1) + w) / n; out[i] = dn === 0 ? 100 : 100 - 100 / (1 + up / dn); }
  }
  return out;
}
function macdArr(c) {
  const f = emaArr(c, 12), s = emaArr(c, 26);
  const m = c.map((_, i) => f[i] != null && s[i] != null ? f[i] - s[i] : null);
  const first = m.findIndex(v => v != null);
  const sig = new Array(c.length).fill(null);
  if (first >= 0) emaArr(m.slice(first), 9).forEach((v, i) => { sig[first + i] = v; });
  return { m, sig, hist: m.map((v, i) => v != null && sig[i] != null ? v - sig[i] : null) };
}

// ---------- chip distribution (筹码分布) ----------
// Each day, a fraction of all chips equal to the turnover rate (volume / float) changes hands:
// existing chips decay by that rate and the day's volume is added as a triangular
// distribution over [low, high] peaking at the day's average price.
function chipsUpTo(D, idx, bins = 240) {
  const n = D.c.length, lo = Math.min(...D.l.slice(0, idx + 1).filter(x => x != null));
  const hi = Math.max(...D.h.slice(0, idx + 1).filter(x => x != null));
  const step = (hi - lo) / bins || 1, chips = new Float64Array(bins);
  const float = D.float_shares || 0;
  for (let i = 0; i <= idx && i < n; i++) {
    const l = D.l[i], h = D.h[i], v = D.v[i];
    if (l == null || h == null || !v) continue;
    const turnover = float > 0 ? Math.min(v / float, 1) : 0.01;
    for (let b = 0; b < bins; b++) chips[b] *= (1 - turnover);
    const avg = (D.o[i] + h + l + D.c[i]) / 4;
    const b0 = Math.max(0, Math.floor((l - lo) / step)), b1 = Math.min(bins - 1, Math.floor((h - lo) / step));
    let wsum = 0; const w = [];
    for (let b = b0; b <= b1; b++) {
      const p = lo + (b + 0.5) * step;
      const t = p <= avg ? (avg - l > 0 ? (p - l) / (avg - l) : 1) : (h - avg > 0 ? (h - p) / (h - avg) : 1);
      const x = Math.max(t, 0.05); w.push(x); wsum += x;
    }
    w.forEach((x, k) => { chips[b0 + k] += turnover * x / wsum; });
  }
  const total = chips.reduce((a, b) => a + b, 0) || 1;
  const price = D.c[idx];
  let below = 0, wavg = 0, acc = 0, p5 = null, p15 = null, p85 = null, p95 = null;
  for (let b = 0; b < bins; b++) {
    const p = lo + (b + 0.5) * step, share = chips[b] / total;
    if (p <= price) below += share;
    wavg += p * share; acc += share;
    if (p5 == null && acc >= 0.05) p5 = p;
    if (p15 == null && acc >= 0.15) p15 = p;
    if (p85 == null && acc >= 0.85) p85 = p;
    if (p95 == null && acc >= 0.95) p95 = p;
  }
  return { chips, lo, step, total, price, profit: below, avgCost: wavg,
    r90: [p5, p95], r70: [p15, p85], conc90: (p95 - p5) / (p95 + p5), conc70: (p85 - p15) / (p85 + p15) };
}

function volumeProfile(D, from, to, bins = 60) {
  let lo = Infinity, hi = -Infinity;
  for (let i = from; i <= to; i++) { if (D.l[i] != null) lo = Math.min(lo, D.l[i]); if (D.h[i] != null) hi = Math.max(hi, D.h[i]); }
  const step = (hi - lo) / bins || 1, vol = new Float64Array(bins);
  for (let i = from; i <= to; i++) {
    if (!D.v[i] || D.l[i] == null) continue;
    const b0 = Math.max(0, Math.floor((D.l[i] - lo) / step)), b1 = Math.min(bins - 1, Math.floor((D.h[i] - lo) / step));
    for (let b = b0; b <= b1; b++) vol[b] += D.v[i] / (b1 - b0 + 1);
  }
  let poc = 0; vol.forEach((v, b) => { if (v > vol[poc]) poc = b; });
  return { vol, lo, step, poc: lo + (poc + 0.5) * step };
}

// ---------- rendering ----------
function techColors() {
  const up = TECH.opts.redUp ? cssVar("--down") : cssVar("--up");
  const down = TECH.opts.redUp ? cssVar("--up") : cssVar("--down");
  return { up, down, text: cssVar("--text-2"), grid: cssVar("--grid"), axis: cssVar("--axis"), bg: cssVar("--surface"),
    muted: cssVar("--muted"), ma20: cssVar("--series-1"), ma50: cssVar("--series-2"), ma200: cssVar("--series-7"),
    profit: cssVar("--series-1"), loss: cssVar("--series-2") };
}

function destroyTech() { TECH.charts.forEach(c => { try { c.remove(); } catch (e) { /* ignore */ } }); TECH.charts = []; }

function chartOpts(el, height, C) {
  return {
    height, autoSize: true,
    layout: { background: { type: "solid", color: C.bg }, textColor: C.text, fontSize: 11 },
    grid: { vertLines: { visible: false }, horzLines: { color: C.grid } },
    rightPriceScale: { borderColor: C.axis, minimumWidth: 72 },
    timeScale: { borderColor: C.axis, timeVisible: false },
    crosshair: { mode: 0 },
  };
}

function fmtVol(v) { return v == null ? "–" : v >= 1e9 ? (v / 1e9).toFixed(2) + "B" : v >= 1e6 ? (v / 1e6).toFixed(1) + "M" : v.toLocaleString(); }

function signalRows() {
  const t = D.technical || {};
  const pct = v => fmt.signedPct(v, 1);
  const rows = [
    ["Trend", t.trend ? `${esc(t.trend)}` : "–", "Price vs 50- and 200-day averages"],
    ["Price vs MA20 / MA50 / MA200", `${pct(t.vs_sma20)} / ${pct(t.vs_sma50)} / ${pct(t.vs_sma200)}`, `MA200 ${fmt.price(t.sma200)}`],
    ["Last MA50/200 cross", t.ma_cross ? `${esc(t.ma_cross)}` : "–", t.ma_cross_date || ""],
    ["RSI (14)", t.rsi14 == null ? "–" : `${fmt.num(t.rsi14, 1)} · ${esc(t.rsi_state)}`, "≥70 overbought, ≤30 oversold"],
    ["MACD (12,26,9)", t.macd_state ? `${esc(t.macd_state)}` : "–", `hist ${fmt.num(t.macd_hist)}`],
    ["Nearest support / resistance", `${fmt.price(t.support)} / ${fmt.price(t.resistance)}`, "From clustered swing lows/highs (1y)"],
    ["52-week high / low", `${pct(t.from_high_52w)} / ${pct(t.from_low_52w)}`, `${fmt.price(t.high_52w)} / ${fmt.price(t.low_52w)}`],
    ["Daily volatility (ATR 14)", fmt.pct(t.atr14_pct, 1), "Average true range as % of price"],
  ];
  return `<table><tbody>${rows.map(r => `<tr><td>${r[0]}</td><td><b>${r[1]}</b></td><td class="muted">${r[2]}</td></tr>`).join("")}</tbody></table>`;
}

function renderTechnical(box) {
  destroyTech();
  box.innerHTML = `<div class="card tech-wrap" style="grid-column:1/-1">
    <div class="tech-bar" id="tech-bar"></div>
    <div class="tech-legend" id="tech-legend"></div>
    <div class="tech-main"><div id="tc-main"></div><canvas id="tc-overlay"></canvas></div>
    <div class="tech-chip-info" id="chip-info"></div>
    <div class="tech-sub"><div class="sub-title">RSI (14)</div><div id="tc-rsi"></div></div>
    <div class="tech-sub"><div class="sub-title">MACD (12, 26, 9)</div><div id="tc-macd"></div></div>
  </div>
  <div class="card factor" style="grid-column:1/-1"><div class="factor-head"><h3>Signals</h3></div>${signalRows()}
    <p class="sub">Technical signals describe past price behaviour; they are not predictions or investment advice.</p></div>`;
  if (!window.LightweightCharts) { box.querySelector(".tech-main").innerHTML = `<p class="muted">Chart library failed to load.</p>`; return; }
  const go = d => { TECH.data = d; drawTechnical(); };
  if (TECH.data && TECH.data._t === D.ticker) go(TECH.data);
  else fetch(`data/ohlc/${encodeURIComponent(D.ticker)}.json`, { cache: "no-cache" })
    .then(r => { if (!r.ok) throw new Error(); return r.json(); })
    .then(d => { d._t = D.ticker; go(d); })
    .catch(() => { box.querySelector(".tech-main").innerHTML = `<p class="muted" style="padding:16px">No price data yet. It appears after the next daily update.</p>`; });
}

function drawTechnical() {
  const T = TECH.data, O = TECH.opts, C = techColors(), LW = window.LightweightCharts;
  const bar = document.getElementById("tech-bar");
  const chk = (k, l) => `<label class="chip-toggle"><input type="checkbox" data-k="${k}" ${O[k] ? "checked" : ""}> ${l}</label>`;
  bar.innerHTML = `${chk("ma20", `<i style="background:${C.ma20}"></i>MA20`)}${chk("ma50", `<i style="background:${C.ma50}"></i>MA50`)}${chk("ma200", `<i style="background:${C.ma200}"></i>MA200`)}
    ${chk("boll", "Bollinger")}${chk("levels", "Support / resistance")}
    <span class="seg" id="ov-seg"><button data-v="chips">Chip distribution</button><button data-v="vp">Volume profile</button><button data-v="off">Off</button></span>
    ${chk("log", "Log scale")}${chk("redUp", "Red = up")}`;
  bar.querySelectorAll("#ov-seg button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.v === O.overlay)));
  bar.onchange = e => { const k = e.target.dataset.k; if (k) { O[k] = e.target.checked; saveTechOpts(); destroyTech(); drawTechnical(); } };
  bar.querySelector("#ov-seg").onclick = e => { const v = e.target.closest("button")?.dataset.v; if (v) { O.overlay = v; saveTechOpts(); destroyTech(); drawTechnical(); } };

  const n = T.t.length, c = T.c;
  const ts = i => T.t[i];
  const line = (arr) => arr.map((v, i) => v == null ? null : { time: ts(i), value: v }).filter(Boolean);

  // Main chart
  const mainEl = document.getElementById("tc-main");
  const main = LW.createChart(mainEl, chartOpts(mainEl, 420, C));
  TECH.charts.push(main);
  const candles = main.addCandlestickSeries({ upColor: C.up, downColor: C.down, borderUpColor: C.up, borderDownColor: C.down,
    wickUpColor: C.up, wickDownColor: C.down, priceLineVisible: false });
  candles.setData(T.t.map((t, i) => ({ time: t, open: T.o[i], high: T.h[i], low: T.l[i], close: c[i] })).filter(b => b.open != null));
  candles.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.22 }, mode: O.log ? 1 : 0 });
  const vol = main.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false });
  main.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  vol.setData(T.t.map((t, i) => ({ time: t, value: T.v[i] || 0, color: (c[i] >= T.o[i] ? C.up : C.down) + "66" })));
  const thin = { lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
  const ma = { 20: smaArr(c, 20), 50: smaArr(c, 50), 200: smaArr(c, 200) };
  for (const k of [20, 50, 200]) if (O[`ma${k}`]) main.addLineSeries({ ...thin, color: C[`ma${k}`] }).setData(line(ma[k]));
  if (O.boll) {
    const sd = stdArr(c, 20, ma[20]);
    for (const sgn of [1, -1]) main.addLineSeries({ ...thin, lineWidth: 1, color: C.muted, lineStyle: LW.LineStyle.Dashed })
      .setData(line(ma[20].map((m, i) => m == null ? null : m + sgn * 2 * sd[i])));
    if (!O.ma20) main.addLineSeries({ ...thin, lineWidth: 1, color: C.muted }).setData(line(ma[20]));
  }
  if (O.levels) for (const lv of T.levels || []) {
    candles.createPriceLine({ price: lv.price, color: lv.kind === "support" ? C.up : C.down, lineWidth: 1,
      lineStyle: LW.LineStyle.Dashed, axisLabelVisible: true, title: `${lv.kind === "support" ? "S" : "R"} ×${lv.touches}` });
  }

  // RSI
  const rsiEl = document.getElementById("tc-rsi");
  const rc = LW.createChart(rsiEl, chartOpts(rsiEl, 130, C)); TECH.charts.push(rc);
  const rs = rc.addLineSeries({ ...thin, color: C.ma200, lastValueVisible: true });
  rs.setData(line(rsiArr(c)));
  for (const lvl of [70, 30]) rs.createPriceLine({ price: lvl, color: C.muted, lineWidth: 1, lineStyle: LW.LineStyle.Dotted, axisLabelVisible: false });
  // MACD
  const macdEl = document.getElementById("tc-macd");
  const mc = LW.createChart(macdEl, chartOpts(macdEl, 140, C)); TECH.charts.push(mc);
  const md = macdArr(c);
  mc.addHistogramSeries({ priceLineVisible: false, lastValueVisible: false })
    .setData(md.hist.map((v, i) => v == null ? null : { time: ts(i), value: v, color: (v >= 0 ? C.up : C.down) + "99" }).filter(Boolean));
  mc.addLineSeries({ ...thin, color: C.ma20 }).setData(line(md.m));
  mc.addLineSeries({ ...thin, color: C.ma50 }).setData(line(md.sig));

  // Sync time scales
  let syncing = false;
  const all = [main, rc, mc];
  all.forEach(ch => ch.timeScale().subscribeVisibleLogicalRangeChange(r => {
    if (syncing || !r) return; syncing = true;
    all.forEach(o => { if (o !== ch) o.timeScale().setVisibleLogicalRange(r); });
    syncing = false; scheduleOverlay();
  }));
  // Initial range from the page's range buttons
  if (state.years) {
    const d = new Date(T.t[n - 1]); d.setFullYear(d.getFullYear() - state.years);
    const from = d.toISOString().slice(0, 10);
    main.timeScale().setVisibleRange({ from: from < T.t[0] ? T.t[0] : from, to: T.t[n - 1] });
  } else main.timeScale().fitContent();

  // Legend + chip overlay follow the crosshair
  const legend = document.getElementById("tech-legend");
  let hoverIdx = n - 1;
  const idxOf = time => { const s = typeof time === "string" ? time : `${time.year}-${String(time.month).padStart(2, "0")}-${String(time.day).padStart(2, "0")}`; return T.t.indexOf(s); };
  const showLegend = i => {
    const chg = i > 0 ? c[i] / c[i - 1] - 1 : null;
    legend.innerHTML = `<b>${T.t[i]}</b> O ${fmt.num(T.o[i])} H ${fmt.num(T.h[i])} L ${fmt.num(T.l[i])} C <b>${fmt.num(c[i])}</b>
      <span class="${signClass(chg)}">${fmt.signedPct(chg)}</span> · Vol ${fmtVol(T.v[i])}
      ${[20, 50, 200].filter(k => O[`ma${k}`]).map(k => `· <span style="color:${C[`ma${k}`]}">MA${k} ${fmt.num(ma[k][i])}</span>`).join(" ")}`;
  };
  showLegend(n - 1);
  main.subscribeCrosshairMove(p => {
    const i = p && p.time ? idxOf(p.time) : n - 1;
    if (i < 0) return;
    hoverIdx = i; showLegend(i); scheduleOverlay();
  });

  const canvas = document.getElementById("tc-overlay");
  let raf = 0;
  function scheduleOverlay() { cancelAnimationFrame(raf); raf = requestAnimationFrame(drawOverlay); }
  function drawOverlay() {
    const wrap = canvas.parentElement, dpr = window.devicePixelRatio || 1;
    const W = wrap.clientWidth, H = 420;
    canvas.width = W * dpr; canvas.height = H * dpr; canvas.style.width = W + "px"; canvas.style.height = H + "px";
    const ctx = canvas.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    const info = document.getElementById("chip-info");
    if (O.overlay === "off") { info.innerHTML = ""; return; }
    const right = W - main.priceScale("right").width() - 2, maxW = Math.min(170, W * 0.28);
    ctx.save(); ctx.beginPath(); ctx.rect(0, 0, right, H - main.timeScale().height()); ctx.clip();
    const y = p => candles.priceToCoordinate(p);
    if (O.overlay === "chips") {
      const cd = chipsUpTo(T, hoverIdx);
      let mx = 0; cd.chips.forEach(v => { mx = Math.max(mx, v); });
      for (let b = 0; b < cd.chips.length; b++) {
        if (!cd.chips[b]) continue;
        const p0 = cd.lo + b * cd.step, y0 = y(p0), y1 = y(p0 + cd.step);
        if (y0 == null || y1 == null) continue;
        const w = cd.chips[b] / mx * maxW;
        ctx.fillStyle = (p0 + cd.step / 2 <= cd.price ? C.profit : C.loss) + "8c";
        ctx.fillRect(right - w, Math.min(y0, y1), w, Math.max(1, Math.abs(y1 - y0) - 0.5));
      }
      const ya = y(cd.avgCost);
      if (ya != null) { ctx.strokeStyle = C.text; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(right - maxW, ya); ctx.lineTo(right, ya); ctx.stroke(); ctx.setLineDash([]); }
      info.innerHTML = `<b>Chip distribution</b> (筹码分布) as of <b>${T.t[hoverIdx]}</b>:
        <span><i class="sw" style="background:${C.profit}"></i>In profit <b>${fmt.pct(cd.profit)}</b></span>
        <span><i class="sw" style="background:${C.loss}"></i>At a loss <b>${fmt.pct(1 - cd.profit)}</b></span>
        <span>Average cost <b>${fmt.price(cd.avgCost)}</b> (dashed)</span>
        <span>90% of chips ${fmt.price(cd.r90[0])}–${fmt.price(cd.r90[1])} (concentration ${fmt.pct(cd.conc90)})</span>
        <span>70% ${fmt.price(cd.r70[0])}–${fmt.price(cd.r70[1])} (${fmt.pct(cd.conc70)})</span>
        <span class="muted">Hover the chart to see any past day.</span>`;
    } else {
      const r = main.timeScale().getVisibleLogicalRange();
      const from = Math.max(0, Math.floor(r ? r.from : 0)), to = Math.min(n - 1, Math.ceil(r ? r.to : n - 1));
      const vp = volumeProfile(T, from, to);
      let mx = 0; vp.vol.forEach(v => { mx = Math.max(mx, v); });
      for (let b = 0; b < vp.vol.length; b++) {
        const p0 = vp.lo + b * vp.step, y0 = y(p0), y1 = y(p0 + vp.step);
        if (y0 == null || y1 == null || !vp.vol[b]) continue;
        const w = vp.vol[b] / mx * maxW;
        ctx.fillStyle = C.ma20 + (Math.abs(p0 + vp.step / 2 - vp.poc) < vp.step ? "cc" : "59");
        ctx.fillRect(right - w, Math.min(y0, y1), w, Math.max(1, Math.abs(y1 - y0) - 0.5));
      }
      info.innerHTML = `<b>Volume profile</b> for the visible range (${T.t[from]} → ${T.t[to]}):
        <span>Point of control (most traded price) <b>${fmt.price(vp.poc)}</b> (darkest bar)</span>
        <span class="muted">Scroll or zoom the chart to change the range.</span>`;
    }
  }
  new ResizeObserver(scheduleOverlay).observe(canvas.parentElement);
  scheduleOverlay();
}
