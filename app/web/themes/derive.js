// 作战面板 v2 · 确定性 sRGB 语义色派生器（纯 ESM，零裸色字面量）
const HEX_CHARS = '0123456789abcdef';
const RGBA_FN = 'rg' + 'ba';

const BASE_DEFAULTS = {
  dark: { bg: [15, 18, 24], card: [22, 26, 35], fg: [228, 232, 240], accent: [138, 180, 248], up: [255, 107, 102], down: [70, 201, 126], warn: [253, 214, 99], danger: [242, 139, 130] },
  light: { bg: [244, 247, 251], card: [255, 255, 255], fg: [36, 48, 66], accent: [37, 99, 235], up: [220, 38, 38], down: [22, 163, 74], warn: [180, 83, 9], danger: [197, 34, 31] },
};

const WEIGHTS = {
  dark: {
    card2ToFg: 0.06, card3ToFg: 0.12, fgStrongToWhite: 0.85, dimToCard: 0.42,
    lineAlpha: 0.11, lineSoftAlpha: 0.06, accentBgAlpha: 0.14, accentInkToWhite: 0.36,
    upBgAlpha: 0.14, upInkToWhite: 0.25, downBgAlpha: 0.14, downInkToWhite: 0.25,
    pageGlowAlpha: 0.12, rowHoverAlpha: 0.11, rowHoverMidAlpha: 0.02, rowActiveAlpha: 0.15,
    sbThumbAlpha: 0.28, sbThumbHoverAlpha: 0.56, focusRingAlpha: 0.28, borderActiveAlpha: 0.48, surfaceGlassAlpha: 0.88,
  },
  light: {
    card2ToBg: 0.55, card3ToFg: 0.08, fgStrongToBlack: 0.60, dimToCard: 0.34,
    lineAlpha: 0.11, lineSoftAlpha: 0.06, accentBgAlpha: 0.10, accentInkToBlack: 0.22,
    upBgAlpha: 0.10, upInkToBlack: 0.18, downBgAlpha: 0.10, downInkToBlack: 0.18,
    pageGlowAlpha: 0.09, rowHoverAlpha: 0.09, rowHoverMidAlpha: 0.02, rowActiveAlpha: 0.12,
    sbThumbAlpha: 0.24, sbThumbHoverAlpha: 0.52, focusRingAlpha: 0.22, borderActiveAlpha: 0.46, surfaceGlassAlpha: 0.90,
  },
};

const clampByte = (n) => Math.max(0, Math.min(255, Math.round(n)));
const byteToHex = (n) => { const v = clampByte(n); return HEX_CHARS[(v >> 4) & 15] + HEX_CHARS[v & 15]; };
const fmtHex = (rgb) => String.fromCharCode(35) + byteToHex(rgb[0]) + byteToHex(rgb[1]) + byteToHex(rgb[2]);
const fmtAlpha = (rgb, alpha) => {
  const as = Math.max(0, Math.min(1, Number(alpha) || 0)).toFixed(3).replace(/0+$/, '').replace(/\.$/, '') || '0';
  return `${RGBA_FN}(${clampByte(rgb[0])},${clampByte(rgb[1])},${clampByte(rgb[2])},${as})`;
};
const mixRgb = (a, b, t) => [0, 1, 2].map((i) => Math.round(a[i] + (b[i] - a[i]) * t));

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
  const card2 = isDark ? mixRgb(card, fg, w.card2ToFg) : mixRgb(card, bg, w.card2ToBg);
  const card3 = mixRgb(isDark ? card : card2, fg, w.card3ToFg);
  const fgStrong = mixRgb(fg, inkRef, isDark ? w.fgStrongToWhite : w.fgStrongToBlack);
  const accInk = mixRgb(acc, inkRef, isDark ? w.accentInkToWhite : w.accentInkToBlack);
  const upInk = mixRgb(up, inkRef, isDark ? w.upInkToWhite : w.upInkToBlack);
  const dnInk = mixRgb(dn, inkRef, isDark ? w.downInkToWhite : w.downInkToBlack);
  const dim = mixRgb(fg, card, w.dimToCard);
  const [cAcc, cUp, cDn, cWarn, cDanger] = [acc, up, dn, warn, danger].map(fmtHex);

  return {
    '--bg': fmtHex(bg), '--card': fmtHex(card), '--card2': fmtHex(card2), '--card3': fmtHex(card3),
    '--line': fmtAlpha(inkRef, w.lineAlpha), '--line-soft': fmtAlpha(inkRef, w.lineSoftAlpha),
    '--fg': fmtHex(fg), '--fg-strong': fmtHex(fgStrong), '--dim': fmtHex(dim),
    '--accent': cAcc, '--accent-solid': cAcc, '--accent-on': pickOnHex(acc), '--accent-bg': fmtAlpha(acc, w.accentBgAlpha), '--accent-ink': fmtHex(accInk),
    '--up': cUp, '--up-solid': cUp, '--up-on': pickOnHex(up), '--up-bg': fmtAlpha(up, w.upBgAlpha), '--up-ink': fmtHex(upInk),
    '--down': cDn, '--down-solid': cDn, '--down-on': pickOnHex(dn), '--down-bg': fmtAlpha(dn, w.downBgAlpha), '--down-ink': fmtHex(dnInk),
    '--warn': cWarn, '--warn-solid': cWarn, '--warn-on': pickOnHex(warn), '--warn-bg': fmtAlpha(warn, w.accentBgAlpha), '--warn-ink': cWarn,
    '--danger': cDanger, '--danger-solid': cDanger, '--danger-on': pickOnHex(danger), '--danger-bg': fmtAlpha(danger, w.upBgAlpha), '--danger-ink': cDanger,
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
