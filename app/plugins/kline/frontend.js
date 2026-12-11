// K线插件卡片（原生 ES module，无构建）
//
// v0.4.0（2026-10-23）：新增「分时」视图 + 五档盘口 + 筹码峰。
// 日线视图保留原样（含 AMV 四态背景带）。
// 数据来源：/bars /bg 读库；/intraday /quote5 /volume_profile 走 core 的 eltdx 行情门面。
// 样式一律走 themes.css 语义 token（唯一源 /legacy/themes.css）：
//   · 涨红跌绿 = --up* / --down*；面板底 = --card2；描边 = --line；次级文字 = --dim；
//   · canvas 读不到 CSS 变量，统一在重画时用 palette() 从 token 现取（主题切后重画即跟随）。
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
.kl-ptitle{color:var(--dim);font-size:11px;margin-bottom:6px}
.kl-q5{width:100%;border-collapse:collapse;font-size:12px;table-layout:fixed}
.kl-q5 td{padding:2px 4px}
.kl-q5 .lbl{color:var(--dim);width:44px}
.kl-q5 .num{text-align:right;font-family:var(--font-mono);width:50%}
.kl-q5 .ask{color:var(--down-ink)}
.kl-q5 .bid{color:var(--up-ink)}
.kl-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:4px 10px;font-size:12px;margin-top:8px}
.kl-stats .k{color:var(--dim);font-size:11px}
.kl-stats .v{font-family:var(--font-mono)}
.kl-stats .v.up{color:var(--up-ink)}
.kl-stats .v.down{color:var(--down-ink)}
.kl-empty{color:var(--dim);font-size:12px;padding:8px 0}
@media(max-width:760px){.kl-canvas{height:220px}}
`;
if (typeof document !== "undefined" && !document.getElementById("kline-card-css")) {
  const s = document.createElement("style"); s.id = "kline-card-css"; s.textContent = CSS; document.head.appendChild(s);
}

import { palette, setup, drawDaily, drawIntraday, drawChips } from "./frontend/canvas.js?v=0.9.68";

// ---------------------------------------------------------------- 盘口

export function renderQuote5(box, q) {
  const P = palette();
  box.textContent = "";
  const title = document.createElement("div");
  title.className = "kl-ptitle";
  title.textContent = q && q.ok ? `五档盘口 · ${q.quote_time || "—"}` : "五档盘口";
  box.append(title);
  if (!q || !q.ok) {
    const e = document.createElement("div"); e.className = "kl-empty";
    e.textContent = q && q.reason ? `不可用：${q.reason}` : "行情源不可用";
    box.append(e);
    return;
  }
  const table = document.createElement("table");
  table.className = "kl-q5";
  const fmtVol = (v) => (v == null ? "—" : String(v));
  const rows = [];
  // 卖5→卖1（上到下），买1→买5
  const asks = (q.asks || []).slice(0, 5);
  for (let i = asks.length - 1; i >= 0; i--) {
    rows.push({ lbl: `卖${i + 1}`, price: asks[i].price, vol: asks[i].vol, cls: "ask" });
  }
  rows.push({ sep: true });
  const bids = (q.bids || []).slice(0, 5);
  bids.forEach((b, i) => {
    rows.push({ lbl: `买${i + 1}`, price: b.price, vol: b.vol, cls: "bid" });
  });
  for (const r of rows) {
    const tr = document.createElement("tr");
    if (r.sep) {
      const td = document.createElement("td");
      td.colSpan = 3;
      td.style.borderTop = "1px solid var(--line)";
      td.style.padding = "4px 0";
      tr.append(td);
      table.append(tr);
      continue;
    }
    const t1 = document.createElement("td"); t1.className = "lbl"; t1.textContent = r.lbl;
    const t2 = document.createElement("td"); t2.className = `num ${r.cls}`;
    t2.textContent = Number(r.price).toFixed(2);
    const t3 = document.createElement("td"); t3.className = "num"; t3.textContent = fmtVol(r.vol);
    tr.append(t1, t2, t3);
    table.append(tr);
  }
  box.append(table);

  const s = q.stats || {};
  const grid = document.createElement("div");
  grid.className = "kl-stats";
  const pct = q.change_pct;
  const head = document.createElement("div");
  head.style.gridColumn = "1 / -1";
  head.style.display = "flex";
  head.style.gap = "10px";
  head.style.alignItems = "baseline";
  const price = document.createElement("span");
  price.textContent = q.last == null ? "—" : Number(q.last).toFixed(2);
  price.style.fontSize = "18px"; price.style.fontWeight = "700";
  price.style.color = pct > 0 ? P.up : (pct < 0 ? P.down : "inherit");
  const chg = document.createElement("span");
  chg.textContent = `${q.change == null ? "—" : (q.change >= 0 ? "+" : "") + Number(q.change).toFixed(2)}`
    + ` ${pct == null ? "" : (pct >= 0 ? "+" : "") + Number(pct).toFixed(2) + "%"}`;
  chg.style.color = pct > 0 ? P.up : (pct < 0 ? P.down : P.dim);
  chg.style.fontSize = "12px";
  head.append(price, chg);
  grid.append(head);
  [
    ["今开", "—"], // 旧端 quote5 无 open 字段，不编造
    ["最高", q.high == null ? "—" : Number(q.high).toFixed(2)],
    ["最低", q.low == null ? "—" : Number(q.low).toFixed(2)],
    ["涨停", q.limit_up == null ? "—" : Number(q.limit_up).toFixed(2)],
    ["跌停", q.limit_down == null ? "—" : Number(q.limit_down).toFixed(2)],
    ["昨收", q.pre_close == null ? "—" : Number(q.pre_close).toFixed(2)],
    ["总量", s.total_vol == null ? "—" : `${s.total_vol} 手`],
    ["现量", s.now_vol == null ? "—" : `${s.now_vol} 手`],
    ["换手", s.turnover == null ? "—" : `${Number(s.turnover).toFixed(2)}%`],
    ["外盘", s.outer == null ? "—" : String(s.outer)],
    ["内盘", s.inner == null ? "—" : String(s.inner)],
    ["量比", s.vol_ratio == null ? "—" : Number(s.vol_ratio).toFixed(2)],
  ].forEach(([k, v]) => {
    if (k === "今开") return; // 占位，避免误显示「—」
    const kd = document.createElement("div"); kd.className = "k"; kd.textContent = k;
    const vd = document.createElement("div"); vd.className = "v"; vd.textContent = v;
    const cell = document.createElement("div");
    cell.append(kd, vd);
    grid.append(cell);
  });
  box.append(grid);

  const ticks = q.ticks || [];
  if (ticks.length) {
    const t = document.createElement("div");
    t.className = "kl-ptitle";
    t.style.marginTop = "8px";
    t.textContent = "最近成交";
    box.append(t);
    const tt = document.createElement("table");
    tt.className = "kl-q5";
    ticks.slice(0, 8).forEach((k) => {
      const tr = document.createElement("tr");
      const a = document.createElement("td"); a.className = "lbl"; a.textContent = k.t || "—";
      const b = document.createElement("td"); b.className = "num";
      b.textContent = Number(k.price).toFixed(2);
      b.style.color = k.side === "buy" ? P.up : (k.side === "sell" ? P.down : "inherit");
      const c2 = document.createElement("td"); c2.className = "num"; c2.textContent = String(k.vol);
      tr.append(a, b, c2);
      tt.append(tr);
    });
    box.append(tt);
  }
}

// 2026-12-10：默认走 v2 全视口工作台（?kline_engine=legacy 或图层面板可一键回滚旧版原样挂载）。
import { openKline as openKlineLegacy, closeKline as closeKlineLegacy } from "./frontend/legacy_modal.js?v=0.9.68";
import { openKlineV2, closeKlineV2, isV2EngineEnabled, teardownV2Dom, registerLegacyFallback } from "./frontend/v2/index.js?v=0.9.68";

registerLegacyFallback(openKlineLegacy);

export async function openKline(o) {
  if (isV2EngineEnabled()) return openKlineV2(o);
  teardownV2Dom();
  return openKlineLegacy(o);
}

export function closeKline() {
  closeKlineV2();
  closeKlineLegacy();
}

export default {
  cards: [{
    id: "kline.main",
    title: "K线",
    slot: "main",
    order: 20,
    // 分时视图盘中需要跟着走；日线视图不必（日频）。由 refresh 自己判断当前视图。
    refreshEvery: 20000,
    async mount(root, ctx) {
      root.textContent = "";
      const card = document.createElement("div"); card.className = "kl-card";
      root.append(card);

      const bar = document.createElement("div"); bar.className = "kl-bar";
      const input = document.createElement("input");
      input.className = "kl-input";
      // 入参：从搜索面板/其它卡跳过来时带 code（ctx.card.args，一次性），否则默认 600519.SH。
      // 只认「带后缀」的代码（600519.SH / 886108.TI），裸码不猜市场。
      const argCode = (ctx && ctx.card && ctx.card.args && ctx.card.args.code) ? String(ctx.card.args.code).trim() : "";
      input.value = /^\d{6}(\.[A-Z]{2,3})?$/.test(argCode) ? argCode : "600519.SH";
      const modeSel = document.createElement("select"); modeSel.className = "kl-sel";
      [["intraday", "分时"], ["daily", "日线"]].forEach(([v, t]) => {
        const o = document.createElement("option"); o.value = v; o.textContent = t; modeSel.append(o);
      });
      const btn = document.createElement("button"); btn.className = "kl-btn"; btn.textContent = "加载";
      const badge = document.createElement("span"); badge.className = "kl-badge";
      const status = document.createElement("span"); status.className = "kl-status";
      bar.append(input, modeSel, btn, badge, status);

      const canvas = document.createElement("canvas"); canvas.className = "kl-canvas";
      const foot = document.createElement("div"); foot.className = "kl-foot";
      const q5box = document.createElement("div"); q5box.className = "kl-panel";
      const chipBox = document.createElement("div"); chipBox.className = "kl-panel";
      chipBox.style.flex = "0 0 300px";
      chipBox.style.maxWidth = "300px";
      const chipTitle = document.createElement("div");
      chipTitle.className = "kl-ptitle"; chipTitle.textContent = "筹码分布（当日）";
      const chipCanvas = document.createElement("canvas");
      chipCanvas.style.width = "100%"; chipCanvas.style.height = "200px";
      chipCanvas.style.background = "var(--bg)"; chipCanvas.style.borderRadius = "var(--radius-sm)";
      chipCanvas.style.display = "block";
      chipBox.append(chipTitle, chipCanvas);
      foot.append(q5box, chipBox);
      card.append(bar, canvas, foot);

      let mode = "intraday";
      let lastData = null;

      const loadDaily = async (code) => {
        const data = await ctx.api.get(`/bars/${encodeURIComponent(code)}?limit=120&adjust=qfq`);
        let states = null;
        try {
          const bg = await ctx.api.get(`/bg/${encodeURIComponent(code)}?limit=120`);
          states = bg.states || null;
        } catch (e) { states = null; }
        drawDaily(canvas, data.bars || [], states);
        const last = data.last_bar_date || (data.bars.length ? data.bars[data.bars.length - 1].date : "—");
        const bgNote = states ? ` · 背景带 ${states.filter((s) => s).length}/${states.length}` : "";
        badge.className = "kl-badge";
        badge.textContent = "历史日线 · 黄白线 · AMV四态";
        badge.title = data.notice || "";
        status.textContent = `${code} · ${data.bars.length} 根 · 至 ${last} · ${data.warnings.join("；") || "qfq"}${bgNote}`;
        foot.style.display = "none";
      };

      const isIndexLike = (code) => {
        const u = String(code || "").toUpperCase();
        if (u.endsWith(".TI") || u.endsWith(".BK") || u.startsWith("BK")) return true;
        if (u.endsWith(".SH") && /^000\d{3}/.test(u)) return true;
        if (u.endsWith(".SZ") && /^399\d{3}/.test(u)) return true;
        if (u.endsWith(".CSI")) return true;
        return false;
      };

      const loadIntraday = async (code) => {
        const d = await ctx.api.get(`/intraday/${encodeURIComponent(code)}`);
        lastData = d;
        drawIntraday(canvas, d);
        badge.className = "kl-badge is-live";
        badge.textContent = "分时 · 实时";
        badge.title = d.notice || "";
        const pct = d.pct == null ? "" : `${d.pct >= 0 ? "+" : ""}${Number(d.pct).toFixed(2)}%`;
        status.textContent = `${code} · ${d.count} 点 · 昨收 ${d.pre_close == null ? "—" : Number(d.pre_close).toFixed(2)}`
          + ` · 现价 ${d.last == null ? "—" : Number(d.last).toFixed(2)} ${pct}`;
        if (isIndexLike(code)) {
          foot.style.display = "none";
          return;
        }
        foot.style.display = "flex";
        try {
          const q = await ctx.api.get(`/quote5/${encodeURIComponent(code)}`);
          renderQuote5(q5box, q);
        } catch (e) {
          renderQuote5(q5box, { ok: false, reason: e.message || String(e) });
        }
        try {
          const vp = await ctx.api.get(`/volume_profile/${encodeURIComponent(code)}`);
          drawChips(chipCanvas, vp, d);
        } catch (e) {
          const { c } = setup(chipCanvas);
          const P = palette();
          c.fillStyle = P.dim; c.font = "12px sans-serif";
          c.fillText(`筹码不可用：${e.message || e}`, 8, 20);
        }
      };

      const load = async () => {
        const code = input.value.trim();
        if (!code) return;
        mode = modeSel.value;
        status.textContent = "加载中…";
        try {
          if (mode === "daily") await loadDaily(code);
          else await loadIntraday(code);
        } catch (e) {
          status.textContent = `失败：${e.message || e}`;
        }
      };

      btn.addEventListener("click", load);
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") load(); });
      modeSel.addEventListener("change", load);
      const onResize = () => {
        if (mode === "daily") loadDaily(input.value.trim()).catch(() => {});
        else if (lastData) { drawIntraday(canvas, lastData); }
      };
      window.addEventListener("resize", onResize);

      await load();
      this._load = load;
      this._mode = () => mode;
      this._onResize = onResize;
    },
    async unmount() {
      if (this._onResize) window.removeEventListener("resize", this._onResize);
      this._load = null; this._mode = null; this._onResize = null;
    },
    async refresh() {
      if (typeof this._mode === "function" && this._mode() === "intraday" && this._load) {
        await this._load();
      }
    }
  }]
};

export { drawDaily, drawIntraday, drawChips };
export const openKlineStandalone = openKline;
export { openCompare, closeCompare, openCompareStandalone } from './frontend/compare.js?v=0.9.68';
