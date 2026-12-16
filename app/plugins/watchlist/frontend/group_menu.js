// 自选池分组标签右键上下文菜单（支持扩展插件经 panel:watchlist-group-menu 无耦合注入菜单项）
import { esc, code6 } from './css.js';
import { copyText } from '/web/shared/dom.js';

const MENU_STYLE_ID = 'wl-group-ctx-css';
const MENU_CSS = `
.wl-gctx{position:fixed;z-index:185;min-width:196px;max-width:260px;padding:4px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop);color:var(--fg);font-size:0.78rem;user-select:none}
.wl-gctx-hd{padding:5px 9px 6px;border-bottom:1px solid var(--line-soft);display:flex;align-items:center;justify-content:space-between;gap:8px;color:var(--fg-strong);font-weight:600;font-size:0.76rem}
.wl-gctx-hd span:last-child{color:var(--dim);font-weight:400;font-size:0.7rem;font-family:var(--font-mono)}
.wl-gctx-sep{height:1px;background:var(--line-soft);margin:4px 2px}
.wl-gctx-lbl{padding:3px 9px;font-size:0.68rem;color:var(--dim)}
.wl-gctx-it{width:100%;border:0;background:transparent;color:var(--fg);font:inherit;text-align:left;padding:6px 9px;border-radius:var(--radius-sm);cursor:pointer;display:flex;align-items:center;justify-content:space-between;gap:8px;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.wl-gctx-it:hover:not(:disabled){background:color-mix(in srgb,var(--accent) 12%,transparent);color:var(--fg-strong)}
.wl-gctx-it:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.wl-gctx-it:active:not(:disabled){transform:scale(0.99)}
.wl-gctx-it:disabled{opacity:0.45;cursor:not-allowed}
.wl-gctx-it.is-danger{color:var(--danger-ink,var(--danger))}
.wl-gctx-it.is-danger:hover:not(:disabled){background:var(--danger-bg);color:var(--danger-ink,var(--danger))}
.wl-gctx-sub{font-size:0.68rem;color:var(--dim)}
.wl-gctx-pills{display:flex;gap:4px;padding:3px 6px 5px;flex-wrap:wrap}
.wl-gctx-pill{flex:1 1 auto;border:1px solid var(--line);background:var(--card2);color:var(--dim);font:inherit;font-size:0.7rem;padding:3px 6px;border-radius:var(--radius-sm);cursor:pointer;text-align:center;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.wl-gctx-pill:hover{border-color:var(--accent);color:var(--fg-strong)}
.wl-gctx-pill.is-on{background:var(--accent);border-color:var(--accent);color:var(--accent-on);font-weight:600}
.wl-gctx-pill:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.wl-gctx-pill:active{transform:scale(0.98)}
.wl-head{gap:8px;padding-bottom:6px;border-bottom:1px solid var(--line-soft)}
.wl-toolbar{display:inline-flex;align-items:center;gap:8px;flex-wrap:wrap}
.wl-tool-pill{display:inline-flex;align-items:center;gap:5px;padding:3px 11px;border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card2);color:var(--fg);font:inherit;font-size:0.72rem;line-height:1.5;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.wl-tool-pill:hover{border-color:var(--accent);color:var(--fg-strong);background:color-mix(in srgb,var(--accent) 10%,var(--card2))}
.wl-tool-pill:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.wl-tool-pill:active{transform:scale(0.98)}
.wl-pop-wrap{position:relative;display:inline-flex;align-items:center}
.wl-pop{position:absolute;right:0;top:calc(100% + 6px);z-index:160;min-width:176px;padding:10px 12px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop);display:flex;flex-direction:column;gap:8px}
.wl-pop[hidden]{display:none}
.wl-pop-row{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:0.74rem;color:var(--dim)}
.wl-bar{justify-content:space-between;gap:8px 12px;padding:2px 0}
.wl-mmdd-wrap{display:inline-flex;align-items:center;gap:6px;margin-left:auto;min-width:0;max-width:100%}
.wl-mmdd-lbl{font-size:0.68rem;color:var(--dim);letter-spacing:0.04em;flex:0 0 auto;padding:1px 6px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--accent) 10%,transparent);color:var(--accent-ink,var(--accent))}
.wl-group{position:relative;overflow:hidden;padding:3px 11px;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),box-shadow var(--fx-fast) var(--ease-standard)}
.wl-group:hover{border-color:color-mix(in srgb,var(--accent) 50%,var(--line));color:var(--fg-strong)}
`;

export function ensureMenuStyle() {
  if (typeof document === 'undefined' || document.getElementById(MENU_STYLE_ID)) return;
  const s = document.createElement('style');
  s.id = MENU_STYLE_ID;
  s.textContent = MENU_CSS;
  document.head.appendChild(s);
}

let activeClose = null;

export function closeGroupMenu() {
  if (activeClose) { const fn = activeClose; activeClose = null; fn(); }
}

export function openGroupContextMenu({ ev, pill, group, locked, isMmdd, itemsOfGroup, startRename, deleteGroup, moveGroupFirst, emit, showMsg }) {
  ensureMenuStyle();
  closeGroupMenu();
  if (!group) return;

  const items = itemsOfGroup ? itemsOfGroup(group.id) : [];
  const isSec = group.kind === 'sector';
  const menuItems = [];

  if (!locked) {
    menuItems.push({ label: '✏️ 重命名分组', onClick: () => startRename(pill) });
  }
  menuItems.push({
    label: '📋 复制组内代码',
    sub: items.length ? items.length + '只' : '空',
    disabled: !items.length,
    onClick: async () => {
      const txt = items.map((x) => (isSec ? String(x.code || '') : code6(x.code))).filter(Boolean).join('\n');
      if (!txt) return;
      try {
        await copyText(txt);
        const msg = '已复制「' + group.name + '」共 ' + items.length + ' 只代码';
        if (showMsg) showMsg(msg, false);
        if (emit) emit('panel:toast', { message: msg, tone: 'ok' });
      } catch (e) {
        if (showMsg) showMsg('复制失败', true);
      }
    },
  });
  if (!isSec) {
    menuItems.push({
      label: '📈 逐只浏览 K 线',
      sub: items.length ? '组内连播' : '',
      disabled: !items.length,
      onClick: () => {
        const list = items.map((x) => ({ code: x.code, name: x.name || '' }));
        if (list.length && emit) emit('panel:open-kline', { code: list[0].code, name: list[0].name, list: list.length >= 2 ? list : null });
      },
    });
  }
  if (!locked && !isMmdd && moveGroupFirst) {
    menuItems.push({ label: '⬆️ 移到分组最前', onClick: () => moveGroupFirst(group.id) });
  }

  // 允许扩展插件（如 ths_sync）无耦合注入分组菜单项
  const extItems = [];
  try {
    document.dispatchEvent(new CustomEvent('panel:watchlist-group-menu', {
      detail: { group, isMmdd, locked, items, pushItem: (it) => extItems.push(it) },
    }));
  } catch (e) {}

  if (extItems.length) {
    menuItems.push({ sep: true });
    for (const it of extItems) menuItems.push(it);
  }

  if (!locked) {
    menuItems.push({ sep: true });
    menuItems.push({ label: '🗑️ 删除分组', danger: true, onClick: () => deleteGroup(group.id) });
  }

  const menu = document.createElement('div');
  menu.className = 'wl-gctx';
  menu.setAttribute('role', 'menu');
  const hd = document.createElement('div');
  hd.className = 'wl-gctx-hd';
  hd.innerHTML = '<span>' + esc(group.name) + '</span><span>' + items.length + '只</span>';
  menu.appendChild(hd);

  for (const it of menuItems) {
    if (it.sep) {
      const sep = document.createElement('div');
      sep.className = 'wl-gctx-sep';
      menu.appendChild(sep);
      continue;
    }
    if (it.heading) {
      const lbl = document.createElement('div');
      lbl.className = 'wl-gctx-lbl';
      lbl.textContent = it.heading;
      menu.appendChild(lbl);
      continue;
    }
    if (Array.isArray(it.pills)) {
      const row = document.createElement('div');
      row.className = 'wl-gctx-pills';
      for (const p of it.pills) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'wl-gctx-pill' + (p.active ? ' is-on' : '');
        b.textContent = (p.active ? '✓ ' : '') + p.label;
        b.addEventListener('click', () => { closeGroupMenu(); if (p.onClick) p.onClick(); });
        row.appendChild(b);
      }
      menu.appendChild(row);
      continue;
    }
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'wl-gctx-it' + (it.danger ? ' is-danger' : '');
    btn.setAttribute('role', 'menuitem');
    btn.disabled = !!it.disabled;
    btn.innerHTML = '<span>' + esc(it.label) + '</span>' + (it.sub ? '<span class="wl-gctx-sub">' + esc(it.sub) + '</span>' : '');
    btn.addEventListener('click', () => { closeGroupMenu(); if (it.onClick) it.onClick(); });
    menu.appendChild(btn);
  }

  document.body.appendChild(menu);
  const vw = window.innerWidth, vh = window.innerHeight;
  const r = menu.getBoundingClientRect();
  const x = Math.max(8, Math.min(ev.clientX, vw - r.width - 8));
  const y = Math.max(8, Math.min(ev.clientY, vh - r.height - 8));
  menu.style.left = x + 'px';
  menu.style.top = y + 'px';

  const onDown = (e) => { if (!menu.contains(e.target)) closeGroupMenu(); };
  const onKey = (e) => { if (e.key === 'Escape') closeGroupMenu(); };
  const onScroll = () => closeGroupMenu();
  document.addEventListener('mousedown', onDown, true);
  document.addEventListener('keydown', onKey);
  window.addEventListener('scroll', onScroll, true);
  window.addEventListener('resize', onScroll);
  activeClose = () => {
    document.removeEventListener('mousedown', onDown, true);
    document.removeEventListener('keydown', onKey);
    window.removeEventListener('scroll', onScroll, true);
    window.removeEventListener('resize', onScroll);
    menu.remove();
  };
}
