/**
 * K线 v2 · 体检抽屉内「恶庄 DNA 体检」卡片（纯 ESM，零裸色值，Node 可导入）。
 * 消费 GET /api/p/kline/dna/{ts_code}?include_5m=0|1，独立于 v6 评分存在，任意 A 股个股均可手动深检。
 */

import { isStockCode } from './store.js?v=0.9.72';

const STYLE_ID = 'klv2-dna-sec-css';
const SCOPE_DAILY = 'dna_drawer';
const SCOPE_5M = 'dna_drawer_5m';
const LEVEL_CLS = Object.freeze({ bad: 'bad', warn: 'warn', clean: 'good', na: 'mut' });
const BADGE_ALIAS = Object.freeze({
  '独立恶庄高危': '吃人屠夫',
  '高危恶庄': '吃人屠夫',
  '头号恶庄': '吃人屠夫',
  '手黑需防': '恶庄警惕',
  '偏凶需防': '恶庄警惕',
  '总体正常': '偶有抽风',
  '股性干净': '清白良民',
});
const DIV_TAG_ALIAS = Object.freeze({
  '逆势偏怪': '爱唱反调',
  '逆势抗跌': '硬核抗揍',
  '跟随正常': '规矩跟班',
});

const DNA_SEC_CSS = `
.klv2-dna-card{display:flex;flex-direction:column;gap:8px;padding:10px;border-radius:var(--r-base-md);border:1px solid var(--line-soft);background:var(--card2);}
.klv2-dna-card.is-bad{border-color:color-mix(in srgb,var(--danger-solid) 52%,var(--line));box-shadow:inset 3px 0 0 var(--danger-solid);}
.klv2-dna-card.is-warn{border-color:color-mix(in srgb,var(--warn-solid) 48%,var(--line));}
.klv2-dna-verdict{font-size:0.74rem;line-height:1.5;color:var(--fg-strong);font-weight:500;}
.klv2-dna-badges{display:flex;flex-wrap:wrap;align-items:center;gap:6px;}
.klv2-dna-score-pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:var(--r-base-sm);border:1px solid var(--line);background:var(--card);font-size:0.7rem;}
.klv2-dna-score-num{font-family:var(--font-num);font-weight:700;color:var(--fg-strong);}
.klv2-dna-drift{font-size:0.69rem;line-height:1.45;color:var(--dim);}
.klv2-dna-acts{display:flex;flex-wrap:wrap;gap:6px;}
body #klineModal.klv2 .klv2-dna-btn{flex:1 1 auto;display:inline-flex;align-items:center;justify-content:center;gap:4px;min-height:26px;padding:4px 8px;border-radius:var(--r-base-sm);border:1px solid var(--line);background:var(--card);color:var(--fg);font-size:0.7rem;cursor:pointer;transition:border-color 120ms ease,background 120ms ease,color 120ms ease;}
body #klineModal.klv2 .klv2-dna-btn:hover:not(:disabled){border-color:var(--accent);background:var(--card2);color:var(--fg-strong);}
body #klineModal.klv2 .klv2-dna-btn.is-on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink);font-weight:600;}
.klv2-dna-m5{padding:7px 8px;border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card);display:flex;flex-direction:column;gap:4px;font-size:0.69rem;}
.klv2-dna-m5.is-flag{border-color:color-mix(in srgb,var(--danger-solid) 52%,var(--line));background:var(--danger-bg);}
.klv2-dna-div{padding:7px 8px;border-radius:var(--r-base-sm);border:1px solid var(--line-soft);background:var(--card);display:flex;flex-direction:column;gap:4px;font-size:0.69rem;}
.klv2-dna-div.is-bad{border-color:color-mix(in srgb,var(--danger-solid) 48%,var(--line));}
.klv2-dna-div.is-warn{border-color:color-mix(in srgb,var(--warn-solid) 48%,var(--line));}
.klv2-dna-box{display:flex;flex-direction:column;gap:4px;}
.klv2-dna-btrack{position:relative;height:6px;border-radius:var(--r-base-pill);background:var(--card);border:1px solid var(--line-soft);overflow:hidden;}
.klv2-dna-bfill{display:block;height:100%;border-radius:var(--r-base-pill);background:var(--accent);}
.klv2-dna-bmeta{display:flex;align-items:center;justify-content:space-between;gap:6px;font-family:var(--font-num);font-size:0.66rem;color:var(--dim);}
.klv2-dna-tbl{width:100%;border-collapse:collapse;font-family:var(--font-num);font-size:0.67rem;}
.klv2-dna-tbl th{text-align:right;font-weight:500;color:var(--dim);padding:3px 2px;border-bottom:1px solid var(--line-soft);}
.klv2-dna-tbl th:first-child,.klv2-dna-tbl td:first-child{text-align:left;}
.klv2-dna-tbl td{text-align:right;padding:3px 2px;border-bottom:1px solid var(--line-soft);color:var(--fg);}
.klv2-dna-tbl tr:last-child td{border-bottom:0;}
.klv2-dna-tbl tr.is-akill td{background:var(--danger-bg);}
.klv2-dna-tbl td.is-up{color:var(--up);}
.klv2-dna-tbl td.is-down{color:var(--down);}
`;

function injectCss(doc) {
  if (!doc || !doc.head || doc.getElementById(STYLE_ID)) return;
  const s = doc.createElement('style');
  s.id = STYLE_ID;
  s.textContent = DNA_SEC_CSS;
  doc.head.appendChild(s);
}

const isNum = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const fmtPct = (v) => (isNum(v) ? ((Number(v) > 0 ? '+' : '') + Number(v).toFixed(1) + '%') : '—');
const fmtNum = (v, d) => (isNum(v) ? Number(v).toFixed(d) : '—');
const fmtRate = (v) => {
  if (!isNum(v)) return '—';
  const n = Number(v);
  return (Math.abs(n) <= 1 ? (n * 100).toFixed(1) : n.toFixed(1)) + '%';
};
function fmtShortDate(raw) {
  const s = String(raw || '').replace(/\D/g, '');
  if (s.length >= 8) return s.slice(4, 6) + '-' + s.slice(6, 8);
  return String(raw || '—');
}
function addEl(doc, parent, tag, cls, text) {
  const el = doc.createElement(tag);
  if (cls) el.className = cls;
  if (text != null) el.textContent = String(text);
  parent.appendChild(el);
  return el;
}

/** 将 /api/p/kline/dna 响应归一化为视图模型（纯函数，Node 可直接单测）。 */
export function buildDnaViewModel(code, res) {
  const c = String(code || (res && res.code) || '').trim().toUpperCase();
  if (!res || res.ok === false || !res.available) {
    return {
      code: c,
      available: false,
      asof: String((res && res.asof) || ''),
      verdict: String((res && res.summary && res.summary.verdict) || (res && res.note) || '暂无该票恶庄 DNA 体检数据'),
      r3Score: null,
      r3ScoreText: '—/100',
      badge: '暂无',
      level: 'na',
      levelCls: 'mut',
      secVolBadge: '',
      secVolPct: null,
      secVolPct100: null,
      isHighVolSec: false,
      secVolCls: 'mut',
      idioAkill120: 0,
      victimAkill120: 0,
      idioFbrk250: 0,
      driftAlarm: false,
      driftText: '近半年独立A杀 0 次；另有 0 次大盘/板块连累已免责',
      divergence: { available: false },
      box250: null,
      impulses: [],
      m5: { requested: false, available: false, status: 'idle', nBars: 0, nDays: 0, spikeFadeRate: null, downVolShare: null, disguisedFlag: false, note: '' },
    };
  }
  const sum = (res.summary && typeof res.summary === 'object') ? res.summary : {};
  const levelRaw = String(sum.level || 'na').toLowerCase();
  const level = Object.prototype.hasOwnProperty.call(LEVEL_CLS, levelRaw) ? levelRaw : 'na';
  const r3Score = isNum(sum.r3_score) ? Number(sum.r3_score) : null;
  const secVolPct = isNum(sum.sec_vol_pct) ? Number(sum.sec_vol_pct) : null;
  const secVolPct100 = secVolPct == null ? null : (secVolPct <= 1 ? secVolPct * 100 : secVolPct);
  const secVolBadge = String(sum.sec_vol_badge || '').trim();
  const isHighVolSec = Boolean(secVolBadge) || (secVolPct100 != null && secVolPct100 >= 80);
  const secVolCls = isHighVolSec ? 'warn' : 'mut';
  const idioAkill120 = isNum(sum.idio_akill_120) ? Math.max(0, Math.round(Number(sum.idio_akill_120))) : 0;
  const victimAkill120 = isNum(sum.victim_akill_120) ? Math.max(0, Math.round(Number(sum.victim_akill_120))) : 0;
  const idioFbrk250 = isNum(sum.idio_fbrk_250) ? Math.max(0, Math.round(Number(sum.idio_fbrk_250))) : 0;
  const driftAlarm = !!sum.drift_alarm;
  const driftText = `近半年独立A杀 ${idioAkill120} 次；另有 ${victimAkill120} 次大盘/板块连累已免责`;

  const b = (res.box250 && typeof res.box250 === 'object') ? res.box250 : null;
  const box250 = (b && (isNum(b.low) || isNum(b.high) || isNum(b.pos_pct))) ? {
    low: isNum(b.low) ? Number(b.low) : null,
    high: isNum(b.high) ? Number(b.high) : null,
    close: isNum(b.close) ? Number(b.close) : null,
    ampPct: isNum(b.amp_pct) ? Number(b.amp_pct) : null,
    posPct: isNum(b.pos_pct) ? Number(b.pos_pct) : null,
    posClamped: isNum(b.pos_pct) ? Math.max(0, Math.min(100, Number(b.pos_pct))) : 0,
  } : null;

  const rawImp = Array.isArray(res.impulses) ? res.impulses.slice() : [];
  rawImp.sort((a, b2) => String(b2?.d || '').localeCompare(String(a?.d || '')));
  const impulses = rawImp.slice(0, 5).map((it) => ({
    d: String(it?.d || ''),
    dateShort: fmtShortDate(it?.d),
    ret1: isNum(it?.ret1) ? Number(it.ret1) : null,
    t1: isNum(it?.t1) ? Number(it.t1) : null,
    t3: isNum(it?.t3) ? Number(it.t3) : null,
    t5: isNum(it?.t5) ? Number(it.t5) : null,
    akill: !!it?.akill,
  }));

  const m5Raw = (res.m5 && typeof res.m5 === 'object') ? res.m5 : {};
  const m5 = {
    requested: !!m5Raw.requested,
    available: !!m5Raw.available,
    status: String(m5Raw.status || ''),
    nBars: isNum(m5Raw.n_bars) ? Number(m5Raw.n_bars) : 0,
    nDays: isNum(m5Raw.n_days) ? Number(m5Raw.n_days) : 0,
    spikeFadeRate: isNum(m5Raw.spike_fade_rate) ? Number(m5Raw.spike_fade_rate) : null,
    downVolShare: isNum(m5Raw.down_vol_share) ? Number(m5Raw.down_vol_share) : null,
    disguisedFlag: !!m5Raw.disguised_flag,
    note: String(m5Raw.note || ''),
  };

  const dvRaw = (res.divergence && typeof res.divergence === 'object') ? res.divergence : {};
  const dvLvlRaw = String(dvRaw.level || 'mut').toLowerCase();
  const dvLevel = (dvLvlRaw === 'bad' || dvLvlRaw === 'warn' || dvLvlRaw === 'good') ? dvLvlRaw : 'mut';
  const rawDvTag = String(dvRaw.tag || '规矩跟班').trim();
  const divergence = dvRaw.available ? {
    available: true,
    sectorName: String(dvRaw.sector_name || sum.sector_name || '板块').trim() || '板块',
    decouplePct: isNum(dvRaw.decouple_pct) ? Number(dvRaw.decouple_pct) : null,
    corrSector: isNum(dvRaw.corr_sector) ? Number(dvRaw.corr_sector) : null,
    weirdDump120: isNum(dvRaw.weird_dump_120) ? Math.max(0, Math.round(Number(dvRaw.weird_dump_120))) : 0,
    weirdSpike120: isNum(dvRaw.weird_spike_120) ? Math.max(0, Math.round(Number(dvRaw.weird_spike_120))) : 0,
    weirdDays120: isNum(dvRaw.weird_days_120) ? Math.max(0, Math.round(Number(dvRaw.weird_days_120))) : 0,
    strongResist120: isNum(dvRaw.strong_resist_120) ? Math.max(0, Math.round(Number(dvRaw.strong_resist_120))) : 0,
    tag: DIV_TAG_ALIAS[rawDvTag] || rawDvTag,
    level: dvLevel,
    levelCls: dvLevel,
  } : { available: false };

  const rawBadge = String(sum.badge || (level === 'bad' ? '吃人屠夫' : level === 'warn' ? '恶庄警惕' : level === 'clean' ? (idioAkill120 > 0 ? '偶有抽风' : '清白良民') : '待观察')).trim();

  return {
    code: c,
    available: true,
    asof: String(res.asof || '').trim(),
    source: String(res.source || '').trim(),
    verdict: String(sum.verdict || '').trim() || '已完成恶庄 DNA 日频体检',
    r3Score,
    r3ScoreText: r3Score != null ? (Math.round(r3Score) + '/100') : '—/100',
    badge: BADGE_ALIAS[rawBadge] || rawBadge,
    level,
    levelCls: LEVEL_CLS[level],
    secVolBadge,
    secVolPct,
    secVolPct100,
    isHighVolSec,
    secVolCls,
    idioAkill120,
    victimAkill120,
    idioFbrk250,
    driftAlarm,
    driftText,
    divergence,
    box250,
    impulses,
    m5,
  };
}

/** 挂载体检抽屉内的恶庄 DNA 体检卡片（DOM-free 安全，Node 可导入）。 */
export function mountDnaSection(containerEl, store, dataCache) {
  if (typeof document === 'undefined' || !containerEl) {
    return { load: () => Promise.resolve(null), clear: () => {}, unmount: () => {} };
  }
  const doc = containerEl.ownerDocument || document;
  injectCss(doc);

  let curCode = '';
  let lastRes = null;
  let seq = 0;
  let m5Busy = false;
  let unmounted = false;
  let inflightCode = '';
  let inflightPromise = null;

  const isOverlayOn = () => !!(store?.get?.()?.settings?.tools?.dna);
  const pctCls = (v) => (v == null ? '' : (v > 0 ? 'is-up' : (v < 0 ? 'is-down' : '')));

  async function fetchDnaDirect(code, include5m) {
    if (typeof fetch !== 'function') throw new Error('fetch unavailable');
    const url = '/api/p/kline/dna/' + encodeURIComponent(code) + '?include_5m=' + (include5m ? 1 : 0);
    const r = await fetch(url, { cache: 'no-store' });
    if (!r.ok) {
      let detail = 'HTTP ' + r.status;
      try { const ej = await r.json(); if (ej && (ej.detail || ej.reason)) detail = String(ej.detail || ej.reason); } catch (e) {}
      const err = new Error(detail); err.status = r.status; throw err;
    }
    return r.json();
  }

  function renderError(code, msg) {
    containerEl.textContent = '';
    const sec = addEl(doc, containerEl, 'div', 'klv2-rsec');
    const hd = addEl(doc, sec, 'div', 'klv2-rsec-hd');
    addEl(doc, hd, 'span', '', '恶庄 DNA 体检');
    if (code) addEl(doc, hd, 'span', 'klv2-rk', code);
    const card = addEl(doc, sec, 'div', 'klv2-dna-card');
    addEl(doc, card, 'div', 'klv2-dna-verdict', 'DNA 体检拉取失败：' + (msg || '网络异常'));
    const acts = addEl(doc, card, 'div', 'klv2-dna-acts');
    const retryBtn = addEl(doc, acts, 'button', 'klv2-dna-btn', '重试体检');
    retryBtn.type = 'button';
    retryBtn.onclick = (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); load(code, { force: true }); };
  }

  function renderLoading(code) {
    containerEl.textContent = '';
    const sec = addEl(doc, containerEl, 'div', 'klv2-rsec');
    const hd = addEl(doc, sec, 'div', 'klv2-rsec-hd');
    addEl(doc, hd, 'span', '', '恶庄 DNA 体检');
    addEl(doc, hd, 'span', 'klv2-rk', code);
    addEl(doc, sec, 'div', 'klv2-empty', '正在计算恶庄 DNA 体检…');
  }

  function renderModel(m) {
    containerEl.textContent = '';
    const sec = addEl(doc, containerEl, 'div', 'klv2-rsec');
    const hd = addEl(doc, sec, 'div', 'klv2-rsec-hd');
    addEl(doc, hd, 'span', '', '恶庄 DNA 体检');
    if (m.asof) addEl(doc, hd, 'span', 'klv2-rk', m.asof);

    const card = addEl(doc, sec, 'div', 'klv2-dna-card' + (m.level === 'bad' ? ' is-bad' : (m.level === 'warn' ? ' is-warn' : '')));

    // 1) Plain-spoken verdict line
    addEl(doc, card, 'div', 'klv2-dna-verdict', m.verdict);

    if (!m.available) {
      return;
    }

    // 2) Dual badges: 股性健康分 + SEPARATE 板块波动 pill (never conflated!)
    const badges = addEl(doc, card, 'div', 'klv2-dna-badges');
    const scPill = addEl(doc, badges, 'span', 'klv2-dna-score-pill');
    scPill.title = '0~100分，越高越干净，越低恶庄特征越重（独立于板块波动率）';
    addEl(doc, scPill, 'span', 'klv2-rk', '股性健康分');
    addEl(doc, scPill, 'span', 'klv2-dna-score-num', m.r3ScoreText);
    if (m.badge) addEl(doc, scPill, 'span', 'klv2-tag ' + m.levelCls, m.badge);
    if (m.isHighVolSec) {
      const volTxt = (m.secVolBadge || '高波板块') + (m.secVolPct100 != null ? (' ' + Math.round(m.secVolPct100) + '%') : '');
      const volPill = addEl(doc, badges, 'span', 'klv2-tag ' + m.secVolCls, volTxt);
      volPill.title = '板块本身波动率属性（独立标注，不计入股性健康分）';
    } else if (m.secVolPct100 != null) {
      const volPill = addEl(doc, badges, 'span', 'klv2-tag mut', '板块波动 ' + Math.round(m.secVolPct100) + '%');
      volPill.title = '所属板块波动率全市场分位（独立标注，不计入股性健康分）';
    }

    // 3) Near-120d drift summary
    const driftEl = addEl(doc, card, 'div', 'klv2-dna-drift', m.driftText);
    if (m.driftAlarm) {
      addEl(doc, driftEl, 'span', 'klv2-tag bad', ' 最近变脸');
    }

    // 3b) Counter-sector / counter-market divergence diagnostic
    if (m.divergence && m.divergence.available) {
      const dv = m.divergence;
      const dvBox = addEl(doc, card, 'div', 'klv2-dna-div' + (dv.level === 'bad' ? ' is-bad' : (dv.level === 'warn' ? ' is-warn' : '')));
      const dvHd = addEl(doc, dvBox, 'div', 'klv2-rsec-hd');
      addEl(doc, dvHd, 'span', '', '板块联动 · ' + dv.sectorName);
      addEl(doc, dvHd, 'span', 'klv2-tag ' + dv.levelCls, dv.tag);
      const dvKvs = addEl(doc, dvBox, 'div', 'klv2-rkvs');
      [
        ['脱节度', dv.decouplePct != null ? (Math.round(dv.decouplePct) + '%') : '—'],
        ['板块相关', dv.corrSector != null ? dv.corrSector.toFixed(2) : '—'],
        ['板涨它砸', dv.weirdDump120 + ' 次'],
        ['逆势拔葱', dv.weirdSpike120 + ' 次'],
        ['逆势抗跌', dv.strongResist120 + ' 次'],
      ].forEach(([k, v]) => {
        const row = addEl(doc, dvKvs, 'div', 'klv2-rkv');
        addEl(doc, row, 'span', 'klv2-rk', k);
        addEl(doc, row, 'span', 'klv2-rv', v);
      });
    }

    // 4) Toggle button + 5) On-demand 5m deep-check button
    const acts = addEl(doc, card, 'div', 'klv2-dna-acts');
    const on = isOverlayOn();
    const ovBtn = addEl(doc, acts, 'button', 'klv2-dna-btn' + (on ? ' is-on' : ''), '主图显示案发现场');
    ovBtn.type = 'button';
    ovBtn.dataset.dnaOv = '1';
    ovBtn.onclick = (ev) => {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      const cur = isOverlayOn();
      store?.applySettings?.({ tools: { dna: !cur } });
      ovBtn.classList.toggle('is-on', !cur);
    };

    const m5Btn = addEl(doc, acts, 'button', 'klv2-dna-btn', m5Busy ? '5分深检中…' : '做一次5分深检（查伪装恶庄）');
    m5Btn.type = 'button';
    m5Btn.disabled = m5Busy;
    m5Btn.onclick = (ev) => {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      runDeep5m();
    };

    // 5m results / graceful unavailable note
    if (m.m5 && m.m5.requested) {
      const m5Box = addEl(doc, card, 'div', 'klv2-dna-m5' + (m.m5.available && m.m5.disguisedFlag ? ' is-flag' : ''));
      const m5Hd = addEl(doc, m5Box, 'div', 'klv2-rsec-hd');
      addEl(doc, m5Hd, 'span', '', '5分钟深检结果');
      if (m.m5.available) {
        addEl(doc, m5Hd, 'span', 'klv2-tag ' + (m.m5.disguisedFlag ? 'bad' : 'good'), m.m5.disguisedFlag ? '笑面虎' : '表里如一');
        const kvs = addEl(doc, m5Box, 'div', 'klv2-rkvs');
        [
          ['冲高回落率', fmtRate(m.m5.spikeFadeRate)],
          ['阴线量占比', fmtRate(m.m5.downVolShare)],
          ['覆盖样本', m.m5.nDays + '日 / ' + m.m5.nBars + '根'],
        ].forEach(([k, v]) => {
          const row = addEl(doc, kvs, 'div', 'klv2-rkv');
          addEl(doc, row, 'span', 'klv2-rk', k);
          addEl(doc, row, 'span', 'klv2-rv', v);
        });
        if (m.m5.note) addEl(doc, m5Box, 'div', 'klv2-dna-drift', m.m5.note);
      } else {
        addEl(doc, m5Hd, 'span', 'klv2-tag mut', '暂不可用');
        addEl(doc, m5Box, 'div', 'klv2-dna-drift', m.m5.note || '5分钟历史行情暂不可用，请稍后重试');
      }
    }

    // 6) 250d box position bar
    if (m.box250) {
      const box = addEl(doc, card, 'div', 'klv2-dna-box');
      const bHd = addEl(doc, box, 'div', 'klv2-rsec-hd');
      addEl(doc, bHd, 'span', '', '250日箱体定位');
      addEl(doc, bHd, 'span', 'klv2-rk', '分位 ' + (m.box250.posPct != null ? (Math.round(m.box250.posPct) + '%') : '—') + (m.box250.ampPct != null ? (' · 振幅 ' + Math.round(m.box250.ampPct) + '%') : ''));
      const track = addEl(doc, box, 'div', 'klv2-dna-btrack');
      const fill = addEl(doc, track, 'i', 'klv2-dna-bfill');
      fill.style.width = m.box250.posClamped.toFixed(1) + '%';
      const meta = addEl(doc, box, 'div', 'klv2-dna-bmeta');
      addEl(doc, meta, 'span', '', '低 ' + fmtNum(m.box250.low, 2));
      addEl(doc, meta, 'span', '', '现 ' + fmtNum(m.box250.close, 2));
      addEl(doc, meta, 'span', '', '高 ' + fmtNum(m.box250.high, 2));
    }

    // 7) Compact table of recent 5 big-yang impulses
    if (m.impulses.length) {
      addEl(doc, card, 'div', 'klv2-rsec-hd', '近 5 次大阳脉冲后续');
      const tbl = addEl(doc, card, 'table', 'klv2-dna-tbl');
      const thead = addEl(doc, tbl, 'thead');
      const htr = addEl(doc, thead, 'tr');
      ['日期', '当日', 'T+1', 'T+3', 'T+5'].forEach((h) => addEl(doc, htr, 'th', '', h));
      const tbody = addEl(doc, tbl, 'tbody');
      m.impulses.forEach((im) => {
        const tr = addEl(doc, tbody, 'tr', im.akill ? 'is-akill' : '');
        addEl(doc, tr, 'td', '', im.dateShort + (im.akill ? ' ⚠' : ''));
        [im.ret1, im.t1, im.t3, im.t5].forEach((v) => addEl(doc, tr, 'td', pctCls(v), fmtPct(v)));
      });
    }
  }

  function runDeep5m() {
    if (unmounted || m5Busy || !curCode || !isStockCode(curCode)) return Promise.resolve(null);
    const c = curCode;
    m5Busy = true;
    if (lastRes) renderModel(buildDnaViewModel(c, lastRes));
    const my = ++seq;
    const req = (dataCache && typeof dataCache.getDna === 'function')
      ? dataCache.getDna(c, { include5m: true, force: true, scope: SCOPE_5M })
      : fetchDnaDirect(c, true);
    return req.then((res) => {
      if (unmounted || my !== seq || curCode !== c) return null;
      m5Busy = false;
      lastRes = res || { ok: true, available: false };
      renderModel(buildDnaViewModel(c, lastRes));
      return lastRes;
    }).catch(() => {
      if (unmounted || my !== seq || curCode !== c) return null;
      m5Busy = false;
      const fallback = Object.assign({}, lastRes || { ok: true, available: false }, {
        m5: { requested: true, available: false, status: 'error', note: '5分钟深检请求失败，请稍后重试' },
      });
      lastRes = fallback;
      renderModel(buildDnaViewModel(c, fallback));
      return null;
    });
  }

  function load(code, opts) {
    if (unmounted) return Promise.resolve(null);
    const c = String(code || '').trim().toUpperCase();
    const o = opts || {};
    if (!c || !isStockCode(c)) {
      curCode = ''; lastRes = null; inflightCode = ''; inflightPromise = null; containerEl.textContent = '';
      return Promise.resolve(null);
    }
    if (!o.force && curCode === c && lastRes && containerEl.childElementCount > 0) {
      return Promise.resolve(lastRes);
    }
    if (!o.force && inflightCode === c && inflightPromise) {
      return inflightPromise;
    }
    curCode = c;
    m5Busy = false;
    renderLoading(c);
    const my = ++seq;
    const req = (dataCache && typeof dataCache.getDna === 'function')
      ? dataCache.getDna(c, { include5m: false, force: !!o.force, scope: SCOPE_DAILY })
      : fetchDnaDirect(c, false);
    const clearInflight = () => { if (inflightCode === c && my === seq) { inflightCode = ''; inflightPromise = null; } };
    const p = req.then((res) => {
      clearInflight();
      if (unmounted || my !== seq || curCode !== c) return null;
      lastRes = res;
      renderModel(buildDnaViewModel(c, res));
      return res;
    }).catch((err) => {
      clearInflight();
      if (unmounted || my !== seq || curCode !== c) return null;
      if (err && err.name === 'AbortError' && typeof fetch === 'function') {
        return fetchDnaDirect(c, false).then((res2) => {
          if (unmounted || my !== seq || curCode !== c) return null;
          lastRes = res2;
          renderModel(buildDnaViewModel(c, res2));
          return res2;
        }).catch((err2) => {
          if (unmounted || my !== seq || curCode !== c) return null;
          lastRes = null;
          renderError(c, err2?.message || '请求被中断');
          return null;
        });
      }
      lastRes = null;
      renderError(c, err?.message || '网络异常');
      return null;
    });
    inflightCode = c;
    inflightPromise = p;
    return p;
  }

  const unsub = store?.on ? store.on('settings', () => {
    const btn = containerEl.querySelector('button[data-dna-ov="1"]');
    if (btn) btn.classList.toggle('is-on', isOverlayOn());
  }) : () => {};

  return {
    load,
    clear() { curCode = ''; lastRes = null; inflightCode = ''; inflightPromise = null; m5Busy = false; containerEl.textContent = ''; },
    unmount() {
      if (unmounted) return;
      unmounted = true;
      seq += 1;
      unsub();
      if (dataCache?.abortScope) {
        dataCache.abortScope(SCOPE_DAILY);
        dataCache.abortScope(SCOPE_5M);
      }
    },
  };
}
