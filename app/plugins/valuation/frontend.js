// ============================================================================
// 估值卡 · 前端（只读托管 PEG 估值选股仪表盘 + 三主题皮肤桥 + K 线联动转发）
// ----------------------------------------------------------------------------
// 契约边界：
//   · 严守只读托管，不解析/不复制/不修改 peg_dashboard.html 原产物；
//   · 产物内点击股票/行业/右键 via postMessage 上报，校验后转发至壳既有事件
//     （`panel:open-kline` 带入当前 PEG 筛选列表、`panel:open-card`、`contextmenu`）；
//   · 监听 dark / light / eyecare 及 data-theme-base / data-fs / 社区主题包切换，
//     实时经 skin.js 将全部语义变量与字体/圆角/阴影参数同步注入 iframe。
// ============================================================================

import { applySkin } from './frontend/skin.js';
import {
  buildIndustryOpenDetail,
  collectFrameStockList,
  describeArtifactStatus,
  resolvePanelMode,
} from './frontend/helpers.js';

const STYLE_ID_CSS = 'valuation-card-css';
const REFRESH_TIMEOUT_S = 300;
const CARD_KEY = 'valuation::valuation.main';

const MSG_STOCK = 'peg:open-stock';
const MSG_INDUSTRY = 'peg:open-sector';
const MSG_CONTEXT = 'peg:context-menu';

const CSS = [
  '.val-root{display:flex;flex-direction:column;gap:10px;min-width:0;min-height:0}',
  '.val-bar.card.pv-card{display:flex;align-items:center;justify-content:space-between;gap:8px 12px;flex-wrap:wrap;padding:9px 14px;border-radius:var(--radius-lg);background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);box-shadow:var(--shadow-card),var(--card-hairline);font-size:0.74rem;color:var(--dim);flex:0 0 auto;min-width:0}',
  '.val-bar-left{display:flex;align-items:center;gap:8px 10px;flex-wrap:wrap;min-width:0}',
  '.val-bar-right{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin-left:auto}',
  '.val-title{font-size:0.88rem;font-weight:700;color:var(--fg-strong);letter-spacing:0.01em;white-space:nowrap}',
  '.val-source{display:inline-flex;align-items:center;padding:2px 8px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);color:var(--dim);font-size:0.68rem;white-space:nowrap}',
  '.val-fresh-pill{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line);font-size:0.72rem;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap;max-width:100%;overflow:hidden;text-overflow:ellipsis}',
  '.val-fresh-pill b{font-weight:600;color:var(--fg-strong)}',
  '.val-fresh-pill[data-fresh="fresh"]{background:var(--down-bg);border-color:color-mix(in srgb,var(--down) 36%,var(--line));color:var(--down-ink)}',
  '.val-fresh-pill[data-fresh="fresh"] b{color:var(--down-ink)}',
  '.val-fresh-pill[data-fresh="stale"]{background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn) 48%,var(--line));color:var(--warn-ink)}',
  '.val-fresh-pill[data-fresh="stale"] b{color:var(--warn-ink)}',
  '.val-fresh-pill[data-fresh="missing"],.val-fresh-pill[data-fresh="error"]{background:var(--danger-bg);border-color:color-mix(in srgb,var(--danger) 44%,var(--line));color:var(--danger-ink)}',
  '.val-fresh-pill[data-fresh="missing"] b,.val-fresh-pill[data-fresh="error"] b{color:var(--danger-ink)}',
  '.val-dot{position:relative;width:7px;height:7px;border-radius:50%;flex:0 0 auto;background:var(--dim)}',
  '.val-fresh-pill[data-fresh="fresh"] .val-dot{background:var(--down-solid)}',
  '.val-fresh-pill[data-fresh="stale"] .val-dot{background:var(--warn-solid)}',
  '.val-fresh-pill[data-fresh="stale"] .val-dot::after{content:"";position:absolute;inset:-3px;border-radius:50%;border:1.5px solid var(--warn-solid);opacity:0;animation:valWarnPulse 2.2s var(--ease-out) infinite}',
  '.val-fresh-pill[data-fresh="missing"] .val-dot,.val-fresh-pill[data-fresh="error"] .val-dot{background:var(--danger-solid)}',
  '@keyframes valWarnPulse{0%{transform:scale(.75);opacity:.72}70%{transform:scale(1.85);opacity:0}100%{transform:scale(1.85);opacity:0}}',
  '.val-btn{display:inline-flex;align-items:center;justify-content:center;gap:5px;height:28px;border:var(--border-w) var(--border-style) var(--border-color);background:var(--card2);color:var(--fg);border-radius:var(--radius-pill);padding:0 11px;font-size:0.73rem;font-family:inherit;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}',
  '.val-btn:hover:not(:disabled){background:var(--card3);border-color:color-mix(in srgb,var(--accent) 48%,var(--line));color:var(--fg-strong)}',
  '.val-btn:active:not(:disabled){transform:scale(.97)}',
  '.val-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}',
  '.val-btn:disabled{opacity:0.65;cursor:not-allowed}',
  '.val-refresh.is-primary{background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 48%,var(--line));color:var(--accent-ink);font-weight:600}',
  '.val-refresh.is-primary:hover:not(:disabled){background:color-mix(in srgb,var(--accent) 22%,var(--card2));border-color:var(--accent)}',
  '.val-btn.on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink);font-weight:600}',
  '.val-btn[data-state="running"]{cursor:progress;border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg);opacity:0.92}',
  '.val-btn[data-state="failed"]{border-color:var(--danger);background:var(--danger-bg);color:var(--danger-ink)}',
  '.val-frame-box.card.pv-card{position:relative;flex:1 1 auto;min-height:0;display:flex;border-radius:var(--radius-lg);overflow:hidden;border:var(--border-w) var(--border-style) var(--border-color);background:var(--bg);box-shadow:var(--shadow-card),var(--card-hairline)}',
  '.val-frame{flex:1 1 auto;width:100%;height:100%;border:0;display:block;background:var(--bg)}',
  '.val-loading{position:absolute;inset:0;z-index:4;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;background:color-mix(in srgb,var(--bg) 90%,transparent);color:var(--dim);font-size:0.78rem;transition:opacity var(--fx-fast) var(--ease-standard)}',
  '.val-loading.is-gone{opacity:0;pointer-events:none}',
  '.val-spin{width:22px;height:22px;border-radius:50%;border:2px solid color-mix(in srgb,var(--accent) 26%,transparent);border-top-color:var(--accent);animation:valSpin 760ms linear infinite}',
  '@keyframes valSpin{to{transform:rotate(360deg)}}',
  'html[data-userfx="off"] .val-loading,html[data-userfx="off"] .val-btn{transition:none}',
  'html[data-userfx="off"] .val-fresh-pill[data-fresh="stale"] .val-dot::after{animation:none;opacity:0}',
  '@media (prefers-reduced-motion: reduce){.val-loading,.val-btn{transition:none}.val-spin{animation:none;opacity:.75}.val-fresh-pill[data-fresh="stale"] .val-dot::after{animation:none;opacity:0}}',
  '.val-msg{margin:14px;padding:14px 16px;font-size:0.8rem;line-height:1.6;color:var(--fg);background:var(--danger-bg);border:var(--border-w) var(--border-style) var(--danger);border-radius:var(--radius-md);white-space:pre-wrap;word-break:break-word;align-self:flex-start;width:calc(100% - 28px)}',
  '.val-msg code{font-family:var(--font-mono);font-size:0.75rem;color:var(--fg-strong)}',
];

function injectStyle() {
  if (typeof document === 'undefined' || document.getElementById(STYLE_ID_CSS)) return;
  const s = document.createElement('style');
  s.id = STYLE_ID_CSS;
  s.textContent = CSS.join('\n');
  document.head.append(s);
}

// 高度对齐主区域可用内容盒（不抵边距，避免卡片越界切边）
function fitToStage(root, stage) {
  if (!stage) return;
  const cs = getComputedStyle(stage);
  const pt = parseFloat(cs.paddingTop) || 0;
  const pb = parseFloat(cs.paddingBottom) || 0;
  root.style.margin = '0';
  root.style.height = Math.max(320, stage.clientHeight - pt - pb) + 'px';
}

// 判定父页当前明暗档，供 iframe ?mode=light|dark 对齐首帧底色
function panelMode() {
  try {
    const themeBase = document.documentElement.getAttribute('data-theme-base');
    const bg = getComputedStyle(document.body).backgroundColor || '';
    return resolvePanelMode(themeBase, bg);
  } catch (err) {
    return 'dark';
  }
}

let activeCleanup = null;

export default {
  cards: [{
    id: 'valuation.main',
    title: '估值',
    slot: 'main',
    order: 75,
    async mount(el, ctx) {
      injectStyle();

      const root = document.createElement('div');
      root.className = 'val-root';

      const bar = document.createElement('div');
      bar.className = 'val-bar card pv-card';

      const barLeft = document.createElement('div');
      barLeft.className = 'val-bar-left';

      const title = document.createElement('span');
      title.className = 'val-title';
      title.textContent = 'PEG 估值雷达';

      const stamp = document.createElement('span');
      stamp.className = 'val-fresh-pill';
      stamp.dataset.fresh = 'loading';
      const stampDot = document.createElement('span');
      stampDot.className = 'val-dot';
      stampDot.setAttribute('aria-hidden', 'true');
      const stampBadge = document.createElement('b');
      stampBadge.textContent = '产物状态';
      const stampText = document.createElement('span');
      stampText.textContent = '读取中…';
      stamp.append(stampDot, stampBadge, stampText);

      const hint = document.createElement('span');
      hint.className = 'val-source';
      hint.textContent = '只读托管 · peg_dashboard';

      barLeft.append(title, stamp, hint);

      const barRight = document.createElement('div');
      barRight.className = 'val-bar-right';

      const refreshBtn = document.createElement('button');
      refreshBtn.type = 'button';
      refreshBtn.className = 'val-btn val-refresh is-primary';
      refreshBtn.textContent = '刷新数据';
      refreshBtn.title = '重新生成估值仪表盘（约 2 分钟，会联网）';

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'val-btn';
      btn.textContent = '重新载入';
      btn.title = '重新载入只读估值页面';

      const noteBtn = document.createElement('button');
      noteBtn.type = 'button';
      noteBtn.className = 'val-btn';
      noteBtn.textContent = '标注';
      noteBtn.title = '点估值页上任意元素写标注（再点一次退出）';

      barRight.append(refreshBtn, btn, noteBtn);
      bar.append(barLeft, barRight);

      const box = document.createElement('div');
      box.className = 'val-frame-box card pv-card';

      root.append(bar, box);
      el.append(root);

      const stage = el.parentElement;
      fitToStage(root, stage);
      let ro = null;
      if (stage && typeof ResizeObserver === 'function') {
        ro = new ResizeObserver(function () { fitToStage(root, stage); });
        ro.observe(stage);
      }

      let current = null;
      let frame = null;
      let menuCleanup = null;

      function setFreshPill(state, badge, detail, tipText) {
        stamp.dataset.fresh = state;
        stamp.title = tipText || '';
        stampBadge.textContent = badge;
        stampText.textContent = detail ? ' · ' + detail : '';
      }

      function closePanelMenu() {
        document.body.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      }

      function disarmMenuDismiss() {
        if (typeof menuCleanup === 'function') menuCleanup();
        menuCleanup = null;
      }

      function armMenuDismiss() {
        disarmMenuDismiss();
        const win = frame && frame.contentWindow;
        const doc = frame && frame.contentDocument;
        if (!win || !doc) return;
        const onPointer = function () { disarmMenuDismiss(); closePanelMenu(); };
        const onKey = function (e) { if (e.key === 'Escape') { disarmMenuDismiss(); closePanelMenu(); } };
        const onScroll = function () { disarmMenuDismiss(); closePanelMenu(); };
        doc.addEventListener('pointerdown', onPointer, true);
        doc.addEventListener('mousedown', onPointer, true);
        doc.addEventListener('keydown', onKey, true);
        win.addEventListener('scroll', onScroll, true);
        menuCleanup = function () {
          doc.removeEventListener('pointerdown', onPointer, true);
          doc.removeEventListener('mousedown', onPointer, true);
          doc.removeEventListener('keydown', onKey, true);
          win.removeEventListener('scroll', onScroll, true);
        };
      }

      function openPanelContextMenu(payload, frameRect) {
        const code = String(payload.code == null ? '' : payload.code).trim();
        if (!/^\d{6}$/.test(code)) return;
        const name = String(payload.name == null ? '' : payload.name).trim().slice(0, 24);
        const px = Math.round(frameRect.left + (Number(payload.x) || 0));
        const py = Math.round(frameRect.top + (Number(payload.y) || 0));
        const proxy = document.createElement('div');
        proxy.setAttribute('data-ctx', 'stock');
        proxy.setAttribute('data-code', code);
        proxy.setAttribute('data-name', name);
        const list = collectFrameStockList(frame && frame.contentDocument, code);
        if (list) proxy._klineList = list;
        proxy.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:0;pointer-events:none';
        document.body.append(proxy);
        proxy.dispatchEvent(new MouseEvent('contextmenu', {
          bubbles: true, cancelable: true, clientX: px, clientY: py, button: 2, buttons: 2,
        }));
        proxy.remove();
        armMenuDismiss();
      }

      const SELF_ORIGIN = window.location.origin;

      function onProductMessage(ev) {
        if (!frame || ev.source !== frame.contentWindow) return;
        if (ev.origin !== SELF_ORIGIN) return;
        const d = ev.data;
        if (!d || typeof d !== 'object') return;
        const p = (d.payload && typeof d.payload === 'object') ? d.payload : {};
        if (d.type === MSG_STOCK) {
          const code = String(p.code == null ? '' : p.code).trim();
          if (!/^\d{6}$/.test(code)) return;
          const name = String(p.name == null ? '' : p.name).trim().slice(0, 24);
          const list = collectFrameStockList(frame && frame.contentDocument, code);
          document.dispatchEvent(new CustomEvent('panel:open-kline', {
            detail: list ? { code: code, name: name, list: list } : { code: code, name: name },
            bubbles: true, cancelable: true,
          }));
          return;
        }
        if (d.type === MSG_INDUSTRY) {
          const detail = buildIndustryOpenDetail(p);
          if (!detail) return;
          document.dispatchEvent(new CustomEvent('panel:open-card', {
            detail, bubbles: true, cancelable: true,
          }));
          return;
        }
        if (d.type === MSG_CONTEXT) {
          openPanelContextMenu(p, frame.getBoundingClientRect());
        }
      }
      window.addEventListener('message', onProductMessage);

      function showMessage(text) {
        box.textContent = '';
        const msg = document.createElement('div');
        msg.className = 'val-msg';
        msg.textContent = text;
        box.append(msg);
        frame = null;
      }

      const noteCardKey = function () { return CARD_KEY; };

      function injectNote(frameEl) {
        let win = null, doc = null;
        try { win = frameEl.contentWindow; doc = frameEl.contentDocument; } catch (err) { return; }
        if (!win || !doc) return;
        try {
          if (win.__v2Note) { win.__v2Note.init({ cardKey: noteCardKey }); return; }
          if (doc.getElementById('v2-note-module')) return;
          const s = doc.createElement('script');
          s.id = 'v2-note-module';
          s.type = 'module';
          s.src = '/static/v2_note.js';
          s.addEventListener('load', function () {
            try { if (win.__v2Note) win.__v2Note.init({ cardKey: noteCardKey }); } catch (err) { /* ignore */ }
          });
          (doc.head || doc.documentElement).append(s);
        } catch (err) { /* ignore */ }
      }

      function mountFrame(url, version) {
        const veil = document.createElement('div');
        veil.className = 'val-loading';
        const spin = document.createElement('i');
        spin.className = 'val-spin';
        spin.setAttribute('aria-hidden', 'true');
        const label = document.createElement('span');
        label.textContent = '正在加载估值仪表盘…';
        veil.append(spin, label);
        let veilGone = false;
        let veilTimer = null;
        const hideVeil = function () {
          if (veilGone) return;
          veilGone = true;
          if (veilTimer) { clearTimeout(veilTimer); veilTimer = null; }
          if (!veil.parentNode) return;
          veil.classList.add('is-gone');
          setTimeout(function () { if (veil.parentNode) veil.remove(); }, 130);
        };
        veilTimer = setTimeout(hideVeil, 6000);

        const next = document.createElement('iframe');
        next.className = 'val-frame';
        next.title = 'PEG 估值选股仪表盘';
        next.setAttribute('referrerpolicy', 'no-referrer');
        next.addEventListener('load', function () {
          hideVeil();
          applySkin(next);
          injectNote(next);
          noteBtn.classList.remove('on');
          noteBtn.textContent = '标注';
        });
        const mode = panelMode();
        next.dataset.mode = mode;
        next.src = url + (version ? '?v=' + version : '?v=0') + '&mode=' + mode;
        box.textContent = '';
        box.append(next, veil);
        frame = next;
      }

      async function load(forceReload) {
        let meta = null;
        try {
          meta = await ctx.api.get('/meta');
        } catch (err) {
          setFreshPill('error', '读取失败', err && err.message ? err.message : String(err), '');
          showMessage('读取产物信息失败：' + (err && err.message ? err.message : err));
          return;
        }
        current = meta;
        const status = describeArtifactStatus(meta);
        setFreshPill(status.state, status.badge, status.detail, status.title);
        if (!meta || !meta.available) {
          showMessage(
            '还没生成估值仪表盘产物。\n' +
            '先跑：夏天-activity\\工具\\peg\\refresh_dashboard.ps1（约 140 秒，会联网）\n' +
            '产物路径：' + ((meta && meta.dir) || '') + '\\' + ((meta && meta.file) || '')
          );
          return;
        }
        if (!frame || forceReload) mountFrame(meta.url, meta.mtime);
      }

      const notify = function (text) {
        try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text } })); } catch (err) { /* ignore */ }
      };

      btn.addEventListener('click', async function () {
        btn.disabled = true;
        btn.textContent = '载入中…';
        try {
          await load(true);
          notify('✓ 估值仪表盘已重新载入');
        } finally {
          btn.disabled = false;
          btn.textContent = '重新载入';
        }
      });

      let pollTimer = null;
      let baseMtime = 0;
      let startedAt = 0;
      function stopPoll() {
        if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      }
      function setRefreshState(state, text) {
        refreshBtn.dataset.state = state;
        refreshBtn.textContent = text;
        refreshBtn.disabled = state === 'running';
        refreshBtn.classList.toggle('on', state === 'running');
      }
      async function pollRefresh() {
        const elapsed = Math.round((Date.now() - startedAt) / 1000);
        let meta = null;
        try { meta = await ctx.api.get('/meta'); } catch (err) { return; }
        if (meta && meta.available && meta.mtime && meta.mtime !== baseMtime) {
          stopPoll();
          setRefreshState('idle', '刷新数据');
          await load(true);
          return;
        }
        if (elapsed > REFRESH_TIMEOUT_S) {
          stopPoll();
          setRefreshState('failed', '刷新超时');
          setFreshPill('error', '刷新超时', '生成超过 ' + REFRESH_TIMEOUT_S + 's 仍未出新产物，请查看 工具/peg 日志', '');
          return;
        }
        setRefreshState('running', '生成中 ' + elapsed + 's');
      }
      refreshBtn.addEventListener('click', async function () {
        if (refreshBtn.disabled) return;
        const scriptKey = (current && current.refresh_script) || 'valuation_refresh';
        baseMtime = (current && current.mtime) || 0;
        startedAt = Date.now();
        setRefreshState('running', '生成中…');
        let r = null;
        try {
          r = await ctx.api.post('/api/shell/run-script', { name: scriptKey });
        } catch (err) {
          setRefreshState('failed', '刷新失败');
          setFreshPill('error', '刷新失败', err && err.message ? err.message : String(err), '');
          return;
        }
        if (!r || !r.ok) {
          if (r && r.reason === 'busy') {
            stopPoll();
            pollTimer = setInterval(pollRefresh, 3000);
            return;
          }
          setRefreshState('failed', '刷新失败');
          setFreshPill('error', '刷新未启动', (r && r.detail) || '请求失败', '');
          return;
        }
        stopPoll();
        pollTimer = setInterval(pollRefresh, 3000);
      });

      noteBtn.addEventListener('click', function () {
        const win = frame && frame.contentWindow;
        const api = win && win.__v2Note;
        if (!api) {
          noteBtn.textContent = '标注未就绪';
          notify('估值页标注模块尚未就绪，请稍候再试');
          setTimeout(function () { noteBtn.textContent = '标注'; }, 1500);
          return;
        }
        const next = !api.isOn();
        api.setMode(next);
        noteBtn.classList.toggle('on', next);
        noteBtn.textContent = next ? '标注中…' : '标注';
        notify(next ? '已进入估值页标注模式（点任意元素写意见）' : '已退出估值页标注模式');
      });

      await load(false);

      // 主题与密度同步：监听 data-theme / data-theme-base / data-fs / data-userfx 以及 panel:theme-change
      function syncTheme() {
        if (!frame || !current) return;
        applySkin(frame);
        const packLink = document.head && document.head.querySelector('link[data-theme-pack]');
        if (packLink && !packLink.sheet && packLink.dataset.valBound !== '1') {
          packLink.dataset.valBound = '1';
          packLink.addEventListener('load', function () {
            if (frame && current) applySkin(frame);
          }, { once: true });
        }
        if (frame.dataset.mode !== panelMode()) mountFrame(current.url, current.mtime);
      }

      let themeObs = null;
      if (typeof MutationObserver === 'function') {
        themeObs = new MutationObserver(syncTheme);
        themeObs.observe(document.documentElement, {
          attributes: true,
          attributeFilter: ['data-theme', 'data-theme-base', 'data-fs', 'data-density', 'data-userfx'],
        });
      }
      document.addEventListener('panel:theme-change', syncTheme);

      activeCleanup = function () {
        disarmMenuDismiss();
        stopPoll();
        if (themeObs) { themeObs.disconnect(); themeObs = null; }
        document.removeEventListener('panel:theme-change', syncTheme);
        window.removeEventListener('message', onProductMessage);
        if (ro) { ro.disconnect(); ro = null; }
        if (frame) { frame.src = 'about:blank'; frame = null; }
      };
    },

    async unmount() {
      const fn = activeCleanup;
      activeCleanup = null;
      if (typeof fn === 'function') fn();
    },
  }],
};
