// app/plugins/agent_arena/frontend/skin_pack_modal.js · 面板内「皮肤扩展包中心」（在线一键安装/更新/卸载 + 本地 .zip 拖入导入）
import { esc } from '../../../web/shared/format.js';
import { getInstalledSkinPacks, setInstalledSkinPacks } from './companion_sprites.js?v=0.9.2';

const GUARD_HEADERS = { 'X-Requested-With': 'BattlePanel-V2' };
const MAX_UPLOAD_BYTES = 32 * 1024 * 1024;
const BROWSER_DL_TIMEOUT_MS = 25000;
const GATEWAY_SKIN_BASE = 'http://127.0.0.1:8819/arena/skin_packs';
const DESKTOP_SKIN_BASE = '/api/launcher/skin-packs';
const PANEL_SKIN_BASE = '/api/p/agent_arena/skin_packs';
const RETIRED_MIRROR_HOSTS = new Set(['ghfast.top']);
const GITHUB_MIRROR_PREFIXES = ['https://gh-proxy.com/', 'https://ghproxy.net/'];

export function isUsableSkinDownloadUrl(raw) {
  const s = String(raw || '').trim();
  if (!s) return false;
  try {
    const u = new URL(s);
    const host = String(u.hostname || '').toLowerCase();
    if (!host || RETIRED_MIRROR_HOSTS.has(host) || host.startsWith('169.254.')) return false;
    if (u.protocol === 'https:') return true;
    if (u.protocol === 'http:' && (host === '127.0.0.1' || host === 'localhost')) return true;
  } catch { /* ignore */ }
  return false;
}

export function buildPackMirrors(downloadUrl, rawMirrors) {
  const seen = new Set();
  const out = [];
  const add = (u) => {
    const s = String(u || '').trim();
    if (s && !seen.has(s) && isUsableSkinDownloadUrl(s)) {
      seen.add(s);
      out.push(s);
    }
  };
  if (Array.isArray(rawMirrors)) rawMirrors.forEach(add);
  const primary = String(downloadUrl || '').trim();
  if (primary.toLowerCase().startsWith('https://github.com/') && isUsableSkinDownloadUrl(primary)) {
    GITHUB_MIRROR_PREFIXES.forEach((pfx) => add(`${pfx}${primary}`));
  }
  return out;
}

export function normalizeSkinPackEntry(pack) {
  if (!pack || typeof pack !== 'object') return null;
  const dl = isUsableSkinDownloadUrl(pack.download_url) ? String(pack.download_url).trim() : '';
  return {
    ...pack,
    download_url: dl,
    mirrors: buildPackMirrors(dl, pack.mirrors),
  };
}

export const RECOMMENDED_SKIN_PACKS = [
  normalizeSkinPackEntry({
    id: 'crosspet-chibi',
    name: 'CrossPet 萌宠皮肤包（8 套 × 18 姿势）',
    version: '1.0.0',
    author: 'CrossPet Contributors (Third-party)',
    license: 'CC BY-NC-SA 4.0（仅限个人非商业）',
    notice: '第三方开源动态萌宠素材（小蓝鲸/火龙龙/橘猫咪/黑猫猫/双子星/企鹅鹅/小狐狸/小熊熊），为保持主程序纯 MIT 协议，仅由用户按需自行点击下载到本地。',
    skin_count: 8,
    size_bytes: 1658394,
    sha256: '9b97331dbf5d796dcebaa29c75b6e63ade8b1bb72306c425a8ae75c16e925d0f',
    download_url: 'https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/crosspet-chibi.zip',
    mirrors: [
      'https://gh-proxy.com/https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/crosspet-chibi.zip',
      'https://ghproxy.net/https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/crosspet-chibi.zip',
    ],
  }),
];

function fmtBytes(n) {
  const v = Number(n || 0);
  if (!Number.isFinite(v) || v <= 0) return '';
  if (v < 1024) return `${v} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
  return `${(v / (1024 * 1024)).toFixed(2)} MB`;
}

export async function probeSkinPackBackend(fetchFn = globalThis.fetch) {
  if (typeof fetchFn !== 'function') return { base: '', mode: 'none', catalog: null, error: '当前环境不支持网络请求' };
  const tryCatalog = async (base, expectedMode) => {
    try {
      const res = await fetchFn(`${base}/catalog`, { cache: 'no-store' });
      if (!res?.ok) return null;
      const data = await res.json().catch(() => null);
      if (!data || data.ok !== true) return null;
      const cleanPacks = Array.isArray(data.packs)
        ? data.packs.map(normalizeSkinPackEntry).filter(Boolean)
        : [];
      return { base, mode: data.mode || expectedMode, catalog: { ...data, packs: cleanPacks }, error: '' };
    } catch {
      return null;
    }
  };
  const desktopHit = await tryCatalog(DESKTOP_SKIN_BASE, 'desktop');
  if (desktopHit) return desktopHit;
  const gwHit = await tryCatalog(GATEWAY_SKIN_BASE, 'gateway');
  if (gwHit) return gwHit;
  try {
    const panelRes = await fetchFn(`${PANEL_SKIN_BASE}?_t=${Date.now()}`, { cache: 'no-store' });
    if (panelRes?.ok) {
      const panelData = await panelRes.json().catch(() => null);
      if (panelData && panelData.ok !== false && panelData.writable === true) {
        return {
          base: PANEL_SKIN_BASE,
          mode: 'panel',
          catalog: { ok: true, mode: 'panel', packs: RECOMMENDED_SKIN_PACKS },
          error: '',
        };
      }
    }
  } catch { /* ignore */ }
  return {
    base: '',
    mode: 'none',
    catalog: null,
    error: '未检测到可写皮肤网关（可点击右侧镜像或 GitHub 直连下载 .zip 后放入 data/panel_v2/agent_arena/skin_packs/ 目录）',
  };
}

export async function installPackViaBrowserUpload(backendBase, pack, fetchFn = globalThis.fetch) {
  if (typeof fetchFn !== 'function' || !backendBase || !pack) {
    throw new Error('缺少可用的面板导入通道');
  }
  const norm = normalizeSkinPackEntry(pack) || pack;
  const pid = String(norm.id || '').trim().toLowerCase();
  const sha = String(norm.sha256 || '').trim().toLowerCase();
  const cands = [];
  const seen = new Set();
  [...(Array.isArray(norm.mirrors) ? norm.mirrors : []), norm.download_url].forEach((u) => {
    const s = String(u || '').trim();
    if (s && !seen.has(s) && isUsableSkinDownloadUrl(s)) {
      seen.add(s);
      cands.push(s);
    }
  });
  if (!cands.length) throw new Error('缺少合法的 HTTPS 下载地址');

  let rawBuf = null;
  for (const url of cands) {
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), BROWSER_DL_TIMEOUT_MS) : null;
    try {
      const res = await fetchFn(url, {
        cache: 'no-store',
        ...(ctrl ? { signal: ctrl.signal } : {}),
      });
      if (!res?.ok) continue;
      const buf = await res.arrayBuffer();
      if (buf && buf.byteLength > 0 && buf.byteLength <= MAX_UPLOAD_BYTES) {
        rawBuf = buf;
        break;
      }
    } catch {
      /* try next mirror */
    } finally {
      if (timer) clearTimeout(timer);
    }
  }
  if (!rawBuf) {
    throw new Error('浏览器直拉受限，请点击右侧「镜像 .zip」或「GitHub 直连」下载后拖入下方虚线框导入');
  }

  const qs = `pack_id=${encodeURIComponent(pid)}&sha256=${encodeURIComponent(sha)}`;
  const upRes = await fetchFn(`${backendBase}/upload?${qs}`, {
    method: 'POST',
    headers: { ...GUARD_HEADERS, 'Content-Type': 'application/zip' },
    body: rawBuf,
  });
  const upData = await upRes.json().catch(() => null);
  if (!upRes.ok || !upData?.ok) {
    throw new Error(upData?.error || `HTTP ${upRes.status}`);
  }
  return upData;
}

export async function refreshInstalledPacks(host, fetchFn = globalThis.fetch) {
  if (typeof fetchFn !== 'function') return getInstalledSkinPacks();
  try {
    const res = await fetchFn(`/api/p/agent_arena/skin_packs?_t=${Date.now()}`, { cache: 'no-store' });
    if (res?.ok) {
      const data = await res.json().catch(() => null);
      if (data && data.ok !== false) {
        setInstalledSkinPacks(data);
        if (host?._companion?.pollOnce) void host._companion.pollOnce();
        return getInstalledSkinPacks();
      }
    }
  } catch { /* ignore */ }
  return getInstalledSkinPacks();
}

export function renderSkinPacksModal(modal) {
  const m = modal || {};
  const installed = getInstalledSkinPacks();
  const instPacks = Array.isArray(installed.packs) ? installed.packs : [];
  const instById = new Map(instPacks.map((p) => [String(p.id || '').toLowerCase(), p]));
  const rawRemote = (Array.isArray(m.remotePacks) && m.remotePacks.length) ? m.remotePacks : RECOMMENDED_SKIN_PACKS;
  const remotePacks = rawRemote.map(normalizeSkinPackEntry).filter(Boolean);
  const busyId = String(m.busyId || '');
  const canMutate = Boolean(m.backendBase);
  const modeBadge = m.backendMode === 'desktop'
    ? '<span class="aa-badge is-online">🖥️ 桌面端极速通道（多线路镜像）</span>'
    : (m.backendMode === 'gateway'
      ? '<span class="aa-badge is-online">🔌 :8819 伴侣网关通道</span>'
      : (m.backendMode === 'panel'
        ? '<span class="aa-badge is-online">🌐 面板直连通道（镜像加速 + 本地校验）</span>'
        : '<span class="aa-badge is-paused">📁 纯本地只读模式</span>'));

  const onlineBanner = (!m.loading && (m.remoteError || m.backendError))
    ? `<div class="aa-sub">${esc(m.backendError || m.remoteError)}</div>`
    : '';
  const onlineHtml = m.loading
    ? '<div class="aa-empty">正在并发测速拉取在线皮肤扩展包目录…</div>'
    : `${onlineBanner}${remotePacks.map((p) => {
          const pid = String(p.id || '').toLowerCase();
          const cur = instById.get(pid);
          const sameVer = cur && String(cur.version || '') === String(p.version || '');
          const isBusy = busyId === pid;
          const sizeTxt = fmtBytes(p.size_bytes);
          const lic = String(p.license || '未知协议');
          const notice = String(p.notice || p.description || '');
          const mirrors = Array.isArray(p.mirrors) ? p.mirrors : [];
          const mirrorHref = String(mirrors[0] || p.download_url || '');
          const backupHref = String(mirrors[1] || '');
          const directHref = String(p.download_url || '');
          const extraDlBtns = [
            mirrorHref ? `<a class="aa-btn mini" href="${esc(mirrorHref)}" target="_blank" rel="noopener noreferrer" title="国内镜像加速下载 .zip 后可拖入下方导入">镜像 .zip</a>` : '',
            (directHref && directHref !== mirrorHref) ? `<a class="aa-btn mini" href="${esc(directHref)}" target="_blank" rel="noopener noreferrer" title="GitHub 官方源直连下载 .zip">GitHub 直连</a>` : '',
          ].filter(Boolean).join('');
          const readonlyDlBtns = [
            mirrorHref ? `<a class="aa-btn mini primary" href="${esc(mirrorHref)}" target="_blank" rel="noopener noreferrer">🌐 镜像下载 .zip</a>` : '',
            (backupHref && backupHref !== mirrorHref) ? `<a class="aa-btn mini" href="${esc(backupHref)}" target="_blank" rel="noopener noreferrer">备用线路</a>` : '',
            (directHref && directHref !== mirrorHref) ? `<a class="aa-btn mini" href="${esc(directHref)}" target="_blank" rel="noopener noreferrer">GitHub 直连</a>` : '',
          ].filter(Boolean).join('');
          const actBtns = !canMutate
            ? (readonlyDlBtns || '<span class="aa-sub">暂无可用下载源</span>')
            : (sameVer
              ? `<span class="aa-badge is-online">✓ 已安装</span><button type="button" class="aa-btn mini danger" data-aa-sp-uninstall="${esc(pid)}"${busyId ? ' disabled' : ''}>卸载</button>`
              : `<button type="button" class="aa-btn mini primary" data-aa-sp-install="${esc(pid)}"${busyId ? ' disabled' : ''}>${isBusy ? '⏳ 下载校验中…' : (cur ? `↻ 更新 v${esc(p.version || '')}` : '⬇ 一键安装')}</button>${extraDlBtns}`);
          return `
            <div class="aa-sp-item">
              <div class="aa-sp-head">
                <div class="aa-sp-title">
                  <strong>${esc(p.name || pid)}</strong>
                  <span class="aa-badge">v${esc(p.version || '1.0.0')}</span>
                  <span class="aa-badge">${esc(lic)}</span>
                  ${p.skin_count ? `<span class="aa-sub">${Number(p.skin_count)} 套形象</span>` : ''}
                  ${sizeTxt ? `<span class="aa-sub">${esc(sizeTxt)}</span>` : ''}
                </div>
                <div class="aa-form-row">${actBtns}</div>
              </div>
              ${notice ? `<div class="aa-sub">${esc(notice)}</div>` : ''}
            </div>
          `;
        }).join('')}`;

  const installedHtml = instPacks.length
    ? instPacks.map((p) => {
        const pid = String(p.id || '').toLowerCase();
        const isBusy = busyId === pid;
        return `
          <div class="aa-sp-item">
            <div class="aa-sp-head">
              <div class="aa-sp-title">
                <strong>${esc(p.name || pid)}</strong>
                <span class="aa-badge">v${esc(p.version || '1.0.0')}</span>
                <span class="aa-badge">${esc(p.license || '自定义')}</span>
                <span class="aa-sub">${Number(p.skin_count ?? (Array.isArray(p.skins) ? p.skins.length : 0))} 套形象 · ${esc(p.source_kind === 'zip' ? '.zip 扩展包' : '目录扩展包')}</span>
              </div>
              <div class="aa-form-row">
                ${canMutate
                  ? `<button type="button" class="aa-btn mini danger" data-aa-sp-uninstall="${esc(pid)}"${busyId ? ' disabled' : ''}>${isBusy ? '⏳ 卸载中…' : '🗑️ 卸载'}</button>`
                  : '<span class="aa-sub">手动删除目录文件即可</span>'}
              </div>
            </div>
          </div>
        `;
      }).join('')
    : '<div class="aa-sub">当前未安装外部皮肤扩展包，默认使用 MIT 内置 16×16 纯内联 SVG 像素宠（零外链、零体积负担）。</div>';

  return `
    <div class="aa-modal">
      <div class="aa-card-hd">
        <h3 class="aa-card-t">📦 桌宠皮肤扩展包中心</h3>
        <div class="aa-form-row">
          ${modeBadge}
          <button type="button" class="aa-btn mini" data-aa-sp-refresh${busyId ? ' disabled' : ''}>↻ 刷新</button>
          <button type="button" class="aa-btn mini" data-aa-act="close-modal">✕</button>
        </div>
      </div>
      <div class="aa-sub">在线扩展包支持自动国内镜像加速 + SHA256 安全校验，安装或导入后 3 秒内热生效，无需重启面板。</div>
      <div class="aa-sp-sec">
        <div class="aa-sp-sec-t">🌐 在线精选扩展包</div>
        <div class="aa-list">${onlineHtml}</div>
      </div>
      <div class="aa-sp-sec">
        <div class="aa-sp-sec-t">📁 本地 .zip 皮肤包一键导入（自研调试 / 线下分享）</div>
        <div class="aa-sp-dropzone${canMutate ? '' : ' is-disabled'}" data-aa-sp-dropzone tabindex="0" role="button" aria-label="拖入或选择 .zip 皮肤扩展包">
          <input type="file" accept=".zip,application/zip" data-aa-sp-file hidden${canMutate ? '' : ' disabled'}>
          <div class="aa-sp-drop-title">${busyId === '__upload__' ? '⏳ 正在校验并导入皮肤包…' : '📂 将 .zip 皮肤扩展包拖到这里，或点击选择文件'}</div>
          <div class="aa-sub">自动校验 skin_pack.json 与素材完整性（上限 32MB，仅允许图片/清单文件，规范见 docs/PET_SKIN_PACK_SPEC.md）</div>
        </div>
      </div>
      <div class="aa-sp-sec">
        <div class="aa-sp-sec-t">🧩 当前已安装扩展包（${instPacks.length}）</div>
        <div class="aa-list">${installedHtml}</div>
      </div>
      <div class="aa-form-row" style="justify-content:flex-end;margin-top:4px">
        ${m.returnModal ? '<button type="button" class="aa-btn primary" data-aa-sp-back>← 返回继续选形象</button>' : ''}
        <button type="button" class="aa-btn" data-aa-act="close-modal">完成</button>
      </div>
    </div>
  `;
}

function bindSkinPackDropHandlers(host, emitToast) {
  if (!host?._root || host._skinPackBound) return;
  host._skinPackBound = true;
  const uploadFile = async (file) => {
    if (!file || host._modal?.kind !== 'skin-packs' || !host._modal.backendBase || host._modal.busyId) return;
    if (!String(file.name || '').toLowerCase().endsWith('.zip')) {
      emitToast('请选择 .zip 格式的皮肤扩展包');
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      emitToast('皮肤包体积超过 32MB 上限');
      return;
    }
    host._modal.busyId = '__upload__';
    host._render();
    try {
      const buf = await file.arrayBuffer();
      const res = await fetch(`${host._modal.backendBase}/upload`, {
        method: 'POST',
        headers: { ...GUARD_HEADERS, 'Content-Type': 'application/zip' },
        body: buf,
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.ok) throw new Error(data?.error || `HTTP ${res.status}`);
      await refreshInstalledPacks(host);
      await host._loadAll(true);
      emitToast(`🎉 已导入皮肤包「${data.pack?.name || data.pack?.id}」（${data.pack?.skin_count || 0} 套形象），已立即生效`);
    } catch (err) {
      emitToast(`导入皮肤包失败：${err?.message || err}`);
    } finally {
      if (host._modal?.kind === 'skin-packs') {
        host._modal.busyId = '';
        host._render();
      }
    }
  };
  host._root.addEventListener('change', (ev) => {
    const inp = ev.target?.closest?.('[data-aa-sp-file]');
    if (!inp || !inp.files?.[0]) return;
    const f = inp.files[0];
    inp.value = '';
    uploadFile(f);
  });
  host._root.addEventListener('dragover', (ev) => {
    const dz = ev.target?.closest?.('[data-aa-sp-dropzone]');
    if (!dz || host._modal?.kind !== 'skin-packs' || !host._modal.backendBase) return;
    ev.preventDefault();
    dz.classList.add('is-over');
  });
  host._root.addEventListener('dragleave', (ev) => {
    const dz = ev.target?.closest?.('[data-aa-sp-dropzone]');
    if (dz) dz.classList.remove('is-over');
  });
  host._root.addEventListener('drop', (ev) => {
    const dz = ev.target?.closest?.('[data-aa-sp-dropzone]');
    if (!dz || host._modal?.kind !== 'skin-packs') return;
    ev.preventDefault();
    dz.classList.remove('is-over');
    const f = ev.dataTransfer?.files?.[0];
    if (f) uploadFile(f);
  });
}

export async function openSkinPacksModal(host, emitToast) {
  bindSkinPackDropHandlers(host, emitToast);
  const reqSeq = (Number(host._skinPackReqSeq || 0) + 1);
  host._skinPackReqSeq = reqSeq;
  const prevReturn = host._modal?.kind === 'skin-packs'
    ? (host._modal.returnModal || null)
    : (host._modal ? { ...host._modal } : null);
  host._modal = {
    kind: 'skin-packs',
    reqSeq,
    returnModal: prevReturn,
    loading: true,
    backendBase: '',
    backendMode: 'none',
    backendError: '',
    remoteError: '',
    remotePacks: [],
    busyId: '',
  };
  host._render();
  const [probe] = await Promise.all([probeSkinPackBackend(), refreshInstalledPacks(host)]);
  if (host._modal?.kind !== 'skin-packs' || host._modal.reqSeq !== reqSeq) return;
  host._modal.loading = false;
  host._modal.backendBase = probe.base;
  host._modal.backendMode = probe.mode;
  host._modal.backendError = probe.error;
  host._modal.remoteError = String(probe.catalog?.remote_error || '');
  host._modal.remotePacks = Array.isArray(probe.catalog?.packs) ? probe.catalog.packs : [];
  host._render();
}

export async function handleSkinPackModalClick(host, ev, emitToast) {
  const openBtn = ev.target?.closest?.('[data-aa-act="open-skin-packs"]');
  if (openBtn) {
    await openSkinPacksModal(host, emitToast);
    return true;
  }
  if (host._modal?.kind !== 'skin-packs') return false;

  if (ev.target?.closest?.('[data-aa-sp-back]')) {
    host._modal = host._modal.returnModal || null;
    host._render();
    return true;
  }
  if (ev.target?.closest?.('[data-aa-sp-refresh]')) {
    await openSkinPacksModal(host, emitToast);
    emitToast('✓ 已刷新皮肤扩展包目录');
    return true;
  }
  const dz = ev.target?.closest?.('[data-aa-sp-dropzone]');
  if (dz && !ev.target?.closest?.('input[type="file"]')) {
    if (!host._modal.backendBase) {
      emitToast('请先启动桌面端或 :8819 网关再在线导入');
      return true;
    }
    dz.querySelector('[data-aa-sp-file]')?.click?.();
    return true;
  }
  const insBtn = ev.target?.closest?.('[data-aa-sp-install]');
  if (insBtn) {
    const pid = String(insBtn.getAttribute('data-aa-sp-install') || '').toLowerCase();
    const rawPool = (Array.isArray(host._modal.remotePacks) && host._modal.remotePacks.length) ? host._modal.remotePacks : RECOMMENDED_SKIN_PACKS;
    const pool = rawPool.map(normalizeSkinPackEntry).filter(Boolean);
    const pack = pool.find((p) => String(p.id || '').toLowerCase() === pid);
    if (!pack || !host._modal.backendBase || host._modal.busyId) return true;
    host._modal.busyId = pid;
    host._render();
    try {
      let data = null;
      if (host._modal.backendMode === 'panel') {
        data = await installPackViaBrowserUpload(host._modal.backendBase, pack);
      } else {
        try {
          const res = await fetch(`${host._modal.backendBase}/install`, {
            method: 'POST',
            headers: { ...GUARD_HEADERS, 'Content-Type': 'application/json' },
            body: JSON.stringify({
              pack_id: pid,
              download_url: pack.download_url || '',
              mirrors: Array.isArray(pack.mirrors) ? pack.mirrors : [],
              sha256: pack.sha256 || '',
            }),
          });
          const parsed = await res.json().catch(() => null);
          if (!res.ok || !parsed?.ok) throw new Error(parsed?.error || `HTTP ${res.status}`);
          data = parsed;
        } catch (backendErr) {
          data = await installPackViaBrowserUpload(host._modal.backendBase, pack).catch(() => {
            throw backendErr;
          });
        }
      }
      await refreshInstalledPacks(host);
      await host._loadAll(true);
      emitToast(`🎉 已安装皮肤包「${data.pack?.name || pid}」（${data.pack?.skin_count || 0} 套形象），已立即生效`);
    } catch (err) {
      emitToast(`安装皮肤包失败：${err?.message || err}`);
    } finally {
      if (host._modal?.kind === 'skin-packs') {
        host._modal.busyId = '';
        host._render();
      }
    }
    return true;
  }
  const unBtn = ev.target?.closest?.('[data-aa-sp-uninstall]');
  if (unBtn) {
    const pid = String(unBtn.getAttribute('data-aa-sp-uninstall') || '').toLowerCase();
    if (!pid || !host._modal.backendBase || host._modal.busyId) return true;
    host._modal.busyId = pid;
    host._render();
    try {
      const res = await fetch(`${host._modal.backendBase}/uninstall`, {
        method: 'POST',
        headers: { ...GUARD_HEADERS, 'Content-Type': 'application/json' },
        body: JSON.stringify({ pack_id: pid }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.ok) throw new Error(data?.error || `HTTP ${res.status}`);
      await refreshInstalledPacks(host);
      await host._loadAll(true);
      emitToast(`✓ 已卸载皮肤包「${pid}」，已平滑回退至内置像素宠`);
    } catch (err) {
      emitToast(`卸载皮肤包失败：${err?.message || err}`);
    } finally {
      if (host._modal?.kind === 'skin-packs') {
        host._modal.busyId = '';
        host._render();
      }
    }
    return true;
  }
  return false;
}
