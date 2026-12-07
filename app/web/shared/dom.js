// 共享 DOM / 样式注入 / 主题 token / localStorage 工具

export function ensureCss(id, css, doc = typeof document !== 'undefined' ? document : null) {
  if (!doc || !doc.head) return null;
  let el = doc.getElementById(id);
  if (el) return el;
  el = doc.createElement('style');
  el.id = id;
  el.textContent = css;
  doc.head.appendChild(el);
  return el;
}

export function scopeCss(css, rootSel) {
  const prefix = String(rootSel || '').trim();
  if (!prefix) return String(css || '');
  return String(css || '').split('\n').map((line) => {
    const t = line.trim();
    if (!t || t.startsWith('/*') || t.startsWith('*') || t.startsWith('@') || t.startsWith('}')) return line;
    const brace = t.indexOf('{');
    if (brace < 0) return line;
    const head = t.slice(0, brace).trim();
    if (!head || head.startsWith('--')) return line;
    const scoped = head.split(',').map((s) => {
      const sel = s.trim();
      return sel ? `${prefix} ${sel}` : sel;
    }).join(', ');
    return '  ' + scoped + ' ' + t.slice(brace);
  }).join('\n');
}

export function el(tag, cls, text, doc = typeof document !== 'undefined' ? document : null) {
  if (!doc) return null;
  const node = doc.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

export function div(cls, html, doc = typeof document !== 'undefined' ? document : null) {
  if (!doc) return null;
  const node = doc.createElement('div');
  if (cls) node.className = cls;
  if (html !== undefined && html !== null) node.innerHTML = String(html);
  return node;
}

export function svgEl(tag, attrs, doc = typeof document !== 'undefined' ? document : null) {
  if (!doc) return null;
  const node = doc.createElementNS('http://www.w3.org/2000/svg', tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v !== undefined && v !== null) node.setAttribute(k, String(v));
    }
  }
  return node;
}

export function tok(name, fallback) {
  try {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  } catch (e) {
    return fallback;
  }
}

export function palette() {
  return {
    up: tok('--up-solid', 'currentColor'),
    down: tok('--down-solid', 'currentColor'),
    upBg: tok('--up-bg', 'transparent'),
    downBg: tok('--down-bg', 'transparent'),
    accent: tok('--accent', 'currentColor'),
    warn: tok('--warn-solid', 'currentColor'),
    dim: tok('--dim', 'currentColor'),
    fg: tok('--fg', 'currentColor'),
    line: tok('--line', 'currentColor'),
    grid: tok('--line-soft', 'transparent'),
    mono: tok('--font-mono', 'monospace'),
  };
}

export function lsGet(key, fallback = null) {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v;
  } catch (e) {
    return fallback;
  }
}

export function lsSet(key, value) {
  try {
    localStorage.setItem(key, String(value));
    return true;
  } catch (e) {
    return false;
  }
}

export function lsGetJson(key, fallback = null) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch (e) {
    return fallback;
  }
}

export function lsSetJson(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch (e) {
    return false;
  }
}
