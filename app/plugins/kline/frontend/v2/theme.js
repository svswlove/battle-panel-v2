/**
 * K线 v2 主题与调色板读取层（纯 ESM，零裸色值，唯一源为 app/web/themes.css）。
 * Canvas 透明度通过 withCanvasAlpha(ctx, alpha, fn) 切换 globalAlpha，绝不拼接颜色字符串。
 */

export const THEME_MODES = Object.freeze(['dark', 'light', 'eyecare']);

/** themes.css 语义色 token 映射表（全部键均存在于 dark/light/eyecare 三主题）。 */
export const COLOR_TOKENS = Object.freeze({
  up: '--up', upSolid: '--up-solid', upBg: '--up-bg', upOn: '--up-on', upInk: '--up-ink',
  down: '--down', downSolid: '--down-solid', downBg: '--down-bg', downOn: '--down-on', downInk: '--down-ink',
  accent: '--accent', accentSolid: '--accent-solid', accentOn: '--accent-on', accentBg: '--accent-bg', accentInk: '--accent-ink',
  warn: '--warn', warnSolid: '--warn-solid', warnBg: '--warn-bg', warnOn: '--warn-on', warnInk: '--warn-ink',
  danger: '--danger', dangerSolid: '--danger-solid', dangerBg: '--danger-bg', dangerOn: '--danger-on', dangerInk: '--danger-ink',
  fg: '--fg', fgStrong: '--fg-strong', dim: '--dim',
  bg: '--bg', card: '--card', card2: '--card2', card3: '--card3', line: '--line', lineSoft: '--line-soft',
  mfOrange: '--mf-orange', mfYellow: '--mf-yellow',
  bgStock: '--bg-layer-stock', bgL3: '--bg-layer-l3', bgL2: '--bg-layer-l2',
  purple: '--purple-300', cyan: '--cyan-300', pPurple: '--p-purple-300', pPurple500: '--p-purple-500', pCyan: '--p-cyan-300',
  signalMain: '--signal-main', signalRepair: '--signal-repair', signalWeak: '--signal-weak',
  signalDown: '--signal-down', signalAnom: '--signal-anom',
  tempCool: '--temp-cool', tempMid: '--temp-mid', tempWarm: '--temp-warm', tempHot: '--temp-hot', tempVeryHot: '--temp-very-hot',
});

/** 分时成交量对比背景板的三主题透明度标定表（#19 定稿）。 */
export const VOL_DIFF_ALPHAS = Object.freeze({
  dark: Object.freeze({ peak: 0.16, mid: 0.03, stroke: 0.30, cell: 0.13 }),
  light: Object.freeze({ peak: 0.11, mid: 0.02, stroke: 0.24, cell: 0.10 }),
  eyecare: Object.freeze({ peak: 0.12, mid: 0.02, stroke: 0.25, cell: 0.10 }),
});

function resolveDoc(doc) {
  return doc || (typeof document !== 'undefined' ? document : null);
}

function computedStyleOf(doc) {
  const d = resolveDoc(doc);
  if (!d || !d.documentElement) return null;
  const view = d.defaultView || (typeof window !== 'undefined' ? window : null);
  const getter = (view && typeof view.getComputedStyle === 'function')
    ? view.getComputedStyle
    : (typeof getComputedStyle === 'function' ? getComputedStyle : null);
  if (!getter) return null;
  try { return getter(d.documentElement); } catch (e) { return null; }
}

/** 读取当前主题模式：'dark' | 'light' | 'eyecare'（缺省回落 'dark'）。 */
export function readThemeMode(doc) {
  const d = resolveDoc(doc);
  const el = d && d.documentElement;
  if (!el) return 'dark';
  let raw = '';
  try {
    raw = (typeof el.getAttribute === 'function' ? el.getAttribute('data-theme') : '')
      || (el.dataset && el.dataset.theme) || '';
  } catch (e) { raw = ''; }
  const m = String(raw).trim().toLowerCase();
  if (m === 'light' || m === 'eyecare' || m === 'dark') return m;
  let base = '';
  try { base = (typeof el.getAttribute === 'function' ? el.getAttribute('data-theme-base') : '') || (el.dataset && el.dataset.themeBase) || ''; } catch (e) { base = ''; }
  return String(base).trim().toLowerCase() === 'light' ? 'light' : 'dark';
}

export function isDarkTheme(doc) { return readThemeMode(doc) === 'dark'; }

/** 返回指定主题下的分时成交量对比背景 alpha 配置副本。 */
export function volDiffAlphas(mode) {
  const base = VOL_DIFF_ALPHAS[String(mode || '').trim().toLowerCase()] || VOL_DIFF_ALPHAS.dark;
  return { peak: base.peak, mid: base.mid, stroke: base.stroke, cell: base.cell };
}

/** 解析 CSS 自定义属性（支持最多 8 层 CSS 变量嵌套引用，不含硬编码颜色）。 */
export function readCssToken(style, varName) {
  if (!style || !varName || typeof style.getPropertyValue !== 'function') return '';
  let val = '';
  try { val = String(style.getPropertyValue(varName) || '').trim(); } catch (e) { return ''; }
  if (!val) return '';
  const seen = Object.create(null);
  for (let i = 0; i < 8; i += 1) {
    const m = /^var\(\s*(--[\w-]+)\s*(?:,([\s\S]*))?\)$/.exec(val);
    if (!m) break;
    const ref = m[1];
    const fb = (m[2] || '').trim();
    if (seen[ref]) return '';
    seen[ref] = 1;
    let next = '';
    try { next = String(style.getPropertyValue(ref) || '').trim(); } catch (e) { next = ''; }
    val = next || fb;
    if (!val) return '';
  }
  return val.indexOf('var(') >= 0 ? '' : val;
}

/** 从 themes.css 读取完整调色板；Canvas 与 LC 均经本函数取值。 */
export function readPalette(doc) {
  const mode = readThemeMode(doc);
  const style = computedStyleOf(doc);
  const pal = {};
  const keys = Object.keys(COLOR_TOKENS);
  for (let i = 0; i < keys.length; i += 1) {
    const k = keys[i];
    const token = COLOR_TOKENS[k];
    pal[k] = readCssToken(style, token) || ('var(' + token + ')');
  }
  pal.mode = mode;
  pal.isDark = mode === 'dark';
  const rootEl = resolveDoc(doc)?.documentElement;
  const rattr = (n) => (rootEl && typeof rootEl.getAttribute === 'function' ? String(rootEl.getAttribute(n) || '') : '');
  pal.klineCloud = rattr('data-kline-cloud');
  pal.klineBg = rattr('data-kline-bg');
  pal.userFx = rattr('data-userfx');
  pal.volDiff = volDiffAlphas(mode);
  pal.neutral = pal.line;
  pal.grid = pal.lineSoft;
  pal.line1 = pal.warn;
  pal.line2 = pal.accent;
  pal.white = pal.fg;
  pal.tag = pal.card2;
  pal.bandBull = pal.upBg;
  pal.bandLean = pal.warnBg;
  pal.dnMark = pal.upSolid;
  pal.amtRed = pal.up;
  pal.amtGreen = pal.down;
  pal.amtGold = pal.mfYellow;
  pal.amtPurple = pal.purple;
  pal.amtGray = pal.dim;
  pal.chanPen = pal.purple;
  pal.chanSeg = pal.warn;
  pal.chanBox = pal.pPurple;
  return pal;
}

/** 生成调色板指纹（用于主题切换去重）。 */
export function paletteSignature(pal) {
  if (!pal || typeof pal !== 'object') return '';
  return [pal.mode, pal.bg, pal.card, pal.fg, pal.up, pal.down, pal.accent, pal.warn, pal.line, pal.klineCloud || '', pal.klineBg || '', pal.userFx || ''].join('|');
}

/** 在独立 Canvas 透明度上下文中执行绘制，保证结束后必然恢复 globalAlpha。 */
export function withCanvasAlpha(ctx, alpha, fn) {
  if (!ctx || typeof fn !== 'function') return undefined;
  const raw = Number(alpha);
  const a = Number.isFinite(raw) ? Math.max(0, Math.min(1, raw)) : 1;
  ctx.save();
  try {
    const prev = (typeof ctx.globalAlpha === 'number' && Number.isFinite(ctx.globalAlpha)) ? ctx.globalAlpha : 1;
    ctx.globalAlpha = prev * a;
    return fn(ctx);
  } finally {
    ctx.restore();
  }
}

/** CSS color-mix 透明度工具（用于 DOM 样式，避免手拼透明色）。 */
export function cssColorMix(tokenName, pct) {
  const n = Math.max(0, Math.min(100, Number(pct) || 0));
  return 'color-mix(in srgb, var(' + String(tokenName || '').trim() + ') ' + n + '%, transparent)';
}

/** 监听 html[data-theme] 变化，返回幂等取消订阅函数。 */
export function watchTheme(cb, doc) {
  if (typeof cb !== 'function') return () => {};
  const d = resolveDoc(doc);
  const root = d && d.documentElement;
  if (!root || typeof MutationObserver !== 'function') return () => {};
  let lastSig = paletteSignature(readPalette(d));
  const notify = () => {
    const nextPal = readPalette(d);
    const sig = paletteSignature(nextPal);
    if (sig === lastSig) return;
    lastSig = sig;
    cb(nextPal, nextPal.mode);
  };
  const mo = new MutationObserver(notify);
  mo.observe(root, { attributes: true, attributeFilter: ['data-theme', 'data-theme-base', 'data-fs', 'data-userfx', 'data-kline-cloud', 'data-kline-cloud-motion', 'data-kline-bg'] });
  const win = d.defaultView || (typeof window !== 'undefined' ? window : null);
  const onStorage = (ev) => { if (!ev || ev.key === 'shell_theme' || ev.key === 'panel_theme') notify(); };
  if (win && typeof win.addEventListener === 'function') win.addEventListener('storage', onStorage);
  let closed = false;
  return () => {
    if (closed) return;
    closed = true;
    try { mo.disconnect(); } catch (e) { /* 忽略 */ }
    if (win && typeof win.removeEventListener === 'function') {
      try { win.removeEventListener('storage', onStorage); } catch (e) { /* 忽略 */ }
    }
  };
}
