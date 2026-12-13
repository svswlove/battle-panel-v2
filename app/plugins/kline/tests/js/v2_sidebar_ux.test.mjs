/**
 * K线 v2 右侧边栏默认「体检」、Tab 记忆持久化与「6 战法专属分」默认折叠单测（零外部 DOM 依赖）。
 * 运行：node --test app/plugins/kline/tests/js/v2_sidebar_ux.test.mjs
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  LS_KEYS, DRAWER_TABS, DEFAULT_RIGHT_TAB, createKlineStore,
} from '../../frontend/v2/store.js?v=0.9.72';
import {
  buildScoreModel, renderScoreBody, mountScoreDrawer,
} from '../../frontend/v2/drawer_score.js?v=0.9.72';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const V2_DIR = path.resolve(HERE, '../../frontend/v2');

function makeStorage(seed) {
  const m = Object.assign({}, seed || {});
  return {
    getItem: (k) => (Object.prototype.hasOwnProperty.call(m, k) ? m[k] : null),
    setItem: (k, v) => { m[k] = String(v); },
    dump: () => Object.assign({}, m),
  };
}

class FakeClassList {
  constructor(el) { this._el = el; this._set = new Set(); }
  _syncFrom(s) { this._set = new Set(String(s || '').split(/\s+/).filter(Boolean)); }
  _syncTo() { this._el._className = [...this._set].join(' '); }
  add(...xs) { xs.forEach((x) => { if (x) this._set.add(x); }); this._syncTo(); }
  remove(...xs) { xs.forEach((x) => this._set.delete(x)); this._syncTo(); }
  toggle(x, force) {
    const on = force !== undefined ? !!force : !this._set.has(x);
    if (on) this._set.add(x); else this._set.delete(x);
    this._syncTo();
    return on;
  }
  contains(x) { return this._set.has(x); }
}

class FakeElement {
  constructor(tag, doc) {
    this.tagName = String(tag || 'DIV').toUpperCase();
    this.ownerDocument = doc;
    this.children = [];
    this.parentNode = null;
    this.attributes = Object.create(null);
    this.dataset = Object.create(null);
    this._className = '';
    this.classList = new FakeClassList(this);
    this.hidden = false;
    this._textContent = '';
    this.onclick = null;
  }
  get className() { return this._className; }
  set className(v) { this._className = String(v || ''); this.classList._syncFrom(this._className); }
  get textContent() {
    if (!this.children.length) return this._textContent;
    return this.children.map((c) => c.textContent).join('');
  }
  set textContent(v) { this._textContent = String(v == null ? '' : v); this.children = []; }
  appendChild(ch) { ch.parentNode = this; this.children.push(ch); return ch; }
  setAttribute(k, v) {
    this.attributes[k] = String(v);
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[dk] = String(v);
    }
  }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null; }
  click() { if (typeof this.onclick === 'function') this.onclick({ stopPropagation() {} }); }
  _matches(sel) {
    const attrM = sel.match(/\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/);
    if (attrM) {
      const val = this.attributes[attrM[1]];
      if (val === undefined) return false;
      if (attrM[2] !== undefined && val !== attrM[2]) return false;
    }
    const cls = [...sel.matchAll(/\.([a-zA-Z0-9_-]+)/g)].map((m) => m[1]);
    if (cls.length && !cls.every((c) => this.classList.contains(c))) return false;
    const tagM = sel.match(/^([a-zA-Z0-9]+)/);
    if (tagM && this.tagName !== tagM[1].toUpperCase()) return false;
    return !!(attrM || cls.length || tagM);
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => {
      for (const c of n.children) {
        if (c._matches(sel)) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

function makeFakeDoc() {
  const doc = {
    createElement(tag) { return new FakeElement(tag, doc); },
    dispatchEvent() {},
  };
  return doc;
}

const SAMPLE_SCORE_RES = {
  asof: '2026-12-13',
  hit: [3, 2, [], ['流畅中军', '板块核心'], '趋势走强，量价齐升', 86.4, 'S', 81.2, 3, 'core'],
  card: {
    rank: 18,
    sector_code: '881126.TI',
    sector_name: '半导体',
    sector_mainline_grade: 'S',
    grade_reason: '主线核心放量突破',
    strat_scores: { B1: 88.5, B2: 76.2, BRICK: 82.0, B3: 64.5, NEEDLE: 71.0, F14_LEFT: 55.3 },
  },
};

test('sidebar tab: first-time / empty storage & Node no-storage default to score (体检), not f10', () => {
  assert.equal(DEFAULT_RIGHT_TAB, 'score');
  const storeEmpty = createKlineStore({ storage: makeStorage() });
  assert.equal(storeEmpty.get().rightDrawerTab, 'score');
  assert.equal(storeEmpty.get().rightKlineTab, 'score');
  assert.equal(storeEmpty.get().rightDrawerOpen, false);

  // Opening drawer without explicit tab opens directly on 'score'
  storeEmpty.toggleRightDrawer();
  assert.equal(storeEmpty.get().rightDrawerOpen, true);
  assert.equal(storeEmpty.get().rightDrawerTab, 'score');

  // Node environment without localStorage (storage omitted) never throws & defaults to 'score'
  const storeNoLs = createKlineStore();
  assert.equal(storeNoLs.get().rightDrawerTab, 'score');
  assert.equal(storeNoLs.get().rightKlineTab, 'score');
  assert.equal(storeNoLs.setRightDrawerTab('f10'), true);
  assert.equal(storeNoLs.get().rightDrawerTab, 'f10');
});

test('sidebar tab: remembers last opened tab across refresh/recreate without clobbering on transient switches', () => {
  const storage = makeStorage();
  const s1 = createKlineStore({ storage });
  s1.openStock({ code: '600519.SH', name: '贵州茅台', period: 'd' });
  assert.equal(s1.get().rightDrawerTab, 'score');

  // Switch to each valid tab and verify persistence & restoration
  for (const tab of DRAWER_TABS) {
    assert.equal(s1.setRightDrawerTab(tab), true);
    assert.equal(storage.dump()[LS_KEYS.rightTab], tab);
    const restored = createKlineStore({ storage });
    assert.equal(restored.get().rightDrawerTab, tab, `restored rightDrawerTab should be ${tab}`);
    assert.equal(restored.get().rightKlineTab, tab, `restored rightKlineTab should be ${tab}`);
  }

  // Switch to 'f10', open drawer, then switch period d -> t (auto quote) -> refresh must still restore 'f10'
  s1.toggleRightDrawer('f10');
  assert.equal(storage.dump()[LS_KEYS.rightTab], 'f10');
  s1.setPeriod('t');
  assert.equal(s1.get().rightDrawerTab, 'quote');
  assert.equal(storage.dump()[LS_KEYS.rightTab], 'f10');

  // Transient split-mode auto-switch ({ persist: false }) must NOT overwrite remembered 'f10'
  assert.equal(s1.setRightDrawerTab('overview', { persist: false }), true);
  assert.equal(s1.get().rightDrawerTab, 'overview');
  assert.equal(storage.dump()[LS_KEYS.rightTab], 'f10');
  assert.equal(s1.get().rightKlineTab, 'f10');

  // Reopen / recreate store -> restores 'f10' even after openStock(period:'d')
  const s2 = createKlineStore({ storage });
  s2.openStock({ code: '300750.SZ', name: '宁德时代', period: 'd' });
  assert.equal(s2.get().rightDrawerTab, 'f10');
  assert.equal(s2.get().rightKlineTab, 'f10');

  // Closing drawer retains remembered tab
  s2.toggleRightDrawer('f10');
  assert.equal(s2.get().rightDrawerOpen, false);
  assert.equal(storage.dump()[LS_KEYS.rightTab], 'f10');
  const s3 = createKlineStore({ storage });
  assert.equal(s3.get().rightDrawerTab, 'f10');

  // Isolated store reads remembered tab once but never writes back
  let writes = 0;
  const isoLs = {
    getItem: (k) => storage.getItem(k),
    setItem: (k, v) => { writes += 1; storage.setItem(k, v); },
  };
  const iso = createKlineStore({ storage: isoLs, remoteSync: false, readUserPrefsOnce: true });
  assert.equal(iso.get().rightDrawerTab, 'f10');
  iso.setRightDrawerTab('order');
  assert.equal(writes, 0);
  assert.equal(storage.dump()[LS_KEYS.rightTab], 'f10');
});

test('sidebar tab: invalid, empty, or throwing storage safely falls back to score (体检)', () => {
  for (const bad of ['', '   ', 'bogus', 'SCORE', 'F10', '123', '__proto__', 'null']) {
    const s = createKlineStore({ storage: makeStorage({ [LS_KEYS.rightTab]: bad }) });
    assert.equal(s.get().rightDrawerTab, 'score', `invalid stored tab ${JSON.stringify(bad)} must fallback to score`);
    assert.equal(s.get().rightKlineTab, 'score');
  }

  // Reject invalid tab argument without mutating state or storage
  const storage = makeStorage({ [LS_KEYS.rightTab]: 'f10' });
  const s = createKlineStore({ storage });
  assert.equal(s.setRightDrawerTab('not_a_tab'), false);
  assert.equal(s.get().rightDrawerTab, 'f10');
  assert.equal(storage.dump()[LS_KEYS.rightTab], 'f10');

  // Throwing storage (private mode / quota exceeded) falls back cleanly
  const throwingStorage = {
    getItem() { throw new Error('SecurityError'); },
    setItem() { throw new Error('QuotaExceededError'); },
  };
  const sErr = createKlineStore({ storage: throwingStorage });
  assert.equal(sErr.get().rightDrawerTab, 'score');
  assert.equal(sErr.setRightDrawerTab('order'), true);
  assert.equal(sErr.get().rightDrawerTab, 'order');
});

test('drawer_score: 6 战法专属分 is collapsed by default and toggles expand/collapse on title click', async () => {
  const doc = makeFakeDoc();
  const slot = doc.createElement('div');
  const model = buildScoreModel('600519.SH', SAMPLE_SCORE_RES);
  renderScoreBody(doc, slot, model);

  const foldSec = slot.querySelector('[data-sc-fold="strats"]');
  const foldBtn = slot.querySelector('[data-sc-fold-btn="strats"]');
  const grid = slot.querySelector('.klv2-sc-strats');
  const hint = foldBtn.querySelector('.klv2-sc-fold-hint');

  assert.ok(foldSec && foldBtn && grid && hint, 'collapsible strategy elements must be rendered');
  assert.ok(foldBtn.textContent.includes('6 战法专属分'));
  assert.equal(foldBtn.getAttribute('aria-expanded'), 'false', 'must start collapsed');
  assert.equal(foldSec.classList.contains('is-open'), false);
  assert.equal(grid.hidden, true, 'strategy grid must be hidden by default');
  assert.equal(hint.textContent, '展开');
  assert.equal(grid.querySelectorAll('.klv2-sc-strat').length, 6);

  // First click expands
  foldBtn.click();
  assert.equal(foldBtn.getAttribute('aria-expanded'), 'true');
  assert.equal(foldSec.classList.contains('is-open'), true);
  assert.equal(grid.hidden, false);
  assert.equal(hint.textContent, '收起');

  // Second click collapses again
  foldBtn.click();
  assert.equal(foldBtn.getAttribute('aria-expanded'), 'false');
  assert.equal(foldSec.classList.contains('is-open'), false);
  assert.equal(grid.hidden, true);
  assert.equal(hint.textContent, '展开');

  // End-to-end mountScoreDrawer with default store (score tab active when drawer opened)
  const container = doc.createElement('div');
  const store = createKlineStore({ storage: makeStorage() });
  store.openStock({ code: '600519.SH', name: '贵州茅台', period: 'd' });
  store.toggleRightDrawer();
  assert.equal(store.get().rightDrawerTab, 'score');
  const handle = mountScoreDrawer(container, store, {
    getScore: async () => SAMPLE_SCORE_RES,
    abortScope() {},
  });
  await handle.refresh(true);
  const mountedBtn = container.querySelector('[data-sc-fold-btn="strats"]');
  const mountedGrid = container.querySelector('.klv2-sc-strats');
  assert.ok(mountedBtn && mountedGrid);
  assert.equal(mountedBtn.getAttribute('aria-expanded'), 'false');
  assert.equal(mountedGrid.hidden, true);
  mountedBtn.click();
  assert.equal(mountedBtn.getAttribute('aria-expanded'), 'true');
  assert.equal(mountedGrid.hidden, false);
  handle.unmount();
});

test('static guards on modified kline files: line budgets, zero raw colors, motion tokens & focus-visible', () => {
  const budgets = {
    'store.js': 320,
    'drawer_score.js': 600,
    'host.js': 600,
    'host_chrome.js': 600,
    'styles.js': 600,
  };
  for (const [file, maxLines] of Object.entries(budgets)) {
    const src = fs.readFileSync(path.join(V2_DIR, file), 'utf8');
    const lines = src.split(/\r?\n/).length;
    assert.ok(lines <= maxLines, `${file} has ${lines} lines (limit ${maxLines})`);
    assert.deepEqual(src.match(/#[0-9a-fA-F]{3,8}\b/g) || [], [], `${file} must have zero raw hex`);
    assert.deepEqual(src.match(/rgba?\([^)]*\)/g) || [], [], `${file} must have zero raw rgb/rgba`);
    const imps = [...src.matchAll(/from\s+['"](\.[^'"]+)['"]/g)].map((m) => m[1]);
    for (const spec of imps) {
      assert.ok(spec.endsWith('?v=0.9.72'), `${file} import ${spec} missing ?v=0.9.72`);
    }
  }
  const cssSrc = fs.readFileSync(path.join(V2_DIR, 'styles.js'), 'utf8');
  assert.ok(cssSrc.includes('.klv2-sc-fold-btn:focus-visible'));
  assert.ok(cssSrc.includes('.klv2-sc-fold-btn:active'));
  assert.ok(cssSrc.includes('var(--fx-fast) var(--ease-standard)'));
});
