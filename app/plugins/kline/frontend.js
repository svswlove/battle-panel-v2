// K线插件卡片（原生 ES module，语义 token，单票弹窗统一走 v2 工作台）
const CSS = `
.kl-card{display:flex;flex-direction:column;gap:10px}
.kl-bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.kl-input,.kl-btn,.kl-sel{background:var(--card2);color:var(--fg);border:1px solid var(--line);border-radius:var(--radius-sm);padding:5px 8px}
.kl-input{width:130px;font-family:var(--font-mono)}
.kl-btn,.kl-sel{cursor:pointer}
.kl-btn:hover,.kl-sel:hover{border-color:var(--accent)}
.kl-status{color:var(--dim);font-size:12px;margin-left:auto}
.kl-badge{color:var(--warn-ink);border:1px solid var(--warn);background:var(--warn-bg);border-radius:var(--radius-pill);padding:2px 8px;font-size:11px;white-space:nowrap}
.kl-badge.is-live{color:var(--down-ink);border:1px solid var(--down);background:var(--down-bg)}
.kl-canvas{width:100%;height:280px;background:var(--bg);border-radius:var(--radius-sm);display:block}
.kl-foot{display:flex;gap:12px;align-items:flex-start;flex-wrap:wrap}
.kl-panel{flex:1 1 300px;min-width:260px;max-width:520px;background:var(--card2);border-radius:var(--radius-sm);padding:8px 10px}
.kl-ptitle,.kl-stats .k{color:var(--dim);font-size:11px}
.kl-ptitle{margin-bottom:6px}
.kl-q5{width:100%;border-collapse:collapse;font-size:12px;table-layout:fixed}
.kl-q5 td{padding:2px 4px}
.kl-q5 .lbl{color:var(--dim);width:44px}
.kl-q5 .num{text-align:right;font-family:var(--font-mono);width:50%}
.kl-q5 .ask,.kl-stats .v.down{color:var(--down-ink)}
.kl-q5 .bid,.kl-stats .v.up{color:var(--up-ink)}
.kl-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:4px 10px;font-size:12px;margin-top:8px}
.kl-stats .v{font-family:var(--font-mono)}
.kl-empty{color:var(--dim);font-size:12px;padding:8px 0}
@media(max-width:760px){.kl-canvas{height:220px}}
`;
if (typeof document !== "undefined" && !document.getElementById("kline-card-css")) {
  const s = document.createElement("style"); s.id = "kline-card-css"; s.textContent = CSS; document.head.appendChild(s);
}

import { palette, setup, drawDaily, drawIntraday, drawChips } from "./frontend/canvas.js?v=0.9.72";
import { openKlineV2, closeKlineV2 } from "./frontend/v2/index.js?v=0.9.72";

const el = (tag, cls, text, css) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  if (css) n.style.cssText = css;
  return n;
};
const f2 = (v) => (v == null ? "—" : Number(v).toFixed(2));
const isIndexLike = (code) => {
  const u = String(code || "").toUpperCase();
  return u.endsWith(".TI") || u.endsWith(".BK") || u.startsWith("BK") || u.endsWith(".CSI")
    || (u.endsWith(".SH") && /^000\d{3}/.test(u)) || (u.endsWith(".SZ") && /^399\d{3}/.test(u));
};

export function renderQuote5(box, q) {
  const P = palette();
  box.textContent = "";
  box.append(el("div", "kl-ptitle", q?.ok ? `五档盘口 · ${q.quote_time || "—"}` : "五档盘口"));
  if (!q?.ok) return box.append(el("div", "kl-empty", q?.reason ? `不可用：${q.reason}` : "行情源不可用"));

  const table = el("table", "kl-q5");
  const rows = [
    ...(q.asks || []).slice(0, 5).map((a, i) => ({ lbl: `卖${i + 1}`, price: a.price, vol: a.vol, cls: "ask" })).reverse(),
    { sep: true },
    ...(q.bids || []).slice(0, 5).map((b, i) => ({ lbl: `买${i + 1}`, price: b.price, vol: b.vol, cls: "bid" })),
  ];
  for (const r of rows) {
    const tr = el("tr");
    if (r.sep) { const td = el("td", "", null, "border-top:1px solid var(--line);padding:4px 0"); td.colSpan = 3; tr.append(td); }
    else tr.append(el("td", "lbl", r.lbl), el("td", `num ${r.cls}`, Number(r.price).toFixed(2)), el("td", "num", r.vol == null ? "—" : String(r.vol)));
    table.append(tr);
  }
  box.append(table);

  const s = q.stats || {}, pct = q.change_pct, tone = pct > 0 ? P.up : (pct < 0 ? P.down : null);
  const grid = el("div", "kl-stats"), head = el("div", "", null, "grid-column:1/-1;display:flex;gap:10px;align-items:baseline");
  head.append(
    el("span", "", f2(q.last), `font-size:18px;font-weight:700;color:${tone || "inherit"}`),
    el("span", "", `${q.change == null ? "—" : (q.change >= 0 ? "+" : "") + Number(q.change).toFixed(2)} ${pct == null ? "" : (pct >= 0 ? "+" : "") + Number(pct).toFixed(2) + "%"}`, `font-size:12px;color:${tone || P.dim}`),
  );
  grid.append(head);
  [
    ["最高", f2(q.high)], ["最低", f2(q.low)], ["涨停", f2(q.limit_up)], ["跌停", f2(q.limit_down)], ["昨收", f2(q.pre_close)],
    ["总量", s.total_vol == null ? "—" : `${s.total_vol} 手`], ["现量", s.now_vol == null ? "—" : `${s.now_vol} 手`],
    ["换手", s.turnover == null ? "—" : `${Number(s.turnover).toFixed(2)}%`],
    ["外盘", s.outer == null ? "—" : String(s.outer)], ["内盘", s.inner == null ? "—" : String(s.inner)], ["量比", f2(s.vol_ratio)],
  ].forEach(([k, v]) => { const c = el("div"); c.append(el("div", "k", k), el("div", "v", v)); grid.append(c); });
  box.append(grid);

  if (q.ticks?.length) {
    const tt = el("table", "kl-q5");
    q.ticks.slice(0, 8).forEach((k) => {
      const tr = el("tr");
      tr.append(el("td", "lbl", k.t || "—"), el("td", "num", Number(k.price).toFixed(2), `color:${k.side === "buy" ? P.up : (k.side === "sell" ? P.down : "inherit")}`), el("td", "num", String(k.vol)));
      tt.append(tr);
    });
    box.append(el("div", "kl-ptitle", "最近成交", "margin-top:8px"), tt);
  }
}

export async function openKline(o) { return openKlineV2(o); }
export function closeKline() { closeKlineV2(); }

export default {
  cards: [{
    id: "kline.main", title: "K线", slot: "main", order: 20, refreshEvery: 20000,
    async mount(root, ctx) {
      root.textContent = "";
      const card = el("div", "kl-card"), bar = el("div", "kl-bar"), input = el("input", "kl-input");
      const argCode = String((ctx && ctx.card && ctx.card.args && ctx.card.args.code) || "").trim();
      input.value = /^\d{6}(\.[A-Z]{2,3})?$/.test(argCode) ? argCode : "600519.SH";
      const modeSel = el("select", "kl-sel");
      [["intraday", "分时"], ["daily", "日线"]].forEach(([v, t]) => { const o = el("option", "", t); o.value = v; modeSel.append(o); });
      const btn = el("button", "kl-btn", "加载"), badge = el("span", "kl-badge"), status = el("span", "kl-status");
      bar.append(input, modeSel, btn, badge, status);

      const canvas = el("canvas", "kl-canvas"), foot = el("div", "kl-foot"), q5box = el("div", "kl-panel");
      const chipBox = el("div", "kl-panel", null, "flex:0 0 300px;max-width:300px");
      const chipCanvas = el("canvas", "", null, "width:100%;height:200px;background:var(--bg);border-radius:var(--radius-sm);display:block");
      chipBox.append(el("div", "kl-ptitle", "筹码分布（当日）"), chipCanvas);
      foot.append(q5box, chipBox); card.append(bar, canvas, foot); root.append(card);

      let mode = "intraday", lastData = null;
      const loadDaily = async (code) => {
        const enc = encodeURIComponent(code), data = await ctx.api.get(`/bars/${enc}?limit=120&adjust=qfq`);
        let states = null;
        try { states = (await ctx.api.get(`/bg/${enc}?limit=120`)).states || null; } catch {}
        drawDaily(canvas, data.bars || [], states);
        const last = data.last_bar_date || (data.bars.length ? data.bars[data.bars.length - 1].date : "—");
        badge.className = "kl-badge"; badge.textContent = "历史日线 · 黄白线 · AMV四态"; badge.title = data.notice || "";
        status.textContent = `${code} · ${data.bars.length} 根 · 至 ${last} · ${data.warnings.join("；") || "qfq"}${states ? ` · 背景带 ${states.filter(Boolean).length}/${states.length}` : ""}`;
        foot.style.display = "none";
      };
      const loadIntraday = async (code) => {
        const enc = encodeURIComponent(code), d = await ctx.api.get(`/intraday/${enc}`);
        lastData = d; drawIntraday(canvas, d);
        badge.className = "kl-badge is-live"; badge.textContent = "分时 · 实时"; badge.title = d.notice || "";
        const pct = d.pct == null ? "" : `${d.pct >= 0 ? "+" : ""}${Number(d.pct).toFixed(2)}%`;
        status.textContent = `${code} · ${d.count} 点 · 昨收 ${f2(d.pre_close)} · 现价 ${f2(d.last)} ${pct}`;
        if (isIndexLike(code)) { foot.style.display = "none"; return; }
        foot.style.display = "flex";
        try { renderQuote5(q5box, await ctx.api.get(`/quote5/${enc}`)); }
        catch (e) { renderQuote5(q5box, { ok: false, reason: e.message || String(e) }); }
        try { drawChips(chipCanvas, await ctx.api.get(`/volume_profile/${enc}`), d); }
        catch (e) { const { c } = setup(chipCanvas); c.fillStyle = palette().dim; c.font = "12px sans-serif"; c.fillText(`筹码不可用：${e.message || e}`, 8, 20); }
      };
      const load = async () => {
        const code = input.value.trim();
        if (!code) return;
        mode = modeSel.value; status.textContent = "加载中…";
        try { await (mode === "daily" ? loadDaily : loadIntraday)(code); }
        catch (e) { status.textContent = `失败：${e.message || e}`; }
      };

      btn.addEventListener("click", load);
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") load(); });
      modeSel.addEventListener("change", load);
      const onResize = () => { if (mode === "daily") loadDaily(input.value.trim()).catch(() => {}); else if (lastData) drawIntraday(canvas, lastData); };
      window.addEventListener("resize", onResize);
      await load();
      this._load = load; this._mode = () => mode; this._onResize = onResize;
    },
    async unmount() {
      if (this._onResize) window.removeEventListener("resize", this._onResize);
      this._load = this._mode = this._onResize = null;
    },
    async refresh() { if (this._mode?.() === "intraday" && this._load) await this._load(); },
  }],
};

export { drawDaily, drawIntraday, drawChips };
export const openKlineStandalone = openKline;
export { openCompare, closeCompare, openCompareStandalone } from './frontend/compare.js?v=0.9.72';
