// 复盘卡片 · 视图与格式辅助（从 frontend.js 拆出）

import { esc } from '/web/shared/format.js';

const LS_MODE = 'panel_rv_mode';
const PAPER_CSS_ID = 'review-paper-css';

const GUIDE_LABELS = ['原因', '缺文件', '缺产物', '放这里', '怎么生成', '怎么产', '兜底'];
export function guideHtml(title, detail, foot) {
  const lines = String(detail == null ? '' : detail)
    .split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
  const rows = lines.map((txt) => {
    const lb = GUIDE_LABELS.find((x) => txt.indexOf(x + '：') === 0);
    if (!lb) return '<p class="rv-guide-intro">' + esc(txt) + '</p>';
    return '<div class="rv-guide-row"><span class="rv-guide-lb">' + esc(lb) + '</span>'
+ '<span class="rv-guide-v">' + esc(txt.slice(lb.length + 1)) + '</span></div>';
  }).join('');
  return '<div class="rv-guide"><h2 class="rv-guide-h">' + esc(title) + '</h2>' + rows
    + (foot ? '<div class="rv-guide-foot">' + esc(foot) + '</div>' : '') + '</div>';
}

export function fmtMtime(ns) {
  if (ns === null || ns === undefined || ns === '') return null;
  const t = Number(ns);
  if (!isFinite(t) || t <= 0) return null;
  const d = new Date(t / 1e6);
  if (isNaN(d.getTime())) return null;
  const p = (x) => String(x).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate())
    + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
}

export function lsGetMode() {
  try { return localStorage.getItem(LS_MODE) === 'full' ? 'full' : 'brief'; } catch (e) { return 'brief'; }
}

export function lsSetMode(m) {
  try { localStorage.setItem(LS_MODE, m); } catch (e) { /* 存储不可用不阻断 */ }
}

export function curTheme() {
  try { return document.documentElement.getAttribute('data-theme') || 'dark'; } catch (e) { return 'dark'; }
}

export function chartsHtml(charts) {
  const ch = charts || {};
  let out = '';
  if (ch.swimlane) out += '<div class="rv-chart">' + ch.swimlane + '</div>';
  if (ch.track) out += '<div class="rv-chart">' + ch.track + '</div>';
  return out;
}

export function toplineHtml(d, kind) {
  const upd = fmtMtime(d.mtime_ns);
  const date = d.date || ((d.meta || {}).trade_date) || '—';
  return '<div class="src rv-topline">复盘文件: ' + esc(d.file || '') + ' ｜ 归属交易日: '
    + esc(date) + ' ｜ 最后更新时间: ' + (upd ? esc(upd) : '不可用')
    + ' ｜ 渲染: ' + kind + ' ｜ 缓存: ' + esc(d.cache || '—') + '</div>';
}

export function injectPaperCss(css) {
  if (!css || typeof document === 'undefined') return;
  let el = document.getElementById(PAPER_CSS_ID);
  if (!el) {
    el = document.createElement('style');
    el.id = PAPER_CSS_ID;
    document.head.appendChild(el);
  }
  if (el.textContent !== css) el.textContent = css;
}

const sgn = (v, n) => (v == null ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(n));
const fixed = (v, n) => (v == null ? '—' : Number(v).toFixed(n));
const clsOf = (v) => (v == null ? 'rv-six-plain' : v > 0 ? 'rv-six-up' : v < 0 ? 'rv-six-down' : 'rv-six-plain');
const CHIP_KEY = { persistent_inflow: 'd5', cold_divergence: 'd5', strong_resonance: 'limitup',
  resonance_outflow: 'd1', leverage_divergence: 'pct', limitup_concentration: 'n' };

// 旧产物（11-02 生成于版式 v2 之前）无 chips/basis：用已有字段现拼展示文本，不自算口径。
const fallbackChip = (r, key) => ({
  name: r.name,
  metric: key === 'limitup' ? '涨停 ' + r.limitup + ' 家'
    : key === 'd1' ? 'd1 ' + sgn(r.d1, 3)
      : key === 'pct' ? sgn(r.pct, 2) + '%'
        : key === 'n' ? r.n + ' 家' : 'd5 ' + sgn(r.d5, 3),
});

/* 2026-11-05（标注 78 主人：复盘页板块点不动）：chips 本身只有 name/metric，
   **code 在 cell.rows / cell.matched 里**（如 881279.TI）。这里按名称建索引，
   给 chip 补 data-code + data-open-amv ⇒ 左键走壳的板块详情、右键出板块菜单。 */
const codeIndex = (rows) => {
  const m = {};
  (rows || []).forEach((r) => { if (r && r.name && r.code) m[String(r.name)] = r.code; });
  return m;
};
const linkAttrs = (code, name) => (code
  ? ' data-code="' + esc(code) + '" data-open-amv="' + esc(code)
    + '" data-open-name="' + esc(name) + '" data-name="' + esc(name) + '"'
  : '');

const sixTbl = (rows) => {
  if (!rows || !rows.length) return '<div class="rv-miss">无明细</div>';
  return '<table class="rv-six-tbl"><thead><tr><th>板块</th><th>价%</th><th>d1 pp</th>'
    + '<th>d5 pp</th><th>状态</th><th>涨停</th><th>份额%</th></tr></thead><tbody>'
    + rows.map((r) => '<tr><td class="nm"' + linkAttrs(r.code, r.name) + '>' + esc(r.name) + '</td>'
      + '<td class="' + clsOf(r.pct) + '">' + sgn(r.pct, 2) + '</td>'
      + '<td class="' + clsOf(r.d1) + '">' + sgn(r.d1, 3) + '</td>'
      + '<td class="' + clsOf(r.d5) + '">' + sgn(r.d5, 3) + '</td>'
      + '<td>' + esc(r.state == null ? '—' : r.state) + '</td>'
      + '<td>' + (r.limitup == null ? '—' : r.limitup) + '</td>'
      + '<td>' + fixed(r.share == null ? null : r.share * 100, 2) + '</td></tr>').join('')
    + '</tbody></table>';
};

const sixHhiTbl = (rows, total) => {
  if (!rows || !rows.length) return '<div class="rv-miss">无明细</div>';
  return '<table class="rv-six-tbl"><thead><tr><th>L2 板块</th><th>涨停家数</th><th>n/N</th>'
    + '<th>(n/N)²</th></tr></thead><tbody>'
    + rows.map((r) => '<tr><td class="nm">' + esc(r.name) + '</td><td>' + r.n + '</td>'
      + '<td>' + fixed(r.n / (total || 1), 4) + '</td><td>' + fixed(r.hhi_part, 6) + '</td></tr>').join('')
    + '</tbody></table>';
};

const sixDetail = (cell) => {
  if (cell.key === 'limitup_concentration') {
    return '<details class="rv-six-d"><summary>各 L2 涨停家数与 HHI 分量</summary>'
      + sixHhiTbl(cell.rows || [], cell.total_limitup) + '</details>';
  }
  const matched = cell.matched || cell.rows || [];
  return '<details class="rv-six-d"><summary>底层明细（命中 ' + matched.length + '）</summary>'
    + sixTbl(matched) + '</details>';
};

const sixCard = (cell, i) => {
  const rows = cell.rows || [];
  const key = CHIP_KEY[cell.key] || 'd5';
  const chips = (cell.chips && cell.chips.length) ? cell.chips
    : rows.slice(0, 5).map((r) => fallbackChip(r, key));
  const codeOf = codeIndex(rows.concat(cell.matched || []));
  const act = cell.action && String(cell.action).trim();
  const count = cell.n_matched != null ? cell.n_matched : rows.length;
  return '<article class="rv-six-card c' + (i + 1) + '" data-key="' + esc(cell.key) + '">'
    + '<div class="rv-six-hd"><span class="rv-six-no">' + esc(cell.no || ('0' + (i + 1)).slice(-2))
    + '</span><b>' + esc(cell.title || cell.short || cell.key) + '</b>'
    + '<span class="rv-six-tag">' + (cell.key === 'limitup_concentration'
      ? ('覆盖 ' + esc(cell.coverage || '—'))
      : ('命中 ' + count + ' 个')) + '</span></div>'
    + (chips.length
      ? '<div class="rv-six-chips">' + chips.map((c) => {
        const cd = codeOf[String(c.name)] || null;
        return '<span class="rv-six-chip' + (cd ? ' rv-link' : '') + '"' + linkAttrs(cd, c.name) + ''
          + (cd ? ' title="左键开板块详情 · 右键出板块菜单"' : '') + '>' + esc(c.name)
          + '<em>（' + esc(c.metric) + '）</em>'
          + (cell.key === 'strong_resonance' && c.state && c.state !== '多'
            ? '<i class="rv-six-flag">未转多</i>' : '') + '</span>';
      }).join('') + '</div>'
      : '<div class="rv-six-chips"><span class="rv-six-chip">'
        + esc(cell.empty_note || '无命中') + '</span></div>')
    + '<div class="rv-six-basis">' + esc(cell.basis || cell.criteria || '') + '</div>'
    + (act ? '<div class="rv-six-act"><span class="lb">动作</span>' + esc(act) + '</div>'
      : '<div class="rv-six-act pending"><span class="lb">动作</span>待填（夏天写）</div>')
    + sixDetail(cell)
    + '</article>';
};

const fallbackHeadline = (d) => {
  const t = d.temperature || {};
  const gate = t.gate || {};
  const br = t.breadth || {};
  const lu = t.limitup || {};
  const vs = t.amv_vs_ma10 || {};
  const ex = t.excess || {};
  const amv = (t.amv || {}).value;
  const ma10 = (t.ma10 || {}).value;
  // A：旧产物没有 headline 时也不许只写「AMV 多」
  let head = '今日 AMV ' + (amv == null ? '—' : Math.round(amv).toLocaleString('zh-CN')) + ' 亿';
  if (ex.value != null) {
    head += '，' + (vs.position === 'below' ? '低于' : '高于') + ' MA10 '
      + Math.abs(Math.round(ex.value)).toLocaleString('zh-CN') + ' 亿（' + sgn(ex.pct, 2) + '%）';
  }
  const stateTxt = 'state=' + esc(t.state == null ? '—' : t.state)
    + (vs.unconfirmed ? '·单轨未确认' : (t.resonance ? '·共振' : ''));
  const parts = [head + '，' + stateTxt];
  if (gate.pct != null) parts.push('闸门 ' + gate.pct + '%');
  const inner = [];
  if (br.ratio_pct != null) inner.push('多头家数 ' + br.ratio_pct + '%');
  if (lu.zt != null) inner.push('涨停 ' + lu.zt + ' 家');
  return parts.join('、') + (inner.length ? '（' + inner.join('、') + '）' : '');
};

// 温度区（A：显式给 AMV / MA10 / 差额 / state / 闸门 / 多头 / 涨停；state=多 但低于 MA10 → 单轨未确认）
const sixTempBar = (d) => {
  const t = d.temperature || {};
  const ex = t.excess || {};
  const vs = t.amv_vs_ma10 || {};
  const gate = t.gate || {};
  const br = t.breadth || {};
  const lu = t.limitup || {};
  const sw = t.switch || {};
  const amv = (t.amv || {}).value;
  const ma10 = (t.ma10 || {}).value;
  const cells = [
    ['AMV', amv == null ? '—' : Math.round(amv).toLocaleString('zh-CN') + ' 亿', null],
    ['MA10', ma10 == null ? '—' : Math.round(ma10).toLocaleString('zh-CN') + ' 亿', null],
    [(vs.position === 'below' ? '低于 MA10' : '高于 MA10'),
      ex.value == null ? '—' : Math.abs(ex.value).toFixed(2) + ' 亿（' + sgn(ex.pct, 2) + '%）',
      ex.value == null ? null : (ex.value < 0 ? 'down' : 'up')],
    ['state', (t.state == null ? '—' : t.state) + (vs.unconfirmed ? ' · 单轨未确认' : '')
      + (sw.date ? ' · 第 ' + (t.day_n == null ? '—' : t.day_n) + ' 天' : ''),
      vs.unconfirmed ? 'warn' : null],
    ['闸门', (gate.pct == null ? '—' : gate.pct + '%')
      + (gate.amount == null ? '' : ' · ' + (gate.amount / 1e4).toFixed(2) + ' 万'), null],
    ['多头 / 涨停', (br.ratio_pct == null ? '—' : br.ratio_pct + '%') + ' / '
      + (lu.zt == null ? '—' : lu.zt) + ' 家', null],
  ];
  return '<div class="rv-six-temp">' + cells.map(([k, v, cls]) =>
    '<div><span>' + esc(k) + '</span><b' + (cls ? ' class="rv-six-' + cls + '"' : '') + '>'
    + esc(v) + '</b></div>').join('') + '</div>';
};
