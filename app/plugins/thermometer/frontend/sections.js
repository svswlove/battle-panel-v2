// 情绪温度计 · 主渲染视图（Hero 弧形玻璃温度计 + 250日分位标尺 Bento + 60日趋势 + 预警与动作）

import {
  HERO_ZONES, PANIC_WINDOW, PCT_MIN_SAMPLE, BREAK_FALLBACK,
  num, pctRank, decide, bandOf, heroZoneOf, buildGaugeGeometry,
  buildDimRulerModel, buildPrevComparisonModel, fmt, fmtPct, fmtAmt, fmtDelta, fmtSignedPct, md,
  normDate8, resolveLiveState, el, sec, svgEl,
} from './helpers.js';
import {
  renderStampContent, renderZtProgressBanner, renderPremiumStrip, renderDimsHeadBadges,
  formatUpCountCheck, resolveBurstState,
} from './live_panels.js';
import {
  buildHeroCompareBar, buildPrevMiniTrack, buildPrevBreadthSplit, buildPrevRulerTrack,
} from './prev_bars.js';
import { drawChart } from './charts.js';

let gaugeUidSeq = 0;

/** 渲染 Hero 半圆弧玻璃温度计 SVG（全 token 渐变，零裸色）。 */
export function renderHeroGaugeSvg(score) {
  const uid = ++gaugeUidSeq;
  const gradId = 'thm-hero-arc-grad-' + uid;
  const g = buildGaugeGeometry(score);
  const zone = heroZoneOf(score);
  const svg = svgEl('svg', {
    class: 'thm-gauge-svg',
    viewBox: g.viewBox,
    role: 'img',
    'aria-label': '情绪温度计仪表 ' + (score === null ? '缺' : fmt(score, 2)),
  });

  const defs = svgEl('defs', {});
  const grad = svgEl('linearGradient', { id: gradId, x1: '0%', y1: '0%', x2: '100%', y2: '0%' });
  grad.append(
    svgEl('stop', { offset: '0%', style: 'stop-color:var(--temp-cool)' }),
    svgEl('stop', { offset: '26%', style: 'stop-color:var(--temp-mid)' }),
    svgEl('stop', { offset: '50%', style: 'stop-color:var(--temp-warm)' }),
    svgEl('stop', { offset: '72%', style: 'stop-color:var(--temp-hot)' }),
    svgEl('stop', { offset: '100%', style: 'stop-color:var(--temp-very-hot)' })
  );
  defs.append(grad);
  svg.append(defs);

  // 玻璃底座轨道 + 柔和色温底轨
  svg.append(svgEl('path', {
    d: g.trackPath, fill: 'none', stroke: 'var(--card3)',
    'stroke-width': 18, 'stroke-linecap': 'round',
  }));
  svg.append(svgEl('path', {
    d: g.trackPath, fill: 'none', stroke: 'url(#' + gradId + ')',
    'stroke-width': 14, 'stroke-linecap': 'round', opacity: 0.24,
  }));

  // 激活弧段（0 → 当前温度值）
  if (g.clamped !== null && g.filledLen > 0) {
    svg.append(svgEl('path', {
      class: 'thm-gauge-active',
      d: g.trackPath, fill: 'none', stroke: 'url(#' + gradId + ')',
      'stroke-width': 14, 'stroke-linecap': 'round',
      'stroke-dasharray': g.filledLen + ' ' + g.totalLen,
    }));
  }

  // 分档刻度线与数字（0 / 25 / 40 / 55 / 70 / 100）
  for (const tk of g.ticks) {
    svg.append(svgEl('line', {
      x1: tk.x1, y1: tk.y1, x2: tk.x2, y2: tk.y2,
      stroke: 'var(--bg)', 'stroke-width': 1.6, opacity: 0.72,
    }));
    const lbl = svgEl('text', {
      x: tk.lx, y: tk.ly + 3.5, 'text-anchor': 'middle',
      'font-size': 9.5, fill: 'var(--dim)',
    });
    lbl.textContent = String(tk.val);
    svg.append(lbl);
  }

  // 指针与高光圆点
  if (g.point && g.needle && zone) {
    svg.append(svgEl('line', {
      class: 'thm-gauge-needle',
      x1: g.needle.x1, y1: g.needle.y1, x2: g.needle.x2, y2: g.needle.y2,
      stroke: 'var(--fg-strong)', 'stroke-width': 2.5, 'stroke-linecap': 'round',
    }));
    svg.append(svgEl('circle', {
      cx: g.point.x, cy: g.point.y, r: 8.5,
      fill: 'var(' + zone.colorVar + ')', 'fill-opacity': 0.28,
    }));
    svg.append(svgEl('circle', {
      class: 'thm-gauge-orb',
      cx: g.point.x, cy: g.point.y, r: 5,
      fill: 'var(' + zone.colorVar + ')', stroke: 'var(--card)', 'stroke-width': 2,
    }));
  }

  return svg;
}

/** 渲染单个维度拆解 Bento 卡片（内含统一水平 250 日分位标尺）。 */
export function renderDimBentoCard(dim, opts) {
  const m = buildDimRulerModel(dim, opts);
  const card = el('div', 'thm-dim-card card pv-card');
  card.setAttribute('data-dim-key', m.key);

  const top = el('div', 'thm-dim-top');
  const titleBox = el('div', 'thm-dim-title');
  titleBox.append(
    el('b', null, m.label),
    el('span', 'thm-dim-cnt', m.nUsed + '/' + m.nTotal + ' 项'),
    el('span', 'thm-dim-legend', '实条=今日 · 淡条=前日')
  );

  const scoreBox = el('div', 'thm-dim-score-box');
  scoreBox.append(el('span', 'thm-dim-score', m.score === null ? '缺' : m.score.toFixed(1)));
  const bandCls = m.score === null ? 'miss' : m.toneCls;
  scoreBox.append(el('span', 'thm-dim-band ' + bandCls, m.score === null ? '无读数' : m.band));
  top.append(titleBox, scoreBox);
  card.append(top);

  const sbar = el('div', 'thm-dim-summary-bar');
  const sfill = el('div', 'thm-dim-summary-fill');
  const wPct = m.score === null ? 0 : Math.max(0, Math.min(100, m.score));
  sfill.style.width = wPct + '%';
  sfill.style.background = m.score === null ? 'transparent' : 'var(' + m.colorVar + ')';
  sbar.append(sfill);
  card.append(sbar);

  const noteText = m.flowCompare || m.note || '独立 0–100 分位合成';
  const noteEl = el('div', 'thm-dim-note', noteText);
  noteEl.title = m.note ? m.note : noteText;
  card.append(noteEl);

  const list = el('div', 'thm-ruler-list');
  for (const it of m.items) {
    const row = el('div', 'thm-ruler-row' + (it.pct01 === null ? ' is-miss' : ''));
    row.setAttribute('data-item-key', it.key);

    const lbl = el('div', 'thm-ruler-lbl');
    lbl.append(el('span', null, it.label));
    if (it.baseText) lbl.append(el('em', 'thm-ruler-tag', it.baseText));
    if (it.isLowHot) lbl.append(el('em', 'thm-ruler-tag is-inv', '反向'));
    if (it.isTMinus1) lbl.append(el('em', 'thm-ruler-tag is-t1', 'T-1'));
    if (it.isStale) lbl.append(el('em', 'thm-ruler-tag is-stale', '参考'));

    const track = el('div', 'thm-ruler-track' + (it.heatPct === null ? ' is-empty' : ''));
    if (it.heatPct !== null) {
      track.append(el('div', 'thm-ruler-zone-cold'), el('div', 'thm-ruler-zone-hot'));
      [25, 50, 75].forEach((p) => {
        const tk = el('div', 'thm-ruler-tick');
        tk.style.left = p + '%';
        track.append(tk);
      });
      const fill = el('div', 'thm-ruler-fill');
      fill.style.width = Math.max(0, Math.min(100, it.heatPct)) + '%';
      fill.style.background = 'var(' + it.colorVar + ')';
      const dot = el('div', 'thm-ruler-dot');
      dot.style.left = Math.max(0, Math.min(100, it.heatPct)) + '%';
      dot.style.background = 'var(' + it.colorVar + ')';
      track.append(fill, dot);
    }

    const tracks = el('div', 'thm-ruler-tracks');
    tracks.append(track);
    const prevTrack = buildPrevRulerTrack(it);
    if (prevTrack) tracks.append(prevTrack);

    const valBox = el('div', 'thm-ruler-val');
    valBox.append(el('b', null, it.rawText));
    const sub = el('div', 'thm-ruler-sub');
    if (it.pct01 === null) {
      let shortWhy = '缺分位';
      if (/样本不足/.test(it.why)) shortWhy = '样本不足 (<10只)';
      else if (/停披露/.test(it.why)) shortWhy = '官方停披露';
      else if (/未提供/.test(it.why)) shortWhy = '缺 250日分位';
      else if (/陈旧/.test(it.why)) shortWhy = '序列陈旧';
      sub.append(el('span', 'thm-miss', shortWhy));
    } else {
      sub.append(el('span', null, '分位 ' + it.pctText));
      if (it.delta) {
        const dEl = el('span', it.delta.cls, it.delta.text);
        dEl.title = it.delta.tip;
        sub.append(dEl);
      }
    }
    valBox.append(sub);

    row.title = [
      it.fullLabel,
      '原始读数 ' + it.rawText,
      it.pct01 !== null ? '分位 ' + (it.pct01 * 100).toFixed(1) + '%' + (it.baseText ? '（' + it.baseText + '）' : '') : '',
      it.prevRawText ? '前日 ' + it.prevRawText + (it.prevPctText ? '（分位 ' + it.prevPctText + '）' : '') : '',
      it.isLowHot ? '方向：低值偏热（标尺已反向为热度）' : '',
      it.mainNetYi !== null && it.mainNetYi !== undefined ? '净额 ' + fmt(it.mainNetYi, 2) + ' 亿' : '',
      it.rzNetPctAmt !== null && it.rzNetPctAmt !== undefined ? '占成交 ' + fmtSignedPct(it.rzNetPctAmt, 2) : '',
      it.rzBalYi !== null && it.rzBalYi !== undefined ? '融资余额 ' + fmt(it.rzBalYi, 1) + ' 亿' : '',
      it.asof ? '数据日 ' + it.asof : '',
      it.why || '',
    ].filter(Boolean).join(' · ');

    row.append(lbl, tracks, valBox);
    list.append(row);
  }
  card.append(list);
  return card;
}

function buildHeroStage({ today, prev, hist, emotion, panic, pdates, panicFresh, panicStale, panicErr, score, scorePct, panicVal, amt, amtPrev, live, dims }) {
  const lv = live || resolveLiveState(emotion, today);
  const stage = el('div', 'thm-hero-stage');
  const prevCmp = buildPrevComparisonModel({ prev, hist, pdates, amtPrev });

  // ---------------- 左：Hero 弧形玻璃温度计仪表
  const hero = el('div', 'thm-hero card pv-card');
  const heroTop = el('div', 'thm-hero-top');
  heroTop.append(el('span', 'thm-hero-title', '情绪温度计 · 市场温度'));
  const heroSub = el('span', 'thm-hero-sub',
    '口径 v' + String(emotion.caliber_version || '?').replace(/^v/, '')
    + ' · 60日分位 ' + (scorePct === null ? '缺' : (scorePct * 100).toFixed(0) + '%'));
  heroTop.append(heroSub);
  hero.append(heroTop);

  const gaugeWrap = el('div', 'thm-gauge-wrap');
  gaugeWrap.append(renderHeroGaugeSvg(score));
  const zone = heroZoneOf(score);
  const bandInfo = bandOf(score);
  const center = el('div', 'thm-gauge-center');
  const valRow = el('div', 'thm-gauge-val-row');
  valRow.append(el('span', 'thm-gauge-val', fmt(score, 2)), el('span', 'thm-gauge-max', '/ 100'));
  const bandPill = el('div', 'thm-band ' + (zone ? zone.key : 'mid'), zone ? zone.label : '缺');
  center.append(valRow, bandPill);
  gaugeWrap.append(center);
  hero.append(gaugeWrap);

  // 五档色温条（冰点 / 偏冷 / 中性 / 偏热 / 过热）
  const zonesRow = el('div', 'thm-zones');
  for (const z of HERO_ZONES) {
    const chip = el('div', 'thm-zone-chip' + (zone && zone.key === z.key ? ' is-active' : ''));
    const dot = el('span', 'thm-zone-dot');
    dot.style.background = 'var(' + z.colorVar + ')';
    chip.append(dot, el('b', null, z.label), el('span', null, z.min + '–' + z.max));
    zonesRow.append(chip);
  }
  hero.append(zonesRow);

  // 今日 vs 前日双条对比
  const heroCmp = buildHeroCompareBar(score, prevCmp);
  if (heroCmp) hero.append(heroCmp);

  // 因子 1（涨停家数）盘中实时缩放进度透明条
  const ztProgBar = renderZtProgressBanner(today);
  if (ztProgBar) hero.append(ztProgBar);

  // 较昨日变化 + 规则 stage + emotion 口径说明
  const foot = el('div', 'thm-hero-foot');
  const dScore = fmtDelta(score, prev && prev.score, 2);
  const say = el('div', 'thm-say');
  if (score === null) {
    say.append(el('b', null, '缺'), document.createTextNode('：情绪指数不可用'));
  } else {
    const cls = prev && num(score) >= num(prev.score) ? 'thm-up' : 'thm-down';
    say.append(
      document.createTextNode('较昨日 '),
      dScore === null ? el('b', 'thm-miss', '缺') : el('b', cls, dScore),
      document.createTextNode(prev && num(prev.score) !== null ? '（前日 ' + fmt(prev.score, 2) + '）' : ''),
      document.createTextNode(' · '),
      document.createTextNode(zone && zone.nextEdge !== null
        ? '距' + HERO_ZONES[HERO_ZONES.findIndex((x) => x.key === zone.key) + 1].label + '（' + zone.nextEdge + '）差 ' + zone.gapToNext.toFixed(2) + ' 分'
        : '已处最高温区（emotion 亢奋档）')
    );
  }
  const stageBadge = el('span', 'thm-pill', 'stage ' + (today.stage || '缺') + (bandInfo ? ' · ' + bandInfo.label : ''));
  if (today.stage_note) stageBadge.title = String(today.stage_note);
  foot.append(say, stageBadge);
  hero.append(foot);
  stage.append(hero);

  // ---------------- 右：2×2 操作姿态 + 伴随 KPI Bento
  const bento = el('div', 'thm-hero-bento');

  // 1) 操作姿态卡（现在该做什么）
  const dec = decide(score, panicVal, { liveEarly: lv.liveEarly });
  const posture = el('div', 'thm-posture card pv-card');
  const pHead = el('div', 'thm-k-t');
  pHead.append(el('span', null, '操作姿态 · 现在该做什么'), el('span', 'thm-src', '展示规则 · 未回测'));
  const doTop = el('div', 'thm-do-top');
  doTop.append(el('div', 'thm-do-v ' + dec.key, dec.label));
  if (lv.liveEarly && score !== null && score < 25) {
    doTop.append(el('span', 'thm-pill is-warn', '早盘护栏'));
  } else if (score !== null && panicVal !== null) {
    const sameSide = (score < 25 && panicVal < 25) || (score >= 55 && panicVal >= 55);
    doTop.append(el('span', 'thm-pill' + (sameSide ? ' is-accent' : ' is-warn'), sameSide ? '双口径共振' : '双口径分歧'));
  }
  const doWhy = el('div', 'thm-do-why');
  doWhy.append(el('b', null, '依据：'), document.createTextNode(dec.why + '。'));
  if (panicErr) doWhy.append(document.createTextNode('（恐慌广度接口失败，仅用情绪指数）'));
  posture.title = '判定规则：① 早盘初期（09:30–09:45）情绪<25 → 早盘观察（暂不触发冰点硬警报）；② 情绪<25 且 恐慌<25 → 等信号；③ 情绪<25 → 不加仓；④ 恐慌≥70 → 不加仓；⑤ 25≤情绪<55 → 做结构；⑥ 情绪≥55 → 做结构（持股为主）。';
  posture.append(pHead, doTop, doWhy);
  bento.append(posture);

  // 2) 恐慌广度
  const kPanic = el('div', 'thm-k card pv-card');
  const kpHead = el('div', 'thm-k-t');
  kpHead.append(el('span', null, '恐慌广度'), el('span', 'thm-src', '250日 · 同向低=恐慌'));
  const kpVal = el('div', 'thm-k-v');
  kpVal.append(el('b', null, fmt(panicVal, 1)), el('span', null, '/ 100 · ' + (panicFresh ? ((panic && panic.state) || '缺') : '缺')));
  const kpTrack = el('div', 'thm-mini-track');
  const kpFill = el('div', 'thm-mini-fill');
  kpFill.style.width = panicVal === null ? '0%' : Math.max(0, Math.min(100, panicVal)) + '%';
  kpFill.style.background = panicVal === null ? 'transparent' : 'var(' + (heroZoneOf(panicVal) || { colorVar: '--accent' }).colorVar + ')';
  kpTrack.append(kpFill);
  const kpStack = el('div', 'thm-track-stack');
  kpStack.append(kpTrack);
  const kpPrevTrack = buildPrevMiniTrack(
    prevCmp.panicPct,
    prevCmp.panicZone && prevCmp.panicZone.colorVar,
    prevCmp.panic !== null ? '前日恐慌广度 ' + fmt(prevCmp.panic, 1) + ' / 100' : ''
  );
  if (kpPrevTrack) kpStack.append(kpPrevTrack);
  const kpDelta = el('div', 'thm-k-d');
  const panicPrev = prevCmp.panic;
  if (panicErr) {
    kpDelta.textContent = '接口失败：' + String(panicErr.message || panicErr).slice(0, 36);
  } else if (panicStale) {
    kpDelta.append(
      document.createTextNode('回落到库内 '),
      el('b', 'thm-miss', md(panic.trade_date)),
      document.createTextNode('（' + (panic.mode || 'closed') + ' · ' + fmt(num(panic.value), 1) + '），非今日 → '),
      el('b', 'thm-miss', '缺')
    );
  } else if (panicPrev === null) {
    kpDelta.append(document.createTextNode('前日：'), el('b', 'thm-miss', '缺'));
  } else {
    const dd = fmtDelta(panicVal, panicPrev, 1);
    kpDelta.append(document.createTextNode('前日 ' + fmt(panicPrev, 1) + ' · '),
      el('b', panicVal >= panicPrev ? 'thm-up' : 'thm-down', dd));
  }
  kPanic.append(kpHead, kpVal, kpStack, kpDelta);
  bento.append(kPanic);

  // 3) 上涨 / 下跌家数
  const kBreadth = el('div', 'thm-k card pv-card');
  const kbHead = el('div', 'thm-k-t');
  kbHead.append(el('span', null, '上涨 / 下跌家数'), el('span', 'thm-src', lv.isLive ? 'emotion · 实时' : 'emotion'));
  const up = num(today.up_cnt);
  const down = num(today.down_cnt);
  const kbVal = el('div', 'thm-k-v');
  kbVal.append(el('b', null, up === null ? '缺' : String(Math.round(up))),
    el('span', null, '/ ' + (down === null ? '缺' : String(Math.round(down)))));
  const splitBar = el('div', 'thm-breadth-split');
  const totalCnt = (up !== null && down !== null) ? (up + down) : 0;
  const upPct = totalCnt > 0 ? Math.max(0, Math.min(100, (up / totalCnt) * 100)) : 0;
  const downPct = totalCnt > 0 ? (100 - upPct) : 0;
  const barUp = el('div', 'thm-breadth-up');
  barUp.style.width = upPct.toFixed(1) + '%';
  const barDn = el('div', 'thm-breadth-down');
  barDn.style.width = downPct.toFixed(1) + '%';
  splitBar.append(barUp, barDn);
  const kbStack = el('div', 'thm-track-stack');
  kbStack.append(splitBar);
  const prevSplit = buildPrevBreadthSplit(prevCmp.breadth);
  if (prevSplit) kbStack.append(prevSplit);
  const kbDelta = el('div', 'thm-k-d');
  const prevUp = prev ? num(prev.up_cnt) : null;
  const prevDown = prev ? num(prev.down_cnt) : null;
  if (prevUp === null || prevDown === null) {
    kbDelta.textContent = '前日：缺';
  } else {
    const du = up !== null ? Math.round(up - prevUp) : null;
    kbDelta.append(
      document.createTextNode('前日 ' + Math.round(prevUp) + ' / ' + Math.round(prevDown) + ' · 上涨 '),
      el('b', du !== null && du < 0 ? 'thm-down' : 'thm-up', du === null ? '缺' : (du >= 0 ? '+' : '') + du + ' 家')
    );
  }
  kBreadth.append(kbHead, kbVal, kbStack, kbDelta);
  bento.append(kBreadth);

  // 4) 市场成交额
  const kAmt = el('div', 'thm-k card pv-card');
  const kaHead = el('div', 'thm-k-t');
  kaHead.append(el('span', null, '两市成交额'),
    el('span', 'thm-src', panic && panic.volume && panic.volume.kind === 'actual' ? '收盘实际' : (panic && panic.volume && panic.volume.kind ? '盘中预估' : 'panic')));
  const kaVal = el('div', 'thm-k-v');
  kaVal.append(el('b', null, fmtAmt(amt)),
    el('span', null, panicFresh && panic.volume ? ('量能 ' + fmt(panic.volume.ratio, 2) + '×') : ''));
  const volTrack = el('div', 'thm-mini-track');
  const volFill = el('div', 'thm-mini-fill');
  const dimAmt = dims && Array.isArray(dims.dims)
    ? ((dims.dims.find((x) => x.key === 'capital') || {}).items || []).find((x) => x.key === 'amount') : null;
  const volQ = panicFresh
    ? (panic && panic.volume && num(panic.volume.percentile) !== null
      ? num(panic.volume.percentile) : (dimAmt && num(dimAmt.percentile) !== null ? num(dimAmt.percentile) * 100 : null)) : null;
  volFill.style.width = volQ === null ? '0%' : Math.max(0, Math.min(100, volQ)) + '%';
  volFill.style.background = volQ === null ? 'transparent' : 'var(--accent)';
  volTrack.append(volFill);
  const volStack = el('div', 'thm-track-stack');
  volStack.append(volTrack);
  const volPrevTrack = prevCmp.volume ? buildPrevMiniTrack(
    prevCmp.volume.pct,
    '--accent',
    '前日成交额' + (prevCmp.volume.amount !== null ? ' ' + fmtAmt(prevCmp.volume.amount) : '')
      + (prevCmp.volume.ratio !== null ? ' · 量能 ' + fmt(prevCmp.volume.ratio, 2) + '×' : '')
      + ' · 滚动分位 ' + fmt(prevCmp.volume.pct, 1) + '%'
  ) : null;
  if (volPrevTrack) volStack.append(volPrevTrack);
  const kaDelta = el('div', 'thm-k-d');
  if (panicStale) {
    kaDelta.append(document.createTextNode('旧行回落，成交额标 '), el('b', 'thm-miss', '缺'));
  } else if (amt === null || amtPrev === null) {
    kaDelta.textContent = '前日成交额：缺';
  } else {
    const r = amt / amtPrev - 1;
    kaDelta.append(
      document.createTextNode('前日 ' + fmtAmt(amtPrev) + ' · '),
      el('b', r >= 0 ? 'thm-up' : 'thm-down', (r >= 0 ? '+' : '') + (r * 100).toFixed(1) + '%'),
      document.createTextNode(' · 250日分位 ' + (volQ === null ? '缺' : fmt(volQ, 1) + '%'))
    );
  }
  kAmt.append(kaHead, kaVal, volStack, kaDelta);
  bento.append(kAmt);

  stage.append(bento);
  return stage;
}

export function renderThermometer({ root, bar, stamp, hint, d, calm }) {
  const { emotion, panic, meta, today, hist, prev, pdates, panicErr, dims, dimsErr } = d;
  root.textContent = '';
  root.append(bar);

  const breakDate = (meta && meta.break_from) || BREAK_FALLBACK;
  const breakLabel = (meta && meta.break_label) || '此前三项口径 / 此后四项含量能';
  const asof = today.date || (emotion.asof || '');
  const caliber = '口径 v' + String(emotion.caliber_version || '?').replace(/^v/, '') + ' · ' + (emotion.caliber_revised || '');
  const live = resolveLiveState(emotion, today);

  renderStampContent(stamp, { asof, caliber, stage: today.stage, live });

  const score = num(today.score);
  const asofDate = normDate8(today.date || emotion.asof);
  const panicFresh = !!(panic && asofDate && normDate8(panic.trade_date) === asofDate);
  const panicStale = !!(panic && !panicFresh);
  const panicVal = panicFresh ? num(panic.value) : null;
  const amt = panicFresh && panic.volume ? num(panic.volume.amount) : null;
  const amtPrev = panicFresh && panic.volume ? num(panic.volume.prev_day_amount) : null;

  if (hint) {
    hint.textContent = '';
    if (panicStale) hint.append(el('span', 'thm-pill is-warn', '恐慌接口旧行回落 · 已标缺'));
    else if (live.isLive || live.livePhase === 'PREOPEN') hint.textContent = '只读各 owner 接口 · 60s 静默刷新 · 不补值';
    else hint.textContent = '只读各 owner 接口 · 不重算 · 不补值';
  }

  const scoreSeries = hist.map((r) => r.score);
  const scorePct = pctRank(scoreSeries, score);

  // ① Hero 弧形温度计 + 操作姿态 + 伴随 KPI Bento + 昨涨停溢价条带
  root.append(buildHeroStage({
    today, prev, hist, emotion, panic, pdates, panicFresh, panicStale, panicErr, score, scorePct, panicVal, amt, amtPrev, live, dims,
  }));
  root.append(renderPremiumStrip({ emotion, today, live }));

  // ② 维度拆解 Bento 网格（统一水平 250 日分位标尺卡片）
  const histN = hist.length;
  const upSeries = hist.map((r) => r.up_cnt);
  const panicItems = {};
  if (panicFresh) for (const it of ((panic && panic.items) || [])) panicItems[it.key] = it;

  const dimsWrap = el('div', 'thm-dims-wrap');
  const dimsHead = el('div', 'thm-dims-head');
  const dl = el('div', 'thm-dims-head-l');
  const dr = el('div', 'thm-dims-head-r');
  renderDimsHeadBadges(dl, dr, { today, hist, dims, live });
  dimsHead.append(dl, dr);
  dimsWrap.append(dimsHead);

  const dimsBento = el('div', 'thm-dims-bento');
  if (!dims || !dims.dims || !dims.dims.length) {
    const empty = el('div', 'thm-dim-card card pv-card');
    empty.style.gridColumn = '1 / -1';
    empty.append(el('b', null, '四维拆解取不到'),
      el('div', 'thm-dim-note', dimsErr ? String(dimsErr.message || dimsErr).slice(0, 120) : ((dims && dims.reason) || '后端 /dims 无数据')));
    dimsBento.append(empty);
  } else {
    const flowSeries = (dims && dims.flow_series) || [];
    for (const dim of dims.dims) {
      dimsBento.append(renderDimBentoCard(dim, { today, prev, hist, pdates, flowSeries }));
    }
  }
  dimsWrap.append(dimsBento);
  root.append(dimsWrap);

  // ③ 近 60 日趋势 SVG 图
  const chartBox = sec('近 ' + histN + ' 个交易日趋势图', '玻璃面积填充 · 冰点(<25) / 过热(≥70) 参考带 · 悬浮十字详情');
  const legend = el('div', 'thm-legend');
  legend.append(
    (() => { const s = el('span', 'thm-legend-item'); const i = el('i'); i.style.borderTopColor = 'var(--accent)'; s.append(i, el('b', null, '情绪指数')); s.title = '左轴 0–100，越高越热'; return s; })(),
    (() => { const s = el('span', 'thm-legend-item'); const i = el('i'); i.style.borderTopColor = 'var(--warn)'; i.style.borderTopStyle = 'dashed'; s.append(i, el('b', null, '恐慌广度')); s.title = 'panic_score 同向：越高越热、低值=恐慌'; return s; })(),
    (() => { const s = el('span', 'thm-legend-item'); const i = el('span', 'thm-lg-b thm-lg-flow'); s.append(i, el('b', null, '主力占成交')); s.title = '880008 净额/成交额 %'; return s; })(),
    (() => { const s = el('span', 'thm-legend-item'); const i = el('span', 'thm-lg-b'); i.style.background = 'var(--accent)'; i.style.opacity = '0.35'; s.append(i, el('b', null, '上涨家数')); s.title = '右轴 0–' + (upSeries.length ? Math.max.apply(null, upSeries.map((x) => num(x) || 0)) : 0) + ' 家'; return s; })(),
    (() => { const s = el('span', 'thm-legend-item'); const i = el('span', 'thm-lg-band'); i.style.background = 'var(--temp-cool)'; i.style.opacity = '0.32'; s.append(i, document.createTextNode('冰点 <25')); return s; })(),
    (() => { const s = el('span', 'thm-legend-item'); const i = el('span', 'thm-lg-band'); i.style.background = 'var(--temp-very-hot)'; i.style.opacity = '0.32'; s.append(i, document.createTextNode('过热 ≥70')); return s; })()
  );
  chartBox.append(legend);
  const chartHost = el('div', 'thm-chart-box');
  chartBox.append(chartHost);
  root.append(chartBox);

  // ④ 预警诊断 + 信号→动作双栏
  const advisoryRow = el('div', 'thm-advisory-row');
  const alertsSec = sec('预警区', '按今日读数逐条判');
  const alertList = el('div', 'thm-alerts');
  function pushAlert(kind, tag, text) {
    const row = el('div', 'thm-a ' + kind);
    row.append(el('em', null, tag), el('span', null, text));
    alertList.append(row);
  }
  const promoBase = num(today.promotion_base);
  const promoRate = num(today.promotion_2b);
  const promoMin = num(emotion.min_promotion_sample) || 10;
  const zoneNow = heroZoneOf(score);
  if (score !== null && score < 25) {
    if (live.liveEarly) {
      pushAlert('warn', '早盘', '情绪 ' + fmt(score, 2) + ' 暂处冰点区间，但早盘初期（09:30–09:45）样本波动较大，暂不触发冰点硬警报，待 09:45 后确认');
    } else {
      pushAlert('alert', '档位', '情绪 ' + fmt(score, 2) + ' 冰点档：60 日分位 '
        + (scorePct === null ? '缺' : (scorePct * 100).toFixed(0) + '%')
        + '，距偏冷差 ' + (zoneNow && zoneNow.gapToNext !== null ? zoneNow.gapToNext.toFixed(2) : '—') + ' 分');
    }
  }
  const dtv = num(today.dt_total);
  const ztv = num(today.zt_total);
  const burst = resolveBurstState(today, live);
  const burstBad = Boolean(burst.participated && burst.rate !== null && burst.rate > 0.2);
  if ((dtv !== null && ztv !== null && dtv > ztv) || burstBad) {
    const parts = [];
    if (dtv !== null && ztv !== null && dtv > ztv) parts.push('跌停 ' + dtv + ' > 涨停 ' + ztv + '（因子4 −10）');
    if (burstBad) {
      const ptsTxt = burst.points === null ? '0.00' : burst.points.toFixed(2);
      parts.push('炸板率 ' + (burst.rate * 100).toFixed(2) + '%（>20%，因子3 ' + ptsTxt + '）');
    }
    pushAlert('warn', '因子', parts.join('；'));
  }
  if (promoBase !== null && promoBase < promoMin) {
    pushAlert('info', '样本', (today.promotion_label || '晋级率') + ' ' + (promoRate === null ? '缺' : fmtPct(promoRate)) + ' 分母仅 ' + promoBase + ' 只（<' + promoMin + '）→ 不给分');
  }
  pushAlert('alert', '口径', '恐慌 ' + md(breakDate) + ' 起四项（含量能），左段三项值与今日不可直接比，断点处不连线');
  if (meta && meta.store && meta.store.last && prev && meta.store.last < prev.date) {
    const gapDays = hist.filter((r) => r.date > meta.store.last && r.date <= prev.date).length;
    pushAlert('alert', '数据', '恐慌序列库最新 ' + md(meta.store.last) + '，' + gapDays + ' 个交易日未落库 → 昨日恐慌标缺（不补值）');
  }
  if (panicStale) {
    pushAlert('alert', '数据', '/api/panic 现回落到库内 ' + md(panic.trade_date) + ' 旧行（' + (panic.mode || 'closed') + '）→ 恐慌/成交额均标缺，不拿旧行充今日');
  }
  if (meta && !meta.ok) pushAlert('warn', '数据', '口径元信息不可读：断点用常量 ' + breakDate + '，行数标缺');
  pushAlert('info', '核对', formatUpCountCheck(emotion, today, panicItems, panicFresh));
  alertsSec.append(alertList);
  advisoryRow.append(alertsSec);

  const sigBox = sec('信号 → 动作', '历史胜率 / 次数：样本不足（' + histN + ' 日）');
  const sig = el('table', 'thm-sig');
  const sHead = el('thead');
  const sHtr = el('tr');
  ['触发条件', '今日', '该做什么'].forEach((t) => sHtr.append(el('th', null, t)));
  sHead.append(sHtr);
  sig.append(sHead);
  const sBody = el('tbody');
  const conds = [
    { c: '情绪 <15 且 恐慌 <15', hit: !live.liveEarly && score !== null && panicVal !== null && score < 15 && panicVal < 15, a: live.liveEarly ? '早盘观察（09:45后确认）' : '等信号（不出手）' },
    { c: '跌停 > 涨停', hit: dtv !== null && ztv !== null && dtv > ztv, a: '不加仓' },
    { c: '炸板率 >35%', hit: Boolean(burst.participated && burst.rate !== null && burst.rate > 0.35), a: '不追高，等封板率回升' },
    { c: '恐慌 <10 且 量能分位 >60', hit: panicVal !== null && panicVal < 10 && num(panicItems.amount && panicItems.amount.percentile) !== null && num(panicItems.amount.percentile) > 60, a: '等反转确认' },
    { c: '情绪 ≥70 且 恐慌 ≥70', hit: score !== null && panicVal !== null && score >= 70 && panicVal >= 70, a: '过热，减仓 / 不接力' },
  ];
  for (const item of conds) {
    const tr = el('tr');
    tr.append(el('td', null, item.c), el('td', item.hit ? 'thm-trig' : 'thm-notrig', item.hit ? '触发' : '未触发'), el('td', null, item.a));
    tr.title = item.c + ' · 历史胜率 / 次数：样本不足（' + histN + ' 日），不编数字';
    sBody.append(tr);
  }
  sig.append(sBody);
  sigBox.append(sig);
  advisoryRow.append(sigBox);
  root.append(advisoryRow);

  // ⑤ 页脚口径来源（保留 panic_score 口径名，不补值）
  const foot = el('div', 'thm-foot');
  foot.textContent = '只读来源：/api/p/emotion/payload（情绪指数） · /api/panic（恐慌广度 panic_score，低值=恐慌、与情绪同向，250日分位） · '
    + '/api/p/thermometer/meta（断点与 ' + (meta && meta.ok ? meta.store.rows + ' 行' : '缺') + '） · /api/p/thermometer/dims（四维拆解，缺项不补值，最小样本 <' + PCT_MIN_SAMPLE + ' 标缺，分位窗口 ' + PANIC_WINDOW + ' 日目标）。';
  root.append(foot);

  if (calm) calm();
  return drawChart(chartHost, {
    hist, pdates, breakDate, breakLabel,
    flow: (dims && dims.flow_series) || [],
  });
}
