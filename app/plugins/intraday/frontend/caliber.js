// intraday 卡 · 板块轨迹口径纯函数（零状态零 DOM）
export const SESSION_OPEN = '09:30';
export const SESSION_CLOSE = '15:00';

export const snapsOf = (track) => ((track && track.snapshots) || []).filter((s) => {
  const t = (s.ts || '').slice(11, 16);
  return t >= SESSION_OPEN && t <= SESSION_CLOSE;
});

export const latestOf = (track) => {
  const s = snapsOf(track);
  return s.length ? s[s.length - 1] : null;
};

export const chgValOf = (snap, code, chg) => {
  const b = snap && snap.boards && snap.boards[code];
  return b ? (chg === 'e' ? b.chg_e : b.chg_w) : null;
};

export function shareOf(track, code, snap) {
  const base = ((track && track.weights) || {})[code];
  const b = (snap && snap.boards && snap.boards[code]) || {};
  if (base == null || b.amv_pct == null || snap.all == null) return null;
  const v = base * (1 + b.amv_pct / 100) / (1 + snap.all / 100);
  return isFinite(v) ? v : null;
}

export function contribOf(track, code, snap) {
  const sh = shareOf(track, code, snap);
  const base = ((track && track.weights) || {})[code];
  if (sh == null || base == null) return null;
  const v = (sh - base) * 10;
  return isFinite(v) ? v : null;
}

export function valOf(track, snap, code, cal) {
  const b = snap && snap.boards && snap.boards[code];
  if (!b) return null;
  if (cal === 'rel') return (b.amv_pct == null || snap.all == null) ? null : b.amv_pct - snap.all;
  if (cal === 'abs') return b.amv_pct;
  return cal === 'contrib' ? contribOf(track, code, snap) : b.amt_share;
}

export const seriesOf = (track, code, cal) => snapsOf(track).map((s) => valOf(track, s, code, cal));
export const unitOf = (cal) => (cal === 'rel' ? 'pp' : (cal === 'contrib' ? '‰' : '%'));
export const labelOf = (v, cal) => (v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + unitOf(cal));

export function gapBreak(snaps, i) {
  if (i <= 0) return false;
  const a = (snaps[i - 1] || {}).ts || '';
  const b = (snaps[i] || {}).ts || '';
  if (a.length < 19 || b.length < 19) return false;
  const ta = Date.parse(a.slice(0, 19).replace(' ', 'T'));
  const tb = Date.parse(b.slice(0, 19).replace(' ', 'T'));
  return !isNaN(ta) && !isNaN(tb) && (tb - ta) > 180000;
}

export function lineD(snaps, vals, X, Y) {
  let d = '', prev = false;
  for (let k = 0; k < vals.length; k++) {
    const v = vals[k];
    if (v == null || !isFinite(v)) { prev = false; continue; }
    d += ((!prev || gapBreak(snaps, k)) ? 'M' : 'L') + X(k).toFixed(1) + ',' + Y(v).toFixed(1) + ' ';
    prev = true;
  }
  return d.trim();
}

export function lastOf(arr) {
  for (let i = arr.length - 1; i >= 0; i--) {
    if (arr[i] != null && isFinite(arr[i])) return arr[i];
  }
  return null;
}
