import test from 'node:test';
import assert from 'node:assert/strict';

import {
  computeRadarGeometry,
  normalizePetProfile,
  renderPetRadarSvg,
  renderPetStrengthSection,
} from '../../plugins/agent_arena/frontend/pet_strength_view.js';
import { renderPetSoulCard } from '../../plugins/agent_arena/frontend/pet_view.js';
import { CSS } from '../../plugins/agent_arena/frontend/css.js';

test('normalizePetProfile falls back cleanly on missing or mismatched pet data', () => {
  const empty = normalizePetProfile(null, { agent_id: 'new_cat', name: '萌新猫' });
  assert.equal(empty.agentId, 'new_cat');
  assert.equal(empty.hasData, false);
  assert.equal(empty.xpLevel.level, 1);
  assert.equal(empty.xpLevel.title, '见习猫');
  assert.equal(empty.xpLevel.xp, 0);
  assert.deepEqual(
    empty.strength.dimensions.map((d) => [d.key, d.label, d.score]),
    [
      ['offense', '进攻', 50],
      ['defense', '防守', 50],
      ['discipline', '纪律', 50],
      ['sharpness', '敏锐', 50],
      ['diligence', '勤奋', 0],
    ],
  );

  // 防串扰：若传入另一只宠物的 profile，应安全回退为中性占位而非误渲染他宠分数，且 agentId 严格归属当前席位
  const mismatched = normalizePetProfile(
    { agent_id: 'other_cat', has_data: true, xp_level: { level: 12, title: '操盘老手', xp: 7000 } },
    { agent_id: 'new_cat', name: '萌新猫' },
  );
  assert.equal(mismatched.agentId, 'new_cat');
  assert.equal(mismatched.xpLevel.level, 1);
  assert.equal(mismatched.xpLevel.title, '见习猫');
  assert.equal(mismatched.hasData, false);
  const mismatchHtml = renderPetStrengthSection(
    { agent_id: 'other_cat', has_data: true, xp_level: { level: 12, title: '操盘老手', xp: 7000 } },
    { agent_id: 'new_cat', name: '萌新猫' },
  );
  assert.match(mismatchHtml, /data-aa-pet-strength="new_cat"/);
  assert.equal(mismatchHtml.includes('other_cat'), false);
});

test('computeRadarGeometry and renderPetRadarSvg output 5D token-only SVG without raw colors', () => {
  const dims = [
    { key: 'offense', label: '进攻', score: 82.5 },
    { key: 'defense', label: '防守', score: 74.0 },
    { key: 'discipline', label: '纪律', score: 68.5 },
    { key: 'sharpness', label: '敏锐', score: 61.0 },
    { key: 'diligence', label: '勤奋', score: 90.0 },
  ];
  const geom = computeRadarGeometry(dims);
  assert.equal(geom.rings.length, 4);
  assert.equal(geom.axes.length, 5);
  assert.equal(geom.polygonPoints.split(' ').length, 5);

  const svg = renderPetRadarSvg(dims, { petName: '狙击猫', hasData: true });
  assert.match(svg, /role="img"/);
  assert.match(svg, /进攻/);
  assert.match(svg, /防守/);
  assert.match(svg, /纪律/);
  assert.match(svg, /敏锐/);
  assert.match(svg, /勤奋/);
  assert.equal(/#[0-9a-fA-F]{3,6}|rgba?\(|hsla?\(/.test(svg), false);
});

test('renderPetSoulCard renders level badge, XP bar, 5D radar, tags, verdict, and isolates multi-pet cards', () => {
  const stateA = {
    seat: { agent_id: 'cat_a', name: '稳健猫', style_profile: 'value', theme_color: 'cobalt', ap: { daily_budget: 8, used_today: 2, remaining: 6 } },
    mood: { emoji: '🎯', label: '冷静蹲草', diary: '严守 1R 纪律。' },
    account: { equity: 560000, cash: 560000, return_pct: 12.0, positions: [] },
    pet_profile: {
      agent_id: 'cat_a',
      has_data: true,
      xp_level: { xp: 480, level: 3, title: '盘感新星', next_level_xp: 600, progress_pct: 60.0, squad_bonus_applied: true },
      strength: {
        radar: { offense: 76.0, defense: 88.0, discipline: 80.5, sharpness: 68.0, diligence: 55.0 },
        dimensions: [
          { key: 'offense', label: '进攻', score: 76.0 },
          { key: 'defense', label: '防守', score: 88.0 },
          { key: 'discipline', label: '纪律', score: 80.5 },
          { key: 'sharpness', label: '敏锐', score: 68.0 },
          { key: 'diligence', label: '勤奋', score: 55.0 },
        ],
        overall_score: 76.8,
        tags: ['攻守兼备 · 六边形战士', '纪律严明 · 知行合一'],
        verdict: '攻守均衡 · 战力在线',
        meta: { closed_trades: 12, small_sample: false },
      },
    },
  };

  const stateB = {
    seat: { agent_id: 'cat_b', name: '手痒猫', style_profile: 'short_term', theme_color: 'coral', ap: { daily_budget: 8, used_today: 5, remaining: 3 } },
    mood: { emoji: '😤', label: '上头警戒', diary: '今天手太痒了。' },
    account: { equity: 445000, cash: 445000, return_pct: -11.0, positions: [] },
    pet_profile: {
      agent_id: 'cat_b',
      has_data: true,
      xp_level: { xp: 1650, level: 6, title: '稳健狙击手', next_level_xp: 2100, progress_pct: 25.0, squad_bonus_applied: false },
      strength: {
        radar: { offense: 26.0, defense: 38.0, discipline: 42.0, sharpness: 48.0, diligence: 86.0 },
        dimensions: [
          { key: 'offense', label: '进攻', score: 26.0 },
          { key: 'defense', label: '防守', score: 38.0 },
          { key: 'discipline', label: '纪律', score: 42.0 },
          { key: 'sharpness', label: '敏锐', score: 48.0 },
          { key: 'diligence', label: '勤奋', score: 86.0 },
        ],
        overall_score: 42.3,
        tags: ['手痒劳模 · 越忙越亏'],
        verdict: '勤奋拉满 · 收益偏弱',
        meta: { closed_trades: 18, small_sample: false },
      },
    },
  };

  const htmlA = renderPetSoulCard(stateA);
  const htmlB = renderPetSoulCard(stateB);

  assert.match(htmlA, /Lv\.3/);
  assert.match(htmlA, /盘感新星/);
  assert.match(htmlA, /组队\+20%/);
  assert.match(htmlA, /XP 480 \/ 600/);
  assert.match(htmlA, /攻守兼备 · 六边形战士/);
  assert.match(htmlA, /攻守均衡 · 战力在线/);
  assert.equal(htmlA.includes('手痒劳模 · 越忙越亏'), false);

  assert.match(htmlB, /Lv\.6/);
  assert.match(htmlB, /稳健狙击手/);
  assert.match(htmlB, /手痒劳模 · 越忙越亏/);
  assert.match(htmlB, /勤奋拉满 · 收益偏弱/);
  assert.equal(htmlB.includes('攻守兼备 · 六边形战士'), false);

  // 无数据干净占位不报错
  const placeholderHtml = renderPetStrengthSection(null, { agent_id: 'cat_c', name: '空白猫' });
  assert.match(placeholderHtml, /Lv\.1/);
  assert.match(placeholderHtml, /待累积实战记录/);
  assert.match(placeholderHtml, /is-placeholder/);

  // 畸形标签/评价 XSS 转义防护
  const xssHtml = renderPetStrengthSection(
    {
      agent_id: 'cat_x',
      has_data: true,
      xp_level: { xp: 120, level: 2, title: '<script>x</script>', next_level_xp: 300, progress_pct: 10 },
      strength: {
        radar: { offense: 60, defense: 60, discipline: 60, sharpness: 60, diligence: 60 },
        tags: ['<img src=x onerror=alert(1)>'],
        verdict: '<svg onload=alert(1)>',
      },
    },
    { agent_id: 'cat_x', name: '<b>猫</b>' },
  );
  assert.equal(xssHtml.includes('<script>'), false);
  assert.equal(xssHtml.includes('<img '), false);
  assert.equal(xssHtml.includes('<svg onload='), false);
  assert.match(xssHtml, /&lt;script&gt;x&lt;\/script&gt;/);

  // CSS 样式严守零裸色值
  assert.equal(/#[0-9a-fA-F]{3,6}|rgba?\(|hsla?\(/.test(CSS), false);
});
