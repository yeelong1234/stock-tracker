// Shared formatting + theme helpers.
const fmt = {
  money(v) {
    if (v == null) return "–";
    const a = Math.abs(v), s = v < 0 ? "-" : "";
    if (a >= 1e12) return `${s}$${(a / 1e12).toFixed(2)}T`;
    if (a >= 1e9) return `${s}$${(a / 1e9).toFixed(2)}B`;
    if (a >= 1e6) return `${s}$${(a / 1e6).toFixed(1)}M`;
    return `${s}$${a.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
  },
  num(v, d = 2) { return v == null ? "–" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }); },
  count(v) {
    if (v == null) return "–";
    const a = Math.abs(v);
    if (a >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
    if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
    return v.toLocaleString();
  },
  x(v) { return v == null ? "–" : `${Number(v).toFixed(1)}x`; },
  pct(v, d = 1) { return v == null ? "–" : `${(v * 100).toFixed(d)}%`; },
  signedPct(v, d = 2) { return v == null ? "–" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(d)}%`; },
  price(v) { return v == null ? "–" : `$${Number(v).toFixed(2)}`; },
};

function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

function initThemeToggle(btn) {
  const KEY = "st-theme";
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) { /* storage unavailable */ }
  if (saved) document.documentElement.dataset.theme = saved;
  const isDark = () => document.documentElement.dataset.theme
    ? document.documentElement.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  const label = () => { btn.textContent = isDark() ? "☀ Light" : "☾ Dark"; };
  label();
  btn.addEventListener("click", () => {
    const next = isDark() ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem(KEY, next); } catch (e) { /* ignore */ }
    label();
    document.dispatchEvent(new Event("themechange"));
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { label(); document.dispatchEvent(new Event("themechange")); });
}

function signClass(v) { return v == null ? "" : v > 0 ? "up" : v < 0 ? "down" : ""; }
function arrow(v) { return v == null ? "" : v > 0 ? "▲ " : v < 0 ? "▼ " : ""; }
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

const GRADE_ORDER = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "D-", "F"];
function gradeRank(g) { const i = GRADE_ORDER.indexOf(g); return i < 0 ? null : GRADE_ORDER.length - i; }
function gradeClass(g) { if (!g) return ""; return g[0] === "A" || g === "B+" ? "g-good" : g[0] === "D" || g === "F" ? "g-bad" : "g-mid"; }
function gradePill(g) { return g ? `<span class="grade ${gradeClass(g)}">${g}</span>` : `<span class="muted">–</span>`; }
