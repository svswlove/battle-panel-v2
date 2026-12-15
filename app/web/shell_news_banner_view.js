// 面板 v2 壳 · 实时快讯顶部居中横幅纯逻辑与模板（import 期零 DOM 副作用，可直接 Node 单测）
import { esc } from './shared/format.js';

export const DEFAULT_GLOBAL_PREFS = Object.freeze({
  foregroundOnly: false,
  sound: false,
  desktopNotify: false,
});

export const DEFAULT_NEWS_PREFS = Object.freeze({
  scope: 'sa',
});

export const DEFAULT_PREFS = Object.freeze({
  scope: 'sa',
  foregroundOnly: false,
  sound: false,
  desktopNotify: false,
});

export const VALID_SCOPES = Object.freeze(['off', 'mine', 's', 'sa']);

export const SCOPE_LABELS = Object.freeze({
  off: '已关闭',
  mine: '仅我的票',
  s: '仅 S 必看',
  sa: 'S+A 重点',
});

export const GRADE_RANK = Object.freeze({ S: 3, A: 2, B: 1, C: 0 });
export const FRESH_WINDOW_S = 1800;
export const REPLAY_FRESH_WINDOW_S = 3600;
export const SEEN_MAX = 600;
export const LS_GLOBAL_PREFS = 'panel_global_alert_prefs_v1';
export const LS_PREFS = 'panel_news_banner_prefs_v1';
export const LS_SEEN = 'panel_news_banner_seen_v1';
export const LS_MUTE = 'panel_news_banner_mute_until_v1';

export function normalizeGlobalPrefs(raw) {
  const src = raw && typeof raw === 'object' ? raw : {};
  return {
    foregroundOnly: Boolean(src.foregroundOnly),
    sound: Boolean(src.sound),
    desktopNotify: Boolean(src.desktopNotify),
  };
}

export function normalizeNewsPrefs(raw) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const scopeRaw = String(src.scope || '').trim().toLowerCase();
  const scope = VALID_SCOPES.includes(scopeRaw) ? scopeRaw : DEFAULT_NEWS_PREFS.scope;
  return { scope };
}

export function readStoredGlobalPrefs() {
  try {
    const raw = localStorage.getItem(LS_GLOBAL_PREFS);
    if (raw) return normalizeGlobalPrefs(JSON.parse(raw));
    const legacy = localStorage.getItem(LS_PREFS);
    if (legacy) {
      const parsed = JSON.parse(legacy);
      if (parsed && typeof parsed === 'object' && ('foregroundOnly' in parsed || 'sound' in parsed || 'desktopNotify' in parsed)) {
        const migrated = normalizeGlobalPrefs(parsed);
        writeStoredGlobalPrefs(migrated);
        return migrated;
      }
    }
  } catch (err) { /* 忽略 */ }
  return Object.assign({}, DEFAULT_GLOBAL_PREFS);
}

export function writeStoredGlobalPrefs(prefs) {
  try { localStorage.setItem(LS_GLOBAL_PREFS, JSON.stringify(normalizeGlobalPrefs(prefs))); } catch (err) { /* 忽略 */ }
}

export function readStoredNewsPrefs() {
  try {
    const raw = localStorage.getItem(LS_PREFS);
    return raw ? normalizeNewsPrefs(JSON.parse(raw)) : Object.assign({}, DEFAULT_NEWS_PREFS);
  } catch (err) { return Object.assign({}, DEFAULT_NEWS_PREFS); }
}

export function writeStoredNewsPrefs(prefs) {
  try { localStorage.setItem(LS_PREFS, JSON.stringify(normalizeNewsPrefs(prefs))); } catch (err) { /* 忽略 */ }
}

export function globalStatusPillText(globalPrefs, desktopPerm) {
  const g = normalizeGlobalPrefs(globalPrefs);
  const parts = [];
  if (g.foregroundOnly) parts.push('仅前台');
  if (g.sound) parts.push('提示音');
  if (g.desktopNotify && desktopPerm === 'granted') parts.push('桌面通知');
  return parts.length ? parts.join(' · ') : '默认静默';
}

export function readStoredPrefs() {
  return Object.assign({}, readStoredGlobalPrefs(), readStoredNewsPrefs());
}

export function writeStoredPrefs(prefs) {
  writeStoredGlobalPrefs(prefs);
  writeStoredNewsPrefs(prefs);
}

export function readStoredSeen() {
  const m = new Map();
  try {
    const arr = JSON.parse(localStorage.getItem(LS_SEEN) || '[]');
    if (Array.isArray(arr)) {
      for (let i = 0; i < arr.length; i++) {
        const it = arr[i];
        if (Array.isArray(it) && it[0]) m.set(String(it[0]), Number(it[1]) || 1);
      }
    }
  } catch (err) { /* 忽略 */ }
  return m;
}

export function writeStoredSeen(seenMap) {
  try { localStorage.setItem(LS_SEEN, JSON.stringify(Array.from(seenMap.entries()).slice(-SEEN_MAX))); } catch (err) { /* 忽略 */ }
}

export function readStoredMute() {
  try { const v = Number(localStorage.getItem(LS_MUTE) || 0); return Number.isFinite(v) ? v : 0; } catch (err) { return 0; }
}

export function writeStoredMute(ts) {
  try {
    if (ts > 0) localStorage.setItem(LS_MUTE, String(Math.round(ts)));
    else if (typeof localStorage.removeItem === 'function') localStorage.removeItem(LS_MUTE);
    else localStorage.setItem(LS_MUTE, '0');
  } catch (err) { /* 忽略 */ }
}

export function buildPreviewRow(scope) {
  const now = new Date();
  const hm = String(now.getHours()).padStart(2, '0') + ':' + String(now.getMinutes()).padStart(2, '0');
  const body = '这是一条本地演示快讯，用于确认顶部居中横幅样式、提示音与浏览器桌面通知效果。真实盘中将自动推送新到达的 S / A 级快讯。';
  return {
    uid: '__preview__',
    grade: 'S',
    grade_label: 'S 必看',
    grade_why: 'preview',
    category: '演示预览',
    mine: true,
    source: 'cls',
    time: hm,
    title_show: '【演示】快讯实时横幅预览：已启用 ' + (SCOPE_LABELS[scope] || 'S+A 重点') + '（悬停暂停收起）',
    snippet: body,
    content: body,
    codes: [],
    names: [],
  };
}

export function normalizePrefs(raw) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const scopeRaw = String(src.scope || '').trim().toLowerCase();
  const scope = VALID_SCOPES.includes(scopeRaw) ? scopeRaw : DEFAULT_PREFS.scope;
  return {
    scope,
    foregroundOnly: Boolean(src.foregroundOnly),
    sound: Boolean(src.sound),
    desktopNotify: Boolean(src.desktopNotify),
  };
}

export function resolveReplayPrefs(prefs, replayUserOff) {
  const base = normalizePrefs(prefs);
  if (replayUserOff) return Object.assign({}, base, { scope: 'off' });
  return Object.assign({}, base, { scope: base.scope === 'off' ? 'sa' : base.scope });
}

export function buildLatestUrl(prefs, cursor) {
  const p = normalizePrefs(prefs);
  if (p.scope === 'off') return null;
  const qs = new URLSearchParams();
  qs.set('grades', p.scope === 's' ? 'S' : 'S,A');
  if (p.scope === 'mine') qs.set('mine_only', 'true');
  qs.set('limit', '40');
  const cur = String(cursor || '').trim();
  if (cur) qs.set('cursor', cur);
  return '/api/p/news/latest?' + qs.toString();
}

export function rowDedupKeys(row) {
  const r = row && typeof row === 'object' ? row : {};
  const keys = [];
  const seen = new Set();
  const add = (k) => {
    const s = String(k || '').trim();
    if (!s || seen.has(s)) return;
    seen.add(s);
    keys.push(s);
  };
  add(r.uid);
  if (Array.isArray(r.cluster_uids)) {
    for (let i = 0; i < r.cluster_uids.length; i++) add(r.cluster_uids[i]);
  }
  if (r.group_id != null && String(r.group_id).trim() !== '') {
    add('g:' + String(r.group_id).trim());
  }
  return keys;
}

export function gradeRankOf(row) {
  const g = String((row && row.grade) || '').trim().toUpperCase();
  return Object.prototype.hasOwnProperty.call(GRADE_RANK, g) ? GRADE_RANK[g] : 0;
}

export function matchScope(row, prefs) {
  const p = normalizePrefs(prefs);
  if (p.scope === 'off') return false;
  const rank = gradeRankOf(row);
  if (rank < GRADE_RANK.A) return false; // B/C 永不弹横幅
  if (p.scope === 's') return rank >= GRADE_RANK.S;
  if (p.scope === 'mine') return Boolean(row && row.mine) && rank >= GRADE_RANK.A;
  return true; // 'sa'
}

export function sortCandidates(rows) {
  const arr = Array.isArray(rows) ? rows.slice() : [];
  arr.sort(function (a, b) {
    const mineDiff = (b && b.mine ? 1 : 0) - (a && a.mine ? 1 : 0);
    if (mineDiff !== 0) return mineDiff;
    const rankDiff = gradeRankOf(b) - gradeRankOf(a);
    if (rankDiff !== 0) return rankDiff;
    const tsDiff = (Number(b && b.source_ts) || 0) - (Number(a && a.source_ts) || 0);
    if (tsDiff !== 0) return tsDiff;
    return String((a && a.uid) || '').localeCompare(String((b && b.uid) || ''));
  });
  return arr;
}

function pruneSeenMap(seenMap, maxSize) {
  const cap = Number(maxSize) > 0 ? Number(maxSize) : SEEN_MAX;
  while (seenMap.size > cap) {
    const oldest = seenMap.keys().next();
    if (oldest.done) break;
    seenMap.delete(oldest.value);
  }
}

export function pickAlertCandidates(rows, seenMap, prefs, serverTs, opts) {
  const cfg = opts && typeof opts === 'object' ? opts : {};
  const freshWindowS = Number(cfg.freshWindowS) > 0 ? Number(cfg.freshWindowS) : FRESH_WINDOW_S;
  const baseline = Boolean(cfg.baseline);
  const refTs = Number(serverTs) > 0 ? Number(serverTs) : Math.floor(Date.now() / 1000);
  const list = Array.isArray(rows) ? rows : [];
  const out = [];

  for (let i = 0; i < list.length; i++) {
    const row = list[i];
    if (!row || !matchScope(row, prefs)) continue;
    const keys = rowDedupKeys(row);
    if (!keys.length) continue;
    const rank = gradeRankOf(row);
    let prevRank = 0;
    for (let j = 0; j < keys.length; j++) {
      const r0 = Number(seenMap.get(keys[j]) || 0);
      if (r0 > prevRank) prevRank = r0;
    }
    const nextRank = Math.max(prevRank, rank);
    for (let j = 0; j < keys.length; j++) {
      seenMap.delete(keys[j]);
      seenMap.set(keys[j], nextRank);
    }
    if (baseline) continue;
    if (prevRank >= rank) continue;
    const ts = Number(row.source_ts) || 0;
    if (ts <= 0 || (refTs - ts) > freshWindowS) continue;
    out.push(Object.assign({}, row, { upgraded: prevRank > 0 && rank > prevRank }));
  }

  pruneSeenMap(seenMap, SEEN_MAX);
  return sortCandidates(out);
}

export function cleanBodyText(content, titleShow) {
  let text = String(content || '').trim();
  const t = String(titleShow || '').trim();
  const m = text.match(/^\s*【([^】]{4,90})】\s*/);
  if (m && t && (m[1].includes(t.slice(0, 8)) || t.includes(m[1].slice(0, 8)))) {
    text = text.slice(m[0].length).trim();
  }
  return text;
}

export function safeUrl(u) {
  const s = String(u == null ? '' : u).trim();
  return /^https?:\/\//i.test(s) ? s : '';
}

function sourceLabel(src) {
  const s = String(src || '').trim().toLowerCase();
  if (s === 'cls') return '财联社';
  if (s === 'em') return '东财';
  return s || '快讯';
}

export function desktopNotificationPayload(rows) {
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length) return null;
  const top = list[0];
  const g = String(top.grade || 'A').toUpperCase();
  const tagTxt = g === 'S' ? (top.upgraded ? '升级 S 必看' : 'S 必看') : 'A 重点';
  const mineTxt = top.mine ? '我的票 · ' : '';
  const timeTxt = top.time ? (top.time + ' ') : '';
  const title = '【' + tagTxt + '】' + mineTxt + timeTxt + '快讯';

  const names = Array.isArray(top.names) ? top.names.filter(Boolean).slice(0, 2) : [];
  const stkPart = names.length ? ('[' + names.join('、') + '] ') : '';
  const morePart = list.length > 1 ? ('（另有 ' + (list.length - 1) + ' 条新快讯）') : '';
  const body = stkPart + String(top.title_show || '').trim() + morePart;
  return {
    title,
    body,
    tag: 'panel-v2-news-' + String(top.uid || 'item'),
    uid: String(top.uid || ''),
  };
}

function stockChipsHtml(row) {
  const codes = Array.isArray(row && row.codes) ? row.codes : [];
  const names = Array.isArray(row && row.names) ? row.names : [];
  if (!codes.length) return '';
  const chips = codes.slice(0, 2).map(function (code, i) {
    const nm = String(names[i] || '').trim();
    const label = nm || String(code);
    const tip = (nm && nm !== code ? (nm + ' · ') : '') + code + ' · 点击看 K 线';
    return '<button type="button" class="nb-stk" data-open-kline="' + esc(code)
      + '" data-open-name="' + esc(nm || code) + '" title="' + esc(tip) + '">'
      + esc(label) + '</button>';
  }).join('');
  const more = Number(row && row.codes_more) > 0
    ? '<span class="nb-stk-more">+' + Number(row.codes_more) + '</span>'
    : '';
  return '<span class="nb-stks">' + chips + more + '</span>';
}

export function queueListHtml(queue, activeUid) {
  const list = Array.isArray(queue) ? queue : [];
  if (list.length <= 1) return '';
  const rowsHtml = list.map(function (r) {
    const g = String(r.grade || 'A').toUpperCase();
    const isAct = String(r.uid || '') === String(activeUid || '');
    return '<button type="button" class="nb-qitem' + (isAct ? ' is-cur' : '') + '" data-nb-pick-uid="' + esc(r.uid) + '">'
      + '<span class="nb-badge ' + (g === 'S' ? 'is-s' : 'is-a') + '">' + esc(g) + '</span>'
      + (r.mine ? '<span class="nb-badge is-mine">我</span>' : '')
      + '<span class="nb-qtime">' + esc(r.time || '--:--') + '</span>'
      + '<span class="nb-qtitle">' + esc(r.title_show || '') + '</span>'
      + '</button>';
  }).join('');
  return '<div class="nb-queue" role="list" aria-label="本批新快讯队列">' + rowsHtml + '</div>';
}

export function bannerInnerHtml(row, queue, stateOpts) {
  if (!row) return '';
  const opts = stateOpts && typeof stateOpts === 'object' ? stateOpts : {};
  const list = Array.isArray(queue) && queue.length ? queue : [row];
  const g = String(row.grade || 'A').toUpperCase();
  const barTone = g === 'S' ? 'is-s' : (row.mine ? 'is-mine-a' : 'is-a');
  const gradeText = g === 'S' ? (row.upgraded ? '升级 S' : 'S 必看') : 'A 重点';
  const moreCnt = Math.max(0, list.length - 1);
  const queueOpen = Boolean(opts.queueOpen) && moreCnt > 0;

  return '<div class="nb-bar ' + barTone + '">'
    + '  <div class="nb-meta">'
    + '    <span class="nb-badge ' + (g === 'S' ? 'is-s' : 'is-a') + '">' + esc(gradeText) + '</span>'
    + (row.mine ? '<span class="nb-badge is-mine">我的票</span>' : '')
    + (row.category ? '<span class="nb-cat">' + esc(row.category) + '</span>' : '')
    + '    <span class="nb-time">' + esc(row.time || '--:--') + '</span>'
    + '  </div>'
    + '  <div class="nb-main">'
    + '    <button type="button" class="nb-title" data-nb-act="detail" title="' + esc(row.title_show || '') + '">'
    + esc(row.title_show || '') + '</button>'
    + stockChipsHtml(row)
    + '  </div>'
    + '  <div class="nb-ops">'
    + (moreCnt > 0
      ? '<button type="button" class="nb-qbtn' + (queueOpen ? ' is-open' : '')
        + '" data-nb-act="toggle-queue" aria-expanded="' + (queueOpen ? 'true' : 'false') + '">+' + moreCnt + ' 条</button>'
      : '')
    + '    <button type="button" class="nb-act" data-nb-act="ai" title="问 AI 这条快讯有什么影响">⚡AI</button>'
    + '    <button type="button" class="nb-act" data-nb-act="detail" title="查看完整快讯">详情</button>'
    + '    <button type="button" class="nb-act" data-nb-act="mute" title="静音 30 分钟">静30分</button>'
    + '    <button type="button" class="nb-icon" data-nb-act="settings" title="横幅提醒设置" aria-label="横幅设置">⚙</button>'
    + '    <button type="button" class="nb-icon nb-x" data-nb-act="close" title="关闭" aria-label="关闭">×</button>'
    + '  </div>'
    + '  <div class="nb-prog" aria-hidden="true"><span class="nb-prog-bar"></span></div>'
    + '</div>'
    + (queueOpen ? queueListHtml(list, row.uid) : '');
}

export function detailModalHtml(row, members, loading, error) {
  if (!row) return '';
  const g = String(row.grade || 'A').toUpperCase();
  const gradeText = g === 'S' ? 'S 必看' : (g === 'A' ? 'A 重点' : (row.grade_label || g));
  const why = String(row.grade_why || row.importance_why || '').trim();
  const url = safeUrl(row.url);
  const mList = Array.isArray(members) ? members : [];
  const bodyRaw = cleanBodyText(row.content || row.snippet || '', row.title_show);
  const bodyHtml = error
    ? '<div class="nb-m-err">' + esc(error) + '</div>'
    : (loading && !row.content
      ? '<div class="nb-m-loading">正在读取完整正文…</div>'
      : '<div class="nb-m-text">' + esc(bodyRaw || row.title_show || '暂无正文') + '</div>');

  const relHtml = mList.length > 1
    ? '<div class="nb-m-rel"><div class="nb-m-rel-hd">' + mList.length + ' 家同报</div>'
      + mList.map(function (m) {
        const mUrl = safeUrl(m.url);
        return '<div class="nb-m-rel-row' + (m.is_current ? ' is-cur' : '') + '">'
          + '<span>' + esc(m.time || '') + '</span>'
          + '<span>' + esc(sourceLabel(m.source)) + '</span>'
          + (mUrl ? '<a href="' + esc(mUrl) + '" target="_blank" rel="noopener">原文 ↗</a>' : '')
          + '</div>';
      }).join('')
      + '</div>'
    : '';

  return '<div class="nb-modal-scrim" data-nb-modal="close" role="dialog" aria-modal="true" aria-label="快讯详情">'
    + '  <div class="nb-modal">'
    + '    <div class="nb-m-hd">'
    + '      <div class="nb-m-meta">'
    + '        <span class="nb-badge ' + (g === 'S' ? 'is-s' : 'is-a') + '">' + esc(gradeText) + '</span>'
    + (row.mine ? '<span class="nb-badge is-mine">我的票</span>' : '')
    + (row.category ? '<span class="nb-cat">' + esc(row.category) + '</span>' : '')
    + '        <span class="nb-m-src">' + esc(sourceLabel(row.source)) + ' · ' + esc(row.time || '--:--') + '</span>'
    + '      </div>'
    + '      <button type="button" class="nb-icon nb-x" data-nb-modal="close" aria-label="关闭">×</button>'
    + '    </div>'
    + '    <div class="nb-m-bd">'
    + '      <div class="nb-m-title">' + esc(row.title_show || '') + '</div>'
    + (why ? '<div class="nb-m-why">分级依据：' + esc(why) + '</div>' : '')
    + (Array.isArray(row.codes) && row.codes.length ? '<div class="nb-m-stks">' + stockChipsHtml(row) + '</div>' : '')
    + relHtml
    + bodyHtml
    + '    </div>'
    + '    <div class="nb-m-ft">'
    + '      <button type="button" class="nb-act is-primary" data-nb-modal="ai">⚡ 问 AI 影响</button>'
    + '      <button type="button" class="nb-act" data-nb-modal="goto-event">前往快讯页 →</button>'
    + (url ? '<a class="nb-act nb-link" href="' + esc(url) + '" target="_blank" rel="noopener">原文链接 ↗</a>' : '')
    + '    </div>'
    + '  </div>'
    + '</div>';
}
