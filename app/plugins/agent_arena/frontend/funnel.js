// app/plugins/agent_arena/frontend/funnel.js · 灵魂①「钻草丛架狙」哨兵清单、战情唤醒包与简化 4 幕侦查直播
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { normalizeHostTier, renderAutoWakeControlRow, renderHostTierSelector, renderWebAiCapabilityCard } from './host_guard.js?v=0.9.2';

const RULE_LABELS = {
  price_above: '突破上沿',
  price_below: '跌破下沿',
  pct_change: '涨跌幅异动',
  volume_spike: '放量异动',
  sector_move: '板块异动',
  schedule_time: '定时脉冲',
  lifeline: '师父锦囊',
};

const WAKE_ID_META = {
  lifeline_block_hint: { head: '🧧 师父锦囊', label: '拦单风控提示' },
  lifeline_clue_drop: { head: '🧧 师父锦囊', label: '观察线索投喂' },
  campaign_exam_assign: { head: '🕰️ 战役待命', label: '历史沙箱开考指令' },
  derby_exam_assign: { head: '🦗 擂台待命', label: '多宠同题开考指令' },
  pulse_0900: { head: '🌅 盘前晨读', label: '盘前晨读备战（09:00 · 免扣AP）' },
  pulse_0925: { head: '⚡ 竞价快决', label: '竞价开奖快决（09:25 · 免扣AP）' },
  pulse_1230: { head: '🍱 午间整理', label: '午间休市整理（12:30 · 免扣AP）' },
  pulse_1440: { head: '🌇 尾盘先手', label: '尾盘先手终审（14:40 · 免扣AP）' },
  pulse_2100_nightly: { head: '🌙 晚间复盘', label: '晚间复盘与次日计划（21:00 · 免扣AP）' },
  pulse_2100_weekly: { head: '🗂️ 周度复盘', label: '周日周度总结与清理（21:00 · 免扣AP）' },
  pulse_2115: { head: '🌙 历史脉冲', label: '晚间复盘（已合并至 21:00 · 免扣AP）' },
  pulse_1505: { head: '⚡ 定时巡检', label: '收盘自省（15:05）' },
};

const TOOL_LABELS = {
  get_stock_brief: '行情K线速览',
  get_market_overview: '大盘环境体检',
  get_sector_leaders: '板块主线扫描',
  get_stock_f10: '基本面体检',
  get_stock_news: '公告快讯排查',
  get_intraday_tape: '盘口分时追踪',
  get_account_state: '持仓核查',
  wait_until_market_time: '卡点等待竞价',
};

const VERDICT_LABELS = {
  BUY: '买入',
  SELL: '卖出',
  PASS: '观望',
  ORDER_PASS: '观望',
  ORDER_SUBMIT: '下单',
};

const RULE_GLYPH = { price_above: '▲', price_below: '▼', pct_change: '±', volume_spike: '量', sector_move: '板', schedule_time: '⏱', lifeline: '🧧' };
const RULE_TONE = { price_above: 'is-up', price_below: 'is-down' };

function klineBtn(code, name, prefix = '') {
  return `<button type="button" class="aa-code-btn" data-aa-kline="${esc(code)}" data-aa-kname="${esc(name || '')}" data-open-kline="${esc(code)}" data-open-name="${esc(name || '')}">${prefix}${esc(fmtStockLabel(name, code))}</button>`;
}

/** 按标的聚合：同一只票的多条记录合成一组，保持首次出现顺序。 */
export function groupByStock(rows, keyOf) {
  const map = new Map();
  for (const r of (Array.isArray(rows) ? rows : [])) {
    if (!r || typeof r !== 'object') continue;
    const k = keyOf(r);
    if (!map.has(k)) map.set(k, { key: k, items: [] });
    map.get(k).items.push(r);
  }
  return [...map.values()];
}

function isPriceRule(r) {
  return Boolean(RULE_TONE[r.type]) && Number.isFinite(Number(r.threshold));
}

function renderRuleGroup(g) {
  const head = g.items[0];
  const name = (g.items.find((r) => r.name) || head).name || '';
  const rules = g.items.slice().sort((a, b) => {
    const pa = isPriceRule(a), pb = isPriceRule(b);
    if (pa !== pb) return pa ? -1 : 1;
    return pa ? Number(b.threshold) - Number(a.threshold) : 0;
  });
  const off = rules.filter((r) => r.enabled === false).length;
  const on = rules.length - off;
  const pxItem = g.items.find((r) => r.live_price != null && Number.isFinite(Number(r.live_price)) && Number(r.live_price) > 0);
  const livePrice = pxItem ? Number(pxItem.live_price) : null;
  const pctItem = g.items.find((r) => r.live_pct_chg != null && Number.isFinite(Number(r.live_pct_chg)));
  const livePct = pctItem ? Number(pctItem.live_pct_chg) : null;
  const liveBadge = livePrice != null
    ? `<span class="aa-live-px aa-mono ${clsSign(livePct, 'aa-up', 'aa-down')}"><strong>${fmtNum(livePrice)}</strong>${livePct != null ? `<span>${pct(livePct)}</span>` : ''}</span>`
    : '';

  const priceMeta = new Map();
  let nearestRule = null;
  let nearestAbs = Infinity;
  if (livePrice != null) {
    for (const r of rules) {
      if (!isPriceRule(r)) continue;
      const thr = Number(r.threshold);
      const diffPct = ((thr - livePrice) / livePrice) * 100;
      const hit = (r.type === 'price_above' && livePrice >= thr) || (r.type === 'price_below' && livePrice <= thr);
      priceMeta.set(r, { diffPct, hit });
      if (r.enabled !== false && !hit && Math.abs(diffPct) < nearestAbs) {
        nearestAbs = Math.abs(diffPct);
        nearestRule = r;
      }
    }
  }

  const priceCount = rules.filter((r) => isPriceRule(r)).length;
  const nowMarker = livePrice != null && priceCount > 0
    ? `<div class="aa-ladder-now"><span class="aa-ladder-now-line"></span><span class="aa-ladder-now-tag aa-mono">现价 ${fmtNum(livePrice)}</span><span class="aa-ladder-now-line"></span></div>`
    : '';
  let nowInserted = false;

  const target = head.ts_code
    ? klineBtn(head.ts_code, name)
    : `<strong class="aa-mono">${esc(head.sector_code || (head.type === 'schedule_time' ? '定时脉冲' : '大盘'))}</strong>`;
  const rowParts = [];
  for (const r of rules) {
    const isPx = isPriceRule(r);
    if (nowMarker && !nowInserted && (!isPx || Number(r.threshold) <= livePrice)) {
      rowParts.push(nowMarker);
      nowInserted = true;
    }
    const meta = priceMeta.get(r);
    const isDisabled = r.enabled === false;
    const isHit = !isDisabled && Boolean(meta?.hit);
    const isNear = !isDisabled && !isHit && r === nearestRule;
    const tone = isDisabled ? 'is-off' : (RULE_TONE[r.type] || '');
    const stateCls = isHit ? ' is-triggered' : (isNear ? ' is-nearest' : '');
    const px = r.threshold != null ? fmtNum(r.threshold) : (r.at || '—');
    let endHtml = '';
    if (isDisabled && on) {
      endHtml = '<span class="aa-badge is-paused">停用</span>';
    } else if (isHit) {
      endHtml = '<span class="aa-near-tag is-hit">已触及</span>';
    } else if (isNear) {
      const closeCls = Math.abs(meta.diffPct) <= 1.5 ? ' is-close' : '';
      const nearLbl = Math.abs(meta.diffPct) <= 1.5 ? '临近' : '最近';
      endHtml = `<span class="aa-near-tag${closeCls}">${nearLbl} ${pct(meta.diffPct, 1)}</span>`;
    } else if (!isDisabled && meta) {
      endHtml = `<span class="aa-ladder-dist aa-mono">${pct(meta.diffPct, 1)}</span>`;
    }
    rowParts.push(`
      <div class="aa-ladder-row ${tone}${stateCls}">
        <span class="aa-ladder-dir" aria-hidden="true">${RULE_GLYPH[r.type] || '•'}</span>
        <span class="aa-ladder-px aa-mono">${esc(px)}</span>
        <span class="aa-ladder-lbl">${esc(RULE_LABELS[r.type] || r.type || '')}</span>
        <span class="aa-ladder-note" title="${esc(r.note || '')}">${esc(r.note || '')}</span>
        <span class="aa-ladder-end">${endHtml}</span>
      </div>
    `);
  }
  if (nowMarker && !nowInserted) rowParts.push(nowMarker);
  return `
    <div class="aa-sg">
      <div class="aa-sg-hd">
        <div class="aa-form-row">${target}${liveBadge}<span class="aa-sub">${rules.length} 条盯盘线</span></div>
        <span class="aa-badge ${on ? 'is-online' : 'is-paused'}">${on ? `蹲守中 ${on}` : '全部停用'}${on && off ? ` · 停用 ${off}` : ''}</span>
      </div>
      <div class="aa-ladder">${rowParts.join('')}</div>
    </div>
  `;
}

export function fmtStockLabel(name, code) {
  const c = String(code || '').trim();
  const n = String(name || '').trim();
  if (!n || n.toUpperCase() === c.toUpperCase()) return c;
  return c ? `${n} ${c}` : n;
}

function formatWakeMeta(w) {
  const rid = String(w?.rule_id || '').trim();
  const rtype = String(w?.rule_type || '').trim();
  if (WAKE_ID_META[rid]) return WAKE_ID_META[rid];
  if (rtype === 'lifeline' || rid.startsWith('lifeline_')) {
    return { head: '🧧 师父锦囊', label: '师父干预提示' };
  }
  const base = RULE_LABELS[rtype] || '盘中异动提醒';
  const target = String(w?.name || w?.ts_code || '').trim();
  return { head: '⚡ 哨兵命中', label: target ? `${base} · ${target}` : base };
}

export function renderSniperCard(state, opts = {}) {
  const hostTier = normalizeHostTier(opts.hostTier || 'full_local');
  const rules = Array.isArray(state?.wake_rules) ? state.wake_rules : [];
  const funnel = state?.funnel || { stage1_wake: [], stage2_scans: [], stage3_rejects: [], stage4_verdict: [] };
  const sn = state?.sentinel || {};
  const snCls = sn.tone === 'online' ? 'is-online' : (sn.tone === 'warn' ? 'is-pending' : (sn.tone === 'sleeping' ? 'is-sleeping' : (sn.tone === 'paused' ? 'is-paused' : '')));
  const snAge = sn.age_sec != null ? `${sn.age_sec}s前巡检` : '等待巡检心跳';
  const hostGuardHtml = hostTier === 'web_ai'
    ? renderWebAiCapabilityCard({ compact: true })
    : (hostTier === 'local_manual' ? renderAutoWakeControlRow(hostTier, { idPrefix: 'aa-sentinel', seat: state?.seat }) : '');
  const sentinelBarHtml = `
    <div class="aa-sentinel-bar">
      <div class="aa-form-row">
        <span class="aa-badge ${snCls}">🛰️ ${esc(sn.state_label || '内置哨兵在线')}</span>
        <span class="aa-sub">${esc(snAge)} · 今日触发 ${esc(sn.hits_today || 0)} 次</span>
      </div>
      <span class="aa-sub">${esc(sn.wake_channel_label || '⏳ 报到后自动锁定看盘会话')}</span>
    </div>
    ${renderHostTierSelector(hostTier, { compact: true })}
    ${hostGuardHtml}
  `;

  const rulesHtml = rules.length
    ? groupByStock(rules, (r) => r.ts_code || r.sector_code || (r.type === 'schedule_time' ? '__time' : '__mkt')).map(renderRuleGroup).join('')
    : '<div class="aa-sub">暂无自设盘中哨兵（宠物设好盯盘条件后会自动显示在这里，命中时才低耗唤醒）。</div>';

  const cnt = (n) => (n > 1 ? `<span class="aa-cnt-badge">×${n}</span>` : '');

  const s1 = (funnel.stage1_wake || []).slice(0, 4).map((x) => {
    const meta = formatWakeMeta(x);
    return `
    <div class="aa-stage-item">
      <div class="aa-form-row"><strong>${esc(meta.label)}</strong><span class="aa-sub aa-mono">${esc((x.ts || '').slice(11, 19))}</span></div>
      <div class="aa-clamp2" title="${esc(x.summary || '')}">${esc(x.summary || '')}</div>
    </div>
  `;
  }).join('') || '<div class="aa-sub">静默蹲守，尚未破壁。</div>';

  const s2 = groupByStock(funnel.stage2_scans, (x) => x.ts_code || '').slice(0, 6).map((g) => {
    const x = g.items[0];
    const tools = [...new Set(g.items.map((i) => TOOL_LABELS[i.tool] || '数据查验'))];
    return `
    <div class="aa-stage-item">
      <div class="aa-form-row">${klineBtn(x.ts_code, x.name, '🎯 ')}${cnt(g.items.length)}</div>
      <div class="aa-pills">${tools.map((t) => `<span class="aa-tool-chip">${esc(t)}</span>`).join('')}</div>
    </div>
  `;
  }).join('') || '<div class="aa-sub">暂无查票足迹。</div>';

  const s3 = groupByStock(funnel.stage3_rejects, (x) => x.ts_code || '').slice(0, 5).map((g) => {
    const x = g.items[0];
    return `
    <div class="aa-stage-item">
      <div class="aa-form-row">
        ${klineBtn(x.ts_code, x.name, '❌ ')}${cnt(g.items.length)}
        <span class="aa-sub">败于 ${esc(fmtStockLabel(x.chosen_name, x.chosen_ts_code) || '空仓观望')}</span>
      </div>
      <div class="aa-sub aa-clamp2" title="${esc(x.reason || '')}">${esc(x.reason || '')}</div>
    </div>
  `;
  }).join('') || '<div class="aa-sub">暂无淘汰盖章。</div>';

  const s4 = groupByStock(funnel.stage4_verdict, (x) => x.ts_code || '__flat').slice(0, 5).map((g) => {
    const x = g.items[0];
    const tally = new Map();
    for (const v of g.items) {
      const t = VERDICT_LABELS[v.side] || VERDICT_LABELS[v.event_type] || '观望';
      tally.set(t, (tally.get(t) || 0) + 1);
    }
    const badges = [...tally.entries()].map(([t, n]) => {
      const cls = t === '买入' ? 'is-up' : (t === '卖出' ? 'is-down' : '');
      return `<span class="aa-badge ${cls}">${esc(t)}${n > 1 ? ` ${n}` : ''}</span>`;
    }).join('');
    const hall = g.items.some((v) => v.hallucinated) ? '<span class="aa-badge is-paused">⚠ 论据存疑</span>' : '';
    return `
      <div class="aa-stage-item">
        <div class="aa-form-row">
          ${x.ts_code ? klineBtn(x.ts_code, x.name) : '<strong>空仓观望</strong>'}
          ${badges}
          ${x.stop_loss_1r ? `<span class="aa-sub aa-num">止损位 ${fmtNum(x.stop_loss_1r)}</span>` : ''}
          ${hall}
        </div>
        <div class="aa-sub aa-clamp2" title="${esc(x.thesis || '')}">最新：${esc(x.thesis || '')}</div>
      </div>
    `;
  }).join('') || '<div class="aa-sub">暂无下单或观望记录。</div>';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🛰️ 盘中哨兵与侦查动态</h3>
        <span class="aa-sub">自设盯盘 ${rules.length} 条 · 五段脉冲后台续聊</span>
      </div>
      ${sentinelBarHtml}
      <div class="aa-list">${rulesHtml}</div>
      <div class="aa-funnel">
        <div class="aa-stage"><div class="aa-stage-hd"><span>① 哨兵破壁</span><span class="aa-sub">${(funnel.stage1_wake || []).length}</span></div>${s1}</div>
        <div class="aa-stage"><div class="aa-stage-hd"><span>② 狙击镜查票（点开K线）</span><span class="aa-sub">${(funnel.stage2_scans || []).length}</span></div>${s2}</div>
        <div class="aa-stage"><div class="aa-stage-hd"><span>③ 淘汰盖章</span><span class="aa-sub">${(funnel.stage3_rejects || []).length}</span></div>${s3}</div>
        <div class="aa-stage"><div class="aa-stage-hd"><span>④ 下单 / 观望翻牌</span><span class="aa-sub">${(funnel.stage4_verdict || []).length}</span></div>${s4}</div>
      </div>
    </section>
  `;
}
