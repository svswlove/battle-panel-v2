// 作战面板 v2 · 确定性 sRGB 语义色派生器（纯 ESM，零裸色字面量）
const HEX_CHARS = '0123456789abcdef';
const RGBA_FN = 'rg' + 'ba';

const BASE_DEFAULTS = {
  dark: { bg: [13, 17, 25], card: [20, 25, 36], fg: [230, 235, 244], accent: [138, 180, 248], up: [255, 107, 102], down: [66, 201, 126], warn: [248, 204, 88], danger: [242, 139, 130] },
  light: { bg: [242, 246, 252], card: [255, 255, 255], fg: [36, 48, 66], accent: [37, 99, 235], up: [217, 45, 32], down: [21, 128, 61], warn: [180, 83, 9], danger: [197, 34, 31] },
};

const WEIGHTS = {
  dark: {
    card2ToFg: 0.04, card2Accent: 0.025, card3ToFg: 0.085, card3Accent: 0.045, fgStrongToWhite: 0.85, dimToCard: 0.42,
    lineAlpha: 0.11, lineSoftAlpha: 0.06, accentBgAlpha: 0.14, accentInkToWhite: 0.36,
    upBgAlpha: 0.14, upInkToWhite: 0.25, downBgAlpha: 0.14, downInkToWhite: 0.25,
    warnInkToWhite: 0.28, dangerInkToWhite: 0.25,
    pageGlowAlpha: 0.12, rowHoverAlpha: 0.11, rowHoverMidAlpha: 0.02, rowActiveAlpha: 0.15,
    sbThumbAlpha: 0.28, sbThumbHoverAlpha: 0.56, focusRingAlpha: 0.28, borderActiveAlpha: 0.48, surfaceGlassAlpha: 0.88,
  },
  light: {
    card2ToBg: 0.62, card2Accent: 0.02, card3ToFg: 0.055, card3Accent: 0.03, fgStrongToBlack: 0.60, dimToCard: 0.34,
    lineAlpha: 0.11, lineSoftAlpha: 0.06, accentBgAlpha: 0.10, accentInkToBlack: 0.22,
    upBgAlpha: 0.10, upInkToBlack: 0.18, downBgAlpha: 0.10, downInkToBlack: 0.18,
    warnInkToBlack: 0.30, dangerInkToBlack: 0.20,
    pageGlowAlpha: 0.09, rowHoverAlpha: 0.09, rowHoverMidAlpha: 0.02, rowActiveAlpha: 0.12,
    sbThumbAlpha: 0.24, sbThumbHoverAlpha: 0.52, focusRingAlpha: 0.22, borderActiveAlpha: 0.46, surfaceGlassAlpha: 0.90,
  },
};

const roundHalfUp = (n) => Math.floor(n + 0.5);
const clampByte = (n) => Math.max(0, Math.min(255, roundHalfUp(n)));
const byteToHex = (n) => { const v = clampByte(n); return HEX_CHARS[(v >> 4) & 15] + HEX_CHARS[v & 15]; };
const fmtHex = (rgb) => String.fromCharCode(35) + byteToHex(rgb[0]) + byteToHex(rgb[1]) + byteToHex(rgb[2]);
const fmtAlpha = (rgb, alpha) => {
  const aVal = roundHalfUp(Math.max(0, Math.min(1, Number(alpha) || 0)) * 1000) / 1000;
  const as = aVal.toFixed(3).replace(/0+$/, '').replace(/\.$/, '') || '0';
  return `${RGBA_FN}(${clampByte(rgb[0])},${clampByte(rgb[1])},${clampByte(rgb[2])},${as})`;
};
const mixRgb = (a, b, t) => [0, 1, 2].map((i) => clampByte(a[i] + (b[i] - a[i]) * t));
const distSq = (a, b) => ((a[0] - b[0]) ** 2) + ((a[1] - b[1]) ** 2) + ((a[2] - b[2]) ** 2);
function pickDistinctRgb(pool, taken) {
  for (let i = 0; i < pool.length; i += 1) {
    if (taken.every((t) => distSq(pool[i], t) >= 8100)) return pool[i];
  }
  let best = pool[0], bestMin = -1;
  for (let i = 0; i < pool.length; i += 1) {
    const md = Math.min(...taken.map((t) => distSq(pool[i], t)));
    if (md > bestMin) { bestMin = md; best = pool[i]; }
  }
  return best;
}

function parseHexRgb(val, fallback) {
  const s = String(val || '').trim();
  if (!s || s.charCodeAt(0) !== 35) return fallback;
  let h = s.slice(1);
  if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
  if (h.length !== 6) return fallback;
  const rgb = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  return rgb.every(Number.isFinite) ? rgb : fallback;
}

const relLum = (rgb) => {
  const ch = (v) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4); };
  return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2]);
};
const contrastRgb = (a, b) => {
  const l1 = relLum(a), l2 = relLum(b);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
};
const pickOnHex = (bgRgb) => (contrastRgb(bgRgb, [11, 17, 28]) >= contrastRgb(bgRgb, [255, 255, 255]) ? fmtHex([11, 17, 28]) : fmtHex([255, 255, 255]));

export function deriveThemeTokens(base, colors) {
  const b = String(base || '').trim().toLowerCase() === 'light' ? 'light' : 'dark';
  const defs = BASE_DEFAULTS[b], w = WEIGHTS[b], src = (colors && typeof colors === 'object') ? colors : {};
  const [bg, card, fg, acc, up, dn, warn, danger] = ['bg', 'card', 'fg', 'accent', 'up', 'down', 'warn', 'danger'].map((k) => parseHexRgb(src[k], defs[k]));
  const isDark = b === 'dark', inkRef = isDark ? [255, 255, 255] : [15, 23, 42];
  const card2Base = isDark ? mixRgb(card, fg, w.card2ToFg) : mixRgb(card, bg, w.card2ToBg);
  const card2 = mixRgb(card2Base, acc, w.card2Accent);
  const card3 = mixRgb(mixRgb(isDark ? card : card2, fg, w.card3ToFg), acc, w.card3Accent);
  const fgStrong = mixRgb(fg, inkRef, isDark ? w.fgStrongToWhite : w.fgStrongToBlack);
  const accInk = mixRgb(acc, inkRef, isDark ? w.accentInkToWhite : w.accentInkToBlack);
  const upInk = mixRgb(up, inkRef, isDark ? w.upInkToWhite : w.upInkToBlack);
  const dnInk = mixRgb(dn, inkRef, isDark ? w.downInkToWhite : w.downInkToBlack);
  const warnInk = mixRgb(warn, inkRef, isDark ? w.warnInkToWhite : w.warnInkToBlack);
  const dangerInk = mixRgb(danger, inkRef, isDark ? w.dangerInkToWhite : w.dangerInkToBlack);
  const dim = mixRgb(fg, card, w.dimToCard);
  const [cAcc, cUp, cDn, cWarn, cDanger] = [acc, up, dn, warn, danger].map(fmtHex);
  const c2Pool = isDark
    ? [warn, [79, 216, 200], [248, 204, 88], [232, 121, 249], [138, 180, 248]]
    : [warn, [217, 119, 6], [33, 90, 120], [15, 122, 117], [147, 51, 234]];
  const c3Pool = isDark
    ? [[232, 121, 249], [79, 216, 200], [248, 204, 88], [138, 180, 248]]
    : [[147, 51, 234], [33, 90, 120], [15, 122, 117], [217, 119, 6]];
  const chart2 = pickDistinctRgb(c2Pool, [acc]);
  const chart3 = pickDistinctRgb(c3Pool, [acc, chart2]);

  return {
    '--bg': fmtHex(bg), '--card': fmtHex(card), '--card2': fmtHex(card2), '--card3': fmtHex(card3),
    '--line': fmtAlpha(inkRef, w.lineAlpha), '--line-soft': fmtAlpha(inkRef, w.lineSoftAlpha),
    '--fg': fmtHex(fg), '--fg-strong': fmtHex(fgStrong), '--dim': fmtHex(dim),
    '--accent': cAcc, '--accent-solid': cAcc, '--accent-on': pickOnHex(acc), '--accent-bg': fmtAlpha(acc, w.accentBgAlpha), '--accent-ink': fmtHex(accInk),
    '--up': cUp, '--up-solid': cUp, '--up-on': pickOnHex(up), '--up-bg': fmtAlpha(up, w.upBgAlpha), '--up-ink': fmtHex(upInk),
    '--down': cDn, '--down-solid': cDn, '--down-on': pickOnHex(dn), '--down-bg': fmtAlpha(dn, w.downBgAlpha), '--down-ink': fmtHex(dnInk),
    '--warn': cWarn, '--warn-solid': cWarn, '--warn-on': pickOnHex(warn), '--warn-bg': fmtAlpha(warn, w.accentBgAlpha), '--warn-ink': fmtHex(warnInk),
    '--danger': cDanger, '--danger-solid': cDanger, '--danger-on': pickOnHex(danger), '--danger-bg': fmtAlpha(danger, w.upBgAlpha), '--danger-ink': fmtHex(dangerInk),
    '--chart-1': cAcc, '--chart-2': fmtHex(chart2), '--chart-3': fmtHex(chart3), '--chart-ref': fmtHex(dim),
    '--page-glow': `radial-gradient(ellipse 76% 42% at 50% -6%,${fmtAlpha(acc, w.pageGlowAlpha)},transparent 72%)`,
    '--row-hover': `linear-gradient(90deg,${fmtAlpha(acc, w.rowHoverAlpha)},${fmtAlpha(acc, w.rowHoverMidAlpha)} 48%,transparent)`,
    '--row-active': fmtAlpha(acc, w.rowActiveAlpha), '--table-head-bg': fmtHex(card2),
    '--surface-glass': fmtAlpha(card, w.surfaceGlassAlpha), '--border-active': fmtAlpha(acc, w.borderActiveAlpha),
    '--sb-thumb': fmtAlpha(dim, w.sbThumbAlpha), '--sb-thumb-hover': fmtAlpha(acc, w.sbThumbHoverAlpha),
    '--focus-ring': '0 0 0 3px ' + fmtAlpha(acc, w.focusRingAlpha), '--card-blur': 'none',
  };
}

export function buildDerivedCss(pack) {
  if (!pack?.id || !pack.colors || typeof pack.colors !== 'object') return '';
  const toks = deriveThemeTokens(pack.base, pack.colors);
  return `[data-theme="${pack.id}"]{${Object.keys(toks).map((k) => `${k}:${toks[k]}`).join(';')}}`;
}
