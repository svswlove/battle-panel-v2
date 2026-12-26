// 面板 v2 壳 · 全局「识股贴标签 & 只读真实账本」3-Tab 弹窗（纯 ESM，零裸色）
import { esc, errText } from './shared/format.js';
import { copyText } from './shared/dom.js';

const MAX_IMG_BYTES = 6 * 1024 * 1024, TIMEOUT_PARSE_MS = 15000, TIMEOUT_OCR_MS = 35000;
const FALLBACK_EXTRACT_PROMPT = '请识别我发送的券商持仓/交割单或自选截图，仅输出严格 JSON 代码块：\n```json\n{"stocks":[{"code":"603175.SH","name":"超颖电子"}],"positions":[{"code":"603175.SH","name":"超颖电子","qty":1000,"cost_price":42.5}],"trades":[{"date":"20261214","time":"09:35","code":"603175.SH","name":"超颖电子","side":"BUY","price":42.5,"qty":1000,"amount":42500.0}]}\n```\n剔除国债逆回购(888880/204*/1318*)与非成交行；生成后粘贴回面板上方文本框点击本地解析即可。';
const isMmddGroup = (g) => !!(g && /^\d{4}$/.test(String(g.name || '').trim()));
const fmtPrice = (v) => (Number.isFinite(Number(v)) ? Number(v).toFixed(2) : '—');
const fmtQty = (v) => (Number.isFinite(Number(v)) ? String(Math.round(Number(v))) : '—');
const fmtDate = (raw) => { const s = String(raw || '').replace(/\D/g, ''); return s.length === 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : String(raw || '—'); };
function fallbackSelectionMmdd() {
  const d = new Date();
  if (d.getDay() === 0) d.setDate(d.getDate() - 2);
  else if (d.getDay() === 6) d.setDate(d.getDate() - 1);
  else if (d.getHours() < 9) d.setDate(d.getDate() - (d.getDay() === 1 ? 3 : 1));
  return String(d.getMonth() + 1).padStart(2, '0') + String(d.getDate()).padStart(2, '0');
}
async function reqJson(method, url, body, timeoutMs = TIMEOUT_PARSE_MS) {
  const ctrl = new AbortController(), timer = timeoutMs > 0 ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
  const opts = method === 'POST'
    ? { method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}), signal: ctrl.signal }
    : { headers: { Accept: 'application/json' }, signal: ctrl.signal };
  try {
    const res = await fetch(url, opts), txt = await res.text();
    let data = null; try { data = txt ? JSON.parse(txt) : null; } catch (_) {}
    if (!data || typeof data !== 'object') throw new Error(res.status === 503 ? '作战面板内核正在唤醒，请稍候重试' : `HTTP ${res.status} 非 JSON 响应`);
    if (!res.ok || data.ok === false) { const err = new Error(data.detail || data.error || `HTTP ${res.status}`); err.status = res.status; err.payload = data; throw err; }
    return data;
  } catch (e) { if (e?.name === 'AbortError') throw new Error(`请求超时（>${Math.round(timeoutMs / 1000)}s），请稍后重试`); throw e; }
  finally { if (timer) clearTimeout(timer); }
}

export function initShellLedger({ openSettings, closeSettings, toast }) {
  let modal = null, activeTab = 'tag';
  const tag = { text: '', imgUrl: '', imgName: '', stocks: [], selected: new Set(), groups: [], todayMmdd: '', target: 'stock_holdings', newGrpOpen: false, newGrpName: '', busy: false, msg: '', msgKind: '' };
  const imp = { text: '', imgUrl: '', imgName: '', positions: [], trades: [], syncHoldings: true, replacePositions: false, busy: false, msg: '', msgKind: '' };
  const ldg = { data: null, loading: false, err: '' };
  const say = (m) => toast?.(m), emit = (name, detail) => { try { document.dispatchEvent(new CustomEvent(name, { detail })); } catch (_) {} };
  const setMsg = (st, msg, kind = '') => { st.msg = msg; st.msgKind = kind; paintModal(); };
  const parseReq = (st, mode) => reqJson('POST', '/api/real_ledger/parse', { text: st.text, image_data_url: st.imgUrl, mode }, st.imgUrl ? TIMEOUT_OCR_MS : TIMEOUT_PARSE_MS);
  async function copyExternalExtractPrompt() {
    let txt = ldg.data?.agent_import_prompt || '';
    if (!txt) {
      try { const d = await reqJson('GET', '/api/real_ledger', null, TIMEOUT_PARSE_MS); ldg.data = d; txt = d?.agent_import_prompt || ''; } catch {}
    }
    say((await copyText(txt || FALLBACK_EXTRACT_PROMPT)) ? '✓ 已复制外部 AI 识图提示词（生成 JSON 后直接粘贴回上方文本框解析）' : '✗ 复制失败');
  }

  async function runBusy(st, pendingMsg, errPrefix, fn) {
    if (st.busy) return;
    st.busy = true;
    if (pendingMsg !== null) { st.msg = pendingMsg; st.msgKind = ''; paintModal(); }
    try { await fn(); } catch (e) { st.msg = `✗ ${errPrefix}${errText(e)}`; st.msgKind = 'err'; } finally { st.busy = false; paintModal(); }
  }
  function readImageFile(file, targetTab) {
    if (!file) return;
    if (file.size > MAX_IMG_BYTES) return say('✗ 图片超过 6MB 上限，请裁切或压缩后再粘贴');
    const r = new FileReader();
    r.onload = () => { const st = targetTab === 'import' ? imp : tag; st.imgUrl = String(r.result || ''); st.imgName = file.name || '剪贴板截图.png'; paintModal(); };
    r.readAsDataURL(file);
  }
  function readTextFile(file) {
    if (!file) return;
    const r = new FileReader();
    r.onload = () => { imp.text = String(r.result || ''); setMsg(imp, `已载入文件：${file.name}（${imp.text.length} 字），点击「⚡ 本地解析」即可预览`); };
    r.readAsText(file, 'utf-8');
  }
  async function loadLedger() {
    ldg.loading = true; ldg.err = '';
    if (modal && !modal.hidden && activeTab === 'ledger') paintModal();
    try { ldg.data = await reqJson('GET', '/api/real_ledger', null, TIMEOUT_PARSE_MS); } catch (e) { ldg.err = errText(e); }
    finally { ldg.loading = false; if (modal && !modal.hidden && activeTab === 'ledger') paintModal(); }
  }
  async function loadGroups() {
    try { const res = await reqJson('POST', '/api/real_ledger/parse', { text: '', mode: 'stocks' }, TIMEOUT_PARSE_MS); if (Array.isArray(res.groups)) tag.groups = res.groups; if (res.today_mmdd) tag.todayMmdd = String(res.today_mmdd); } catch (_) {}
  }
  async function runCreateGroup() {
    const nm = String(tag.newGrpName || '').trim();
    if (!nm) return setMsg(tag, '请输入新分组名称', 'err');
    await runBusy(tag, null, '建组失败：', async () => {
      const res = await reqJson('POST', '/api/p/watchlist/group/add', { name: nm, kind: 'stock' }, TIMEOUT_PARSE_MS), grp = res?.group;
      if (grp?.id) {
        if (!tag.groups.some((g) => g?.id === grp.id)) tag.groups = tag.groups.concat([grp]);
        tag.target = grp.id; tag.newGrpOpen = false; tag.newGrpName = '';
        tag.msg = res.action === 'exists' ? `分组「${nm}」已存在，已自动选中` : `✓ 已新建分组「${nm}」并选中`; tag.msgKind = 'ok'; say(tag.msg); emit('panel:watchlist-updated', res);
      }
    });
  }
  async function runTagParse() {
    if (!tag.imgUrl && !tag.text.trim()) return setMsg(tag, '请先粘贴股票截图（Ctrl+V）或包含股票名称/代码的文字', 'err');
    const pending = tag.imgUrl ? '📷 正在本地离线 OCR 识图提取股票…（首次约 2~3 秒，免 AI）' : '⚡ 正在本地极速识别股票标签…';
    await runBusy(tag, pending, '', async () => {
      const res = await parseReq(tag, 'stocks'), list = Array.isArray(res.stocks) ? res.stocks : [];
      if (Array.isArray(res.groups) && res.groups.length) tag.groups = res.groups;
      if (res.today_mmdd) tag.todayMmdd = String(res.today_mmdd);
      tag.stocks = list; tag.selected = new Set(list.map((s) => s.code));
      tag.msg = list.length ? `✓ 已识别 ${list.length} 只标的${res.ocr_used ? '（本地 OCR 离线提取）' : ''}，可点击胶囊增删后一键加入分组` : `未识别到有效 A 股 / ETF 代码或名称${tag.imgUrl ? '，可点右侧按钮复制提示词给外部 AI 识图后粘贴 JSON' : '，请检查输入内容'}`;
      tag.msgKind = list.length ? 'ok' : 'err';
    });
  }
  async function runBatchAdd() {
    const items = tag.stocks.filter((s) => tag.selected.has(s.code));
    if (!items.length) return setMsg(tag, '请至少勾选 1 只股票标签', 'err');
    await runBusy(tag, '正在写入目标分组…', '写入失败：', async () => {
      const isMmdd = tag.target === '__mmdd__', res = await reqJson('POST', '/api/real_ledger/batch_watchlist', { items: items.map((s) => ({ code: s.code, name: s.name })), group: isMmdd ? '' : tag.target, auto_mmdd: isMmdd }, TIMEOUT_PARSE_MS);
      const gname = res.group_name || (isMmdd ? `选股 ${tag.todayMmdd || fallbackSelectionMmdd()}` : tag.target);
      const parts = [`新增 ${res.added || 0}`, ...(res.moved ? [`换组 ${res.moved}`] : []), ...(res.skipped ? [`已在组 ${res.skipped}`] : [])];
      tag.msg = `✓ 已加入「${gname}」（${parts.join('，')}）`; tag.msgKind = 'ok'; say(tag.msg); emit('panel:watchlist-updated', res);
    });
  }
  async function runImportParse() {
    if (!imp.imgUrl && !imp.text.trim()) return setMsg(imp, '请先粘贴券商持仓/交割单表格、CSV/TSV、截图或外部 AI JSON，或上传 .csv/.txt 文件', 'err');
    const pending = imp.imgUrl ? '📷 正在本地 OCR 解析截图…' : '⚡ 正在本地解析表格 / CSV / JSON…';
    await runBusy(imp, pending, '', async () => {
      const res = await parseReq(imp, 'ledger');
      imp.positions = Array.isArray(res.positions) ? res.positions : []; imp.trades = Array.isArray(res.trades) ? res.trades : [];
      if (!imp.positions.length && !imp.trades.length) { imp.msg = imp.imgUrl ? '本地 OCR 未识别出结构化交割单（复杂多列截图请点右侧按钮复制提示词给外部 AI 识图，再粘贴回上方 JSON 解析）' : '未解析出持仓或交割单记录（若是纯股票名单请切到「🏷 识股贴标签入池」标签）'; imp.msgKind = 'err'; }
      else { imp.msg = `✓ 已解析 ${imp.positions.length} 条持仓、${imp.trades.length} 条交割单，核对无误后点击「写入只读真实账本」`; imp.msgKind = 'ok'; }
    });
  }
  async function runImportCommit() {
    if (!imp.positions.length && !imp.trades.length) return setMsg(imp, '请先解析出持仓或交割单预览后再写入', 'err');
    await runBusy(imp, '正在写入只读真实账本…', '写入失败：', async () => {
      const res = await reqJson('POST', '/api/real_ledger/import', { positions: imp.positions, trades: imp.trades, sync_holdings: imp.syncHoldings, replace_positions: imp.replacePositions }, TIMEOUT_PARSE_MS);
      const cnt = res.counts || { positions: imp.positions.length, trades: imp.trades.length };
      imp.msg = `✓ 已写入只读真实账本（持仓 ${cnt.positions} · 交割单 ${cnt.trades}）`; imp.msgKind = 'ok';
      say(imp.msg); emit('panel:watchlist-updated', res); emit('panel:real-ledger-updated', res); loadLedger();
    });
  }
  async function runDelete(scope, extra) {
    const bulk = { all: '全部真实账本记录', all_positions: '全部真实持仓', all_trades: '全部真实交割单' };
    if (bulk[scope] && typeof window?.confirm === 'function' && !window.confirm(`确认清空${bulk[scope]}？此操作不可撤销。`)) return;
    try { await reqJson('POST', '/api/real_ledger/delete', { scope, ...extra }, TIMEOUT_PARSE_MS); say('✓ 已更新只读真实账本'); emit('panel:real-ledger-updated', { scope }); await loadLedger(); }
    catch (e) { say(`✗ 删除失败：${errText(e)}`); }
  }

  const renderMsg = (st) => `<div class="msg${st.msgKind === 'err' ? ' err' : (st.msgKind === 'ok' ? ' ok' : '')}">${esc(st.msg)}</div>`;
  const renderImgZone = (kind, st) => {
    const id = kind === 'import' ? 'rl-imp-img-in' : 'rl-tag-img-in';
    return st.imgUrl ? `<div class="rl-img-box has-img"><img class="rl-img-thumb" src="${esc(st.imgUrl)}" alt="截图预览" /><div class="rl-img-meta"><span class="rl-img-name">${esc(st.imgName || '已粘贴截图')}</span><button type="button" class="btn" data-rl="clear-img" data-rl-kind="${kind}">✕ 移除截图</button></div></div>` : `<div class="rl-img-box"><span class="rl-img-tip">支持直接按 <b>Ctrl+V</b> 粘贴券商/自选截图，或</span><label class="btn rl-file-lbl" for="${id}">🖼 上传截图</label><input type="file" id="${id}" accept="image/*" hidden /></div>`;
  };
  const nameCell = (r, del) => { const code = r.code || r.ts_code || '', name = r.name || code, c6 = esc(r.code6 || code); return del ? `<button type="button" class="rl-klink" data-rl-kline="${esc(code)}" data-rl-name="${esc(name)}">${esc(name)} <em>${c6}</em></button>` : `${esc(name)} <em class="rl-code-dim">${c6}</em>`; };
  const renderTable = (rows, empty, heads, del, rowFn) => (!rows?.length ? `<div class="air-empty">${empty}</div>` : `<div class="rl-tbl-wrap"><table class="rl-tbl"><thead><tr>${heads.map((h) => `<th>${h}</th>`).join('')}${del ? '<th>操作</th>' : ''}</tr></thead><tbody>${rows.map(rowFn).join('')}</tbody></table></div>`);
  const renderPosTable = (rows, del) => renderTable(rows, '暂无持仓记录', ['标的', '数量', '成本价'], del, (p) => `<tr><td>${nameCell(p, del)}</td><td class="rl-num">${esc(fmtQty(p.qty))}</td><td class="rl-num">${esc(fmtPrice(p.cost_price ?? p.cost))}</td>${del ? `<td><button type="button" class="air-link" data-rl="del-pos" data-rl-code="${esc(p.code || p.ts_code || '')}">删除</button></td>` : ''}</tr>`);
  const renderTradeTable = (rows, del) => renderTable(rows, '暂无交割单记录', ['日期', '方向', '标的', '价格', '数量'], del, (t) => {
    const isBuy = /^B(?:UY)?$/i.test(String(t.side || ''));
    return `<tr><td class="rl-num">${esc(fmtDate(t.date))}${t.time ? ' ' + esc(t.time) : ''}</td><td><span class="rl-side ${isBuy ? 'rl-side-b' : 'rl-side-s'}">${isBuy ? 'B 买' : 'S 卖'}</span></td><td>${nameCell(t, del)}</td><td class="rl-num">${esc(fmtPrice(t.price))}</td><td class="rl-num">${esc(fmtQty(t.qty))}</td>${del ? `<td><button type="button" class="air-link" data-rl="del-trade" data-rl-id="${esc(t.trade_id || t.id || '')}">删除</button></td>` : ''}</tr>`;
  });
  function renderTabTag() {
    const mmdd = tag.todayMmdd || fallbackSelectionMmdd(), dis = tag.busy ? ' disabled' : '';
    const customGroups = (tag.groups || []).filter((g) => g?.id && g.id !== 'stock_holdings' && g.id !== 'stock_default' && !isMmddGroup(g));
    const pills = tag.stocks.length ? `<div class="rl-sec-hd"><span>识别结果（已选 <b>${tag.selected.size}</b> / ${tag.stocks.length} 只）</span><div class="rl-mini-ops"><button type="button" class="air-link" data-rl="sel-all">全选</button><button type="button" class="air-link" data-rl="sel-none">清空</button></div></div><div class="rl-tags">${tag.stocks.map((s) => `<button type="button" class="rl-tag${tag.selected.has(s.code) ? ' is-on' : ''}" data-rl-code="${esc(s.code)}"><span class="rl-tag-n">${esc(s.name || s.code6)}</span><span class="rl-tag-c">${esc(s.code6 || s.code)}</span>${s.in_holdings ? '<span class="rl-tag-h">持仓</span>' : ''}</button>`).join('')}</div>` : '';
    const newGrp = tag.newGrpOpen ? `<div class="rl-new-grp-bar"><input id="rl-new-grp-in" class="rl-new-grp-in" type="text" maxlength="16" placeholder="输入新分组名…" value="${esc(tag.newGrpName)}" /><button type="button" class="btn primary rl-new-grp-btn" data-rl="new-group-ok"${dis}>创建</button><button type="button" class="btn rl-new-grp-btn" data-rl="new-group-cancel">取消</button></div>` : '';
    const grpBtn = (id, lbl) => `<button type="button" class="rl-grp${tag.target === id ? ' is-on' : ''}" data-rl-grp="${esc(id)}">${lbl}</button>`;
    const commit = tag.stocks.length ? `<div class="rl-sec-hd"><div class="rl-sec-title"><span>目标分组</span><button type="button" class="rl-grp-plus" data-rl="new-group-open" title="新建自选分组" aria-label="新建自选分组">＋</button></div></div>${newGrp}<div class="rl-groups">${grpBtn('stock_holdings', '📌 持仓')}${grpBtn('__mmdd__', `📅 选股 ${esc(mmdd)}`)}${grpBtn('stock_default', '⭐ 自选')}${customGroups.map((g) => grpBtn(g.id, esc(g.name || g.id))).join('')}</div><div class="air-ops"><button type="button" class="btn primary" data-rl="tag-commit"${tag.busy || !tag.selected.size ? ' disabled' : ''}>📥 一键加入所选分组（${tag.selected.size} 只）</button></div>` : '';
    return `<div class="air-pane"><label class="air-lbl" for="rl-tag-txt">粘贴大段文字或直接粘贴股票截图（支持免 AI 本地 OCR）：</label><textarea id="rl-tag-txt" class="rl-ta" rows="4" placeholder="例如：今日关注 603175 超颖电子、中际旭创、300502 新易盛，以及 512480 半导体ETF…">${esc(tag.text)}</textarea>${renderImgZone('tag', tag)}<div class="air-ops"><button type="button" class="btn primary" data-rl="tag-parse"${dis}>${tag.imgUrl ? '⚡ 本地识股 / OCR（免 AI）' : '⚡ 秒识股票标签'}</button><button type="button" class="btn" data-rl="copy-agent-prompt">📋 复制提示词给外部 AI 识图（生成 JSON 后直接粘贴回上方文本框解析）</button></div>${renderMsg(tag)}${pills}${commit}</div>`;
  }
  function renderTabImport() {
    const dis = imp.busy ? ' disabled' : '';
    const preview = (imp.positions.length || imp.trades.length) ? `<div class="rl-sec-hd"><span>持仓预览（${imp.positions.length} 条）</span></div>${renderPosTable(imp.positions, false)}<div class="rl-sec-hd"><span>交割单预览（${imp.trades.length} 条）</span></div>${renderTradeTable(imp.trades, false)}<label class="air-chk"><input type="checkbox" id="rl-sync-hold"${imp.syncHoldings ? ' checked' : ''} /> 同步持仓至自选「持仓」分组</label><label class="air-chk"><input type="checkbox" id="rl-replace-pos"${imp.replacePositions ? ' checked' : ''} /> 覆盖替换原有持仓快照（交割单始终幂等合并）</label><div class="air-ops"><button type="button" class="btn primary" data-rl="imp-commit"${dis}>📥 写入只读真实账本</button></div>` : '';
    return `<div class="air-pane"><div class="rl-sec-hd"><label class="air-lbl" for="rl-imp-txt">粘贴券商持仓/交割单表格、CSV/TSV 或外部 AI JSON：</label><label class="btn rl-file-lbl" for="rl-imp-file-in">📄 上传 .csv / .txt</label><input type="file" id="rl-imp-file-in" accept=".csv,.txt,.tsv,.json" hidden /></div><textarea id="rl-imp-txt" class="rl-ta" rows="4" placeholder="支持同花顺 / 东财 / 通达信 / 华泰 / 中信等复制的表格、CSV 导出或外部 AI 生成的 JSON…">${esc(imp.text)}</textarea>${renderImgZone('import', imp)}<div class="air-ops"><button type="button" class="btn primary" data-rl="imp-parse"${dis}>⚡ 本地解析表格 / CSV / JSON</button><button type="button" class="btn" data-rl="copy-agent-prompt">📋 复制提示词给外部 AI 识图（生成 JSON 后直接粘贴回上方文本框解析）</button></div>${renderMsg(imp)}${preview}</div>`;
  }
  function renderTabLedger() {
    const ro = '<div class="rl-ro-bar"><b>🔒 只读真实账本（Read-Only）</b>：仅用于复盘与 K 线复刻参考，<b>不可用于纸面模拟交易</b>；导入后自动联动 K 线实线 <code>B/S</code> 点、实盘成本线与每日复盘。</div>';
    if (ldg.loading && !ldg.data) return `<div class="air-pane">${ro}<div class="air-empty">正在读取只读真实账本…</div></div>`;
    if (ldg.err) return `<div class="air-pane">${ro}<div class="air-warn">读取真实账本失败：${esc(ldg.err)}</div><div class="air-ops"><button type="button" class="btn primary" data-rl="reload-ledger">↻ 重试</button></div></div>`;
    const pos = Array.isArray(ldg.data?.positions) ? ldg.data.positions : [], trades = Array.isArray(ldg.data?.trades) ? ldg.data.trades : [], promptTxt = ldg.data?.agent_import_prompt || '';
    return `<div class="air-pane">${ro}<div class="air-subbar"><span class="air-hint">最近更新：${esc(ldg.data?.updated_at || '尚未导入')} · 持仓 ${pos.length} 只 · 交割单 ${trades.length} 笔（点击股票名直看 K 线 B/S 点）</span><button type="button" class="btn primary" data-rl="copy-agent-prompt">📋 复制提示词让外部 AI 识图导入</button></div><div class="rl-sec-hd"><span>已导入真实持仓（${pos.length}）</span>${pos.length ? '<button type="button" class="air-link" data-rl="clear-pos">清空持仓</button>' : ''}</div>${renderPosTable(pos, true)}<div class="rl-sec-hd"><span>已导入真实交割单（${trades.length}）</span>${trades.length ? '<button type="button" class="air-link" data-rl="clear-trades">清空交割单</button>' : ''}</div>${renderTradeTable(trades, true)}${promptTxt ? `<details class="air-fold"><summary>查看外部 AI（Workbuddy / Cursor / Claude）识图直写账本提示词</summary><pre class="air-pre">${esc(promptTxt)}</pre></details>` : ''}${(pos.length || trades.length) ? '<div class="air-ops"><button type="button" class="btn danger" data-rl="clear-all">🗑 一键清空全部账本</button></div>' : ''}</div>`;
  }
  function ensureModal() {
    if (modal) return modal;
    const el = Object.assign(document.createElement('div'), { id: 'real-ledger-modal', className: 'air-mask', hidden: true });
    el.innerHTML = '<div class="air-dlg rl-dlg" role="dialog" aria-modal="true" aria-label="识股贴标签与只读真实账本"><div class="air-hd"><div class="air-hd-l"><span class="air-title">🏷 识股贴标签 &amp; 只读真实账本</span><span class="air-sub">文字/截图秒识股票一键入池 · 导入交割单点亮 K 线实线 B/S 点与实盘成本线</span></div><button type="button" class="air-x" data-rl="close" aria-label="关闭">✕</button></div><div class="air-tabs" role="tablist"><button type="button" class="air-tab" data-rltab="tag" role="tab">🏷 识股贴标签入池</button><button type="button" class="air-tab" data-rltab="import" role="tab">📑 导入交割单 / 持仓（点亮 K 线 B/S 点）</button><button type="button" class="air-tab" data-rltab="ledger" role="tab">📒 真实账本（只读） &amp; 外部 AI 契约</button></div><div class="air-bd" id="rl-bd"></div></div>';
    document.body.append(el);
    el.addEventListener('input', ({ target: t }) => { if (t?.id === 'rl-tag-txt') tag.text = t.value; else if (t?.id === 'rl-imp-txt') imp.text = t.value; else if (t?.id === 'rl-new-grp-in') tag.newGrpName = t.value; });
    el.addEventListener('keydown', (ev) => {
      if (ev.target?.id !== 'rl-new-grp-in') return;
      if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); runCreateGroup(); }
      else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); tag.newGrpOpen = false; tag.newGrpName = ''; paintModal(); }
    });
    el.addEventListener('change', ({ target: t }) => {
      if (t?.id === 'rl-tag-img-in' && t.files?.[0]) readImageFile(t.files[0], 'tag');
      else if (t?.id === 'rl-imp-img-in' && t.files?.[0]) readImageFile(t.files[0], 'import');
      else if (t?.id === 'rl-imp-file-in' && t.files?.[0]) readTextFile(t.files[0]);
      else if (t?.id === 'rl-sync-hold') imp.syncHoldings = !!t.checked;
      else if (t?.id === 'rl-replace-pos') imp.replacePositions = !!t.checked;
    });
    const actions = {
      close: () => closeModal(), 'open-settings': () => { closeModal(); openSettings?.(); },
      'clear-img': (b) => { const s = b.getAttribute('data-rl-kind') === 'import' ? imp : tag; s.imgUrl = ''; s.imgName = ''; paintModal(); },
      'sel-all': () => { tag.selected = new Set(tag.stocks.map((s) => s.code)); paintModal(); }, 'sel-none': () => { tag.selected = new Set(); paintModal(); },
      'new-group-open': () => { tag.newGrpOpen = !tag.newGrpOpen; tag.newGrpName = ''; paintModal(); if (tag.newGrpOpen) modal?.querySelector('#rl-new-grp-in')?.focus(); },
      'new-group-ok': runCreateGroup, 'new-group-cancel': () => { tag.newGrpOpen = false; tag.newGrpName = ''; paintModal(); },
      'tag-parse': () => runTagParse(), 'tag-commit': runBatchAdd,
      'imp-parse': () => runImportParse(), 'imp-commit': runImportCommit, 'reload-ledger': loadLedger,
      'copy-agent-prompt': copyExternalExtractPrompt,
      'del-pos': (b) => runDelete('position', { code: b.getAttribute('data-rl-code') || '' }), 'del-trade': (b) => runDelete('trade', { id: b.getAttribute('data-rl-id') || '' }),
      'clear-pos': () => runDelete('all_positions'), 'clear-trades': () => runDelete('all_trades'), 'clear-all': () => runDelete('all'),
    };
    el.addEventListener('click', async (ev) => {
      if (ev.target === el) return closeModal();
      const btn = ev.target?.closest?.('[data-rl], [data-rltab], [data-rl-code], [data-rl-grp], [data-rl-kline]');
      if (!btn) return;
      if (btn.hasAttribute('data-rltab')) { activeTab = btn.getAttribute('data-rltab') || 'tag'; if (activeTab === 'ledger') loadLedger(); return paintModal(); }
      if (btn.hasAttribute('data-rl-kline')) { const code = btn.getAttribute('data-rl-kline') || '', name = btn.getAttribute('data-rl-name') || ''; closeModal(); if (code) emit('panel:open-kline', { code, name }); return; }
      if (btn.hasAttribute('data-rl-code') && !btn.hasAttribute('data-rl')) { const c = btn.getAttribute('data-rl-code'); tag.selected.has(c) ? tag.selected.delete(c) : tag.selected.add(c); return paintModal(); }
      if (btn.hasAttribute('data-rl-grp')) { tag.target = btn.getAttribute('data-rl-grp') || 'stock_holdings'; return paintModal(); }
      await actions[btn.getAttribute('data-rl')]?.(btn);
    });
    return (modal = el);
  }
  function paintModal() {
    if (!modal) return;
    for (const t of modal.querySelectorAll('.air-tab')) { const on = t.getAttribute('data-rltab') === activeTab; t.classList.toggle('active', on); t.setAttribute('aria-selected', String(on)); }
    const bd = modal.querySelector('#rl-bd');
    if (bd) bd.innerHTML = activeTab === 'import' ? renderTabImport() : (activeTab === 'ledger' ? renderTabLedger() : renderTabTag());
  }
  function openModal(detail) {
    ensureModal(); closeSettings?.();
    if (detail && ['tag', 'import', 'ledger'].includes(detail.tab)) activeTab = detail.tab;
    modal.hidden = false; paintModal();
    loadGroups().then(() => { if (modal && !modal.hidden && activeTab === 'tag') paintModal(); });
    if (activeTab === 'ledger') loadLedger();
  }
  const closeModal = () => { if (modal) modal.hidden = true; };
  const onOpenEvent = (ev) => openModal(ev?.detail), onKeydown = (ev) => { if (ev.key === 'Escape' && modal && !modal.hidden) closeModal(); };
  const onWlUpdated = () => { if (modal && !modal.hidden) loadGroups().then(() => { if (modal && !modal.hidden && activeTab === 'tag') paintModal(); }); };
  function onPaste(ev) {
    if (!modal || modal.hidden || (activeTab !== 'tag' && activeTab !== 'import')) return;
    for (const it of (ev.clipboardData?.items || [])) if (it?.type?.startsWith('image/')) { const f = it.getAsFile(); if (f) { ev.preventDefault(); readImageFile(f, activeTab); say('✓ 已粘贴截图，可直接点「⚡ 本地识股 / OCR（免 AI）」或复制提示词给外部 AI 识图'); return; } }
  }
  document.addEventListener('panel:open-real-ledger', onOpenEvent);
  document.addEventListener('panel:watchlist-updated', onWlUpdated);
  document.addEventListener('keydown', onKeydown);
  document.addEventListener('paste', onPaste);
  return { openModal, closeModal, destroy() { [['panel:open-real-ledger', onOpenEvent], ['panel:watchlist-updated', onWlUpdated], ['keydown', onKeydown], ['paste', onPaste]].forEach(([e, fn]) => document.removeEventListener(e, fn)); modal?.remove?.(); modal = null; } };
}
