// 预警卡片 · 可折叠决策点分区、唤醒总开关横幅与流水/异动记录区（import 期零 DOM 副作用）。

import { ageText, btn, div, el, esc, fmtNum, t8 } from './utils.js';

const SEV_CN = { alert: '告警', action: '行动' };

function dpEvalPill(ev) {
  let cls = 'unknown';
  let txt = '评估器 状态未知';
  if (ev && ev.state === 'RUNNING' && !ev.stale) {
    cls = 'run';
    txt = '评估器 在跑';
  } else if (ev && ev.state === 'RUNNING') {
    cls = 'stale';
    txt = '评估器 在跑·心跳陈旧';
  } else if (ev && ev.state === 'EXITED') {
    cls = 'exit';
    txt = '评估器 已退出';
  }
  const p = el('span', 'al-dp-pill ' + cls);
  const dot = el('span', 'dot');
  p.append(dot, document.createTextNode(txt));
  return p;
}

export function renderWakeBanner(dp) {
  if (!dp || dp.ok === false) return null;
  const sw = dp.switch || {};
  if (sw.enabled && sw.ok !== false) return null;
  const sane = sw.ok !== false;
  const banner = div('al-dpw' + (sane ? '' : ' warn'));
  const strong = el('b', '', sane
    ? '唤醒总开关已关闭 —— 现在不会叫醒夏天'
    : '唤醒总开关状态异常，按「开」处理');
  const desc = div('al-dpw-desc', sane
    ? '评估照常跑、命中照常落 wake_events.jsonl、面板命中照常显示；只停了「新建会话叫醒」这一步，alert 的 QQ 推送不受影响。关闭于 '
      + (sw.updated_at || '—') + '，操作者 ' + (sw.by || '—') + '。'
    : '开关文件读不出或字段非法（' + (sw.reason || '—')
      + '），程序按「开」执行：误唤醒比漏唤醒安全，但你不能以为已经关了。');
  banner.append(strong, desc, btn(sane ? '恢复叫醒' : '重置为开', 'pri', 'wake-switch', { en: '1' }));
  return banner;
}

export function renderDp({ st, onToggleFold }) {
  const open = !st.folds || st.folds.dp !== false;
  const box = div('al-dp al-fold card pv-card' + (open ? ' is-open' : ''));
  const dp = st.dp || {};

  if (st.dpErr || dp.ok === false) {
    const hd = div('al-fold-hd');
    const left = div('al-fold-title');
    left.append(el('span', 'al-dp-ttl', '决策点与唤醒总开关'));
    hd.append(left);
    box.append(hd);
    box.append(div('al-msg err', '决策点读取失败：'
      + (st.dpErr || (dp && (dp.detail || dp.error)) || '接口异常')));
    return box;
  }

  const ev = dp.evaluator || {};
  const sw = dp.switch || {};
  const plan = dp.plan || {};
  const hits = dp.hits || {};
  const tl = hits.timeline || [];

  const hd = div('al-fold-hd');
  const left = div('al-fold-title');
  left.append(el('span', 'al-dp-ttl', '决策点与唤醒总开关'));
  left.append(el('span', 'al-fold-meta', '数据日 ' + (dp.date || '—') + (dp.is_today === false ? '（非今日）' : '')));
  left.append(dpEvalPill(ev));
  left.append(el('span', 'al-fold-meta', ev.last_heartbeat
    ? '最后心跳 ' + t8(ev.last_heartbeat) + '（' + ageText(ev.heartbeat_age_s) + '）'
    : '无心跳记录'));
  hd.append(left);

  const right = div('al-fold-right');
  right.append(el('span', 'al-fold-pill' + ((hits.count || 0) > 0 ? ' is-hit' : ''),
    '计划 ' + (plan.present ? (plan.count || 0) : '—') + ' · 命中 ' + (hits.count || 0)));
  const toggleBtn = document.createElement('button');
  toggleBtn.type = 'button';
  toggleBtn.className = 'al-fold-btn';
  toggleBtn.textContent = open ? '收起 ▴' : '展开 ▾';
  toggleBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  toggleBtn.addEventListener('click', () => {
    if (typeof onToggleFold === 'function') onToggleFold('dp');
  });
  right.append(toggleBtn);
  hd.append(right);
  box.append(hd);

  if (!open) return box;

  const body = div('al-fold-body');
  const swBanner = renderWakeBanner(dp);
  if (swBanner) {
    body.append(swBanner);
  } else {
    const onRow = div('al-dp-on');
    onRow.append(el('span', '', '唤醒总开关：开（触发时会新建会话叫醒夏天）'));
    onRow.append(btn('关闭唤醒', 'al-btn-xs', 'wake-switch', { en: '0' }));
    body.append(onRow);
  }

  const kp = div('al-dp-kpis');
  const addNum = (name, val, zero) => {
    const b = div('al-dp-kpi');
    b.innerHTML = '<b' + (zero ? ' class="zero"' : '') + '>' + esc(val) + '</b><span>' + esc(name) + '</span>';
    kp.append(b);
  };
  const addText = (name, val) => {
    const b = div('al-dp-kpi');
    b.append(el('span', 'k', name), el('span', 'v', val == null || val === '' ? '—' : String(val)));
    kp.append(b);
  };
  addNum('今日命中', hits.count || 0, !hits.count);
  addNum('计划条目', plan.present ? (plan.count || 0) : '—', !plan.present);
  addText('首触发', tl.length ? t8(tl[0].ts) : '—');
  addText('末触发', tl.length ? t8(tl[tl.length - 1].ts) : '—');
  body.append(kp);

  if (!plan.present) {
    const reason = {
      not_generated: '今日计划未生成',
      trade_date_mismatch: '计划文件日期不符',
      unreadable: '计划文件无法解析',
    }[plan.reason] || '今日计划不可用';
    let tail = '';
    if (plan.reason === 'not_generated') {
      tail = '：盘前 build_wake_plan.py 今天还没落盘（或今天不是交易日）。';
    } else if (plan.reason === 'trade_date_mismatch') {
      tail = '：文件里 meta.trade_date = ' + (plan.trade_date || '—') + '，与今天不符，按口径拒收。';
    } else {
      tail = '：JSON 解析失败（写到一半/被改坏），不拿它充数。';
    }
    tail += plan.latest_plan_date
      ? '最近一份可用计划：' + plan.latest_plan_date + '（仅提示，不是今天的数据）。'
      : '回溯 10 天也没有可用计划。';
    body.append(div('al-empty', reason + tail));
  } else {
    (plan.items || []).forEach((it) => {
      const det = document.createElement('details');
      det.className = 'al-dpi';
      if (st.dpOpen && st.dpOpen[it.dp_id]) det.open = true;
      det.addEventListener('toggle', () => {
        if (st.dpOpen) st.dpOpen[it.dp_id] = det.open;
      });
      const sum = document.createElement('summary');
      sum.className = 'al-dpr';
      sum.append(div('i', it.dp_id || '—'));
      sum.append(div('t', it.theme || '—'));
      sum.append(div('sev ' + (SEV_CN[it.severity] ? it.severity : 'other'),
        SEV_CN[it.severity] || it.severity || '—'));
      sum.append(div('w', it.window || '—'));
      sum.append(div('c', '确认 ' + (it.confirm_points == null ? '—' : it.confirm_points) + ' 点'));
      sum.append(div('cd', it.condition_text || '（无条件摘要）'));
      sum.append(div('h' + (it.hits ? ' on' : ''), it.hits
        ? '命中 ' + it.hits + ' 次 · ' + t8(it.last_hit_ts)
        : '命中 0 次'));
      det.append(sum);

      const dBody = div('al-dpd');
      const rb = it.runbook || {};
      const line = (k, v) => { if (v) dBody.append(div('', k + '：' + v)); };
      line('为什么', rb.why);
      line('待判断', (rb.questions || []).join('；'));
      line('要查', (rb.data_to_check || []).join('、'));
      line('选项', (rb.options || []).join(' / '));
      line('滞回复位', it.hysteresis_text);
      if (it.require_cross_down) line('跨线', '首点须由上方下穿阈值才计数（防开盘已在下方时假触发）');
      if (it.last_trigger_text) line('最后触发值', it.last_trigger_text);
      dBody.append(div('raw', '条件原文（计划原样，未做任何判定）：'
        + JSON.stringify(it.condition || {})
        + (it.hysteresis_exit ? ' · 复位：' + JSON.stringify(it.hysteresis_exit) : '')));
      det.append(dBody);
      body.append(det);
    });
  }

  if (tl.length) {
    const fl = div('al-flow');
    tl.forEach((r) => {
      const row = div('al-fr');
      row.append(div('t', t8(r.ts)));
      row.append(div('s', (r.dp_id || '') + '　' + (r.theme || '')));
      row.append(div('d', r.trigger_text || '（无 trigger_values）'));
      fl.append(row);
    });
    body.append(fl);
  } else if (plan.present) {
    body.append(div('al-empty',
      '今日无命中：评估器在窗口内跑满 60s 一轮也没触发条件，这是正常态（不是数据缺失）。'));
  }

  const un = hits.unplanned || [];
  if (un.length) {
    body.append(div('al-dp-note', '另有命中的 dp 不在今日计划里：'
      + un.map((u) => u.dp_id + ' × ' + u.count + '（最后 ' + t8(u.last_ts) + '）').join('、')
      + '。计划白天重渲或长期预警额外跑过，原样列出不改口径。'));
  }
  const cal = dp.caliber || {};
  const src = cal.sources || {};
  body.append(div('al-dp-note',
    '只读：命中次数/触发值全部取 wake_events.jsonl 原值，面板不重算条件；计划条目原样展示，不标已满足/未满足。'
    + '数据源：' + [src.plan, src.events, src.status, src.switch].filter(Boolean).join(' / ')));

  box.append(body);
  return box;
}

function makeFoldSection(key, title, pillText, open, onToggleFold, buildBodyFn) {
  const sec = div('al-fold card pv-card' + (open ? ' is-open' : ''));
  const hd = div('al-fold-hd');
  const left = div('al-fold-title');
  left.append(el('span', 'al-dp-ttl', title));
  if (pillText) left.append(el('span', 'al-fold-pill', pillText));
  hd.append(left);

  const toggleBtn = document.createElement('button');
  toggleBtn.type = 'button';
  toggleBtn.className = 'al-fold-btn';
  toggleBtn.textContent = open ? '收起 ▴' : '展开 ▾';
  toggleBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  toggleBtn.addEventListener('click', () => {
    if (typeof onToggleFold === 'function') onToggleFold(key);
  });
  hd.append(toggleBtn);
  sec.append(hd);

  if (open) {
    const body = div('al-fold-body');
    buildBodyFn(body);
    sec.append(body);
  }
  return sec;
}

export function renderRecordsArea(data, { st, onToggleFold }) {
  const d = data || {};
  const frag = document.createDocumentFragment();
  const folds = st.folds || {};

  // 1) 决策点与唤醒总开关
  frag.append(renderDp({ st, onToggleFold }));

  // 2) 今日状态流水（可折叠）
  const flow = d.flow || [];
  frag.append(makeFoldSection('flow', '今日状态流水', String(flow.length) + ' 条', folds.flow !== false, onToggleFold, (body) => {
    const fl = div('al-flow');
    if (!flow.length) {
      fl.append(div('al-empty', '今日还没有状态跃迁。监控中的条件进入窗口后会在这里留痕。'));
      body.append(fl);
      return;
    }
    const cn = {};
    ((d.enums && d.enums.states) || []).forEach((x) => { cn[x.code] = x.name; });
    flow.slice(0, 30).forEach((r) => {
      const row = div('al-fr');
      row.append(div('t', String(r.ts || '').slice(11)));
      row.append(div('s', (r.theme || r.dp_id || '') + '　'
        + (cn[r.from] || r.from || '—') + ' → ' + (cn[r.to] || r.to || '—')
        + (r.reason ? '　' + r.reason : '')));
      const dsc = [];
      (r.trigger_values || []).forEach((t) => dsc.push(t.metric + '=' + fmtNum(t.value, 3)));
      const dv = r.delivery || {};
      if (dv.qq) {
        const qs = { queued: '已入队', sent: '已发出', confirmed: '已确认', failed: '未送达' }[dv.qq.status]
          || (dv.qq.msg_id ? '已确认' : (dv.qq.ok ? '未确认' : '未送达'));
        dsc.push('QQ·' + qs + (dv.qq.msg_id ? ' ' + dv.qq.msg_id : ''));
      }
      if (dv.wake) dsc.push('唤醒' + (dv.wake.ok ? '✓' : '✗'));
      row.append(div('d', dsc.join(' · ')));
      fl.append(row);
    });
    body.append(fl);
  }));

  // 3) 今日异动（只读，可折叠）
  const todo = d.todo || {};
  const todoAlerts = todo.alerts || [];
  const todoItems = todo.todos || [];
  const todoTotal = todoAlerts.length + todoItems.length;
  frag.append(makeFoldSection('todo', '今日异动（只读 · alert_todo）', String(todoTotal) + ' 条', Boolean(folds.todo), onToggleFold, (body) => {
    const td = div('al-todo');
    todoAlerts.slice(0, 8).forEach((a) => {
      td.append(div('al-td ' + (a.level === 'danger' ? 'danger' : ''),
        '· ' + (a.message || '') + (a.ts ? '（' + String(a.ts).slice(11, 16) + '）' : '')));
    });
    todoItems.slice(0, 5).forEach((t) => {
      td.append(div('al-td', '· ' + (t.text || '')));
    });
    if (!todoAlerts.length && !todoItems.length) {
      td.append(div('al-empty', '今日无异动（非盘中快照时这里可能是上一交易日的）。'));
    }
    body.append(td);
  }));

  // 4) 通道诊断与图例说明
  const nh = d.notify || {};
  frag.append(div('al-note',
    '存储：' + ((d.paths && d.paths.store) || '—') + '\n'
    + 'QQ 通道：' + (nh.configured ? '已配置' : '未配置')
    + (nh.last_ok_ts ? '，最近成功 ' + nh.last_ok_ts : '')
    + (nh.consecutive_fails ? '，连续失败 ' + nh.consecutive_fails : '') + '\n'
    + '徽标：亮 = 防线还在盯着；划掉 = 已触发/已失效；带 ✓ = 收盘确认「回踩不破」；点线边 = 自选池静默派生（只落盘不推送）。'
    + '按住卡片空白区 0.3s 可拖动调序；默认按离防线最近排序，已触发预警自动置顶高亮。声音开关需手动点击一次以解锁浏览器音频。'));

  return frag;
}

export function buildReviewDraftWriteBody(d) {
  const body = {
    action: 'add',
    code: d.code || '',
    name: d.name || d.code || '',
    type: d.type,
    value: d.value != null ? d.value : d.threshold,
    ttl_days: d.ttl_days || 2,
    note: d.note || '',
    origin: 'review',
    source: 'session',
  };
  if (d.line != null) body.line = d.line;
  if (d.target != null) body.target = d.target;
  if (d.dynamic != null) body.dynamic = d.dynamic;
  return body;
}

export function renderReviewDraftsStrip(container, st, replay) {
  container.textContent = '';
  const list = ((st.data && st.data.review_drafts) || [])
    .filter((d) => d && !st.dismissedDrafts[d.draft_id || (d.code + '|' + d.type)]);
  if (replay || !list.length) {
    container.hidden = true;
    return;
  }
  container.hidden = false;
  const hd = div('al-rv-hd');
  const ttl = div('al-rv-ttl', '📋 复盘盯盘草案（' + list.length + '）');
  const toggleBtn = document.createElement('button');
  toggleBtn.type = 'button';
  toggleBtn.className = 'al-rv-btn';
  toggleBtn.dataset.act = 'rv-draft-fold';
  toggleBtn.textContent = st.folds.rvdrafts ? '收起' : '展开';
  hd.append(ttl, toggleBtn);
  container.append(hd);
  if (!st.folds.rvdrafts) return;
  const ul = div('al-rv-list');
  list.forEach((d) => {
    const did = d.draft_id || (d.code + '|' + d.type);
    const row = div('al-rv-row');
    const info = div('al-rv-info');
    const main = div('al-rv-main');
    main.append(
      el('b', '', (d.name || d.code || '大盘') + (d.code ? ' (' + d.code + ')' : '')),
      el('span', 'al-rv-rule', (d.type_cn || d.type) + (d.value != null ? ' ' + d.value : '') + ' · TTL ' + (d.ttl_days || 2) + '天')
    );
    info.append(main);
    if (d.note) info.append(div('al-rv-note', d.note));
    const ops = div('al-rv-ops');
    const okBtn = document.createElement('button');
    okBtn.type = 'button';
    okBtn.className = 'al-rv-btn pri';
    okBtn.dataset.act = 'rv-draft-add';
    okBtn.dataset.did = did;
    okBtn.textContent = '一键设预警';
    const igBtn = document.createElement('button');
    igBtn.type = 'button';
    igBtn.className = 'al-rv-btn';
    igBtn.dataset.act = 'rv-draft-ignore';
    igBtn.dataset.did = did;
    igBtn.textContent = '忽略';
    ops.append(okBtn, igBtn);
    row.append(info, ops);
    ul.append(row);
  });
  container.append(ul);
}

export async function handleReviewDraftAction(act, actEl, { st, container, replay, runAction, post }) {
  if (act === 'rv-draft-fold') {
    st.folds.rvdrafts = !st.folds.rvdrafts;
    renderReviewDraftsStrip(container, st, replay);
    return true;
  }
  if (act === 'rv-draft-ignore') {
    if (actEl.dataset.did) st.dismissedDrafts[actEl.dataset.did] = true;
    renderReviewDraftsStrip(container, st, replay);
    return true;
  }
  if (act === 'rv-draft-add') {
    const d = ((st.data && st.data.review_drafts) || [])
      .find((x) => (x.draft_id || (x.code + '|' + x.type)) === (actEl.dataset.did || ''));
    if (!d) return true;
    await runAction('加入复盘预警失败', async () => {
      const r = await post(buildReviewDraftWriteBody(d));
      if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
      try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: '✓ 已加入复盘预警：' + (d.name || d.code) })); } catch (e) { /* ignore */ }
      return '已加入复盘预警：' + (d.name || d.code) + '（' + (d.type_cn || d.type) + '）';
    });
    return true;
  }
  return false;
}
