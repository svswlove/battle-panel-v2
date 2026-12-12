// 事件工作台 · 纯函数与口径映射工具（零 DOM 依赖、零网络、Browser + Node 通用）。

const WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

export const ST_CLS = {
  '发酵中': 's-ferment',
  '待观察': 's-watch',
  '已落地': 's-landed',
  '已消退': 's-faded',
};

export const TY_CLS = {
  '政策': 't-policy',
  '产业': 't-industry',
  '公司': 't-company',
  '盘面': 't-market',
};

const USABILITY_MAP = {
  U1: { label: 'U1 可直交易', cls: 'is-u1' },
  U2: { label: 'U2 可催化', cls: 'is-u2' },
  U3: { label: 'U3 宏观行业', cls: 'is-u3' },
  U4: { label: 'U4 观察参考', cls: 'is-dim' },
  U5: { label: 'U5 噪声偏弱', cls: 'is-dim' },
  U0: { label: 'U0 待归类', cls: 'is-dim' },
};

const WHY_MAP = {
  focus_hit: '命中关注池/持仓',
  cls_level_a: '财联社 A 级电报',
  tradeable_with_code: '可交易且带关联标的',
  cls_level_b: '财联社 B 级电报',
};

export const esc = (s) => String(s == null ? '' : s)
  .replace(/&/g, '&amp;')
  .replace(/</g, '&lt;')
  .replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;')
  .replace(/'/g, '&#39;');

export function safeUrl(u) {
  const s = String(u == null ? '' : u).trim();
  return /^https?:\/\//i.test(s) ? s : '';
}

export function num(v) {
  return v == null || !Number.isFinite(Number(v)) ? '—' : String(Number(v));
}

export function errText(err) {
  if (!err) return '未知错误';
  const detail = err && err.payload && err.payload.detail;
  return String(detail || err.message || err);
}

export function normalizeStockCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.indexOf('.') >= 0 || !/^\d{6}$/.test(s)) return s;
  if (/^92\d{4}$/.test(s)) return s + '.BJ';
  const head = s.charAt(0);
  if (head === '6' || head === '5' || head === '9') return s + '.SH';
  if (head === '4' || head === '8') return s + '.BJ';
  return s + '.SZ';
}

export function isIndexCode(code) {
  const u = String(code || '').toUpperCase();
  if (u.endsWith('.TI') || u.endsWith('.BK') || u.startsWith('BK') || u.endsWith('.CSI')) return true;
  if (u.endsWith('.SH') && /^000\d{3}/.test(u)) return true;
  if (u.endsWith('.SZ') && /^399\d{3}/.test(u)) return true;
  return false;
}

export function isPlayableCode(code) {
  const norm = normalizeStockCode(code);
  if (!norm || isIndexCode(norm)) return false;
  return /^\d{6}\.(SH|SZ|BJ)$/.test(norm);
}

export function formatNewsDate(d8) {
  const s = String(d8 || '').trim();
  if (s.length !== 8 || !/^\d{8}$/.test(s)) return s || '—';
  const y = Number(s.slice(0, 4));
  const m = Number(s.slice(4, 6));
  const d = Number(s.slice(6, 8));
  const wd = new Date(y, m - 1, d).getDay();
  return s.slice(4, 6) + '-' + s.slice(6, 8) + ' ' + (WEEK[wd] || '');
}

export function formatClockTime(d) {
  const dt = d instanceof Date ? d : new Date();
  if (Number.isNaN(dt.getTime())) return '--:--:--';
  const p = (x) => String(x).padStart(2, '0');
  return p(dt.getHours()) + ':' + p(dt.getMinutes()) + ':' + p(dt.getSeconds());
}

export function sourceInfo(row) {
  const r = row || {};
  const srcRaw = String(r.source || '').trim().toLowerCase();
  const single = srcRaw === 'cls' ? '财联社' : (srcRaw === 'em' ? '东财' : (r.source || '快讯'));
  const grp = Number(r.group_sources || 1);
  const label = grp > 1 ? (grp + ' 家同报') : single;
  const lvl = String(r.source_level || '').trim().toUpperCase();
  const levelLabel = (lvl === 'A' || lvl === 'B') ? (lvl + '级') : '';
  const title = grp > 1
    ? (grp + ' 家同报（首发：' + single + '）')
    : (single + (levelLabel ? ' · ' + levelLabel : ''));
  return { label, single, levelLabel, title };
}

export function importanceWhyText(why) {
  const raw = String(why || '').trim();
  if (!raw) return '';
  if (raw.startsWith('event_multi:')) return '重大事件·多源同报（' + raw.slice(12) + '）';
  if (raw.startsWith('event_single:')) return '重大事件（' + raw.slice(13) + '）';
  return WHY_MAP[raw] || raw;
}

export function importanceInfo(row) {
  const n = Number((row && row.importance) || 1);
  const whyText = importanceWhyText(row && row.importance_why);
  if (n >= 3) return { level: 3, stars: '★★★', label: '★★★ 重要', cls: 'is-s3', whyText };
  if (n === 2) return { level: 2, stars: '★★', label: '★★ 关注', cls: 'is-s2', whyText };
  return { level: 1, stars: '★', label: '★ 快讯', cls: 'is-s1', whyText };
}

export function usabilityInfo(u) {
  const key = String(u || 'U0').trim().toUpperCase();
  const hit = USABILITY_MAP[key];
  return hit ? { code: key, ...hit } : { code: key || 'U0', label: key || 'U0', cls: 'is-dim' };
}

export function cleanNewsContent(content, titleShow) {
  let text = String(content || '').trim();
  const t = String(titleShow || '').trim();
  const m = text.match(/^\s*【([^】]{4,80})】\s*/);
  if (m && t && (m[1].includes(t.slice(0, 8)) || t.includes(m[1].slice(0, 8)))) {
    text = text.slice(m[0].length).trim();
  }
  return text;
}

export function agoText(days) {
  const n = Number(days);
  if (!Number.isFinite(n)) return '距今 —';
  if (n < 0) return '日期在未来';
  return n === 0 ? '今天' : ('距今 ' + n + ' 天');
}

export function spanText(ev) {
  if (!ev || ev.span_days == null) return '跨度 —';
  const approx = ev.start_precision !== 'day' || ev.last_precision !== 'day';
  return '跨度 ' + (approx ? '约 ' : '') + ev.span_days + ' 天';
}

export function gapText(n) {
  if (!n || n.gap_days == null) return '';
  return '间隔 ' + (n.gap_approx ? '约 ' : '') + n.gap_days + ' 天'
    + (n.gap_approx ? '（相邻节点有月精度，按当月 1 日相减）' : '');
}

export function statusInfo(status) {
  const s = String(status || '').trim();
  return { label: s || '—', cls: ST_CLS[s] || 's-faded' };
}

export function nodeTypeInfo(kind) {
  const k = String(kind || '').trim();
  return { label: k || '—', cls: TY_CLS[k] || 't-unknown' };
}

export function buildNewsMetaPath({ date = '', q = '' } = {}) {
  const p = new URLSearchParams();
  if (String(date || '').trim()) p.set('date', String(date).trim());
  if (String(q || '').trim()) p.set('q', String(q).trim());
  const qs = p.toString();
  return '/api/p/news/meta' + (qs ? '?' + qs : '');
}

export function buildNewsListPath({ view = 'major', date = '', q = '', code = '', days = 0, limit = 50, offset = 0 } = {}) {
  const p = new URLSearchParams({
    view: String(view || 'major'),
    limit: String(limit),
    offset: String(offset),
  });
  if (String(date || '').trim()) p.set('date', String(date).trim());
  if (String(q || '').trim()) p.set('q', String(q).trim());
  if (String(code || '').trim()) p.set('code', String(code).trim());
  if (Number(days) > 0) p.set('days', String(Number(days)));
  return '/api/p/news/list?' + p.toString();
}

export function ingestResultText(res, err) {
  if (err) {
    const retry = err && err.payload && err.payload.retry_after;
    if (retry) return { text: '抓取冷却中（约 ' + retry + 's 后可重试）', warn: true };
    return { text: '抓取失败：' + errText(err), warn: true };
  }
  if (!res) return { text: '抓取完成', warn: false };
  if (res.ok) return { text: '已抓取最新快讯', warn: false };
  if (res.reason === 'cooldown') {
    return { text: '抓取冷却中（约 ' + (res.retry_after || 60) + 's 后可重试）', warn: true };
  }
  return { text: '抓取失败：' + String(res.detail || res.reason || '未知原因'), warn: true };
}

export function readLs(key, fallback) {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v;
  } catch (e) {
    return fallback;
  }
}

export function writeLs(key, value) {
  try {
    localStorage.setItem(key, String(value));
  } catch (e) { /* 忽略受限存储异常 */ }
}

export function hasAutoIngested(key) {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      return window.sessionStorage.getItem(key) === '1';
    }
  } catch (e) { /* 忽略受限存储 */ }
  return typeof window !== 'undefined' && !!window.__evAutoIngested;
}

export function markAutoIngested(key) {
  try {
    if (typeof window !== 'undefined' && window.sessionStorage) {
      window.sessionStorage.setItem(key, '1');
    }
  } catch (e) { /* 忽略受限存储 */ }
  if (typeof window !== 'undefined') window.__evAutoIngested = true;
}

export function countTimelineStatuses(events) {
  const list = Array.isArray(events) ? events : [];
  const counts = { '全部': list.length, '发酵中': 0, '待观察': 0, '已落地': 0, '已消退': 0 };
  for (const ev of list) {
    const st = String((ev && ev.status) || '').trim();
    if (Object.prototype.hasOwnProperty.call(counts, st)) counts[st] += 1;
  }
  return counts;
}

export function filterTimelineEvents(events, { status = '全部', q = '' } = {}) {
  const list = Array.isArray(events) ? events : [];
  const st = String(status || '全部').trim();
  const kw = String(q || '').trim().toLowerCase();
  return list.filter((ev) => {
    if (!ev) return false;
    if (st && st !== '全部' && String(ev.status || '').trim() !== st) return false;
    if (!kw) return true;
    const targets = Array.isArray(ev.targets)
      ? ev.targets.map((t) => ((t && t.name) || '') + ' ' + ((t && t.code) || '')).join(' ')
      : '';
    const nodes = Array.isArray(ev.nodes)
      ? ev.nodes.map((n) => ((n && n.title) || '') + ' ' + ((n && n.fact) || '')).join(' ')
      : '';
    const hay = [ev.name, ev.topic, ev.conclusion, ev.status, targets, nodes].join(' ').toLowerCase();
    return hay.includes(kw);
  });
}
