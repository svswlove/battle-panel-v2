// app/plugins/agent_arena/frontend/pixel_avatar.js · 16×16 像素头像 SVG/Canvas 渲染器、战袍主题色映射与折叠式形象契约档案（零裸色、T1-T8 零豁免）
import { esc } from '../../../web/shared/format.js';
import { CHIBI_SKINS, getInstalledSkinPacks, getSkinCatalog, renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { handleSkinPackModalClick } from './skin_pack_modal.js?v=0.9.2';

export const THEME_COLOR_ORDER = Object.freeze(['amber', 'cyan', 'violet', 'coral', 'mint', 'sakura', 'cobalt', 'tangerine']);

export const THEME_COLOR_META = Object.freeze({
  amber: { id: 'amber', label: '琥珀金', cssVar: '--warn' },
  cyan: { id: 'cyan', label: '赛博青', cssVar: '--cyan-300' },
  violet: { id: 'violet', label: '霓虹紫', cssVar: '--purple-300' },
  coral: { id: 'coral', label: '炽焰红', cssVar: '--up' },
  mint: { id: 'mint', label: '翡翠绿', cssVar: '--down' },
  sakura: { id: 'sakura', label: '樱花粉', cssVar: '--signal-main' },
  cobalt: { id: 'cobalt', label: '星海蓝', cssVar: '--accent' },
  tangerine: { id: 'tangerine', label: '流火橙', cssVar: '--mf-orange' },
});

export const FALLBACK_CAT_ROWS = Object.freeze([
  '..KK........KK..',
  '.KLPK......KPLK.',
  '.KPPKKKKKKKKPPK.',
  '.KPPPPPPPPPPPPK.',
  'KPLLPPPPPPPPLLPK',
  'KPWWKPPPPPPKWWPK',
  'KPWKKPPPPPPKKWPK',
  'KPPPPPPAAAPPPPPK',
  'KKPPPPPPPPPPPPKK',
  '.KDPPPKPPKPPPDK.',
  '..KKDDDDDDDDKK..',
  '...KPPPPPPPPK...',
  '..KPLLPPPPLLPK..',
  '..KPDPKKKKPDPK..',
  '..KKK......KKK..',
  '................',
]);

export function resolveThemeColorId(themeColor, slotIdx = 0) {
  const key = String(themeColor || '').trim().toLowerCase();
  if (key && THEME_COLOR_META[key]) return key;
  return THEME_COLOR_ORDER[Math.abs(Number(slotIdx || 0)) % THEME_COLOR_ORDER.length];
}

export function cssVarOfThemeColor(themeColor, slotIdx = 0) {
  return THEME_COLOR_META[resolveThemeColorId(themeColor, slotIdx)].cssVar;
}

export function labelOfThemeColor(themeColor, slotIdx = 0) {
  return THEME_COLOR_META[resolveThemeColorId(themeColor, slotIdx)].label;
}

export function themeColorClass(themeColor, slotIdx = 0) {
  return `is-tc-${resolveThemeColorId(themeColor, slotIdx)}`;
}

export function extractAvatarRows(avatarOrRows) {
  const raw = Array.isArray(avatarOrRows) ? avatarOrRows : (Array.isArray(avatarOrRows?.rows) ? avatarOrRows.rows : null);
  if (!raw || raw.length !== 16) return FALLBACK_CAT_ROWS;
  for (let i = 0; i < 16; i += 1) {
    if (typeof raw[i] !== 'string' || raw[i].length !== 16) return FALLBACK_CAT_ROWS;
  }
  return raw;
}

export function renderPixelAvatarSvg(avatarOrRows, themeColor, opts = {}) {
  const rows = extractAvatarRows(avatarOrRows);
  const tcCls = themeColorClass(themeColor, opts.slotIdx || 0);
  const size = Math.max(12, Math.min(64, Number(opts.size || 22)));
  const extraCls = opts.className ? ` ${opts.className}` : '';
  const rects = [];
  for (let y = 0; y < 16; y += 1) {
    const line = rows[y];
    let x = 0;
    while (x < 16) {
      const ch = line[x];
      let end = x + 1;
      while (end < 16 && line[end] === ch) end += 1;
      if (ch !== '.' && 'PLDKWA'.includes(ch)) {
        rects.push(`<rect x="${x}" y="${y}" width="${end - x}" height="1" class="px-${ch}"/>`);
      }
      x = end;
    }
  }
  return `<svg class="aa-px-av ${tcCls}${extraCls}" viewBox="0 0 16 16" width="${size}" height="${size}" shape-rendering="crispEdges" aria-hidden="true">${rects.join('')}</svg>`;
}

export function drawPixelAvatarOnCanvas(ctx, avatarOrRows, x, y, size, colors) {
  if (!ctx || typeof ctx.fillRect !== 'function') return;
  const rows = extractAvatarRows(avatarOrRows);
  const cell = size / 16;
  const cMap = {
    P: colors?.primary || 'currentColor',
    L: colors?.light || colors?.primary || 'currentColor',
    D: colors?.dark || colors?.primary || 'currentColor',
    K: colors?.ink || 'currentColor',
    W: colors?.white || 'currentColor',
    A: colors?.accent || colors?.primary || 'currentColor',
  };
  for (let r = 0; r < 16; r += 1) {
    const line = rows[r];
    let c = 0;
    while (c < 16) {
      const ch = line[c];
      let end = c + 1;
      while (end < 16 && line[end] === ch) end += 1;
      if (ch !== '.' && cMap[ch]) {
        ctx.fillStyle = cMap[ch];
        ctx.fillRect(
          Math.round(x + c * cell),
          Math.round(y + r * cell),
          Math.max(1, Math.round((end - c) * cell)),
          Math.max(1, Math.round(cell)),
        );
      }
      c = end;
    }
  }
}

function collectOccupiedSkins(seats, skinRows, excludeAgentId = '') {
  const excl = String(excludeAgentId || '').trim().toLowerCase();
  const taken = new Map();
  if (Array.isArray(skinRows)) {
    for (const r of skinRows) {
      const sid = String(r?.id || '').trim().toLowerCase();
      const occ = r?.occupied_by;
      if (sid && r?.available === false && occ && String(occ.agent_id || '').trim().toLowerCase() !== excl) {
        taken.set(sid, { agent_id: String(occ.agent_id || ''), name: String(occ.name || occ.agent_id || '其他伙伴') });
      }
    }
  }
  if (Array.isArray(seats)) {
    for (const s of seats) {
      const aid = String(s?.agent_id || '').trim().toLowerCase();
      const rawSk = String(s?.chibi_skin || '').trim().toLowerCase();
      if (!aid || aid === excl || !rawSk) continue;
      const sk = resolveChibiSkinId(rawSk, null);
      if (sk && !taken.has(sk)) {
        taken.set(sk, { agent_id: aid, name: String(s?.name || aid) });
      }
    }
  }
  return taken;
}

export function renderChibiSkinGallery(selectedSkin = '', attrName = 'data-aa-pick-skin', allowAuto = true, opts = {}) {
  const sel = String(selectedSkin || '').trim().toLowerCase();
  const catalog = getSkinCatalog();
  const packInfo = getInstalledSkinPacks();
  const takenBy = collectOccupiedSkins(opts.seats, opts.chibiSkins, opts.excludeAgentId);
  const autoLbl = opts.autoLabel || '✨ 由受邀 AI 报到时按自身模型认领空闲形象';
  const autoBtn = allowAuto
    ? `<button type="button" class="aa-btn mini${(!sel || takenBy.has(sel)) ? ' primary' : ''}" ${attrName}="">${esc(autoLbl)}</button>`
    : '';
  const cards = catalog.map((sk) => {
    const owner = takenBy.get(sk.id);
    const isTaken = Boolean(owner);
    const isSel = !isTaken && sel === sk.id;
    const thumb = renderPetAvatarImg(sk.id, { size: 36, themeColor: sk.defaultColor || 'amber', cls: 'aa-skin-fig' });
    if (isTaken) {
      return `<button type="button" class="aa-skin-card is-taken" disabled aria-disabled="true" title="已由「${esc(owner.name)}」选用，不可重复选择">${thumb}<span class="aa-skin-meta"><span class="aa-skin-name">${esc(sk.label)}</span><span class="aa-skin-tag">🔒 ${esc(owner.name)}已选</span></span></button>`;
    }
    return `<button type="button" class="aa-skin-card${isSel ? ' is-sel' : ''}" ${attrName}="${esc(sk.id)}">${thumb}<span class="aa-skin-meta"><span class="aa-skin-name">${esc(sk.label)}</span><span class="aa-skin-tag">${esc(sk.model)} · ${esc(sk.badge)}</span></span></button>`;
  }).join('');
  const packHint = packInfo.has_external_packs
    ? `<div class="aa-form-row" style="justify-content:space-between"><span class="aa-sub">🧩 已加载 ${packInfo.pack_count} 个外置皮肤扩展包（共 ${packInfo.skin_count} 套形象）</span><button type="button" class="aa-btn mini" data-aa-act="open-skin-packs">📦 管理 / 导入皮肤包</button></div>`
    : '<div class="aa-sp-item"><div class="aa-sp-head"><span class="aa-sub">🎨 默认内置 MIT 16×16 像素宠 · 想要 <strong>18 姿势动态萌宠形象</strong>（免费非商业扩展包，按需自行下载）？</span><button type="button" class="aa-btn mini primary" data-aa-act="open-skin-packs">⬇ 一键获取萌宠皮肤包</button></div></div>';
  return `${autoBtn ? `<div class="aa-form-row" style="justify-content:space-between"><span class="aa-sub">同场防撞车，已占用形象自动锁定；选定后日常卡片隐藏换装入口</span>${autoBtn}</div>` : ''}<div class="aa-skin-gallery">${cards}</div>${packHint}`;
}

export function renderProfileModal(modal, state) {
  const seat = state?.seat;
  if (!seat) return '';
  const colors = Array.isArray(state?.theme_colors) && state.theme_colors.length
    ? state.theme_colors
    : THEME_COLOR_ORDER.map((id) => ({ id, label: THEME_COLOR_META[id].label, available: true, occupied_by: null }));
  const presets = Array.isArray(state?.avatar_presets) ? state.avatar_presets : [];
  const curColor = resolveThemeColorId(modal?.draftColor || seat.theme_color);
  const curPreset = String(modal?.draftPreset ?? (seat.avatar?.preset || '')).trim();
  const curRows = extractAvatarRows(modal?.draftRows || seat.avatar);
  const rawSeatSkin = String(seat.chibi_skin || '').trim();
  const curSkin = modal?.draftSkin !== undefined ? String(modal.draftSkin || '').trim() : rawSeatSkin;
  const shownSkinId = curSkin || resolveChibiSkinId('', seat);
  const catHit = getSkinCatalog().find((x) => x.id === shownSkinId);
  const curSkinMeta = catHit || CHIBI_SKINS[shownSkinId] || CHIBI_SKINS.whale;
  const skinSumText = curSkin ? `${curSkinMeta.label} · ${curSkinMeta.badge}` : `自动认领（当前展示：${curSkinMeta.label}）`;

  const colorBtns = colors.map((c) => {
    const isSel = c.id === curColor;
    const isTaken = !c.available && c.occupied_by && c.occupied_by.agent_id !== seat.agent_id;
    const occTxt = isTaken ? `（${c.occupied_by.name}占用）` : '';
    return `<label class="aa-tc-opt ${themeColorClass(c.id)}${isSel ? ' is-sel' : ''}${isTaken ? ' is-taken' : ''}" title="${esc(c.desc || c.label)}${esc(occTxt)}"><input type="radio" name="theme_color" value="${esc(c.id)}"${isSel ? ' checked' : ''}${isTaken ? ' disabled' : ''}><i class="aa-tc-dot ${themeColorClass(c.id)}"></i><span>${esc(c.label)}${esc(occTxt)}</span></label>`;
  }).join('');

  const presetBtns = presets.map((p) => {
    const isSel = curPreset === p.id;
    const isTaken = !isSel && p.available === false && p.occupied_by && p.occupied_by.agent_id !== seat.agent_id;
    if (isTaken) {
      return `<button type="button" class="aa-av-pick is-taken" disabled aria-disabled="true" title="已由「${esc(p.occupied_by.name)}」选用">${renderPixelAvatarSvg(p.rows, curColor, { size: 28 })}<span>${esc(p.label)}（${esc(p.occupied_by.name)}已选）</span></button>`;
    }
    return `<button type="button" class="aa-av-pick${isSel ? ' is-sel' : ''}" data-aa-pick-avatar="${esc(p.id)}">${renderPixelAvatarSvg(p.rows, curColor, { size: 28 })}<span>${esc(p.label)}</span></button>`;
  }).join('');

  return `
    <div class="aa-modal">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">🎨 席位档案与 K 线战袍色 · ${esc(seat.name)}</h3>
        <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
      </div>
      <div class="aa-sub">战袍色与像素徽章用于 K 线同图买卖点旗帜与 1R 止损虚线；桌宠伴侣形象在邀请函缔结后默认锁定隐藏以保持沉浸感。</div>
      <form class="aa-list" data-aa-profile-form>
        <input type="hidden" name="chibi_skin" value="${esc(curSkin)}">
        <div class="aa-field">
          <label>席位显示昵称</label>
          <input class="aa-input" name="name" value="${esc(seat.name)}" maxlength="48" required>
        </div>
        <div class="aa-field">
          <label>战袍主题色（同场防撞色，已占用色自动锁定）</label>
          <div class="aa-tc-grid">${colorBtns}</div>
        </div>
        <details class="aa-hs-fold">
          <summary>🔒 伙伴形象契约已隐藏（当前：<span data-aa-skin-summary>${esc(skinSumText)}</span>，如需重签契约请展开）</summary>
          ${renderChibiSkinGallery(curSkin, 'data-aa-pick-profile-skin', !rawSeatSkin, { seats: state?.seats, chibiSkins: state?.chibi_skins, excludeAgentId: seat.agent_id, autoLabel: '✨ 保持按自身模型自动认领' })}
        </details>
        <details class="aa-hs-fold">
          <summary>🎯 K 线买卖点 16×16 像素微章（当前：${esc(curPreset || '自定义')}）</summary>
          <div class="aa-list">
            <div class="aa-av-grid">${presetBtns}</div>
            <div class="aa-form-row" style="align-items:flex-start">
              <div class="aa-av-preview">${renderPixelAvatarSvg(curRows, curColor, { size: 52 })}</div>
              <textarea class="aa-ta" name="avatar_rows" rows="6" style="flex:1;min-height:118px" spellcheck="false">${esc(curRows.join('\n'))}</textarea>
            </div>
          </div>
        </details>
        <div class="aa-form-row" style="justify-content:flex-end;margin-top:4px">
          <button type="button" class="aa-btn" data-aa-act="close-modal">取消</button>
          <button type="submit" class="aa-btn primary">保存档案</button>
        </div>
      </form>
    </div>
  `;
}

export async function handleModalSkinPickClick(host, ev, emitToast) {
  if (await handleSkinPackModalClick(host, ev, emitToast)) return true;
  const recBtn = ev.target?.closest?.('[data-aa-pick-recruit-skin]');
  if (recBtn && host._modal?.kind === 'recruit') {
    if (recBtn.disabled || recBtn.classList.contains('is-taken')) return true;
    const sid = recBtn.getAttribute('data-aa-pick-recruit-skin') || '';
    host._modal.draftSkin = sid;
    const form = recBtn.closest('form'), hid = form?.querySelector('input[name="chibi_skin"]');
    if (hid) hid.value = sid;
    form?.querySelectorAll('[data-aa-pick-recruit-skin]').forEach((b) => b.classList.toggle(b.classList.contains('aa-skin-card') ? 'is-sel' : 'primary', (b.getAttribute('data-aa-pick-recruit-skin') || '') === sid));
    return true;
  }
  const profBtn = ev.target?.closest?.('[data-aa-pick-profile-skin]');
  if (profBtn && host._modal?.kind === 'profile') {
    if (profBtn.disabled || profBtn.classList.contains('is-taken')) return true;
    const sid = profBtn.getAttribute('data-aa-pick-profile-skin') || '';
    host._modal.draftSkin = sid;
    const form = profBtn.closest('form'), hid = form?.querySelector('input[name="chibi_skin"]');
    if (hid) hid.value = sid;
    form?.querySelectorAll('[data-aa-pick-profile-skin]').forEach((b) => b.classList.toggle(b.classList.contains('aa-skin-card') ? 'is-sel' : 'primary', (b.getAttribute('data-aa-pick-profile-skin') || '') === sid));
    const sumEl = form?.querySelector('[data-aa-skin-summary]');
    const hitMeta = getSkinCatalog().find((x) => x.id === sid) || CHIBI_SKINS[sid];
    if (sumEl) sumEl.textContent = sid && hitMeta ? `${hitMeta.label} · ${hitMeta.badge}` : '自动认领（按自身模型认领空闲形象）';
    profBtn.closest('details')?.removeAttribute('open');
    return true;
  }
  const invBtn = ev.target?.closest?.('[data-aa-pick-invite-skin]');
  if (invBtn && host._modal?.kind === 'invite-handshake' && host._modal?.invite?.invite_id) {
    if (invBtn.disabled || invBtn.classList.contains('is-taken')) return true;
    const sid = invBtn.getAttribute('data-aa-pick-invite-skin') || '';
    const iid = host._modal.invite.invite_id;
    const res = await host._ctx.api.post(`/invites/${encodeURIComponent(iid)}/skin`, { chibi_skin: sid });
    const inv = res.invite || host._modal.invite || {};
    host._modal.invite = inv;
    host._modal.inviteSkin = sid;
    // BOOTSTRAPPED 阶段后端保留原 token 与握手阶段：不重置提示词与复制状态，避免作废已装机凭证
    const keptStage = res.token_rotated === false && inv.stage === 'bootstrapped';
    if (keptStage) {
      host._modal.stage = 'bootstrapped';
      emitToast(sid && CHIBI_SKINS[sid] ? `💌 已切换形象并保留当前邀请码与已装机状态：${CHIBI_SKINS[sid].label}` : '✨ 已设为自动认领并保留当前邀请码与已装机状态');
      host._render?.();
      return true;
    }
    host._modal.text = res.invite_prompt || host._modal.text;
    host._modal.copied = false;
    host._render?.();
    emitToast(sid && CHIBI_SKINS[sid] ? `💌 已切换形象并更新邀请词：${CHIBI_SKINS[sid].label}` : '✨ 已设为受邀 AI 报到时按模型自选并更新邀请词');
    return true;
  }
  if (invBtn && host._modal?.kind === 'prompt' && host._activeId) {
    if (invBtn.disabled || invBtn.classList.contains('is-taken')) return true;
    const sid = invBtn.getAttribute('data-aa-pick-invite-skin') || '';
    await host._ctx.api.post(`/seats/${encodeURIComponent(host._activeId)}/profile`, { chibi_skin: sid });
    host._modal.inviteSkin = sid;
    if (sid) host._companion?.setCharacterSkin?.(sid);
    await host._loadAll(true);
    emitToast(sid && CHIBI_SKINS[sid] ? `💌 邀请函已缔结形象：${CHIBI_SKINS[sid].label}` : '✨ 已设为受邀 AI 报到时按模型自动认领');
    return true;
  }
  return false;
}
