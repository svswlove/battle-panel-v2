// 复盘卡片 · 视图与格式辅助（从 frontend.js 拆出）
import { esc } from '/web/shared/format.js';

const PAPER_CSS_ID = 'review-paper-css';
const GUIDE_LABELS = ['原因', '缺文件', '缺产物', '放这里', '怎么生成', '怎么产', '兜底'];

export function guideHtml(title, detail, foot, actionHtml) {
  const rows = String(detail == null ? '' : detail).split(/\r?\n/).map((x) => x.trim()).filter(Boolean).map((txt) => {
    const lb = GUIDE_LABELS.find((x) => txt.startsWith(x + '：'));
    return lb
      ? `<div class="rv-guide-row"><span class="rv-guide-lb">${esc(lb)}</span><span class="rv-guide-v">${esc(txt.slice(lb.length + 1))}</span></div>`
      : `<p class="rv-guide-intro">${esc(txt)}</p>`;
  }).join('');
  return `<div class="rv-guide"><h2 class="rv-guide-h">${esc(title)}</h2>${rows}`
    + `${actionHtml ? `<div class="rv-guide-act">${actionHtml}</div>` : ''}${foot ? `<div class="rv-guide-foot">${esc(foot)}</div>` : ''}</div>`;
}

export function fmtMtime(ns) {
  if (ns === null || ns === undefined || ns === '') return null;
  const t = Number(ns);
  if (!isFinite(t) || t <= 0) return null;
  const d = new Date(t / 1e6);
  if (isNaN(d.getTime())) return null;
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export const curTheme = () => { try { return document.documentElement.getAttribute('data-theme') || 'dark'; } catch (_) { return 'dark'; } };
export const chartsHtml = (ch = {}) => (ch && ch.swimlane ? `<div class="rv-chart">${ch.swimlane}</div>` : '') + (ch && ch.track ? `<div class="rv-chart">${ch.track}</div>` : '');
export const toplineHtml = (d, kind) => {
  const upd = fmtMtime(d.mtime_ns), date = d.date || ((d.meta || {}).trade_date) || '—';
  const cacheCn = d.cache === 'hit' ? '命中' : (d.cache === 'miss' ? '新绘' : (d.cache || '—'));
  return `<div class="src rv-topline">复盘文件: ${esc(d.file || '')} ｜ 归属交易日: ${esc(date)} ｜ 最后更新时间: ${upd ? esc(upd) : '不可用'} ｜ 渲染: ${kind} ｜ 缓存: ${esc(cacheCn)}</div>`;
};
export const injectPaperCss = (css) => {
  if (!css || typeof document === 'undefined') return;
  const el = document.getElementById(PAPER_CSS_ID) || document.head.appendChild(Object.assign(document.createElement('style'), { id: PAPER_CSS_ID }));
  if (el.textContent !== css) el.textContent = css;
};

export function normIsoDate(raw) {
  const m = String(raw == null ? '' : raw).trim().match(/^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$/);
  return m ? `${m[1]}-${m[2]}-${m[3]}` : '';
}

export function dateNavHtml(dates, curDate, selDate) {
  const base = Array.isArray(dates) ? dates.map(normIsoDate).filter(Boolean) : [];
  const latest = base[0] || '', sel = normIsoDate(selDate), active = sel || normIsoDate(curDate) || latest;
  const opts = Array.from(new Set((active ? [active] : []).concat(base))).sort().reverse();
  const idx = active ? opts.indexOf(active) : -1;
  const hasPrev = idx >= 0 && idx < opts.length - 1, hasNext = idx > 0;
  const showLatest = Boolean(latest ? (active && active !== latest) : sel);
  const optHtml = opts.length
    ? opts.map((d) => `<option value="${esc(d)}"${d === active ? ' selected' : ''}>${esc(d)}</option>`).join('')
    : '<option value="">暂无复盘</option>';
  return `<button type="button" class="rv-date-step" data-rvdate-step="prev" title="上一交易日（更早）" aria-label="上一交易日"${hasPrev ? '' : ' disabled'}>‹</button>`
    + `<span class="rv-date-sel-wrap"><select class="rv-date-sel" data-rvdate-sel="1" aria-label="选择历史复盘日期" title="切换历史复盘日期"${opts.length ? '' : ' disabled'}>${optHtml}</select><i class="rv-date-caret" aria-hidden="true">▾</i></span>`
    + `<button type="button" class="rv-date-step" data-rvdate-step="next" title="下一交易日（更近）" aria-label="下一交易日"${hasNext ? '' : ' disabled'}>›</button>`
    + (showLatest ? '<button type="button" class="rv-date-latest" data-rvdate-latest="1" title="回到最新可用复盘日">回最新</button>' : '');
}

const sgn = (v, n) => (v == null ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(n));
const fixed = (v, n) => (v == null ? '—' : Number(v).toFixed(n));
const clsOf = (v) => (v == null ? 'rv-six-plain' : v > 0 ? 'rv-six-up' : v < 0 ? 'rv-six-down' : 'rv-six-plain');
const fmtYi = (v) => (v == null ? '—' : `${Math.round(v).toLocaleString('zh-CN')} 亿`);
const CHIP_KEY = { persistent_inflow: 'd5', cold_divergence: 'd5', strong_resonance: 'limitup', resonance_outflow: 'd1', leverage_divergence: 'pct', limitup_concentration: 'n' };
const fallbackChip = (r, key) => ({
  name: r.name,
  metric: key === 'limitup' ? `涨停 ${r.limitup} 家` : key === 'd1' ? `d1 ${sgn(r.d1, 3)}`
    : key === 'pct' ? `${sgn(r.pct, 2)}%` : key === 'n' ? `${r.n} 家` : `d5 ${sgn(r.d5, 3)}`,
});
const codeIndex = (rows) => Object.fromEntries((rows || []).filter((r) => r && r.name && r.code).map((r) => [String(r.name), r.code]));
const linkAttrs = (code, name) => (code ? ` data-code="${esc(code)}" data-open-amv="${esc(code)}" data-open-name="${esc(name)}" data-name="${esc(name)}"` : '');
const renderTbl = (cols, rows, rowFn) => (!rows || !rows.length ? '<div class="rv-miss">无明细</div>'
  : `<table class="rv-six-tbl"><thead><tr>${cols.map((c) => `<th>${c}</th>`).join('')}</tr></thead><tbody>${rows.map(rowFn).join('')}</tbody></table>`);
const sixDetail = (cell) => {
  if (cell.key === 'limitup_concentration') {
    const t = cell.total_limitup || 1;
    return `<details class="rv-six-d"><summary>各行业板块涨停家数与集中度分量</summary>${renderTbl(
      ['行业板块', '涨停家数', '占比', '集中度分量'], cell.rows,
      (r) => `<tr><td class="nm">${esc(r.name)}</td><td>${r.n}</td><td>${fixed(r.n / t, 4)}</td><td>${fixed(r.hhi_part, 6)}</td></tr>`,
    )}</details>`;
  }
  const matched = cell.matched || cell.rows || [];
  return `<details class="rv-six-d"><summary>底层明细（命中 ${matched.length}）</summary>${renderTbl(
    ['板块', '涨跌%', '1日份额', '5日份额', '状态', '涨停', '份额%'], matched,
    (r) => `<tr><td class="nm"${linkAttrs(r.code, r.name)}>${esc(r.name)}</td><td class="${clsOf(r.pct)}">${sgn(r.pct, 2)}</td>`
      + `<td class="${clsOf(r.d1)}">${sgn(r.d1, 3)}</td><td class="${clsOf(r.d5)}">${sgn(r.d5, 3)}</td>`
      + `<td>${esc(r.state == null ? '—' : r.state)}</td><td>${r.limitup == null ? '—' : r.limitup}</td><td>${fixed(r.share == null ? null : r.share * 100, 2)}</td></tr>`,
  )}</details>`;
};

export const sixCard = (cell, i) => {
  const rows = cell.rows || [], key = CHIP_KEY[cell.key] || 'd5';
  const chips = (cell.chips && cell.chips.length) ? cell.chips : rows.slice(0, 5).map((r) => fallbackChip(r, key));
  const codeOf = codeIndex(rows.concat(cell.matched || [])), act = cell.action && String(cell.action).trim();
  const count = cell.n_matched != null ? cell.n_matched : rows.length;
  const chipsHtml = chips.length ? chips.map((c) => {
    const cd = codeOf[String(c.name)] || null;
    return `<span class="rv-six-chip${cd ? ' rv-link' : ''}"${linkAttrs(cd, c.name)}${cd ? ' title="左键开板块详情 · 右键出板块菜单"' : ''}>`
      + `${esc(c.name)}<em>（${esc(c.metric)}）</em>${cell.key === 'strong_resonance' && c.state && c.state !== '多' ? '<i class="rv-six-flag">未转多</i>' : ''}</span>`;
  }).join('') : `<span class="rv-six-chip">${esc(cell.empty_note || '无命中')}</span>`;
  return `<article class="rv-six-card c${i + 1}" data-key="${esc(cell.key)}">`
    + `<div class="rv-six-hd"><span class="rv-six-no">${esc(cell.no || ('0' + (i + 1)).slice(-2))}</span><b>${esc(cell.title || cell.short || cell.key)}</b>`
    + `<span class="rv-six-tag">${cell.key === 'limitup_concentration' ? `覆盖 ${esc(cell.coverage || '—')}` : `命中 ${count} 个`}</span></div>`
    + `<div class="rv-six-chips">${chipsHtml}</div><div class="rv-six-basis">${esc(cell.basis || cell.criteria || '')}</div>`
    + (act ? `<div class="rv-six-act"><span class="lb">动作</span>${esc(act)}</div>` : '<div class="rv-six-act pending"><span class="lb">动作</span>待填（夏天写）</div>')
    + `${sixDetail(cell)}</article>`;
};

export const fallbackHeadline = (d) => {
  const t = d.temperature || {}, gate = t.gate || {}, br = t.breadth || {}, lu = t.limitup || {}, vs = t.amv_vs_ma10 || {}, ex = t.excess || {};
  const exTxt = ex.value != null ? `，${vs.position === 'below' ? '低于' : '高于'} MA10 ${Math.abs(Math.round(ex.value)).toLocaleString('zh-CN')} 亿（${sgn(ex.pct, 2)}%）` : '';
  const stateTxt = `state=${esc(t.state == null ? '—' : t.state)}${vs.unconfirmed ? '·单轨未确认' : (t.resonance ? '·共振' : '')}`;
  const parts = [`今日 AMV ${fmtYi((t.amv || {}).value)}${exTxt}，${stateTxt}`].concat(gate.pct != null ? [`闸门 ${gate.pct}%`] : []);
  const inner = [].concat(br.ratio_pct != null ? [`多头家数 ${br.ratio_pct}%`] : [], lu.zt != null ? [`涨停 ${lu.zt} 家`] : []);
  return parts.join('、') + (inner.length ? `（${inner.join('、')}）` : '');
};

export const sixTempBar = (d) => {
  const t = d.temperature || {}, ex = t.excess || {}, vs = t.amv_vs_ma10 || {}, gate = t.gate || {}, br = t.breadth || {}, lu = t.limitup || {}, sw = t.switch || {};
  const cells = [
    ['AMV', fmtYi((t.amv || {}).value), null],
    ['MA10', fmtYi((t.ma10 || {}).value), null],
    [vs.position === 'below' ? '低于 MA10' : '高于 MA10', ex.value == null ? '—' : `${Math.abs(ex.value).toFixed(2)} 亿（${sgn(ex.pct, 2)}%）`, ex.value == null ? null : (ex.value < 0 ? 'down' : 'up')],
    ['多空状态', `${t.state == null ? '—' : t.state}${vs.unconfirmed ? ' · 单轨未确认' : ''}${sw.date ? ` · 第 ${t.day_n == null ? '—' : t.day_n} 天` : ''}`, vs.unconfirmed ? 'warn' : null],
    ['闸门', `${gate.pct == null ? '—' : `${gate.pct}%`}${gate.amount == null ? '' : ` · ${(gate.amount / 1e4).toFixed(2)} 万`}`, null],
    ['多头 / 涨停', `${br.ratio_pct == null ? '—' : `${br.ratio_pct}%`} / ${lu.zt == null ? '—' : lu.zt} 家`, null],
  ];
  return `<div class="rv-six-temp">${cells.map(([k, v, cls]) => `<div><span>${esc(k)}</span><b${cls ? ` class="rv-six-${cls}"` : ''}>${esc(v)}</b></div>`).join('')}</div>`;
};
