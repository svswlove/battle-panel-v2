// 自选池样式表、常量、模块级缓存（MOD）与格式化/存储工具
import { esc, fmtNum, pct, clsSign, code6, errText } from '/web/shared/format.js';

export { esc, code6, errText, pct };
export const num = (v, d) => fmtNum(v, d == null ? 2 : d, '—');
export const signCls = (v) => clsSign(v);

export const LS_MODE = 'wl_mode_v1', LS_VIEW = 'wl_view_v1', LS_FONT = 'wl_font_v1', STYLE_ID = 'watchlist-card-css';
export const EOD_TTL = 300000, LIVE_TTL = 15000, SECTOR_TTL = 300000;
export const PAYLOAD_CACHE_MS = 15000, LEVELS_CACHE_MS = 60000, HINTS_CACHE_MS = 300000, LONGPRESS_MS = 600;

export const MOD = {
  payload: { at: 0, data: null }, levels: { at: 0, data: null },
  hints: { at: 0, disabled: false, map: {}, cards: {}, cleanCaps: {}, fetched: new Set(), asof: null },
  eod: new Map(), live: new Map(), secEod: new Map(), secLive: new Map(),
};

export const DOT_CLS = { '多': 'dot-up', '偏多': 'dot-lean', '偏空': 'dot-cool', '空': 'dot-down' };
export const LV_CN = { YELLOW: '黄线', WHITE: '白线', EK_OPEN: '动能K下沿', EK_CLOSE: '动能K上沿', N_LOW: 'N型低点', HWM: '保本高水位' };

export const relTime = (s) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(String(s || ''));
  if (!m) return s || '—';
  const y = +m[1], mo = +m[2] - 1, da = +m[3], now = new Date();
  if (m[4] == null) {
    const dd = Math.floor((new Date(now.getFullYear(), now.getMonth(), now.getDate()) - new Date(y, mo, da)) / 86400000);
    return dd <= 0 ? '今天' : dd === 1 ? '昨天' : dd < 30 ? dd + '天前' : s.slice(0, 10);
  }
  const d = Date.now() - new Date(y, mo, da, +m[4], +m[5], +(m[6] || 0)).getTime();
  if (!isFinite(d) || d < 0) return s;
  const min = Math.floor(d / 60000), hr = Math.floor(min / 60), day = Math.floor(hr / 24);
  return min < 1 ? '刚刚' : min < 60 ? min + '分钟前' : hr < 24 ? hr + '小时前' : day < 30 ? day + '天前' : s.slice(0, 10);
};

const lsGet = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
export const readMode = () => (lsGet(LS_MODE) === 'live' ? 'live' : 'eod');
export const writeMode = (m) => lsSet(LS_MODE, m);
export const readView = () => (lsGet(LS_VIEW) === 'card' ? 'card' : 'list');
export const writeView = (v) => lsSet(LS_VIEW, v);
export const readFont = () => { const v = lsGet(LS_FONT); return (v === 'sm' || v === 'lg') ? v : 'md'; };
export const writeFont = (f) => lsSet(LS_FONT, (f === 'sm' || f === 'lg') ? f : 'md');

export const CSS = `
.wl-root{display:flex;flex-direction:column;gap:10px;color:var(--fg);position:relative;--wl-fs-name:0.86rem;--wl-fs-px:0.94rem;--wl-fs-sub:0.68rem;--wl-fs-chip:0.64rem}
.wl-root[data-wl-font="sm"]{--wl-fs-name:0.78rem;--wl-fs-px:0.84rem;--wl-fs-sub:0.62rem;--wl-fs-chip:0.58rem}
.wl-root[data-wl-font="md"]{--wl-fs-name:0.86rem;--wl-fs-px:0.94rem;--wl-fs-sub:0.68rem;--wl-fs-chip:0.64rem}
.wl-root[data-wl-font="lg"]{--wl-fs-name:0.98rem;--wl-fs-px:1.08rem;--wl-fs-sub:0.76rem;--wl-fs-chip:0.72rem}
.wl-loading{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;min-height:46vh;color:var(--dim);font-size:13px;letter-spacing:.02em}
.wl-spin{width:26px;height:26px;border-radius:50%;border:2px solid var(--line);border-top-color:var(--accent);animation:wlSpin 760ms linear infinite}
@keyframes wlSpin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.wl-spin{animation:none;border-top-color:var(--accent);opacity:.6}}
.wl-loading-txt,.wl-meta,.wl-mmdd-empty,.wl-hint-calm,.wl-mode-t,.wl-dsg.g-C,.wl-sr-cd,.wl-cd{color:var(--dim)}
.wl-meta,.wl-mmdd-empty,.wl-hint-calm,.wl-sr-cd{font-size:0.7rem}
.wl-cd{font-size:0.68rem}
.wl-sr-cd,.wl-cd,.wl-ord{font-family:var(--font-mono)}
.wl-head,.wl-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.wl-groups,.wl-summary{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.wl-title{margin:0;font-size:0.98rem;font-weight:600;color:var(--fg-strong)}
.wl-gap{flex:1 1 auto}
.wl-search{position:relative;flex:0 0 auto}
.wl-search input{width:210px;padding:4px 12px;border-radius:var(--radius-pill);border:var(--border-w) var(--border-style) var(--border-color);background:var(--card2);color:var(--fg);font:inherit;font-size:0.75rem}
.wl-search input:focus{outline:none;border-color:var(--accent)}
.wl-drop{position:absolute;right:0;top:calc(100% + 4px);z-index:6;width:320px;max-height:320px;overflow:auto;background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-md);box-shadow:var(--shadow-pop);padding:4px}
.wl-sr{display:flex;align-items:center;gap:8px;padding:5px 8px;border-radius:var(--radius-sm);cursor:pointer;font-size:0.78rem;color:var(--fg)}
.wl-sr:hover{background:var(--card2)}
.wl-sr-nm,.wl-nm,.wl-kv2,.wl-chip .wl-cnm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wl-sr-nm,.wl-nm{flex:1}
.wl-sr-tag{font-size:0.62rem;padding:0 5px;border-radius:var(--radius-sm);border:var(--border-w) var(--border-style) var(--border-color);color:var(--dim)}
.wl-sr-tag.is-sec{color:var(--accent);border-color:var(--accent)}
.wl-sr-tag.is-etf{color:var(--warn-ink,var(--warn));border-color:var(--warn)}
.wl-sr-empty{padding:8px;color:var(--dim);font-size:0.75rem;text-align:center}
.wl-mmdd{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;max-width:min(560px,50vw)}
.wl-mmdd::-webkit-scrollbar{display:none}
.wl-mmdd .wl-group{flex:none;border-color:color-mix(in srgb,var(--accent-solid) 38%,var(--border-color))}
.wl-group{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:var(--radius-pill);border:var(--border-w) var(--border-style) var(--border-color);background:var(--card2);color:var(--dim);font-size:0.72rem;cursor:pointer;user-select:none;-webkit-user-select:none}
.wl-group.is-on,.wl-view-btn.is-on,.wl-font-btn.is-on,.wl-reset-btn:hover{background:var(--accent);color:var(--accent-on);font-weight:600}
.wl-group.is-on,.wl-sw.is-live{border-color:var(--accent)}
.wl-group.is-drop{border-color:var(--accent);box-shadow:inset 0 0 0 2px var(--accent)}
.wl-group.is-drag,.wl-list-tbl tr.wl-tr.is-drag,.wl-wc.is-drag{opacity:.45}
.wl-group .wl-gn{font-size:0.62rem;opacity:.7}
.wl-group .wl-gx{opacity:.6;font-size:0.7rem}
.wl-group .wl-gx:hover,.wl-x:hover{opacity:1;color:var(--up)}
.wl-gadd{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:var(--radius-pill);border:1px dashed var(--border-color);background:transparent;color:var(--dim);font-size:0.85rem;line-height:1;cursor:pointer;font-family:inherit}
.wl-gadd:hover,.wl-chip.is-link:hover{border-color:var(--accent);color:var(--accent)}
.wl-gsep{width:1px;height:16px;background:var(--line);margin:0 2px}
.wl-ginput{border:var(--border-w) var(--border-style) var(--accent);background:var(--card);color:var(--fg);font:inherit;font-size:0.72rem;border-radius:var(--radius-pill);padding:1px 8px;outline:none;min-width:72px}
.wl-summary{padding:2px 0}
.wl-summary[hidden]{display:none}
.wl-sum-pill{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font:inherit;font-size:0.72rem;line-height:1.4;cursor:pointer;user-select:none;transition:background .12s ease,border-color .12s ease,color .12s ease}
.wl-sum-pill b{font-weight:600;color:var(--fg-strong);font-variant-numeric:tabular-nums}
.wl-sum-pill:hover{border-color:var(--accent);color:var(--fg)}
.wl-sum-pill.is-zero{opacity:.52}
.wl-sum-pill.is-on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink);font-weight:600}
.wl-sum-pill.is-bad:not(.is-zero){background:var(--danger-bg);border-color:color-mix(in srgb,var(--danger-solid) 45%,transparent);color:var(--danger-ink)}
.wl-sum-pill.is-bad.is-on{background:var(--danger-solid);border-color:var(--danger-solid);color:var(--danger-on)}
.wl-sum-pill.is-buy:not(.is-zero){background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent-solid) 42%,transparent);color:var(--accent-ink)}
.wl-sum-pill.is-buy.is-on{background:var(--accent);border-color:var(--accent);color:var(--accent-on)}
.wl-sum-pill.is-near:not(.is-zero){background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn-solid) 48%,transparent);color:var(--warn-ink)}
.wl-sum-pill.is-near.is-on{background:var(--warn-solid);border-color:var(--warn-solid);color:var(--warn-on)}
.wl-sum-pill.is-core:not(.is-zero){background:color-mix(in srgb,var(--p-purple-500) 14%,transparent);border-color:color-mix(in srgb,var(--p-purple-500) 46%,transparent);color:var(--p-purple-300)}
.wl-sum-pill.is-core.is-on{background:var(--p-purple-500);border-color:var(--p-purple-500);color:var(--accent-on)}
.wl-sum-pill[class*="is-"]:not(.is-zero) b,.wl-sum-pill.is-on b{color:inherit}
.wl-sum-sep{color:var(--line);font-size:0.72rem;user-select:none}
.wl-sum-asof{margin-left:auto;font-size:0.66rem;color:var(--dim);font-variant-numeric:tabular-nums}
.wl-mode{display:inline-flex;align-items:center;gap:6px}
.wl-view-seg,.wl-font-seg{display:inline-flex;align-items:center;border:1px solid var(--line);border-radius:var(--radius-pill);overflow:hidden;background:var(--card2)}
.wl-view-btn,.wl-font-btn{border:0;background:transparent;color:var(--dim);font:inherit;font-size:0.72rem;padding:2px 10px;cursor:pointer;line-height:1.55;transition:background .12s ease,color .12s ease}
.wl-font-btn{border-left:1px solid var(--line-soft);font-size:0.7rem;padding:2px 8px}
.wl-view-btn + .wl-view-btn{border-left:1px solid var(--line-soft)}
.wl-view-btn:hover,.wl-font-btn:hover{color:var(--fg-strong)}
.wl-font-lbl{font-size:0.68rem;color:var(--dim);padding:0 6px 0 8px;user-select:none;line-height:1.55}
.wl-mode-t{font-size:0.72rem}
.wl-mode-t.is-on{color:var(--fg-strong);font-weight:600}
.wl-sw{position:relative;width:38px;height:20px;border-radius:var(--radius-pill);border:var(--border-w) var(--border-style) var(--border-color);background:var(--card2);cursor:pointer;padding:0}
.wl-sw.is-live{background:var(--accent)}
.wl-sw i{position:absolute;top:2px;left:2px;width:14px;height:14px;border-radius:50%;background:var(--dim);transition:transform .15s,background .15s}
.wl-sw.is-live i{transform:translateX(18px);background:var(--accent-on)}
.wl-msg{font-size:0.75rem;color:var(--dim);min-height:14px}
.wl-msg.is-err,.wl-px-chg.up,.wl-kv2 b.up,.wl-dsg.g-S{color:var(--up)}
.wl-px-chg.down,.wl-kv2 b.down,.wl-dsg.g-D{color:var(--down)}
.wl-list-wrap{background:var(--card);border:1px solid var(--line-soft);border-radius:var(--radius-md);overflow:auto;box-shadow:var(--shadow-card)}
.wl-list-tbl{width:100%;border-collapse:collapse;font-size:0.78rem;font-variant-numeric:tabular-nums}
.wl-list-tbl th{position:sticky;top:0;z-index:2;background:var(--card2);color:var(--dim);font-weight:500;font-size:0.72rem;padding:8px 10px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap;user-select:none}
.wl-list-tbl th.n,.wl-list-tbl td.n{text-align:right}
.wl-list-tbl th.is-sort{cursor:pointer}
.wl-list-tbl th.is-sort:hover,.wl-list-tbl th.is-on,.wl-dsg.g-A{color:var(--accent)}
.wl-list-tbl th.is-on{font-weight:600}
.wl-list-tbl td{padding:8px 10px;border-bottom:1px solid var(--line-soft);vertical-align:middle;white-space:nowrap}
.wl-list-tbl tbody tr:last-child td{border-bottom:none}
.wl-list-tbl tbody tr:hover{background:color-mix(in srgb,var(--accent) 6%,transparent)}
.wl-list-tbl tr.wl-tr.is-risk{background:color-mix(in srgb,var(--danger-solid) 6%,transparent)}
.wl-list-tbl tr.wl-tr.is-risk td:first-child{box-shadow:inset 3px 0 0 var(--danger-solid)}
.wl-list-tbl tr.wl-tr.is-risk:hover{background:color-mix(in srgb,var(--danger-solid) 11%,transparent)}
.wl-stk-cell,.wl-sc-cell{display:flex;flex-direction:column;gap:2px}
.wl-stk-cell{min-width:118px;max-width:210px}
.wl-sc-cell{min-width:116px;line-height:1.25}
.wl-stk-top{display:inline-flex;align-items:center;gap:5px;min-width:0}
.wl-stk-top .wl-nm,.wl-px-main{font-size:0.86rem;font-weight:600;color:var(--fg-strong)}
.wl-stk-top .wl-nm{flex:0 1 auto}
.wl-stk-sub{display:flex;align-items:center;gap:6px;line-height:1.2}
.wl-px-cell{display:flex;flex-direction:column;align-items:flex-end;gap:1px;line-height:1.25}
.wl-px-chg{font-size:0.7rem;font-weight:500;color:var(--dim)}
.wl-sc-top{display:inline-flex;align-items:baseline;gap:4px}
.wl-sc-val{font-size:0.86rem;font-weight:700;color:var(--fg-strong)}
.wl-dsg{font-style:normal;font-size:0.66rem;font-weight:700}
.wl-dsg.g-B{color:var(--fg)}
.wl-sc-sec{display:inline-flex;align-items:center;gap:4px;font-size:0.68rem;color:var(--dim);min-width:0}
.wl-sec-link{cursor:pointer;color:var(--dim);overflow:hidden;text-overflow:ellipsis;max-width:9.5em}
.wl-sec-link:hover,.wl-nm.is-link:hover,.wl-cd.is-link:hover{color:var(--accent);text-decoration:underline dotted;text-underline-offset:2px}
.wl-sec-rk{font-size:0.62rem;color:var(--accent-ink);background:var(--accent-bg);padding:0 4px;border-radius:var(--radius-sm);font-weight:600}
.wl-col-hints{min-width:236px;white-space:normal}
.wl-hints{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.wl-htag{display:inline-flex;align-items:center;flex:0 0 auto;padding:1px 6px;border-radius:var(--radius-sm);border:1px solid transparent;font-size:0.65rem;line-height:1.38;white-space:nowrap}
.wl-htag.bad{background:var(--danger-bg);color:var(--danger-ink);border-color:color-mix(in srgb,var(--danger-solid) 52%,transparent);font-weight:600}
.wl-htag.warn{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn-solid) 48%,transparent)}
.wl-htag.core{background:color-mix(in srgb,var(--p-purple-500) 16%,transparent);color:var(--p-purple-300);border-color:color-mix(in srgb,var(--p-purple-500) 48%,transparent);font-weight:600}
.wl-htag.good{background:var(--accent-bg);color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent-solid) 42%,transparent)}
.wl-list-lv{font-size:0.72rem;color:var(--dim);display:inline-flex;align-items:center;gap:4px}
.wl-list-lv.is-broken,.wl-list-lv.is-near{padding:1px 6px;border-radius:var(--radius-sm)}
.wl-list-lv.is-broken{background:var(--danger-bg);border:1px solid color-mix(in srgb,var(--danger-solid) 46%,transparent);color:var(--danger-ink);font-weight:700}
.wl-list-lv.is-near{background:var(--warn-bg);border:1px solid color-mix(in srgb,var(--warn-solid) 46%,transparent);color:var(--warn-ink);font-weight:600}
.wl-list-act{text-align:right;width:62px}
.wl-act-box{display:inline-flex;align-items:center;justify-content:flex-end;gap:6px}
.wl-ord{color:var(--dim);font-size:0.7rem;cursor:grab;min-width:18px;text-align:center}
.wl-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(276px,1fr));gap:12px}
.wl-grid.is-sec{grid-template-columns:repeat(auto-fill,minmax(296px,1fr))}
.wl-wc{background:var(--card);border:1px solid var(--line-soft);border-radius:var(--radius-lg);padding:8px 9px 9px;min-height:184px;display:flex;flex-direction:column;gap:6px;cursor:grab;overflow:hidden;box-shadow:var(--shadow-card);transition:border-color .14s ease,transform .14s ease}
.wl-wc:hover{border-color:var(--line)}
.wl-wc.is-risk{border-color:color-mix(in srgb,var(--danger-solid) 62%,transparent);background:color-mix(in srgb,var(--danger-solid) 4%,var(--card))}
.wl-wc.is-core{border-color:color-mix(in srgb,var(--accent-solid) 58%,transparent)}
.wl-wc.is-sec{padding:12px 13px;min-height:244px;gap:8px}
.wl-wc-hd{display:flex;align-items:center;gap:6px;min-width:0}
.wl-nm{font-size:0.96rem;font-weight:600;color:var(--fg-strong)}
.wl-nm.is-link,.wl-cd.is-link,.wl-chip.is-link{cursor:pointer}
.wl-wc.is-sec .wl-nm{flex:0 1 auto;font-size:var(--wl-fs-name)}
.wl-card-sc{display:inline-flex;align-items:baseline;gap:2px;padding:1px 6px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);font-size:var(--wl-fs-chip);font-variant-numeric:tabular-nums;flex:0 0 auto}
.wl-card-sc b{font-weight:700;color:var(--fg-strong)}
.wl-bd{font-size:0.62rem;padding:1px 6px;border-radius:var(--radius-sm);background:var(--accent);color:var(--accent-on);font-weight:700;flex:0 0 auto}
.wl-wc .wl-bd,.wl-wc .wl-htag,.wl-wc .wl-hint-calm,.wl-wc .wl-chip,.wl-wc .wl-kv2{font-size:var(--wl-fs-chip)}
.wl-x{border:0;background:transparent;color:var(--dim);cursor:pointer;font-size:0.74rem;padding:0 3px;font-family:inherit;flex:0 0 auto}
.wl-wc.is-sec .wl-x{margin-left:auto}
.wl-chart-box{background:var(--card2);border:1px solid var(--line-soft);border-radius:var(--radius-sm);padding:6px 7px}
.wl-chart-box.is-stock{position:relative;padding:4px 5px 5px;overflow:hidden}
.wl-ov-tl,.wl-ov-tr{position:absolute;top:4px;z-index:2;display:inline-flex;align-items:baseline;gap:5px;padding:2px 6px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card) 74%,transparent);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px);border:1px solid color-mix(in srgb,var(--line) 42%,transparent);line-height:1.25}
.wl-ov-tl{left:5px;max-width:56%;min-width:0}
.wl-ov-tl .wl-nm{font-size:var(--wl-fs-name);font-weight:600;flex:0 1 auto;color:var(--fg-strong);transition:font-size .12s ease}
.wl-ov-tl .wl-cd{font-size:var(--wl-fs-sub);flex:0 0 auto;transition:font-size .12s ease}
.wl-ov-tr{right:5px;font-variant-numeric:tabular-nums}
.wl-ov-tr .wl-price{font-size:var(--wl-fs-px);font-weight:700;color:var(--fg-strong);letter-spacing:-0.01em;transition:font-size .12s ease}
.wl-ov-tr .wl-chg{font-size:var(--wl-fs-sub);font-weight:600;padding:0 5px;border-radius:var(--radius-pill);background:transparent;transition:font-size .12s ease}
.wl-ov-tr .wl-chg.up{color:var(--up);background:var(--up-bg)}
.wl-ov-tr .wl-chg.down{color:var(--down);background:var(--down-bg)}
.wl-ov-act{position:absolute;right:5px;bottom:4px;z-index:3;display:inline-flex;align-items:center;gap:4px;padding:1px 6px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 82%,transparent);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px);border:1px solid color-mix(in srgb,var(--line) 50%,transparent);opacity:0;pointer-events:none;transition:opacity .12s ease}
.wl-wc:hover .wl-ov-act,.wl-wc:focus-within .wl-ov-act{opacity:1;pointer-events:auto}
.wl-grip{color:var(--dim);font-size:0.7rem;line-height:1;cursor:grab;user-select:none;letter-spacing:-1px}
.wl-main{width:100%;height:102px;display:block;overflow:hidden}
.wl-main:empty{background:linear-gradient(180deg,transparent 49%,var(--line-soft) 49%,var(--line-soft) 51%,transparent 51%)}
.wl-sub{width:100%;height:26px;display:block;margin-top:3px;border-top:1px solid color-mix(in srgb,var(--line-soft) 65%,transparent);padding-top:2px}
.wl-sub:empty{background:var(--line-soft);opacity:.55;border-radius:2px}
.wl-wc.is-sec .wl-main{flex:2 1 48px;min-height:48px;height:auto}
.wl-wc.is-sec .wl-sub{flex:1 1 24px;min-height:24px;height:auto;border-top:0;padding-top:0;margin-top:4px}
.wl-main path,.wl-main line,.wl-wc.is-sec .wl-sub path{vector-effect:non-scaling-stroke;fill:none}
.wl-main .wl-close{stroke:var(--accent);stroke-width:1.4}
.wl-main .wl-wick.is-up{stroke:var(--up);stroke-width:1}
.wl-main .wl-wick.is-dn{stroke:var(--down);stroke-width:1}
.wl-main .wl-body.is-up,.wl-sub .wl-vol.is-up,.wl-sub .wl-live-vol.is-up{fill:var(--up)}
.wl-main .wl-body.is-dn,.wl-sub .wl-vol.is-dn,.wl-sub .wl-live-vol.is-dn{fill:var(--down)}
.wl-main .wl-yl{stroke:var(--warn);stroke-width:1.15}
.wl-main .wl-wh{stroke:var(--fg-strong);stroke-width:0.95;opacity:0.78}
.wl-sub .wl-vol{opacity:0.52}
.wl-sub .wl-amv2{stroke:var(--accent);stroke-width:1.2}
.wl-sub .wl-ma10{stroke:var(--dim);stroke-width:0.8;stroke-dasharray:2 1;opacity:0.5}
.wl-main .wl-live-px{stroke:var(--accent);stroke-width:1.5}
.wl-main .wl-live-avg{stroke:var(--warn);stroke-width:1.1}
.wl-sub .wl-live-vol{fill:var(--dim);opacity:.48}
.wl-wc .wl-empty{fill:var(--dim);font-size:9px}
.wl-wc-ft{display:flex;flex-direction:column;gap:4px;margin-top:auto}
.wl-wc-hints{display:flex;align-items:center;gap:4px;flex-wrap:nowrap;overflow:hidden;min-height:20px}
.wl-wc-hints .wl-sec-link{margin-left:auto;font-size:var(--wl-fs-chip);flex:0 1 auto;white-space:nowrap}
.wl-chip{font-size:0.62rem;padding:0 7px;border-radius:var(--radius-pill);border:var(--border-w) var(--border-style) var(--border-color);color:var(--dim);white-space:nowrap;display:inline-flex;align-items:center;gap:3px;flex:0 0 auto;height:18px;line-height:18px;font-variant-numeric:tabular-nums}
.wl-chip .wl-cnm{max-width:5.4em}
.wl-chip.is-bull{color:var(--up);border-color:var(--up);background:var(--up-bg)}
.wl-chip.is-bear{color:var(--down);border-color:var(--down);background:var(--down-bg)}
i.wl-dot{width:5px;height:5px;border-radius:50%;display:inline-block;flex:0 0 auto;background:var(--dim)}
i.wl-dot.dot-up{background:var(--up)}
i.wl-dot.dot-down{background:var(--down)}
i.wl-dot.dot-lean{background:var(--warn)}
i.wl-dot.dot-cool{background:var(--temp-cool)}
.wl-kv2{font-size:0.62rem;color:var(--dim);margin:2px 0}
.wl-kv2 b{font-weight:600;font-variant-numeric:tabular-nums;color:var(--fg)}
.wl-kv2 .wl-sep{margin:0 6px;opacity:.45}
.wl-empty-hint{color:var(--dim);font-size:0.78rem;line-height:1.7;padding:14px 2px}
.wl-filter-empty{display:flex;align-items:center;justify-content:center;gap:10px;padding:24px 12px;color:var(--dim);font-size:0.8rem;background:var(--card);border:1px solid var(--line-soft);border-radius:var(--radius-md)}
.wl-reset-btn{border:1px solid var(--accent);background:var(--accent-bg);color:var(--accent-ink);border-radius:var(--radius-pill);padding:3px 12px;font:inherit;font-size:0.72rem;font-weight:600;cursor:pointer}
.wl-src{color:var(--dim);font-size:0.6875rem;line-height:1.55}
@media (hover:none){.wl-ov-act{opacity:1;pointer-events:auto}}
@media(max-width:760px){.wl-grid,.wl-grid.is-sec{grid-template-columns:repeat(2,minmax(0,1fr))}}
`;

export function ensureStyle() {
  if (typeof document !== 'undefined' && !document.getElementById(STYLE_ID)) {
    const s = document.createElement('style'); s.id = STYLE_ID; s.textContent = CSS; document.head.appendChild(s);
  }
}
