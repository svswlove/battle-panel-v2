// 选股卡 · 纯量价完美图稀缺印章与同战法尺子匹配（只读消费 /api/p/perfect_chart/map，零 DOM 副作用）
import { esc } from '/web/shared/format.js';

const PC_STRAT_MAP = {
  B1: 'B1',
  B2: 'B2',
  B3: 'B3',
  '砖形图': 'BRICK',
  '单针': 'NEEDLE',
};
const PC_STRAT_IDX = { B1: 3, B2: 4, B3: 5, BRICK: 6, NEEDLE: 7 };

export function readPerfectChart(j) {
  if (j && !j.__error && j.ok && j.map) {
    return {
      state: 'ok',
      map: j.map,
      protos: (j.protos && typeof j.protos === 'object') ? j.protos : {},
      res: (j.res && typeof j.res === 'object') ? j.res : {},
      asof: j.asof || '',
    };
  }
  return { state: 'none', map: {}, protos: {}, res: {}, asof: '' };
}

export function pcHitForRow(r, S) {
  if (!r || !S || !S.pc || S.pc.state !== 'ok') return null;
  const c6 = r.code6 || String(r.code || '').split('.')[0];
  const arr = S.pc.map[c6];
  if (!Array.isArray(arr)) return null;
  const grpSk = PC_STRAT_MAP[S.group] || '';
  let strat = '';
  let rawScore = null;
  if (grpSk) {
    strat = grpSk;
    rawScore = arr[PC_STRAT_IDX[grpSk]];
  } else {
    const prim = Array.isArray(r.zg_strats) && r.zg_strats.length ? (PC_STRAT_MAP[r.zg_strats[0]] || '') : '';
    if (prim && PC_STRAT_IDX[prim] != null) {
      strat = prim;
      rawScore = arr[PC_STRAT_IDX[prim]];
    } else {
      strat = String(arr[0] || '');
      rawScore = arr[1];
    }
  }
  const score = Number(rawScore);
  if (!isFinite(score) || score <= 0) return null;
  const tier = score >= 85 ? 's' : (score >= 75 ? 'a' : '');
  const proto = (S.pc.protos[c6] && strat && S.pc.protos[c6][strat]) ? String(S.pc.protos[c6][strat]) : '';
  const resTags = Array.isArray(S.pc.res[c6]) ? S.pc.res[c6] : [];
  const rVol1d = arr[9] != null && isFinite(Number(arr[9])) ? Number(arr[9]) : null;
  return { strat, score, tier, proto, resTags, rVol1d };
}

export function pcScoreOf(r, S) {
  const h = pcHitForRow(r, S);
  return h ? h.score : null;
}

export function pcStampHtml(r, S) {
  const h = pcHitForRow(r, S);
  if (!h || !h.tier) return '';
  const label = h.tier === 's' ? '✦ 完美图' : '◇ 准完美';
  const parts = [
    '纯量价完美图（' + (h.strat || '最佳') + '尺子 · 形态匹配度 ' + h.score.toFixed(1) + '%',
  ];
  if (h.proto) parts.push(h.proto);
  if (h.rVol1d != null) parts.push('较昨量 ' + h.rVol1d.toFixed(2) + 'x');
  if (h.resTags.length) parts.push(h.resTags.join('/'));
  const tip = parts.join(' · ') + '）';
  return '<span class="sel-pc is-' + h.tier + '" title="' + esc(tip) + '">' + label + '</span>';
}
