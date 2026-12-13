// 壳层主题工坊 / .zip 导入与卸载 / 字号 / 动效开关（纯 ESM，零裸色）
import { createCruiseReportModal } from './shell_cruise_report.js';
import { buildDerivedCss } from './themes/derive.js';

export const THEME_META_KEY = 'panel_theme_meta';

let cruiseReportModal = null;
function getCruiseReportModal() {
  if (!cruiseReportModal) cruiseReportModal = createCruiseReportModal();
  return cruiseReportModal;
}

export function readManifest() {
  try {
    let raw = getComputedStyle(document.documentElement).getPropertyValue('--theme-manifest') || '';
    raw = raw.trim().replace(/^["']|["']$/g, '').trim();
    if (!raw) return [];
    return raw.split(';').map(function (entry) {
      const parts = entry.split('|');
      const code = (parts[0] || '').trim();
      return code ? {
        id: code, code: code,
        name: (parts[1] || '').trim() || code,
        badge: (parts[2] || '').trim(),
        description: (parts[3] || '').trim(),
      } : null;
    }).filter(Boolean);
  } catch (err) { return []; }
}

export function renderInvalidPacks(box, invalidPacks) {
  if (!box) return;
  const list = Array.isArray(invalidPacks) ? invalidPacks : [];
  if (!list.length) {
    box.hidden = true;
    box.textContent = '';
    return;
  }
  box.hidden = false;
  box.textContent = '';
  const hd = document.createElement('div');
  hd.textContent = '⚠ 发现 ' + list.length + ' 个未通过体检的主题包（已隔离）：';
  box.append(hd);
  for (const it of list.slice(0, 4)) {
    const row = document.createElement('div');
    const firstErr = Array.isArray(it.errors) && it.errors[0] ? it.errors[0] : '格式校验失败';
    row.textContent = '· ' + (it.dir || 'unknown') + '：' + firstErr;
    box.append(row);
  }
}

export function buildThemeSel({ seg, state, packs, normalizeTheme, onSelect, onRemove, onPillSync }) {
  if (!seg) return;
  const manifest = readManifest();
  const list = (Array.isArray(packs) && packs.length) ? packs : (manifest.length ? manifest : [
    { id: 'dark', name: '琉璃暗夜', badge: '主力深色', description: '深黑曜石底与冷蓝微光' },
    { id: 'light', name: '晴雪丝绸', badge: '通透浅色', description: '清透瓷白与水波涟漪' },
    { id: 'eyecare', name: '松烟暖纸', badge: '低蓝光护眼', description: '温润宣纸与静谧墨韵' },
  ]);
  const themes = list.map(function (t) { return Object.assign({ code: t.id || t.code }, t); });
  const norm = typeof normalizeTheme === 'function' ? normalizeTheme : function (x) { return String(x || 'dark'); };
  state.theme = norm(state.theme);
  // 绝不在此将尚未出现在清单中的外部主题（如 /api/themes 返回前的 galaxy）误覆写为 themes[0].code。

  const existingPill = seg.querySelector(':scope > .seg-pill');
  seg.classList.add('is-theme-studio');
  seg.textContent = '';
  if (existingPill) seg.append(existingPill);

  const mark = function () {
    for (const btn of seg.querySelectorAll('button[data-theme]')) {
      const on = btn.dataset.theme === state.theme;
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-checked', on ? 'true' : 'false');
    }
    if (typeof onPillSync === 'function') onPillSync();
  };

  for (const t of themes) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.dataset.theme = t.code;
    btn.title = t.description ? (t.name + ' · ' + t.description) : t.name;
    btn.setAttribute('role', 'radio');

    const row = document.createElement('span');
    row.className = 'ts-row';
    const nm = document.createElement('span');
    nm.className = 'ts-name';
    nm.textContent = t.name;
    row.append(nm);

    const badges = document.createElement('span');
    badges.className = 'ts-badges';
    if (t.badge) {
      const bg = document.createElement('span');
      bg.className = 'ts-badge';
      bg.textContent = t.badge;
      badges.append(bg);
    }
    if (t.removable && typeof onRemove === 'function') {
      const del = document.createElement('span');
      del.className = 'ts-del';
      del.setAttribute('role', 'button');
      del.setAttribute('aria-label', '移除主题 ' + t.name);
      del.title = '移除本地导入主题';
      del.textContent = '✕';
      del.addEventListener('click', function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        onRemove(t);
      });
      badges.append(del);
    }
    row.append(badges);
    btn.append(row);

    if (t.description) {
      const desc = document.createElement('span');
      desc.className = 'ts-desc';
      desc.textContent = t.description;
      btn.append(desc);
    }

    if ((Array.isArray(t.swatches) && t.swatches.length) || t.fxLabel) {
      const meta = document.createElement('span');
      meta.className = 'ts-meta';
      const sws = Array.isArray(t.swatches) ? t.swatches.slice(0, 5) : [];
      for (const col of sws) {
        const dot = document.createElement('span');
        dot.className = 'ts-sw';
        dot.style.background = col;
        meta.append(dot);
      }
      if (t.fxLabel) {
        const fx = document.createElement('span');
        fx.className = 'ts-fx';
        fx.textContent = t.fxLabel;
        meta.append(fx);
      }
      btn.append(meta);
    }

    const best = (t.code === 'galaxy' && typeof window !== 'undefined') ? window.__PANEL_CRUISE_BEST : null;
    const last = (t.code === 'galaxy' && typeof window !== 'undefined') ? window.__PANEL_CRUISE_LAST : null;
    const shown = (best && (Number(best.score) > 0 || Number(best.peakScore) > 0)) ? best : last;
    if (shown && (Number(shown.score) > 0 || Number(shown.peakScore) > 0)) {
      const tr = document.createElement('span');
      tr.className = 'ts-trophy is-clickable';
      tr.setAttribute('role', 'button');
      tr.setAttribute('tabindex', '0');
      tr.title = '点击查看星河交割单与分时走势图';
      const labelPrefix = shown === best ? '🏆 最高 ' : '📊 上局 ';
      tr.textContent = labelPrefix + shown.score + ' 分 · ' + (shown.maxCombo || 0) + ' 连击 · ' + (shown.tierName || '侦察星梭') + ' · 看走势';
      const openChart = function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        getCruiseReportModal().open(shown, { isBest: shown === best });
      };
      tr.addEventListener('click', openChart);
      tr.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') openChart(ev);
      });
      btn.append(tr);
    }

    btn.onclick = function () { onSelect(t.code, mark); };
    seg.append(btn);
  }
  mark();
}

const THEME_ALIASES = {
  dark: 'dark', nightsail: 'dark', acrylic: 'dark', frostnight: 'dark',
  light: 'light', moonwhite: 'light', frostglass: 'light', comic: 'light',
  eyecare: 'eyecare', warmpaper: 'eyecare',
};
export function normalizeTheme(raw, fallback) {
  const k = String(raw || '').trim().toLowerCase();
  if (Object.prototype.hasOwnProperty.call(THEME_ALIASES, k)) return THEME_ALIASES[k];
  const fb = fallback == null ? 'dark' : fallback;
  return /^[a-z0-9][a-z0-9_-]{0,31}$/.test(k) ? k : fb;
}

export function readPersistedTheme(storage, keys, fallback) {
  const list = Array.isArray(keys) && keys.length ? keys : ['panel_theme', 'shell_theme'];
  for (const key of list) {
    let raw = '';
    try { raw = storage && typeof storage.getItem === 'function' ? String(storage.getItem(key) || '').trim() : ''; } catch (err) { raw = ''; }
    if (!raw) continue;
    const norm = normalizeTheme(raw, '');
    if (norm) return norm;
  }
  return normalizeTheme(fallback, 'dark');
}

export function readThemeMeta(storage, expectedId) {
  const want = normalizeTheme(expectedId, '');
  if (!want || !storage || typeof storage.getItem !== 'function') return null;
  try {
    const raw = storage.getItem(THEME_META_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || parsed.id !== want) return null;
    const base = parsed.base === 'light' ? 'light' : 'dark';
    const derivedCss = (typeof parsed.derivedCss === 'string'
      && parsed.derivedCss.indexOf('[data-theme="' + want + '"]') === 0
      && parsed.derivedCss.indexOf('</') < 0
      && parsed.derivedCss.indexOf('@import') < 0
      && parsed.derivedCss.indexOf('url(') < 0)
      ? parsed.derivedCss
      : '';
    return { id: want, base, derivedCss };
  } catch (err) { return null; }
}

export function writeThemeMeta(storage, pack) {
  if (!storage || !pack || !pack.id) return;
  const id = normalizeTheme(pack.id, '');
  if (!id) return;
  if (pack.builtin) {
    clearThemeMeta(storage);
    return;
  }
  if (typeof storage.setItem !== 'function') return;
  const base = pack.base === 'light' ? 'light' : 'dark';
  const payload = { id, base };
  if (pack.colors && typeof pack.colors === 'object') {
    const css = buildDerivedCss(pack);
    if (css) payload.derivedCss = css;
  }
  try { storage.setItem(THEME_META_KEY, JSON.stringify(payload)); } catch (err) { /* ignore */ }
}

export function clearThemeMeta(storage) {
  if (!storage || typeof storage.removeItem !== 'function') return;
  try { storage.removeItem(THEME_META_KEY); } catch (err) { /* ignore */ }
}

export function inferThemeBase(themeId, { pack, meta } = {}) {
  if (pack && (pack.base === 'light' || pack.base === 'dark')) return pack.base;
  const id = normalizeTheme(themeId, '');
  if (id === 'light' || id === 'eyecare') return 'light';
  if (id === 'dark') return 'dark';
  if (meta && meta.id === id && (meta.base === 'light' || meta.base === 'dark')) return meta.base;
  return 'dark';
}

export function bindThemeZipTools({ btnImport, fileInput, btnReload, invalidEl, themeEngine, onReloaded, onReloadCatalog, onActivate, toast }) {
  const showMsg = function (m) { if (typeof toast === 'function' && m) toast(m); };

  if (btnImport && fileInput) {
    btnImport.addEventListener('click', function () {
      fileInput.value = '';
      fileInput.click();
    });
    fileInput.addEventListener('change', async function () {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      const origTxt = btnImport.textContent;
      btnImport.disabled = true;
      btnImport.textContent = '导入体检中…';
      try {
        let res = await themeEngine.importZip(file, { allowJs: false });
        if (res && res.needs_js_confirm) {
          const okTrust = typeof confirm === 'function'
            ? confirm(res.detail || '该主题包含自定义交互脚本，确认信任并导入吗？')
            : false;
          if (!okTrust) {
            showMsg('已取消导入含脚本主题');
            return;
          }
          res = await themeEngine.importZip(file, { allowJs: true });
        }
        if (res && res.ok) {
          if (typeof onReloaded === 'function') onReloaded();
          renderInvalidPacks(invalidEl, themeEngine.getInvalidPacks());
          const tid = res.theme && res.theme.id;
          if (tid && typeof onActivate === 'function') await onActivate(tid);
          showMsg('✓ ' + (res.detail || ('已导入并启用主题「' + ((res.theme && res.theme.name) || tid || '') + '」')));
        } else {
          showMsg('✗ ' + ((res && res.detail) || '主题包导入失败'));
        }
      } catch (err) {
        showMsg('✗ 导入异常：' + (err && err.message ? err.message : String(err)));
      } finally {
        btnImport.disabled = false;
        btnImport.textContent = origTxt;
        fileInput.value = '';
      }
    });
  }

  if (btnReload) {
    btnReload.addEventListener('click', async function () {
      const origTxt = btnReload.textContent;
      btnReload.disabled = true;
      btnReload.textContent = '扫描中…';
      try {
        const list = await themeEngine.loadCatalog();
        const reloadHandler = typeof onReloadCatalog === 'function' ? onReloadCatalog : onReloaded;
        if (typeof reloadHandler === 'function') await reloadHandler();
        renderInvalidPacks(invalidEl, themeEngine.getInvalidPacks());
        if (typeof themeEngine.wasLastCatalogOk === 'function' && !themeEngine.wasLastCatalogOk()) {
          showMsg('✗ 主题清单刷新失败，已保留当前主题偏好');
        } else {
          showMsg('✓ 已刷新主题清单（共 ' + list.length + ' 套）');
        }
      } catch (err) {
        showMsg('✗ 刷新主题失败：' + (err && err.message ? err.message : String(err)));
      } finally {
        btnReload.disabled = false;
        btnReload.textContent = origTxt;
      }
    });
  }
}

export function buildFsSeg({ seg, state, onSelect, onPillSync }) {
  if (!seg) return;
  const buttons = Array.from(seg.querySelectorAll('button'));
  const mark = function () {
    for (const b of buttons) b.classList.toggle('active', b.dataset.fs === state.fs);
    if (typeof onPillSync === 'function') onPillSync();
  };
  for (const b of buttons) {
    b.onclick = function () { onSelect(b.dataset.fs, mark); };
  }
  mark();
}

export function buildFxSeg({ seg, state, defaultFx, onSelect, onPillSync }) {
  if (!seg) return;
  if (!seg.querySelector('button[data-fx="vivid"]')) {
    const vb = document.createElement('button');
    vb.type = 'button';
    vb.dataset.fx = 'vivid';
    vb.textContent = '粒子+';
    seg.append(vb);
  }
  const buttons = Array.from(seg.querySelectorAll('button'));
  const mark = function () {
    const cur = buttons.some(function (b) { return b.dataset.fx === state.fx; }) ? state.fx : defaultFx;
    for (const b of buttons) b.classList.toggle('active', b.dataset.fx === cur);
    if (typeof onPillSync === 'function') onPillSync();
  };
  for (const b of buttons) {
    b.onclick = function () { onSelect(b.dataset.fx || defaultFx, mark); };
  }
  mark();
}

export function bindCruiseRecord({ onRecord, toast }) {
  const modal = getCruiseReportModal();
  const AUTO_REASONS = new Set(['self_destruct', 'blackhole_boom', 'leverage_wipeout', 'a_kill', 'diban_fail', 'storm_drain']);
  document.addEventListener('panel:cruise-record', function (ev) {
    const d = (ev && ev.detail) || {};
    const score = Math.max(0, Math.round(Number(d.score) || 0));
    const peakScore = Math.max(score, Math.round(Number(d.peakScore) || 0));
    const reason = String(d.reason || 'interact');
    const allow = score > 0 || peakScore > 0 || AUTO_REASONS.has(reason);
    if (!allow) return;
    const rec = Object.assign({}, d, {
      score,
      peakScore,
      maxCombo: Math.max(0, Math.round(Number(d.maxCombo) || 0)),
      tierName: String(d.tierName || '侦察星梭'),
      durationSec: Math.max(0, Number(d.durationSec) || 0),
      reason,
    });
    const prev = window.__PANEL_CRUISE_BEST;
    const isBest = score > 0 && (!prev || rec.score > (Number(prev.score) || 0));
    window.__PANEL_CRUISE_LAST = rec;
    if (isBest) window.__PANEL_CRUISE_BEST = rec;
    if (typeof toast === 'function') {
      const prefix = reason === 'blackhole_boom'
        ? ('💥 被「' + (d.bhName || '吸金主线') + '」黑洞吞噬爆仓：')
        : (reason === 'leverage_wipeout' ? '💥 高杠杆穿仓归零：'
          : (reason === 'a_kill' ? '📉 遭遇妖股 A 杀核按钮：'
            : (reason === 'diban_fail' ? '💀 翘板失败连吃跌停闷杀：'
              : (reason === 'storm_drain' ? '🩸 股灾退潮赖在村委会扣血自毁：'
                : (reason === 'self_destruct' ? '💥 星舰能量耗尽自毁：' : '🚀 巡航结算：')))));
      toast(prefix + rec.score + ' 分 · 最高 ' + rec.maxCombo + ' 连击 · ' + rec.tierName + (isBest ? ' 🏆新纪录' : ''));
    }
    if (AUTO_REASONS.has(reason) && (rec.durationSec >= 3 || peakScore > 0 || score > 0)) {
      modal.open(rec, { isBest });
    }
    if (typeof onRecord === 'function') onRecord();
  });
}

export function applyTheme(state, defaultFx, base) {
  if (typeof document === 'undefined' || !document.documentElement) return;
  const root = document.documentElement;
  root.setAttribute('data-theme', state.theme);
  const b = (base === 'light' || base === 'dark')
    ? base
    : (state.theme === 'light' || state.theme === 'eyecare' ? 'light' : 'dark');
  root.setAttribute('data-theme-base', b);
  root.setAttribute('data-fs', state.fs);
  root.setAttribute('data-userfx', state.fx || defaultFx);
}

export function createThemeStudio({
  seg, state, themeEngine, defaultFx, themeMsg,
  saveTheme, lsSetAll, lsThemes, storage,
  previewTheme, shellFx, segPills, toast,
}) {
  let switchSeq = 0;
  let syncedOnce = false;
  const getStorage = function () {
    if (storage !== undefined) return storage;
    try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch (err) { return null; }
  };
  const byId = function (id) {
    return (typeof document !== 'undefined' && typeof document.getElementById === 'function')
      ? document.getElementById(id)
      : null;
  };

  function persistPreference(themeId, pack) {
    if (previewTheme) return;
    if (typeof saveTheme === 'function') saveTheme(themeId);
    else if (typeof lsSetAll === 'function' && lsThemes) lsSetAll(lsThemes, themeId);
    if (pack) writeThemeMeta(getStorage(), pack);
  }

  function syncButtons() {
    if (!seg || typeof seg.querySelectorAll !== 'function') return;
    for (const btn of seg.querySelectorAll('button[data-theme]')) {
      const on = btn.dataset.theme === state.theme;
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-checked', on ? 'true' : 'false');
    }
    if (segPills && segPills[0]) segPills[0].update();
  }

  async function switchTheme(code, { persist = true, silent = false, allowFallback } = {}) {
    const mySeq = ++switchSeq;
    const requested = normalizeTheme(code);
    state.theme = requested;
    syncButtons();

    const catalogReady = typeof themeEngine.isCatalogLoaded === 'function'
      ? themeEngine.isCatalogLoaded()
      : true;
    const effectiveFallback = typeof allowFallback === 'boolean' ? allowFallback : catalogReady;
    const existingPack = typeof themeEngine.getPack === 'function' ? themeEngine.getPack(requested) : null;

    if (persist && !previewTheme && existingPack) {
      persistPreference(existingPack.id, existingPack);
    }

    if (!existingPack && !effectiveFallback) {
      if (persist && !previewTheme) persistPreference(requested, null);
      const meta = readThemeMeta(getStorage(), requested);
      await themeEngine.activate(requested, { allowFallback: false });
      if (mySeq !== switchSeq) return null;
      applyTheme(state, defaultFx, inferThemeBase(requested, { meta }));
      if (shellFx && typeof shellFx.syncTheme === 'function') shellFx.syncTheme();
      pushThemeToFrames(state, themeMsg);
      syncButtons();
      return null;
    }

    const pack = await themeEngine.activate(requested, { allowFallback: effectiveFallback });
    if (mySeq !== switchSeq) return pack;

    const resolvedId = (pack && pack.id) || requested;
    const fellBack = !!(pack && resolvedId !== requested);
    state.theme = resolvedId;

    if (!previewTheme) {
      if ((persist && !existingPack) || (fellBack && catalogReady)) {
        persistPreference(resolvedId, pack);
      } else if (pack && !pack.builtin) {
        writeThemeMeta(getStorage(), pack);
      }
    }

    applyTheme(state, defaultFx, inferThemeBase(resolvedId, { pack }));
    if (shellFx && typeof shellFx.syncTheme === 'function') shellFx.syncTheme();
    pushThemeToFrames(state, themeMsg);
    syncButtons();
    if (!silent && pack && typeof toast === 'function') {
      toast(fellBack
        ? ('已回落默认主题：' + pack.name)
        : ('✓ 已切换主题：' + pack.name));
    }
    return pack;
  }

  function render() {
    buildThemeSel({
      seg, state, packs: themeEngine.getPacks(), normalizeTheme,
      onPillSync: function () { if (segPills && segPills[0]) segPills[0].update(); },
      onSelect: async function (code, mark) { await switchTheme(code); mark(); },
      onRemove: async function (pack) {
        if (typeof confirm === 'function' && !confirm('确定移除本地导入的主题「' + pack.name + '」吗？')) return;
        const res = await themeEngine.removePack(pack.id);
        if (res && res.ok) {
          if (state.theme === pack.id) await switchTheme('dark', { silent: true });
          render();
          if (typeof toast === 'function') toast('✓ ' + (res.detail || '已移除主题'));
        } else if (typeof toast === 'function') {
          toast('✗ ' + ((res && res.detail) || '移除失败'));
        }
      },
    });
    renderInvalidPacks(byId('theme-invalid'), themeEngine.getInvalidPacks());
  }

  async function syncAfterCatalog() {
    const catalogReady = typeof themeEngine.isCatalogLoaded === 'function'
      ? themeEngine.isCatalogLoaded()
      : true;
    if (!catalogReady) {
      render();
      return null;
    }
    const desired = normalizeTheme(state.theme);
    const matched = typeof themeEngine.getPack === 'function' ? themeEngine.getPack(desired) : null;
    const activeId = typeof themeEngine.getActiveId === 'function' ? themeEngine.getActiveId() : null;
    const needsActivate = !matched || activeId !== desired || !syncedOnce;
    syncedOnce = true;
    if (!needsActivate) {
      render();
      return matched;
    }
    const pack = await switchTheme(desired, {
      persist: false,
      silent: true,
      allowFallback: true,
    });
    render();
    if (!matched && pack && pack.id !== desired && typeof toast === 'function') {
      toast('原主题「' + desired + '」不可用，已回落至「' + pack.name + '」');
    }
    return pack;
  }

  bindThemeZipTools({
    btnImport: byId('btn-theme-import'),
    fileInput: byId('theme-zip-input'),
    btnReload: byId('btn-theme-reload'),
    invalidEl: byId('theme-invalid'),
    themeEngine,
    onReloaded: render,
    onReloadCatalog: syncAfterCatalog,
    onActivate: async function (id) { await switchTheme(id, { silent: true }); render(); },
    toast,
  });
  return { switchTheme, syncAfterCatalog, render };
}

export function pushThemeToFrames(state, themeMsg) {
  if (typeof document === 'undefined' || typeof document.querySelectorAll !== 'function') return;
  const frames = document.querySelectorAll('iframe');
  for (const f of frames) {
    try {
      if (f.contentWindow) {
        f.contentWindow.postMessage({ type: themeMsg, theme: state.theme, fs: state.fs }, '*');
      }
    } catch (err) { /* 跨域 frame：忽略 */ }
  }
}
