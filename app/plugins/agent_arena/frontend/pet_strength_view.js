// app/plugins/agent_arena/frontend/pet_strength_view.js · 宠物等级徽章、经验进度条、五维战力 SVG 雷达与反差诊断卡片（纯 token、零裸色）
import { esc } from '../../../web/shared/format.js';
import { themeColorClass } from './pixel_avatar.js?v=0.9.2';

export const DEFAULT_RADAR_DIMENSIONS = [
  { key: 'offense', label: '进攻', defaultScore: 50 },
  { key: 'defense', label: '防守', defaultScore: 50 },
  { key: 'discipline', label: '纪律', defaultScore: 50 },
  { key: 'sharpness', label: '敏锐', defaultScore: 50 },
  { key: 'diligence', label: '勤奋', defaultScore: 0 },
];

const RADAR_CX = 140;
const RADAR_CY = 108;
const RADAR_R = 62;
const RADAR_LABEL_R = 76;
const RADAR_RINGS = [25, 50, 75, 100];

function clampScore(v, fallback = 50) {
  const n = Number(v);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(0, Math.min(100, Math.round(n * 10) / 10));
}

function safeInt(v, fallback = 0) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.max(0, Math.floor(n)) : fallback;
}

export function normalizePetProfile(profile, seat = null) {
  const seatId = String(seat?.agent_id || '').trim().toLowerCase();
  const profId = String(profile?.agent_id || '').trim().toLowerCase();
  const matched = Boolean(profile && typeof profile === 'object' && (!seatId || !profId || profId === seatId));
  const raw = matched ? profile : null;
  const xpRaw = raw?.xp_level && typeof raw.xp_level === 'object' ? raw.xp_level : {};
  const strRaw = raw?.strength && typeof raw.strength === 'object' ? raw.strength : {};
  const radarRaw = strRaw.radar && typeof strRaw.radar === 'object' ? strRaw.radar : {};
  const dimByKey = new Map();
  if (Array.isArray(strRaw.dimensions)) {
    for (const d of strRaw.dimensions) {
      if (d && d.key) dimByKey.set(String(d.key), d);
    }
  }

  const dimensions = DEFAULT_RADAR_DIMENSIONS.map((def) => {
    const fromDim = dimByKey.get(def.key);
    const score = fromDim?.score !== undefined
      ? clampScore(fromDim.score, def.defaultScore)
      : (radarRaw[def.key] !== undefined ? clampScore(radarRaw[def.key], def.defaultScore) : def.defaultScore);
    return { key: def.key, label: String(fromDim?.label || def.label), score };
  });

  const level = Math.max(1, safeInt(xpRaw.level, 1));
  const xp = safeInt(xpRaw.xp, 0);
  const nextLevelXp = Math.max(100, safeInt(xpRaw.next_level_xp, 100));
  const progressPct = clampScore(xpRaw.progress_pct, 0);
  const title = String(xpRaw.title || '见习猫');
  const squadBonus = Boolean(xpRaw.squad_bonus_applied);

  const hasData = Boolean(raw?.has_data);
  const overallScore = strRaw.overall_score !== undefined
    ? clampScore(strRaw.overall_score, 45)
    : clampScore(
      0.25 * dimensions[0].score + 0.25 * dimensions[1].score + 0.25 * dimensions[2].score
      + 0.15 * dimensions[3].score + 0.10 * dimensions[4].score,
      45,
    );
  const rawTags = Array.isArray(strRaw.tags) ? strRaw.tags.map((t) => String(t || '').trim()).filter(Boolean) : [];
  const tags = rawTags.length ? rawTags : (hasData ? ['均衡成长'] : ['待累积样本']);
  const verdict = String(strRaw.verdict || (hasData ? '均衡成长 · 稳步打磨' : '实战数据累积中，暂以中性基准 50 分起跑'));
  const meta = strRaw.meta && typeof strRaw.meta === 'object' ? strRaw.meta : {};
  const closedTrades = safeInt(meta.closed_trades, 0);
  const smallSample = meta.small_sample !== undefined ? Boolean(meta.small_sample) : (closedTrades < 8);

  return {
    agentId: matched ? (profId || seatId) : seatId,
    hasData,
    xpLevel: {
      xp,
      level,
      title,
      nextLevelXp,
      progressPct,
      squadBonus,
    },
    strength: {
      dimensions,
      overallScore,
      tags,
      verdict,
      closedTrades,
      smallSample,
    },
  };
}

export function computeRadarGeometry(dimensions) {
  const dims = Array.isArray(dimensions) && dimensions.length === 5
    ? dimensions
    : DEFAULT_RADAR_DIMENSIONS.map((d) => ({ key: d.key, label: d.label, score: d.defaultScore }));
  const count = dims.length;
  const pointAt = (idx, radius) => {
    const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / count;
    return {
      x: Math.round((RADAR_CX + radius * Math.cos(angle)) * 10) / 10,
      y: Math.round((RADAR_CY + radius * Math.sin(angle)) * 10) / 10,
    };
  };

  const rings = RADAR_RINGS.map((pctVal) => {
    const r = (RADAR_R * pctVal) / 100;
    const pts = dims.map((_, i) => pointAt(i, r));
    return { pct: pctVal, pointsAttr: pts.map((p) => `${p.x},${p.y}`).join(' ') };
  });

  const axes = dims.map((dim, i) => {
    const outer = pointAt(i, RADAR_R);
    const valR = (RADAR_R * clampScore(dim.score, 0)) / 100;
    const valPt = pointAt(i, valR);
    const lblPt = pointAt(i, RADAR_LABEL_R);
    const anchor = Math.abs(lblPt.x - RADAR_CX) < 10 ? 'middle' : (lblPt.x > RADAR_CX ? 'start' : 'end');
    const dy = lblPt.y < RADAR_CY - 20 ? -4 : (lblPt.y > RADAR_CY + 20 ? 10 : 4);
    return {
      key: dim.key,
      label: dim.label,
      score: clampScore(dim.score, 0),
      outer,
      valPt,
      lblPt: { x: lblPt.x, y: Math.round((lblPt.y + dy) * 10) / 10 },
      anchor,
    };
  });

  return {
    rings,
    axes,
    polygonPoints: axes.map((a) => `${a.valPt.x},${a.valPt.y}`).join(' '),
  };
}

function resolveTagToneClass(tag) {
  const s = String(tag || '');
  if (/手痒劳模|激进刺客/.test(s)) return 'is-warn';
  if (/攻守兼备|纪律严明|佛系狙击/.test(s)) return 'is-up';
  if (/铁血龟甲/.test(s)) return 'is-accent';
  return '';
}

export function renderPetRadarSvg(dimensions, { petName = '宠物', hasData = false } = {}) {
  const geom = computeRadarGeometry(dimensions);
  const ariaSummary = geom.axes.map((a) => `${a.label}${a.score}分`).join('，');
  const ringPolys = geom.rings.map((r) => (
    `<polygon class="aa-radar-grid${r.pct === 50 ? ' is-mid' : ''}" points="${r.pointsAttr}"></polygon>`
  )).join('');
  const axisLines = geom.axes.map((a) => (
    `<line class="aa-radar-axis" x1="${RADAR_CX}" y1="${RADAR_CY}" x2="${a.outer.x}" y2="${a.outer.y}"></line>`
  )).join('');
  const vertexDots = geom.axes.map((a) => (
    `<circle class="aa-radar-dot" cx="${a.valPt.x}" cy="${a.valPt.y}" r="3"><title>${esc(a.label)} ${a.score} 分</title></circle>`
  )).join('');
  const axisLabels = geom.axes.map((a) => (
    `<text class="aa-radar-lbl" x="${a.lblPt.x}" y="${a.lblPt.y}" text-anchor="${a.anchor}">${esc(a.label)} <tspan class="aa-radar-val">${a.score}</tspan></text>`
  )).join('');

  return `
    <svg class="aa-radar-svg${hasData ? '' : ' is-placeholder'}" viewBox="0 0 280 216" role="img" aria-label="${esc(petName)}五维战力雷达：${esc(ariaSummary)}">
      ${ringPolys}
      ${axisLines}
      <polygon class="aa-radar-area" points="${geom.polygonPoints}"></polygon>
      ${vertexDots}
      ${axisLabels}
    </svg>
  `;
}

export function renderPetStrengthSection(profile, seat = null) {
  const norm = normalizePetProfile(profile, seat);
  const { xpLevel, strength, hasData } = norm;
  const tcCls = themeColorClass(seat?.theme_color || '');
  const petName = String(seat?.name || seat?.agent_id || '宠物');
  const tagsHtml = strength.tags.map((t) => (
    `<span class="aa-str-tag ${resolveTagToneClass(t)}">${esc(t)}</span>`
  )).join('');
  const dimRowsHtml = strength.dimensions.map((d) => (
    `<div class="aa-str-dim"><span class="aa-str-dim-k">${esc(d.label)}</span><div class="aa-str-dim-bar"><div class="aa-str-dim-fill" style="width:${d.score}%"></div></div><span class="aa-str-dim-v aa-num">${d.score.toFixed(1)}</span></div>`
  )).join('');
  const sampleHint = !hasData
    ? '<span class="aa-sub">待累积实战记录 · 当前以中性 50 分基准起跑</span>'
    : (strength.smallSample ? `<span class="aa-sub">已平仓 ${strength.closedTrades} 笔 · 小样本向 50 分平滑收缩</span>` : `<span class="aa-sub">已平仓 ${strength.closedTrades} 笔 · 综合战力 ${strength.overallScore.toFixed(1)}</span>`);

  return `
    <div class="aa-str-box ${tcCls}" data-aa-pet-strength="${esc(norm.agentId)}">
      <div class="aa-xp-head">
        <div class="aa-form-row">
          <span class="aa-lv-badge" data-aa-lv-badge>Lv.${xpLevel.level}</span>
          <strong class="aa-lv-title" data-aa-lv-title>${esc(xpLevel.title)}</strong>
          ${xpLevel.squadBonus ? '<span class="aa-badge is-sleeping" title="多宠同台组队参与获得 +20% 经验加成">🤝 组队+20%</span>' : ''}
        </div>
        <span class="aa-sub aa-num" title="参与看盘、副本与复盘持续累积经验，只增不减、绝不掉级">XP ${xpLevel.xp} / ${xpLevel.nextLevelXp} (${xpLevel.progressPct.toFixed(1)}%) · 不掉级</span>
      </div>
      <div class="aa-xp-bar" role="progressbar" aria-label="宠物等级经验进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${xpLevel.progressPct}">
        <div class="aa-xp-fill" style="width:${xpLevel.progressPct}%"></div>
      </div>
      <div class="aa-str-grid">
        <div class="aa-radar-box">
          ${renderPetRadarSvg(strength.dimensions, { petName, hasData })}
        </div>
        <div class="aa-str-detail">
          <div class="aa-str-score-hd">
            <span class="aa-sub">五维综合战力</span>
            <strong class="aa-str-overall aa-num">${strength.overallScore.toFixed(1)}</strong>
          </div>
          <div class="aa-str-dims">${dimRowsHtml}</div>
          <div class="aa-str-tags" data-aa-str-tags>${tagsHtml}</div>
          <div class="aa-str-verdict" data-aa-str-verdict>${esc(strength.verdict)}</div>
          ${sampleHint}
        </div>
      </div>
    </div>
  `;
}
