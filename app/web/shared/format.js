// 共享格式化与股票代码纯函数（零 DOM、零网络、Browser + Node 通用）

export const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[c]));

export const isNil = (v) => v == null || v === '' || (typeof v === 'number' && !Number.isFinite(v));

export function num(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function fmtNum(v, d = 2, empty = '—') {
  const n = num(v);
  return n === null ? empty : n.toFixed(d);
}

export function pct(v, d = 2, empty = '—') {
  const n = num(v);
  return n === null ? empty : (n > 0 ? '+' : '') + n.toFixed(d) + '%';
}

export function fmtRatioPct(ratio, d = 1, empty = '缺') {
  const n = num(ratio);
  return n === null ? empty : (n * 100).toFixed(d) + '%';
}

export function pp(v, d = 2, empty = '—') {
  const n = num(v);
  return n === null ? empty : (n > 0 ? '+' : '') + n.toFixed(d) + 'pp';
}

export function fmtAmt(v, empty = '—') {
  const n = num(v);
  if (n === null) return empty;
  if (Math.abs(n) >= 1e12) return (n / 1e12).toFixed(2) + ' 万亿';
  if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(1) + ' 亿';
  return n.toFixed(0);
}

export function clsSign(v, upCls = 'up', dnCls = 'down') {
  const n = num(v);
  if (n === null || n === 0) return '';
  return n > 0 ? upCls : dnCls;
}

export const code6 = (code) => String(code == null ? '' : code).split('.')[0];

export function normalizeStockCode(code) {
  const s = String(code || '').trim();
  if (!s || s.indexOf('.') >= 0 || !/^\d{6}$/.test(s)) return s;
  if (/^92\d{4}$/.test(s)) return s + '.BJ';
  const head = s.charAt(0);
  if (head === '6' || head === '5') return s + '.SH';
  if (head === '4' || head === '8') return s + '.BJ';
  if (head === '9') return s + '.SH';
  return s + '.SZ';
}

export function isIndexCode(code) {
  const u = String(code || '').toUpperCase();
  if (u.endsWith('.TI') || u.endsWith('.BK') || u.startsWith('BK') || u.endsWith('.CSI')) return true;
  if (u.endsWith('.SH') && /^000\d{3}/.test(u)) return true;
  if (u.endsWith('.SZ') && /^399\d{3}/.test(u)) return true;
  return false;
}

export function kTsPlayable(ts) {
  const s = ts == null ? '' : String(ts).trim();
  if (!s) return false;
  if (/^\d{6}\.(SH|SZ|BJ)$/.test(s)) return true;
  return /^[023569]\d{5}$/.test(s);
}

export const errText = (e) => (e && e.message) ? e.message : String(e);

export function fmtMtime(ns) {
  if (ns === null || ns === undefined || ns === '') return null;
  const t = Number(ns);
  if (!Number.isFinite(t) || t <= 0) return null;
  const d = new Date(t / 1e6);
  if (Number.isNaN(d.getTime())) return null;
  const p = (x) => String(x).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate())
    + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
}

export const dShort = (s) => (String(s || '').length === 8
  ? String(s).slice(4, 6) + '/' + String(s).slice(6, 8)
  : String(s || ''));
