// 自选池卡片样式、常量与基础格式化/存储工具（复用 /web/shared/format.js）
import { esc, fmtNum, pct, clsSign, code6, errText } from '/web/shared/format.js';

export { esc, code6, errText };
export const num = (v, d) => fmtNum(v, d == null ? 2 : d, '—');
export { pct };
export const signCls = (v) => clsSign(v);

export const LS_MODE = 'wl_mode_v1';
export const LS_VIEW = 'wl_view_v1';
export const STYLE_ID = 'watchlist-card-css';
export const EOD_TTL = 300000;
export const LIVE_TTL = 15000;
export const SECTOR_TTL = 300000;
export const PAYLOAD_CACHE_MS = 15000;
export const LEVELS_CACHE_MS = 60000;
export const LONGPRESS_MS = 600;

export const MOD = {
  payload: { at: 0, data: null },
  levels: { at: 0, data: null },
  eod: new Map(), live: new Map(), secEod: new Map(), secLive: new Map(),
};

export const DOT_CLS = { '多': 'dot-up', '偏多': 'dot-lean', '偏空': 'dot-cool', '空': 'dot-down' };
export const LV_CN = { YELLOW: '黄线', WHITE: '白线', EK_OPEN: '动能K下沿', EK_CLOSE: '动能K上沿',
  N_LOW: 'N型低点', HWM: '保本高水位' };

export const relTime = (s) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(String(s || ''));
  if (!m) return s || '—';
  const hasTime = m[4] != null;
  const y = +m[1], mo = +m[2] - 1, da = +m[3];
  const now = new Date();
  const dayDiff = Math.floor((new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
    - new Date(y, mo, da).getTime()) / 86400000);
  if (!hasTime) {
    if (dayDiff <= 0) return '今天';
    if (dayDiff === 1) return '昨天';
    if (dayDiff < 30) return dayDiff + '天前';
    return s.slice(0, 10);
  }
  const t = new Date(y, mo, da, +m[4], +m[5], +(m[6] || 0)).getTime();
  const d = Date.now() - t;
  if (!isFinite(d) || d < 0) return s;
  const min = Math.floor(d / 60000);
  if (min < 1) return '刚刚';
  if (min < 60) return min + '分钟前';
  const hr = Math.floor(min / 60);
  if (hr < 24) return hr + '小时前';
  const day = Math.floor(hr / 24);
  if (day < 30) return day + '天前';
  return s.slice(0, 10);
};

export function readMode() {
  try { return localStorage.getItem(LS_MODE) === 'live' ? 'live' : 'eod'; } catch (e) { return 'eod'; }
}
export function writeMode(mode) {
  try { localStorage.setItem(LS_MODE, mode); } catch (e) { /* 忽略 */ }
}
export function readView() {
  try { return localStorage.getItem(LS_VIEW) === 'card' ? 'card' : 'list'; } catch (e) { return 'list'; }
}
export function writeView(view) {
  try { localStorage.setItem(LS_VIEW, view); } catch (e) { /* 忽略 */ }
}

export const CSS = `
.wl-root{display:flex;flex-direction:column;gap:10px;color:var(--fg);position:relative}
.wl-loading{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;min-height:46vh;color:var(--dim);font-size:13px;letter-spacing:.02em}
.wl-spin{width:26px;height:26px;border-radius:50%;border:2px solid var(--line);border-top-color:var(--accent);animation:wlSpin 760ms linear infinite}
@keyframes wlSpin{to{transform:rotate(360deg)}}
.wl-loading-txt{color:var(--dim)}
@media (prefers-reduced-motion: reduce){.wl-spin{animation:none;border-top-color:var(--accent);opacity:.6}}
.wl-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.wl-title{margin:0;font-size:0.98rem;font-weight:600;color:var(--fg-strong)}
.wl-meta{color:var(--dim);font-size:0.7rem}
.wl-gap{flex:1 1 auto}
.wl-search{position:relative;flex:0 0 auto}
.wl-search input{width:210px;padding:4px 12px;border-radius:var(--radius-pill);border:var(--border-w) var(--border-style) var(--border-color);background:var(--card2);color:var(--fg);font:inherit;font-size:0.75rem}
.wl-search input:focus{outline:none;border-color:var(--accent)}
.wl-drop{position:absolute;right:0;top:calc(100% + 4px);z-index:6;width:320px;max-height:320px;overflow:auto;background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-md);box-shadow:var(--shadow-pop);padding:4px}
.wl-sr{display:flex;align-items:center;gap:8px;padding:5px 8px;border-radius:var(--radius-sm);cursor:pointer;font-size:0.78rem;color:var(--fg)}
.wl-sr:hover{background:var(--card2)}
.wl-sr-nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wl-sr-cd{color:var(--dim);font-size:0.7rem;font-family:var(--font-mono)}
.wl-sr-tag{font-size:0.62rem;padding:0 5px;border-radius:var(--radius-sm);border:var(--border-w) var(--border-style) var(--border-color);color:var(--dim)}
.wl-sr-tag.is-sec{color:var(--accent);border-color:var(--accent)}
.wl-sr-tag.is-etf{color:var(--warn-ink,var(--warn));border-color:var(--warn)}
.wl-sr-empty{padding:8px;color:var(--dim);font-size:0.75rem;text-align:center}
.wl-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.wl-groups{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.wl-mmdd{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;max-width:min(560px, 50vw)}
.wl-mmdd::-webkit-scrollbar{display:none}
.wl-mmdd .wl-group{flex:none;border-color:var(--accent-weak,var(--border-color))}
.wl-mmdd-empty{font-size:0.7rem;color:var(--dim)}
.wl-group{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:var(--radius-pill);border:var(--border-w) var(--border-style) var(--border-color);background:var(--card2);color:var(--dim);font-size:0.72rem;cursor:pointer;user-select:none;-webkit-user-select:none}
.wl-group.is-on{background:var(--accent);color:var(--accent-on);border-color:var(--accent);font-weight:600}
.wl-group.is-drop{border-color:var(--accent);box-shadow:inset 0 0 0 2px var(--accent)}
.wl-group.is-drag{opacity:.45}
.wl-group .wl-gn{font-size:0.62rem;opacity:.7}
.wl-group .wl-gx{opacity:.6;font-size:0.7rem}
.wl-group .wl-gx:hover{opacity:1;color:var(--up)}
.wl-gadd{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:var(--radius-pill);border:1px dashed var(--border-color);background:transparent;color:var(--dim);font-size:0.85rem;line-height:1;cursor:pointer;font-family:inherit}
.wl-gadd:hover{border-color:var(--accent);color:var(--accent)}
.wl-gsep{width:1px;height:16px;background:var(--line);margin:0 2px}
.wl-ginput{border:var(--border-w) var(--border-style) var(--accent);background:var(--card);color:var(--fg);font:inherit;font-size:0.72rem;border-radius:var(--radius-pill);padding:1px 8px;outline:none;min-width:72px}
.wl-mode{display:inline-flex;align-items:center;gap:6px}
.wl-view-seg{display:inline-flex;border:1px solid var(--line);border-radius:var(--radius-pill);overflow:hidden;background:var(--card2)}
.wl-view-btn{border:0;background:transparent;color:var(--dim);font:inherit;font-size:0.72rem;padding:2px 10px;cursor:pointer;line-height:1.55;transition:background .12s ease,color .12s ease}
.wl-view-btn + .wl-view-btn{border-left:1px solid var(--line-soft)}
.wl-view-btn:hover{color:var(--fg-strong)}
.wl-view-btn.is-on{background:var(--accent);color:var(--accent-on);font-weight:600}
.wl-mode-t{font-size:0.72rem;color:var(--dim)}
.wl-mode-t.is-on{color:var(--fg-strong);font-weight:600}
.wl-sw{position:relative;width:38px;height:20px;border-radius:var(--radius-pill);border:var(--border-w) var(--border-style) var(--border-color);background:var(--card2);cursor:pointer;padding:0}
.wl-sw.is-live{background:var(--accent);border-color:var(--accent)}
.wl-sw i{position:absolute;top:2px;left:2px;width:14px;height:14px;border-radius:50%;background:var(--dim);transition:transform .15s,background .15s}
.wl-sw.is-live i{transform:translateX(18px);background:var(--accent-on)}
.wl-msg{font-size:0.75rem;color:var(--dim);min-height:14px}
.wl-msg.is-err{color:var(--up)}
.wl-list-wrap{background:var(--card);border:1px solid var(--line-soft);border-radius:var(--radius-md);overflow:auto;box-shadow:var(--shadow-1,none)}
.wl-list-tbl{width:100%;border-collapse:collapse;font-size:0.78rem;font-variant-numeric:tabular-nums}
.wl-list-tbl th{position:sticky;top:0;z-index:2;background:var(--card2);color:var(--dim);font-weight:500;font-size:0.72rem;padding:8px 10px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap;user-select:none}
.wl-list-tbl th.n,.wl-list-tbl td.n{text-align:right}
.wl-list-tbl th.is-sort{cursor:pointer}
.wl-list-tbl th.is-sort:hover{color:var(--accent)}
.wl-list-tbl th.is-on{color:var(--accent);font-weight:600}
.wl-list-tbl td{padding:7px 10px;border-bottom:1px solid var(--line-soft);vertical-align:middle;white-space:nowrap}
.wl-list-tbl tbody tr:last-child td{border-bottom:none}
.wl-list-tbl tbody tr:hover{background:color-mix(in srgb,var(--accent) 6%,transparent)}
.wl-list-tbl tr.wl-tr.is-drag{opacity:.45}
.wl-list-name{display:inline-flex;align-items:center;gap:6px;max-width:190px}
.wl-list-name .wl-nm{font-size:0.84rem;flex:0 1 auto}
.wl-list-lv{font-size:0.72rem;color:var(--dim)}
.wl-list-lv b{font-weight:600;color:var(--fg)}
.wl-list-lv b.is-near{color:var(--warn)}
.wl-list-lv b.up{color:var(--up)}
.wl-list-lv b.down{color:var(--down)}
.wl-list-act{text-align:right;width:36px}
.wl-ord{color:var(--dim);font-family:var(--font-mono);font-size:0.72rem;cursor:grab;text-align:center;width:32px}
.wl-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(256px,1fr));gap:14px}
.wl-grid.is-sec{grid-template-columns:repeat(auto-fill,minmax(296px,1fr))}
.wl-wc{background:var(--card);border:1px solid var(--line-soft);border-radius:var(--radius-lg,var(--radius-md));padding:12px 13px;min-height:212px;display:flex;flex-direction:column;gap:5px;cursor:grab;overflow:hidden;box-shadow:var(--shadow-1,none);transition:border-color .14s ease,transform .14s ease}
.wl-wc:hover{border-color:var(--line)}
.wl-wc.is-sec{min-height:244px}
.wl-wc.is-drag{opacity:.45}
.wl-wc-hd{display:flex;align-items:center;gap:6px;min-width:0}
.wl-cd{font-size:0.72rem;color:var(--dim);font-family:var(--font-mono)}
.wl-nm{font-size:0.98rem;font-weight:600;flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--fg-strong)}
.wl-nm.is-link,.wl-cd.is-link{cursor:pointer}
.wl-nm.is-link:hover,.wl-cd.is-link:hover{color:var(--accent);text-decoration:underline dotted;text-underline-offset:2px}
.wl-wc.is-sec .wl-nm{flex:0 1 auto}
.wl-bd{font-size:0.62rem;padding:1px 6px;border-radius:var(--radius-sm);background:var(--accent);color:var(--accent-on);font-weight:700}
.wl-x{border:0;background:transparent;color:var(--dim);cursor:pointer;font-size:0.74rem;padding:0 3px;font-family:inherit}
.wl-x:hover{color:var(--up)}
.wl-wc.is-sec .wl-x{margin-left:auto}
.wl-px{display:flex;align-items:baseline;justify-content:space-between;margin:1px 0 2px}
.wl-price{font-size:1.45rem;font-weight:700;color:var(--fg-strong);font-variant-numeric:tabular-nums;letter-spacing:-0.01em}
.wl-chg{font-size:0.92rem;font-weight:600;font-variant-numeric:tabular-nums;padding:1px 7px;border-radius:var(--radius-pill);background:var(--card2)}
.wl-chg.up{color:var(--up);background:var(--up-bg)}
.wl-chg.down{color:var(--down);background:var(--down-bg)}
.wl-chart-box{background:var(--card2);border:1px solid var(--line-soft);border-radius:var(--radius-sm);padding:5px 6px}
.wl-main{width:100%;height:68px;display:block}
.wl-main:empty{background:linear-gradient(180deg,transparent 49%,var(--line-soft) 49%,var(--line-soft) 51%,transparent 51%)}
.wl-sub{width:100%;height:28px;display:block;margin-top:4px}
.wl-sub:empty{background:var(--line-soft);opacity:.55;border-radius:2px}
.wl-wc.is-sec .wl-main{flex:2 1 48px;min-height:48px;height:auto}
.wl-wc.is-sec .wl-sub{flex:1 1 24px;min-height:24px;height:auto}
.wl-wc.is-sec .wl-main path,.wl-wc.is-sec .wl-sub path{vector-effect:non-scaling-stroke}
.wl-main .wl-close{stroke:var(--accent);stroke-width:1.5;fill:none}
.wl-main .wl-yl{stroke:var(--warn);stroke-width:1.1;fill:none}
.wl-main .wl-wh{stroke:var(--dim);stroke-width:0.8;fill:none;stroke-dasharray:2 1;opacity:0.45}
.wl-sub .wl-amv{stroke:var(--up);stroke-width:1.2;fill:none}
.wl-sub .wl-amv-ma{stroke:var(--warn);stroke-width:0.9;fill:none;stroke-dasharray:2 1}
.wl-sub .wl-amv-wh{stroke:var(--fg);stroke-width:0.8;fill:none;opacity:0.7}
.wl-sub .wl-amv2{stroke:var(--accent);stroke-width:1.2;fill:none}
.wl-sub .wl-ma10{stroke:var(--dim);stroke-width:0.8;fill:none;stroke-dasharray:2 1;opacity:0.5}
.wl-main .wl-live-px{stroke:var(--accent);stroke-width:1.5;fill:none}
.wl-main .wl-live-avg{stroke:var(--warn);stroke-width:1.1;fill:none}
.wl-sub .wl-live-vol{fill:var(--dim);opacity:.45}
.wl-wc .wl-empty{fill:var(--dim);font-size:9px}
.wl-chips{display:flex;gap:5px;margin-top:auto;align-items:center;flex-wrap:nowrap;overflow:hidden;min-height:19px}
.wl-chip,.wl-divtag,.wl-flow{font-size:0.62rem;padding:0 7px;border-radius:var(--radius-pill);border:var(--border-w) var(--border-style) var(--border-color);color:var(--dim);white-space:nowrap;display:inline-flex;align-items:center;gap:3px;flex:0 0 auto;height:18px;line-height:18px;font-variant-numeric:tabular-nums}
.wl-chip .wl-cnm{max-width:5.4em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wl-chip.is-bull{color:var(--up);border-color:var(--up);background:var(--up-bg)}
.wl-chip.is-bear{color:var(--down);border-color:var(--down);background:var(--down-bg)}
.wl-chip.is-link{cursor:pointer}
.wl-chip.is-link:hover{border-color:var(--accent);color:var(--accent)}
i.wl-dot{width:5px;height:5px;border-radius:50%;display:inline-block;flex:0 0 auto;background:var(--dim)}
i.wl-dot.dot-up{background:var(--up)}
i.wl-dot.dot-down{background:var(--down)}
i.wl-dot.dot-lean{background:var(--warn)}
i.wl-dot.dot-cool{background:var(--temp-cool)}
i.wl-dot.dot-flat{background:var(--dim)}
.wl-divtag{color:var(--up);border-color:var(--up);background:var(--up-bg)}
.wl-divtag.is-down{color:var(--down);border-color:var(--down);background:var(--down-bg)}
.wl-flow.up{color:var(--up);border-color:var(--up);background:var(--up-bg)}
.wl-flow.down{color:var(--down);border-color:var(--down);background:var(--down-bg)}
.wl-flow.flat{color:var(--dim)}
.wl-kv2{font-size:0.62rem;color:var(--dim);margin:2px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.wl-kv2 b{font-weight:600;font-variant-numeric:tabular-nums;color:var(--fg)}
.wl-kv2 b.up{color:var(--up)}
.wl-kv2 b.down{color:var(--down)}
.wl-kv2 .wl-sep{margin:0 6px;opacity:.45}
.wl-lvrow{display:flex;gap:4px;align-items:baseline;font-size:0.62rem;color:var(--dim);margin-top:3px;white-space:nowrap;overflow:hidden}
.wl-lvrow b{font-weight:600;font-variant-numeric:tabular-nums;color:var(--fg)}
.wl-lvrow b.is-near{color:var(--warn)}
.wl-lvrow b.up{color:var(--up)}
.wl-lvrow b.down{color:var(--down)}
.wl-empty-hint{color:var(--dim);font-size:0.78rem;line-height:1.7;padding:14px 2px}
.wl-src{color:var(--dim);font-size:0.6875rem;line-height:1.55}
@media(max-width:760px){.wl-grid,.wl-grid.is-sec{grid-template-columns:repeat(2,minmax(0,1fr))}}
`;

export function ensureStyle() {
  if (typeof document !== 'undefined' && !document.getElementById(STYLE_ID)) {
    const style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = CSS;
    document.head.appendChild(style);
  }
}
