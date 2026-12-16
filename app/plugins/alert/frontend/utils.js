// 预警页 · 纯工具函数与轻量 DOM 构造（import 期零 DOM 副作用，Browser + Node 通用）。

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC_MAP[c]);

export function finiteNum(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export const fmtNum = (v, d = 2, empty = '—') => { const n = finiteNum(v); return n === null ? empty : n.toFixed(d); };
export const fmtSignedPct = (v, d = 1, empty = '—') => { const n = finiteNum(v); return n === null ? empty : (n > 0 ? '+' : '') + n.toFixed(d) + '%'; };

export function t8(v) {
  const s = String(v == null ? '' : v);
  const m = s.match(/(\d{2}:\d{2}:\d{2})/);
  return m ? m[1] : (s || '—');
}

export function ageText(sec) {
  const n = finiteNum(sec);
  if (n === null || n < 0) return '—';
  return n < 60 ? Math.round(n) + ' 秒前' : (n < 3600 ? Math.floor(n / 60) + ' 分钟前' : (n / 3600).toFixed(1) + ' 小时前');
}

export function normalizeStockCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.includes('.') || !/^\d{6}$/.test(s)) return s;
  if (/^92\d{4}$/.test(s) || s[0] === '4' || s[0] === '8') return s + '.BJ';
  return s + (s[0] === '6' || s[0] === '5' || s[0] === '9' ? '.SH' : '.SZ');
}

export function el(tag, cls, txt, attrs) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (txt != null) node.textContent = String(txt);
  if (attrs) {
    Object.entries(attrs).forEach(([k, v]) => {
      if (v === undefined || v === null) return;
      if (k === 'data') Object.entries(v).forEach(([dk, dv]) => { if (dv != null) node.dataset[dk] = String(dv); });
      else if (k.startsWith('aria-') || k === 'role') node.setAttribute(k, String(v));
      else node[k] = v;
    });
  }
  return node;
}

export const div = (cls, txt, attrs) => el('div', cls, txt, attrs);
export const btn = (label, cls, act, data) => el('button', 'al-btn' + (cls ? ' ' + cls : ''), label, {
  type: 'button', data: act ? { ...data, act } : data,
});
