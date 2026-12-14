// 面板 v2 壳 · 全局「识股贴标签 & 只读真实账本」3-Tab 弹窗（纯 ESM，零裸色）
import { esc } from './shared/format.js';

const MAX_IMG_BYTES = 6 * 1024 * 1024;
const TIMEOUT_PARSE_MS = 15000;
const TIMEOUT_OCR_MS = 35000;
const TIMEOUT_AI_MS = 90000;

async function copyText(text) {
  const s = String(text || '');
  if (!s) return false;
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(s);
      return true;
    }
  } catch (_) { /* 降级 textarea 复制 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = s;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.append(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return !!ok;
  } catch (_) {
    return false;
  }
}

async function reqJson(method, url, body, timeoutMs = TIMEOUT_PARSE_MS) {
  const ctrl = new AbortController();
  const timer = timeoutMs > 0 ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
  const opts = method === 'POST'
    ? {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
      signal: ctrl.signal,
    }
    : { headers: { Accept: 'application/json' }, signal: ctrl.signal };
  try {
    const res = await fetch(url, opts);
    const txt = await res.text();
    let data = null;
    try { data = txt ? JSON.parse(txt) : null; } catch (_) { data = null; }
    if (!data || typeof data !== 'object') {
      throw new Error(res.status === 503 ? '作战面板内核正在唤醒，请稍候重试' : ('HTTP ' + res.status + ' 非 JSON 响应'));
    }
    if (!res.ok || data.ok === false) {
      const err = new Error(data.detail || data.error || ('HTTP ' + res.status));
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data;
  } catch (e) {
    if (e && e.name === 'AbortError') {
      throw new Error('请求超时（>' + Math.round(timeoutMs / 1000) + 's），请稍后重试');
    }
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

function fallbackSelectionMmdd() {
  const d = new Date();
  if (d.getDay() === 0) d.setDate(d.getDate() - 2);
  else if (d.getDay() === 6) d.setDate(d.getDate() - 1);
  else if (d.getHours() < 9) {
    d.setDate(d.getDate() - (d.getDay() === 1 ? 3 : 1));
  }
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return m + day;
}

function isMmddGroup(g) {
  return !!(g && /^\d{4}$/.test(String(g.name || '').trim()));
}

function fmtPrice(v) {
  const n = Number(v);
  return Number.isFinite(n) ? n.toFixed(2) : '—';
}

function fmtQty(v) {
  const n = Number(v);
  return Number.isFinite(n) ? String(Math.round(n)) : '—';
}

function fmtDate(raw) {
  const s = String(raw || '').replace(/\D/g, '');
  if (s.length === 8) return s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8);
  return String(raw || '—');
}

export function initShellLedger({ openSettings, closeSettings, toast }) {
  let modal = null;
  let activeTab = 'tag'; // tag | import | ledger

  // Tab 1 state
  let tagText = '';
  let tagImgDataUrl = '';
  let tagImgName = '';
  let tagStocks = [];           // [{code, code6, name, in_holdings}]
  let tagSelected = new Set();  // code
  let tagGroups = [];           // from /api/real_ledger/parse
  let tagTodayMmdd = '';        // from server trade_clock.selection_mmdd (09:00 cutoff)
  let tagTarget = 'stock_holdings'; // stock_holdings | __mmdd__ | stock_default | <gid>
  let tagNewGroupOpen = false;
  let tagNewGroupName = '';
  let tagBusy = false;
  let tagMsg = '';
  let tagMsgKind = '';

  // Tab 2 state
  let impText = '';
  let impImgDataUrl = '';
  let impImgName = '';
  let impPositions = [];
  let impTrades = [];
  let impSyncHoldings = true;
  let impReplacePositions = false;
  let impBusy = false;
  let impMsg = '';
  let impMsgKind = '';

  // Tab 3 state
  let ledger = null;
  let ledgerLoading = false;
  let ledgerErr = '';

  const readImageFile = (file, targetTab) => {
    if (!file) return;
    if (file.size > MAX_IMG_BYTES) {
      const msg = '图片超过 6MB 上限，请裁切或压缩后再粘贴';
      if (typeof toast === 'function') toast('✗ ' + msg);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result || '');
      if (targetTab === 'import') {
        impImgDataUrl = url;
        impImgName = file.name || '剪贴板截图.png';
      } else {
        tagImgDataUrl = url;
        tagImgName = file.name || '剪贴板截图.png';
      }
      paintModal();
    };
    reader.readAsDataURL(file);
  };

  const readTextFile = (file) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      impText = String(reader.result || '');
      impMsg = '已载入文件：' + file.name + '（' + impText.length + ' 字），点击「⚡ 本地解析」即可预览';
      impMsgKind = '';
      paintModal();
    };
    reader.readAsText(file, 'utf-8');
  };

  const loadLedger = async () => {
    ledgerLoading = true;
    ledgerErr = '';
    if (modal && !modal.hidden && activeTab === 'ledger') paintModal();
    try {
      ledger = await reqJson('GET', '/api/real_ledger', null, TIMEOUT_PARSE_MS);
    } catch (e) {
      ledgerErr = e && e.message ? e.message : String(e);
    } finally {
      ledgerLoading = false;
      if (modal && !modal.hidden && activeTab === 'ledger') paintModal();
    }
  };

  const loadGroups = async () => {
    try {
      const res = await reqJson('POST', '/api/real_ledger/parse', { text: '', mode: 'stocks' }, TIMEOUT_PARSE_MS);
      if (Array.isArray(res.groups)) tagGroups = res.groups;
      if (res.today_mmdd) tagTodayMmdd = String(res.today_mmdd);
    } catch (_) { /* 静默使用默认组 */ }
  };

  const runCreateGroup = async () => {
    const nm = String(tagNewGroupName || '').trim();
    if (!nm) {
      tagMsg = '请输入新分组名称';
      tagMsgKind = 'err';
      paintModal();
      return;
    }
    if (tagBusy) return;
    tagBusy = true;
    try {
      const res = await reqJson('POST', '/api/p/watchlist/group/add', { name: nm, kind: 'stock' }, TIMEOUT_PARSE_MS);
      const grp = res && res.group;
      if (grp && grp.id) {
        if (!tagGroups.some((g) => g && g.id === grp.id)) tagGroups = tagGroups.concat([grp]);
        tagTarget = grp.id;
        tagNewGroupOpen = false;
        tagNewGroupName = '';
        const tip = res.action === 'exists' ? ('分组「' + nm + '」已存在，已自动选中') : ('✓ 已新建分组「' + nm + '」并选中');
        tagMsg = tip;
        tagMsgKind = 'ok';
        if (typeof toast === 'function') toast(tip);
        try { document.dispatchEvent(new CustomEvent('panel:watchlist-updated', { detail: res })); } catch (_) {}
      }
    } catch (e) {
      tagMsg = '✗ 建组失败：' + (e && e.message ? e.message : String(e));
      tagMsgKind = 'err';
    } finally {
      tagBusy = false;
      paintModal();
    }
  };

  const runTagParse = async (useAi) => {
    if (tagBusy) return;
    if (!tagImgDataUrl && !tagText.trim()) {
      tagMsg = useAi
        ? '请先粘贴截图（Ctrl+V）或输入文本后再点击 AI 识图提取'
        : '请先粘贴股票截图（Ctrl+V）或包含股票名称/代码的文字';
      tagMsgKind = 'err';
      paintModal();
      return;
    }
    tagBusy = true;
    tagMsg = useAi
      ? '🤖 正在调用 AI 视觉/文本模型识别股票标签…'
      : (tagImgDataUrl ? '📷 正在本地离线 OCR 识图提取股票…（首次约 2~3 秒，免 AI）' : '⚡ 正在本地极速识别股票标签…');
    tagMsgKind = '';
    paintModal();
    try {
      const res = useAi
        ? await reqJson('POST', '/api/ai/recognize', { text: tagText, image_data_url: tagImgDataUrl, mode: 'stocks' }, TIMEOUT_AI_MS)
        : await reqJson(
          'POST',
          '/api/real_ledger/parse',
          { text: tagText, image_data_url: tagImgDataUrl, mode: 'stocks' },
          tagImgDataUrl ? TIMEOUT_OCR_MS : TIMEOUT_PARSE_MS
        );
      const list = Array.isArray(res.stocks) ? res.stocks : [];
      if (Array.isArray(res.groups) && res.groups.length) tagGroups = res.groups;
      if (res.today_mmdd) tagTodayMmdd = String(res.today_mmdd);
      tagStocks = list;
      tagSelected = new Set(list.map((s) => s.code));
      const ocrTag = (!useAi && res.ocr_used) ? '（本地 OCR 离线提取）' : '';
      tagMsg = list.length
        ? ('✓ 已识别 ' + list.length + ' 只标的' + ocrTag + '，可点击胶囊增删后一键加入分组')
        : ('未识别到有效 A 股 / ETF 代码或名称' + (tagImgDataUrl && !useAi ? '，可尝试裁切清晰截图或点「🤖 AI 识图提取」' : '，请检查输入内容'));
      tagMsgKind = list.length ? 'ok' : 'err';
    } catch (e) {
      tagMsg = '✗ ' + (e && e.message ? e.message : String(e));
      tagMsgKind = 'err';
    } finally {
      tagBusy = false;
      paintModal();
    }
  };

  const runBatchAdd = async () => {
    if (tagBusy) return;
    const items = tagStocks.filter((s) => tagSelected.has(s.code));
    if (!items.length) {
      tagMsg = '请至少勾选 1 只股票标签';
      tagMsgKind = 'err';
      paintModal();
      return;
    }
    tagBusy = true;
    tagMsg = '正在写入目标分组…';
    tagMsgKind = '';
    paintModal();
    try {
      const isMmdd = tagTarget === '__mmdd__';
      const payload = {
        items: items.map((s) => ({ code: s.code, name: s.name })),
        group: isMmdd ? '' : tagTarget,
        auto_mmdd: isMmdd,
      };
      const res = await reqJson('POST', '/api/real_ledger/batch_watchlist', payload, TIMEOUT_PARSE_MS);
      const mmdd = tagTodayMmdd || fallbackSelectionMmdd();
      const gname = res.group_name || (isMmdd ? ('选股 ' + mmdd) : tagTarget);
      const parts = ['新增 ' + (res.added || 0)];
      if (res.moved) parts.push('换组 ' + res.moved);
      if (res.skipped) parts.push('已在组 ' + res.skipped);
      const summary = '✓ 已加入「' + gname + '」（' + parts.join('，') + '）';
      tagMsg = summary;
      tagMsgKind = 'ok';
      if (typeof toast === 'function') toast(summary);
      try { document.dispatchEvent(new CustomEvent('panel:watchlist-updated', { detail: res })); } catch (_) {}
    } catch (e) {
      tagMsg = '✗ 写入失败：' + (e && e.message ? e.message : String(e));
      tagMsgKind = 'err';
    } finally {
      tagBusy = false;
      paintModal();
    }
  };

  const runImportParse = async (useAi) => {
    if (impBusy) return;
    if (!impImgDataUrl && !impText.trim()) {
      impMsg = useAi
        ? '请先粘贴券商截图（Ctrl+V）或文本后再调用 AI 识图解析'
        : '请先粘贴券商持仓/交割单表格、CSV/TSV、截图或外部 AI JSON，或上传 .csv/.txt 文件';
      impMsgKind = 'err';
      paintModal();
      return;
    }
    impBusy = true;
    impMsg = useAi
      ? '🤖 正在调用 AI 识别持仓与交割单…'
      : (impImgDataUrl ? '📷 正在本地 OCR 解析截图…' : '⚡ 正在本地解析表格 / CSV / JSON…');
    impMsgKind = '';
    paintModal();
    try {
      const res = useAi
        ? await reqJson('POST', '/api/ai/recognize', { text: impText, image_data_url: impImgDataUrl, mode: 'ledger' }, TIMEOUT_AI_MS)
        : await reqJson(
          'POST',
          '/api/real_ledger/parse',
          { text: impText, image_data_url: impImgDataUrl, mode: 'ledger' },
          impImgDataUrl ? TIMEOUT_OCR_MS : TIMEOUT_PARSE_MS
        );
      impPositions = Array.isArray(res.positions) ? res.positions : [];
      impTrades = Array.isArray(res.trades) ? res.trades : [];
      if (!impPositions.length && !impTrades.length) {
        impMsg = (!useAi && impImgDataUrl)
          ? '本地 OCR 未识别出结构化交割单（复杂多列交割单截图建议点「🤖 AI 识图解析」，纯股票名单可切「识股贴标签入池」）'
          : '未解析出持仓或交割单记录（若是纯股票名单请切到「🏷 识股贴标签入池」标签）';
        impMsgKind = 'err';
      } else {
        impMsg = '✓ 已解析 ' + impPositions.length + ' 条持仓、' + impTrades.length + ' 条交割单，核对无误后点击「写入只读真实账本」';
        impMsgKind = 'ok';
      }
    } catch (e) {
      impMsg = '✗ ' + (e && e.message ? e.message : String(e));
      impMsgKind = 'err';
    } finally {
      impBusy = false;
      paintModal();
    }
  };

  const runImportCommit = async () => {
    if (impBusy) return;
    if (!impPositions.length && !impTrades.length) {
      impMsg = '请先解析出持仓或交割单预览后再写入';
      impMsgKind = 'err';
      paintModal();
      return;
    }
    impBusy = true;
    impMsg = '正在写入只读真实账本…';
    impMsgKind = '';
    paintModal();
    try {
      const res = await reqJson('POST', '/api/real_ledger/import', {
        positions: impPositions,
        trades: impTrades,
        sync_holdings: impSyncHoldings,
        replace_positions: impReplacePositions,
      }, TIMEOUT_PARSE_MS);
      const summary = '✓ 已写入只读真实账本（持仓 ' + (res.counts ? res.counts.positions : impPositions.length)
        + ' · 交割单 ' + (res.counts ? res.counts.trades : impTrades.length) + '）';
      impMsg = summary;
      impMsgKind = 'ok';
      if (typeof toast === 'function') toast(summary);
      try { document.dispatchEvent(new CustomEvent('panel:watchlist-updated', { detail: res })); } catch (_) {}
      try { document.dispatchEvent(new CustomEvent('panel:real-ledger-updated', { detail: res })); } catch (_) {}
      loadLedger();
    } catch (e) {
      impMsg = '✗ 写入失败：' + (e && e.message ? e.message : String(e));
      impMsgKind = 'err';
    } finally {
      impBusy = false;
      paintModal();
    }
  };

  const runDelete = async (scope, extra) => {
    if (scope === 'all' || scope === 'all_positions' || scope === 'all_trades') {
      const label = scope === 'all' ? '全部真实账本记录' : (scope === 'all_positions' ? '全部真实持仓' : '全部真实交割单');
      if (typeof window !== 'undefined' && typeof window.confirm === 'function') {
        if (!window.confirm('确认清空' + label + '？此操作不可撤销。')) return;
      }
    }
    try {
      await reqJson('POST', '/api/real_ledger/delete', Object.assign({ scope }, extra || {}), TIMEOUT_PARSE_MS);
      if (typeof toast === 'function') toast('✓ 已更新只读真实账本');
      try { document.dispatchEvent(new CustomEvent('panel:real-ledger-updated', { detail: { scope } })); } catch (_) {}
      await loadLedger();
    } catch (e) {
      if (typeof toast === 'function') toast('✗ 删除失败：' + (e && e.message ? e.message : String(e)));
    }
  };

  const renderImgZone = (kind, dataUrl, fileName) => {
    const inputId = kind === 'import' ? 'rl-imp-img-in' : 'rl-tag-img-in';
    if (dataUrl) {
      return '<div class="rl-img-box has-img">'
        + '<img class="rl-img-thumb" src="' + esc(dataUrl) + '" alt="截图预览" />'
        + '<div class="rl-img-meta"><span class="rl-img-name">' + esc(fileName || '已粘贴截图') + '</span>'
        + '<button type="button" class="btn" data-rl="clear-img" data-rl-kind="' + kind + '">✕ 移除截图</button></div>'
        + '</div>';
    }
    return '<div class="rl-img-box">'
      + '<span class="rl-img-tip">支持直接按 <b>Ctrl+V</b> 粘贴券商/自选截图，或</span>'
      + '<label class="btn rl-file-lbl" for="' + inputId + '">🖼 上传截图</label>'
      + '<input type="file" id="' + inputId + '" accept="image/*" hidden />'
      + '</div>';
  };

  const renderTabTag = () => {
    const mmdd = tagTodayMmdd || fallbackSelectionMmdd();
    const customGroups = (tagGroups || []).filter(
      (g) => g && g.id && g.id !== 'stock_holdings' && g.id !== 'stock_default' && !isMmddGroup(g)
    );
    const pillsHtml = tagStocks.length
      ? ('<div class="rl-sec-hd"><span>识别结果（已选 <b>' + tagSelected.size + '</b> / ' + tagStocks.length + ' 只）</span>'
        + '<div class="rl-mini-ops">'
        + '<button type="button" class="air-link" data-rl="sel-all">全选</button>'
        + '<button type="button" class="air-link" data-rl="sel-none">清空</button>'
        + '</div></div>'
        + '<div class="rl-tags">'
        + tagStocks.map((s) => {
          const on = tagSelected.has(s.code);
          return '<button type="button" class="rl-tag' + (on ? ' is-on' : '') + '" data-rl-code="' + esc(s.code) + '">'
            + '<span class="rl-tag-n">' + esc(s.name || s.code6) + '</span>'
            + '<span class="rl-tag-c">' + esc(s.code6 || s.code) + '</span>'
            + (s.in_holdings ? '<span class="rl-tag-h">持仓</span>' : '')
            + '</button>';
        }).join('')
        + '</div>')
      : '';

    const newGroupBar = tagNewGroupOpen
      ? ('<div class="rl-new-grp-bar">'
        + '<input id="rl-new-grp-in" class="rl-new-grp-in" type="text" maxlength="16" placeholder="输入新分组名…" value="' + esc(tagNewGroupName) + '" />'
        + '<button type="button" class="btn primary rl-new-grp-btn" data-rl="new-group-ok"' + (tagBusy ? ' disabled' : '') + '>创建</button>'
        + '<button type="button" class="btn rl-new-grp-btn" data-rl="new-group-cancel">取消</button>'
        + '</div>')
      : '';

    const groupPills =
      '<div class="rl-sec-hd"><div class="rl-sec-title"><span>目标分组</span>'
      + '<button type="button" class="rl-grp-plus" data-rl="new-group-open" title="新建自选分组" aria-label="新建自选分组">＋</button>'
      + '</div></div>'
      + newGroupBar
      + '<div class="rl-groups">'
      + '<button type="button" class="rl-grp' + (tagTarget === 'stock_holdings' ? ' is-on' : '') + '" data-rl-grp="stock_holdings">📌 持仓</button>'
      + '<button type="button" class="rl-grp' + (tagTarget === '__mmdd__' ? ' is-on' : '') + '" data-rl-grp="__mmdd__">📅 选股 ' + esc(mmdd) + '</button>'
      + '<button type="button" class="rl-grp' + (tagTarget === 'stock_default' ? ' is-on' : '') + '" data-rl-grp="stock_default">⭐ 自选</button>'
      + customGroups.map((g) =>
        '<button type="button" class="rl-grp' + (tagTarget === g.id ? ' is-on' : '') + '" data-rl-grp="' + esc(g.id) + '">' + esc(g.name || g.id) + '</button>'
      ).join('')
      + '</div>';

    const msgCls = 'msg' + (tagMsgKind === 'err' ? ' err' : (tagMsgKind === 'ok' ? ' ok' : ''));
    const aiTipBtn = (tagMsgKind === 'err' && /API|密钥|模型|视觉|识图/.test(tagMsg))
      ? ' <button type="button" class="air-link" data-rl="open-settings">⚙ 去配置 AI 接口</button>'
      : '';

    return '<div class="air-pane">'
      + '<label class="air-lbl" for="rl-tag-txt">粘贴大段文字或直接粘贴股票截图（支持免 AI 本地 OCR）：</label>'
      + '<textarea id="rl-tag-txt" class="rl-ta" rows="4" placeholder="例如：今日关注 603175 超颖电子、中际旭创、300502 新易盛，以及 512480 半导体ETF…">' + esc(tagText) + '</textarea>'
      + renderImgZone('tag', tagImgDataUrl, tagImgName)
      + '<div class="air-ops">'
      + '<button type="button" class="btn primary" data-rl="tag-parse"' + (tagBusy ? ' disabled' : '') + '>'
      + (tagImgDataUrl ? '⚡ 本地识股 / OCR（免 AI）' : '⚡ 秒识股票标签') + '</button>'
      + '<button type="button" class="btn" data-rl="tag-ai"' + (tagBusy ? ' disabled' : '') + '>🤖 AI 识图提取</button>'
      + '</div>'
      + '<div class="' + msgCls + '">' + esc(tagMsg) + aiTipBtn + '</div>'
      + pillsHtml
      + (tagStocks.length ? (groupPills
        + '<div class="air-ops">'
        + '<button type="button" class="btn primary" data-rl="tag-commit"' + (tagBusy || !tagSelected.size ? ' disabled' : '') + '>📥 一键加入所选分组（' + tagSelected.size + ' 只）</button>'
        + '</div>') : '')
      + '</div>';
  };

  const renderPosTable = (rows, deletable) => {
    if (!rows || !rows.length) return '<div class="air-empty">暂无持仓记录</div>';
    return '<div class="rl-tbl-wrap"><table class="rl-tbl"><thead><tr>'
      + '<th>标的</th><th>数量</th><th>成本价</th>'
      + (deletable ? '<th>操作</th>' : '')
      + '</tr></thead><tbody>'
      + rows.map((p) => {
        const code = p.code || p.ts_code || '';
        const name = p.name || code;
        const nameCell = deletable
          ? '<button type="button" class="rl-klink" data-rl-kline="' + esc(code) + '" data-rl-name="' + esc(name) + '">' + esc(name) + ' <em>' + esc(p.code6 || code) + '</em></button>'
          : (esc(name) + ' <em class="rl-code-dim">' + esc(p.code6 || code) + '</em>');
        return '<tr>'
          + '<td>' + nameCell + '</td>'
          + '<td class="rl-num">' + esc(fmtQty(p.qty)) + '</td>'
          + '<td class="rl-num">' + esc(fmtPrice(p.cost_price != null ? p.cost_price : p.cost)) + '</td>'
          + (deletable ? '<td><button type="button" class="air-link" data-rl="del-pos" data-rl-code="' + esc(code) + '">删除</button></td>' : '')
          + '</tr>';
      }).join('')
      + '</tbody></table></div>';
  };

  const renderTradeTable = (rows, deletable) => {
    if (!rows || !rows.length) return '<div class="air-empty">暂无交割单记录</div>';
    return '<div class="rl-tbl-wrap"><table class="rl-tbl"><thead><tr>'
      + '<th>日期</th><th>方向</th><th>标的</th><th>价格</th><th>数量</th>'
      + (deletable ? '<th>操作</th>' : '')
      + '</tr></thead><tbody>'
      + rows.map((t) => {
        const code = t.code || t.ts_code || '';
        const name = t.name || code;
        const side = String(t.side || '').toUpperCase();
        const isBuy = side === 'BUY' || side === 'B';
        const sideHtml = '<span class="rl-side ' + (isBuy ? 'rl-side-b' : 'rl-side-s') + '">' + (isBuy ? 'B 买' : 'S 卖') + '</span>';
        const nameCell = deletable
          ? '<button type="button" class="rl-klink" data-rl-kline="' + esc(code) + '" data-rl-name="' + esc(name) + '">' + esc(name) + ' <em>' + esc(t.code6 || code) + '</em></button>'
          : (esc(name) + ' <em class="rl-code-dim">' + esc(t.code6 || code) + '</em>');
        return '<tr>'
          + '<td class="rl-num">' + esc(fmtDate(t.date)) + (t.time ? (' ' + esc(t.time)) : '') + '</td>'
          + '<td>' + sideHtml + '</td>'
          + '<td>' + nameCell + '</td>'
          + '<td class="rl-num">' + esc(fmtPrice(t.price)) + '</td>'
          + '<td class="rl-num">' + esc(fmtQty(t.qty)) + '</td>'
          + (deletable ? '<td><button type="button" class="air-link" data-rl="del-trade" data-rl-id="' + esc(t.trade_id || t.id || '') + '">删除</button></td>' : '')
          + '</tr>';
      }).join('')
      + '</tbody></table></div>';
  };

  const renderTabImport = () => {
    const msgCls = 'msg' + (impMsgKind === 'err' ? ' err' : (impMsgKind === 'ok' ? ' ok' : ''));
    const aiTipBtn = (impMsgKind === 'err' && /API|密钥|模型|视觉|识图/.test(impMsg))
      ? ' <button type="button" class="air-link" data-rl="open-settings">⚙ 去配置 AI 接口</button>'
      : '';
    const hasPreview = impPositions.length > 0 || impTrades.length > 0;
    return '<div class="air-pane">'
      + '<div class="rl-sec-hd"><label class="air-lbl" for="rl-imp-txt">粘贴券商持仓/交割单表格、CSV/TSV 或外部 AI JSON：</label>'
      + '<label class="btn rl-file-lbl" for="rl-imp-file-in">📄 上传 .csv / .txt</label>'
      + '<input type="file" id="rl-imp-file-in" accept=".csv,.txt,.tsv,.json" hidden /></div>'
      + '<textarea id="rl-imp-txt" class="rl-ta" rows="4" placeholder="支持同花顺 / 东财 / 通达信 / 华泰 / 中信等复制的表格、CSV 导出或外部 AI 生成的 JSON…">' + esc(impText) + '</textarea>'
      + renderImgZone('import', impImgDataUrl, impImgName)
      + '<div class="air-ops">'
      + '<button type="button" class="btn primary" data-rl="imp-parse"' + (impBusy ? ' disabled' : '') + '>⚡ 本地解析表格 / CSV / JSON</button>'
      + '<button type="button" class="btn" data-rl="imp-ai"' + (impBusy ? ' disabled' : '') + '>🤖 AI 识图解析</button>'
      + '</div>'
      + '<div class="' + msgCls + '">' + esc(impMsg) + aiTipBtn + '</div>'
      + (hasPreview ? (
        '<div class="rl-sec-hd"><span>持仓预览（' + impPositions.length + ' 条）</span></div>'
        + renderPosTable(impPositions, false)
        + '<div class="rl-sec-hd"><span>交割单预览（' + impTrades.length + ' 条）</span></div>'
        + renderTradeTable(impTrades, false)
        + '<label class="air-chk"><input type="checkbox" id="rl-sync-hold"' + (impSyncHoldings ? ' checked' : '') + ' /> 同步持仓至自选「持仓」分组</label>'
        + '<label class="air-chk"><input type="checkbox" id="rl-replace-pos"' + (impReplacePositions ? ' checked' : '') + ' /> 覆盖替换原有持仓快照（交割单始终幂等合并）</label>'
        + '<div class="air-ops">'
        + '<button type="button" class="btn primary" data-rl="imp-commit"' + (impBusy ? ' disabled' : '') + '>📥 写入只读真实账本</button>'
        + '</div>'
      ) : '')
      + '</div>';
  };

  const renderTabLedger = () => {
    const roBanner =
      '<div class="rl-ro-bar">'
      + '<b>🔒 只读真实账本（Read-Only）</b>：仅用于复盘与 K 线复刻参考，<b>不可用于纸面模拟交易</b>；'
      + '导入后自动联动 K 线实线 <code>B/S</code> 点、实盘成本线与每日复盘。'
      + '</div>';
    if (ledgerLoading && !ledger) {
      return '<div class="air-pane">' + roBanner + '<div class="air-empty">正在读取只读真实账本…</div></div>';
    }
    if (ledgerErr) {
      return '<div class="air-pane">' + roBanner
        + '<div class="air-warn">读取真实账本失败：' + esc(ledgerErr) + '</div>'
        + '<div class="air-ops"><button type="button" class="btn primary" data-rl="reload-ledger">↻ 重试</button></div>'
        + '</div>';
    }
    const pos = (ledger && Array.isArray(ledger.positions)) ? ledger.positions : [];
    const trades = (ledger && Array.isArray(ledger.trades)) ? ledger.trades : [];
    const promptTxt = (ledger && ledger.agent_import_prompt) || '';
    const updatedAt = (ledger && ledger.updated_at) || '尚未导入';
    return '<div class="air-pane">'
      + roBanner
      + '<div class="air-subbar">'
      + '<span class="air-hint">最近更新：' + esc(updatedAt) + ' · 持仓 ' + pos.length + ' 只 · 交割单 ' + trades.length + ' 笔（点击股票名直看 K 线 B/S 点）</span>'
      + '<button type="button" class="btn primary" data-rl="copy-agent-prompt">📋 复制提示词让外部 AI 识图导入</button>'
      + '</div>'
      + '<div class="rl-sec-hd"><span>已导入真实持仓（' + pos.length + '）</span>'
      + (pos.length ? '<button type="button" class="air-link" data-rl="clear-pos">清空持仓</button>' : '') + '</div>'
      + renderPosTable(pos, true)
      + '<div class="rl-sec-hd"><span>已导入真实交割单（' + trades.length + '）</span>'
      + (trades.length ? '<button type="button" class="air-link" data-rl="clear-trades">清空交割单</button>' : '') + '</div>'
      + renderTradeTable(trades, true)
      + (promptTxt ? ('<details class="air-fold"><summary>查看外部 AI（Workbuddy / Cursor / Claude）识图直写账本提示词</summary>'
        + '<pre class="air-pre">' + esc(promptTxt) + '</pre></details>') : '')
      + ((pos.length || trades.length) ? ('<div class="air-ops"><button type="button" class="btn danger" data-rl="clear-all">🗑 一键清空全部账本</button></div>') : '')
      + '</div>';
  };

  const ensureModal = () => {
    if (modal) return modal;
    const el = document.createElement('div');
    el.id = 'real-ledger-modal';
    el.className = 'air-mask';
    el.hidden = true;
    el.innerHTML =
      '<div class="air-dlg rl-dlg" role="dialog" aria-modal="true" aria-label="识股贴标签与只读真实账本">'
      + '<div class="air-hd">'
      + '<div class="air-hd-l"><span class="air-title">🏷 识股贴标签 &amp; 只读真实账本</span>'
      + '<span class="air-sub">文字/截图秒识股票一键入池 · 导入交割单点亮 K 线实线 B/S 点与实盘成本线</span></div>'
      + '<button type="button" class="air-x" data-rl="close" aria-label="关闭">✕</button>'
      + '</div>'
      + '<div class="air-tabs" role="tablist">'
      + '<button type="button" class="air-tab" data-rltab="tag" role="tab">🏷 识股贴标签入池</button>'
      + '<button type="button" class="air-tab" data-rltab="import" role="tab">📑 导入交割单 / 持仓（点亮 K 线 B/S 点）</button>'
      + '<button type="button" class="air-tab" data-rltab="ledger" role="tab">📒 真实账本（只读） &amp; 外部 AI 契约</button>'
      + '</div>'
      + '<div class="air-bd" id="rl-bd"></div>'
      + '</div>';
    document.body.append(el);

    el.addEventListener('input', (ev) => {
      const t = ev.target;
      if (!t) return;
      if (t.id === 'rl-tag-txt') tagText = t.value;
      if (t.id === 'rl-imp-txt') impText = t.value;
      if (t.id === 'rl-new-grp-in') tagNewGroupName = t.value;
    });

    el.addEventListener('keydown', (ev) => {
      const t = ev.target;
      if (!t || t.id !== 'rl-new-grp-in') return;
      if (ev.key === 'Enter') {
        ev.preventDefault();
        ev.stopPropagation();
        runCreateGroup();
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopPropagation();
        tagNewGroupOpen = false;
        tagNewGroupName = '';
        paintModal();
      }
    });

    el.addEventListener('change', (ev) => {
      const t = ev.target;
      if (!t) return;
      if (t.id === 'rl-tag-img-in' && t.files && t.files[0]) readImageFile(t.files[0], 'tag');
      if (t.id === 'rl-imp-img-in' && t.files && t.files[0]) readImageFile(t.files[0], 'import');
      if (t.id === 'rl-imp-file-in' && t.files && t.files[0]) readTextFile(t.files[0]);
      if (t.id === 'rl-sync-hold') impSyncHoldings = !!t.checked;
      if (t.id === 'rl-replace-pos') impReplacePositions = !!t.checked;
    });

    el.addEventListener('click', async (ev) => {
      if (ev.target === el) { closeModal(); return; }
      const btn = ev.target && ev.target.closest
        ? ev.target.closest('[data-rl], [data-rltab], [data-rl-code], [data-rl-grp], [data-rl-kline]')
        : null;
      if (!btn) return;
      if (btn.hasAttribute('data-rltab')) {
        activeTab = btn.getAttribute('data-rltab') || 'tag';
        if (activeTab === 'ledger') loadLedger();
        paintModal();
        return;
      }
      if (btn.hasAttribute('data-rl-kline')) {
        const code = btn.getAttribute('data-rl-kline') || '';
        const name = btn.getAttribute('data-rl-name') || '';
        closeModal();
        if (code) {
          document.dispatchEvent(new CustomEvent('panel:open-kline', { detail: { code, name } }));
        }
        return;
      }
      if (btn.hasAttribute('data-rl-code') && !btn.hasAttribute('data-rl')) {
        const code = btn.getAttribute('data-rl-code');
        if (tagSelected.has(code)) tagSelected.delete(code); else tagSelected.add(code);
        paintModal();
        return;
      }
      if (btn.hasAttribute('data-rl-grp')) {
        tagTarget = btn.getAttribute('data-rl-grp') || 'stock_holdings';
        paintModal();
        return;
      }
      const act = btn.getAttribute('data-rl');
      if (act === 'close') { closeModal(); return; }
      if (act === 'open-settings') {
        closeModal();
        if (typeof openSettings === 'function') openSettings();
        return;
      }
      if (act === 'clear-img') {
        if (btn.getAttribute('data-rl-kind') === 'import') { impImgDataUrl = ''; impImgName = ''; }
        else { tagImgDataUrl = ''; tagImgName = ''; }
        paintModal();
        return;
      }
      if (act === 'sel-all') { tagSelected = new Set(tagStocks.map((s) => s.code)); paintModal(); return; }
      if (act === 'sel-none') { tagSelected = new Set(); paintModal(); return; }
      if (act === 'new-group-open') {
        tagNewGroupOpen = !tagNewGroupOpen;
        tagNewGroupName = '';
        paintModal();
        if (tagNewGroupOpen && modal) {
          const inp = modal.querySelector('#rl-new-grp-in');
          if (inp) inp.focus();
        }
        return;
      }
      if (act === 'new-group-ok') { await runCreateGroup(); return; }
      if (act === 'new-group-cancel') { tagNewGroupOpen = false; tagNewGroupName = ''; paintModal(); return; }
      if (act === 'tag-parse') { await runTagParse(false); return; }
      if (act === 'tag-ai') { await runTagParse(true); return; }
      if (act === 'tag-commit') { await runBatchAdd(); return; }
      if (act === 'imp-parse') { await runImportParse(false); return; }
      if (act === 'imp-ai') { await runImportParse(true); return; }
      if (act === 'imp-commit') { await runImportCommit(); return; }
      if (act === 'reload-ledger') { await loadLedger(); return; }
      if (act === 'copy-agent-prompt') {
        const ok = await copyText(ledger && ledger.agent_import_prompt);
        if (typeof toast === 'function') toast(ok ? '✓ 已复制外部 AI 识图导入提示词，可直接粘贴给 Workbuddy / Cursor / Claude' : '✗ 复制失败');
        return;
      }
      if (act === 'del-pos') { await runDelete('position', { code: btn.getAttribute('data-rl-code') || '' }); return; }
      if (act === 'del-trade') { await runDelete('trade', { id: btn.getAttribute('data-rl-id') || '' }); return; }
      if (act === 'clear-pos') { await runDelete('all_positions'); return; }
      if (act === 'clear-trades') { await runDelete('all_trades'); return; }
      if (act === 'clear-all') { await runDelete('all'); return; }
    });

    modal = el;
    return modal;
  };

  const paintModal = () => {
    if (!modal) return;
    for (const t of modal.querySelectorAll('.air-tab')) {
      const on = t.getAttribute('data-rltab') === activeTab;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
    }
    const bd = modal.querySelector('#rl-bd');
    if (!bd) return;
    if (activeTab === 'import') bd.innerHTML = renderTabImport();
    else if (activeTab === 'ledger') bd.innerHTML = renderTabLedger();
    else bd.innerHTML = renderTabTag();
  };

  const openModal = (detail) => {
    ensureModal();
    if (typeof closeSettings === 'function') closeSettings();
    const wantTab = detail && detail.tab;
    if (wantTab === 'tag' || wantTab === 'import' || wantTab === 'ledger') activeTab = wantTab;
    modal.hidden = false;
    paintModal();
    loadGroups().then(() => { if (modal && !modal.hidden && activeTab === 'tag') paintModal(); });
    if (activeTab === 'ledger') loadLedger();
  };

  const closeModal = () => {
    if (modal) modal.hidden = true;
  };

  const onOpenEvent = (ev) => { openModal(ev && ev.detail); };
  const onWlUpdated = () => {
    if (modal && !modal.hidden) loadGroups().then(() => { if (modal && !modal.hidden && activeTab === 'tag') paintModal(); });
  };
  const onKeydown = (ev) => { if (ev.key === 'Escape' && modal && !modal.hidden) closeModal(); };
  const onPaste = (ev) => {
    if (!modal || modal.hidden) return;
    if (activeTab !== 'tag' && activeTab !== 'import') return;
    const items = ev.clipboardData && ev.clipboardData.items;
    if (!items) return;
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (it && it.type && it.type.indexOf('image/') === 0) {
        const f = it.getAsFile();
        if (f) {
          ev.preventDefault();
          readImageFile(f, activeTab);
          if (typeof toast === 'function') toast('✓ 已粘贴截图，可直接点「⚡ 本地识股 / OCR」（免 AI）或「🤖 AI 识图」');
          return;
        }
      }
    }
  };

  document.addEventListener('panel:open-real-ledger', onOpenEvent);
  document.addEventListener('panel:watchlist-updated', onWlUpdated);
  document.addEventListener('keydown', onKeydown);
  document.addEventListener('paste', onPaste);

  return {
    openModal,
    closeModal,
    destroy() {
      document.removeEventListener('panel:open-real-ledger', onOpenEvent);
      document.removeEventListener('panel:watchlist-updated', onWlUpdated);
      document.removeEventListener('keydown', onKeydown);
      document.removeEventListener('paste', onPaste);
      if (modal && modal.parentNode) modal.remove();
      modal = null;
    },
  };
}
