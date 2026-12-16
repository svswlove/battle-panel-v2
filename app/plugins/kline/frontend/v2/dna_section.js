/**
 * K线 v2 · 体检抽屉内「恶庄 DNA 体检」卡片（纯 ESM，零裸色值，Node 可导入）。
 */
import { isStockCode } from './store.js?v=0.9.72';

const STYLE_ID = 'klv2-dna-sec-css', SCOPE_DAILY = 'dna_drawer', SCOPE_5M = 'dna_drawer_5m';
const LEVEL_CLS = Object.freeze({ bad: 'bad', warn: 'warn', clean: 'good', na: 'mut' });
const BADGE_ALIAS = Object.freeze({
  '独立恶庄高危': '吃人屠夫', '高危恶庄': '吃人屠夫', '头号恶庄': '吃人屠夫',
  '手黑需防': '恶庄警惕', '偏凶需防': '恶庄警惕', '总体正常': '偶有抽风', '股性干净': '清白良民',
});
const DIV_TAG_ALIAS = Object.freeze({ '逆势偏怪': '爱唱反调', '逆势抗跌': '硬核抗揍', '跟随正常': '规矩跟班' });
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };

const DNA_SEC_CSS = `
.klv2-dna-card{display:flex;flex-direction:column;gap:8px;padding:10px;border-radius:var(--r-base-md);border:1px solid var(--line-soft);background:var(--card2);}
.klv2-dna-card.is-bad{border-color:color-mix(in srgb,var(--danger-solid) 52%,var(--line));box-shadow:inset 3px 0 0 var(--danger-solid);} .klv2-dna-card.is-warn{border-color:color-mix(in srgb,var(--warn-solid) 48%,var(--line));}
.klv2-dna-verdict{font-size:0.74rem;line-height:1.5;color:var(--fg-strong);font-weight:500;} .klv2-dna-drift{font-size:0.69rem;line-height:1.45;color:var(--dim);}
.klv2-dna-badges,.klv2-dna-acts{display:flex;flex-wrap:wrap;gap:6px;} .klv2-dna-badges{align-items:center;}
.klv2-dna-score-pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:var(--r-base-sm);border:1px solid var(--line);background:var(--card);font-size:0.7rem;} .klv2-dna-score-num{font-family:var(--font-num);font-weight:700;color:var(--fg-strong);}
body #klineModal.klv2 .klv2-dna-btn{flex:1 1 auto;display:inline-flex;align-items:center;justify-content:center;gap:4px;min-height:26px;padding:4px 8px;border-radius:var(--r-base-sm);border:1px solid var(--line);background:var(--card);color:var(--fg);font-size:0.7rem;cursor:pointer;transition:border-color 120ms ease,background 120ms ease,color 120ms ease;}
body #klineModal.klv2 .klv2-dna-btn:hover:not(:disabled){border-color:var(--accent);background:var(--card2);color:var(--fg-strong);} body #klineModal.klv2 .klv2-dna-btn.is-on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink);font-weight:600;}
.klv2-dna-m5,.klv2-dna-div{padding:7px 8px;border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card);display:flex;flex-direction:column;gap:4px;font-size:0.69rem;}
.klv2-dna-m5.is-flag{border-color:color-mix(in srgb,var(--danger-solid) 52%,var(--line));background:var(--danger-bg);} .klv2-dna-div.is-bad{border-color:color-mix(in srgb,var(--danger-solid) 48%,var(--line));} .klv2-dna-div.is-warn{border-color:color-mix(in srgb,var(--warn-solid) 48%,var(--line));}
.klv2-dna-box{display:flex;flex-direction:column;gap:4px;} .klv2-dna-btrack{position:relative;height:6px;border-radius:var(--r-base-pill);background:var(--card);border:1px solid var(--line-soft);overflow:hidden;} .klv2-dna-bfill{display:block;height:100%;border-radius:var(--r-base-pill);background:var(--accent);}
.klv2-dna-bmeta{display:flex;align-items:center;justify-content:space-between;gap:6px;font-family:var(--font-num);font-size:0.66rem;color:var(--dim);}
.klv2-dna-tbl{width:100%;border-collapse:collapse;font-family:var(--font-num);font-size:0.67rem;} .klv2-dna-tbl th,.klv2-dna-tbl td{text-align:right;padding:3px 2px;border-bottom:1px solid var(--line-soft);}
.klv2-dna-tbl th{font-weight:500;color:var(--dim);} .klv2-dna-tbl td{color:var(--fg);} .klv2-dna-tbl th:first-child,.klv2-dna-tbl td:first-child{text-align:left;}
.klv2-dna-tbl tr:last-child td{border-bottom:0;} .klv2-dna-tbl tr.is-akill td{background:var(--danger-bg);} .klv2-dna-tbl td.is-up{color:var(--up);} .klv2-dna-tbl td.is-down{color:var(--down);}
`;

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ESC_MAP[c]);
const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const toNum = (v) => (isNum(v) ? Number(v) : null);
const toInt0 = (v) => (isNum(v) ? Math.max(0, Math.round(Number(v))) : 0);
const fmtPct = (v) => (isNum(v) ? `${Number(v) > 0 ? '+' : ''}${Number(v).toFixed(1)}%` : '—');
const fmtNum = (v, d) => (isNum(v) ? Number(v).toFixed(d) : '—');
const fmtRate = (v) => { const n = toNum(v); return n == null ? '—' : `${(Math.abs(n) <= 1 ? n * 100 : n).toFixed(1)}%`; };
const fmtShortDate = (raw) => { const s = String(raw || '').replace(/\D/g, ''); return s.length >= 8 ? `${s.slice(4, 6)}-${s.slice(6, 8)}` : String(raw || '—'); };
const kvHtml = (pairs) => `<div class="klv2-rkvs">${pairs.map(([k, v]) => `<div class="klv2-rkv"><span class="klv2-rk">${esc(k)}</span><span class="klv2-rv">${esc(v)}</span></div>`).join('')}</div>`;

export function buildDnaViewModel(code, res) {
  const c = String(code || res?.code || '').trim().toUpperCase();
  const base = {
    code: c, available: false, asof: String(res?.asof || '').trim(),
    verdict: String(res?.summary?.verdict || res?.note || '暂无该票恶庄 DNA 体检数据'),
    r3Score: null, r3ScoreText: '—/100', badge: '暂无', level: 'na', levelCls: 'mut',
    secVolBadge: '', secVolPct: null, secVolPct100: null, isHighVolSec: false, secVolCls: 'mut',
    idioAkill120: 0, victimAkill120: 0, idioFbrk250: 0, driftAlarm: false,
    driftText: '近半年独立A杀 0 次；另有 0 次大盘/板块连累已免责',
    divergence: { available: false }, box250: null, impulses: [],
    m5: { requested: false, available: false, status: 'idle', nBars: 0, nDays: 0, spikeFadeRate: null, downVolShare: null, disguisedFlag: false, note: '' },
  };
  if (!res || res.ok === false || !res.available) return base;
  const sum = (res.summary && typeof res.summary === 'object') ? res.summary : {};
  const lvRaw = String(sum.level || 'na').toLowerCase(), level = Object.prototype.hasOwnProperty.call(LEVEL_CLS, lvRaw) ? lvRaw : 'na';
  const r3Score = toNum(sum.r3_score), secVolPct = toNum(sum.sec_vol_pct);
  const secVolPct100 = secVolPct == null ? null : (secVolPct <= 1 ? secVolPct * 100 : secVolPct);
  const secVolBadge = String(sum.sec_vol_badge || '').trim(), isHighVolSec = Boolean(secVolBadge) || (secVolPct100 != null && secVolPct100 >= 80);
  const idioAkill120 = toInt0(sum.idio_akill_120), victimAkill120 = toInt0(sum.victim_akill_120);
  const b = (res.box250 && typeof res.box250 === 'object') ? res.box250 : null, posPct = b ? toNum(b.pos_pct) : null;
  const m5Raw = (res.m5 && typeof res.m5 === 'object') ? res.m5 : {};
  const dvRaw = (res.divergence && typeof res.divergence === 'object') ? res.divergence : {};
  const dvLvl = ['bad', 'warn', 'good'].includes(String(dvRaw.level || '').toLowerCase()) ? String(dvRaw.level).toLowerCase() : 'mut';
  const rawDvTag = String(dvRaw.tag || '规矩跟班').trim();
  const defBadge = level === 'bad' ? '吃人屠夫' : level === 'warn' ? '恶庄警惕' : level === 'clean' ? (idioAkill120 > 0 ? '偶有抽风' : '清白良民') : '待观察';
  const rawBadge = String(sum.badge || defBadge).trim();
  return Object.assign(base, {
    available: true, source: String(res.source || '').trim(),
    verdict: String(sum.verdict || '').trim() || '已完成恶庄 DNA 日频体检',
    r3Score, r3ScoreText: r3Score != null ? `${Math.round(r3Score)}/100` : '—/100',
    badge: BADGE_ALIAS[rawBadge] || rawBadge, level, levelCls: LEVEL_CLS[level],
    secVolBadge, secVolPct, secVolPct100, isHighVolSec, secVolCls: isHighVolSec ? 'warn' : 'mut',
    idioAkill120, victimAkill120, idioFbrk250: toInt0(sum.idio_fbrk_250), driftAlarm: !!sum.drift_alarm,
    driftText: `近半年独立A杀 ${idioAkill120} 次；另有 ${victimAkill120} 次大盘/板块连累已免责`,
    box250: (b && (isNum(b.low) || isNum(b.high) || posPct != null)) ? { low: toNum(b.low), high: toNum(b.high), close: toNum(b.close), ampPct: toNum(b.amp_pct), posPct, posClamped: posPct != null ? Math.max(0, Math.min(100, posPct)) : 0 } : null,
    impulses: (Array.isArray(res.impulses) ? res.impulses.slice() : []).sort((a, b2) => String(b2?.d || '').localeCompare(String(a?.d || ''))).slice(0, 5)
      .map((it) => ({ d: String(it?.d || ''), dateShort: fmtShortDate(it?.d), ret1: toNum(it?.ret1), t1: toNum(it?.t1), t3: toNum(it?.t3), t5: toNum(it?.t5), akill: !!it?.akill })),
    m5: { requested: !!m5Raw.requested, available: !!m5Raw.available, status: String(m5Raw.status || ''), nBars: toNum(m5Raw.n_bars) ?? 0, nDays: toNum(m5Raw.n_days) ?? 0, spikeFadeRate: toNum(m5Raw.spike_fade_rate), downVolShare: toNum(m5Raw.down_vol_share), disguisedFlag: !!m5Raw.disguised_flag, note: String(m5Raw.note || '') },
    divergence: dvRaw.available ? {
      available: true, sectorName: String(dvRaw.sector_name || sum.sector_name || '板块').trim() || '板块',
      decouplePct: toNum(dvRaw.decouple_pct), corrSector: toNum(dvRaw.corr_sector),
      weirdDump120: toInt0(dvRaw.weird_dump_120), weirdSpike120: toInt0(dvRaw.weird_spike_120),
      weirdDays120: toInt0(dvRaw.weird_days_120), strongResist120: toInt0(dvRaw.strong_resist_120),
      tag: DIV_TAG_ALIAS[rawDvTag] || rawDvTag, level: dvLvl, levelCls: dvLvl,
    } : { available: false },
  });
}

export function mountDnaSection(containerEl, store, dataCache) {
  if (typeof document === 'undefined' || !containerEl) return { load: () => Promise.resolve(null), clear: () => {}, unmount: () => {} };
  const doc = containerEl.ownerDocument || document;
  if (doc.head && !doc.getElementById(STYLE_ID)) { const s = doc.createElement('style'); s.id = STYLE_ID; s.textContent = DNA_SEC_CSS; doc.head.appendChild(s); }

  let curCode = '', lastRes = null, seq = 0, m5Busy = false, unmounted = false, inflightCode = '', inflightPromise = null;
  const isOverlayOn = () => !!(store?.get?.()?.settings?.tools?.dna);
  const pctCls = (v) => (v == null ? '' : (v > 0 ? 'is-up' : (v < 0 ? 'is-down' : '')));

  async function fetchDnaDirect(code, include5m) {
    if (typeof fetch !== 'function') throw new Error('fetch unavailable');
    const r = await fetch(`/api/p/kline/dna/${encodeURIComponent(code)}?include_5m=${include5m ? 1 : 0}`, { cache: 'no-store' });
    if (!r.ok) {
      let detail = `HTTP ${r.status}`;
      try { const ej = await r.json(); if (ej?.detail || ej?.reason) detail = String(ej.detail || ej.reason); } catch (e) {}
      const err = new Error(detail); err.status = r.status; throw err;
    }
    return r.json();
  }
  const requestDna = (c, opts) => (typeof dataCache?.getDna === 'function' ? dataCache.getDna(c, opts) : fetchDnaDirect(c, !!opts.include5m));
  const secWrap = (rightTxt, body) => `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>恶庄 DNA 体检</span>${rightTxt ? `<span class="klv2-rk">${esc(rightTxt)}</span>` : ''}</div>${body}</div>`;

  function renderError(code, msg) {
    containerEl.innerHTML = secWrap(code, `<div class="klv2-dna-card"><div class="klv2-dna-verdict">DNA 体检拉取失败：${esc(msg || '网络异常')}</div><div class="klv2-dna-acts"><button type="button" class="klv2-dna-btn" data-dna-act="retry">重试体检</button></div></div>`);
    const b = containerEl.querySelector('[data-dna-act="retry"]');
    if (b) b.onclick = (ev) => { ev?.stopPropagation?.(); load(code, { force: true }); };
  }

  function renderModel(m) {
    if (!m.available) { containerEl.innerHTML = secWrap(m.asof, `<div class="klv2-dna-card"><div class="klv2-dna-verdict">${esc(m.verdict)}</div></div>`); return; }
    const volPill = m.isHighVolSec
      ? `<span class="klv2-tag ${m.secVolCls}" title="板块本身波动率属性（独立标注，不计入股性健康分）">${esc((m.secVolBadge || '高波板块') + (m.secVolPct100 != null ? ` ${Math.round(m.secVolPct100)}%` : ''))}</span>`
      : (m.secVolPct100 != null ? `<span class="klv2-tag mut" title="所属板块波动率全市场分位（独立标注，不计入股性健康分）">板块波动 ${Math.round(m.secVolPct100)}%</span>` : '');
    const dv = m.divergence;
    const dvHtml = dv?.available ? `<div class="klv2-dna-div${dv.level === 'bad' ? ' is-bad' : (dv.level === 'warn' ? ' is-warn' : '')}"><div class="klv2-rsec-hd"><span>板块联动 · ${esc(dv.sectorName)}</span><span class="klv2-tag ${dv.levelCls}">${esc(dv.tag)}</span></div>${kvHtml([['脱节度', dv.decouplePct != null ? `${Math.round(dv.decouplePct)}%` : '—'], ['板块相关', dv.corrSector != null ? dv.corrSector.toFixed(2) : '—'], ['板涨它砸', `${dv.weirdDump120} 次`], ['逆势拔葱', `${dv.weirdSpike120} 次`], ['逆势抗跌', `${dv.strongResist120} 次`]])}</div>` : '';
    const m5Html = m.m5?.requested ? `<div class="klv2-dna-m5${m.m5.available && m.m5.disguisedFlag ? ' is-flag' : ''}"><div class="klv2-rsec-hd"><span>5分钟深检结果</span><span class="klv2-tag ${m.m5.available ? (m.m5.disguisedFlag ? 'bad' : 'good') : 'mut'}">${m.m5.available ? (m.m5.disguisedFlag ? '笑面虎' : '表里如一') : '暂不可用'}</span></div>${m.m5.available ? kvHtml([['冲高回落率', fmtRate(m.m5.spikeFadeRate)], ['阴线量占比', fmtRate(m.m5.downVolShare)], ['覆盖样本', `${m.m5.nDays}日 / ${m.m5.nBars}根`]]) + (m.m5.note ? `<div class="klv2-dna-drift">${esc(m.m5.note)}</div>` : '') : `<div class="klv2-dna-drift">${esc(m.m5.note || '5分钟历史行情暂不可用，请稍后重试')}</div>`}</div>` : '';
    const boxHtml = m.box250 ? `<div class="klv2-dna-box"><div class="klv2-rsec-hd"><span>250日箱体定位</span><span class="klv2-rk">分位 ${m.box250.posPct != null ? `${Math.round(m.box250.posPct)}%` : '—'}${m.box250.ampPct != null ? ` · 振幅 ${Math.round(m.box250.ampPct)}%` : ''}</span></div><div class="klv2-dna-btrack"><i class="klv2-dna-bfill" style="width:${m.box250.posClamped.toFixed(1)}%"></i></div><div class="klv2-dna-bmeta"><span>低 ${fmtNum(m.box250.low, 2)}</span><span>现 ${fmtNum(m.box250.close, 2)}</span><span>高 ${fmtNum(m.box250.high, 2)}</span></div></div>` : '';
    const impHtml = m.impulses.length ? `<div class="klv2-rsec-hd">近 5 次大阳脉冲后续</div><table class="klv2-dna-tbl"><thead><tr><th>日期</th><th>当日</th><th>T+1</th><th>T+3</th><th>T+5</th></tr></thead><tbody>${m.impulses.map((im) => `<tr${im.akill ? ' class="is-akill"' : ''}><td>${esc(im.dateShort + (im.akill ? ' ⚠' : ''))}</td>${[im.ret1, im.t1, im.t3, im.t5].map((v) => `<td class="${pctCls(v)}">${fmtPct(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '';

    containerEl.innerHTML = secWrap(m.asof, `<div class="klv2-dna-card${m.level === 'bad' ? ' is-bad' : (m.level === 'warn' ? ' is-warn' : '')}">`
      + `<div class="klv2-dna-verdict">${esc(m.verdict)}</div>`
      + `<div class="klv2-dna-badges"><span class="klv2-dna-score-pill" title="0~100分，越高越干净，越低恶庄特征越重（独立于板块波动率）"><span class="klv2-rk">股性健康分</span><span class="klv2-dna-score-num">${esc(m.r3ScoreText)}</span>${m.badge ? `<span class="klv2-tag ${m.levelCls}">${esc(m.badge)}</span>` : ''}</span>${volPill}</div>`
      + `<div class="klv2-dna-drift">${esc(m.driftText)}${m.driftAlarm ? '<span class="klv2-tag bad"> 最近变脸</span>' : ''}</div>${dvHtml}`
      + `<div class="klv2-dna-acts"><button type="button" class="klv2-dna-btn${isOverlayOn() ? ' is-on' : ''}" data-dna-ov="1">主图显示案发现场</button><button type="button" class="klv2-dna-btn" data-dna-act="m5"${m5Busy ? ' disabled' : ''}>${m5Busy ? '5分深检中…' : '做一次5分深检（查伪装恶庄）'}</button></div>`
      + `${m5Html}${boxHtml}${impHtml}</div>`);
    const ovBtn = containerEl.querySelector('button[data-dna-ov="1"]');
    if (ovBtn) ovBtn.onclick = (ev) => { ev?.stopPropagation?.(); const next = !isOverlayOn(); store?.applySettings?.({ tools: { dna: next } }); ovBtn.classList.toggle('is-on', next); };
    const m5Btn = containerEl.querySelector('[data-dna-act="m5"]');
    if (m5Btn) m5Btn.onclick = (ev) => { ev?.stopPropagation?.(); runDeep5m(); };
  }

  function runDeep5m() {
    if (unmounted || m5Busy || !curCode || !isStockCode(curCode)) return Promise.resolve(null);
    const c = curCode; m5Busy = true;
    if (lastRes) renderModel(buildDnaViewModel(c, lastRes));
    const my = ++seq;
    return requestDna(c, { include5m: true, force: true, scope: SCOPE_5M }).then((res) => {
      if (unmounted || my !== seq || curCode !== c) return null;
      m5Busy = false; lastRes = res || { ok: true, available: false }; renderModel(buildDnaViewModel(c, lastRes)); return lastRes;
    }).catch(() => {
      if (unmounted || my !== seq || curCode !== c) return null;
      m5Busy = false;
      lastRes = Object.assign({}, lastRes || { ok: true, available: false }, { m5: { requested: true, available: false, status: 'error', note: '5分钟深检请求失败，请稍后重试' } });
      renderModel(buildDnaViewModel(c, lastRes)); return null;
    });
  }

  function load(code, opts) {
    if (unmounted) return Promise.resolve(null);
    const c = String(code || '').trim().toUpperCase(), force = !!(opts && opts.force);
    if (!c || !isStockCode(c)) { curCode = ''; lastRes = null; inflightCode = ''; inflightPromise = null; containerEl.textContent = ''; return Promise.resolve(null); }
    if (!force && curCode === c && lastRes && containerEl.childElementCount > 0) return Promise.resolve(lastRes);
    if (!force && inflightCode === c && inflightPromise) return inflightPromise;
    curCode = c; m5Busy = false;
    containerEl.innerHTML = secWrap(c, '<div class="klv2-empty">正在计算恶庄 DNA 体检…</div>');
    const my = ++seq;
    const clearInflight = () => { if (inflightCode === c && my === seq) { inflightCode = ''; inflightPromise = null; } };
    const applyRes = (res) => { if (unmounted || my !== seq || curCode !== c) return null; lastRes = res; renderModel(buildDnaViewModel(c, res)); return res; };
    const p = requestDna(c, { include5m: false, force, scope: SCOPE_DAILY }).then((res) => { clearInflight(); return applyRes(res); }).catch((err) => {
      clearInflight();
      if (unmounted || my !== seq || curCode !== c) return null;
      if (err?.name === 'AbortError' && typeof fetch === 'function') {
        return fetchDnaDirect(c, false).then(applyRes).catch((e2) => { if (unmounted || my !== seq || curCode !== c) return null; lastRes = null; renderError(c, e2?.message || '请求被中断'); return null; });
      }
      lastRes = null; renderError(c, err?.message || '网络异常'); return null;
    });
    inflightCode = c; inflightPromise = p; return p;
  }

  const unsub = store?.on ? store.on('settings', () => { containerEl.querySelector('button[data-dna-ov="1"]')?.classList.toggle('is-on', isOverlayOn()); }) : () => {};
  return {
    load,
    clear() { curCode = ''; lastRes = null; inflightCode = ''; inflightPromise = null; m5Busy = false; containerEl.textContent = ''; },
    unmount() { if (unmounted) return; unmounted = true; seq += 1; unsub(); dataCache?.abortScope?.(SCOPE_DAILY); dataCache?.abortScope?.(SCOPE_5M); },
  };
}
