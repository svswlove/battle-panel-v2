import assert from 'node:assert/strict';
import * as fmt from '../../web/shared/format.js';
import * as dom from '../../web/shared/dom.js';
import * as http from '../../web/shared/http.js';
import * as svg from '../../web/shared/svg.js';

// format.js
assert.equal(fmt.esc('<a "b" & \'c\'>'), '&lt;a &quot;b&quot; &amp; &#39;c&#39;&gt;');
assert.equal(fmt.isNil(null), true);
assert.equal(fmt.isNil(''), true);
assert.equal(fmt.isNil(NaN), true);
assert.equal(fmt.isNil(0), false);
assert.equal(fmt.num('12.34'), 12.34);
assert.equal(fmt.num(''), null);
assert.equal(fmt.num(Infinity), null);
assert.equal(fmt.fmtNum(1.236, 2), '1.24');
assert.equal(fmt.fmtNum(null), '—');
assert.equal(fmt.pct(2.5), '+2.50%');
assert.equal(fmt.pct(-1.2), '-1.20%');
assert.equal(fmt.fmtRatioPct(0.1234, 1), '12.3%');
assert.equal(fmt.pp(1.5, 1), '+1.5pp');
assert.equal(fmt.fmtAmt(2.5e8), '2.5 亿');
assert.equal(fmt.fmtAmt(1.5e12), '1.50 万亿');
assert.equal(fmt.clsSign(1), 'up');
assert.equal(fmt.clsSign(-1), 'down');
assert.equal(fmt.clsSign(0), '');
assert.equal(fmt.code6('600519.SH'), '600519');
assert.equal(fmt.normalizeStockCode('920087'), '920087.BJ');
assert.equal(fmt.normalizeStockCode('600519'), '600519.SH');
assert.equal(fmt.normalizeStockCode('000001'), '000001.SZ');
assert.equal(fmt.normalizeStockCode('300432.SZ'), '300432.SZ');
assert.equal(fmt.isIndexCode('881101.TI'), true);
assert.equal(fmt.isIndexCode('000001.SH'), true);
assert.equal(fmt.isIndexCode('000001.SZ'), false);
assert.equal(fmt.kTsPlayable('600519'), true);
assert.equal(fmt.kTsPlayable('600519.SH'), true);
assert.equal(fmt.kTsPlayable('881101'), false);
assert.equal(fmt.errText(new Error('boom')), 'boom');
assert.equal(fmt.dShort('20261207'), '12/07');

// dom.js
const scoped = dom.scopeCss('.a, .b { color: var(--fg); }\n@media (max-width:600px){ .c{padding:0} }', '.it-card');
assert.match(scoped, /\.it-card \.a, \.it-card \.b \{ color: var\(--fg\); \}/);
assert.equal(dom.ensureCss('x', 'body{}', null), null);
assert.equal(dom.lsGet('missing', 'def'), 'def');
assert.equal(typeof dom.palette().up, 'string');

// svg.js
const ext = svg.extentOf([[1, 3], [2, null]], 0.1, 0.5);
assert.ok(ext && ext.lo < 1 && ext.hi > 3);
assert.equal(svg.sparkPath([1, null, 3], 1, 3, 20, 100), 'M0.00 20.00 L100.00 0.00');
assert.equal(svg.intradayPath([{ v: 1 }, { v: 3 }], 'v', 1, 3, 20, 100), 'M0.00 20.00 L100.00 0.00');
assert.match(svg.sparklineSvg([1, 2, 3]), /<svg /);

// http.js
const store = http.createTtlStore(5000);
let calls = 0;
const [r1, r2] = await Promise.all([
  store.fetchOnce('k', async () => { calls += 1; return { ok: 1 }; }),
  store.fetchOnce('k', async () => { calls += 1; return { ok: 1 }; }),
]);
assert.equal(calls, 1);
assert.deepEqual(r1, { ok: 1 });
assert.deepEqual(r2, { ok: 1 });

const prevFetch = globalThis.fetch;
try {
  globalThis.fetch = async (url, init) => ({
    ok: true,
    status: 200,
    statusText: 'OK',
    text: async () => JSON.stringify({ url, method: (init && init.method) || 'GET' }),
  });
  let enters = 0;
  let leaves = 0;
  const api = http.createApiClient('/api/p/demo', {
    onEnter: () => { enters += 1; return true; },
    onLeave: () => { leaves += 1; },
  });
  assert.deepEqual(await api.get('/ping'), { url: '/api/p/demo/ping', method: 'GET' });
  assert.deepEqual(await api.post('/api/abs', { a: 1 }), { url: '/api/abs', method: 'POST' });
  assert.equal(enters, 2);
  assert.equal(leaves, 2);
} finally {
  globalThis.fetch = prevFetch;
}

console.log('shared_utils.test.mjs OK');
