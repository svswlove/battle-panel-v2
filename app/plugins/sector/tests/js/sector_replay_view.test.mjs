import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SECTOR_DIR = dirname(dirname(HERE));

test('sector frontend defaults to table in replay, mainline in live, and switches mainline->table on entering replay', () => {
  const feSrc = readFileSync(join(SECTOR_DIR, 'frontend.js'), 'utf-8');
  const uiSrc = readFileSync(join(SECTOR_DIR, 'frontend', 'board_ui.js'), 'utf-8');

  assert.match(feSrc, /this\.view\s*=\s*'mainline';\s*[\r\n]+\s*if\s*\(isSimReplay\(\)\)\s*this\.view\s*=\s*'table';/);
  assert.match(feSrc, /onSimClockChange\(ev\)\s*\{[\s\S]*?ev\?\.session\s*&&\s*!ev\.prev[\s\S]*?&&\s*this\.view\s*===\s*'mainline'\)\s*\{\s*this\.view\s*=\s*'table';/);
  assert.match(uiSrc, /全景模拟回放态下当日主线作战快照暂缺/);
  assert.match(uiSrc, /前往「资金异动」/);
});
