// 共享 DOM / 样式注入 / 主题 token / localStorage / 剪贴板工具
const defDoc = () => (typeof document !== 'undefined' ? document : null);

export function ensureCss(id, css, doc = defDoc()) {
  if (!doc?.head) return null;
  let el = doc.getElementById(id);
  if (el) return el;
  el = Object.assign(doc.createElement('style'), { id, textContent: css });
  doc.head.appendChild(el);
  return el;
}

export function scopeCss(css, rootSel) {
  const prefix = String(rootSel || '').trim();
  if (!prefix) return String(css || '');
  return String(css || '').split('\n').map((line) => {
    const t = line.trim(), brace = t.indexOf('{');
    if (!t || brace < 0 || /^(?:\/\*|\*|@|\})/.test(t)) return line;
    const head = t.slice(0, brace).trim();
    if (!head || head.startsWith('--')) return line;
    const scoped = head.split(',').map((s) => { const sel = s.trim(); return sel ? `${prefix} ${sel}` : sel; }).join(', ');
    return `  ${scoped} ${t.slice(brace)}`;
  }).join('\n');
}

export function el(tag, cls, text, doc = defDoc()) {
  if (!doc) return null;
  const node = doc.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = String(text);
  return node;
}

export function div(cls, html, doc = defDoc()) {
  const node = el('div', cls, null, doc);
  if (node && html != null) node.innerHTML = String(html);
  return node;
}

export function svgEl(tag, attrs, doc = defDoc()) {
  if (!doc) return null;
  const node = doc.createElementNS('http://www.w3.org/2000/svg', tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) if (v != null) node.setAttribute(k, String(v));
  return node;
}

export const tok = (name, fallback) => { try { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback; } catch { return fallback; } };
export const palette = () => ({
  up: tok('--up-solid', 'currentColor'), down: tok('--down-solid', 'currentColor'),
  upBg: tok('--up-bg', 'transparent'), downBg: tok('--down-bg', 'transparent'),
  accent: tok('--accent', 'currentColor'), warn: tok('--warn-solid', 'currentColor'),
  dim: tok('--dim', 'currentColor'), fg: tok('--fg', 'currentColor'),
  line: tok('--line', 'currentColor'), grid: tok('--line-soft', 'transparent'), mono: tok('--font-mono', 'monospace'),
});

export const lsGet = (key, fallback = null) => { try { const v = localStorage.getItem(key); return v === null ? fallback : v; } catch { return fallback; } };
export const lsSet = (key, value) => { try { localStorage.setItem(key, String(value)); return true; } catch { return false; } };
export const lsGetJson = (key, fallback = null) => { try { const raw = localStorage.getItem(key); return raw ? JSON.parse(raw) : fallback; } catch { return fallback; } };
export const lsSetJson = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); return true; } catch { return false; } };

export async function copyText(text) {
  const s = String(text || '');
  if (!s) return false;
  try { if (navigator?.clipboard?.writeText) { await navigator.clipboard.writeText(s); return true; } } catch (_) {}
  try {
    const ta = Object.assign(document.createElement('textarea'), { value: s });
    ta.setAttribute('readonly', '');
    Object.assign(ta.style, { position: 'fixed', left: '-9999px' });
    document.body.append(ta); ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return !!ok;
  } catch (_) { return false; }
}
