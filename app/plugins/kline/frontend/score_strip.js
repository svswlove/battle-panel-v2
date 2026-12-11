// K 线弹窗 · v5 打分与大白话要点提示条（2026-12-09）
//
// 自注册副作用模块（与 labels_layer.js 同架构）：
//   · 不改旧四模块、不改 modal.html / modal.css；legacy_modal.js 只加一行 import；
//   · 挂在 #klineModal .kbox 内 .khead 下方，无论从选股/板块/自选/搜索/复盘/持仓进入 K 线，
//     都能一眼看到个股 v5 通用打分、板块定位、波段阶段、排雷警示与正向亮点；
//   · 随 ↑↓ 切票或左侧列表切票自动更新；非个股（指数/板块/ETF）或 score 插件缺失(404)自动隐藏。
//   · 颜色一律走 themes.css 语义 token（零裸 hex / 零 rgba）。

const CSS_ID = 'kscore-css';
const STRIP_ID = 'kScoreStrip';
const CACHE_TTL_MS = 300000;

const CSS = [
  '#kScoreStrip{display:flex;align-items:center;gap:8px;flex:0 0 auto;min-height:26px;padding:3px 9px;',
  '  margin:0 0 6px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);',
  '  font-family:var(--font-ui);font-size:0.72rem;line-height:1.35;color:var(--fg);overflow:hidden;',
  '  font-variant-numeric:tabular-nums}',
  '#kScoreStrip[hidden]{display:none}',
  '#kScoreStrip .ks-score{display:inline-flex;align-items:baseline;gap:4px;flex:0 0 auto;white-space:nowrap}',
  '#kScoreStrip .ks-lbl{color:var(--dim);font-size:0.68rem}',
  '#kScoreStrip .ks-num{font-weight:700;color:var(--fg-strong)}',
  '#kScoreStrip .ks-g{font-style:normal;font-size:0.66rem;font-weight:700}',
  '#kScoreStrip .ks-g.g-S{color:var(--up)}',
  '#kScoreStrip .ks-g.g-A{color:var(--accent)}',
  '#kScoreStrip .ks-g.g-B{color:var(--fg)}',
  '#kScoreStrip .ks-g.g-C{color:var(--dim)}',
  '#kScoreStrip .ks-g.g-D{color:var(--down)}',
  '#kScoreStrip .ks-sep{color:var(--line);flex:0 0 auto;user-select:none}',
  '#kScoreStrip .ks-sec{color:var(--dim);font-size:0.68rem;white-space:nowrap;flex:0 0 auto}',
  '#kScoreStrip .ks-sec b{color:var(--fg);font-weight:600}',
  '#kScoreStrip .ks-tags{display:flex;align-items:center;gap:4px;flex:1 1 auto;min-width:0;overflow:hidden}',
  '#kScoreStrip .ks-tag{display:inline-flex;align-items:center;flex:0 0 auto;padding:1px 6px;',
  '  border-radius:var(--radius-sm);border:1px solid transparent;font-size:0.65rem;line-height:1.35;white-space:nowrap}',
  '#kScoreStrip .ks-tag.bad{background:var(--danger-bg);color:var(--danger-ink);',
  '  border-color:color-mix(in srgb,var(--danger-solid) 52%,transparent);font-weight:600}',
  '#kScoreStrip .ks-tag.warn{background:var(--warn-bg);color:var(--warn-ink);',
  '  border-color:color-mix(in srgb,var(--warn-solid) 48%,transparent)}',
  '#kScoreStrip .ks-tag.core{background:color-mix(in srgb,var(--p-purple-500) 16%,transparent);',
  '  color:var(--p-purple-300);border-color:color-mix(in srgb,var(--p-purple-500) 48%,transparent);font-weight:600}',
  '#kScoreStrip .ks-tag.good{background:var(--accent-bg);color:var(--accent-ink);',
  '  border-color:color-mix(in srgb,var(--accent-solid) 42%,transparent)}',
  '#kScoreStrip .ks-tag.mut{color:var(--dim);background:transparent;border-color:var(--line-soft)}',
  '#kScoreStrip .ks-asof{margin-left:auto;color:var(--dim);font-size:0.64rem;white-space:nowrap;flex:0 0 auto}',
  '#klineModal .kbox.has-kscore .k-topleft{top:128px}',
  '#klineModal .kbox.has-kscore .k-chart-shield{top:72px}',
].join('\n');

const WAVE_PILL = {
  1: { cls: 'good', txt: '1波建仓', desc: '第1波·建仓' },
  2: { cls: 'core', txt: '2波鱼身', desc: '第2波·拉升鱼身' },
  3: { cls: 'warn', txt: '3波鱼尾', desc: '第3波·冲刺鱼尾' },
};
const CORE_HIGHLIGHTS = new Set(['流畅中军', '板块核心']);
const PINCH_LABEL = {
  core: '核心',
  head: '冲刺防A杀',
  tail: '板块后排',
  red: '硬排雷红灯',
};
const STRAT_LABELS = [
  ['B1', 'B1'],
  ['B2', 'B2'],
  ['BRICK', '砖形图'],
  ['B3', 'B3'],
  ['NEEDLE', '单针'],
  ['F14_LEFT', '左侧底背离'],
];

const _cache = Object.create(null);
let _disabled = false;
let _seq = 0;
let _raf = 0;

/** 仅识别 A 股个股代码（排除指数/板块/ETF/LOF），返回 6 位纯数字代码或空串。 */
export function isStockSymbol(raw) {
  const m = /([0-9]{6})\.(SH|SZ|BJ)\b/i.exec(String(raw || ''));
  if (!m) return '';
  const code6 = m[1];
  const ex = m[2].toUpperCase();
  if (ex === 'SH' && /^(60\d{4}|68[89]\d{3})$/.test(code6)) return code6;
  if (ex === 'SZ' && /^(00\d{4}|30\d{4})$/.test(code6)) return code6;
  if (ex === 'BJ' && /^(4\d{5}|8\d{5}|92\d{4})$/.test(code6)) return code6;
  return '';
}

/** 构造完整悬停体检摘要（多行纯文本）。 */
export function formatCardTooltip(code6, hit, card, asof) {
  const lines = [];
  const c = card || {};
  const score = hit && hit[5] != null ? Number(hit[5]).toFixed(1) : '—';
  const grade = (hit && hit[6]) || '';
  const rankTxt = c.rank != null ? (' · 全A第' + c.rank + '名') : '';
  lines.push('通用打分：' + score + (grade ? ' (' + grade + '级' + rankTxt + ')' : rankTxt));

  const secName = c.sector_name || '';
  const secScore = hit && hit[7] != null ? Number(hit[7]).toFixed(1) : '';
  const secRank = hit && hit[8] != null ? ('第' + hit[8] + '名') : '';
  const pinchTxt = (hit && hit[9] && PINCH_LABEL[hit[9]]) ? (' · ' + PINCH_LABEL[hit[9]]) : '';
  if (secName || secScore) {
    lines.push('板块定位：' + (secName || '所属板块')
      + (secRank ? ' ' + secRank : '')
      + (secScore ? '（板块核心分 ' + secScore + pinchTxt + '）' : ''));
  }

  const wave = hit ? Number(hit[1] || 0) : 0;
  if (wave && WAVE_PILL[wave]) {
    lines.push('波段阶段：' + WAVE_PILL[wave].desc);
  }

  const ss = c.strat_scores;
  if (ss && typeof ss === 'object') {
    const sParts = [];
    for (let i = 0; i < STRAT_LABELS.length; i++) {
      const k = STRAT_LABELS[i][0];
      const lb = STRAT_LABELS[i][1];
      if (ss[k] != null && isFinite(Number(ss[k]))) {
        sParts.push(lb + ' ' + Number(ss[k]).toFixed(1));
      }
    }
    if (sParts.length) lines.push('战法专属分：' + sParts.join(' / '));
  }

  if (hit && hit[4]) lines.push('要点说明：' + hit[4]);
  if (c.grade_reason && (!hit || !hit[4] || String(hit[4]).indexOf(c.grade_reason) < 0)) {
    lines.push('评级依据：' + c.grade_reason);
  }
  lines.push('口径：' + (asof || '—') + ' 收盘日频（盘中不更新）· 代码 ' + code6);
  return lines.join('\n');
}

function ensureCss() {
  if (document.getElementById(CSS_ID)) return;
  const s = document.createElement('style');
  s.id = CSS_ID;
  s.textContent = CSS;
  document.head.appendChild(s);
}

function modalOpen() {
  const m = document.getElementById('klineModal');
  return !!m && m.style.display === 'flex';
}

function curStockCode6() {
  const t = document.getElementById('klineTitle');
  return isStockSymbol(t ? t.textContent : '');
}

function ensureStrip() {
  const box = document.querySelector('#klineModal .kbox');
  if (!box) return { el: null, box: null };
  let el = document.getElementById(STRIP_ID);
  if (!el) {
    el = document.createElement('div');
    el.id = STRIP_ID;
    el.className = 'k-score-strip';
    el.hidden = true;
    const head = box.querySelector('.khead');
    if (head && head.insertAdjacentElement) head.insertAdjacentElement('afterend', el);
    else box.insertBefore(el, box.firstChild);
  }
  return { el, box };
}

function hideStrip() {
  const { el, box } = ensureStrip();
  if (el) el.hidden = true;
  if (box) box.classList.remove('has-kscore');
}

function addNode(parent, tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  parent.appendChild(n);
  return n;
}

function renderStrip(el, box, code6, hit, card, asof) {
  el.textContent = '';
  const scWrap = addNode(el, 'span', 'ks-score');
  addNode(scWrap, 'span', 'ks-lbl', '打分');
  addNode(scWrap, 'span', 'ks-num', hit[5] != null ? Number(hit[5]).toFixed(1) : '—');
  if (hit[6]) addNode(scWrap, 'i', 'ks-g g-' + String(hit[6]), String(hit[6]));

  const secName = (card && card.sector_name) || '';
  const secScore = hit[7] != null ? Number(hit[7]).toFixed(1) : '';
  const secRank = hit[8] != null ? ('#' + hit[8]) : '';
  if (secName || secScore) {
    addNode(el, 'span', 'ks-sep', '｜');
    const secWrap = addNode(el, 'span', 'ks-sec');
    if (secName) addNode(secWrap, 'b', '', secName);
    const tail = [];
    if (secRank) tail.push(secRank);
    if (secScore) tail.push('核心' + secScore);
    if (tail.length) secWrap.appendChild(document.createTextNode((secName ? ' ' : '') + tail.join(' · ')));
  }

  addNode(el, 'span', 'ks-sep', '｜');
  const tagsWrap = addNode(el, 'div', 'ks-tags');
  const alerts = Array.isArray(hit[2]) ? hit[2] : [];
  const wave = Number(hit[1] || 0);
  const highs = Array.isArray(hit[3]) ? hit[3] : [];
  const hasBad = alerts.some((a) => a && a[0] === 'bad');
  const chips = [];

  for (let i = 0; i < alerts.length && chips.length < 3; i++) {
    const a = alerts[i];
    if (a && a[1]) chips.push({ cls: a[0] === 'bad' ? 'bad' : 'warn', txt: a[1] });
  }
  if (wave && WAVE_PILL[wave] && chips.length < 4) {
    chips.push(WAVE_PILL[wave]);
  }
  if (!hasBad) {
    for (let i = 0; i < highs.length && chips.length < 4; i++) {
      const hl = highs[i];
      if (hl) chips.push({ cls: CORE_HIGHLIGHTS.has(hl) ? 'core' : 'good', txt: hl });
    }
  }
  if (!chips.length) {
    addNode(tagsWrap, 'span', 'ks-tag mut', '平稳观察');
  } else {
    for (let i = 0; i < chips.length; i++) {
      addNode(tagsWrap, 'span', 'ks-tag ' + chips[i].cls, chips[i].txt);
    }
  }

  if (asof) {
    const shortAsof = String(asof).length >= 10 ? String(asof).slice(5) : String(asof);
    addNode(el, 'span', 'ks-asof', shortAsof + '收盘');
  }

  el.title = formatCardTooltip(code6, hit, card, asof);
  el.hidden = false;
  box.classList.add('has-kscore');
}

function refreshScoreStrip() {
  if (_disabled || !modalOpen()) {
    hideStrip();
    return;
  }
  const code6 = curStockCode6();
  if (!code6) {
    hideStrip();
    return;
  }
  const { el, box } = ensureStrip();
  if (!el || !box) return;

  const cached = _cache[code6];
  if (cached && (Date.now() - cached.at) < CACHE_TTL_MS) {
    if (cached.hit) renderStrip(el, box, code6, cached.hit, cached.card, cached.asof);
    else hideStrip();
    return;
  }

  const reqSeq = ++_seq;
  fetch('/api/p/score/hints_map?codes=' + encodeURIComponent(code6), { cache: 'no-store' })
    .then(function (res) {
      if (res.status === 404) {
        _disabled = true;
        return null;
      }
      if (!res.ok) return null;
      return res.json();
    })
    .then(function (data) {
      if (reqSeq !== _seq || !modalOpen() || curStockCode6() !== code6) return;
      if (!data || !data.available || !data.map || !data.map[code6]) {
        _cache[code6] = { at: Date.now(), hit: null, card: null, asof: null };
        hideStrip();
        return;
      }
      const hit = data.map[code6];
      const card = (data.cards && data.cards[code6]) || null;
      const asof = data.asof || '';
      _cache[code6] = { at: Date.now(), hit, card, asof };
      renderStrip(el, box, code6, hit, card, asof);
    })
    .catch(function () {
      if (reqSeq === _seq) hideStrip();
    });
}

function schedule() {
  if (_raf) cancelAnimationFrame(_raf);
  _raf = requestAnimationFrame(function () {
    _raf = 0;
    refreshScoreStrip();
  });
}

function bindModal() {
  const modal = document.getElementById('klineModal');
  if (!modal || modal.dataset.kscoreBound === '1') return;
  modal.dataset.kscoreBound = '1';
  new MutationObserver(schedule).observe(modal, { attributes: true, attributeFilter: ['style'] });
  const title = document.getElementById('klineTitle');
  if (title) {
    new MutationObserver(schedule).observe(title, { childList: true, characterData: true, subtree: true });
  }
}

function boot() {
  ensureCss();
  bindModal();
  schedule();
}

const HAS_DOM = typeof window !== 'undefined' && typeof document !== 'undefined'
  && typeof MutationObserver === 'function';

if (HAS_DOM) {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
  } else {
    boot();
  }
  if (!document.getElementById('klineModal')) {
    const mo = new MutationObserver(function () {
      if (!document.getElementById('klineModal')) return;
      mo.disconnect();
      bindModal();
      schedule();
    });
    mo.observe(document.body, { childList: true });
  }
}

export default { refresh: refreshScoreStrip, isStockSymbol, formatCardTooltip };
