// selection 离线 UI 单测确定性 Mock 数据与 API 工厂
export const makeSpark = (c, w, y) => ({
  close: [c * 0.98, c * 0.99, c], white: [w * 0.98, w * 0.99, w], yellow: [y * 0.98, y * 0.99, y],
});

export function createMockEnv(opts = {}) {
  const defaultPeriods = [
    { date: '2026-12-10', mmdd: '12-10', kind: 'snapshot', hits: 9, is_latest: true },
    { date: '2026-12-08', mmdd: '12-08', kind: 'snapshot', hits: 2, is_latest: false },
    { date: '2026-12-05', mmdd: '12-05', kind: 'snapshot', hits: 3, is_latest: false },
  ];
  const defaultTracking = {
    '600001.SH': { entry_date: '2026-12-10', entry_price: 10.0, curr_price: 10.5, since_pct: 5.0 },
    '600002.SH': { entry_date: '2026-12-10', entry_price: 10.0, curr_price: 9.6, since_pct: -4.0 },
    '300003.SZ': { entry_date: '2026-12-10', entry_price: 9.5, curr_price: null, since_pct: null, suspended: true },
    '688004.SH': { entry_date: '2026-12-10', entry_price: null, curr_price: null, since_pct: null },
    '600005.SH': { entry_date: '2026-12-10', entry_price: 10.1, curr_price: 10.1, since_pct: 0.0 },
  };
  const selectionData = {
    date: '2026-12-10',
    asof: { signal_date: '2026-12-10', quote: ['2026-12-10 15:00'] },
    meta: Object.assign({
      source: 'selectionsnap', generated_at: '2026-12-10 18:05:00', producer: 'mock',
      periods: defaultPeriods, active_date: '2026-12-10', is_latest_period: true,
      period_kind: 'snapshot', price_cutoff: '2026-12-10', tracking: defaultTracking,
    }, opts.meta || {}),
    freshness: { state: 'fresh', snapshot_date: '2026-12-10', expected_date: '2026-12-10', produce_by: '18:00' },
    stats: { hits: 9, groups: 3, scored: 9 },
    filters: { mcap_min: null, mcap_max: null },
    amv_regime: { state: '多', asof: '2026-12-10' },
    hot_concepts: { asof: '2026-12-10', stocks: ['600001'] },
    group_sigs: {
      B1: [{ code: 'B1_W', label: '白', desc: '白线B1' }, { code: 'B1_Y', label: '黄', desc: '黄线B1' }],
      '砖形图': [{ code: 'ZHU_W', label: '砖白', desc: '砖首转强' }],
      '单针': [{ code: 'A_GOLD', label: '金针', desc: '单针探底' }],
    },
    group_filters: { '单针': [{ type: 'pin_rsv' }] },
    board_map: {
      '600001': { ind: ['银行'], ind_codes: ['881155.TI'], con: ['人工智能'], con_codes: ['885728.TI'] },
      '600002': { ind: ['半导体'], ind_codes: ['881121.TI'], con: ['人形机器人'], con_codes: ['886069.TI'] },
    },
    groups: [
      {
        key: 'B1', name: 'B1', count: 6, clean_count: 5,
        rows: [
          { code: '600001.SH', code6: '600001', name: '龙头科技', group: 'B1', sig: 'B1_W', badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: true, sector: { code: '881155.TI', name: '银行', regime: '多' }, mainline: { g: 'S', lb: 'S主升', k: 'accel' }, role: { k: 'leader', rs: '板块龙头' }, close: 10.5, price: 10.5, pct: 2.5, pct_5m: 0.85, vol_ratio: 1.4, j: 8.5, mcap_yi: 120, flow_yi: 1.2, defense: { ntype_broken: false, distance_pct: 3.1, label: '低点' }, spark: makeSpark(10.5, 10.2, 10.0) },
          { code: '600002.SH', code6: '600002', name: '中军芯片', group: 'B1', sig: 'B1_Y', badge: { label: '黄', cls: 'y', desc: '黄线B1' }, zg_clean: true, sector: { code: '881121.TI', name: '半导体', regime: '偏多' }, mainline: { g: 'A', lb: 'A回踩', k: 'pullback' }, role: { k: 'core', rs: '中军' }, close: 9.6, price: 9.6, pct: 1.1, pct_5m: -0.4, vol_ratio: 1.1, j: 32.0, mcap_yi: 80, flow_yi: 0.6, defense: { ntype_broken: false, distance_pct: 2.0, label: '低点' }, spark: makeSpark(9.96, 9.96, 10.0) },
          { code: '300003.SZ', code6: '300003', name: '走坏算力', group: 'B1', sig: 'B1_W', badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: true, sector: { code: '881130.TI', name: '计算机设备', regime: '空' }, mainline: { g: 'C', c: true, lb: '走坏', k: 'broken' }, role: null, pct: -1.5, pct_5m: null, vol_ratio: 0.8, j: 55.0, mcap_yi: 30, flow_yi: -0.3, defense: { ntype_broken: true, distance_pct: -1.2, label: '低点' }, spark: makeSpark(9.5, 9.6, 10.0) },
          { code: '688004.SH', code6: '688004', name: '缺市值科创', group: 'B1', sig: 'B1_Y', badge: { label: '黄', cls: 'y', desc: '黄线B1' }, zg_clean: true, sector: { code: '881163.TI', name: '软件开发', regime: '偏多' }, mainline: { g: 'B', lb: '观察', k: 'watch' }, role: null, pct: 0.5, pct_5m: 1.5, vol_ratio: 1.0, j: null, mcap_yi: null, flow_yi: 0.1, defense: { ntype_broken: false }, spark: null },
          { code: '600005.SH', code6: '600005', name: '超大盘煤炭', group: 'B1', sig: 'B1_W', badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: true, sector: { code: '881105.TI', name: '煤炭', regime: '多' }, mainline: null, role: null, close: 10.1, price: 10.1, pct: 0.2, pct_5m: 0.0, vol_ratio: 0.9, j: 18.0, mcap_yi: 450, flow_yi: 0.4, defense: { ntype_broken: false }, spark: makeSpark(10.1, 10.1, 10.0) },
          { code: '600006.SH', code6: '600006', name: '非精纯样本', group: 'B1', sig: 'B1_W', badge: { label: '白', cls: 'w', desc: '白线B1' }, zg_clean: false, sector: { code: '881145.TI', name: '电力', regime: '偏空' }, mainline: null, role: null, pct: -0.4, vol_ratio: 0.7, j: 5.0, mcap_yi: 60, flow_yi: -0.1, defense: { ntype_broken: false }, spark: makeSpark(10.2, 10.1, 10.0) },
        ],
      },
      {
        key: '砖形图', name: '砖形图', count: 2, clean_count: 2,
        rows: [
          { code: '600001.SH', code6: '600001', name: '龙头科技', group: '砖形图', sig: 'ZHU_W', badge: { label: '砖白', cls: 'w', desc: '砖首转强' }, zg_clean: true, sector: { code: '881155.TI', name: '银行', regime: '多' }, pct: 2.5, vol_ratio: 1.4, j: 10.0, mcap_yi: 120, flow_yi: 1.2, spark: makeSpark(10.5, 10.2, 10.0) },
          { code: '600002.SH', code6: '600002', name: '中军芯片', group: '砖形图', sig: 'ZHU_W', badge: { label: '砖白', cls: 'w', desc: '砖首转强' }, zg_clean: true, sector: { code: '881121.TI', name: '半导体', regime: '偏多' }, pct: 1.1, vol_ratio: 1.1, j: 20.0, mcap_yi: 80, flow_yi: 0.6, spark: makeSpark(9.5, 9.6, 10.0) },
        ],
      },
      {
        key: '单针', name: '单针', count: 3, clean_count: 3,
        rows: [
          { code: '600001.SH', code6: '600001', name: '单针极强', group: '单针', sig: 'A_GOLD', badge: { label: '金针', cls: 'y', desc: '单针' }, zg_clean: true, sector: { code: '881155.TI', name: '银行', regime: '多' }, mainline: { g: 'S', lb: 'S主升' }, pct: 1.8, vol_ratio: 1.2, j: 10.0, mcap_yi: 120, flow_yi: 0.8, pin: { long: 85, short: 20 }, spark: makeSpark(10.3, 10.1, 10.0) },
          { code: '600002.SH', code6: '600002', name: '单针普通', group: '单针', sig: 'A_GOLD', badge: { label: '金针', cls: 'y', desc: '单针' }, zg_clean: true, sector: { code: '881121.TI', name: '半导体', regime: '多' }, mainline: { g: 'A', lb: 'A回踩' }, pct: 0.8, vol_ratio: 1.0, j: 22.0, mcap_yi: 80, flow_yi: 0.2, pin: { long: 72, short: 33 }, spark: makeSpark(10.1, 10.0, 10.0) },
          { code: '600005.SH', code6: '600005', name: '单针缺值', group: '单针', sig: 'A_GOLD', badge: { label: '金针', cls: 'y', desc: '单针' }, zg_clean: true, sector: { code: '881105.TI', name: '煤炭', regime: '多' }, pct: 0.1, vol_ratio: 0.9, j: 15.0, mcap_yi: 450, flow_yi: 0.1, pin: null, spark: makeSpark(10.1, 10.0, 10.0) },
        ],
      },
    ],
  };

  const histSnapshots = opts.histSnapshots || {
    '2026-12-08': {
      date: '2026-12-08',
      meta: { source: 'panel_history', periods: defaultPeriods, active_date: '2026-12-08', is_latest_period: false, period_kind: 'snapshot', price_cutoff: '2026-12-10', tracking: { '600001.SH': { entry_date: '2026-12-08', entry_price: 9.0, curr_price: 10.5, since_pct: 16.67 }, '600002.SH': { entry_date: '2026-12-08', entry_price: 10.0, curr_price: 9.6, since_pct: -4.0 } } },
      stats: { hits: 2, groups: 1, scored: 2 },
      groups: [{ key: 'B1', name: 'B1', count: 2, clean_count: 2, rows: [
        { code: '600001.SH', code6: '600001', name: '龙头科技', group: 'B1', sig: 'B1_W', zg_clean: true, entry_date: '2026-12-08', entry_price: 9.0, curr_price: 10.5, since_pct: 16.67, pct: 1.5, mcap_yi: 120 },
        { code: '600002.SH', code6: '600002', name: '中军芯片', group: 'B1', sig: 'B1_Y', zg_clean: true, entry_date: '2026-12-08', entry_price: 10.0, curr_price: 9.6, since_pct: -4.0, pct: -0.8, mcap_yi: 80 },
      ] }],
    },
    '2026-12-05': {
      date: '2026-12-05',
      meta: { source: 'panel_history', periods: defaultPeriods, active_date: '2026-12-05', is_latest_period: false, period_kind: 'snapshot', price_cutoff: '2026-12-10', tracking: { '600001.SH': { entry_date: '2026-12-05', entry_price: 8.4, curr_price: 10.5, since_pct: 25.0 }, '300003.SZ': { entry_date: '2026-12-05', entry_price: 12.0, curr_price: null, since_pct: null, suspended: true } } },
      stats: { hits: 2, groups: 1, scored: 2 },
      groups: [{ key: 'B1', name: 'B1', count: 2, clean_count: 2, rows: [
        { code: '600001.SH', code6: '600001', name: '龙头科技', group: 'B1', sig: 'B1_W', zg_clean: true, entry_date: '2026-12-05', entry_price: 8.4, curr_price: 10.5, since_pct: 25.0, pct: 3.2, mcap_yi: 120 },
        { code: '300003.SZ', code6: '300003', name: '停牌算力', group: 'B1', sig: 'B1_W', zg_clean: true, entry_date: '2026-12-05', entry_price: 12.0, curr_price: null, since_pct: null, suspended: true, pct: 0.0, mcap_yi: 30 },
      ] }],
    },
  };

  const etfData = {
    ok: true, date: '2026-12-10', generated_at: '2026-12-10 16:55:00',
    cats: [{ key: '宽基', n: 2 }, { key: '行业主题', n: 2 }], stats: { rows: 4 },
    rows: [
      { code: '510300.SH', code6: '510300', name: '沪深300ETF', cat: '宽基', sub: '大盘宽基', pct: 0.8, pct_5m: 0.45, pct5: 1.5, pct20: 3.2, above_ma20: 1.4, amount_yi: 8.5, ratio: 1.2, tail30: 18.0, badges: [{ label: 'B1白', cls: 'w', desc: '白线B1' }] },
      { code: '512480.SH', code6: '512480', name: '半导体ETF', cat: '行业主题', sub: '科技芯片', pct: 2.3, pct_5m: -0.6, pct5: 4.1, pct20: 8.0, above_ma20: 3.1, amount_yi: 3.2, ratio: 1.6, tail30: 27.5, badges: [{ label: 'B2', cls: 'q', desc: '右侧加速' }] },
      { code: '159915.SZ', code6: '159915', name: '创业板ETF', cat: '宽基', sub: '成长宽基', pct: -0.4, pct_5m: null, pct5: 0.2, pct20: -1.1, above_ma20: -0.5, amount_yi: 1.1, ratio: 0.9, tail30: 15.0, badges: [] },
      { code: '515050.SH', code6: '515050', name: '5G通信ETF', cat: '行业主题', sub: '通信设备', pct: 0.3, pct_5m: 1.1, pct5: -0.5, pct20: 0.9, above_ma20: 0.2, amount_yi: 0.3, ratio: 0.8, tail30: 12.0, badges: [{ label: '砖白', cls: 'w', desc: '砖首转强' }] },
    ],
  };

  let serverPrefs = Object.assign({
    pools: ['mainboard', 'chinext', 'star', 'bse', 'st'],
    ma: { on: false, kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 },
    maBy: {}, ntype: { on: false }, pin: { on: false, longMin: 80, shortMax: 30 },
    boards: [{ code: '886069.TI', name: '人形机器人', on: true }], boardOn: true,
    sigs: {}, inds: [], cons: [], hot: { on: true }, mcap: null, mainline: 'off', zgClean: true,
    liveGroups: ['B1', 'B2', 'B3', '单针', '动能', '砖形图', '周B1'],
  }, opts.prefs || {});

  const poolItems = [];
  if (typeof opts.patchSelection === 'function') opts.patchSelection(selectionData);

  const calls = { get: [], post: [] };
  let prefsPostFail = null, prefsReadbackTamper = null, selectionHandler = opts.selectionHandler || null;
  const quotesHandler = opts.quotesHandler || (() => ({ ok: true, asof: '15:00', trade_date: '20261210', phase: 'post_close', frozen_close: true, quotes: {} }));
  const slotsList = [
    { id: 'default', name: '本机私有', kind: 'default', desc: '本机主力快照', builtin: true, runnable: false, editable: false, has_snapshot: true, snapshot_date: '2026-12-10', generated_at: '2026-12-10 18:05:00', hits: 9 },
    { id: 'public_classic', name: '通用选股', kind: 'builtin_public', desc: '通用经典公式', builtin: true, runnable: true, editable: false, has_snapshot: true, snapshot_date: '2026-12-10', generated_at: '2026-12-10 19:00:00', hits: 465 },
  ];

  const api = {
    base: '/api/p/selection',
    async get(path) {
      calls.get.push(path);
      if (path === '/api/selection') return JSON.parse(JSON.stringify(selectionHandler ? selectionHandler('') : selectionData));
      if (path.startsWith('/api/selection?date=')) {
        const dt = decodeURIComponent(path.split('date=')[1] || '');
        if (selectionHandler) return JSON.parse(JSON.stringify(selectionHandler(dt)));
        return JSON.parse(JSON.stringify(histSnapshots[dt] || selectionData));
      }
      if (path.startsWith('/api/selection?slot=')) {
        const sid = decodeURIComponent(path.split('slot=')[1] || ''), doc = JSON.parse(JSON.stringify(selectionData));
        doc.meta = Object.assign({}, doc.meta, { slot_id: sid, slot_name: sid === 'public_classic' ? '通用选股' : sid });
        return doc;
      }
      if (path === '/api/selection_slots') return { ok: true, formulas_dir: 'data/panel_v2/selection/formulas', template: 'def evaluate(bars, ctx):\n    return []\n', agent_prompt: 'prompt', slots: JSON.parse(JSON.stringify(slotsList)) };
      if (path === '/api/selection_prefs') { const doc = JSON.parse(JSON.stringify(serverPrefs)); return prefsReadbackTamper ? prefsReadbackTamper(doc) : doc; }
      if (path === '/api/selection_pool') return { date: '2026-12-10', is_current: true, group_id: 'sel_1210', keep: 5, count: poolItems.length, items: poolItems.slice(), slots: [{ date: '2026-12-10', count: poolItems.length }, { date: '2026-12-09', count: 1 }] };
      if (path.startsWith('/api/selection_pool?date=')) {
        const dt = decodeURIComponent(path.split('date=')[1] || '');
        return dt === '2026-12-09'
          ? { date: '2026-12-09', is_current: false, keep: 5, count: 1, items: [{ code: '600001.SH', name: '龙头科技', group: 'B1', added_at: '2026-12-09 18:10' }], slots: [{ date: '2026-12-10', count: poolItems.length }, { date: '2026-12-09', count: 1 }] }
          : { date: dt, is_current: true, count: poolItems.length, items: poolItems.slice(), slots: [] };
      }
      if (path === '/api/selection_etf') return JSON.parse(JSON.stringify(etfData));
      if (path === '/api/selection_live') return { meta: { generated_at: '2026-12-10 18:05:00' } };
      if (path.startsWith('/api/selection_quotes?codes=')) return JSON.parse(JSON.stringify(quotesHandler(path)));
      if (path === '/api/p/score/map') return { available: true, asof: '2026-12-10', map: { '600001': [88.5, 'S'], '600002': [78.0, 'A'], '300003': [55.0, 'C'], '600005': [42.0, 'D'] } };
      if (path === '/api/p/score/hints_map') return opts.hintsMap ? JSON.parse(JSON.stringify(opts.hintsMap)) : { available: true, asof: '2026-12-10', map: { '600001': [4, 2, [], ['板块核心'], '结构良好', '', '', 86, 1] } };
      if (path.startsWith('/api/p/score/strategy_map?strat=')) return { available: true, map: { '600001': [91.0, 2, ['主升']] } };
      if (path === '/api/p/perfect_chart/map') { if (opts.pcMapHandler) return JSON.parse(JSON.stringify(opts.pcMapHandler(path))); throw new Error('404 perfect_chart/map'); }
      if (path === '/api/p/perfect_chart/meta') return opts.pcMetaHandler ? JSON.parse(JSON.stringify(opts.pcMetaHandler(path))) : { ok: true, available: false, reason: '未生成' };
      if (path.startsWith('/api/p/perfect_chart/rows?')) return opts.pcRowsHandler ? JSON.parse(JSON.stringify(opts.pcRowsHandler(path))) : { ok: true, rows: [] };
      if (path === '/api/panic' || path === '/api/p/amv/regime' || path === '/api/p/amv/breadth') { if (opts.trafficHandler) return JSON.parse(JSON.stringify(opts.trafficHandler(path))); throw new Error('404 ' + path); }
      throw new Error('Unexpected GET ' + path);
    },
    async post(path, body) {
      calls.post.push({ path, body: JSON.parse(JSON.stringify(body == null ? {} : body)) });
      if (path === '/api/selection_prefs') { if (prefsPostFail) throw new Error(prefsPostFail); serverPrefs = Object.assign({}, serverPrefs, body); return { ok: true }; }
      if (path === '/api/selection_slots') {
        const rec = { id: body.id, name: body.name || body.id, desc: body.desc || '', kind: 'custom_python', builtin: false, runnable: true, editable: true, has_snapshot: false, code: body.code || '' };
        const idx = slotsList.findIndex((x) => x.id === body.id);
        if (idx >= 0) slotsList[idx] = rec; else slotsList.push(rec);
        return { ok: true, slot: rec, slots: JSON.parse(JSON.stringify(slotsList)) };
      }
      if (path === '/api/selection_slots/delete') { const idx = slotsList.findIndex((x) => x.id === body.id); if (idx >= 0) slotsList.splice(idx, 1); return { ok: true, deleted: body.id, slots: JSON.parse(JSON.stringify(slotsList)) }; }
      if (path === '/api/p/watchlist/add') { if (!poolItems.some((x) => x.code === body.code)) poolItems.push({ code: body.code, name: body.name || body.code, group: 'B1', added_at: '2026-12-10 12:00' }); return { ok: true }; }
      if (path === '/api/p/watchlist/remove') { const idx = poolItems.findIndex((x) => x.code === body.code); if (idx >= 0) poolItems.splice(idx, 1); return { ok: true }; }
      if (path === '/api/shell/run-script') return { ok: true, reason: 'started' };
      throw new Error('Unexpected POST ' + path);
    },
  };
  return {
    api, calls,
    setPrefsPostFail: (msg) => { prefsPostFail = msg; },
    setPrefsReadbackTamper: (fn) => { prefsReadbackTamper = fn; },
    setSelectionHandler: (fn) => { selectionHandler = fn; },
    getServerPrefs: () => serverPrefs,
  };
}
