// 共享格式化与股票代码纯函数（零 DOM、零网络、Browser + Node 通用）
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ESC_MAP[c]);
export const isNil = (v) => v == null || v === '' || (typeof v === 'number' && !Number.isFinite(v));
export const num = (v) => { if (v === null || v === undefined || v === '') return null; const n = Number(v); return Number.isFinite(n) ? n : null; };
export const fmtNum = (v, d = 2, empty = '—') => { const n = num(v); return n === null ? empty : n.toFixed(d); };
export const pct = (v, d = 2, empty = '—') => { const n = num(v); return n === null ? empty : `${n > 0 ? '+' : ''}${n.toFixed(d)}%`; };
export const fmtRatioPct = (ratio, d = 1, empty = '缺') => { const n = num(ratio); return n === null ? empty : `${(n * 100).toFixed(d)}%`; };
export const pp = (v, d = 2, empty = '—') => { const n = num(v); return n === null ? empty : `${n > 0 ? '+' : ''}${n.toFixed(d)}pp`; };
export const fmtAmt = (v, empty = '—') => {
  const n = num(v);
  if (n === null) return empty;
  if (Math.abs(n) >= 1e12) return `${(n / 1e12).toFixed(2)} 万亿`;
  if (Math.abs(n) >= 1e8) return `${(n / 1e8).toFixed(1)} 亿`;
  return n.toFixed(0);
};
export const clsSign = (v, upCls = 'up', dnCls = 'down') => { const n = num(v); return !n ? '' : (n > 0 ? upCls : dnCls); };
export const code6 = (code) => String(code ?? '').split('.')[0];

export function normalizeStockCode(code) {
  const s = String(code || '').trim();
  if (!s || s.includes('.') || !/^\d{6}$/.test(s)) return s;
  if (/^92\d{4}$/.test(s)) return `${s}.BJ`;
  const h = s[0];
  if (h === '6' || h === '5' || h === '9') return `${s}.SH`;
  return `${s}.${h === '4' || h === '8' ? 'BJ' : 'SZ'}`;
}

export function isIndexCode(code) {
  const u = String(code || '').toUpperCase();
  return u.endsWith('.TI') || u.endsWith('.BK') || u.startsWith('BK') || u.endsWith('.CSI')
    || (u.endsWith('.SH') && /^000\d{3}/.test(u)) || (u.endsWith('.SZ') && /^399\d{3}/.test(u));
}

export function kTsPlayable(ts) {
  const s = String(ts ?? '').trim();
  return /^\d{6}\.(SH|SZ|BJ)$/.test(s) || /^[023569]\d{5}$/.test(s);
}

export const errText = (e) => (e?.message ? e.message : String(e));

export function fmtMtime(ns) {
  const t = num(ns);
  if (t === null || t <= 0) return null;
  const d = new Date(t / 1e6);
  if (Number.isNaN(d.getTime())) return null;
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export const dShort = (s) => { const str = String(s || ''); return str.length === 8 ? `${str.slice(4, 6)}/${str.slice(6, 8)}` : str; };
