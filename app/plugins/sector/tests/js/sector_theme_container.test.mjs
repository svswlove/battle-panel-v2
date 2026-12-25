// sector 字阶接通、T4/T6 主题旧债清零与 .sec-stage 安全容器查询离线单测
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { CARD_CSS } from '../../frontend/legacy.css.js';
import { ML_V3_CSS } from '../../frontend/mainline_v3.js';
import { ML_CSS } from '../../frontend/mainline_view.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const FE_DIR = join(dirname(dirname(HERE)), 'frontend');

test('sector 全量 CSS 改用 rem 相对字阶且零 <0.6875rem(11px) 超微字号', () => {
  for (const [name, css] of [['legacy.css.js', CARD_CSS], ['mainline_v3.js', ML_V3_CSS], ['mainline_view.js', ML_CSS]]) {
    const pxFonts = css.match(/font-size\s*:\s*[0-9.]+px/gi) || [];
    assert.deepEqual(pxFonts, [], `${name} 不得残留固定像素 font-size: ${pxFonts.join(', ')}`);
    for (const m of css.matchAll(/font-size\s*:\s*([0-9.]+)rem/gi)) {
      const v = Number(m[1]);
      assert.ok(v >= 0.6875, `${name} 出现低于 0.6875rem(11px) 的字号: ${m[0]}`);
    }
  }
  assert.match(CARD_CSS, /\.sector-card\{[\s\S]*?font-size:0\.8125rem;/);
  const boardUiSrc = readFileSync(join(FE_DIR, 'board_ui.js'), 'utf-8');
  const detailSrc = readFileSync(join(FE_DIR, 'detail.js'), 'utf-8');
  const mlV3Src = readFileSync(join(FE_DIR, 'mainline_v3.js'), 'utf-8');
  for (const [name, src] of [['board_ui.js', boardUiSrc], ['detail.js', detailSrc], ['mainline_v3.js', mlV3Src]]) {
    assert.equal(/font-size\s*:\s*[0-9.]+px/i.test(src), false, `${name} 内联样式不得残留 px 字号`);
  }
});

test('sector 清零 T4/T6 旧债、对齐 .sector-modal 毛玻璃遮罩并补齐双通道动效归零', () => {
  const allCss = [CARD_CSS, ML_V3_CSS, ML_CSS].join('\n');
  assert.equal(allCss.includes('--shadow-1'), false, '必须移除未定义 token --shadow-1');
  assert.ok(CARD_CSS.includes('box-shadow:var(--shadow-card)'));
  assert.ok(CARD_CSS.includes('background:color-mix(in srgb,var(--bg) 64%,transparent)'));
  assert.ok(CARD_CSS.includes('backdrop-filter:var(--pop-blur)'));
  assert.equal(/blur\(7px\)/.test(CARD_CSS), false);

  for (const [name, css] of [['legacy.css.js', CARD_CSS], ['mainline_v3.js', ML_V3_CSS], ['mainline_view.js', ML_CSS]]) {
    assert.equal(/\.12s|120ms|140ms/.test(css), false, `${name} 不得残留 .12s/120ms/140ms 硬编码时长`);
    assert.ok(css.includes('html[data-userfx="off"]'), `${name} 需包含 userfx="off" 归零规则`);
    assert.ok(css.includes('@media (prefers-reduced-motion:reduce)'), `${name} 需包含 prefers-reduced-motion 归零规则`);
  }
  assert.ok(CARD_CSS.includes('animation:secModalIn var(--fx-fast) var(--ease-out)'));
  assert.ok(CARD_CSS.includes('animation:secPaneIn var(--fx-fast) var(--ease-out)'));
});

test('sector 容器查询仅开启于纯列表舞台 .sec-stage，严禁污染 fixed 浮层祖先', () => {
  const allCss = [CARD_CSS, ML_V3_CSS, ML_CSS].join('\n');
  const ctMatches = [...allCss.matchAll(/([^{}\n]+)\{[^{}]*container-type\s*:\s*inline-size[^{}]*\}/g)].map((m) => m[1].trim());
  assert.deepEqual(ctMatches, ['.sector-card .sec-stage'], '仅允许在 .sector-card .sec-stage 上声明 container-type: inline-size');
  assert.ok(CARD_CSS.includes('@container (max-width:1180px)'));
  assert.ok(ML_V3_CSS.includes('@container (max-width:920px)') && ML_V3_CSS.includes('.ml-th-grid'));
  assert.ok(ML_CSS.includes('@container (max-width:860px)') && ML_CSS.includes('.ml-list'));
});
