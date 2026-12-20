// app/plugins/agent_arena/frontend/companion_sprites.js · 桌宠渲染引擎（默认 MIT 纯内联 16×16 SVG 像素宠 + 可插拔外置皮肤扩展包）
import { esc } from '../../../web/shared/format.js';

export const PET_ASSET_VER = '1.0.0';
export const PREF_STORAGE_KEY = 'v2.aa.companion.prefs';

export const CHIBI_SKIN_ORDER = Object.freeze([
  'whale', 'qwen', 'glm', 'claude', 'gemini', 'gpt', 'kimi', 'grok',
]);

export const CHIBI_SKINS = Object.freeze({
  whale: { id: 'whale', label: '青龙主线', model: 'DeepSeek', badge: '默认像素宠', defaultColor: 'cobalt', pixelPreset: 'pixel_dragon' },
  qwen: { id: 'qwen', label: '夜枭量化', model: 'Qwen', badge: '默认像素宠', defaultColor: 'violet', pixelPreset: 'pixel_owl' },
  glm: { id: 'glm', label: '灵狐游资', model: 'GLM', badge: '默认像素宠', defaultColor: 'coral', pixelPreset: 'pixel_fox' },
  claude: { id: 'claude', label: '像素战猫', model: 'Claude', badge: '默认像素宠', defaultColor: 'amber', pixelPreset: 'pixel_cat' },
  gemini: { id: 'gemini', label: '柴犬猎手', model: 'Gemini', badge: '默认像素宠', defaultColor: 'sakura', pixelPreset: 'pixel_shiba' },
  gpt: { id: 'gpt', label: '赛博机甲', model: 'GPT', badge: '默认像素宠', defaultColor: 'cyan', pixelPreset: 'pixel_mech' },
  kimi: { id: 'kimi', label: '玄武价投', model: 'Kimi', badge: '默认像素宠', defaultColor: 'mint', pixelPreset: 'pixel_turtle' },
  grok: { id: 'grok', label: '铁钳护盘', model: 'Grok', badge: '默认像素宠', defaultColor: 'tangerine', pixelPreset: 'pixel_crab' },
});

const BUILTIN_PIXEL_ROWS = Object.freeze({
  pixel_cat: ['..KK........KK..', '.KLPK......KPLK.', '.KPPKKKKKKKKPPK.', '.KPPPPPPPPPPPPK.', 'KPLLPPPPPPPPLLPK', 'KPWWKPPPPPPKWWPK', 'KPWKKPPPPPPKKWPK', 'KPPPPPPAAAPPPPPK', 'KKPPPPPPPPPPPPKK', '.KDPPPKPPKPPPDK.', '..KKDDDDDDDDKK..', '...KPPPPPPPPK...', '..KPLLPPPPLLPK..', '..KPDPKKKKPDPK..', '..KKK......KKK..', '................'],
  pixel_fox: ['.KK..........KK.', 'KLPK........KPLK', 'KPPPK......KPPPK', 'KPPPPKKKKKKPPPPK', '.KPPPPPPPPPPPPK.', '.KPPKWWPPWWKPPK.', '.KPPKKWPPWKKPPK.', '.KPPPWWAAWWPPPK.', '..KWWWWWWWWWWK..', '...KKWWWWWWKK...', '....KPPPPPPK....', '...KPPPPPPPPK...', '..KPPDWWWWDPPK..', '..KPPK....KPPK..', '...KK......KK...', '................'],
  pixel_shiba: ['..KKK......KKK..', '.KPPPK....KPPPK.', '.KPPPKKKKKKPPPK.', 'KPPPPPPPPPPPPPPK', 'KPPLLPWWWWPLLPPK', 'KPPKKPPPPPPKKPPK', 'KPPWWPPPPPPWWPPK', 'KPWWWWKAAKWWWWPK', '.KWWWWWWWWWWWWK.', '..KKWWWWWWWWKK..', '...KPPPPPPPPK...', '..KPLLWWWWLLPK..', '..KPPDWWWWDPPK..', '..KPPK....KPPK..', '...KK......KK...', '................'],
  pixel_owl: ['..KK........KK..', '.KLLKKKKKKKKLLK.', '.KPPPPPPPPPPPPK.', 'KPPWWWWKKWWWWPPK', 'KPPWKKWKKWKKWPPK', 'KPPWWWWKKWWWWPPK', 'KPPPPPPAAAPPPPPK', 'KPPDDPPPPPPDDPPK', '.KPPDLLLLLLDPPK.', '.KPPDLLLLLLDPPK.', '.KPPDDDDDDDDPPK.', '..KPPPPPPPPPPK..', '...KKAA..AAKK...', '...KAAK..KAAK...', '................', '................'],
  pixel_turtle: ['................', '.....KKKKKK.....', '...KKLLLLLLKK...', '..KLLPPPPPPPLK..', '.KLPDDPPPPDDPLK.', '.KPPDDPPPPDDPPK.', 'KKPPPPDDDDPPPPKK', 'KLKKKKKKKKKKKKLK', 'KWWWWKPPPPKWWWWK', '.KKKKKPPPPKWWKK.', '..KPPK....KPPK..', '..KDDK....KDDK..', '..KKK......KKK..', '................', '................', '................'],
  pixel_dragon: ['..AA........AA..', '.KAAK..KK..KAAK.', '..KKPPKLLKPPKK..', '..KPPPPPPPPPPK..', '.KPPWWPPPPWWPPK.', '.KPPWKKPPKKWPPK.', '.KPPPPPPPPPPPPK.', '..KPPAA..AAPPK..', '...KKPPPPPPKK...', '..KLLPPPPPPPLK..', '.KPPPLLAAALLPPK.', '.KPPKPPPPPPKPPK.', '..KK.KPPPPK.KK..', '.....KK..KK.....', '................', '................'],
  pixel_crab: ['.KKK........KKK.', 'KPPPK......KPPPK', 'KPPK........KPPK', '.KK..KK..KK..KK.', '....KWWKKWWK....', '...KKKKKKKKKK...', '..KLLLLLLLLLLK..', '.KPPPPPPPPPPPPK.', '.KPPAAAPPPPAAAPK', '.KDDDDDDDDDDDDK.', 'KK.KKKKKKKKKK.KK', 'K..K.K....K.K..K', '...K.K....K.K...', '................', '................', '................'],
  pixel_mech: ['.......AA.......', '......KAAK......', '...KKKKKKKKKK...', '..KLLLLLLLLLLK..', '.KPPKKKKKKKKPPK.', '.KPPKAAWWAAKPPK.', 'KKPPKKKKKKKKPPKK', 'KLPPPPPPPPPPPPLK', 'KKPPDDDDDDDDPPKK', '..KKKKKKKKKKKK..', '...KPPKAAKPPK...', '..KPPPKPPKPPPK..', '..KDDK....KDDK..', '..KKK......KKK..', '................', '................'],
});

export const CHIBI_VOICE_LINES = Object.freeze({
  whale: ['唔…摸摸头干嘛，今天盘里有主线大机会吗～', '清醒盯盘中！想看哪只票，右键点我或直接拖给我～', '保持耐心，等量价共振再出手！'],
  qwen: ['盯盘辛苦啦，节奏放缓一点反而看得更清～', '我在呢，看中哪只标的直接拖给我或右键喊我～', '不急不躁，守好纪律才能拿住主升浪～'],
  glm: ['耳朵竖起来了！今天也要稳稳守住 1R 防线～', '右键发代码或直接拖票给我，帮你快速拆解盘面～', '分歧日最考验定力，先看环境再定仓位！'],
  claude: ['刚翻完两页复盘笔记～摸头充能成功！', '今天也要严格守纪律、按计划执行哦～', '我就在旁边安静陪你，聊股票右键点我即可。'],
  gemini: ['已经帮你锁定全场异动啦！', '要不要把我拎到 K 线窗台上坐会儿？', '灵感满格！右键点我一起拆解当前这只票～'],
  gpt: ['逻辑链路很清晰，右键随时开启交易推演。', '先看大盘与板块，再看个股盈亏比。', '待命中，今天仓位节奏稳住。'],
  kimi: ['把分时图当乐谱看的话，今天这首曲子得稳着拉～', '在呢在呢，右键点我就能一起翻研报看票啦～', '祝今天的持仓稳稳当当！'],
  grok: ['这票真能上？右键点我，给你来段硬核锐评。', '就这点盘中波动？放轻松，按计划执行就完事了。', '严守止损线，绝不跟情绪较劲。'],
});

const SKIN_ALIASES = Object.freeze({
  xiaohua: 'qwen', tongyi: 'qwen', deepseek: 'whale', dsh: 'whale',
  zhipu: 'glm', fox: 'glm', openai: 'gpt', codex: 'gpt',
  moonshot: 'kimi', anthropic: 'claude', xai: 'grok',
});

const _SKIN_STORE_KEY = '__v2ArenaSkinPacks';
function _getStore() {
  if (!globalThis[_SKIN_STORE_KEY]) {
    globalThis[_SKIN_STORE_KEY] = {
      state: { has_external_packs: false, pack_count: 0, skin_count: 0, skin_pack_dir: '', packs: [], skins: [] },
      byId: Object.create(null),
    };
  }
  return globalThis[_SKIN_STORE_KEY];
}

export function setInstalledSkinPacks(summary) {
  const st = _getStore();
  if (!summary || typeof summary !== 'object') return st.state;
  const skins = Array.isArray(summary.skins) ? summary.skins : [];
  const map = Object.create(null);
  for (const sk of skins) {
    const id = String(sk?.id || '').trim().toLowerCase();
    if (id && sk?.pack_id) map[id] = sk;
  }
  st.byId = map;
  st.state = {
    has_external_packs: skins.length > 0,
    pack_count: Number(summary.pack_count || (Array.isArray(summary.packs) ? summary.packs.length : 0)),
    skin_count: skins.length,
    skin_pack_dir: String(summary.skin_pack_dir || ''),
    packs: Array.isArray(summary.packs) ? summary.packs : [],
    skins,
  };
  return st.state;
}

export function getInstalledSkinPacks() {
  return _getStore().state;
}

export function hasExternalSkinAsset(skinId) {
  const sid = String(skinId || '').trim().toLowerCase();
  return Boolean(sid && _getStore().byId[sid]);
}

export function getSkinCatalog() {
  const { state } = _getStore();
  if (state.skins.length > 0) {
    return state.skins.map((sk) => ({
      id: sk.id,
      label: sk.label || sk.id,
      model: sk.model || '扩展皮肤',
      badge: sk.badge || sk.pack_id,
      packId: sk.pack_id,
      packVersion: sk.pack_version || PET_ASSET_VER,
      defaultColor: sk.default_color || 'amber',
      external: true,
    }));
  }
  return CHIBI_SKIN_ORDER.map((id) => ({
    ...CHIBI_SKINS[id],
    packId: '',
    packVersion: PET_ASSET_VER,
    external: false,
  }));
}

export function normalizeSkinAlias(raw) {
  const key = String(raw || '').trim().toLowerCase();
  if (!key) return '';
  const mapped = SKIN_ALIASES[key] || key;
  if (_getStore().byId[mapped] || CHIBI_SKINS[mapped]) return mapped;
  return /^[a-z0-9][a-z0-9_-]{0,31}$/.test(mapped) ? mapped : '';
}

export function pickChibiVoiceLine(skinId, stepIdx = 0) {
  const ext = _getStore().byId[String(skinId || '').toLowerCase()];
  if (ext && Array.isArray(ext.voice_lines) && ext.voice_lines.length) {
    return ext.voice_lines[Math.abs(Number(stepIdx) || 0) % ext.voice_lines.length];
  }
  const sid = CHIBI_SKINS[skinId] ? skinId : 'claude';
  const lines = CHIBI_VOICE_LINES[sid] || CHIBI_VOICE_LINES.claude;
  return lines[Math.abs(Number(stepIdx) || 0) % lines.length];
}

export const VALID_POSE_KEYS = Object.freeze([
  'idle', 'blink', 'sit', 'run', 'grab', 'dizzy', 'think', 'read',
  'search', 'happy', 'proud', 'pat', 'sleep', 'edge_l', 'peek_l', 'edge_r', 'peek_r', 'avatar',
]);

const POSE_ALIAS = Object.freeze({
  stand: 'idle', walk_a: 'run', walk_b: 'run', sit_a: 'sit', sit_b: 'sit',
  grab_a: 'grab', grab_b: 'grab', airborne: 'run', pillow_sleep: 'sleep', sleeping: 'sleep',
});

export function normalizePoseKey(poseFrame = 'idle') {
  const raw = String(poseFrame || 'idle').trim().toLowerCase();
  const mapped = POSE_ALIAS[raw] || raw;
  return VALID_POSE_KEYS.includes(mapped) ? mapped : 'idle';
}

export function petAssetUrl(skinId, poseFrame = 'idle') {
  const sid = normalizeSkinAlias(skinId) || 'claude';
  const ext = _getStore().byId[sid];
  if (!ext || !ext.pack_id) return '';
  const pose = normalizePoseKey(poseFrame);
  const ver = encodeURIComponent(String(ext.pack_version || PET_ASSET_VER));
  return `/api/p/agent_arena/skin_packs/${encodeURIComponent(ext.pack_id)}/${encodeURIComponent(sid)}/${encodeURIComponent(pose)}?v=${ver}`;
}

export function readSavedSkinMap(storage = null) {
  const ls = storage || (typeof localStorage !== 'undefined' ? localStorage : null);
  try {
    const raw = ls?.getItem?.(PREF_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    const map = parsed?.skinByAgent || parsed?.skins;
    return (map && typeof map === 'object') ? map : {};
  } catch {
    return {};
  }
}

export function resolveChibiSkinId(preferredSkin, seat = null, slotIdx = -1, storage = null) {
  const pref = normalizeSkinAlias(preferredSkin);
  if (pref) return pref;
  const seatSkin = normalizeSkinAlias(seat?.chibi_skin);
  if (seatSkin) return seatSkin;
  const aid = String(seat?.agent_id || '').trim();
  if (aid) {
    const saved = normalizeSkinAlias(readSavedSkinMap(storage)[aid]);
    if (saved) return saved;
  }
  const name = String(seat?.name || seat?.agent_name || seat?.bound_session?.agent_name || aid).toLowerCase();
  if (name.includes('鲸') || name.includes('鱼') || name.includes('deepseek')) return 'whale';
  if (name.includes('千问') || name.includes('通义') || name.includes('qwen')) return 'qwen';
  if (name.includes('智谱') || name.includes('清言') || name.includes('狐') || name.includes('glm') || name.includes('zhipu')) return 'glm';
  if (name.includes('claude') || name.includes('克劳德')) return 'claude';
  if (name.includes('gemini') || name.includes('双子') || name.includes('星芒')) return 'gemini';
  if (name.includes('gpt') || name.includes('codex') || name.includes('白龙') || name.includes('龙娘')) return 'gpt';
  if (name.includes('kimi') || name.includes('月之暗面')) return 'kimi';
  if (name.includes('grok') || name.includes('恶魔')) return 'grok';
  if (Number.isInteger(slotIdx) && slotIdx >= 0) return CHIBI_SKIN_ORDER[slotIdx % CHIBI_SKIN_ORDER.length];
  const tc = String(seat?.theme_color || '').toLowerCase();
  if (tc === 'cyan') return 'gpt';
  if (tc === 'cobalt') return 'whale';
  if (tc === 'amber') return 'claude';
  if (tc === 'tangerine') return 'grok';
  if (tc === 'violet') return 'qwen';
  if (tc === 'sakura') return 'gemini';
  if (tc === 'coral') return 'glm';
  if (tc === 'mint') return 'kimi';
  return 'claude';
}

function replaceLineChars(line, fn) {
  let out = '';
  for (let i = 0; i < 16; i += 1) out += fn(line[i], i);
  return out;
}

function pixelRowsFor(skinId, pose, avatarOrRows) {
  const raw = Array.isArray(avatarOrRows) ? avatarOrRows : (Array.isArray(avatarOrRows?.rows) ? avatarOrRows.rows : null);
  const presetKey = CHIBI_SKINS[skinId]?.pixelPreset || 'pixel_cat';
  const base = (raw && raw.length === 16 && raw.every((l) => typeof l === 'string' && l.length === 16))
    ? raw
    : (BUILTIN_PIXEL_ROWS[presetKey] || BUILTIN_PIXEL_ROWS.pixel_cat);
  if (pose === 'blink' || pose === 'sleep') {
    const blinked = base.map((line, y) => (y < 4 || y > 8 || !line.includes('W')) ? line : replaceLineChars(line, (ch) => (ch === 'W' ? 'K' : ch)));
    return pose === 'sleep' ? ['................', '................', ...blinked.slice(0, 14)] : blinked;
  }
  if (pose === 'happy' || pose === 'proud' || pose === 'pat') {
    return base.map((line, y) => (y === 5 && line.includes('W') ? replaceLineChars(line, (ch) => (ch === 'W' ? 'K' : ch)) : (y === 6 && line.includes('W') ? replaceLineChars(line, (ch) => (ch === 'W' ? 'L' : ch)) : line)));
  }
  if (pose === 'dizzy') {
    return base.map((line, y) => (y === 5 && line.includes('W') ? replaceLineChars(line, (ch, x) => (ch === 'W' ? (x < 8 ? 'A' : 'W') : ch)) : (y === 6 && line.includes('W') ? replaceLineChars(line, (ch, x) => (ch === 'W' ? (x < 8 ? 'W' : 'A') : ch)) : line)));
  }
  if (pose === 'grab') {
    const lifted = ['................', ...base.slice(0, 14)], tail = base[14] || '................';
    lifted.push(replaceLineChars(tail, (ch, x) => ((x === 3 || x === 12) && ch === '.' ? 'K' : ch)));
    return lifted;
  }
  return base;
}

function buildInlinePixelSvg(skinId, pose, size, opts = {}) {
  const rows = pixelRowsFor(skinId, pose, opts.avatar);
  const tc = String(opts.themeColor || CHIBI_SKINS[skinId]?.defaultColor || 'amber').toLowerCase();
  const extraCls = opts.cls ? ` ${esc(opts.cls)}` : '';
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
  return `<svg class="aa-px-av is-tc-${esc(tc)}${extraCls}" viewBox="0 0 16 16" width="${size}" height="${size}" shape-rendering="crispEdges" aria-hidden="true">${rects.join('')}</svg>`;
}

export function renderPetAvatarImg(skinId, opts = {}) {
  const sid = normalizeSkinAlias(skinId) || 'claude';
  const size = Math.max(12, Math.round(Number(opts.size) || 18));
  const cls = opts.cls ? ` ${esc(opts.cls)}` : '';
  const src = petAssetUrl(sid, 'avatar');
  if (src) {
    return `<img class="aa-pet-av-img is-skin-${esc(sid)}${cls}" src="${esc(src)}" width="${size}" height="${size}" alt="" draggable="false" loading="eager" decoding="async"/>`;
  }
  return buildInlinePixelSvg(sid, 'idle', size, { ...opts, cls: `aa-pet-av-px${opts.cls ? ` ${opts.cls}` : ''}` });
}

export function renderChibiSpriteStack(skinId, primaryPose = 'idle', opts = {}) {
  const sid = normalizeSkinAlias(skinId) || 'claude';
  const basePose = normalizePoseKey(primaryPose);
  const size = Math.max(24, Math.round(Number(opts.size) || 80));
  const baseUrl = petAssetUrl(sid, basePose);
  if (baseUrl) {
    const blinkHtml = opts.blink
      ? `<img class="aa-chibi-img is-blink-ov" src="${esc(petAssetUrl(sid, 'blink'))}" width="${size}" height="${size}" alt="" draggable="false" decoding="async"/>`
      : '';
    const altPose = opts.altPose ? normalizePoseKey(opts.altPose) : '';
    const altCls = opts.altMode === 'hover' ? 'is-hover-ov' : 'is-cycle-ov';
    const altHtml = altPose
      ? `<img class="aa-chibi-img ${altCls}" src="${esc(petAssetUrl(sid, altPose))}" width="${size}" height="${size}" alt="" draggable="false" decoding="async"/>`
      : '';
    return `<span class="aa-chibi-stack is-skin-${esc(sid)}" data-skin="${esc(sid)}" data-pose="${esc(basePose)}"><img class="aa-chibi-img is-base" src="${esc(baseUrl)}" width="${size}" height="${size}" alt="" draggable="false" loading="eager" decoding="async"/>${blinkHtml}${altHtml}</span>`;
  }
  const pxSize = Math.max(36, Math.round(size * 0.84));
  const baseSvg = buildInlinePixelSvg(sid, basePose, pxSize, { ...opts, cls: 'aa-chibi-img aa-chibi-px is-base' });
  const blinkSvg = opts.blink
    ? buildInlinePixelSvg(sid, 'blink', pxSize, { ...opts, cls: 'aa-chibi-img aa-chibi-px is-blink-ov' })
    : '';
  return `<span class="aa-chibi-stack is-pixel-mode is-skin-${esc(sid)}" data-skin="${esc(sid)}" data-pose="${esc(basePose)}">${baseSvg}${blinkSvg}</span>`;
}

export function renderChibiSpriteSvg(skinId, poseFrame = 'idle', expr = 'gaze', opts = {}) {
  const sid = normalizeSkinAlias(skinId) || 'claude';
  let pose = normalizePoseKey(poseFrame);
  if (expr === 'dizzy' && pose === 'idle') pose = 'dizzy';
  else if (expr === 'happy' && pose === 'idle') pose = 'happy';
  const size = opts.scale ? Math.round(38 * Number(opts.scale)) : (Number(opts.size) || 76);
  const blink = (pose === 'idle' || pose === 'sit') && expr === 'gaze';
  return renderChibiSpriteStack(sid, pose, { ...opts, size, blink });
}
