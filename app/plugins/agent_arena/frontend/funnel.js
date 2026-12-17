// app/plugins/agent_arena/frontend/funnel.js · 灵魂①「钻草丛架狙」哨兵清单、战情唤醒包与简化 4 幕侦查直播
import { esc, fmtNum } from '/web/shared/format.js';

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
  pulse_0925: { head: '⚡ 定时巡检', label: '早盘竞价定策（09:25）' },
  pulse_1440: { head: '⚡ 定时巡检', label: '尾盘终审（14:40）' },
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
};

const VERDICT_LABELS = {
  BUY: '买入',
  SELL: '卖出',
  PASS: '观望',
  ORDER_PASS: '观望',
  ORDER_SUBMIT: '下单',
};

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

export function renderSniperCard(state) {
  const rules = Array.isArray(state?.wake_rules) ? state.wake_rules : [];
  const inbox = Array.isArray(state?.wake_inbox) ? state.wake_inbox : [];
  const funnel = state?.funnel || { stage1_wake: [], stage2_scans: [], stage3_rejects: [], stage4_verdict: [] };
  const unreadItems = inbox.filter((w) => !w.read);
  const sn = state?.sentinel || {};
  const stMeta = state?.style_meta || {};
  const snCls = sn.tone === 'online' ? 'is-online' : (sn.tone === 'warn' ? 'is-pending' : (sn.tone === 'sleeping' ? 'is-sleeping' : (sn.tone === 'paused' ? 'is-paused' : '')));
  const snAge = sn.age_sec != null ? `${sn.age_sec}s前心跳` : '尚未收到心跳';
  const sentinelBarHtml = `
    <div class="aa-sentinel-bar">
      <div class="aa-form-row">
        <span class="aa-badge ${snCls}">🛰️ ${esc(sn.state_label || '尚未启动外置哨兵')}</span>
        <span class="aa-sub aa-mono">${esc(snAge)}</span>
        <span class="aa-sub aa-num">今日命中 <strong>${esc(sn.hits_today || 0)}</strong> 次 · T+1静音 <strong>${esc(sn.t1_muted_today || 0)}</strong> 次</span>
      </div>
      <span class="aa-sub">${esc(stMeta.blocked_wake_text || '全部 6 类哨兵自由编排')} · 默认冷却 ${esc(stMeta.default_cooldown_min || 10)} 分（可自定义）</span>
    </div>
  `;

  const wakeAlertHtml = unreadItems.length
    ? unreadItems.map((w) => {
        const meta = formatWakeMeta(w);
        return `
        <div class="aa-row is-hit">
          <div style="min-width:0;flex:1 1 220px">
            <div><strong>${esc(meta.head)}</strong> · <span>${esc(meta.label)}</span></div>
            <div class="aa-sub">${esc(w.summary || '')}</div>
          </div>
          <div class="aa-form-row">
            <button type="button" class="aa-btn warn mini" data-aa-copy-wake="${esc(w.id)}">📋 复制战情唤醒包</button>
            <button type="button" class="aa-btn mini" data-aa-ack-wake="${esc(w.id)}">✓ 已读</button>
          </div>
        </div>
      `;
      }).join('')
    : '';

  const rulesHtml = rules.length
    ? rules.map((r) => {
        const lbl = RULE_LABELS[r.type] || r.type;
        const target = r.ts_code || r.sector_code || r.at || '大盘';
        const thr = r.threshold != null ? ` · 阈值 ${r.threshold}` : (r.at && r.at !== target ? ` · ${r.at}` : '');
        return `
          <div class="aa-row">
            <div class="aa-form-row">
              <span class="aa-badge">${esc(lbl)}</span>
              ${r.ts_code
                ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(r.ts_code)}" data-open-kline="${esc(r.ts_code)}">${esc(r.ts_code)}</button>`
                : `<strong class="aa-mono">${esc(target)}</strong>`}
              <span class="aa-sub aa-mono">${esc(thr)}</span>
            </div>
            <span class="aa-badge ${r.enabled === false ? 'is-paused' : 'is-online'}">${r.enabled === false ? '停用' : '蹲守中'}</span>
            ${r.note ? `<div class="aa-bubble" style="flex-basis:100%">💭 执念：${esc(r.note)}</div>` : ''}
          </div>
        `;
      }).join('')
    : '<div class="aa-sub">暂无自设盘中哨兵（宠物设好盯盘条件后会自动显示在这里，命中时才低耗唤醒）。</div>';

  const s1 = (funnel.stage1_wake || []).slice(0, 4).map((x) => {
    const meta = formatWakeMeta(x);
    return `
    <div class="aa-stage-item">
      <div class="aa-form-row"><strong>${esc(meta.label)}</strong><span class="aa-sub aa-mono">${esc((x.ts || '').slice(11, 19))}</span></div>
      <div>${esc(x.summary || '')}</div>
    </div>
  `;
  }).join('') || '<div class="aa-sub">静默蹲守，尚未破壁。</div>';

  const s2 = (funnel.stage2_scans || []).slice(0, 6).map((x) => `
    <div class="aa-stage-item">
      <div class="aa-form-row">
        <button type="button" class="aa-code-btn" data-aa-kline="${esc(x.ts_code)}" data-aa-kname="${esc(x.name)}" data-open-kline="${esc(x.ts_code)}" data-open-name="${esc(x.name)}">🎯 ${esc(x.name)} ${esc(x.ts_code)}</button>
        <span class="aa-sub">${esc(TOOL_LABELS[x.tool] || '数据查验')}</span>
      </div>
    </div>
  `).join('') || '<div class="aa-sub">暂无查票足迹。</div>';

  const s3 = (funnel.stage3_rejects || []).slice(0, 5).map((x) => `
    <div class="aa-stage-item">
      <div class="aa-form-row">
        <button type="button" class="aa-code-btn" data-aa-kline="${esc(x.ts_code)}" data-aa-kname="${esc(x.name)}" data-open-kline="${esc(x.ts_code)}" data-open-name="${esc(x.name)}">❌ ${esc(x.name)} ${esc(x.ts_code)}</button>
        <span class="aa-sub">败于 ${esc(x.chosen_ts_code || '空仓观望')}</span>
      </div>
      <div class="aa-sub">${esc(x.reason || '')}</div>
    </div>
  `).join('') || '<div class="aa-sub">暂无淘汰盖章。</div>';

  const s4 = (funnel.stage4_verdict || []).slice(0, 5).map((x) => {
    const isBuy = x.side === 'BUY';
    const tagCls = isBuy ? 'is-up' : (x.side === 'SELL' ? 'is-down' : '');
    const hall = x.hallucinated ? '<span class="aa-badge is-paused">⚠ 论据存疑</span>' : '';
    const actText = VERDICT_LABELS[x.side] || VERDICT_LABELS[x.event_type] || '观望';
    return `
      <div class="aa-stage-item">
        <div class="aa-form-row">
          <span class="aa-badge ${tagCls}">${esc(actText)}</span>
          ${x.ts_code
            ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(x.ts_code)}" data-aa-kname="${esc(x.name)}" data-open-kline="${esc(x.ts_code)}" data-open-name="${esc(x.name)}">${esc(x.name)} ${esc(x.ts_code)}</button>`
            : '<strong>空仓观望</strong>'}
          ${x.stop_loss_1r ? `<span class="aa-sub aa-num">止损位 ${fmtNum(x.stop_loss_1r)}</span>` : ''}
          ${hall}
        </div>
        <div class="aa-sub">${esc((x.thesis || '').slice(0, 90))}</div>
      </div>
    `;
  }).join('') || '<div class="aa-sub">暂无下单或观望记录。</div>';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🌿 灵魂① · 钻草丛架狙与 4 幕侦查直播</h3>
        <span class="aa-sub">哨兵 ${rules.length} 条 · 未读唤醒 ${unreadItems.length} 条</span>
      </div>
      ${sentinelBarHtml}
      ${wakeAlertHtml ? `<div class="aa-list">${wakeAlertHtml}</div>` : ''}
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
