import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = join(dirname(dirname(HERE)), 'web');
const read = (f) => readFileSync(join(WEB, f), 'utf-8');

test('shell AI frontend files contain no retired API-key endpoints', () => {
  const retired = ['/api/ai/config', '/api/ai/test', '/api/ai/models', '/api/ai/recognize', '/api/ai/review/generate', '/api/ai/ask/stream'];
  for (const name of ['shell.html', 'shell_ai.js', 'shell_ai_settings.js', 'shell_ai_drawer.js', 'shell_ledger.js']) {
    const src = read(name);
    for (const ep of retired) {
      assert.equal(src.includes(ep), false, `${name} must not reference retired endpoint ${ep}`);
    }
  }
});

test('shell AI bridge wires new host/run endpoints, review event, and theme guards', () => {
  const html = read('shell.html');
  assert.match(html, /AI 协作宿主（免 API Key）/);
  assert.equal(html.includes('id="ai-api-key"'), false);
  assert.match(html, /id="ai-mcp-url"/);

  const settings = read('shell_ai_settings.js');
  assert.match(settings, /\/api\/ai\/hosts/);
  assert.match(settings, /\/api\/ai\/hosts\/select/);
  assert.match(settings, /panel:ai-hosts-updated/);

  const workshop = read('shell_ai.js');
  assert.match(workshop, /\/api\/ai\/runs/);
  assert.match(workshop, /\/commit/);
  assert.match(workshop, /\/cancel/);
  assert.match(workshop, /panel:review-generated/);
  assert.equal(workshop.includes('API 一键生成'), false);

  const drawer = read('shell_ai_drawer.js');
  assert.match(drawer, /\/api\/ai\/ask\/prompt/);
  assert.match(drawer, /snapshot_preview/);
  assert.match(drawer, /data-open-kline/);

  const ledger = read('shell_ledger.js');
  assert.match(ledger, /复制提示词给外部 AI 识图/);
  assert.match(ledger, /本地识股 \/ OCR（免 AI）/);

  const css = read('shell_ai_drawer.css');
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/);
  assert.doesNotMatch(css, /\b(?:rgba?|hsla?)\s*\(/);
  assert.equal(css.includes('::-webkit-scrollbar'), false);
});
