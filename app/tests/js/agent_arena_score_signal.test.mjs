// app/tests/js/agent_arena_score_signal.test.mjs · 零 LLM K线评分/排雷信号分歧气泡单测
import test from 'node:test';
if (typeof globalThis.CustomEvent !== 'function') {
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; this.bubbles = Boolean(init.bubbles); }
  };
}
import assert from 'node:assert/strict';

import {
  HANDOFF_MAX_CHARS,
  KLINE_SCORE_SIGNAL_EVENT as CONSUMER_EVENT,
  SCORE_SIGNAL_COOLDOWN_MS,
  SCORE_SIGNAL_DWELL_MS,
  capHandoffPrompt,
  createScoreSignalGate,
  evaluateScoreSignal,
} from '../../plugins/agent_arena/frontend/companion_score_signal.js';
import {
  COMPANION_MOOD_CSS,
  renderScoreSignalBubbleHtml,
} from '../../plugins/agent_arena/frontend/companion_clash.js';
import {
  KLINE_SCORE_SIGNAL_EVENT as PRODUCER_EVENT,
  buildScoreModel,
  emitKlineScoreSignals,
} from '../../plugins/kline/frontend/v2/drawer_score.js';

function makeFakeClock() {
  let now = 1000;
  let nextId = 1;
  const timers = new Map();
  return {
    nowFn: () => now,
    advance: (ms) => {
      now += ms;
      for (const [id, t] of [...timers.entries()]) {
        if (t.at <= now) { timers.delete(id); t.fn(); }
      }
    },
    setTimer: (fn, ms) => { const id = nextId++; timers.set(id, { at: now + ms, fn }); return id; },
    clearTimer: (id) => { timers.delete(id); },
    pendingCount: () => timers.size,
  };
}

test('event name matches between K-line producer and agent_arena consumer', () => {
  assert.equal(PRODUCER_EVENT, 'panel:kline-score-signals');
  assert.equal(CONSUMER_EVENT, PRODUCER_EVENT);
  assert.equal(SCORE_SIGNAL_DWELL_MS, 1500);
  assert.equal(SCORE_SIGNAL_COOLDOWN_MS, 600000);
  assert.equal(HANDOFF_MAX_CHARS, 260);
});

test('bull + risk contradiction triggers clash with hard numeric/tag anchors', () => {
  const sig1 = evaluateScoreSignal({
    code: '600519.SH', name: '贵州茅台', asof: '2026-12-18',
    score: 82.4, grade: 'A', mainlineGrade: 'B', pinch: 'head', coolRem: 0,
    hasBad: false, badAlerts: [], warnAlerts: [], highlights: ['流畅中军'],
  }, { currentCode: '600519.SH' });
  assert.ok(sig1);
  assert.equal(sig1.kind_label, '信号分歧');
  assert.equal(sig1.text, 'v6 82 vs 冲刺防A杀');
  assert.ok(sig1.handoffPrompt.length <= HANDOFF_MAX_CHARS);
  assert.ok(sig1.handoffPrompt.includes('600519.SH'));

  const sig2 = evaluateScoreSignal({
    code: '300750.SZ', name: '宁德时代', asof: '2026-12-18',
    score: 68, grade: 'B', mainlineGrade: 'A', pinch: '', coolRem: 2,
    hasBad: false, badAlerts: [], warnAlerts: [], highlights: [],
  }, { currentCode: '300750.SZ' });
  assert.ok(sig2);
  assert.equal(sig2.text, '主线A vs 冷却剩2天');

  const sigHold = evaluateScoreSignal({
    code: '000001.SZ', name: '平安银行', asof: '2026-12-18',
    score: 52, grade: 'C', mainlineGrade: 'D', pinch: 'red', coolRem: 0,
    hasBad: true, badAlerts: ['商誉减值雷'], warnAlerts: [], highlights: [],
  }, { currentCode: '000001.SZ', heldCodes: [{ ts_code: '000001.SZ', pnl_pct: -3.2 }] });
  assert.ok(sigHold);
  assert.equal(sigHold.kind_label, '风险提示');
  assert.equal(sigHold.toneCls, 'is-bad');
  assert.equal(sigHold.isHoldingAlert, true);
  assert.ok(sigHold.handoffPrompt.includes('-3.2%'));
});

test('agreeing, weak, or non-contradictory signals stay silent', () => {
  assert.equal(evaluateScoreSignal({
    code: '600519.SH', score: 85, grade: 'A', mainlineGrade: 'S',
    pinch: 'core', coolRem: 0, hasBad: false, badAlerts: [], warnAlerts: [], highlights: ['板块核心'],
  }, { currentCode: '600519.SH' }), null);

  assert.equal(evaluateScoreSignal({
    code: '600519.SH', score: 58, grade: 'C', mainlineGrade: 'C',
    pinch: 'head', coolRem: 0, hasBad: false, badAlerts: [], warnAlerts: [], highlights: [],
  }, { currentCode: '600519.SH' }), null);

  assert.equal(evaluateScoreSignal({
    code: '600519.SH', score: 85, grade: 'A', mainlineGrade: 'S',
    pinch: 'core', coolRem: 0, hasBad: false, badAlerts: [], warnAlerts: [], highlights: [],
  }, { currentCode: '000001.SZ' }), null);
});

test('isReplay and blindMode fence emission and clear active signal immediately', () => {
  const dispatched = [];
  const fakeWin = { dispatchEvent: (ev) => dispatched.push(ev) };
  const model = buildScoreModel('600519.SH', {
    asof: '2026-12-18',
    hit: ['600519.SH', 2, [['bad', '业绩变脸']], ['流畅中军'], '测试', 84.5, 'A', 90, 1, 'head'],
    card: { sector_mainline_grade: 'A', sector_mainline_label: 'A主线', v6: { p02_s1_cool_rem: 2 } },
  });
  assert.ok(model);
  assert.equal(model.pinchKey, 'head');

  emitKlineScoreSignals(fakeWin, model, { isReplay: true, name: '贵州茅台' });
  assert.equal(dispatched.length, 1);
  assert.equal(dispatched[0].type, PRODUCER_EVENT);
  assert.equal(dispatched[0].detail.cleared, true);
  assert.equal(dispatched[0].detail.isReplay, true);
  assert.equal(dispatched[0].detail.code, '');
  assert.equal('score' in dispatched[0].detail, false);

  assert.equal(evaluateScoreSignal({
    code: '600519.SH', score: 88, mainlineGrade: 'S', pinch: 'head', hasBad: true, badAlerts: ['雷'],
  }, { currentCode: '600519.SH', isReplay: true }), null);
  assert.equal(evaluateScoreSignal({
    code: '600519.SH', score: 88, mainlineGrade: 'S', pinch: 'head', hasBad: true, badAlerts: ['雷'], blindMode: true,
  }, { currentCode: '600519.SH' }), null);
});

test('gate enforces 1500ms dwell, stale seq drop, cooldown dedupe, and clear on replay', () => {
  const clk = makeFakeClock();
  let curCode = '600519.SH';
  let isReplay = false;
  let blindMode = false;
  let arenaDisabled = false;
  const shown = [];
  let clears = 0;
  const gate = createScoreSignalGate({
    nowFn: clk.nowFn, setTimer: clk.setTimer, clearTimer: clk.clearTimer,
    getContext: () => ({ currentCode: curCode, isReplay, blindMode, arenaDisabled }),
    onSignal: (s) => shown.push(s),
    onClear: () => { clears += 1; },
  });

  const base = { code: '600519.SH', name: '茅台', asof: '2026-12-18', score: 82, grade: 'A', mainlineGrade: 'A', pinch: 'head', hasBad: false, badAlerts: [], coolRem: 0 };
  gate.handleEvent({ detail: { ...base, seq: 10 } });
  clk.advance(1499);
  assert.equal(shown.length, 0);
  clk.advance(1);
  assert.equal(shown.length, 1);

  // Stale seq dropped
  assert.equal(gate.handleEvent({ detail: { ...base, seq: 9, pinch: 'red', hasBad: true, badAlerts: ['新雷'] } }), false);
  clk.advance(1600);
  assert.equal(shown.length, 1);

  // Same conflict signature within 10-min cooldown deduped
  assert.equal(gate.handleEvent({ detail: { ...base, seq: 11 } }), false);
  clk.advance(1600);
  assert.equal(shown.length, 1);

  // Replay event clears immediately
  gate.handleEvent({ detail: { seq: 12, cleared: true, isReplay: true, code: '' } });
  assert.equal(clears, 1);
  assert.equal(gate.getActive(), null);

  // After cooldown passes, same signal may appear again after 1500ms dwell
  clk.advance(SCORE_SIGNAL_COOLDOWN_MS + 10);
  assert.equal(gate.handleEvent({ detail: { ...base, seq: 13 } }), true);
  clk.advance(1499);
  assert.equal(shown.length, 1);
  clk.advance(1);
  assert.equal(shown.length, 2);

  // Switching stock before dwell cancels pending signal
  curCode = '300750.SZ';
  gate.handleEvent({ detail: { ...base, seq: 14, code: '600519.SH' } });
  clk.advance(1600);
  assert.equal(shown.length, 2);

  // Entering blindMode or replay before dwell cancels pending signal
  curCode = '600519.SH';
  clk.advance(SCORE_SIGNAL_COOLDOWN_MS + 10);
  assert.equal(gate.handleEvent({ detail: { ...base, seq: 15 } }), true);
  blindMode = true;
  clk.advance(1600);
  assert.equal(shown.length, 2);
  blindMode = false;

  assert.equal(gate.handleEvent({ detail: { ...base, seq: 16 } }), true);
  isReplay = true;
  clk.advance(1600);
  assert.equal(shown.length, 2);
  isReplay = false;

  // Disabling pet before dwell cancels pending signal
  assert.equal(gate.handleEvent({ detail: { ...base, seq: 17 } }), true);
  arenaDisabled = true;
  clk.advance(1600);
  assert.equal(shown.length, 2);
  gate.destroy();
});

test('handoff prompt is strictly capped <= 260 chars and bubble renders theme-clean HTML', () => {
  const longText = `请看 600519.SH ${'超长标签'.repeat(90)}`;
  const capped = capHandoffPrompt(longText);
  assert.equal(capped.length, HANDOFF_MAX_CHARS);
  assert.ok(capped.endsWith('…'));

  const html = renderScoreSignalBubbleHtml({
    code: '600519.SH', name: '贵州茅台', asof: '2026-12-18',
    icon: '⚡', kind_label: '信号分歧', toneCls: 'is-warn',
    text: 'v6 82 vs 冲刺防A杀', isReplay: false, blindMode: false,
  }, 'is-tc-amber');
  assert.match(html, /信号分歧/);
  assert.match(html, /v6 82 vs 冲刺防A杀/);
  assert.match(html, /data-cp-act="ask-score-signal"/);
  assert.match(html, /data-cp-act="dismiss-score-signal"/);
  assert.equal(renderScoreSignalBubbleHtml({ code: '600519.SH', text: 'x', isReplay: true }), '');

  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(COMPANION_MOOD_CSS), false);
  assert.equal(/rgba?\s*\(|hsla?\s*\(/i.test(COMPANION_MOOD_CSS), false);
  assert.equal(COMPANION_MOOD_CSS.includes('::-webkit-scrollbar'), false);
  const zVals = [...COMPANION_MOOD_CSS.matchAll(/z-index\s*:\s*(\d+)/g)].map((m) => Number(m[1]));
  assert.ok(zVals.every((z) => z <= 200));
});
