import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { computePositionBarModel, renderTradesHtml } from '../../frontend/dojo_console_widgets.js';

describe('dojo_console_widgets', () => {
  it('computePositionBarModel handles empty, T+1 frozen, T+0 sellable, partial frozen, frozen cash, and zero equity', () => {
    // 1. Empty account
    const mEmpty = computePositionBarModel({
      account: { equity: 500000, cash: 500000, frozen_cash: 0, available_cash: 500000 },
      position: null,
    }, 500000);
    assert.deepEqual(mEmpty, { totalPct: 0, sellablePct: 0, frozenPct: 0, availPct: 100 });

    // 2. T+1 all frozen (bought 50% today)
    const mT1 = computePositionBarModel({
      t_plus_zero: false,
      account: { equity: 500000, cash: 250000, frozen_cash: 0, available_cash: 250000 },
      position: { qty: 1000, available_qty: 0, frozen_qty: 1000, market_value: 250000 },
    }, 500000);
    assert.deepEqual(mT1, { totalPct: 50, sellablePct: 0, frozenPct: 50, availPct: 50 });

    // 3. T+0 intraday all sellable
    const mT0 = computePositionBarModel({
      t_plus_zero: true,
      account: { equity: 500000, cash: 250000, frozen_cash: 0, available_cash: 250000 },
      position: { qty: 1000, available_qty: 0, market_value: 250000 },
    }, 500000);
    assert.deepEqual(mT0, { totalPct: 50, sellablePct: 50, frozenPct: 0, availPct: 50 });

    // 4. Partial sellable + partial T+1 frozen
    const mMix = computePositionBarModel({
      t_plus_zero: false,
      account: { equity: 400000, cash: 100000, frozen_cash: 0, available_cash: 100000 },
      position: { qty: 3000, available_qty: 2000, frozen_qty: 1000, market_value: 300000 },
    }, 400000);
    assert.deepEqual(mMix, { totalPct: 75, sellablePct: 50, frozenPct: 25, availPct: 25 });

    // 5. Frozen cash from pending limit buy
    const mPend = computePositionBarModel({
      t_plus_zero: false,
      account: { equity: 500000, cash: 500000, frozen_cash: 150000, available_cash: 350000 },
      position: null,
    }, 500000);
    assert.deepEqual(mPend, { totalPct: 0, sellablePct: 0, frozenPct: 30, availPct: 70 });

    // 6. Zero equity guard
    const mZero = computePositionBarModel({ account: { equity: 0, cash: 0 }, position: null }, 0);
    assert.deepEqual(mZero, { totalPct: 0, sellablePct: 0, frozenPct: 0, availPct: 100 });
  });

  it('renderTradesHtml renders empty state and reverse-ordered trades with single-trade PnL', () => {
    assert.match(renderTradesHtml({ executions: [] }), /暂无成交/);

    const html = renderTradesHtml({
      executions: [
        { side: 'BUY', price: 100.0, qty: 200, time_label: 'D1', realized_pnl: null, realized_pnl_pct: null },
        { side: 'SELL', price: 108.5, qty: 200, time_label: 'D5', realized_pnl: 1680.5, realized_pnl_pct: 8.4 },
        { side: 'SELL', price: 95.0, qty: 100, time_label: 'D9', realized_pnl: -520.0, realized_pnl_pct: -5.2 },
      ],
    });
    // Reverse order: D9 appears before D5, which appears before D1
    assert.ok(html.indexOf('D9') < html.indexOf('D5'));
    assert.ok(html.indexOf('D5') < html.indexOf('D1'));
    // Positive PnL uses sim-up (red), negative uses sim-down (green)
    assert.match(html, /sim-up[^>]*>\+1,680\.50 \+8\.4%/);
    assert.match(html, /sim-down[^>]*>-520\.00 -5\.2%/);
    assert.match(html, /is-buy">买/);
    assert.match(html, /is-sell">卖/);
  });
});
