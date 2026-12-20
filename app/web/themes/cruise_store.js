// 星河巡礼（galaxy）彩蛋巡航最高分与上局结算 localStorage 持久化辅助（纯 ESM，零 DOM 耦合）
export const CRUISE_BEST_KEY = 'panel_cruise_best';
export const CRUISE_LAST_KEY = 'panel_cruise_last';

const getLocalStorage = (storage) => {
  if (storage !== undefined) return storage;
  try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; }
};

export function validCruiseRec(p) {
  if (!p || typeof p !== 'object') return null;
  const score = Math.max(0, Math.round(Number(p.score) || 0));
  const peakScore = Math.max(score, Math.round(Number(p.peakScore) || 0));
  if (!(score > 0 || peakScore > 0)) return null;
  return {
    ...p,
    score,
    peakScore,
    maxCombo: Math.max(0, Math.round(Number(p.maxCombo) || 0)),
    tierName: String(p.tierName || '侦察星梭'),
    durationSec: Math.max(0, Number(p.durationSec) || 0),
  };
}

export function readCruiseRecord(key, storage) {
  const ls = getLocalStorage(storage);
  if (!ls?.getItem) return null;
  try { return validCruiseRec(JSON.parse(ls.getItem(key) || 'null')); } catch { return null; }
}

export function writeCruiseRecord(key, rec, storage) {
  const ls = getLocalStorage(storage);
  if (!ls?.setItem || !rec) return;
  try { ls.setItem(key, JSON.stringify(rec)); } catch {
    try {
      const compact = {
        score: rec.score, peakScore: rec.peakScore, reason: rec.reason,
        maxCombo: rec.maxCombo, tierName: rec.tierName, durationSec: rec.durationSec,
        bhName: rec.bhName, at: rec.at || Date.now(),
      };
      ls.setItem(key, JSON.stringify(compact));
    } catch {}
  }
}

export function hydrateCruiseRecords(win = (typeof window !== 'undefined' ? window : null), storage) {
  if (!win) return;
  if (!validCruiseRec(win.__PANEL_CRUISE_BEST)) {
    const savedBest = readCruiseRecord(CRUISE_BEST_KEY, storage);
    if (savedBest) win.__PANEL_CRUISE_BEST = savedBest;
  }
  if (!validCruiseRec(win.__PANEL_CRUISE_LAST)) {
    const savedLast = readCruiseRecord(CRUISE_LAST_KEY, storage);
    if (savedLast) win.__PANEL_CRUISE_LAST = savedLast;
  }
}

const AUTO_REASONS = new Set(['self_destruct', 'blackhole_boom', 'leverage_wipeout', 'a_kill', 'diban_fail', 'storm_drain']);
const REASON_PREFIX = {
  leverage_wipeout: '💥 高杠杆穿仓归零：',
  a_kill: '📉 遭遇妖股 A 杀核按钮：',
  diban_fail: '💀 翘板失败连吃跌停闷杀：',
  storm_drain: '🩸 股灾退潮赖在村委会扣血自毁：',
  self_destruct: '💥 星舰能量耗尽自毁：',
};

export function bindCruiseRecordWithModal({ modal, onRecord, toast }) {
  hydrateCruiseRecords();
  document.addEventListener('panel:cruise-record', (ev) => {
    const d = ev?.detail || {}, score = Math.max(0, Math.round(Number(d.score) || 0));
    const peakScore = Math.max(score, Math.round(Number(d.peakScore) || 0)), reason = String(d.reason || 'interact');
    if (!(score > 0 || peakScore > 0 || AUTO_REASONS.has(reason))) return;
    hydrateCruiseRecords();
    const rec = { ...d, score, peakScore, reason, maxCombo: Math.max(0, Math.round(Number(d.maxCombo) || 0)), tierName: String(d.tierName || '侦察星梭'), durationSec: Math.max(0, Number(d.durationSec) || 0) };
    const prev = window.__PANEL_CRUISE_BEST, isBest = score > 0 && (!prev || rec.score > (Number(prev.score) || 0));
    window.__PANEL_CRUISE_LAST = rec;
    if (score > 0 || peakScore > 0) writeCruiseRecord(CRUISE_LAST_KEY, rec);
    if (isBest) { window.__PANEL_CRUISE_BEST = rec; writeCruiseRecord(CRUISE_BEST_KEY, rec); }
    if (typeof toast === 'function') toast(`${reason === 'blackhole_boom' ? `💥 被「${d.bhName || '吸金主线'}」黑洞吞噬爆仓：` : (REASON_PREFIX[reason] || '🚀 巡航结算：')}${rec.score} 分 · 最高 ${rec.maxCombo} 连击 · ${rec.tierName}${isBest ? ' 🏆新纪录' : ''}`);
    if (AUTO_REASONS.has(reason) && (rec.durationSec >= 3 || peakScore > 0 || score > 0)) modal?.open(rec, { isBest });
    onRecord?.();
  });
}
