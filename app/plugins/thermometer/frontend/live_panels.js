// 情绪温度计 · v2.0 盘中实时态、因子1进度、昨涨停溢价与晋级明细渲染组件（零裸色，import 期零 DOM 副作用）

import {
  num, pctRank, burstRate, fmt, fmtPct, fmtDateDash, fmtSignedPct, normDate8, el, sec,
} from './helpers.js';

function fmtCompactNum(v) {
  const n = num(v);
  if (n === null) return '缺';
  return Math.abs(n - Math.round(n)) < 1e-6 ? String(Math.round(n)) : n.toFixed(1);
}

/** 提取因子 1（zt_total）盘中缩放进度信息；非缩放态（无 progress 或 progress >= 1）返回 null。 */
export function extractZtLiveProgress(today) {
  if (!today || !Array.isArray(today.factors)) return null;
  const f = today.factors.find((x) => x && x.key === 'zt_total');
  if (!f) return null;
  const progress = num(f.progress);
  if (progress === null || progress <= 0 || progress >= 1) return null;
  const raw = num(f.raw) !== null ? num(f.raw) : num(today.zt_total);
  const threshold = num(f.threshold);
  const rawThreshold = num(f.raw_threshold);
  const progressPct = Math.round(progress * 100);
  const xStr = raw === null ? '缺' : String(Math.round(raw));
  const yStr = fmtCompactNum(threshold);
  return {
    raw,
    threshold,
    rawThreshold,
    progress,
    progressPct,
    text: '实时 ' + xStr + ' 家 / 同时段预期 ' + yStr + ' 家（进度 ' + progressPct + '%）',
  };
}

/** 渲染顶栏时点与实时状态徽标。 */
export function renderStampContent(stamp, { asof, caliber, stage, live }) {
  stamp.textContent = '';
  const dateLabel = fmtDateDash(asof);
  const lv = live || { isLive: false, livePhase: 'CLOSE', liveTime: null, liveProgress: null, liveEarly: false };

  if (lv.isLive) {
    const phaseLabel = lv.livePhase === 'POST_CLOSE_LIVE' ? '盘后实时' : '盘中实时';
    const timePart = lv.liveTime ? ' ' + lv.liveTime : '';
    const stampText = (dateLabel === '—' ? '' : dateLabel + ' ') + phaseLabel + timePart;
    const bNode = el('b', 'thm-live-stamp');
    bNode.append(el('i', 'thm-live-dot'), document.createTextNode(stampText));
    stamp.append(bNode);
    if (lv.liveProgress !== null && lv.liveProgress < 1) {
      const progPill = el('span', 'thm-pill is-accent thm-live-prog', '进度 ' + Math.round(lv.liveProgress * 100) + '%');
      progPill.title = '盘中涨停到达率进度曲线 p(t) = ' + (lv.liveProgress * 100).toFixed(1) + '%';
      stamp.append(progPill);
    }
    if (lv.liveEarly) {
      const earlyPill = el('span', 'thm-pill is-warn thm-live-early', '早盘初期·波动大');
      earlyPill.title = '09:30–09:45 早盘初期样本波动较大，冰点硬警报暂豁免，待 09:45 后确认';
      stamp.append(earlyPill);
    }
  } else {
    stamp.append(el('b', null, dateLabel === '—' ? '—' : dateLabel + ' 收盘'));
    if (lv.livePhase === 'PREOPEN') {
      const prePill = el('span', 'thm-pill is-warn thm-live-preopen', '竞价观察');
      prePill.title = '集合竞价观察（09:25–09:30），情绪主分沿用前日收盘' + (lv.liveTime ? ' · ' + lv.liveTime : '');
      stamp.append(prePill);
    }
  }

  stamp.append(
    el('span', 'thm-pill is-accent', caliber),
    el('span', 'thm-pill', '规则 stage ' + (stage || '缺'))
  );
}

/** 渲染因子 1（涨停家数）盘中实时进度透明条；无需展示时返回 null。 */
export function renderZtProgressBanner(today) {
  const info = extractZtLiveProgress(today);
  if (!info) return null;
  const bar = el('div', 'thm-zt-progress');
  bar.setAttribute('data-factor-key', 'zt_total');
  const tag = el('span', 'thm-pill is-accent', '涨停实时进度');
  const txt = el('span', 'thm-zt-progress-txt', info.text);
  bar.append(tag, txt);
  if (info.rawThreshold !== null) {
    const sub = el('span', 'thm-zt-progress-raw', '全天q50 ' + fmtCompactNum(info.rawThreshold) + ' 家');
    bar.append(sub);
    bar.title = '因子 1（涨停家数）盘中按经验到达率缩放：' + info.text
      + '；全天 60 日 q50 中枢 ' + fmtCompactNum(info.rawThreshold) + ' 家';
  } else {
    bar.title = '因子 1（涨停家数）盘中实时缩放：' + info.text;
  }
  return bar;
}

function signedTone(v) {
  if (v === null) return 'thm-miss';
  if (v > 0) return 'thm-up';
  if (v < 0) return 'thm-down';
  return '';
}

function makePremCell(key, label, valueText, valCls) {
  const cell = el('div', 'thm-prem-item');
  cell.setAttribute('data-prem-key', key);
  cell.append(el('span', 'thm-prem-lbl', label), el('b', 'thm-prem-val' + (valCls ? ' ' + valCls : ''), valueText));
  return cell;
}

/** 渲染简洁的「昨涨停溢价」伴随条带（竞价态优先展示 preopen_premium 并标「开盘溢价」）。 */
export function renderPremiumStrip({ emotion, today, live }) {
  const lv = live || { isLive: false, livePhase: 'CLOSE' };
  const isPreopen = lv.livePhase === 'PREOPEN';
  const prem = isPreopen
    ? ((emotion && emotion.preopen_premium) || (today && today.preopen_premium) || null)
    : ((today && today.premium) || (emotion && emotion.premium) || null);
  const mode = isPreopen ? 'preopen' : (lv.isLive ? 'live' : 'close');
  const tagText = isPreopen
    ? '开盘溢价'
    : (lv.isLive ? (lv.livePhase === 'POST_CLOSE_LIVE' ? '盘后实时' : '盘中实时') : '收盘');
  const tagCls = isPreopen ? 'thm-pill is-warn' : (lv.isLive ? 'thm-pill is-accent' : 'thm-pill');

  const rawObj = prem && typeof prem === 'object' ? prem : null;
  const meanVal = rawObj
    ? (num(rawObj.mean) !== null ? num(rawObj.mean) : (isPreopen ? num(rawObj.open_mean) : null))
    : null;
  const medianVal = rawObj ? num(rawObj.median) : null;
  const winRateVal = rawObj ? num(rawObj.win_rate) : null;
  const baseVal = rawObj ? num(rawObj.base) : null;
  const openMeanVal = rawObj ? num(rawObj.open_mean) : null;

  const strip = el('div', 'thm-premium-bar card pv-card');
  strip.setAttribute('data-premium-mode', mode);
  strip.title = isPreopen
    ? '昨日涨停非 ST 股今日集合竞价开盘溢价（独立展示，不计入 6 因子总分）'
    : '昨日涨停非 ST 股今日涨跌幅表现（独立展示，不计入 6 因子总分）';

  const head = el('div', 'thm-prem-head');
  head.append(el('b', null, '昨涨停溢价'), el('span', tagCls, tagText));

  const metrics = el('div', 'thm-prem-metrics');
  metrics.append(
    makePremCell('mean', '均涨', fmtSignedPct(meanVal, 2), signedTone(meanVal)),
    makePremCell('median', '中位涨', fmtSignedPct(medianVal, 2), signedTone(medianVal)),
    makePremCell(
      'win_rate',
      '红盘胜率',
      winRateVal === null ? '缺' : fmtPct(winRateVal, 1),
      winRateVal === null ? 'thm-miss' : (winRateVal >= 0.5 ? 'thm-up' : 'thm-down')
    )
  );
  if (!isPreopen && openMeanVal !== null) {
    metrics.append(makePremCell('open_mean', '开盘均涨', fmtSignedPct(openMeanVal, 2), signedTone(openMeanVal)));
  }
  metrics.append(
    makePremCell('base', '样本', baseVal === null ? '缺' : Math.round(baseVal) + ' 只', baseVal === null ? 'thm-miss' : '')
  );

  strip.append(head, metrics);
  return strip;
}

/** 渲染维度拆解标题区左右徽标（含跨日基线提示、主口径分母与 1进2 / ≥2板 明细）。 */
export function renderDimsHeadBadges(dl, dr, { today, hist, dims, live }) {
  const lv = live || { isLive: false };
  dl.append(
    el('b', null, '维度拆解 · 250日分位标尺'),
    el('span', 'thm-pill', '各维独立 0–100 · 越高越热 · 缺项不补 0')
  );

  const dimsDate8 = normDate8(dims && (dims.trade_date || dims.asof));
  const todayDate8 = normDate8(today && today.date);
  if (lv.isLive && dimsDate8 && todayDate8 && dimsDate8 < todayDate8) {
    const crossPill = el('span', 'thm-pill is-warn thm-dims-crossday', '历史分位基线 T-1 收盘');
    crossPill.title = '今日情绪为盘中实时（' + fmtDateDash(todayDate8) + '），四维历史分位仍基于最近收盘日 '
      + fmtDateDash(dimsDate8) + '（T-1 收盘）';
    dl.append(crossPill);
  }

  const resealSeries = (hist || []).map((r) => r.reseal_rate);
  const resealPct = pctRank(resealSeries, today && today.reseal_rate);
  dr.append(
    el('span', 'thm-pill', '封板率 ' + fmt(today && today.reseal_rate, 1) + '%'
      + (resealPct === null ? '' : ' (' + (resealPct * 100).toFixed(0) + '%)'))
  );

  const detail = (today && today.promotions_detail && typeof today.promotions_detail === 'object')
    ? today.promotions_detail : null;
  const allZt = detail && detail.all_zt && typeof detail.all_zt === 'object' ? detail.all_zt : null;
  const mainBase = allZt && num(allZt.base) !== null ? num(allZt.base) : num(today && today.promotion_base);
  const mainHit = allZt ? num(allZt.hit) : null;
  const mainRate = allZt && num(allZt.rate) !== null ? num(allZt.rate) : num(today && today.promotion_2b);
  const basePrefix = allZt
    ? '昨日全涨停分母 '
    : ((today && today.promotion_label) ? String(today.promotion_label) + '分母 ' : '昨日2板分母 ');
  const basePill = el('span', 'thm-pill thm-promo-base',
    basePrefix + (mainBase === null ? '缺' : Math.round(mainBase) + ' 只'));
  if (mainBase !== null) {
    const lbl = (today && today.promotion_label) || (allZt ? '涨停连板率' : '2板晋级率');
    basePill.title = lbl
      + (mainRate !== null ? ' ' + fmtPct(mainRate, 1) : '')
      + (mainHit !== null ? '（' + Math.round(mainHit) + '/' + Math.round(mainBase) + '）' : '（分母 ' + Math.round(mainBase) + ' 只）');
  }
  dr.append(basePill);

  if (detail) {
    const addSub = (tierKey, shortLabel, desc) => {
      const item = detail[tierKey];
      if (!item || typeof item !== 'object') return;
      const r = num(item.rate);
      const h = num(item.hit);
      const b = num(item.base);
      const pill = el('span', 'thm-pill thm-promo-sub', shortLabel + ' ' + (r === null ? '缺' : fmtPct(r, 1)));
      pill.setAttribute('data-promo-tier', tierKey);
      if (b !== null) {
        pill.title = desc + '：' + (h === null ? '缺' : Math.round(h)) + '/' + Math.round(b)
          + (r === null ? '' : '（' + fmtPct(r, 1) + '）');
      }
      dr.append(pill);
    };
    addSub('b1_to_2', '1进2', '昨日首板→今日2板');
    addSub('b2plus', '≥2板', '昨日≥2板→今日连板');
  }
}

/** 格式化「上涨家数两处」交叉核对文案：v2.0 区分 emotion(沪深非ST) 与 panic(全A) 口径差异，避免误报查源。 */
export function formatUpCountCheck(emotion, today, panicItems, panicFresh) {
  const emoUp = num(today && today.up_cnt);
  const panUp = panicItems && panicItems.up_ratio ? num(panicItems.up_ratio.count) : null;
  const isV2 = /^v?2(?:\.|$)/i.test(String((emotion && emotion.caliber_version) || ''));
  let suffix = '';
  if (emoUp !== null && panUp !== null) {
    if (emoUp === panUp) {
      suffix = '（一致）';
    } else if (panicFresh) {
      if (isV2 && panUp > 0 && emoUp <= panUp && emoUp / panUp >= 0.7) {
        suffix = '（沪深非ST vs 全A 口径差异正常）';
      } else {
        suffix = isV2 ? '（口径差异偏大，需查源）' : '（不一致，需查源）';
      }
    }
  }
  const emoTxt = emoUp === null ? '缺' : String(Math.round(emoUp));
  const panTxt = panUp === null ? '缺' : String(Math.round(panUp));
  if (isV2) {
    return '上涨家数两处：emotion(沪深非ST) ' + emoTxt + ' / panic(全A) ' + panTxt + suffix;
  }
  return '上涨家数两处：emotion ' + emoTxt + ' / panic ' + panTxt + suffix;
}

/** 统一读取因子 3（炸板率）参与态与钳位分值，避免前端手算越界或无视盘中小样本保护。 */
export function resolveBurstState(today, live) {
  const t = today || {};
  const lv = live || {};
  const factors = Array.isArray(t.factors) ? t.factors : [];
  const f = factors.find((x) => x && x.key === 'burst') || null;
  const calcBr = burstRate(t);
  const rate = calcBr !== null ? calcBr : (f ? num(f.raw) : null);
  const ever = num(t.zt_ever);
  let participated;
  if (f && typeof f.participated === 'boolean') {
    participated = f.participated;
  } else if (lv.isLive && ever !== null && ever < 10) {
    participated = false;
  } else {
    participated = rate !== null;
  }
  let points = null;
  if (participated) {
    if (f && num(f.points) !== null) {
      points = num(f.points);
    } else if (rate !== null) {
      points = Math.max(-20, Math.min(20, 20 - rate * 100));
    }
  }
  return { rate, participated, points };
}

/** 渲染「信号 → 动作」卡片（上提至首屏右侧，与合并概览卡上下配对）。 */
export function renderSignalActionCard({ histN, live, score, panicVal, dtv, ztv, burst, panicItems }) {
  const lv = live || {};
  const pItems = panicItems || {};
  const sigBox = sec('信号 → 动作', '历史胜率：样本不足（' + histN + ' 日）', 'thm-sig-card');
  const sig = el('table', 'thm-sig');
  const sHead = el('thead');
  const sHtr = el('tr');
  ['触发条件', '今日', '该做什么'].forEach((t) => sHtr.append(el('th', null, t)));
  sHead.append(sHtr);
  sig.append(sHead);
  const sBody = el('tbody');
  const amtPct = num(pItems.amount && pItems.amount.percentile);
  const conds = [
    { c: '情绪 <15 且 恐慌 <15', hit: !lv.liveEarly && score !== null && panicVal !== null && score < 15 && panicVal < 15, a: lv.liveEarly ? '早盘观察（09:45后确认）' : '等信号（不出手）' },
    { c: '跌停 > 涨停', hit: dtv !== null && ztv !== null && dtv > ztv, a: '不加仓' },
    { c: '炸板率 >35%', hit: Boolean(burst && burst.participated && burst.rate !== null && burst.rate > 0.35), a: '不追高，等封板率回升' },
    { c: '恐慌 <10 且 量能分位 >60', hit: panicVal !== null && panicVal < 10 && amtPct !== null && amtPct > 60, a: '等反转确认' },
    { c: '情绪 ≥70 且 恐慌 ≥70', hit: score !== null && panicVal !== null && score >= 70 && panicVal >= 70, a: '过热，减仓 / 不接力' },
  ];
  for (const item of conds) {
    const tr = el('tr', item.hit ? 'is-hit' : '');
    tr.append(
      el('td', null, item.c),
      el('td', item.hit ? 'thm-trig' : 'thm-notrig', item.hit ? '触发' : '未触发'),
      el('td', null, item.a)
    );
    tr.title = item.c + ' · 历史胜率 / 次数：样本不足（' + histN + ' 日），不编数字';
    sBody.append(tr);
  }
  sig.append(sBody);
  sigBox.append(sig);
  return sigBox;
}
