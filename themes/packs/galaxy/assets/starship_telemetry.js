// 星河巡礼「星河交割单」运行期采样器：0.5s 采样 + 关键点强制采样 + 保峰抽稀 <=180 点 + O(1) 回撤统计
import { resolveRank, resolveSoloBadge } from './starship_config.js';

const MAX_POINTS = 180, MAX_MARKERS = 24, SAMPLE_INTERVAL = 0.5;
const MARKER_PRIO = { boom: 9, a_kill: 8, ditian: 7, bull: 6, escape: 5, b1_win: 5, b3_win: 5, lev: 4, st: 3, dna: 3, limitdown: 2, B: 1 };
const STRAT_KEYS = ['brick', 'b1', 'b2', 'b3'];

const r1 = (v) => Math.round((Number(v) || 0) * 10) / 10;
const makeEmptyStrats = () => Object.fromEntries(STRAT_KEYS.map((k) => [k, { count: 0, wins: 0, net: 0 }]));
const cloneStrats = (src) => Object.fromEntries(STRAT_KEYS.map((k) => {
  const s = src[k] || { count: 0, wins: 0, net: 0 };
  return [k, { count: s.count, wins: s.wins, net: s.net }];
}));

function buildDnaSummary(dnaCounts) {
  let topPos = null, topNeg = null;
  for (const e of Object.values(dnaCounts)) {
    if (e.sign > 0 && (!topPos || e.count > topPos.count)) topPos = e;
    if (e.sign < 0 && (!topNeg || e.count > topNeg.count)) topNeg = e;
  }
  const parts = [];
  if (topPos) parts.push(topPos.tag + (topPos.count > 1 ? ' ×' + topPos.count : ''));
  if (topNeg) parts.push('避雷' + topNeg.tag + (topNeg.count > 1 ? ' ×' + topNeg.count : ''));
  return parts.join(' · ');
}

function thinPoints(pts) {
  if (pts.length <= MAX_POINTS) return pts;
  const keep = new Uint8Array(pts.length);
  keep[0] = 1; keep[pts.length - 1] = 1;
  for (let i = 1; i < pts.length - 1; i += 1) {
    const p = pts[i], prev = pts[i - 1].s, next = pts[i + 1].s;
    if (p.pin || (p.s > prev && p.s >= next) || (p.s < prev && p.s <= next)) keep[i] = 1;
  }
  const out = pts.filter((_, i) => keep[i] || i % 2 === 0);
  if (out.length <= MAX_POINTS) return out;
  const step = out.length / MAX_POINTS;
  return [out[0], ...Array.from({ length: MAX_POINTS - 2 }, (_, k) => out[Math.floor((k + 1) * step)]), out[out.length - 1]];
}

export function createRunRecorder() {
  let points = [], markers = [], hits = {}, weather = null;
  let strategyStats = makeEmptyStrats(), dnaCounts = {};
  let lastSampleT = -99, lastFuel = 100, lastLev = 1;
  let peakScore = 0, peakAt = 0, maxDrawdown = 0, maxDrawdownPct = 0, troughAt = 0, maxLev = 1;

  function reset(nextWeather = null) {
    points = [{ t: 0, s: 0, f: 100, lev: 1, pin: true }];
    markers = [{ t: 0, s: 0, kind: 'B', label: '建仓' }];
    hits = { bull: 0, st: 0, limitdown: 0, aKill: 0, ditian: 0, escape: 0, lev: 0, graze: 0, squeeze: 0 };
    strategyStats = makeEmptyStrats(); dnaCounts = {}; weather = nextWeather;
    lastSampleT = 0; lastFuel = 100; lastLev = 1;
    peakScore = 0; peakAt = 0; maxDrawdown = 0; maxDrawdownPct = 0; troughAt = 0; maxLev = 1;
  }
  function sample(t, score, fuel, lev = 1, force = false) {
    const tt = Math.max(0, Number(t) || 0), s = Math.max(0, Math.round(Number(score) || 0));
    const f = Math.max(0, Math.min(100, Math.round(Number(fuel) || 0))), lv = Math.max(1, Number(lev) || 1);
    lastFuel = f; lastLev = lv; if (lv > maxLev) maxLev = lv;
    if (s >= peakScore) { peakScore = s; peakAt = r1(tt); }
    else if (peakScore > 0 && peakScore - s > maxDrawdown) { maxDrawdown = peakScore - s; maxDrawdownPct = Math.round((maxDrawdown / peakScore) * 100); troughAt = r1(tt); }
    if (!force && tt - lastSampleT < SAMPLE_INTERVAL) return;
    lastSampleT = tt; points.push({ t: r1(tt), s, f, lev: lv, pin: !!force });
    if (points.length > MAX_POINTS) points = thinPoints(points);
  }
  function mark(t, score, kind, label) {
    const tt = Math.max(0, Number(t) || 0), s = Math.max(0, Math.round(Number(score) || 0));
    sample(tt, s, lastFuel, lastLev, true);
    const entry = { t: r1(tt), s, kind: String(kind || 'B'), label: String(label || kind || '') };
    if (markers.length < MAX_MARKERS) { markers.push(entry); return; }
    let lowIdx = -1, lowPrio = MARKER_PRIO[entry.kind] || 1;
    for (let i = 1; i < markers.length; i += 1) { const p = MARKER_PRIO[markers[i].kind] || 1; if (p < lowPrio) { lowPrio = p; lowIdx = i; } }
    if (lowIdx >= 0) markers.splice(lowIdx, 1, entry);
  }
  function recordStrategy(key, won, delta, dna = null) {
    const slot = strategyStats[key];
    if (slot) { slot.count += 1; if (won) slot.wins += 1; slot.net += Math.round(Number(delta) || 0); }
    if (dna?.tag) {
      const cur = dnaCounts[dna.tag];
      if (cur) cur.count += 1; else dnaCounts[dna.tag] = { tag: String(dna.tag), count: 1, sign: Number(dna.sign) || (Number(dna.delta) >= 0 ? 1 : -1) };
    }
  }

  function finish({ t = 0, score = 0, fuel = 0, maxCombo = 0, tierName = '', reason = 'interact', bhName = '', weather: endWeather } = {}) {
    const finalScore = Math.max(0, Math.round(Number(score) || 0)), dur = r1(Math.max(0, Number(t) || 0));
    sample(dur, finalScore, fuel, lastLev, true);
    const rank = resolveRank({ score: finalScore, peakScore, reason, bhName, hits });
    const statsSnap = cloneStrats(strategyStats);
    return {
      score: finalScore, peakScore, peakAt, maxDrawdown, maxDrawdownPct, troughAt, maxLev,
      maxCombo: Math.max(0, Math.round(Number(maxCombo) || 0)),
      durationSec: dur, tierName: String(tierName || ''), reason: String(reason || 'interact'),
      bhName: String(bhName || ''), weather: endWeather || weather,
      rank, comment: rank.comment, hits: { ...hits }, strategyStats: statsSnap,
      soloBadge: resolveSoloBadge(statsSnap), dnaSummary: buildDnaSummary(dnaCounts),
      points: points.map(({ t: pt, s, f, lev }) => ({ t: pt, s, f, lev })),
      markers: markers.map((m) => ({ ...m })),
    };
  }

  reset(null);
  return {
    reset, sample, mark, recordStrategy, finish,
    incHit(key, delta = 1) { if (key) hits[key] = (hits[key] || 0) + (Number(delta) || 1); },
    getLive() {
      return { peakScore, peakAt, maxDrawdown, maxDrawdownPct, troughAt, maxLev, hits: { ...hits }, strategyStats: cloneStrats(strategyStats), pointCount: points.length, markerCount: markers.length };
    },
  };
}
