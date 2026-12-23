/**
 * 龙队盘中异动全站跨页悬浮横幅真 DOM 运行器（jsdom）。
 */
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PANEL = path.resolve(HERE, '../../../..');
const REPO = path.resolve(PANEL, '../..');
const JSDOM_API = path.join(REPO, 'node_modules', 'jsdom', 'lib', 'api.js');

const jsdomMod = await import(new URL('file:///' + JSDOM_API.replace(/\\/g, '/')));
const JSDOM = jsdomMod.JSDOM || (jsdomMod.default && jsdomMod.default.JSDOM);

const mod = await import(new URL('../../../web/shell_dragon_banner.js', import.meta.url).href);

function makeLiveDoc({ isLive = true, asof = '10:00', surgeAt = '10:00', idxPct = -0.45 } = {}) {
  const times = [];
  for (let m = 31; m <= 59; m += 1) times.push('09:' + String(m).padStart(2, '0'));
  times.push('10:00');
  const mkBars = () => times.map((t) => {
    const hit = t === surgeAt;
    return { a: hit ? 6.4 : 0.35, b: 0.4, i: hit ? idxPct : 0.1, e: hit ? (idxPct + 0.12) : 0.12, p: hit ? 12.0 : 2.0 };
  });
  return {
    ok: true,
    available: true,
    schema: 1,
    meta: { date: '2026-12-15', asof, is_live: isLive, is_postclose: !isLive, sim_replay: false, baseline_source: '5d_same_min' },
    times,
    order: ['all_a', '000300.SH', '000905.SH', '000852.SH'],
    indices: {
      all_a: { id: 'all_a', short_name: '全A', bars: mkBars(), etfs: [] },
      '000300.SH': { id: '000300.SH', short_name: '沪深300', bars: mkBars(), etfs: [{ code: '510300' }] },
      '000905.SH': { id: '000905.SH', short_name: '中证500', bars: mkBars(), etfs: [{ code: '510500' }] },
      '000852.SH': { id: '000852.SH', short_name: '中证1000', bars: mkBars(), etfs: [{ code: '512100' }] },
    },
  };
}

async function run() {
  const dom = new JSDOM('<!doctype html><html><body><div id="news-live-banner"></div></body></html>', {
    pretendToBeVisual: true,
    url: 'http://127.0.0.1:8810/',
  });
  const doc = dom.window.document;
  globalThis.document = doc;
  globalThis.window = dom.window;
  globalThis.localStorage = dom.window.localStorage;
  globalThis.sessionStorage = dom.window.sessionStorage;
  globalThis.CustomEvent = dom.window.CustomEvent;

  // Mock visible news banner height to test non-overlapping offset
  const nb = doc.getElementById('news-live-banner');
  nb.hidden = false;
  Object.defineProperty(nb, 'offsetHeight', { value: 52, configurable: true });

  const settings = { granularity: '5m', showPremium: true, showBaseline: true, showCumRatio: true, showBanner: true, surgeThresh: 3.0 };
  const wavePostclose = mod.pickFreshDragonWave(makeLiveDoc({ isLive: false }), settings);
  const waveStale = mod.pickFreshDragonWave(makeLiveDoc({ isLive: true, asof: '10:00', surgeAt: '09:35' }), settings);
  const waveFresh = mod.pickFreshDragonWave(makeLiveDoc({ isLive: true, asof: '10:00', surgeAt: '09:55' }), settings);

  let currentDoc = makeLiveDoc({ isLive: true, asof: '10:00', surgeAt: '09:55' });
  const jumped = [];
  const state = { active: { key: 'kline::kline.main' } };
  const ctl = mod.initShellDragonBanner({
    state,
    selectCard: (key, args) => jumped.push({ key, args }),
    isReplay: () => false,
    isOffHours: () => false,
    initDelayMs: 999999,
    pollMs: 999999,
    fetchImpl: async () => ({ ok: true, status: 200, json: async () => currentDoc }),
  });

  // 1. Poll on kline page -> banner pops & offsets below visible news banner
  const w1 = await ctl.pollNow();
  const el = doc.getElementById(mod.BANNER_ID);
  const shownOnOtherPage = Boolean(el && !el.hidden && el.textContent.includes('龙队') && el.textContent.includes('沪深300'));
  const offsetWithNews = el ? el.style.marginTop : '';

  // 2. Duplicate poll of same wave does not re-pop
  const w2 = await ctl.pollNow();

  // 3. Click jump button -> calls selectCard('intraday::intraday.main', { tab: 'penetration', ... }) & hides banner
  el.querySelector('[data-db-action="jump"]').click();
  const hiddenAfterJump = el.hidden;

  // 4. Newer wave -> pops again; settings showBanner=false hides immediately
  currentDoc = makeLiveDoc({ isLive: true, asof: '10:00', surgeAt: '10:00' });
  const w3 = await ctl.pollNow();
  const shownOnNewWave = Boolean(w3 && !el.hidden);
  dom.window.dispatchEvent(new dom.window.CustomEvent('panel:dp-settings-change', { detail: { showBanner: false } }));
  const hiddenOnSettingsOff = el.hidden;

  // 5. Suppress when already viewing intraday -> penetration -> live
  state.active.key = 'intraday::intraday.main';
  const fakeTab = doc.createElement('div');
  fakeTab.setAttribute('data-wb-tab', 'penetration');
  fakeTab.setAttribute('aria-selected', 'true');
  const fakeLive = doc.createElement('div');
  fakeLive.setAttribute('data-dp-track', 'live');
  fakeLive.setAttribute('aria-pressed', 'true');
  doc.body.append(fakeTab, fakeLive);
  currentDoc = makeLiveDoc({ isLive: true, asof: '10:00', surgeAt: '09:50' });
  const wSuppressed = await ctl.pollNow();

  // 6. Mute button persists mute timestamp
  fakeTab.remove();
  fakeLive.remove();
  state.active.key = 'selection::selection.main';
  await ctl.preview();
  const muteBtn = el.querySelector('[data-db-action="mute"]');
  if (muteBtn) muteBtn.click();
  const muteTs = Number(dom.window.localStorage.getItem(mod.BANNER_MUTE_KEY) || 0);

  ctl.destroy();

  console.log(JSON.stringify({
    postcloseIgnored: wavePostclose === null,
    staleIgnored: waveStale === null,
    freshPicked: Boolean(waveFresh && waveFresh.isProtect && waveFresh.wave.length === 3),
    shownOnOtherPage,
    offsetWithNews,
    dedupSameWave: w1 !== null && w2 === null,
    jumpCalled: jumped.length === 1 && jumped[0].key === 'intraday::intraday.main' && jumped[0].args.tab === 'penetration',
    hiddenAfterJump,
    shownOnNewWave,
    hiddenOnSettingsOff,
    suppressedOnDragonPage: wSuppressed === null,
    mutePersisted: muteTs > Date.now(),
    destroyedClean: !doc.getElementById(mod.BANNER_ID),
  }));
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
