// 面板 v2 壳 · 实时快讯横幅纯逻辑与模板（零 DOM 副作用）
import { esc } from './shared/format.js';

export const DEFAULT_GLOBAL_PREFS = Object.freeze({ foregroundOnly: false, sound: false, desktopNotify: false });
export const DEFAULT_NEWS_PREFS = Object.freeze({ scope: 'sa' }), DEFAULT_PREFS = Object.freeze({ ...DEFAULT_NEWS_PREFS, ...DEFAULT_GLOBAL_PREFS });
export const VALID_SCOPES = Object.freeze(['off', 'mine', 's', 'sa']), GRADE_RANK = Object.freeze({ S: 3, A: 2, B: 1, C: 0 });
export const SCOPE_LABELS = Object.freeze({ off: '已关闭', mine: '仅我的票', s: '仅 S 必看', sa: 'S+A 重点' });
export const FRESH_WINDOW_S = 1800, REPLAY_FRESH_WINDOW_S = 3600, SEEN_MAX = 600;
export const LS_GLOBAL_PREFS = 'panel_global_alert_prefs_v1', LS_PREFS = 'panel_news_banner_prefs_v1', LS_SEEN = 'panel_news_banner_seen_v1', LS_MUTE = 'panel_news_banner_mute_until_v1';

const lsJson = (k) => { try { const r = localStorage.getItem(k); return r ? JSON.parse(r) : null; } catch { return null; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch { /* 忽略 */ } };

export const normalizeGlobalPrefs = (raw) => {
  const s = raw && typeof raw === 'object' ? raw : {};
  return { foregroundOnly: Boolean(s.foregroundOnly), sound: Boolean(s.sound), desktopNotify: Boolean(s.desktopNotify) };
};
export const normalizeNewsPrefs = (raw) => {
  const s = String(raw && typeof raw === 'object' ? raw.scope || '' : '').trim().toLowerCase();
  return { scope: VALID_SCOPES.includes(s) ? s : DEFAULT_NEWS_PREFS.scope };
};
export const normalizePrefs = (raw) => ({ ...normalizeNewsPrefs(raw), ...normalizeGlobalPrefs(raw) });

export function readStoredGlobalPrefs() {
  const cur = lsJson(LS_GLOBAL_PREFS);
  if (cur) return normalizeGlobalPrefs(cur);
  const leg = lsJson(LS_PREFS);
  if (leg && typeof leg === 'object' && ('foregroundOnly' in leg || 'sound' in leg || 'desktopNotify' in leg)) {
    const migrated = normalizeGlobalPrefs(leg);
    writeStoredGlobalPrefs(migrated);
    return migrated;
  }
  return { ...DEFAULT_GLOBAL_PREFS };
}
export const writeStoredGlobalPrefs = (p) => lsSet(LS_GLOBAL_PREFS, JSON.stringify(normalizeGlobalPrefs(p)));
export const readStoredNewsPrefs = () => { const c = lsJson(LS_PREFS); return c ? normalizeNewsPrefs(c) : { ...DEFAULT_NEWS_PREFS }; };
export const writeStoredNewsPrefs = (p) => lsSet(LS_PREFS, JSON.stringify(normalizeNewsPrefs(p)));
export const readStoredPrefs = () => ({ ...readStoredGlobalPrefs(), ...readStoredNewsPrefs() });
export const writeStoredPrefs = (p) => { writeStoredGlobalPrefs(p); writeStoredNewsPrefs(p); };

export function globalStatusPillText(globalPrefs, desktopPerm) {
  const g = normalizeGlobalPrefs(globalPrefs);
  const parts = [g.foregroundOnly && '仅前台', g.sound && '提示音', g.desktopNotify && desktopPerm === 'granted' && '桌面通知'].filter(Boolean);
  return parts.length ? parts.join(' · ') : '默认静默';
}
export function readStoredSeen() {
  const m = new Map(), arr = lsJson(LS_SEEN);
  if (Array.isArray(arr)) for (const it of arr) if (Array.isArray(it) && it[0]) m.set(String(it[0]), Number(it[1]) || 1);
  return m;
}
export const writeStoredSeen = (seenMap) => lsSet(LS_SEEN, JSON.stringify([...seenMap.entries()].slice(-SEEN_MAX)));
export function readStoredMute() {
  try { const v = Number(localStorage.getItem(LS_MUTE) || 0); return Number.isFinite(v) ? v : 0; } catch { return 0; }
}
export function writeStoredMute(ts) {
  try {
    if (ts > 0) localStorage.setItem(LS_MUTE, String(Math.round(ts)));
    else if (typeof localStorage.removeItem === 'function') localStorage.removeItem(LS_MUTE);
    else localStorage.setItem(LS_MUTE, '0');
  } catch { /* 忽略 */ }
}

export function buildPreviewRow(scope) {
  const now = new Date();
  const hm = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
  const body = '这是一条本地演示快讯，用于确认顶部居中横幅样式、提示音与浏览器桌面通知效果。真实盘中将自动推送新到达的 S / A 级快讯。';
  return {
    uid: '__preview__', grade: 'S', grade_label: 'S 必看', grade_why: 'preview',
    category: '演示预览', mine: true, source: 'cls', time: hm,
    title_show: `【演示】快讯实时横幅预览：已启用 ${SCOPE_LABELS[scope] || 'S+A 重点'}（悬停暂停收起）`,
    snippet: body, content: body, codes: [], names: [],
  };
}
export function resolveReplayPrefs(prefs, replayUserOff) {
  const base = normalizePrefs(prefs);
  return { ...base, scope: replayUserOff ? 'off' : (base.scope === 'off' ? 'sa' : base.scope) };
}
export function buildLatestUrl(prefs, cursor) {
  const p = normalizePrefs(prefs);
  if (p.scope === 'off') return null;
  const qs = new URLSearchParams({ grades: p.scope === 's' ? 'S' : 'S,A' });
  if (p.scope === 'mine') qs.set('mine_only', 'true');
  qs.set('limit', '40');
  const cur = String(cursor || '').trim();
  if (cur) qs.set('cursor', cur);
  return `/api/p/news/latest?${qs}`;
}
export function rowDedupKeys(row) {
  const r = row && typeof row === 'object' ? row : {}, set = new Set();
  const add = (k) => { const s = String(k || '').trim(); if (s) set.add(s); };
  add(r.uid);
  if (Array.isArray(r.cluster_uids)) r.cluster_uids.forEach(add);
  if (r.group_id != null && String(r.group_id).trim() !== '') add(`g:${String(r.group_id).trim()}`);
  return [...set];
}
export const gradeRankOf = (row) => GRADE_RANK[String(row?.grade || '').trim().toUpperCase()] ?? 0;
export function matchScope(row, prefs) {
  const p = normalizePrefs(prefs), rank = gradeRankOf(row);
  if (p.scope === 'off' || rank < GRADE_RANK.A) return false;
  return p.scope === 's' ? rank >= GRADE_RANK.S : (p.scope === 'mine' ? Boolean(row?.mine) : true);
}
export function sortCandidates(rows) {
  return (Array.isArray(rows) ? [...rows] : []).sort((a, b) =>
    ((b?.mine ? 1 : 0) - (a?.mine ? 1 : 0)) || (gradeRankOf(b) - gradeRankOf(a))
    || ((Number(b?.source_ts) || 0) - (Number(a?.source_ts) || 0))
    || String(a?.uid || '').localeCompare(String(b?.uid || '')),
  );
}
export function pickAlertCandidates(rows, seenMap, prefs, serverTs, opts) {
  const cfg = opts && typeof opts === 'object' ? opts : {};
  const freshWindowS = Number(cfg.freshWindowS) > 0 ? Number(cfg.freshWindowS) : FRESH_WINDOW_S;
  const baseline = Boolean(cfg.baseline), refTs = Number(serverTs) > 0 ? Number(serverTs) : Math.floor(Date.now() / 1000);
  const out = [];
  for (const row of (Array.isArray(rows) ? rows : [])) {
    if (!row || !matchScope(row, prefs)) continue;
    const keys = rowDedupKeys(row);
    if (!keys.length) continue;
    const rank = gradeRankOf(row);
    const prevRank = Math.max(0, ...keys.map((k) => Number(seenMap.get(k) || 0)));
    const nextRank = Math.max(prevRank, rank);
    for (const k of keys) { seenMap.delete(k); seenMap.set(k, nextRank); }
    const ts = Number(row.source_ts) || 0;
    if (!baseline && prevRank < rank && ts > 0 && (refTs - ts) <= freshWindowS) {
      out.push({ ...row, upgraded: prevRank > 0 && rank > prevRank });
    }
  }
  while (seenMap.size > SEEN_MAX) { const o = seenMap.keys().next(); if (o.done) break; seenMap.delete(o.value); }
  return sortCandidates(out);
}

export function cleanBodyText(content, titleShow) {
  let text = String(content || '').trim();
  const t = String(titleShow || '').trim(), m = text.match(/^\s*【([^】]{4,90})】\s*/);
  if (m && t && (m[1].includes(t.slice(0, 8)) || t.includes(m[1].slice(0, 8)))) text = text.slice(m[0].length).trim();
  return text;
}
export const safeUrl = (u) => { const s = String(u ?? '').trim(); return /^https?:\/\//i.test(s) ? s : ''; };
const sourceLabel = (src) => { const s = String(src || '').trim().toLowerCase(); return ({ cls: '财联社', em: '东财' }[s] || s || '快讯'); };
const metaBadgesHtml = (row, g, gradeText) => `<span class="nb-badge ${g === 'S' ? 'is-s' : 'is-a'}">${esc(gradeText)}</span>`
  + `${row.mine ? '<span class="nb-badge is-mine">我的票</span>' : ''}${row.category ? `<span class="nb-cat">${esc(row.category)}</span>` : ''}`;

export function desktopNotificationPayload(rows) {
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length) return null;
  const top = list[0], g = String(top.grade || 'A').toUpperCase();
  const tagTxt = g === 'S' ? (top.upgraded ? '升级 S 必看' : 'S 必看') : 'A 重点';
  const names = Array.isArray(top.names) ? top.names.filter(Boolean).slice(0, 2) : [];
  return {
    title: `【${tagTxt}】${top.mine ? '我的票 · ' : ''}${top.time ? `${top.time} ` : ''}快讯`,
    body: `${names.length ? `[${names.join('、')}] ` : ''}${String(top.title_show || '').trim()}${list.length > 1 ? `（另有 ${list.length - 1} 条新快讯）` : ''}`,
    tag: `panel-v2-news-${String(top.uid || 'item')}`, uid: String(top.uid || ''),
  };
}
function stockChipsHtml(row) {
  const codes = Array.isArray(row?.codes) ? row.codes : [], names = Array.isArray(row?.names) ? row.names : [];
  if (!codes.length) return '';
  const chips = codes.slice(0, 2).map((code, i) => {
    const nm = String(names[i] || '').trim(), tip = `${nm && nm !== code ? `${nm} · ` : ''}${code} · 点击看 K 线`;
    return `<button type="button" class="nb-stk" data-open-kline="${esc(code)}" data-open-name="${esc(nm || code)}" title="${esc(tip)}">${esc(nm || String(code))}</button>`;
  }).join('');
  return `<span class="nb-stks">${chips}${Number(row?.codes_more) > 0 ? `<span class="nb-stk-more">+${Number(row.codes_more)}</span>` : ''}</span>`;
}
export function queueListHtml(queue, activeUid) {
  const list = Array.isArray(queue) ? queue : [];
  if (list.length <= 1) return '';
  const rowsHtml = list.map((r) => {
    const g = String(r.grade || 'A').toUpperCase(), cur = String(r.uid || '') === String(activeUid || '') ? ' is-cur' : '';
    return `<button type="button" class="nb-qitem${cur}" data-nb-pick-uid="${esc(r.uid)}"><span class="nb-badge ${g === 'S' ? 'is-s' : 'is-a'}">${esc(g)}</span>${r.mine ? '<span class="nb-badge is-mine">我</span>' : ''}<span class="nb-qtime">${esc(r.time || '--:--')}</span><span class="nb-qtitle">${esc(r.title_show || '')}</span></button>`;
  }).join('');
  return `<div class="nb-queue" role="list" aria-label="本批新快讯队列">${rowsHtml}</div>`;
}
export function bannerInnerHtml(row, queue, stateOpts) {
  if (!row) return '';
  const list = Array.isArray(queue) && queue.length ? queue : [row], g = String(row.grade || 'A').toUpperCase();
  const barTone = g === 'S' ? 'is-s' : (row.mine ? 'is-mine-a' : 'is-a');
  const gradeText = g === 'S' ? (row.upgraded ? '升级 S' : 'S 必看') : 'A 重点';
  const moreCnt = Math.max(0, list.length - 1), qOpen = Boolean(stateOpts?.queueOpen) && moreCnt > 0;
  return `<div class="nb-bar ${barTone}">
  <div class="nb-meta">${metaBadgesHtml(row, g, gradeText)}<span class="nb-time">${esc(row.time || '--:--')}</span></div>
  <div class="nb-main"><button type="button" class="nb-title" data-nb-act="detail" title="${esc(row.title_show || '')}">${esc(row.title_show || '')}</button>${stockChipsHtml(row)}</div>
  <div class="nb-ops">
    ${moreCnt > 0 ? `<button type="button" class="nb-qbtn${qOpen ? ' is-open' : ''}" data-nb-act="toggle-queue" aria-expanded="${qOpen ? 'true' : 'false'}">+${moreCnt} 条</button>` : ''}
    <button type="button" class="nb-act" data-nb-act="ai" title="问 AI 这条快讯有什么影响">⚡AI</button><button type="button" class="nb-act" data-nb-act="detail" title="查看完整快讯">详情</button><button type="button" class="nb-act" data-nb-act="mute" title="静音 30 分钟">静30分</button>
    <button type="button" class="nb-icon" data-nb-act="settings" title="横幅提醒设置" aria-label="横幅设置">⚙</button><button type="button" class="nb-icon nb-x" data-nb-act="close" title="关闭" aria-label="关闭">×</button>
  </div>
  <div class="nb-prog" aria-hidden="true"><span class="nb-prog-bar"></span></div>
</div>${qOpen ? queueListHtml(list, row.uid) : ''}`;
}
export function detailModalHtml(row, members, loading, error) {
  if (!row) return '';
  const g = String(row.grade || 'A').toUpperCase();
  const gradeText = g === 'S' ? 'S 必看' : (g === 'A' ? 'A 重点' : (row.grade_label || g));
  const why = String(row.grade_why || row.importance_why || '').trim(), url = safeUrl(row.url);
  const mList = Array.isArray(members) ? members : [];
  const bodyHtml = error ? `<div class="nb-m-err">${esc(error)}</div>`
    : (loading && !row.content ? '<div class="nb-m-loading">正在读取完整正文…</div>'
      : `<div class="nb-m-text">${esc(cleanBodyText(row.content || row.snippet || '', row.title_show) || row.title_show || '暂无正文')}</div>`);
  const relHtml = mList.length > 1
    ? `<div class="nb-m-rel"><div class="nb-m-rel-hd">${mList.length} 家同报</div>${mList.map((m) => {
      const mUrl = safeUrl(m.url);
      return `<div class="nb-m-rel-row${m.is_current ? ' is-cur' : ''}"><span>${esc(m.time || '')}</span><span>${esc(sourceLabel(m.source))}</span>${mUrl ? `<a href="${esc(mUrl)}" target="_blank" rel="noopener">原文 ↗</a>` : ''}</div>`;
    }).join('')}</div>` : '';
  return `<div class="nb-modal-scrim" data-nb-modal="close" role="dialog" aria-modal="true" aria-label="快讯详情"><div class="nb-modal">
  <div class="nb-m-hd">
    <div class="nb-m-meta">${metaBadgesHtml(row, g, gradeText)}<span class="nb-m-src">${esc(sourceLabel(row.source))} · ${esc(row.time || '--:--')}</span></div>
    <button type="button" class="nb-icon nb-x" data-nb-modal="close" aria-label="关闭">×</button>
  </div>
  <div class="nb-m-bd">
    <div class="nb-m-title">${esc(row.title_show || '')}</div>
    ${why ? `<div class="nb-m-why">分级依据：${esc(why)}</div>` : ''}
    ${Array.isArray(row.codes) && row.codes.length ? `<div class="nb-m-stks">${stockChipsHtml(row)}</div>` : ''}
    ${relHtml}${bodyHtml}
  </div>
  <div class="nb-m-ft">
    <button type="button" class="nb-act is-primary" data-nb-modal="ai">⚡ 问 AI 影响</button><button type="button" class="nb-act" data-nb-modal="goto-event">前往快讯页 →</button>${url ? `<a class="nb-act nb-link" href="${esc(url)}" target="_blank" rel="noopener">原文链接 ↗</a>` : ''}
  </div>
</div></div>`;
}
