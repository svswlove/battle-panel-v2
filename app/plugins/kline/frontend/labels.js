// K 线标签纯函数层：存储、清洗、上限与菜单项
export const KEY = 'klm_labels_v1';
export const ON_KEY = 'klm_labels_on_v1';
export const MAX_PER_CODE = 8;
export const TEXT_MAX = 24;
export const COLORS = ['#ff5b5b', '#ff9f45', '#ffc857', '#35c97f', '#35d6c9', '#4da3ff', '#a88bff', '#aebbcd'];
export const SHAPES = ['fill', 'outline', 'solid'];
export const SHAPE_LABEL = { fill: '填充', outline: '描边', solid: '实心' };
export const DEFAULT_COLOR = COLORS[5];

const ERR_EMPTY = '标签文字不能为空', ERR_GONE = '这条标签已经不在了', ERR_SAVE = '存不下（浏览器存储被禁用或已满）';
const MEM = {};
const _str = (v) => (v == null ? '' : String(v));

function _store(store) {
  if (store) return store;
  try { if (typeof localStorage !== 'undefined') { localStorage.getItem('klm_lab_probe'); return localStorage; } } catch {}
  return { getItem: (k) => (Object.prototype.hasOwnProperty.call(MEM, k) ? MEM[k] : null), setItem: (k, v) => { MEM[k] = String(v); } };
}
const _get = (s, k) => { try { return _store(s).getItem(k); } catch { return null; } };
const _set = (s, k, v) => { try { _store(s).setItem(k, v); return true; } catch { return false; } };

export const cleanText = (raw) => _str(raw).replace(/[\r\n\t]+/g, ' ').replace(/\s{2,}/g, ' ').trim().slice(0, TEXT_MAX);
export const cleanColor = (raw) => { const c = _str(raw).trim().toLowerCase(); return COLORS.includes(c) ? c : DEFAULT_COLOR; };
export const cleanShape = (raw) => { const s = _str(raw).trim(); return SHAPES.includes(s) ? s : 'fill'; };
export function normalizeLabel(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const text = cleanText(raw.text);
  return text ? { text, color: cleanColor(raw.color), shape: cleanShape(raw.shape) } : null;
}

export function readAll(store) {
  const raw = _get(store, KEY);
  if (!raw) return {};
  let obj;
  try { obj = JSON.parse(raw); } catch { return {}; }
  if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return {};
  const out = {};
  for (const code of Object.keys(obj)) {
    const list = (Array.isArray(obj[code]) ? obj[code] : []).map(normalizeLabel).filter(Boolean).slice(0, MAX_PER_CODE);
    if (list.length) out[String(code)] = list;
  }
  return out;
}

export const writeAll = (store, map) => _set(store, KEY, JSON.stringify(map || {}));
export const readCode = (store, code) => readAll(store)[_str(code).trim()] || [];

function _put(store, code, list) {
  const all = readAll(store), key = _str(code).trim();
  if (list.length) all[key] = list; else delete all[key];
  const ok = writeAll(store, all);
  if (ok && typeof window !== 'undefined' && typeof window.__KLINE_LABEL_CHANGED === 'function') {
    try { window.__KLINE_LABEL_CHANGED(key, list); } catch {}
  }
  return { ok, labels: list };
}
const _save = (store, code, list, extra) => {
  const r = _put(store, code, list);
  return Object.assign({ ok: r.ok, reason: r.ok ? '' : ERR_SAVE, labels: r.labels }, extra);
};

export function addLabel(store, code, input) {
  const list = readCode(store, code).slice(), n = normalizeLabel(input);
  if (!n) return { ok: false, reason: ERR_EMPTY, labels: list };
  if (list.length >= MAX_PER_CODE) return { ok: false, reason: `每只票最多 ${MAX_PER_CODE} 条标签，先删一条`, labels: list };
  list.push(n);
  return _save(store, code, list);
}
export function updateLabel(store, code, index, patch) {
  const list = readCode(store, code).slice(), i = Number(index);
  if (!(i >= 0 && i < list.length)) return { ok: false, reason: ERR_GONE, labels: list };
  const cur = list[i], p = patch || {};
  const next = normalizeLabel({ text: p.text !== undefined ? p.text : cur.text, color: p.color !== undefined ? p.color : cur.color, shape: p.shape !== undefined ? p.shape : cur.shape });
  if (!next) return { ok: false, reason: ERR_EMPTY, labels: list };
  list[i] = next;
  return _save(store, code, list);
}
export function removeLabel(store, code, index) {
  const list = readCode(store, code).slice(), i = Number(index);
  if (!(i >= 0 && i < list.length)) return { ok: false, reason: ERR_GONE, labels: list };
  return _save(store, code, list, { removed: list.splice(i, 1)[0] });
}

export const clearCode = (store, code) => _put(store, code, []);
export const readOn = (store) => _get(store, ON_KEY) !== '0';
export const writeOn = (store, on) => _set(store, ON_KEY, on ? '1' : '0');
export const menuItems = (count, on) => [
  { id: 'lab_new', label: '新建标签…' },
  { id: 'lab_show', label: '显示标签', checked: !!on },
  { kind: 'sep' },
  { id: 'lab_clear', label: '清空本图标签', disabled: !count },
];

export default {
  KEY, ON_KEY, MAX_PER_CODE, TEXT_MAX, COLORS, SHAPES, SHAPE_LABEL, DEFAULT_COLOR,
  cleanText, cleanColor, cleanShape, normalizeLabel, readAll, writeAll, readCode,
  addLabel, updateLabel, removeLabel, clearCode, readOn, writeOn, menuItems,
};
