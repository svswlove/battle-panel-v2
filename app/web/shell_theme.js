// 壳层主题 / 字号 / 动效开关：唯一源来自 themes.css 的 --theme-manifest

export function readManifest() {
  try {
    let raw = getComputedStyle(document.documentElement).getPropertyValue('--theme-manifest') || '';
    raw = raw.trim().replace(/^["']|["']$/g, '').trim();
    if (!raw) return [];
    return raw.split(';').map(function (entry) {
      const parts = entry.split('|');
      const code = (parts[0] || '').trim();
      return code ? { code: code, name: (parts[1] || '').trim() || code } : null;
    }).filter(Boolean);
  } catch (err) { return []; }
}

export function buildThemeSel({ seg, state, normalizeTheme, onSelect }) {
  if (!seg) return;
  const manifest = readManifest();
  const themes = manifest.length ? manifest : [
    { code: 'dark', name: '黑夜模式' },
    { code: 'light', name: '白天模式' },
    { code: 'eyecare', name: '护眼模式' },
  ];
  state.theme = normalizeTheme(state.theme);
  if (!themes.some(function (t) { return t.code === state.theme; })) state.theme = themes[0].code;

  seg.textContent = '';
  const mark = function () {
    for (const btn of seg.querySelectorAll('button')) {
      const on = btn.dataset.theme === state.theme;
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-checked', on ? 'true' : 'false');
    }
  };
  for (const t of themes) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.dataset.theme = t.code;
    btn.title = t.name;
    btn.setAttribute('role', 'radio');
    btn.textContent = t.name.replace(/模式$/, '') || t.name;
    btn.onclick = function () { onSelect(t.code, mark); };
    seg.append(btn);
  }
  mark();
}

export function buildFsSeg({ seg, state, onSelect }) {
  if (!seg) return;
  const buttons = Array.from(seg.querySelectorAll('button'));
  const mark = function () {
    for (const b of buttons) b.classList.toggle('active', b.dataset.fs === state.fs);
  };
  for (const b of buttons) {
    b.onclick = function () { onSelect(b.dataset.fs, mark); };
  }
  mark();
}

export function buildFxSeg({ seg, state, defaultFx, onSelect }) {
  if (!seg) return;
  const buttons = Array.from(seg.querySelectorAll('button'));
  const mark = function () {
    for (const b of buttons) b.classList.toggle('active', b.dataset.fx === state.fx);
  };
  for (const b of buttons) {
    b.onclick = function () { onSelect(b.dataset.fx || defaultFx, mark); };
  }
  mark();
}

export function applyTheme(state, defaultFx) {
  document.documentElement.setAttribute('data-theme', state.theme);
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
