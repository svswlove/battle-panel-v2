// intraday 卡 · 格式化纯函数（零状态零 DOM）
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
export const isNil = (v) => v == null || v === '' || (typeof v === 'number' && !isFinite(v));
export const num = (v, d) => (isNil(v) ? '—' : Number(v).toFixed(d == null ? 2 : d));
export const pct = (v, d) => (isNil(v) ? '—' : (Number(v) > 0 ? '+' : '') + num(v, d) + '%');
export const pp = (v, d) => (isNil(v) ? '—' : (Number(v) > 0 ? '+' : '') + num(v, d) + 'pp');
export const clsUp = (v) => (isNil(v) ? '' : (Number(v) > 0 ? 'up' : (Number(v) < 0 ? 'down' : '')));
export const clsIt = (v) => (isNil(v) ? '' : (Number(v) > 0 ? 'it-up' : (Number(v) < 0 ? 'it-down' : '')));
export const code6 = (ts) => String(ts == null ? '' : ts).split('.')[0];
export const errText = (e) => (e && e.message ? e.message : String(e));
export const fmtAmount = (v) => {
  if (isNil(v)) return '—';
  const n = Number(v);
  return n >= 1e12 ? num(n / 1e12, 2) + ' 万亿' : (n >= 1e8 ? num(n / 1e8, 1) + ' 亿' : num(n, 0));
};
export const dShort = (s) => {
  const x = String(s || '');
  return x.length === 8 ? x.slice(4, 6) + '/' + x.slice(6, 8) : x;
};
