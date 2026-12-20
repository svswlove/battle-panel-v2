// 活跃市值卡片（原生 ES module，零裸色值，走 themes.css 语义 token）
const CSS = `
.amv-card{display:flex;flex-direction:column;gap:12px}
.amv-top{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap}
.amv-state{font-size:22px;font-weight:700;padding:2px 12px;border-radius:var(--radius-sm);background:var(--down-bg);color:var(--down-ink)}
.amv-state.long{background:var(--up-bg);color:var(--up-ink)}.amv-state.flat{background:var(--line-soft);color:var(--dim)}.amv-state.warn{background:var(--warn-bg);color:var(--warn-ink)}
.amv-main{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums}
.amv-pct{font-size:14px;color:var(--down-ink)}.amv-pct.up{color:var(--up-ink)}.amv-sub{color:var(--dim);font-size:12px}
.amv-grid{display:grid;grid-template-columns:repeat(4,minmax(120px,1fr));gap:8px}
.amv-box{background:var(--card2);border-radius:var(--radius-sm);padding:9px 10px}
.amv-box .k{color:var(--dim);font-size:11px}.amv-box .v{font-size:16px;font-weight:600;font-variant-numeric:tabular-nums;margin-top:3px}
.amv-warn{background:var(--warn-bg);color:var(--warn-ink);border-radius:var(--radius-sm);padding:7px 10px;font-size:12px}
.amv-table{width:100%;border-collapse:collapse;font-size:12px}
.amv-table th,.amv-table td{padding:4px 6px;border-bottom:1px solid var(--line);text-align:right}
.amv-table th:first-child,.amv-table td:first-child{text-align:left}
.amv-table th{color:var(--dim);font-weight:500}.amv-table td.up{color:var(--up-ink)}.amv-table td.down{color:var(--down-ink)}
@media(max-width:720px){.amv-grid{grid-template-columns:repeat(2,1fr)}}
`;
if (typeof document !== "undefined" && !document.getElementById("amv-card-css")) {
  const s = document.createElement("style"); s.id = "amv-card-css"; s.textContent = CSS; document.head.appendChild(s);
}

const okNum = v => v != null && Number.isFinite(Number(v));
const fmtYi = v => (okNum(v) ? `${(Number(v) / 1e8).toFixed(2)} 亿` : "—");
const fmtYiRaw = v => (okNum(v) ? `${Number(v).toFixed(2)} 亿` : "—");
const fmtPct = v => (okNum(v) ? `${Number(v) >= 0 ? "+" : ""}${Number(v).toFixed(2)}%` : "—");
const fmtSigned = v => (okNum(v) ? `${Number(v) >= 0 ? "+" : ""}${Number(v).toFixed(2)}` : "—");
const div = (cls, text) => { const d = document.createElement("div"); if (cls) d.className = cls; if (text != null) d.textContent = text; return d; };
const box = (k, v, cls) => { const b = div("amv-box"); b.append(div("k", k), div(cls ? `v ${cls}` : "v", v)); return b; };
const mkGrid = items => { const g = div("amv-grid"); items.forEach(([k, v, c]) => g.append(box(k, v, c))); return g; };

export default {
  cards: [{
    id: "amv.main", title: "活跃市值", slot: "main", order: 30,
    async mount(root, ctx) {
      this._root = root; this._ctx = ctx; root.textContent = "";
      const card = div("amv-card"); root.append(card);
      let data;
      try { data = await ctx.api.get("/summary"); }
      catch (e) { card.append(div("amv-warn", `加载失败：${e.message || e}`)); return; }

      const top = div("amv-top");
      top.append(
        div("amv-state" + (data.regime.state === "多" ? " long" : ""), data.regime.state || "—"),
        div("amv-main", fmtYi(data.amv)),
        div("amv-pct" + (Number(data.amv_pct) >= 0 ? " up" : ""), fmtPct(data.amv_pct)),
        div("amv-sub", `${data.trade_date || "—"} · ${data.phase || ""} · ${data.asof || ""} · regime ${data.regime.date || "—"}`),
      );
      card.append(top, mkGrid([
        ["MA10（昨收）", fmtYiRaw(data.regime.ma10)],
        ["AMV / MA10（昨收）", fmtPct(data.regime.pct)],
        ["仓位上限", data.position_cap.final_pct == null ? "—" : `${data.position_cap.final_pct}%`],
        ["覆盖", data.coverage?.pct != null ? `${(Number(data.coverage.pct) * 100).toFixed(2)}%` : "—"],
      ]));
      if (data.consistency?.stale?.live_vs_regime || data.consistency?.stale?.cap_vs_live) {
        card.append(div("amv-warn", `口径日期不一致：live状态 ${data.consistency.live_state_date || data.consistency.live_date} / regime ${data.consistency.regime_date} / cap ${data.consistency.position_cap_date}`));
      }
      if (data.position_cap.warning) card.append(div("amv-warn", data.position_cap.warning));

      const b = data.breadth || {}, f = data.forecast || {}, ls = data.regime.last_switch;
      card.append(mkGrid([
        ["涨 / 跌", `${b.advance ?? "—"} / ${b.decline ?? "—"}`],
        ["预测", f.pred == null ? "—" : fmtPct(f.pred)],
        ["预测区间", f.p10 == null ? "—" : `${fmtPct(f.p10)} ~ ${fmtPct(f.p90)}`],
        ["最近切换", ls?.date ? `${ls.date} ${ls.dir || ""}` : "—"],
      ]));

      try {
        const aa = await ctx.api.get("/all_a");
        const tag = aa.live_phase === "post_close_transition" ? "（收盘实时）" : (aa.live_phase === "intraday" ? "（实时）" : "");
        card.append(mkGrid([
          ["全A 收盘" + tag, aa.close == null ? "—" : Number(aa.close).toFixed(2)],
          ["全A 涨跌" + tag, aa.pct == null ? "—" : fmtPct(aa.pct)],
          ["距 MA5", aa.dist5_pct == null ? "—" : fmtPct(aa.dist5_pct)],
          ["涨 / 跌家数", `${aa.up_count ?? "—"} / ${aa.down_count ?? "—"}`],
        ]));
      } catch (e) { card.append(div("amv-sub", `全A 快照加载失败：${e.message || e}`)); }

      try {
        const idx = await ctx.api.get("/indices");
        const table = document.createElement("table"); table.className = "amv-table";
        table.innerHTML = "<thead><tr><th>指数</th><th>AMV</th><th>日变化</th></tr></thead><tbody></tbody>";
        const tbody = table.querySelector("tbody");
        (idx.indices || []).slice(0, 6).forEach(r => {
          const tr = document.createElement("tr");
          const ts = r.code === "ALL" ? "880008.SH" : String(r.code || "").trim();
          const nm = r.name || ts;
          if (/^\d{6}\.(SH|SZ|BJ)$/.test(ts)) {
            tr.setAttribute("data-ctx", "stock");
            tr.setAttribute("data-code", ts);
            tr.setAttribute("data-name", nm);
          }
          [r.name || r.code, fmtYi(r.amv), fmtPct(r.amv_pct)].forEach((v, i) => {
            const td = document.createElement("td"); td.textContent = v;
            if (i === 0 && /^\d{6}\.(SH|SZ|BJ)$/.test(ts)) {
              td.setAttribute("data-open-kline", ts);
              td.setAttribute("data-open-name", nm);
              td.style.cursor = "pointer";
            }
            if (i === 2 && r.amv_pct != null) td.className = Number(r.amv_pct) > 0 ? "up" : (Number(r.amv_pct) < 0 ? "down" : "");
            tr.append(td);
          });
          tbody.append(tr);
        });
        card.append(table);
      } catch (e) { card.append(div("amv-sub", `指数表加载失败：${e.message || e}`)); }
    },
    async unmount() { this._root = null; this._ctx = null; },
    async refresh() { if (this._root && this._ctx) await this.mount(this._root, this._ctx); },
  }, {
    id: "amv.hcl", title: "HCL 离散度", slot: "main", order: 35,
    async mount(root, ctx) {
      this._root = root; this._ctx = ctx; root.textContent = "";
      const card = div("amv-card"); root.append(card);
      let data;
      try { data = await ctx.api.get("/hcl"); }
      catch (e) { card.append(div("amv-warn", `HCL 读取失败：${e.message || e}`)); return; }
      if (!data || data.ok === false) {
        card.append(div("amv-warn", `HCL 不可用：${data?.error || data?.detail || "未知"}`)); return;
      }
      const v = data.hcl_raw, d8 = String(data.date || "");
      const pretty = d8.length === 8 ? `${d8.slice(0, 4)}-${d8.slice(4, 6)}-${d8.slice(6)}` : (d8 || "—");
      const top = div("amv-top");
      top.append(
        div(v != null && v > 70 ? "amv-state warn" : "amv-state flat", v == null ? "—" : (v > 70 ? "分化" : (v >= 30 ? "正常" : "混沌"))),
        div("amv-main", v == null ? "—" : Number(v).toFixed(2)),
        div("amv-pct" + (Number(data.chg_1d) >= 0 ? " up" : ""), fmtSigned(data.chg_1d)),
        div("amv-sub", `${pretty} · 3日平滑 ${data.hcl_smooth ?? "—"} · 行业口径`),
      );
      card.append(top);
      if (data.stale) card.append(div("amv-warn", `读数停在 ${pretty}（${data.stale_note || "数据源已停用"}）—— 不是当日值`));
      card.append(mkGrid([
        ["5日变化", fmtSigned(data.chg_5d)],
        ["窗口内分位", data.pct_5y == null ? "—" : `${data.pct_5y}%`],
        ["历史峰值", data.peak_all?.value != null ? `${data.peak_all.value}` : "—"],
        ["峰值日期", data.peak_all?.date || "—"],
      ]), div("amv-sub", "口径：同花顺申万2021 二级行业（90 个，与板块页面同源）90 日累计收益横截面标准差×4（hcl_calc_ths.py 落盘，本卡只读不重算）；区间 30–70 正常、>70 分化；历史仅约 4 年，分位/峰值为窗口内值"));
    },
    async unmount() { this._root = null; this._ctx = null; },
    async refresh() { if (this._root && this._ctx) await this.mount(this._root, this._ctx); },
  }],
};
