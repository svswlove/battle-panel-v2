// app/plugins/agent_arena/frontend/homework.js · 灵魂②「红笔改作业 + 轻投喂」与淘汰股 Pick Alpha 对照
import { esc, pct, clsSign } from '../../../web/shared/format.js';

export const WOODFISH_ICON_SVG = '<svg class="aa-wf-ico" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.5 14.5c0-4.6 3.5-8 8.3-8 4.4 0 7.7 3 7.7 7.1 0 3.4-2.8 5.9-7.4 5.9H9.5c-2.9 0-5-2-5-5z" fill="currentColor" fill-opacity="0.16"/><path d="M13.5 13.8h6.7"/><circle cx="13.0" cy="13.8" r="1.1" fill="currentColor" stroke="none"/><path d="M4.0 4.6l5.2 2.4"/><circle cx="9.6" cy="7.2" r="1.45" fill="currentColor" stroke="none"/></svg>';

const ACTION_LABELS = { BUY: '买入', SELL: '卖出', PASS: '观望' };

function aggregateCoaching(rows) {
  const out = [];
  const byKey = new Map();
  for (const c of (Array.isArray(rows) ? rows : [])) {
    if (!c || typeof c !== 'object') continue;
    const stamp = String(c.stamp || c.kind || 'note');
    const note = String(c.note || '').trim();
    const key = `${stamp}::${note}`;
    const cnt = Math.max(1, Number(c.count || 1) || 1);
    const hit = byKey.get(key);
    if (hit) {
      hit.count += cnt;
      if (String(c.ts || '') > hit.ts) hit.ts = String(c.ts || '');
    } else {
      const item = { stamp, kind: String(c.kind || ''), note, ts: String(c.ts || ''), count: cnt };
      byKey.set(key, item);
      out.push(item);
    }
  }
  return out;
}

export function renderGemsChips(gems) {
  const arr = Array.isArray(gems) ? gems : [];
  return arr.length
    ? arr.map((g) => `<span class="aa-gem-chip">🐟 ${esc(g)}</span>`).join('')
    : '<span class="aa-sub">暂无绝学</span>';
}

export function renderMistakesChips(mistakes) {
  const arr = Array.isArray(mistakes) ? mistakes : [];
  return arr.length
    ? arr.map((m) => `<span class="aa-mis-chip">${WOODFISH_ICON_SVG} ${esc(m)}</span>`).join('')
    : '<span class="aa-sub">暂无错题</span>';
}

export function renderCoachLogSection(coachingRaw, showCoachLog) {
  const coachingAgg = aggregateCoaching(coachingRaw);
  if (!coachingAgg.length) return '';
  const open = Boolean(showCoachLog);
  const recentCoachHtml = open
    ? coachingAgg.slice(0, 8).map((c) => {
        const icon = c.stamp === 'fish_gem' ? '🐟' : (c.stamp === 'woodfish_mistake' ? WOODFISH_ICON_SVG : (c.kind === 'lifeline' ? '🧧' : '📮'));
        const cntCls = c.stamp === 'fish_gem' ? 'is-gem' : (c.stamp === 'woodfish_mistake' ? 'is-mistake' : '');
        const cntBadge = c.count > 1 ? `<span class="aa-cnt-badge ${cntCls}">×${c.count}</span>` : '';
        return `
          <div class="aa-row">
            <div class="aa-form-row" style="min-width:0;flex:1 1 200px">
              <span>${icon} ${esc(c.note)}</span>
              ${cntBadge}
            </div>
            <span class="aa-sub aa-mono">${esc((c.ts || '').slice(5, 16))}</span>
          </div>
        `;
      }).join('')
    : '';
  return `
    <div class="aa-card-hd">
      <button type="button" class="aa-fold-btn" data-aa-act="toggle-coach-log" aria-expanded="${open ? 'true' : 'false'}">
        ${open ? '▾ 收起最近批改与投喂' : `▸ 最近批改与投喂（${coachingAgg.length} 条，点击展开）`}
      </button>
    </div>
    ${open ? `<div class="aa-list">${recentCoachHtml}</div>` : ''}
  `;
}

export function renderHomeworkCard(state, hw, opts = {}) {
  const seat = state?.seat;
  if (!seat) {
    return `
      <section class="aa-card">
        <div class="aa-card-hd"><h3 class="aa-card-t">📝 复盘投喂与批改</h3></div>
        <div class="aa-empty">招募并接入外部 AI 宠物后，这里会展示每笔「实买股 vs 淘汰备选股」的选股胜率对照，支持赏小鱼干存绝学与敲木鱼记错题。</div>
      </section>
    `;
  }

  const items = Array.isArray(hw?.items) ? hw.items : [];
  const summary = hw?.summary || state?.homework_summary || {};
  const gems = Array.isArray(hw?.top_gems) ? hw.top_gems : (state?.soul_capsule?.top_gems || []);
  const mistakes = Array.isArray(hw?.top_mistakes) ? hw.top_mistakes : (state?.soul_capsule?.top_mistakes || []);
  const coachingRaw = Array.isArray(hw?.coaching) ? hw.coaching : [];
  const showCoachLog = Boolean(opts.showCoachLog);
  const fishTotal = Number(hw?.fish_count ?? state?.soul_capsule?.fish_count ?? 0) + Number(opts.fishDelta || 0);
  const woodfishTotal = Number(hw?.woodfish_count ?? state?.soul_capsule?.woodfish_count ?? 0) + Number(opts.woodfishDelta || 0);
  const avgCls = clsSign(summary.avg_pick_alpha_pct, 'aa-up', 'aa-down');

  const itemsHtml = items.length
    ? items.slice(0, 8).map((it) => {
        const cCls = clsSign(it.chosen_ret_pct, 'aa-up', 'aa-down');
        const rejRows = (it.rejected || []).map((r) => {
          const rCls = clsSign(r.ret_pct, 'aa-up', 'aa-down');
          const aCls = clsSign(r.pick_alpha_pct, 'aa-up', 'aa-down');
          return `
            <tr>
              <td><button type="button" class="aa-code-btn" data-aa-kline="${esc(r.ts_code)}" data-aa-kname="${esc(r.name)}" data-open-kline="${esc(r.ts_code)}" data-open-name="${esc(r.name)}">${esc(r.name)} ${esc(r.ts_code)}</button></td>
              <td>${esc(r.reason)}</td>
              <td class="num ${rCls}">${pct(r.ret_pct)}</td>
              <td class="num ${aCls}"><strong>${pct(r.pick_alpha_pct)}</strong></td>
            </tr>
          `;
        }).join('');
        const defaultGem = `${it.action === 'BUY' ? '买入' : '观望'} ${it.chosen_name}：${(it.thesis || '').slice(0, 36)}`;
        const defaultMis = `复盘 ${it.chosen_name}：${(it.thesis || '').slice(0, 36)}`;
        const actLabel = ACTION_LABELS[it.action] || it.action;
        return `
          <div class="aa-hw-card">
            <div class="aa-hw-top">
              <div class="aa-form-row">
                <span class="aa-badge ${it.action === 'BUY' ? 'is-up' : ''}">${esc(actLabel)}</span>
                ${it.chosen_ts_code
                  ? `<button type="button" class="aa-code-btn" data-aa-kline="${esc(it.chosen_ts_code)}" data-aa-kname="${esc(it.chosen_name)}" data-open-kline="${esc(it.chosen_ts_code)}" data-open-name="${esc(it.chosen_name)}">${esc(it.chosen_name)} ${esc(it.chosen_ts_code)}</button>`
                  : '<strong>空仓观望</strong>'}
                <span class="aa-num ${cCls}"><strong>${pct(it.chosen_ret_pct)}</strong></span>
                <span class="aa-sub aa-mono">${esc(it.trade_date)}</span>
                ${it.hallucinated ? '<span class="aa-badge is-paused">⚠ 论据幻觉</span>' : ''}
              </div>
              <div class="aa-form-row">
                <button type="button" class="aa-btn up mini" data-aa-stamp="gem" data-aa-code="${esc(it.chosen_ts_code || '')}" data-aa-ref="${esc(it.ts || '')}" data-aa-text="${esc(defaultGem)}" title="支持连点赏小鱼干">🐟 赏小鱼干</button>
                <button type="button" class="aa-btn warn mini" data-aa-stamp="mistake" data-aa-code="${esc(it.chosen_ts_code || '')}" data-aa-ref="${esc(it.ts || '')}" data-aa-text="${esc(defaultMis)}" title="支持连点敲木鱼">${WOODFISH_ICON_SVG} 敲木鱼</button>
              </div>
            </div>
            <div class="aa-sub">逻辑：${esc(it.thesis || '—')}</div>
            ${rejRows ? `
              <table class="aa-hw-tbl">
                <thead><tr><th>淘汰备选股</th><th>当时淘汰理由</th><th class="num">后续涨跌</th><th class="num">选股超额</th></tr></thead>
                <tbody>${rejRows}</tbody>
              </table>
            ` : ''}
          </div>
        `;
      }).join('')
    : '<div class="aa-empty">尚无交易或观望作业记录。宠物下单或记录空仓观望后，会自动生成「实买股 vs 淘汰股」对照表。</div>';

  return `
    <section class="aa-card">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">📝 复盘投喂与批改</h3>
        <div class="aa-form-row">
          <span class="aa-cnt-badge is-gem" title="累计小鱼干">🐟 <span data-aa-fish-total>${fishTotal}</span></span>
          <span class="aa-cnt-badge is-mistake" title="累计敲木鱼">${WOODFISH_ICON_SVG}<span data-aa-woodfish-total>${woodfishTotal}</span></span>
          <span class="aa-sub" title="实买股相对同期淘汰股的平均超额收益（Pick Alpha）">选股超额：</span>
          <strong class="aa-num ${avgCls}">${summary.avg_pick_alpha_pct != null ? pct(summary.avg_pick_alpha_pct) : '—'}</strong>
          <span class="aa-sub">（${summary.win_vs_rejected_count || 0}/${summary.compared_pairs || 0}）</span>
        </div>
      </div>
      <form class="aa-form-row" data-aa-feed-form>
        <input class="aa-input" name="text" placeholder="投喂一句短复盘给宠物吸收（下次唤醒时自动学习）…" required>
        <button type="submit" class="aa-btn primary">📮 轻投喂</button>
      </form>
      <div class="aa-list">${itemsHtml}</div>
      <div class="aa-card-hd"><span class="aa-sub"><strong>🐟 小鱼干绝学（Top 5）</strong></span></div>
      <div class="aa-pills" data-aa-gems>${renderGemsChips(gems)}</div>
      <div class="aa-card-hd"><span class="aa-sub"><strong>${WOODFISH_ICON_SVG} 敲木鱼错题（Top 5）</strong></span></div>
      <div class="aa-pills" data-aa-mistakes>${renderMistakesChips(mistakes)}</div>
      <div data-aa-coach-log>${renderCoachLogSection(coachingRaw, showCoachLog)}</div>
    </section>
  `;
}

export function patchHomeworkTailDom(view, homework, state, showCoachLog, fishDelta = 0, woodfishDelta = 0) {
  if (!view) return;
  const hw = homework || {};
  const cap = state?.soul_capsule || {};
  const fEl = view.querySelector('[data-aa-fish-total]');
  if (fEl) fEl.textContent = String(Number(hw.fish_count ?? cap.fish_count ?? 0) + Number(fishDelta || 0));
  const wEl = view.querySelector('[data-aa-woodfish-total]');
  if (wEl) wEl.textContent = String(Number(hw.woodfish_count ?? cap.woodfish_count ?? 0) + Number(woodfishDelta || 0));
  const gEl = view.querySelector('[data-aa-gems]');
  if (gEl) gEl.innerHTML = renderGemsChips(Array.isArray(hw.top_gems) ? hw.top_gems : (cap.top_gems || []));
  const mEl = view.querySelector('[data-aa-mistakes]');
  if (mEl) mEl.innerHTML = renderMistakesChips(Array.isArray(hw.top_mistakes) ? hw.top_mistakes : (cap.top_mistakes || []));
  const cEl = view.querySelector('[data-aa-coach-log]');
  if (cEl) cEl.innerHTML = renderCoachLogSection(Array.isArray(hw.coaching) ? hw.coaching : [], showCoachLog);
}
