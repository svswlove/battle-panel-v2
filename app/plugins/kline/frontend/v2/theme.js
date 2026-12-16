/** K线 v2 主题与调色板读取层（唯一源 app/web/themes.css）。 */
export const THEME_MODES = Object.freeze(['dark', 'light', 'eyecare']);
export const COLOR_TOKENS = Object.freeze({
  up: '--up', upSolid: '--up-solid', upBg: '--up-bg', upOn: '--up-on', upInk: '--up-ink',
  down: '--down', downSolid: '--down-solid', downBg: '--down-bg', downOn: '--down-on', downInk: '--down-ink',
  accent: '--accent', accentSolid: '--accent-solid', accentOn: '--accent-on', accentBg: '--accent-bg', accentInk: '--accent-ink',
  warn: '--warn', warnSolid: '--warn-solid', warnBg: '--warn-bg', warnOn: '--warn-on', warnInk: '--warn-ink',
  danger: '--danger', dangerSolid: '--danger-solid', dangerBg: '--danger-bg', dangerOn: '--danger-on', dangerInk: '--danger-ink',
  fg: '--fg', fgStrong: '--fg-strong', dim: '--dim', bg: '--bg', card: '--card', card2: '--card2', card3: '--card3', line: '--line', lineSoft: '--line-soft',
  mfOrange: '--mf-orange', mfYellow: '--mf-yellow', bgStock: '--bg-layer-stock', bgL3: '--bg-layer-l3', bgL2: '--bg-layer-l2',
  purple: '--purple-300', cyan: '--cyan-300', pPurple: '--p-purple-300', pPurple500: '--p-purple-500', pCyan: '--p-cyan-300',
  signalMain: '--signal-main', signalRepair: '--signal-repair', signalWeak: '--signal-weak', signalDown: '--signal-down', signalAnom: '--signal-anom',
  tempCool: '--temp-cool', tempMid: '--temp-mid', tempWarm: '--temp-warm', tempHot: '--temp-hot', tempVeryHot: '--temp-very-hot',
});
export const VOL_DIFF_ALPHAS = Object.freeze({
  dark: Object.freeze({ peak: 0.16, mid: 0.03, stroke: 0.30, cell: 0.13 }),
  light: Object.freeze({ peak: 0.11, mid: 0.02, stroke: 0.24, cell: 0.10 }),
  eyecare: Object.freeze({ peak: 0.12, mid: 0.02, stroke: 0.25, cell: 0.10 }),
});
const PAL_ALIASES = [['neutral', 'line'], ['grid', 'lineSoft'], ['line1', 'warn'], ['line2', 'accent'], ['white', 'fg'], ['tag', 'card2'], ['bandBull', 'upBg'], ['bandLean', 'warnBg'], ['dnMark', 'upSolid'], ['amtRed', 'up'], ['amtGreen', 'down'], ['amtGold', 'mfYellow'], ['amtPurple', 'purple'], ['amtGray', 'dim'], ['chanPen', 'purple'], ['chanSeg', 'warn'], ['chanBox', 'pPurple']];
const resolveDoc = (doc) => doc || (typeof document !== 'undefined' ? document : null);
const getAttr = (el, k, dk) => { try { return (el?.getAttribute?.(k) || el?.dataset?.[dk] || '').trim().toLowerCase(); } catch (e) { return ''; } };
const computedStyleOf = (doc) => { const d = resolveDoc(doc), g = (d?.defaultView || (typeof window !== 'undefined' ? window : null))?.getComputedStyle || (typeof getComputedStyle === 'function' ? getComputedStyle : null); try { return d?.documentElement && g ? g(d.documentElement) : null; } catch (e) { return null; } };

export function readThemeMode(doc) {
  const el = resolveDoc(doc)?.documentElement; if (!el) return 'dark';
  const m = getAttr(el, 'data-theme', 'theme');
  return THEME_MODES.includes(m) ? m : (getAttr(el, 'data-theme-base', 'themeBase') === 'light' ? 'light' : 'dark');
}
export const isDarkTheme = (doc) => readThemeMode(doc) === 'dark';
export const volDiffAlphas = (mode) => ({ ...(VOL_DIFF_ALPHAS[String(mode || '').trim().toLowerCase()] || VOL_DIFF_ALPHAS.dark) });
export function readCssToken(style, varName) {
  if (!style?.getPropertyValue || !varName) return '';
  let val = ''; try { val = String(style.getPropertyValue(varName) || '').trim(); } catch (e) { return ''; }
  if (!val) return '';
  const seen = Object.create(null);
  for (let i = 0; i < 8; i += 1) {
    const m = /^var\(\s*(--[\w-]+)\s*(?:,([\s\S]*))?\)$/.exec(val); if (!m) break;
    if (seen[m[1]]) return ''; seen[m[1]] = 1;
    let next = ''; try { next = String(style.getPropertyValue(m[1]) || '').trim(); } catch (e) {}
    val = next || (m[2] || '').trim(); if (!val) return '';
  }
  return val.includes('var(') ? '' : val;
}
export function readPalette(doc) {
  const mode = readThemeMode(doc), style = computedStyleOf(doc), pal = {}, rootEl = resolveDoc(doc)?.documentElement;
  for (const [k, token] of Object.entries(COLOR_TOKENS)) pal[k] = readCssToken(style, token) || `var(${token})`;
  const rattr = (n) => (rootEl?.getAttribute ? String(rootEl.getAttribute(n) || '') : '');
  Object.assign(pal, { mode, isDark: mode === 'dark', volDiff: volDiffAlphas(mode), klineCloud: rattr('data-kline-cloud'), klineBg: rattr('data-kline-bg'), userFx: rattr('data-userfx') });
  for (const [dst, src] of PAL_ALIASES) pal[dst] = pal[src];
  return pal;
}
export const paletteSignature = (pal) => (!pal || typeof pal !== 'object' ? '' : [pal.mode, pal.bg, pal.card, pal.fg, pal.up, pal.down, pal.accent, pal.warn, pal.line, pal.klineCloud || '', pal.klineBg || '', pal.userFx || ''].join('|'));
export function withCanvasAlpha(ctx, alpha, fn) {
  if (!ctx || typeof fn !== 'function') return undefined;
  const raw = Number(alpha), a = Number.isFinite(raw) ? Math.max(0, Math.min(1, raw)) : 1;
  ctx.save();
  try { ctx.globalAlpha = (typeof ctx.globalAlpha === 'number' && Number.isFinite(ctx.globalAlpha) ? ctx.globalAlpha : 1) * a; return fn(ctx); }
  finally { ctx.restore(); }
}
export const cssColorMix = (tokenName, pct) => `color-mix(in srgb, var(${String(tokenName || '').trim()}) ${Math.max(0, Math.min(100, Number(pct) || 0))}%, transparent)`;
export function watchTheme(cb, doc) {
  if (typeof cb !== 'function') return () => {};
  const d = resolveDoc(doc), root = d?.documentElement; if (!root || typeof MutationObserver !== 'function') return () => {};
  let lastSig = paletteSignature(readPalette(d)), closed = false;
  const notify = () => { const next = readPalette(d), sig = paletteSignature(next); if (sig !== lastSig) { lastSig = sig; cb(next, next.mode); } };
  const mo = new MutationObserver(notify);
  mo.observe(root, { attributes: true, attributeFilter: ['data-theme', 'data-theme-base', 'data-fs', 'data-userfx', 'data-kline-cloud', 'data-kline-cloud-motion', 'data-kline-bg'] });
  const win = d.defaultView || (typeof window !== 'undefined' ? window : null), onStorage = (ev) => { if (!ev || ev.key === 'shell_theme' || ev.key === 'panel_theme') notify(); };
  win?.addEventListener?.('storage', onStorage);
  return () => { if (closed) return; closed = true; try { mo.disconnect(); } catch (e) {} try { win?.removeEventListener?.('storage', onStorage); } catch (e) {} };
}
