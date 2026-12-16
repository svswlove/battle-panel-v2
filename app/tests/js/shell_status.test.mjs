import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  isOffTradingHours,
  STATUS_POLL_LIVE_MS,
  STATUS_POLL_IDLE_MS,
} from '../../web/shell_status.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const APP_DIR = dirname(dirname(HERE));

test('isOffTradingHours respects backend data_clock and off-hours boundaries', () => {
  assert.ok(STATUS_POLL_IDLE_MS > STATUS_POLL_LIVE_MS);

  // 非交易日（周末/节假日）
  assert.equal(isOffTradingHours({
    dataClock: { is_trading_day: false, market_phase: 'non_trading', postclose: true },
  }, new Date(2026, 11, 12, 10, 30)), true);

  // 交易日盘中
  assert.equal(isOffTradingHours({
    dataClock: { is_trading_day: true, market_phase: 'intraday', postclose: false },
  }, new Date(2026, 11, 14, 10, 30)), false);

  // 交易日 15:05 后盘后定格
  assert.equal(isOffTradingHours({
    dataClock: { is_trading_day: true, market_phase: 'post_close', postclose: false },
  }, new Date(2026, 11, 14, 15, 6)), true);

  // 交易日 15:02 尾盘过渡期仍允许刷新
  assert.equal(isOffTradingHours({
    dataClock: { is_trading_day: true, market_phase: 'post_close', postclose: false },
  }, new Date(2026, 11, 14, 15, 2)), false);

  // 交易日 09:10 盘前静默
  assert.equal(isOffTradingHours({
    dataClock: { is_trading_day: true, market_phase: 'pre_open', postclose: false },
  }, new Date(2026, 11, 14, 9, 10)), true);

  // 无 dataClock 时兜底本地钟
  assert.equal(isOffTradingHours({}, new Date(2026, 11, 12, 10, 30)), true); // 周六
  assert.equal(isOffTradingHours({}, new Date(2026, 11, 14, 10, 30)), false); // 周一盘中
  assert.equal(isOffTradingHours({}, new Date(2026, 11, 14, 16, 0)), true); // 周一盘后
});

test('drawer_order.js guards 4s polling with isTradingHours', () => {
  const src = readFileSync(join(APP_DIR, 'plugins', 'kline', 'frontend', 'v2', 'drawer_order.js'), 'utf-8');
  assert.match(src, /import\s*\{\s*isTradingHours\s*\}\s*from\s*'\.\/data_cache\.js/);
  assert.match(src, /if\s*\([^\n]*!isTradingHours\(\)\)/);
});
