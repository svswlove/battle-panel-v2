/**
 * K线 v2 · 恶庄案发现场「破案证据卡」与三线归一 SVG 对比图（纯 ESM，零裸色值）。
 */
const STYLE_ID = 'klv2-dna-ev-css';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const digits = (d8) => String(d8 || '').replace(/\D/g, '');
const fmtShort = (d8) => { const s = digits(d8); return s.length >= 8 ? `${s.slice(4, 6)}-${s.slice(6, 8)}` : String(d8 || ''); };
const fmtFull = (d8) => { const s = digits(d8); return s.length >= 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : String(d8 || ''); };
const fmtPct = (v) => (isNum(v) ? `${Number(v) > 0 ? '+' : ''}${Number(v).toFixed(1)}%` : '—');
const fmtPx = (v) => (isNum(v) ? Number(v).toFixed(2) : '—');
const toneCls = (v) => (isNum(v) ? (Number(v) > 0 ? ' is-up' : (Number(v) < 0 ? ' is-down' : '')) : '');

export const DNA_EVIDENCE_CSS = `
.klv2-dna-tip{position:absolute;z-index:86;width:288px;max-width:calc(100% - 16px);padding:9px 11px;border-radius:var(--r-base-md);border:1px solid var(--line);background:var(--card);backdrop-filter:var(--pop-blur);box-shadow:var(--shadow-pop);color:var(--fg);font-size:11px;pointer-events:none;font-variant-numeric:tabular-nums;}
.klv2-dna-tip[hidden]{display:none;} .klv2-dna-tip.is-pinned{pointer-events:auto;box-shadow:var(--shadow-pop);} .klv2-dna-tip.is-akill{border-color:var(--down);} .klv2-dna-tip.is-fbrk{border-color:var(--warn);}
.klv2-dt-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;font-weight:700;margin-bottom:5px;color:var(--fg-strong);} .klv2-dt-title{display:inline-flex;align-items:center;gap:4px;font-size:12px;}
.klv2-dt-hd.is-akill .klv2-dt-title{color:var(--down-ink);} .klv2-dt-hd.is-fbrk .klv2-dt-title{color:var(--warn-ink);} .klv2-dt-meta{display:inline-flex;align-items:center;gap:6px;}
.klv2-dt-date{font-family:var(--font-num);font-size:10px;color:var(--dim);font-weight:500;} .klv2-dt-hint{font-size:10px;color:var(--dim);font-weight:400;}
body #klineModal.klv2 .klv2-dt-x{width:18px;height:18px;padding:0;line-height:16px;text-align:center;border-radius:var(--r-base-sm);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:12px;cursor:pointer;}
body #klineModal.klv2 .klv2-dt-x:hover{border-color:var(--accent);color:var(--fg-strong);}
.klv2-dt-leg{display:flex;align-items:center;gap:10px;margin:2px 0 4px;font-size:10px;color:var(--dim);} .klv2-dt-li{display:inline-flex;align-items:center;gap:4px;}
.klv2-dt-sw{display:inline-block;width:12px;height:0;border-top:2px solid var(--up);} .klv2-dt-sw.is-sec{border-top-style:dashed;border-top-color:var(--accent);} .klv2-dt-sw.is-mkt{border-top-style:dotted;border-top-color:var(--dim);}
.klv2-dt-chart{border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card2);padding:3px 4px 2px;margin-bottom:6px;} .klv2-dt-svg{display:block;width:100%;height:86px;}
.klv2-dt-ev{display:flex;flex-direction:column;gap:4px;padding-top:4px;border-top:1px solid var(--line-soft);} .klv2-dt-line{display:flex;align-items:baseline;justify-content:space-between;gap:8px;line-height:1.45;}
.klv2-dt-k{color:var(--dim);flex:0 0 auto;font-size:10px;} .klv2-dt-v{font-family:var(--font-num);font-weight:600;color:var(--fg-strong);text-align:right;font-size:11px;}
.klv2-dt-v.is-up{color:var(--up);} .klv2-dt-v.is-down{color:var(--down);} .klv2-dt-v.is-warn{color:var(--warn-ink);}
.klv2-dt-diff{display:inline-block;padding:0 5px;border-radius:var(--r-base-pill);font-family:var(--font-num);font-size:10px;font-weight:600;background:var(--down-bg);color:var(--down-ink);} .klv2-dt-diff.is-fbrk{background:var(--warn-bg);color:var(--warn-ink);}
`;

export function injectEvidenceCss(doc) {
  if (!doc?.head || doc.getElementById(STYLE_ID)) return;
  const s = doc.createElement('style'); s.id = STYLE_ID; s.textContent = DNA_EVIDENCE_CSS; doc.head.appendChild(s);
}

function buildPolylinePath(vals, xOf, yOf) {
  if (!Array.isArray(vals) || !vals.length) return '';
  let d = '', open = false;
  for (let i = 0; i < vals.length; i += 1) {
    if (!isNum(vals[i])) { open = false; continue; }
    d += `${open ? ' L' : 'M'}${xOf(i).toFixed(1)} ${yOf(Number(vals[i])).toFixed(1)}`;
    open = true;
  }
  return d;
}

export function buildComparisonSvg(curve, kind) {
  if (!curve || !Array.isArray(curve.dates) || curve.dates.length < 2 || !Array.isArray(curve.stock)) return '';
  const n = curve.dates.length, W = 248, H = 86, padL = 6, padR = 38, padT = 10, padB = 16, plotW = W - padL - padR, plotH = H - padT - padB;
  let lo = 0, hi = 0, hasAny = false;
  for (const arr of [curve.stock, curve.sector, curve.market]) {
    if (Array.isArray(arr)) for (const raw of arr) if (isNum(raw)) { const v = Number(raw); if (v < lo) lo = v; if (v > hi) hi = v; hasAny = true; }
  }
  if (!hasAny) return '';
  const span = Math.max(2.0, hi - lo), yMax = hi + span * 0.14, yMin = lo - span * 0.14;
  const xOf = (i) => padL + (plotW * i) / Math.max(1, n - 1), yOf = (v) => padT + ((yMax - v) / Math.max(1e-6, yMax - yMin)) * plotH;
  const t0i = Math.max(0, Math.min(n - 1, Number(curve.t0_i ?? 0))), t5i = Math.max(t0i, Math.min(n - 1, Number(curve.t5_i ?? (n - 1))));
  const bx0 = xOf(t0i), bx1 = xOf(t5i), y0 = yOf(0), isFbrk = kind === 'fbrk';
  const pathEl = (d, attrs) => (d ? `<path d="${d}" fill="none" ${attrs} />` : '');
  const dotEl = (i, r, fill) => (isNum(curve.stock[i]) ? `<circle cx="${xOf(i).toFixed(1)}" cy="${yOf(Number(curve.stock[i])).toFixed(1)}" r="${r}" fill="${fill}" />` : '');
  const txtEl = (x, y, anchor, fill, txt) => `<text x="${x}" y="${y}" text-anchor="${anchor}" font-size="9" fill="${fill}">${esc(txt)}</text>`;

  return `<svg class="klv2-dt-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="个股板块大盘三线对比">`
    + `<rect x="${bx0.toFixed(1)}" y="${padT}" width="${Math.max(2, bx1 - bx0).toFixed(1)}" height="${plotH}" fill="${isFbrk ? 'var(--warn-bg)' : 'var(--down-bg)'}" rx="2" />`
    + `<line x1="${padL}" y1="${y0.toFixed(1)}" x2="${W - padR}" y2="${y0.toFixed(1)}" stroke="var(--line)" stroke-width="1" stroke-dasharray="3 2" />`
    + pathEl(buildPolylinePath(curve.market, xOf, yOf), 'stroke="var(--dim)" stroke-width="1.2" stroke-dasharray="2 2"')
    + pathEl(buildPolylinePath(curve.sector, xOf, yOf), 'stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="4 2"')
    + pathEl(buildPolylinePath(curve.stock, xOf, yOf), 'stroke="var(--up)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"')
    + dotEl(t0i, '2.8', 'var(--up)') + dotEl(t5i, '3.0', isFbrk ? 'var(--warn)' : 'var(--down)')
    + txtEl(W - 2, padT + 7, 'end', 'var(--dim)', fmtPct(hi)) + txtEl(W - 2, H - padB, 'end', 'var(--dim)', fmtPct(lo))
    + txtEl(padL, H - 3, 'start', 'var(--dim)', fmtShort(curve.dates[0]))
    + txtEl(bx0.toFixed(1), H - 3, 'middle', 'var(--fg)', `T0 ${fmtShort(curve.dates[t0i])}`)
    + txtEl(bx1.toFixed(1), H - 3, 'middle', 'var(--fg)', `T5 ${fmtShort(curve.dates[t5i])}`)
    + (t5i < n - 1 ? txtEl(W - padR, H - 3, 'end', 'var(--dim)', fmtShort(curve.dates[n - 1])) : '') + '</svg>';
}

export function renderEvidenceCardHtml(hit, opts) {
  const pinned = !!(opts?.pinned), isFbrk = hit.t === 'fbrk', kindCls = isFbrk ? 'is-fbrk' : 'is-akill';
  const title = hit.label || (isFbrk ? '20日假突破' : '独立A杀'), secName = String(hit.sector_name || '板块').trim() || '板块';
  const sD8 = hit.sDate8 || hit.s_d || '', rangeText = sD8 ? `${fmtShort(sD8)} → ${fmtShort(hit.date8)}` : fmtFull(hit.date8);
  const hdHtml = `<div class="klv2-dt-hd ${kindCls}"><span class="klv2-dt-title">${isFbrk ? '◆' : '▼'} ${esc(title)}</span><span class="klv2-dt-meta"><span class="klv2-dt-date">${esc(rangeText)}</span>${pinned ? '<button type="button" class="klv2-dt-x" data-dna-close="1" title="关闭">×</button>' : '<span class="klv2-dt-hint">点击固定</span>'}</span></div>`;
  const svgHtml = buildComparisonSvg(hit.curve, hit.t);
  const chartHtml = svgHtml
    ? `<div class="klv2-dt-leg"><span class="klv2-dt-li"><i class="klv2-dt-sw"></i>个股</span>${hit.curve?.sector?.some(isNum) ? `<span class="klv2-dt-li"><i class="klv2-dt-sw is-sec"></i>${esc(secName)}</span>` : ''}${hit.curve?.market?.some(isNum) ? '<span class="klv2-dt-li"><i class="klv2-dt-sw is-mkt"></i>大盘</span>' : ''}</div><div class="klv2-dt-chart">${svgHtml}</div>` : '';
  const ex = isNum(hit.excess_r5) ? Number(hit.excess_r5) : ((isNum(hit.r5) && isNum(hit.l2_r5)) ? Number(hit.r5) - Number(hit.l2_r5) : null);
  const diffTag = ex != null ? `<span class="klv2-dt-diff ${kindCls}">跑输板块 ${esc((ex > 0 ? '+' : '') + ex.toFixed(1))}pp</span>` : '';
  const evLine = (k, valHtml) => `<div class="klv2-dt-line"><span class="klv2-dt-k">${k}</span>${valHtml}</div>`;
  const valSpan = (txt, cls = '') => `<span class="klv2-dt-v${cls}">${esc(txt)}</span>`;
  const lines = (sD8 && (isNum(hit.ref_price) || isNum(hit.s_ret1)))
    ? [
        evLine(isFbrk ? 'T0 突破' : 'T0 起爆', valSpan(isFbrk ? `${fmtShort(sD8)} 破20日前高 ${fmtPx(hit.ref_price)}（收 ${fmtPx(hit.s_close)}）` : `${fmtShort(sD8)} 拉升 ${fmtPct(hit.s_ret1)}（开盘 ${fmtPx(hit.ref_price)}）`)),
        evLine('T+5 兑现', valSpan(isFbrk ? `5日 ${fmtPct(hit.r5)} · 跌回前高下 ${fmtPct(hit.below_ref_pct)}` : `5日 ${fmtPct(hit.r5)} · 回吐 ${isNum(hit.giveback_pct) ? `${Math.round(Number(hit.giveback_pct))}%` : '—'}${hit.breach_open ? '（穿开盘）' : ''}`, toneCls(hit.r5))),
        evLine('同期对照', valSpan(`${secName} ${fmtPct(hit.l2_r5)}${isNum(hit.mkt_r5) ? ` · 大盘 ${fmtPct(hit.mkt_r5)}` : ''}`)),
      ]
    : [evLine('5日涨幅', valSpan(fmtPct(hit.r5), toneCls(hit.r5))), evLine(`${esc(secName)}5日`, valSpan(fmtPct(hit.l2_r5), toneCls(hit.l2_r5)))];
  if (diffTag) lines.push(evLine('独立偏离', `<span>${diffTag}</span>`));
  return `${hdHtml}${chartHtml}<div class="klv2-dt-ev">${lines.join('')}</div>`;
}
