// 多股并列对比（compare.js）纯函数单测：零 DOM、零网络。
// 单独运行：node app/plugins/kline/tests/js/kcmp.test.mjs
import assert from 'node:assert/strict';
import * as fs from 'node:fs';

const MOD_URL = new URL('../../frontend/compare.js', import.meta.url);
const C = await import(MOD_URL.href);

let passed = 0;
function it(name, fn) {
  fn();
  passed += 1;
  console.log('ok ' + passed + ' - ' + name);
}
async function itAsync(name, fn) {
  await fn();
  passed += 1;
  console.log('ok ' + passed + ' - ' + name);
}

function fakeStore(seed) {
  const m = Object.assign({}, seed || {});
  return {
    getItem: (k) => (Object.prototype.hasOwnProperty.call(m, k) ? m[k] : null),
    setItem: (k, v) => { m[k] = String(v); },
    _dump: () => m,
  };
}

// ---------------------------------------------------------------- 契约与导出

it('契约常量与公开入口齐全（import 期零 DOM 副作用）', () => {
  assert.equal(C.MODAL_ID, 'klineCompare');
  assert.equal(C.COLS_KEY, 'kcmp_cols');
  assert.equal(C.PERIOD_KEY, 'kcmp_period');
  assert.equal(C.CONCURRENCY, 3);
  assert.equal(C.DEFAULT_CODES, 6);
  // 2026-12-06 主人：放开 6 只限制，同屏上限抬到 16（4 列 × 4 行）
  assert.equal(C.MAX_CODES, 16);
  // 2026-12-07 主人：格数与列数合并成一块「组合」（拖 4×4 矩阵选行列）
  assert.equal(C.GRID_MAX_ROWS, 4);
  assert.equal(C.GRID_MAX_COLS, 4);
  assert.equal(C.MAX_CODES, C.GRID_MAX_ROWS * C.GRID_MAX_COLS);
  assert.equal(C.CAP_STEPS, undefined, '四档按钮已退役，换成拖格选行列');
  assert.equal(C.SORTS[0].key, 'list');
  assert.equal(typeof C.openCompare, 'function');
  assert.equal(typeof C.closeCompare, 'function');
  assert.equal(C.openCompareStandalone, C.openCompare);
});

it('frontend.js 末尾已转出 openCompare / closeCompare / openCompareStandalone', () => {
  const src = fs.readFileSync(new URL('../../frontend.js', import.meta.url), 'utf8');
  assert.match(src, /export\s*\{\s*openCompare,\s*closeCompare,\s*openCompareStandalone\s*\}\s*from\s*['"]\.\/frontend\/compare\.js\?v=[^'"]+['"]/);
});

// ---------------------------------------------------------------- 自右端对齐 alignFromRight

it('alignFromRight：等长序列逐位一致', () => {
  assert.equal(C.alignFromRight(0, 240, 240), 0);
  assert.equal(C.alignFromRight(120, 240, 240), 120);
  assert.equal(C.alignFromRight(239, 240, 240), 239);
});

it('alignFromRight：它格更短（停牌/次新）时右端对齐，越界返回 null 不强行钳位', () => {
  // 参考格 240 根，它格只有 180 根：最新一根 239 ↔ 179，倒数第 10 根 230 ↔ 170
  assert.equal(C.alignFromRight(239, 240, 180), 179);
  assert.equal(C.alignFromRight(230, 240, 180), 170);
  assert.equal(C.alignFromRight(60, 240, 180), 0);     // 它格最旧一根
  assert.equal(C.alignFromRight(59, 240, 180), null);  // 早于它格区间 → null
  assert.equal(C.alignFromRight(0, 240, 180), null);
});

it('alignFromRight：它格更长时同样自右端对齐', () => {
  assert.equal(C.alignFromRight(99, 100, 240), 239);
  assert.equal(C.alignFromRight(0, 100, 240), 140);
});

it('alignFromRight：单根边界与非法入参一律安全返回', () => {
  assert.equal(C.alignFromRight(0, 1, 1), 0);
  assert.equal(C.alignFromRight(4, 5, 1), 0);
  assert.equal(C.alignFromRight(3, 5, 1), null);
  assert.equal(C.alignFromRight(-1, 10, 10), null);
  assert.equal(C.alignFromRight(10, 10, 10), null);
  assert.equal(C.alignFromRight(0, 0, 10), null);
  assert.equal(C.alignFromRight(0, 10, 0), null);
  assert.equal(C.alignFromRight(null, 10, 10), null);
  assert.equal(C.alignFromRight(1.5, 10, 10), null);
});

// ---------------------------------------------------------------- 周期 → compat 映射

it('周期清单包含全部 7 档，且 compat 映射准确', () => {
  assert.deepEqual(
    C.PERIODS.map((p) => p.key),
    ['intraday', 'd', 'w', 'm5', 'm15', 'm30', 'm60'],
  );
  assert.equal(C.compatPeriod('intraday'), null, '分时走 /intraday，不进 /api/kline');
  assert.equal(C.compatPeriod('d'), 'd');
  assert.equal(C.compatPeriod('w'), 'w');
  assert.equal(C.compatPeriod('m5'), 'm5');
  assert.equal(C.compatPeriod('m15'), 'm15');
  assert.equal(C.compatPeriod('m30'), 'm30');
  assert.equal(C.compatPeriod('m60'), 'm60');
});

it('周期别名归一与未知档回落', () => {
  assert.equal(C.normalizePeriod('t'), 'intraday');
  assert.equal(C.normalizePeriod('daily'), 'd');
  assert.equal(C.normalizePeriod('weekly'), 'w');
  assert.equal(C.compatPeriod('daily'), 'd');
  assert.equal(C.compatPeriod('t'), null);
  assert.equal(C.compatPeriod('m1'), null);
  assert.equal(C.compatPeriod('unknown'), null);
  assert.equal(C.compatPeriod(null), null);
  assert.equal(C.normalizePeriod('bad_period'), C.DEFAULT_PERIOD);
  assert.equal(C.normalizePeriod('bad_period', null), null);
});

it('板块指数码 *.TI：日/周放行，分钟与分时给出可见原因', () => {
  assert.equal(C.isTiCode('881121.TI'), true);
  assert.equal(C.isTiCode('881121.ti'), true);
  assert.equal(C.isTiCode('600519.SH'), false);
  assert.equal(C.tiUnsupportedReason('881121.TI', 'd'), '');
  assert.equal(C.tiUnsupportedReason('881121.TI', 'w'), '');
  ['m5', 'm15', 'm30', 'm60'].forEach((p) => {
    const r = C.tiUnsupportedReason('881121.TI', p);
    assert.ok(r.includes('板块指数只有日线/周线') && r.includes('分钟'), p + ': ' + r);
  });
  const ri = C.tiUnsupportedReason('881121.TI', 'intraday');
  assert.ok(ri.includes('板块指数只有日线/周线') && ri.includes('分时'), ri);
  assert.equal(C.tiUnsupportedReason('600519.SH', 'm5'), '');
  assert.equal(C.tiUnsupportedReason('600519.SH', 'intraday'), '');
});

// ---------------------------------------------------------------- codes 去重 / 截断

it('codes 去重保序、大小写归一、缺失名称由重复项回填、过滤脏项', () => {
  const raw = [
    null,
    { code: '  ', name: '空' },
    { code: 'null', name: '脏值' },
    { code: '600519.sh', name: '' },
    { code: '000001.SZ', name: '平安银行' },
    { code: '600519.SH', name: '贵州茅台' },
    '300750.sz',
    { code: '300750.SZ', name: '宁德时代' },
  ];
  assert.deepEqual(C.dedupCodes(raw), [
    { code: '600519.SH', name: '贵州茅台' },
    { code: '000001.SZ', name: '平安银行' },
    { code: '300750.SZ', name: '宁德时代' },
  ]);
});

it('codes 截断：默认取 6 只，显式上限夹在 1..16，空输入返回空表', () => {
  const twelve = Array.from({ length: 12 }, (_, i) => ({
    code: String(600000 + i) + '.SH',
    name: '股' + i,
  }));
  const twenty = Array.from({ length: 20 }, (_, i) => ({
    code: String(601000 + i) + '.SH',
    name: '股' + i,
  }));
  assert.equal(C.normalizeCodes(twelve).length, 6, '默认截断到 6 只');
  assert.equal(C.normalizeCodes(twelve)[5].code, '600005.SH');
  assert.equal(C.normalizeCodes(twelve, 9).length, 9, '格数 9 档');
  assert.equal(C.normalizeCodes(twelve, 16).length, 12, '批不够 16 只就全展');
  assert.equal(C.normalizeCodes(twenty, 16).length, 16, '超过 16 只必须截断到硬上限 16');
  assert.equal(C.normalizeCodes(twelve, 0).length, 1, '下限至少 1');
  assert.deepEqual(C.normalizeCodes([]), []);
  assert.deepEqual(C.normalizeCodes(null), []);
});

// ---------------------------------------------------------------- 数据归一 / 几何 / 持久化 / 并发

it('toChartBars 与 candlePct：compat 字段归一并过滤无效收盘', () => {
  const bars = C.toChartBars([
    { t: '20261201', o: 10, h: 11, l: 9.5, c: 10.5, v: 1000, amount: 1e5, yellow: 10.1, white: 10.3, chg: null },
    { t: '20261202', o: 10.5, h: 11.2, l: 10.2, c: 11.025, v: 1200, amount: 1.3e5, yellow: 10.2, white: 10.4 },
    { t: '20261203', o: 11, h: 11, l: 10, c: 'bad' },
    { t: '20261204', o: 11, h: 11, l: 10, c: null },
  ]);
  assert.equal(bars.length, 2);
  assert.equal(bars[0].date, '20261201');
  assert.equal(bars[0].open, 10);
  assert.equal(bars[0].close, 10.5);
  assert.equal(C.candlePct(bars, 0), null, '首根无前收不编造涨跌幅');
  assert.ok(Math.abs(C.candlePct(bars, 1) - 5) < 1e-6);
});

it('alignBgStates：120 日背景带按日期对齐到 240 根日线', () => {
  const bars = [
    { date: '20261201', close: 10 },
    { date: '20261202', close: 10.5 },
    { date: '20261203', close: 11 },
  ];
  const bg = { dates: ['20261202', '20261203'], states: ['偏多', '多'] };
  assert.deepEqual(C.alignBgStates(bars, bg), [null, '偏多', '多']);
  assert.equal(C.alignBgStates(bars, null), null);
});

it('buildIntradayIndex 与坐标互逆：按时间槽落位，缺槽为 null', () => {
  const d = {
    ok: true,
    pre_close: 10,
    session: { slots: ['09:30', '09:31', '09:32', '13:01'] },
    points: [
      { t: '09:30', close: 10.1, avg: 10.1 },
      { t: '09:31', close: 10.2, avg: 10.15 },
    ],
  };
  const info = C.buildIntradayIndex(d);
  assert.equal(info.n, 4);
  assert.equal(info.bySlot[0].close, 10.1);
  assert.equal(info.bySlot[1].close, 10.2);
  assert.equal(info.bySlot[2], null);
  assert.equal(info.bySlot[3], null);
  assert.equal(info.lastPoint.t, '09:31');

  const x1 = C.xForIndex(1, 4, 56, 392);
  assert.equal(C.indexFromX(x1, 56, 392, 4), 1);
  assert.equal(C.indexFromX(0, 56, 392, 4), 0);
  assert.equal(C.indexFromX(999, 56, 392, 4), 3);
});

it('日期展示格式化与 localStorage 持久化（kcmp_cols / kcmp_period / kcmp_cap / kcmp_sort）', () => {
  assert.equal(C.formatDateLabel('20261205'), '2026-12-05');
  assert.equal(C.formatDateLabel('20261205 14:35'), '12-05 14:35');
  const s = fakeStore();
  assert.equal(C.readCols(s), 3);
  assert.equal(C.readPeriod(s), 'd');
  assert.equal(C.readCap(s), 6, '格数默认 6');
  assert.equal(C.readSort(s), 'list', '排序默认页面顺序');
  C.writeCols(4, s);
  C.writePeriod('m15', s);
  C.writeCap(12, s);
  C.writeSort('pct_desc', s);
  assert.equal(s._dump().kcmp_cols, '4');
  assert.equal(s._dump().kcmp_period, 'm15');
  assert.equal(s._dump().kcmp_cap, '12');
  assert.equal(s._dump().kcmp_sort, 'pct_desc');
  assert.equal(C.readCols(s), 4);
  assert.equal(C.readPeriod(s), 'm15');
  assert.equal(C.readCap(s), 12);
  assert.equal(C.readSort(s), 'pct_desc');
  const bad = fakeStore({ kcmp_cols: '99', kcmp_period: 'invalid', kcmp_cap: '0', kcmp_sort: 'zzz' });
  assert.equal(C.readCols(bad), 3);
  assert.equal(C.readPeriod(bad), 'd');
  assert.equal(C.readCap(bad), 6);
  assert.equal(C.readSort(bad), 'list');
});

it('缩放视窗 zoomView：锚点不跳、夹到合法区间、非法入参不突变', () => {
  // 全量 240 根，光标在最右端（idx=nVis-1）→ 缩放后仍贴右端（offset=0）
  let r = C.zoomView({ span: 240, offset: 0 }, { n: 240, nVis: 240, idx: 239, factor: 0.5 });
  assert.equal(r.span, 120);
  assert.equal(r.offset, 0);
  // 光标在正中 → 缩一半后那根仍落在中间：offset 应为 (240-120)/2 附近
  r = C.zoomView({ span: 240, offset: 0 }, { n: 240, nVis: 240, idx: 120, factor: 0.5 });
  assert.equal(r.span, 120);
  assert.ok(Math.abs(r.offset - 60) <= 1, 'offset=' + r.offset);
  // 缩放不能越过全量，也不能比下限还小
  assert.equal(C.zoomView({ span: 30, offset: 0 }, { n: 240, nVis: 30, idx: 29, factor: 0.2 }).span, C.MIN_SPAN);
  assert.equal(C.zoomView({ span: 200, offset: 0 }, { n: 240, nVis: 200, idx: 199, factor: 4 }).span, 240);
  // 往前翻后继续缩放：offset 不允许为负（不能看到未来）
  r = C.zoomView({ span: 60, offset: 200 }, { n: 240, nVis: 60, idx: 0, factor: 0.5 });
  assert.ok(r.offset >= 0 && r.offset + r.span <= 240, 'offset=' + r.offset + ' span=' + r.span);
  // 脏入参：不抛错、不产生越界值
  r = C.zoomView(null, { n: 240, nVis: 240, idx: null, factor: 0 });
  assert.equal(r.span, 240);
  assert.equal(r.offset, 0);
});

it('格数 clampCap：1..16 夹逼，脏值回默认', () => {
  assert.equal(C.clampCap(6), 6);
  assert.equal(C.clampCap('12'), 12);
  assert.equal(C.clampCap(99), 16, '超过物理上限 16 夹到 16');
  assert.equal(C.clampCap(0), 6, '0 视为脏值');
  assert.equal(C.clampCap(-3), 6);
  assert.equal(C.clampCap('abc'), 6);
  assert.equal(C.clampCap(null, 9), 9);
});

it('组合 normalizeCombo：行列各夹到 1..4，只数 = 行列积', () => {
  assert.deepEqual(C.normalizeCombo(2, 3), { rows: 2, cols: 3, n: 6 });
  assert.deepEqual(C.normalizeCombo(0, 9), { rows: 1, cols: 4, n: 4 });
  assert.deepEqual(C.normalizeCombo(-5, -5), { rows: 1, cols: 1, n: 1 });
  assert.deepEqual(C.normalizeCombo('4', '4'), { rows: 4, cols: 4, n: 16 });
  assert.deepEqual(C.normalizeCombo(null, 'abc'), { rows: 1, cols: 1, n: 1 });
});

it('组合 comboOf：从旧 cols/cap 反推（含 16×3 列 = 6 行放不下的收敛）', () => {
  // 默认 3 列 × 6 只 = 2 行 3 列（就是主人截图里那行字）
  assert.deepEqual(C.comboOf(3, 6), { rows: 2, cols: 3, n: 6 });
  assert.deepEqual(C.comboOf(4, 16), { rows: 4, cols: 4, n: 16 });
  assert.deepEqual(C.comboOf(2, 9), { rows: 4, cols: 2, n: 8 }, '四行半屏不下就收敛');
  // 旧状态 16 只 × 3 列 = 5.33 行，4×4 矩阵放不进 → 4 行 3 列 = 12 只
  assert.deepEqual(C.comboOf(3, 16), { rows: 4, cols: 3, n: 12 });
  assert.deepEqual(C.comboOf(0, 0), { rows: 2, cols: 3, n: 6 }, '脏值回默认 2 行 3 列');
  assert.deepEqual(C.comboOf(9, 'x'), { rows: 2, cols: 4, n: 8 }, '两个入参都脏：列夹到 4、只数回 6');
});

it('组合标签与拖选矩形：算数量不算坐标', () => {
  assert.equal(C.comboLabel(2, 3), '2行×3列');
  assert.equal(C.comboLabel(9, 9), '4行×4列');
  assert.equal(C.comboLabel(0, 0), '1行×1列');
  // 从 (1,1) 拖到 (2,3) = 2 行 3 列；反着拖一样；从中间起拖也算数量
  assert.deepEqual(C.comboRect(1, 1, 2, 3), { rows: 2, cols: 3, n: 6 });
  assert.deepEqual(C.comboRect(2, 3, 1, 1), { rows: 2, cols: 3, n: 6 });
  assert.deepEqual(C.comboRect(3, 4, 1, 2), { rows: 3, cols: 3, n: 9 });
  assert.deepEqual(C.comboRect(2, 2, 2, 2), { rows: 1, cols: 1, n: 1 });
  assert.deepEqual(C.comboRect(1, 1, 9, 9), { rows: 4, cols: 4, n: 16 }, '拖出矩阵夹到 4×4');
});

it('组合指针定位 comboCellAt：四等分、出界夹边、脏入参不抛错', () => {
  const rect = { left: 100, top: 50, width: 115, height: 115 };
  assert.deepEqual(C.comboCellAt(102, 52, rect), { r: 1, c: 1 });
  assert.deepEqual(C.comboCellAt(212, 162, rect), { r: 4, c: 4 });
  assert.equal(C.comboCellAt(171, 52, rect).c, 3, '第三列中点落第三列');
  assert.deepEqual(C.comboCellAt(999, 999, rect), { r: 4, c: 4 }, '拖出矩阵夹到最后一格');
  assert.deepEqual(C.comboCellAt(-50, -50, rect), { r: 1, c: 1 });
  assert.deepEqual(C.comboCellAt(NaN, NaN, rect), { r: 1, c: 1 });
  assert.deepEqual(C.comboCellAt(0, 0, null), { r: 1, c: 1 });
  assert.deepEqual(C.comboCellAt(0, 0, { left: 0, top: 0, width: 0, height: 0 }), { r: 1, c: 1 });
});

it('排序 sortCodes：涨幅↑/↓、成交额↓、代码↑，无行情的排末尾且不编造 0%', () => {
  const list = [
    { code: '600000.SH', name: '浦发' },
    { code: '000001.SZ', name: '平安' },
    { code: '300750.SZ', name: '宁德' },
    { code: '600519.SH', name: '茅台' },
  ];
  const q = {
    '600000.SH': { pct: 1.5, amount: 3e8 },
    '000001.SZ': { pct: -2.0, amount: 9e8 },
    '300750.SZ': { pct: 5.0, amount: 1e8 },
    // 600519 故意不给行情
  };
  assert.deepEqual(C.sortCodes(list, 'list', q).map((x) => x.code),
    ['600000.SH', '000001.SZ', '300750.SZ', '600519.SH'], '页面顺序原样返回');
  assert.deepEqual(C.sortCodes(list, 'pct_desc', q).map((x) => x.code),
    ['300750.SZ', '600000.SH', '000001.SZ', '600519.SH'], '涨幅降序，无行情排末尾');
  assert.deepEqual(C.sortCodes(list, 'pct_asc', q).map((x) => x.code),
    ['000001.SZ', '600000.SH', '300750.SZ', '600519.SH'], '涨幅升序，无行情仍排末尾');
  assert.deepEqual(C.sortCodes(list, 'amount_desc', q).map((x) => x.code),
    ['000001.SZ', '600000.SH', '300750.SZ', '600519.SH'], '成交额降序');
  assert.deepEqual(C.sortCodes(list, 'code_asc', q).map((x) => x.code),
    ['000001.SZ', '300750.SZ', '600000.SH', '600519.SH'], '代码升序不需要行情');
  assert.deepEqual(C.sortCodes(list, 'bogus', null).map((x) => x.code), list.map((x) => x.code),
    '未知排序键不报错、不重排');
});

await itAsync('pool 限并发 3 且单任务失败不拖垮其余项', async () => {
  let inflight = 0;
  let peak = 0;
  const items = [0, 1, 2, 3, 4, 5, 6];
  const res = await C.pool(items, 3, async (x) => {
    inflight += 1;
    if (inflight > peak) peak = inflight;
    await new Promise((r) => setTimeout(r, 15));
    inflight -= 1;
    if (x === 2) throw new Error('boom');
    return x * 10;
  });
  assert.ok(peak <= 3 && peak >= 2, '峰值并发应受限于 3，实际 ' + peak);
  assert.equal(res[0], 0);
  assert.equal(res[2], null);
  assert.equal(res[6], 60);
});

it('latestGate 单调递增且后发令先发失效', () => {
  const g = C.latestGate();
  const a = g.begin();
  assert.equal(g.isLatest(a), true);
  const b = g.begin();
  assert.equal(g.isLatest(a), false);
  assert.equal(g.isLatest(b), true);
  g.invalidate();
  assert.equal(g.isLatest(b), false);
});

console.log('\nkcmp.test.mjs: ' + passed + ' 项全过');
