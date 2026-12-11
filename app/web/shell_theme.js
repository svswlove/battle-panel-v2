// 壳层主题工坊 / 字号 / 动效开关：支持内置三套与社区 Drop-in 主题包（零裸色）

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

export function buildThemeSel({ seg, state, packs, normalizeTheme, onSelect, onPillSync }) {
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
    for (const btn of seg.querySelectorAll('button')) {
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
    if (t.badge) {
      const bg = document.createElement('span');
      bg.className = 'ts-badge';
      bg.textContent = t.badge;
      row.append(bg);
    }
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

    btn.onclick = function () { onSelect(t.code, mark); };
    seg.append(btn);
  }
  mark();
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

export function applyTheme(state, defaultFx, base) {
  document.documentElement.setAttribute('data-theme', state.theme);
  const b = base || (state.theme === 'light' || state.theme === 'eyecare' ? 'light' : 'dark');
  document.documentElement.setAttribute('data-theme-base', b);
  document.documentElement.setAttribute('data-fs', state.fs);
  document.documentElement.setAttribute('data-userfx', state.fx || defaultFx);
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
