import assert from 'node:assert/strict';
import test from 'node:test';
import {
  computeStopDistancePct,
  groupHoldingsByStock,
  renderLedgerPopoverHtml,
} from '../../../web/shell_sim_ledger.js';

test('groupHoldingsByStock merges human and multiple pets holding same stock', () => {
  const accounts = [
    {
      id: 'human',
      name: '我',
      isHuman: true,
      positions: [
        { ts_code: '000938.SZ', name: '紫光股份', qty: 1000, avg_cost: 22.0, last_price: 25.0, market_value: 25000, pnl_pct: 13.64, stop_loss_1r: 21.5 },
      ],
      pending_orders: [{ order_id: 'o1', ts_code: '600036.SH', status: 'PENDING' }],
      cond_orders: [{ cond_id: 'c1', ts_code: '000938.SZ', side: 'SELL', type: 'stop_loss', trigger_price: 23.5, status: 'ACTIVE' }],
    },
    {
      id: 'pet_a',
      name: '夏天猫猫',
      isHuman: false,
      avatarHtml: '<img src="/a.png" alt="a">',
      positions: [
        { ts_code: '000938.SZ', name: '紫光股份', qty: 1000, avg_cost: 24.0, last_price: 25.0, market_value: 25000, pnl_pct: 4.17, stop_loss_1r: 21.54 },
        { ts_code: '300308.SZ', name: '中际旭创', qty: 200, avg_cost: 120.0, last_price: 126.0, market_value: 25200, pnl_pct: 5.0 },
      ],
      pending_orders: [],
      cond_orders: [{ cond_id: 'c2', ts_code: '000938.SZ', side: 'SELL', type: 'trailing_sell', trigger_price: 24.0, status: 'ACTIVE' }],
    },
  ];

  const grouped = groupHoldingsByStock(accounts);
  assert.equal(grouped.pendingCount, 1);
  assert.equal(grouped.condCount, 2);
  assert.equal(grouped.rows.length, 2);

  const zg = grouped.rows[0];
  assert.equal(zg.ts_code, '000938.SZ');
  assert.equal(zg.holders.length, 2);
  assert.equal(zg.holders[0].isHuman, true);
  assert.equal(zg.holders[1].name, '夏天猫猫');
  // Closer active cond_order trigger (24.0 vs 23.5) wins for distance to stop
  assert.equal(zg.stop_price, 24.0);
  assert.ok(Math.abs(zg.stop_dist_pct - 4.0) < 0.01);
  // Weighted avg of 13.64 and 4.17 with equal market values
  assert.ok(Math.abs(zg.pnl_pct - 8.905) < 0.05);

  const zj = grouped.rows[1];
  assert.equal(zj.ts_code, '300308.SZ');
  assert.equal(zj.stop_price, null);
  assert.equal(zj.stop_dist_pct, null);
});

test('renderLedgerPopoverHtml outputs compact three signals, stacked avatars, and footer', () => {
  const html = renderLedgerPopoverHtml(
    {
      rows: [
        {
          ts_code: '000938.SZ',
          name: '紫光股份',
          pnl_pct: 4.5,
          stop_price: 23.5,
          stop_dist_pct: 2.0,
          holders: [
            { id: 'human', name: '我', isHuman: true, pnl_pct: 5.0, stop_price: 23.5 },
            { id: 'pet_a', name: '夏天', isHuman: false, avatarHtml: '<span>夏</span>', pnl_pct: 4.0, stop_price: 23.5 },
          ],
        },
        {
          ts_code: '600036.SH',
          name: '招商银行',
          pnl_pct: -1.2,
          stop_price: null,
          stop_dist_pct: null,
          holders: [{ id: 'human', name: '我', isHuman: true, pnl_pct: -1.2, stop_price: null }],
        },
      ],
      pendingCount: 2,
      condCount: 1,
    },
    { title: '参战持仓总览' },
  );

  assert.match(html, /参战持仓总览/);
  assert.match(html, /data-ledger-code="000938\.SZ"/);
  assert.match(html, /\+4\.50%/);
  assert.match(html, /距止 2\.0%/);
  assert.match(html, /is-warn/);
  assert.match(html, /is-human/);
  assert.match(html, /is-pet/);
  assert.match(html, />-<\/span>/);
  assert.match(html, /挂单 2 · 条件单 1/);
  assert.match(html, /data-ledger-dojo="1"/);
});

test('computeStopDistancePct handles invalid inputs safely', () => {
  assert.equal(computeStopDistancePct(0, 10), null);
  assert.equal(computeStopDistancePct(25, 0), null);
  assert.equal(computeStopDistancePct(25, null), null);
  assert.ok(Math.abs(computeStopDistancePct(25, 22.5) - 10.0) < 0.01);
});
