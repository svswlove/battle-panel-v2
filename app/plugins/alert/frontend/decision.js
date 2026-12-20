// 预警卡片 · 可折叠决策点分区、唤醒总开关横幅、流水与自选分组联动异动区（import 期零 DOM 副作用）。

import { ageText, btn, div, el, esc, fmtNum, normalizeStockCode, t8 } from './utils.js';

const SEV_CN = { alert: '告警', action: '行动' };
const QQ_STATUS_CN = { queued: '已入队', sent: '已发出', confirmed: '已确认', failed: '未送达' };

function dpEvalPill(ev) {
  const [cls, txt] = (ev && ev.state === 'RUNNING' && !ev.stale) ? ['run', '评估器 在跑']
    : (ev && ev.state === 'RUNNING') ? ['stale', '评估器 在跑·心跳陈旧']
      : (ev && ev.state === 'EXITED') ? ['exit', '评估器 已退出'] : ['unknown', '评估器 状态未知'];
  const p = el('span', 'al-dp-pill ' + cls); p.append(el('span', 'dot'), document.createTextNode(txt));
  return p;
}

function mkFoldBtn(open, onClick) {
  const b = el('button', 'al-fold-btn', open ? '收起 ▴' : '展开 ▾', { type: 'button', 'aria-expanded': String(open) });
  b.addEventListener('click', onClick); return b;
}

export function filterTodoByGroups(todo, selectedGroupIds) {
  const td = todo || {};
  if (td.sim_sealed) return { sealed: true, selectedIds: [], alerts: [], todos: [] };
  const groups = Array.isArray(td.groups) ? td.groups : [];
  const validGids = groups.length ? new Set(groups.map((g) => String((g && g.id) || '').trim()).filter(Boolean)) : null;
  const rawSel = Array.isArray(selectedGroupIds) ? selectedGroupIds : (Array.isArray(td.selected_group_ids) ? td.selected_group_ids : []);
  const selectedIds = [...new Set(rawSel.map((x) => String(x || '').trim()).filter((x) => x && (!validGids || validGids.has(x))))];
  if (!selectedIds.length) return { sealed: false, selectedIds: [], alerts: [], todos: [] };

  const selSet = new Set(selectedIds);
  const gnameMap = Object.fromEntries(groups.map((g) => [String(g.id), String(g.name || g.id)]));
  const itemCodeMap = new Map();
  if (Array.isArray(td.watchlist_items)) {
    td.watchlist_items.forEach((it) => {
      if (!it || String(it.kind || 'stock') !== 'stock') return;
      const code = normalizeStockCode(it.code);
      if (!code) return;
      const rawList = Array.isArray(it.groups) ? it.groups.map((x) => String(x || '').trim()).filter(Boolean) : [];
      const single = String(it.group || '').trim();
      if (single && !rawList.includes(single)) rawList.push(single);
      const gs = rawList.length ? rawList : ['stock_default'];
      const hitIds = gs.filter((g) => selSet.has(g));
      if (hitIds.length) itemCodeMap.set(code, hitIds);
    });
  }

  const matchItem = (entry) => {
    if (!entry || typeof entry !== 'object') return null;
    const code = normalizeStockCode(entry.code || entry.ts_code || '');
    if (Array.isArray(entry.matched_group_ids)) {
      const hit = entry.matched_group_ids.filter((g) => selSet.has(String(g)));
      if (!hit.length) return null;
      return { ...entry, code, matched_groups: hit.map((g) => gnameMap[g] || g) };
    }
    if (itemCodeMap.size > 0) {
      const hit = code ? itemCodeMap.get(code) : null;
      if (!hit || !hit.length) return null;
      return { ...entry, code, matched_groups: hit.map((g) => gnameMap[g] || g) };
    }
    if (!code) return null;
    return { ...entry, code };
  };

  const alerts = (Array.isArray(td.alerts) ? td.alerts : []).map(matchItem).filter(Boolean);
  const todos = (Array.isArray(td.todos) ? td.todos : [])
    .filter((t) => t && String(t.status || 'OPEN') === 'OPEN')
    .map(matchItem)
    .filter(Boolean);
  return { sealed: false, selectedIds, alerts, todos };
}

export function renderWakeBanner(dp) {
  if (!dp || dp.ok === false) return null;
  const sw = dp.switch || {};
  if (sw.enabled && sw.ok !== false) return null;
  const sane = sw.ok !== false, banner = div('al-dpw' + (sane ? '' : ' warn'));
  banner.append(
    el('b', '', sane ? '唤醒总开关已关闭 —— 现在不会叫醒夏天' : '唤醒总开关状态异常，按「开」处理'),
    div('al-dpw-desc', sane
      ? `评估照常跑、命中照常落 wake_events.jsonl、面板命中照常显示；只停了「新建会话叫醒」这一步，alert 的 QQ 推送不受影响。关闭于 ${sw.updated_at || '—'}，操作者 ${sw.by || '—'}。`
      : `开关文件读不出或字段非法（${sw.reason || '—'}），程序按「开」执行：误唤醒比漏唤醒安全，但你不能以为已经关了。`),
    btn(sane ? '恢复叫醒' : '重置为开', 'pri', 'wake-switch', { en: '1' }),
  );
  return banner;
}

export function renderDp({ st, onToggleFold }) {
  const open = !st.folds || st.folds.dp !== false, box = div('al-dp al-fold card pv-card' + (open ? ' is-open' : '')), dp = st.dp || {};
  if (st.dpErr || dp.ok === false) {
    const hd = div('al-fold-hd'), left = div('al-fold-title'); left.append(el('span', 'al-dp-ttl', '决策点与唤醒总开关')); hd.append(left);
    box.append(hd, div('al-msg err', '决策点读取失败：' + (st.dpErr || (dp && (dp.detail || dp.error)) || '接口异常'))); return box;
  }
  const ev = dp.evaluator || {}, plan = dp.plan || {}, hits = dp.hits || {}, tl = hits.timeline || [];
  const hd = div('al-fold-hd'), left = div('al-fold-title'), right = div('al-fold-right');
  left.append(el('span', 'al-dp-ttl', '决策点与唤醒总开关'), el('span', 'al-fold-meta', '数据日 ' + (dp.date || '—') + (dp.is_today === false ? '（非今日）' : '')),
    dpEvalPill(ev), el('span', 'al-fold-meta', ev.last_heartbeat ? `最后心跳 ${t8(ev.last_heartbeat)}（${ageText(ev.heartbeat_age_s)}）` : '无心跳记录'));
  right.append(el('span', 'al-fold-pill' + ((hits.count || 0) > 0 ? ' is-hit' : ''), `计划 ${plan.present ? (plan.count || 0) : '—'} · 命中 ${hits.count || 0}`),
    mkFoldBtn(open, () => { if (typeof onToggleFold === 'function') onToggleFold('dp'); }));
  hd.append(left, right); box.append(hd);
  if (!open) return box;

  const body = div('al-fold-body'), swBanner = renderWakeBanner(dp);
  if (swBanner) body.append(swBanner);
  else { const onRow = div('al-dp-on'); onRow.append(el('span', '', '唤醒总开关：开（触发时会新建会话叫醒夏天）'), btn('关闭唤醒', 'al-btn-xs', 'wake-switch', { en: '0' })); body.append(onRow); }

  const kp = div('al-dp-kpis');
  const addNum = (name, val, zero) => { const b = div('al-dp-kpi'); b.innerHTML = `<b${zero ? ' class="zero"' : ''}>${esc(val)}</b><span>${esc(name)}</span>`; kp.append(b); };
  const addText = (name, val) => { const b = div('al-dp-kpi'); b.append(el('span', 'k', name), el('span', 'v', val == null || val === '' ? '—' : String(val))); kp.append(b); };
  addNum('今日命中', hits.count || 0, !hits.count); addNum('计划条目', plan.present ? (plan.count || 0) : '—', !plan.present);
  addText('首触发', tl.length ? t8(tl[0].ts) : '—'); addText('末触发', tl.length ? t8(tl[tl.length - 1].ts) : '—');
  body.append(kp);

  if (!plan.present) {
    const msgMap = { not_generated: '今日计划未生成：盘前 build_wake_plan.py 今天还没落盘（或今天不是交易日）。', trade_date_mismatch: `计划文件日期不符：文件里 meta.trade_date = ${plan.trade_date || '—'}，与今天不符，按口径拒收。`, unreadable: '计划文件无法解析：JSON 解析失败（写到一半/被改坏），不拿它充数。' };
    body.append(div('al-empty', (msgMap[plan.reason] || msgMap.unreadable) + (plan.latest_plan_date ? `最近一份可用计划：${plan.latest_plan_date}（仅提示，不是今天的数据）。` : '回溯 10 天也没有可用计划。')));
  } else {
    (plan.items || []).forEach((it) => {
      const det = el('details', 'al-dpi', null, st.dpOpen && st.dpOpen[it.dp_id] ? { open: true } : null), sum = el('summary', 'al-dpr'), dBody = div('al-dpd'), rb = it.runbook || {};
      det.addEventListener('toggle', () => { if (st.dpOpen) st.dpOpen[it.dp_id] = det.open; });
      sum.append(div('i', it.dp_id || '—'), div('t', it.theme || '—'), div('sev ' + (SEV_CN[it.severity] ? it.severity : 'other'), SEV_CN[it.severity] || it.severity || '—'),
        div('w', it.window || '—'), div('c', '确认 ' + (it.confirm_points == null ? '—' : it.confirm_points) + ' 点'),
        div('cd', it.condition_text || '（无条件摘要）'), div('h' + (it.hits ? ' on' : ''), it.hits ? `命中 ${it.hits} 次 · ${t8(it.last_hit_ts)}` : '命中 0 次'));
      [['为什么', rb.why], ['待判断', (rb.questions || []).join('；')], ['要查', (rb.data_to_check || []).join('、')], ['选项', (rb.options || []).join(' / ')],
        ['滞回复位', it.hysteresis_text], ['跨线', it.require_cross_down ? '首点须由上方下穿阈值才计数（防开盘已在下方时假触发）' : ''], ['最后触发值', it.last_trigger_text],
      ].forEach(([k, v]) => { if (v) dBody.append(div('', `${k}：${v}`)); });
      dBody.append(div('raw', '条件原文（计划原样，未做任何判定）：' + JSON.stringify(it.condition || {}) + (it.hysteresis_exit ? ' · 复位：' + JSON.stringify(it.hysteresis_exit) : '')));
      det.append(sum, dBody); body.append(det);
    });
  }

  if (tl.length) {
    const fl = div('al-flow');
    tl.forEach((r) => { const row = div('al-fr'); row.append(div('t', t8(r.ts)), div('s', `${r.dp_id || ''}　${r.theme || ''}`), div('d', r.trigger_text || '（无 trigger_values）')); fl.append(row); });
    body.append(fl);
  } else if (plan.present) body.append(div('al-empty', '今日无命中：评估器在窗口内跑满 60s 一轮也没触发条件，这是正常态（不是数据缺失）。'));

  const un = hits.unplanned || [], src = (dp.caliber && dp.caliber.sources) || {};
  if (un.length) body.append(div('al-dp-note', '另有命中的 dp 不在今日计划里：' + un.map((u) => `${u.dp_id} × ${u.count}（最后 ${t8(u.last_ts)}）`).join('、') + '。计划白天重渲或长期预警额外跑过，原样列出不改口径。'));
  body.append(div('al-dp-note', '只读：命中次数/触发值全部取 wake_events.jsonl 原值，面板不重算条件；计划条目原样展示，不标已满足/未满足。数据源：' + [src.plan, src.events, src.status, src.switch].filter(Boolean).join(' / ')));
  box.append(body);
  return box;
}

function makeFoldSection(key, title, pillText, open, onToggleFold, buildBodyFn, extraCls = '') {
  const sec = div(`al-fold card pv-card${extraCls ? ' ' + extraCls : ''}${open ? ' is-open' : ''}`), hd = div('al-fold-hd'), left = div('al-fold-title');
  left.append(el('span', 'al-dp-ttl', title));
  if (pillText) left.append(el('span', 'al-fold-pill', pillText));
  hd.append(left, mkFoldBtn(open, () => { if (typeof onToggleFold === 'function') onToggleFold(key); }));
  sec.append(hd);
  if (open) { const body = div('al-fold-body'); buildBodyFn(body); sec.append(body); }
  return sec;
}

function renderTodoEntryRow(entry, isAlert, flashCode) {
  const code = normalizeStockCode(entry.code || entry.ts_code || '');
  const isFlash = Boolean(flashCode && code && flashCode === code);
  const row = div('al-td' + (isAlert && entry.level === 'danger' ? ' danger' : '') + (isFlash ? ' is-locate-flash' : ''), null, code ? { data: { code } } : null);
  if (Array.isArray(entry.matched_groups) && entry.matched_groups.length) {
    row.append(el('span', 'al-td-grp', entry.matched_groups.join('·')));
  }
  if (code) {
    const stkBtn = el('button', 'al-td-stk', entry.name || code, {
      type: 'button', title: `点击打开 ${entry.name || code} (${code}) K线`,
      data: { openKline: code, openName: entry.name || code },
    });
    row.append(stkBtn);
  }
  const msg = isAlert ? (entry.message || '') : (entry.text || '');
  const tsTail = entry.ts ? `（${String(entry.ts).slice(11, 16)}）` : '';
  row.append(el('span', 'al-td-txt', `${msg}${tsTail}`));
  return row;
}

export function renderRecordsArea(data, { st, replay = false, onToggleFold }) {
  const d = data || {}, frag = document.createDocumentFragment(), folds = st.folds || {}, flow = d.flow || [];
  frag.append(renderDp({ st, onToggleFold }));
  frag.append(makeFoldSection('flow', '今日状态流水', `${flow.length} 条`, folds.flow !== false, onToggleFold, (body) => {
    const fl = div('al-flow');
    if (!flow.length) { fl.append(div('al-empty', '今日还没有状态跃迁。监控中的条件进入窗口后会在这里留痕。')); body.append(fl); return; }
    const cn = Object.fromEntries(((d.enums && d.enums.states) || []).map((x) => [x.code, x.name]));
    flow.slice(0, 30).forEach((r) => {
      const row = div('al-fr'), dsc = (r.trigger_values || []).map((t) => `${t.metric}=${fmtNum(t.value, 3)}`), dv = r.delivery || {};
      if (dv.qq) dsc.push('QQ·' + (QQ_STATUS_CN[dv.qq.status] || (dv.qq.msg_id ? '已确认' : (dv.qq.ok ? '未确认' : '未送达'))) + (dv.qq.msg_id ? ' ' + dv.qq.msg_id : ''));
      if (dv.wake) dsc.push('唤醒' + (dv.wake.ok ? '✓' : '✗'));
      row.append(div('t', String(r.ts || '').slice(11)), div('s', `${r.theme || r.dp_id || ''}　${cn[r.from] || r.from || '—'} → ${cn[r.to] || r.to || '—'}${r.reason ? '　' + r.reason : ''}`), div('d', dsc.join(' · ')));
      fl.append(row);
    });
    body.append(fl);
  }));

  const todo = d.todo || {}, groups = Array.isArray(todo.groups) ? todo.groups : [];
  const activeSel = Array.isArray(st.todoGroupIds) ? st.todoGroupIds : (Array.isArray(todo.selected_group_ids) ? todo.selected_group_ids : []);
  const filtered = (replay || todo.sim_sealed)
    ? { sealed: true, selectedIds: [], alerts: [], todos: [] }
    : filterTodoByGroups(todo, activeSel);
  const hitTotal = filtered.alerts.length + filtered.todos.length;
  const todoPill = filtered.sealed
    ? '回放已隔离'
    : (filtered.selectedIds.length ? `已选 ${filtered.selectedIds.length} 组 · ${hitTotal} 条` : '未选分组 · 零噪音');

  frag.append(makeFoldSection('todo', '今日异动（自选分组联动 · 只读）', todoPill, folds.todo !== false, onToggleFold, (body) => {
    if (filtered.sealed) {
      body.append(div('al-empty', '⏳ 回放态已隔离实盘异动（sim_sealed），不展示实盘自选异动。', { data: { todoSealed: '1' } }));
      return;
    }
    const bar = div('al-todo-groups');
    bar.append(el('span', 'al-tg-lbl', '启用分组：'));
    if (!groups.length) {
      bar.append(el('span', 'al-tg-hint', '暂无自选分组（可在「自选」页创建分组并添加标的）'));
    } else {
      const selSet = new Set(filtered.selectedIds);
      groups.forEach((g) => {
        const gid = String(g.id || ''), on = selSet.has(gid), cnt = typeof g.count === 'number' ? g.count : null;
        const chip = el('button', 'al-tg-chip' + (on ? ' is-on' : ''), null, {
          type: 'button', role: 'checkbox', 'aria-checked': String(on),
          data: { act: 'todo-group', gid },
          title: `${on ? '取消勾选' : '勾选启用'}「${g.name || gid}」异动提示`,
        });
        chip.append(
          el('span', 'al-tg-box', on ? '✓' : ''),
          el('span', 'al-tg-name', String(g.name || gid)),
        );
        if (cnt !== null) chip.append(el('span', 'al-tg-cnt', String(cnt)));
        bar.append(chip);
      });
      if (filtered.selectedIds.length > 0) {
        bar.append(el('button', 'al-tg-clr', '清空勾选', { type: 'button', data: { act: 'todo-group-clear' }, title: '取消全部分组勾选，恢复零噪音静默态' }));
      }
    }
    body.append(bar);

    const td = div('al-todo');
    if (!filtered.selectedIds.length) {
      td.append(div('al-empty', '默认不勾选全市场异动（零噪音）。请勾选上方自选分组，仅接收所选分组内的异动提醒。', { data: { todoEmpty: 'unselected' } }));
    } else if (!filtered.alerts.length && !filtered.todos.length) {
      td.append(div('al-empty', '所选分组今日暂无异动。', { data: { todoEmpty: 'no-hits' } }));
    } else {
      filtered.alerts.slice(0, 15).forEach((a) => td.append(renderTodoEntryRow(a, true, st.flashTodoCode)));
      filtered.todos.slice(0, 15).forEach((t) => td.append(renderTodoEntryRow(t, false, st.flashTodoCode)));
    }
    body.append(td);
  }, 'al-todo-fold'));

  const nh = d.notify || {};
  frag.append(div('al-note', `存储：${(d.paths && d.paths.store) || '—'}\nQQ 通道：${nh.configured ? '已配置' : '未配置'}${nh.last_ok_ts ? '，最近成功 ' + nh.last_ok_ts : ''}${nh.consecutive_fails ? '，连续失败 ' + nh.consecutive_fails : ''}\n`
    + '徽标：亮 = 防线还在盯着；划掉 = 已触发/已失效；带 ✓ = 收盘确认「回踩不破」；点线边 = 自选池静默派生（只落盘不推送）。'
    + '按住个股卡片空白区 0.3s 可拖动调序；系统卡独立置顶通栏，个股超过 2 条防线自动折叠。声音开关需手动点击一次以解锁浏览器音频。'));
  return frag;
}

export function buildReviewDraftWriteBody(d) {
  const body = { action: 'add', code: d.code || '', name: d.name || d.code || '', type: d.type, value: d.value != null ? d.value : d.threshold, ttl_days: d.ttl_days || 2, note: d.note || '', origin: 'review', source: 'session' };
  ['line', 'target', 'dynamic'].forEach((k) => { if (d[k] != null) body[k] = d[k]; });
  return body;
}

const draftId = (d) => d.draft_id || `${d.code}|${d.type}`;

export function renderReviewDraftsStrip(container, st, replay) {
  container.textContent = '';
  const list = ((st.data && st.data.review_drafts) || []).filter((d) => d && !st.dismissedDrafts[draftId(d)]);
  if ((container.hidden = replay || !list.length)) return;
  const hd = div('al-rv-hd');
  hd.append(div('al-rv-ttl', `📋 复盘盯盘草案（${list.length}）`), el('button', 'al-rv-btn', st.folds.rvdrafts ? '收起' : '展开', { type: 'button', data: { act: 'rv-draft-fold' } }));
  container.append(hd);
  if (!st.folds.rvdrafts) return;
  const ul = div('al-rv-list');
  list.forEach((d) => {
    const did = draftId(d), row = div('al-rv-row'), info = div('al-rv-info'), main = div('al-rv-main'), ops = div('al-rv-ops');
    const cStr = String(d.code || '').trim(), nmStr = String(d.name || cStr || '');
    const playable = Boolean(cStr && (/^\d{6}\.(SH|SZ|BJ)$/i.test(cStr) || /^\d{6}$/.test(cStr)));
    if (playable) Object.assign(row.dataset, { ctx: 'stock', code: cStr, name: nmStr });
    const titleB = el('b', '', (d.name || d.code || '大盘') + (d.code ? ` (${d.code})` : ''));
    if (playable) { Object.assign(titleB.dataset, { openKline: cStr, openName: nmStr }); titleB.style.cursor = 'pointer'; }
    main.append(titleB, el('span', 'al-rv-rule', `${d.type_cn || d.type}${d.value != null ? ' ' + d.value : ''} · TTL ${d.ttl_days || 2}天`));
    info.append(main); if (d.note) info.append(div('al-rv-note', d.note));
    ops.append(el('button', 'al-rv-btn pri', '一键设预警', { type: 'button', data: { act: 'rv-draft-add', did } }), el('button', 'al-rv-btn', '忽略', { type: 'button', data: { act: 'rv-draft-ignore', did } }));
    row.append(info, ops); ul.append(row);
  });
  container.append(ul);
}

export async function handleReviewDraftAction(act, actEl, { st, container, replay, runAction, post }) {
  if (act === 'rv-draft-fold') { st.folds.rvdrafts = !st.folds.rvdrafts; renderReviewDraftsStrip(container, st, replay); return true; }
  if (act === 'rv-draft-ignore') { if (actEl.dataset.did) st.dismissedDrafts[actEl.dataset.did] = true; renderReviewDraftsStrip(container, st, replay); return true; }
  if (act === 'rv-draft-add') {
    const d = ((st.data && st.data.review_drafts) || []).find((x) => draftId(x) === (actEl.dataset.did || ''));
    if (!d) return true;
    await runAction('加入复盘预警失败', async () => {
      const r = await post(buildReviewDraftWriteBody(d));
      if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
      try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: '✓ 已加入复盘预警：' + (d.name || d.code) })); } catch (e) { /* ignore */ }
      return `已加入复盘预警：${d.name || d.code}（${d.type_cn || d.type}）`;
    });
    return true;
  }
  return false;
}
