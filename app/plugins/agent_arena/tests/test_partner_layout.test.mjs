import test from 'node:test';
import assert from 'node:assert/strict';

import { renderSniperCard } from '../frontend/funnel.js';
import { extractPlanSnippet, renderHomeworkCard } from '../frontend/homework.js';

test('extractPlanSnippet prioritizes plan/conclusion over leading intraday data dump', () => {
  const s1 = '12:30午间：上证3574.93(-0.10%)冲高3586回落，创业板指+0.10%(盘中高+1.45%)，科创50+0.11%；AMV+0.46转正、情绪63.17分歧。未到8.20回踩买点，继续空仓等午后。哨兵不动。另记：get_market_overview 刚刚刷新';
  assert.equal(extractPlanSnippet(s1), '未到8.20回踩买点，继续空仓等午后。哨兵不动');

  const s2 = '09:00盘前：AMV空(-3.11%)、情绪19.36退潮、panic12.53冰点、广度697/4469，环境不合格；观察西安饮食/海峡股份，等09:25竞价';
  assert.equal(extractPlanSnippet(s2), '观察西安饮食/海峡股份，等09:25竞价');

  const s3 = '12-23 14:40 尾盘终审：上证 3584.69（-0.51%）、创业板指 2238.94（-2.01%），普跌承压，环境不合格且无龙头确认位，空仓过夜，不挂哨兵';
  assert.equal(extractPlanSnippet(s3), '空仓过夜，不挂哨兵');
});

test('renderHomeworkCard shows thought first, hides 0.00% for pure empty pass, and tags unfilled orders', () => {
  const html = renderHomeworkCard(
    { seat: { agent_id: 'xq', name: '小乔' } },
    {
      items: [
        {
          ts: '2026-12-24 12:31:00', trade_date: '20261224', action: 'PASS',
          chosen_ts_code: '', chosen_name: '空仓观望', chosen_ret_pct: 0,
          thought: '午间分化加剧，红档不动',
          thesis: '12:30午间：上证3574.93(-0.10%)冲高回落，创业板+0.10%。继续空仓等尾盘。',
          rejected: [],
        },
        {
          ts: '2026-12-24 00:48:26', trade_date: '20261224', action: 'BUY', order_status: 'NEEDS_CONFIRM',
          chosen_ts_code: '600256.SH', chosen_name: '广汇能源',
          chosen_entry_price: 8.35, base_price_source: 'pre_close', chosen_last_price: 8.31, chosen_ret_pct: -0.48,
          thought: '', thesis: '验证硬门槛是否改为提示', rejected: [],
        },
        {
          ts: '2026-12-24 09:25:41', trade_date: '20261224', action: 'PASS',
          chosen_ts_code: '600256.SH', chosen_name: '广汇能源',
          chosen_entry_price: 8.34, chosen_last_price: 8.31, chosen_ret_pct: 0, watch_ret_pct: -0.36,
          thought: '', thesis: '09:25竞价：600256报8.34(-0.12%)，回踩8.20缩量不破可试多，破8.11则弃。', rejected: [],
        },
      ],
      summary: {},
    },
    {},
  );
  assert.match(html, /午间分化加剧，红档不动/);
  assert.match(html, /title="空仓观望，未指向具体标的">—</);
  assert.doesNotMatch(html, /0\.00%/);
  assert.match(html, />待确认</);
  assert.match(html, /-0\.36%/);
  assert.match(html, /未成交\(待确认\) · 决策时市价/);
  assert.match(html, /aa-hwr-chev/);
});

test('renderSniperCard shows live quote badge, inserts current price line in order, and flags nearest rule', () => {
  const html = renderSniperCard({
    wake_rules: [
      { rule_id: 'w3', type: 'price_above', ts_code: '600256.SH', name: '广汇能源', threshold: 8.60, note: '看延续', enabled: true, live_price: 8.31, live_pct_chg: -0.48 },
      { rule_id: 'w5', type: 'price_below', ts_code: '600256.SH', name: '广汇能源', threshold: 8.20, note: '回踩承接', enabled: true, live_price: 8.31, live_pct_chg: -0.48 },
      { rule_id: 'w2', type: 'price_below', ts_code: '600256.SH', name: '广汇能源', threshold: 7.80, note: '止损', enabled: true, live_price: 8.31, live_pct_chg: -0.48 },
    ],
    funnel: { stage1_wake: [], stage2_scans: [], stage3_rejects: [], stage4_verdict: [] },
  });
  assert.match(html, /aa-live-px aa-mono aa-down"><strong>8\.31<\/strong><span>-0\.48%<\/span>/);
  const idx860 = html.indexOf('>8.60<');
  const idxNow = html.indexOf('现价 8.31');
  const idx820 = html.indexOf('>8.20<');
  assert.ok(idx860 > 0 && idxNow > idx860 && idx820 > idxNow, 'now marker should sit between 8.60 and 8.20');
  assert.match(html, /aa-ladder-row is-down is-nearest/);
  assert.match(html, /临近 -1\.3%/);
});

test('renderHomeworkCard deduplicates code-as-name labels, escapes unknown action badges, and wraps reject table', () => {
  const html = renderHomeworkCard(
    { seat: { agent_id: 'xq', name: '小乔' } },
    {
      items: [
        {
          ts: '2026-12-24 14:00:00', trade_date: '20261224', action: 'HOLD<x>',
          chosen_ts_code: '600519.SH', chosen_name: '600519.SH',
          thesis: '观察中',
          rejected: [
            { ts_code: '000001.SZ', name: '000001.SZ', reason: '位置一般', ret_pct: 1.2, pick_alpha_pct: -0.5 },
          ],
        },
      ],
      summary: {},
    },
    {},
  );
  assert.doesNotMatch(html, /600519\.SH 600519\.SH/);
  assert.doesNotMatch(html, /000001\.SZ 000001\.SZ/);
  assert.match(html, />600519\.SH<\/button>/);
  assert.match(html, />000001\.SZ<\/button>/);
  assert.match(html, /HOLD&lt;x&gt; 1/);
  assert.doesNotMatch(html, /undefined/);
  assert.match(html, /<div class="aa-tbl-wrap">\s*<table class="aa-hw-tbl">/);
});
