// 壳层主题工坊 / .zip 导入与卸载 / 字号 / 动效开关（纯 ESM，零裸色）
import { createCruiseReportModal } from './shell_cruise_report.js';
import { buildDerivedCss } from './themes/derive.js';

export const THEME_META_KEY = 'panel_theme_meta';
let cruiseReportModal = null;
const getCruiseReportModal = () => (cruiseReportModal ||= createCruiseReportModal());

const DEFAULT_THEMES = [
  { id: 'dark', name: '琉璃暗夜', badge: '主力深色', description: '深黑曜石底与冷蓝微光' },
  { id: 'light', name: '晴雪丝绸', badge: '通透浅色', description: '清透瓷白与水波涟漪' },
  { id: 'eyecare', name: '松烟暖纸', badge: '低蓝光护眼', description: '温润宣纸与静谧墨韵' },
];
const THEME_ALIASES = {
  dark: 'dark', nightsail: 'dark', acrylic: 'dark', frostnight: 'dark',
  light: 'light', moonwhite: 'light', frostglass: 'light', comic: 'light',
  eyecare: 'eyecare', warmpaper: 'eyecare',
};
const AUTO_REASONS = new Set(['self_destruct', 'blackhole_boom', 'leverage_wipeout', 'a_kill', 'diban_fail', 'storm_drain']);
const REASON_PREFIX = {
  leverage_wipeout: '💥 高杠杆穿仓归零：', a_kill: '📉 遭遇妖股 A 杀核按钮：',
  diban_fail: '💀 翘板失败连吃跌停闷杀：', storm_drain: '🩸 股灾退潮赖在村委会扣血自毁：', self_destruct: '💥 星舰能量耗尽自毁：',
};

const mk = (tag, cls, txt, attrs) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (txt != null) e.textContent = txt;
  if (attrs) for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
};
const syncThemeBtns = (seg, theme, onSync) => {
  if (!seg?.querySelectorAll) return;
  for (const b of seg.querySelectorAll('button[data-theme]')) {
    const on = b.dataset.theme === theme;
    b.classList.toggle('active', on); b.setAttribute('aria-checked', String(on));
  }
  onSync?.();
};
export function readManifest() {
  try {
    const raw = (getComputedStyle(document.documentElement).getPropertyValue('--theme-manifest') || '').trim().replace(/^["']|["']$/g, '').trim();
    return raw ? raw.split(';').map((entry) => {
      const [c, n, b, d] = entry.split('|').map((s) => (s || '').trim());
      return c ? { id: c, code: c, name: n || c, badge: b || '', description: d || '' } : null;
    }).filter(Boolean) : [];
  } catch { return []; }
}
export function renderInvalidPacks(box, invalidPacks) {
  if (!box) return;
  const list = Array.isArray(invalidPacks) ? invalidPacks : [];
  box.hidden = !list.length; box.textContent = '';
  if (!list.length) return;
  box.append(mk('div', '', `⚠ 发现 ${list.length} 个未通过体检的主题包（已隔离）：`));
  for (const it of list.slice(0, 4)) box.append(mk('div', '', `· ${it.dir || 'unknown'}：${(Array.isArray(it.errors) && it.errors[0]) || '格式校验失败'}`));
}
export function buildThemeSel({ seg, state, packs, normalizeTheme: normFn, onSelect, onRemove, onPillSync }) {
  if (!seg) return;
  const manifest = readManifest();
  const list = (Array.isArray(packs) && packs.length) ? packs : (manifest.length ? manifest : DEFAULT_THEMES);
  state.theme = (typeof normFn === 'function' ? normFn : (x) => String(x || 'dark'))(state.theme);
  const pill = seg.querySelector(':scope > .seg-pill');
  seg.classList.add('is-theme-studio'); seg.textContent = '';
  if (pill) seg.append(pill);
  const mark = () => syncThemeBtns(seg, state.theme, onPillSync);
  const win = typeof window !== 'undefined' ? window : null;

  for (const raw of list) {
    const t = { code: raw.id || raw.code, ...raw };
    const btn = mk('button', '', null, { type: 'button', role: 'radio', title: t.description ? `${t.name} · ${t.description}` : t.name });
    btn.dataset.theme = t.code;
    const row = mk('span', 'ts-row'), badges = mk('span', 'ts-badges');
    if (t.badge) badges.append(mk('span', 'ts-badge', t.badge));
    if (t.removable && typeof onRemove === 'function') {
      const del = mk('span', 'ts-del', '✕', { role: 'button', 'aria-label': `移除主题 ${t.name}`, title: '移除本地导入主题' });
      del.addEventListener('click', (ev) => { ev.preventDefault(); ev.stopPropagation(); onRemove(t); });
      badges.append(del);
    }
    row.append(mk('span', 'ts-name', t.name), badges);
    btn.append(row);
    if (t.description) btn.append(mk('span', 'ts-desc', t.description));
    const sws = Array.isArray(t.swatches) ? t.swatches.slice(0, 5) : [];
    if (sws.length || t.fxLabel) {
      const meta = mk('span', 'ts-meta');
      for (const col of sws) { const dot = mk('span', 'ts-sw'); dot.style.background = col; meta.append(dot); }
      if (t.fxLabel) meta.append(mk('span', 'ts-fx', t.fxLabel));
      btn.append(meta);
    }
    const best = t.code === 'galaxy' ? win?.__PANEL_CRUISE_BEST : null;
    const shown = (best && (Number(best.score) > 0 || Number(best.peakScore) > 0)) ? best : (t.code === 'galaxy' ? win?.__PANEL_CRUISE_LAST : null);
    if (shown && (Number(shown.score) > 0 || Number(shown.peakScore) > 0)) {
      const tr = mk('span', 'ts-trophy is-clickable', `${shown === best ? '🏆 最高 ' : '📊 上局 '}${shown.score} 分 · ${shown.maxCombo || 0} 连击 · ${shown.tierName || '侦察星梭'} · 看走势`, { role: 'button', tabindex: '0', title: '点击查看星河交割单与分时走势图' });
      const openChart = (ev) => { ev.preventDefault(); ev.stopPropagation(); getCruiseReportModal().open(shown, { isBest: shown === best }); };
      tr.addEventListener('click', openChart); tr.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') openChart(ev); });
      btn.append(tr);
    }
    btn.onclick = () => onSelect(t.code, mark); seg.append(btn);
  }
  mark();
}
export function normalizeTheme(raw, fallback) {
  const k = String(raw || '').trim().toLowerCase();
  if (Object.prototype.hasOwnProperty.call(THEME_ALIASES, k)) return THEME_ALIASES[k];
  return /^[a-z0-9][a-z0-9_-]{0,31}$/.test(k) ? k : (fallback == null ? 'dark' : fallback);
}
export function readPersistedTheme(storage, keys, fallback) {
  for (const key of (Array.isArray(keys) && keys.length ? keys : ['panel_theme', 'shell_theme'])) {
    let raw = '';
    try { raw = storage?.getItem ? String(storage.getItem(key) || '').trim() : ''; } catch { raw = ''; }
    const norm = raw && normalizeTheme(raw, '');
    if (norm) return norm;
  }
  return normalizeTheme(fallback, 'dark');
}
export function readThemeMeta(storage, expectedId) {
  const want = normalizeTheme(expectedId, '');
  if (!want || !storage?.getItem) return null;
  try {
    const p = JSON.parse(storage.getItem(THEME_META_KEY) || 'null');
    if (!p || p.id !== want) return null;
    const css = typeof p.derivedCss === 'string' && p.derivedCss.startsWith(`[data-theme="${want}"]`) && !/<\/|@import|url\(/.test(p.derivedCss) ? p.derivedCss : '';
    return { id: want, base: p.base === 'light' ? 'light' : 'dark', derivedCss: css };
  } catch { return null; }
}
export function writeThemeMeta(storage, pack) {
  const id = pack?.id ? normalizeTheme(pack.id, '') : '';
  if (!storage || !id) return;
  if (pack.builtin) { clearThemeMeta(storage); return; }
  if (!storage.setItem) return;
  const payload = { id, base: pack.base === 'light' ? 'light' : 'dark' };
  const css = pack.colors && typeof pack.colors === 'object' ? buildDerivedCss(pack) : '';
  if (css) payload.derivedCss = css;
  try { storage.setItem(THEME_META_KEY, JSON.stringify(payload)); } catch { /* ignore */ }
}
export function clearThemeMeta(storage) { try { storage?.removeItem?.(THEME_META_KEY); } catch { /* ignore */ } }
export function inferThemeBase(themeId, { pack, meta } = {}) {
  if (pack?.base === 'light' || pack?.base === 'dark') return pack.base;
  const id = normalizeTheme(themeId, '');
  if (id === 'light' || id === 'eyecare') return 'light';
  return id === 'dark' ? 'dark' : ((meta?.id === id && (meta.base === 'light' || meta.base === 'dark')) ? meta.base : 'dark');
}
async function withBusyBtn(btn, busyText, fn) {
  const orig = btn.textContent; btn.disabled = true; btn.textContent = busyText;
  try { await fn(); } finally { btn.disabled = false; btn.textContent = orig; }
}
export function bindThemeZipTools({ btnImport, fileInput, btnReload, invalidEl, themeEngine, onReloaded, onReloadCatalog, onActivate, toast }) {
  const showMsg = (m) => { if (m) toast?.(m); };
  if (btnImport && fileInput) {
    btnImport.addEventListener('click', () => { fileInput.value = ''; fileInput.click(); });
    fileInput.addEventListener('change', async () => {
      const file = fileInput.files?.[0];
      if (!file) return;
      await withBusyBtn(btnImport, '导入体检中…', async () => {
        try {
          let res = await themeEngine.importZip(file, { allowJs: false });
          if (res?.needs_js_confirm) {
            if (typeof confirm !== 'function' || !confirm(res.detail || '该主题包含自定义交互脚本，确认信任并导入吗？')) { showMsg('已取消导入含脚本主题'); return; }
            res = await themeEngine.importZip(file, { allowJs: true });
          }
          if (res?.ok) {
            onReloaded?.(); renderInvalidPacks(invalidEl, themeEngine.getInvalidPacks());
            if (res.theme?.id) await onActivate?.(res.theme.id);
            showMsg('✓ ' + (res.detail || `已导入并启用主题「${res.theme?.name || res.theme?.id || ''}」`));
          } else showMsg('✗ ' + (res?.detail || '主题包导入失败'));
        } catch (err) { showMsg('✗ 导入异常：' + (err?.message || String(err))); }
        finally { fileInput.value = ''; }
      });
    });
  }
  if (btnReload) {
    btnReload.addEventListener('click', () => withBusyBtn(btnReload, '扫描中…', async () => {
      try {
        const list = await themeEngine.loadCatalog();
        await (onReloadCatalog || onReloaded)?.();
        renderInvalidPacks(invalidEl, themeEngine.getInvalidPacks());
        showMsg(themeEngine.wasLastCatalogOk?.() === false ? '✗ 主题清单刷新失败，已保留当前主题偏好' : `✓ 已刷新主题清单（共 ${list.length} 套）`);
      } catch (err) { showMsg('✗ 刷新主题失败：' + (err?.message || String(err))); }
    }));
  }
}
function bindSeg(seg, key, getActive, onSelect, onPillSync) {
  const buttons = Array.from(seg.querySelectorAll('button'));
  const mark = () => { const cur = getActive(buttons); for (const b of buttons) b.classList.toggle('active', b.dataset[key] === cur); onPillSync?.(); };
  for (const b of buttons) b.onclick = () => onSelect(b.dataset[key], mark);
  mark();
}
export function buildFsSeg({ seg, state, onSelect, onPillSync }) { if (seg) bindSeg(seg, 'fs', () => state.fs, onSelect, onPillSync); }
export function buildFxSeg({ seg, state, defaultFx, onSelect, onPillSync }) {
  if (!seg) return;
  if (!seg.querySelector('button[data-fx="vivid"]')) { const vb = mk('button', '', '粒子+', { type: 'button' }); vb.dataset.fx = 'vivid'; seg.append(vb); }
  bindSeg(seg, 'fx', (btns) => (btns.some((b) => b.dataset.fx === state.fx) ? state.fx : defaultFx), (val, mark) => onSelect(val || defaultFx, mark), onPillSync);
}
export function bindCruiseRecord({ onRecord, toast }) {
  const modal = getCruiseReportModal();
  document.addEventListener('panel:cruise-record', (ev) => {
    const d = ev?.detail || {}, score = Math.max(0, Math.round(Number(d.score) || 0));
    const peakScore = Math.max(score, Math.round(Number(d.peakScore) || 0)), reason = String(d.reason || 'interact');
    if (!(score > 0 || peakScore > 0 || AUTO_REASONS.has(reason))) return;
    const rec = { ...d, score, peakScore, reason, maxCombo: Math.max(0, Math.round(Number(d.maxCombo) || 0)), tierName: String(d.tierName || '侦察星梭'), durationSec: Math.max(0, Number(d.durationSec) || 0) };
    const prev = window.__PANEL_CRUISE_BEST, isBest = score > 0 && (!prev || rec.score > (Number(prev.score) || 0));
    window.__PANEL_CRUISE_LAST = rec;
    if (isBest) window.__PANEL_CRUISE_BEST = rec;
    if (typeof toast === 'function') {
      const prefix = reason === 'blackhole_boom' ? `💥 被「${d.bhName || '吸金主线'}」黑洞吞噬爆仓：` : (REASON_PREFIX[reason] || '🚀 巡航结算：');
      toast(`${prefix}${rec.score} 分 · 最高 ${rec.maxCombo} 连击 · ${rec.tierName}${isBest ? ' 🏆新纪录' : ''}`);
    }
    if (AUTO_REASONS.has(reason) && (rec.durationSec >= 3 || peakScore > 0 || score > 0)) modal.open(rec, { isBest });
    onRecord?.();
  });
}
export function applyTheme(state, defaultFx, base) {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  if (!root) return;
  root.setAttribute('data-theme', state.theme);
  root.setAttribute('data-theme-base', (base === 'light' || base === 'dark') ? base : (state.theme === 'light' || state.theme === 'eyecare' ? 'light' : 'dark'));
  root.setAttribute('data-fs', state.fs);
  root.setAttribute('data-userfx', state.fx || defaultFx);
}
export function createThemeStudio({ seg, state, themeEngine, defaultFx, themeMsg, saveTheme, lsSetAll, lsThemes, storage, previewTheme, shellFx, segPills, toast }) {
  let switchSeq = 0, syncedOnce = false;
  const getStorage = () => { if (storage !== undefined) return storage; try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; } };
  const byId = (id) => (typeof document !== 'undefined' ? document.getElementById?.(id) : null);
  const syncButtons = () => syncThemeBtns(seg, state.theme, () => segPills?.[0]?.update());
  const persistPref = (themeId, pack) => {
    if (previewTheme) return;
    if (typeof saveTheme === 'function') saveTheme(themeId);
    else if (typeof lsSetAll === 'function' && lsThemes) lsSetAll(lsThemes, themeId);
    if (pack) writeThemeMeta(getStorage(), pack);
  };
  const finalize = (base) => { applyTheme(state, defaultFx, base); shellFx?.syncTheme?.(); pushThemeToFrames(state, themeMsg); syncButtons(); };
  async function switchTheme(code, { persist = true, silent = false, allowFallback } = {}) {
    const mySeq = ++switchSeq, requested = normalizeTheme(code);
    state.theme = requested; syncButtons();
    const catalogReady = themeEngine.isCatalogLoaded ? themeEngine.isCatalogLoaded() : true;
    const effectiveFallback = typeof allowFallback === 'boolean' ? allowFallback : catalogReady;
    const existingPack = themeEngine.getPack?.(requested) || null;
    if (persist && !previewTheme && existingPack) persistPref(existingPack.id, existingPack);
    if (!existingPack && !effectiveFallback) {
      if (persist && !previewTheme) persistPref(requested, null);
      const meta = readThemeMeta(getStorage(), requested);
      await themeEngine.activate(requested, { allowFallback: false });
      if (mySeq !== switchSeq) return null;
      finalize(inferThemeBase(requested, { meta })); return null;
    }
    const pack = await themeEngine.activate(requested, { allowFallback: effectiveFallback });
    if (mySeq !== switchSeq) return pack;
    const resolvedId = pack?.id || requested, fellBack = !!(pack && resolvedId !== requested);
    state.theme = resolvedId;
    if (!previewTheme) {
      if ((persist && !existingPack) || (fellBack && catalogReady)) persistPref(resolvedId, pack);
      else if (pack && !pack.builtin) writeThemeMeta(getStorage(), pack);
    }
    finalize(inferThemeBase(resolvedId, { pack }));
    if (!silent && pack) toast?.(fellBack ? `已回落默认主题：${pack.name}` : `✓ 已切换主题：${pack.name}`);
    return pack;
  }
  function render() {
    buildThemeSel({
      seg, state, packs: themeEngine.getPacks(), normalizeTheme, onPillSync: () => segPills?.[0]?.update(),
      onSelect: async (code, mark) => { await switchTheme(code); mark(); },
      onRemove: async (pack) => {
        if (typeof confirm === 'function' && !confirm(`确定移除本地导入的主题「${pack.name}」吗？`)) return;
        const res = await themeEngine.removePack(pack.id);
        if (res?.ok) { if (state.theme === pack.id) await switchTheme('dark', { silent: true }); render(); toast?.('✓ ' + (res.detail || '已移除主题')); }
        else toast?.('✗ ' + (res?.detail || '移除失败'));
      },
    });
    renderInvalidPacks(byId('theme-invalid'), themeEngine.getInvalidPacks());
  }
  async function syncAfterCatalog() {
    if (themeEngine.isCatalogLoaded && !themeEngine.isCatalogLoaded()) { render(); return null; }
    const desired = normalizeTheme(state.theme), matched = themeEngine.getPack?.(desired) || null;
    const needsActivate = !matched || (themeEngine.getActiveId?.() ?? null) !== desired || !syncedOnce;
    syncedOnce = true;
    if (!needsActivate) { render(); return matched; }
    const pack = await switchTheme(desired, { persist: false, silent: true, allowFallback: true });
    render();
    if (!matched && pack && pack.id !== desired) toast?.(`原主题「${desired}」不可用，已回落至「${pack.name}」`);
    return pack;
  }
  bindThemeZipTools({
    btnImport: byId('btn-theme-import'), fileInput: byId('theme-zip-input'), btnReload: byId('btn-theme-reload'), invalidEl: byId('theme-invalid'),
    themeEngine, onReloaded: render, onReloadCatalog: syncAfterCatalog, onActivate: async (id) => { await switchTheme(id, { silent: true }); render(); }, toast,
  });
  return { switchTheme, syncAfterCatalog, render };
}
export function pushThemeToFrames(state, themeMsg) {
  if (typeof document === 'undefined' || !document.querySelectorAll) return;
  for (const f of document.querySelectorAll('iframe')) try { f.contentWindow?.postMessage({ type: themeMsg, theme: state.theme, fs: state.fs }, '*'); } catch { /* ignore */ }
}
