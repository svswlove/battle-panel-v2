import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { renderModal } from '../frontend/pet_view.js';
import { renderInviteHandshakeModal } from '../frontend/invite_handshake.js';
import { renderSniperCard } from '../frontend/funnel.js';
import { CSS } from '../frontend/css.js';

const FRONTEND_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'frontend');

test('web_ai host tier renders graceful capability card without terminal commands', () => {
  const recruitHtml = renderModal({ kind: 'recruit', draftSkin: '', hostTier: 'web_ai' }, { seats: [] });
  assert.match(recruitHtml, /豆包 \/ 网页版 AI 能力说明/);
  assert.match(recruitHtml, /每日复盘/);
  assert.match(recruitHtml, /个股速问/);
  assert.match(recruitHtml, /账本导入/);
  assert.match(recruitHtml, /一键切换本机 HANA \/ Claude Code \/ Codex/);
  assert.doesNotMatch(recruitHtml, /<form[^>]*data-aa-recruit-form/);
  assert.doesNotMatch(recruitHtml, /arena_client\.py/);

  const hsHtml = renderInviteHandshakeModal({
    kind: 'invite-handshake', mode: 'invite', stage: 'waiting', hostTier: 'web_ai',
    invite: { invite_id: 'inv_1', agent_id: 'doubao', name: '豆包' }, text: 'SHOULD_HIDE',
  });
  assert.match(hsHtml, /豆包 \/ 网页版 AI 能力说明/);
  assert.doesNotMatch(hsHtml, /<textarea/);
  assert.doesNotMatch(hsHtml, /SHOULD_HIDE/);

  const sniperHtml = renderSniperCard({ seat: { agent_id: 'p1' }, wake_rules: [], sentinel: {} }, { hostTier: 'web_ai' });
  assert.match(sniperHtml, /豆包 \/ 网页版 AI 能力说明/);
  assert.match(sniperHtml, /一键切换本机 HANA \/ Claude Code \/ Codex/);
});

test('local_manual host tier keeps manual onboarding and disables auto wake toggle with reason', () => {
  const recruitHtml = renderModal({ kind: 'recruit', draftSkin: '', hostTier: 'local_manual' }, { seats: [] });
  assert.match(recruitHtml, /data-aa-recruit-form/);
  assert.match(recruitHtml, /id="aa-recruit-wake-toggle"[^>]*disabled/);
  assert.match(recruitHtml, /session_wake/);
  assert.match(recruitHtml, /手动报到与复制道场\/战役指令/);
  assert.match(recruitHtml, /readonly_companion/);

  const sniperHtml = renderSniperCard({ seat: { agent_id: 'wb1' }, wake_rules: [], sentinel: {} }, { hostTier: 'local_manual' });
  assert.match(sniperHtml, /id="aa-sentinel-wake-toggle"[^>]*disabled/);
  assert.match(sniperHtml, /aria-describedby="aa-sentinel-wake-hint"/);
});

test('host_guard.js and css.js contain zero raw color literals', () => {
  const hgSrc = fs.readFileSync(path.join(FRONTEND_DIR, 'host_guard.js'), 'utf8');
  assert.doesNotMatch(hgSrc, /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/);
  assert.doesNotMatch(CSS, /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/);
});
