// app/tests/js/agent_arena_s3b_visual.test.mjs · 战袍主题色、16×16 像素头像与多宠同图 K 线标记 Node 单测
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  cssVarOfThemeColor,
  drawPixelAvatarOnCanvas,
  renderPixelAvatarSvg,
  renderProfileModal,
  resolveThemeColorId,
  themeColorClass,
} from '../../plugins/agent_arena/frontend/pixel_avatar.js?v=0.5.0';

import {
  createArenaMarksPrimitive,
  matchArenaMarksToBars,
  resolvePetCanvasColor,
} from '../../plugins/kline/frontend/v2/arena_marks.js?v=0.9.72';

import {
  renderModal,
  renderPetSoulCard,
  renderTopbar,
} from '../../plugins/agent_arena/frontend/pet_view.js?v=0.5.0';

import {
  renderDerbyWorkspace,
} from '../../plugins/agent_arena/frontend/derby_view.js?v=0.5.0';

import {
  renderSniperCard,
} from '../../plugins/agent_arena/frontend/funnel.js?v=0.5.0';

import {
  CSS as ARENA_CSS,
} from '../../plugins/agent_arena/frontend/css.js?v=0.5.0';

test('pixel_avatar renders crisp 16x16 SVG, Canvas blocks, and profile modal without raw colors', () => {
  assert.equal(resolveThemeColorId('cyan'), 'cyan');
  assert.equal(cssVarOfThemeColor('amber'), '--warn');
  assert.equal(themeColorClass('violet'), 'is-tc-violet');

  const svg = renderPixelAvatarSvg(null, 'amber', { size: 24 });
  assert.ok(svg.includes('viewBox="0 0 16 16"'));
  assert.ok(svg.includes('is-tc-amber'));
  assert.ok(svg.includes('class="px-P"'));
  assert.equal(/#[0-9a-fA-F]{3,8}/.test(svg), false);

  let rects = 0;
  const fakeCtx = { fillStyle: '', fillRect: () => { rects += 1; } };
  drawPixelAvatarOnCanvas(fakeCtx, null, 10, 20, 16, { primary: 'var(--warn)' });
  assert.ok(rects > 10);

  const modalHtml = renderProfileModal({ kind: 'profile' }, {
    seat: { agent_id: 'cat1', name: '小乔', theme_color: 'amber', avatar: { preset: 'pixel_cat' } },
    theme_colors: [
      { id: 'amber', label: '琥珀金', available: true, occupied_by: null },
      { id: 'cyan', label: '赛博青', available: false, occupied_by: { agent_id: 'fox2', name: '周瑜' } },
    ],
    avatar_presets: [{ id: 'pixel_cat', label: '像素战猫', rows: Array(16).fill('..PPPPPPPPPPPP..') }],
  });
  assert.ok(modalHtml.includes('琥珀金'));
  assert.ok(modalHtml.includes('周瑜占用'));
  assert.ok(modalHtml.includes('data-aa-profile-form'));
});

test('arena_marks matches daily & minute bars, stacks same-bar multi-pet marks, and hit-tests flags + 1R stop lines', () => {
  const bars = [
    { time: 1, t8: '20261216', low: 58.0, high: 61.0 },
    { time: 2, t8: '20261217', low: 60.0, high: 64.5 },
  ];
  const marks = [
    { agent_id: 'a1', name: '小乔', theme_color: 'amber', side: 'BUY', trade_date: '20261217', time_hm: '09:35', price: 61.2 },
    { agent_id: 'a2', name: '周瑜', theme_color: 'cyan', side: 'BUY', trade_date: '20261217', time_hm: '10:10', price: 61.8 },
    { agent_id: 'a3', name: '陆逊', theme_color: 'coral', side: 'SELL', trade_date: '20261217', time_hm: '14:40', price: 64.0 },
  ];
  const pts = matchArenaMarksToBars(marks, bars);
  assert.equal(pts.length, 3);
  assert.equal(pts[0].slot, 0);
  assert.equal(pts[1].slot, 1, 'second BUY on same bar must stack vertically at slot=1');
  assert.equal(pts[2].isBuy, false);
  assert.equal(pts[2].slot, 0);

  // Minute bar matching
  const minBars = [
    { time: 101, t8: '202612170945', low: 60.5, high: 61.5 },
    { time: 102, t8: '202612171015', low: 61.2, high: 62.2 },
  ];
  const minPts = matchArenaMarksToBars([marks[1]], minBars);
  assert.equal(minPts.length, 1);
  assert.equal(minPts[0].time, 102);

  // Primitive draw & hitTest
  const pal = { warn: 'W_COL', cyan: 'C_COL', up: 'U_COL', card: 'CARD', card2: 'CARD2', bg: 'BG', fgStrong: 'FG', mfOrange: 'ORG', accent: 'ACC' };
  assert.equal(resolvePetCanvasColor(pal, 'amber'), 'W_COL');
  assert.equal(resolvePetCanvasColor(pal, 'cyan'), 'C_COL');

  const prim = createArenaMarksPrimitive({
    enabled: true,
    palette: pal,
    points: pts,
    stopLines: [{ agent_id: 'a1', name: '小乔', theme_color: 'amber', stop_loss_1r: 58.5, qty: 1000 }],
  });
  prim.attached({
    chart: { timeScale: () => ({ timeToCoordinate: (t) => (t === 2 ? 200 : 100) }) },
    series: { priceToCoordinate: (p) => 300 - (p - 55) * 10 },
    requestUpdate: () => {},
  });
  const noop = () => {};
  const fakeCtx = {
    save: noop, restore: noop, beginPath: noop, moveTo: noop, lineTo: noop, closePath: noop,
    stroke: noop, fill: noop, rect: noop, fillRect: noop, fillText: noop, setLineDash: noop,
    measureText: (s) => ({ width: s.length * 6 }), globalAlpha: 1,
  };
  prim.paneViews()[0].renderer().draw({
    useBitmapCoordinateSpace(fn) {
      fn({ context: fakeCtx, bitmapSize: { width: 600, height: 400 }, horizontalPixelRatio: 1, verticalPixelRatio: 1 });
    },
  });
  const boxes = prim.getState().screenBoxes;
  assert.equal(boxes.length, 4, '3 trade flags + 1 stop-loss right pill');
  const firstBox = boxes.find((b) => b.kind === 'mark' && b.item.agent_id === 'a1');
  const hit = prim.hitTest((firstBox.x0 + firstBox.x1) / 2, (firstBox.y0 + firstBox.y1) / 2);
  assert.ok(hit && hit.hits.length >= 1);
});

test('pet_view renders S3-C 3-tier onboarding_mode recruit selector and Soul Card onboarding/capability badges', () => {
  const recruitHtml = renderModal({ kind: 'recruit' });
  assert.ok(recruitHtml.includes('name="onboarding_mode"'));
  assert.ok(recruitHtml.includes('value="novice"'));
  assert.ok(recruitHtml.includes('value="autonomous"'));

  const soulHtml = renderPetSoulCard({
    seat: {
      agent_id: 'coder_cat',
      name: '脚本量化猫',
      sim_uid: 'arena_coder_cat',
      theme_color: 'cyan',
      theme_color_label: '赛博青',
      onboarding: { badge: '🎓 新手营已通关', completed_stages: ['drill_order', 'drill_cond', 'drill_wake', 'drill_script'], total_stages: 4 },
      capabilities: { tags: ['🐍 Python脚本', '📊 自研量化'] },
    },
    mood: { emoji: '😼', label: '冷静', diary: '盘中二次确认中' },
    mcp_port: 8819,
  });
  assert.ok(soulHtml.includes('🎓 新手营已通关'));
  assert.ok(soulHtml.includes('🐍 Python脚本'));
  assert.ok(soulHtml.includes('📊 自研量化'));

  // S3-D + v0.5.3: 顶栏四态胶囊、去运维化菜单、原会话续聊展示与 .aa-field 输入框防撑高回归测试
  const activeSeat = {
    agent_id: 'coder_cat',
    name: '脚本量化猫',
    status: 'ONLINE',
    session_epoch: 2,
    style_profile: 'balanced',
    theme_color: 'cyan',
    session_binding: { state: 'BOUND', label: '🔒 原会话自动续聊（HANA · 小乔）' },
  };
  const topOnline = renderTopbar({ active_agent_id: 'coder_cat', seats: [activeSeat], seat: activeSeat });
  assert.ok(topOnline.includes('🟢 自动参战中'));
  assert.ok(topOnline.includes('data-aa-act="toggle-pause-seat"'));
  assert.ok(topOnline.includes('⏸ 暂停休战'));
  assert.ok(topOnline.includes('🔄 换新会话接续'));
  assert.ok(topOnline.includes('data-aa-act="open-delete-seat"'));
  assert.equal(topOnline.includes('open-wake-config'), false);

  const lostSeat = { ...activeSeat, session_binding: { state: 'LOST', label: '⚠️ 会话待接续' } };
  const topLost = renderTopbar({ active_agent_id: 'coder_cat', seats: [lostSeat], seat: lostSeat });
  assert.ok(topLost.includes('⚠️ 会话待接续'));
  assert.ok(topLost.includes('data-aa-act="copy-resume"'));

  const pausedSeat = { ...activeSeat, status: 'PAUSED' };
  const topPaused = renderTopbar({ active_agent_id: 'coder_cat', seats: [pausedSeat], seat: pausedSeat });
  assert.ok(topPaused.includes('▶ 恢复参战'));
  assert.ok(topPaused.includes('休战省流中'));

  const sniperHtml = renderSniperCard({
    wake_rules: [{ rule_id: 'r1', type: 'price_below', ts_code: '600030.SH', threshold: 24.5, enabled: true }],
    wake_inbox: [{ id: 'wk_1', summary: '旧唤醒记录不应再渲染人工复制按钮', read: false }],
    sentinel: { state_label: '内置哨兵自动巡检中', tone: 'online', age_sec: 5, hits_today: 1, wake_channel_label: '🔒 原会话自动续聊（HANA · 小乔）' },
  });
  assert.ok(sniperHtml.includes('🔒 原会话自动续聊（HANA · 小乔）'));
  assert.equal(sniperHtml.includes('data-aa-copy-wake'), false);
  assert.equal(sniperHtml.includes('open-wake-config'), false);

  assert.ok(ARENA_CSS.includes('.aa-field .aa-input,.aa-field .aa-sel{flex:0 0 auto;width:100%}'));

  const derbyHtml = renderDerbyWorkspace(
    { seats: [activeSeat, { ...pausedSeat, agent_id: 'lazy_cat', name: '休战猫' }] },
    {
      scope: 'live',
      leaderboard: [
        { rank: 1, agent_id: 'coder_cat', name: '脚本量化猫', status: 'ONLINE', participating: true, equity: 102000, return_pct: 2.0 },
        { rank: 2, agent_id: 'lazy_cat', name: '休战猫', status: 'PAUSED', participating: true, equity: 100000, return_pct: 0.0 },
      ],
    },
  );
  assert.ok(derbyHtml.includes('⏸ 休战'));
  assert.ok(derbyHtml.includes('▶ 恢复'));
  assert.ok(derbyHtml.includes('data-aa-act="open-delete-seat"'));

  const delModal = renderModal({ kind: 'delete-seat', agentId: 'coder_cat', seatName: '脚本量化猫' });
  assert.ok(delModal.includes('data-aa-delete-seat-form'));
  assert.ok(delModal.includes('⏸ 改为暂停休战'));
  assert.ok(delModal.includes('name="archive_ledger"'));
});
