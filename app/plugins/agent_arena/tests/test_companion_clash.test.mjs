import assert from 'node:assert/strict';
import test from 'node:test';

import {
  COMPANION_MOOD_CSS,
  renderClashSideBubbleHtml,
  renderClashStripHtml,
} from '../frontend/companion_clash.js';
import { renderBubbleInnerHtml } from '../frontend/companion_frames.js';

const CLASH = {
  has_clash: true,
  headline: '两只宠意见不一',
  ts_code: '600036.SH',
  sides: [
    {
      agent_id: 'sniper_cat',
      name: '狙击游资猫',
      theme_color: 'rose',
      stance: 'bullish',
      stance_label: '看多',
      bubble: '持 1 仓进场',
    },
    {
      agent_id: 'trend_cat',
      name: '趋势跟随猫',
      theme_color: 'amber',
      stance: 'cautious',
      stance_label: '谨慎',
      bubble: '空仓等确认',
    },
  ],
};

const BASE_POSE = { state: 'SNIPER_WATCH', emoji: '🔭', label: '盘中蹲草中' };

function makeModel(agentId, isPrimary = false) {
  return {
    agentId,
    activeAgentId: agentId,
    isPrimary,
    menuMode: '',
    sleepingEar: false,
    activeBubble: null,
    scoreSignal: null,
    socialBubble: null,
    hintToast: null,
    snapshot: {
      seat: { agent_id: agentId, name: agentId === 'sniper_cat' ? '狙击游资猫' : '趋势跟随猫' },
      companion: { clash: CLASH },
    },
  };
}

test('floating bubble renders only each pet own stance without duplicating VS cards', () => {
  const bubA = renderBubbleInnerHtml(makeModel('sniper_cat', true), BASE_POSE, 'is-rose');
  const bubB = renderBubbleInnerHtml(makeModel('trend_cat', false), BASE_POSE, 'is-amber');

  assert.match(bubA, /aa-cp-clash-strip is-solo/);
  assert.match(bubA, /狙击游资猫/);
  assert.match(bubA, /持 1 仓进场/);
  assert.match(bubA, /is-up/);
  assert.doesNotMatch(bubA, /趋势跟随猫/);
  assert.doesNotMatch(bubA, /空仓等确认/);
  assert.doesNotMatch(bubA, /aa-cp-clash-vs|>VS</);

  assert.match(bubB, /aa-cp-clash-strip is-solo/);
  assert.match(bubB, /趋势跟随猫/);
  assert.match(bubB, /空仓等确认/);
  assert.match(bubB, /is-warn/);
  assert.doesNotMatch(bubB, /狙击游资猫/);
  assert.doesNotMatch(bubB, /持 1 仓进场/);
  assert.doesNotMatch(bubB, /aa-cp-clash-vs|>VS</);

  assert.notEqual(bubA, bubB);
});

test('unmatched agent falls back to full VS strip only on primary pet', () => {
  const primaryBub = renderBubbleInnerHtml(makeModel('other_pet', true), BASE_POSE, 'is-blue');
  const secondaryBub = renderBubbleInnerHtml(makeModel('third_pet', false), BASE_POSE, 'is-teal');

  assert.match(primaryBub, /aa-cp-clash-strip"/);
  assert.match(primaryBub, /aa-cp-clash-vs/);
  assert.match(primaryBub, /狙击游资猫/);
  assert.match(primaryBub, /趋势跟随猫/);
  assert.equal(secondaryBub, '');
});

test('inside-menu renderClashStripHtml still renders both sides with VS', () => {
  const html = renderClashStripHtml(CLASH, 'sniper_cat');
  assert.match(html, /狙击游资猫/);
  assert.match(html, /趋势跟随猫/);
  assert.match(html, /aa-cp-clash-vs/);
  assert.match(html, />VS</);
  assert.match(html, /data-cp-clash-agent="sniper_cat"/);
  assert.match(html, /data-cp-clash-agent="trend_cat"/);
  assert.match(html, /is-active/);
});

test('renderClashSideBubbleHtml handles inactive or incomplete clash safely', () => {
  assert.equal(renderClashSideBubbleHtml(null, 'sniper_cat', true), '');
  assert.equal(renderClashSideBubbleHtml({ has_clash: false, sides: CLASH.sides }, 'sniper_cat', true), '');
  assert.equal(renderClashSideBubbleHtml({ has_clash: true, sides: [CLASH.sides[0]] }, 'sniper_cat', true), '');
});

test('COMPANION_MOOD_CSS contains no naked hex/rgb/rgba colors', () => {
  assert.doesNotMatch(COMPANION_MOOD_CSS, /#[0-9a-fA-F]{3,8}\b|rgba?\(/);
});
