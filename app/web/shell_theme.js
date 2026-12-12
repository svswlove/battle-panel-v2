// 壳层主题工坊 / .zip 导入与卸载 / 字号 / 动效开关（纯 ESM，零裸色）
import { createCruiseReportModal } from './shell_cruise_report.js';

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
  state.theme = normalizeTheme(state.theme);
  if (!themes.some(function (t) { return t.code === state.theme; })) state.theme = themes[0].code;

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
  return /^[a-z0-9][a-z0-9_-]{0,31}$/.test(k) ? k : (fallback || 'dark');
}

export function bindThemeZipTools({ btnImport, fileInput, btnReload, invalidEl, themeEngine, onReloaded, onActivate, toast }) {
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
        if (typeof onReloaded === 'function') onReloaded();
        renderInvalidPacks(invalidEl, themeEngine.getInvalidPacks());
        showMsg('✓ 已刷新主题清单（共 ' + list.length + ' 套）');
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
  document.documentElement.setAttribute('data-theme', state.theme);
  const b = base || (state.theme === 'light' || state.theme === 'eyecare' ? 'light' : 'dark');
  document.documentElement.setAttribute('data-theme-base', b);
  document.documentElement.setAttribute('data-fs', state.fs);
  document.documentElement.setAttribute('data-userfx', state.fx || defaultFx);
}

export function createThemeStudio({ seg, state, themeEngine, defaultFx, themeMsg, saveTheme, lsSetAll, lsThemes, previewTheme, shellFx, segPills, toast }) {
  async function switchTheme(code, { persist = true, silent = false } = {}) {
    state.theme = normalizeTheme(code);
    if (persist && !previewTheme) {
      if (typeof saveTheme === 'function') saveTheme(state.theme);
      else if (typeof lsSetAll === 'function') lsSetAll(lsThemes, state.theme);
    }
    const pack = await themeEngine.activate(state.theme);
    applyTheme(state, defaultFx, pack && pack.base);
    shellFx.syncTheme();
    pushThemeToFrames(state, themeMsg);
    if (!silent && pack && typeof toast === 'function') toast('✓ 已切换主题：' + pack.name);
  }
  function render() {
    buildThemeSel({
      seg, state, packs: themeEngine.getPacks(), normalizeTheme,
      onPillSync: function () { if (segPills[0]) segPills[0].update(); },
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
    renderInvalidPacks(document.getElementById('theme-invalid'), themeEngine.getInvalidPacks());
  }
  bindThemeZipTools({
    btnImport: document.getElementById('btn-theme-import'),
    fileInput: document.getElementById('theme-zip-input'),
    btnReload: document.getElementById('btn-theme-reload'),
    invalidEl: document.getElementById('theme-invalid'),
    themeEngine,
    onReloaded: render,
    onActivate: async function (id) { await switchTheme(id, { silent: true }); render(); },
    toast,
  });
  return { switchTheme, render };
}

export function pushThemeToFrames(state, themeMsg) {
  const frames = document.querySelectorAll('iframe');
  for (const f of frames) {
    try {
      if (f.contentWindow) {
        f.contentWindow.postMessage({ type: themeMsg, theme: state.theme, fs: state.fs }, '*');
      }
    } catch (err) { /* 跨域 frame：忽略 */ }
  }
}
