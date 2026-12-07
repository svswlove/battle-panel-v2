// 选股卡状态区、分组选项卡、筛选条与内联设置面板渲染
import { POOLS, COLS } from './css.js';
import { esc, hotTitle } from './cells.js';

export function createPanelRenderer({ S, P, maOf, groupOf, setStatus, setSrc, isEtf, isTradingNow }) {
  const boardMatches = (raw) => {
    const cat = ((S.opts && S.opts.catalog) || []);
    const up = String(raw).toUpperCase();
    return cat.find((x) => String(x.code).toUpperCase() === up)
      || cat.find((x) => x.name === raw)
      || cat.find((x) => String(x.name).indexOf(raw) >= 0)
      || null;
  };

  const paintHead = (cols) => {
    const html = (cols || COLS).map((c) => {
      if (!c.key) return '<div class="h ' + (c.cls || '') + '">' + esc(c.label) + '</div>';
      const act = S.sort.key === c.key;
      const arrow = act ? (S.sort.dir === 1 ? ' ▼' : ' ▲') : ' ⇅';
      const isNumCol = c.key !== 'defense_pct';
      return '<div class="h sortable' + (act ? ' sorted' : '') + (isNumCol ? ' num' : '')
        + (c.cls ? ' ' + c.cls : '') + '" data-sort="' + c.key + '" title="'
        + esc(c.tip || '点击排序') + '">' + esc(c.label) + arrow + '</div>';
    }).join('');
    const headCls = 'sel-grid sel-head' + (S.mode === 'etf' ? ' is-etf' : '');
    if (S.html.head !== html || S.html.headCls !== headCls) {
      S.html.head = html;
      S.html.headCls = headCls;
      S.el.head.className = headCls;
      S.el.head.innerHTML = html;
    }
  };

  const activeFilters = () => {
    const out = [];
    if ((P.pools || []).length !== POOLS.length) {
      out.push('股票池：' + (P.pools.length ? P.pools.map((k) => (POOLS.find((p) => p.key === k) || {}).short || k).join('') : '无'));
    }
    if (S.mcap.min !== '' || S.mcap.max !== '') out.push('流通市值 ' + S.mcap.min + '–' + S.mcap.max + ' 亿');
    const mAct = maOf(S.group);
    if (mAct.kdjOn) out.push('KDJ 过滤');
    if (mAct.maOn) out.push('均线过滤');
    if (P.ntype && P.ntype.on) out.push('N型结构（剔已破）');
    if (S.group === '单针' && P.pin.on) out.push('单针长短期过滤');
    const on = (P.boards || []).filter((x) => x.on !== false);
    if (P.boardOn && on.length) out.push('板块筛选（' + on.length + ' 项）');
    if (P.hot && P.hot.on) out.push('热门板块' + (P.boardOn && on.length ? '（与板块取并集）' : ''));
    const g = S.group || '';
    const selArr = P.sigs && P.sigs[g];
    const allSigs = ((S.data || {}).group_sigs || {})[g] || [];
    if (Array.isArray(selArr) && allSigs.length > 1 && selArr.length < allSigs.length) {
      out.push(g + ' 类型 ' + selArr.length + '/' + allSigs.length);
    }
    return out;
  };

  const paintStat = () => {
    const g = groupOf(S.group) || { rows: [], count: 0 };
    const raw = (g.rows || []).length;
    const shown = S.view.length;
    const act = activeFilters();
    let s = '分组 <b>' + esc(g.name || g.key || '—') + '</b> · 原始 <b>' + raw + '</b> 行 · 显示 <b>' + shown + '</b> 行';
    if (shown !== raw) s += ' · 过滤掉 ' + (raw - shown);
    if (act.length) s += ' · 生效条件：' + esc(act.join(' ｜ '));
    const sc = S.score || {};
    if (sc.state === 'ok') s += ' · 打分 ' + esc(sc.asof || '—') + ' 收盘口径' + (sc.stale ? '（偏旧）' : '');
    else if (sc.state === 'none') s += ' · <b class="sel-off" title="' + esc(sc.reason || '') + '">无打分数据</b>';
    if (S.liveAt) {
      s += isTradingNow()
        ? ' · <b class="sel-live">涨幅实时 ' + esc(S.liveAt) + '</b>'
        : ' · <b class="sel-live">涨幅取最新行情 ' + esc(S.liveAt) + '</b>';
    }
    if (S.html.stat !== s) { S.html.stat = s; S.el.stat.innerHTML = s; }
  };

  const emptyHtml = () => {
    const g = groupOf(S.group) || { rows: [], count: 0 };
    const raw = (g.rows || []).length;
    if (!raw) return '<div class="sel-hint">该战法今日无命中（占位分组，数据源见 docs/selection_contract.md §2）。</div>';
    const act = activeFilters();
    const head = '当前筛选条件下无标的（本组共 ' + raw + ' 只）。';
    const why = act.length
      ? head + '生效条件：' + act.join(' ｜ ') + '。'
      : head + '没有检测到生效的筛选条件 —— 可能是这批票缺关键字段（市值/归属/信号），请上报。';
    return '<div class="sel-hint">' + esc(why) + '</div>';
  };

  const paintSnapshot = () => {
    const d = S.data || {};
    const fr = d.freshness || {};
    const el = S.el.status;
    if (d.__error) { el.hidden = false; el.className = 'sel-err'; el.textContent = '选股快照加载失败：' + d.__error; return; }
    if (d.error) { el.hidden = false; el.className = 'sel-err'; el.textContent = '⚠ 选股快照未生成：' + d.error; return; }
    if (fr.state === 'stale') {
      el.hidden = false;
      el.className = 'sel-err';
      el.textContent = '⚠ 选股快照已过期：当前快照 ' + (fr.snapshot_date || '—')
        + '，应产日 ' + (fr.expected_date || '—') + '（' + (fr.produce_by || '18:00')
        + ' 前应有新版）。下表是旧交易日的选股，不是今天的。';
      return;
    }
    if ((d.mode || fr.mode) === 'intraday') {
      setStatus('', 'ok');
      const meta = d.meta || {};
      const extra = (meta.notes || []).join('；');
      S.el.note.hidden = false;
      S.el.note.textContent = '盘中预估（' + (meta.generated_at || fr.generated_at || '—')
        + '）：信号与 9 列均按「历史收盘 + 今日实时 bar」重算；量能=至今累计（非全天），'
        + '14:45 后最接近收盘口径。收盘后盘后链产出快照，本页自动切回盘后定稿。'
        + (extra ? (' ' + extra) : '');
      return;
    }
    setStatus('', 'ok');
    const warns = [];
    if (fr.state === 'unknown') warns.push('⚠ 快照新鲜度无法判定（交易日历不可用或快照日缺失）——下表可能不是最新。');
    if (fr.today_pending) warns.push('今日快照待生成（' + (fr.produce_by || '18:00') + ' 后由盘后链产出）。');
    if ((d.warnings || []).length) warns.push('⚠ 打分告警：' + (d.warnings || []).join('；'));
    if ((d.score_warn || []).length && !(d.warnings || []).length) warns.push('⚠ 打分告警：' + (d.score_warn || []).join('；'));
    if (warns.length) { S.el.note.hidden = false; S.el.note.textContent = warns.join(' '); }
    else { S.el.note.hidden = true; S.el.note.textContent = ''; }
  };

  const paintTabs = () => {
    const d = S.data || {};
    const gs = d.groups || [];
    const html = gs.map((x) => {
      const sigs = ((d.group_sigs || {})[x.key]) || [];
      const sel = P.sigs && P.sigs[x.key];
      const part = Array.isArray(sel) && sigs.length > 1 && sel.length < sigs.length;
      const tip = sigs.length > 1 ? '点击切换分组；筛「类型」可只显示部分形态' : '点击切换分组';
      return '<button type="button" class="sel-tab' + (x.key === S.group ? ' on' : '')
        + (part ? ' part' : '') + '" data-g="' + esc(x.key) + '" title="' + esc(tip) + '">'
        + esc(x.name || x.key) + '<span class="n">' + (x.count != null ? x.count : (x.rows || []).length)
        + '</span>' + (part ? '<span class="n">' + sel.length + '/' + sigs.length + '</span>' : '')
        + '</button>';
    }).join('');
    if (S.html.tabs !== html) { S.html.tabs = html; S.el.tabs.innerHTML = html; }
    if (!gs.length) S.el.tabs.innerHTML = '<span class="sel-hint">快照无分组。</span>';
  };

  const poolSummary = () => {
    const on = POOLS.filter((p) => (P.pools || []).indexOf(p.key) >= 0);
    if (on.length === POOLS.length) return '全';
    if (!on.length) return '无';
    return on.map((p) => p.short).join('');
  };

  const paintFilterBar = () => {
    const d = S.data || {};
    const allPools = (P.pools || []).length === POOLS.length;
    const boardsOn = (P.boards || []).filter((x) => x.on !== false).length;
    const sigs = ((d.group_sigs || {})[S.group]) || [];
    const sigSel = P.sigs && P.sigs[S.group];
    const sigPart = Array.isArray(sigSel) && sigs.length > 1 && sigSel.length < sigs.length;
    const gf = ((d.group_filters || {})[S.group]) || [];
    const parts = [];
    parts.push('<button type="button" class="sel-chip' + (allPools ? '' : ' on')
      + '" data-chip="pool" title="股票池：不选任一板块＝不显示任何票；含ST 未选则剔除 ST/*ST">股票池<b>' + esc(poolSummary()) + '</b></button>');
    parts.push('<span class="sel-chip' + ((S.mcap.min !== '' || S.mcap.max !== '') ? ' on' : '')
      + '" title="按流通市值剔庄股 / 大票（前端过滤当前列表，亿）">⚙ 流通市值'
      + '<input class="sel-inp" data-mcap="min" value="' + esc(S.mcap.min) + '" aria-label="流通市值下限"><span class="u">–</span>'
      + '<input class="sel-inp" data-mcap="max" value="' + esc(S.mcap.max) + '" aria-label="流通市值上限"><span class="u">亿</span></span>');
    parts.push('<button type="button" class="sel-chip' + (P.boardOn ? ' on' : '')
      + '" data-chip="board" title="板块筛选（行业+概念合并，二级/三级/概念取并集，任一命中即可）">板块<b>'
      + (P.boardOn ? (boardsOn + ' / ' + (P.boards || []).length) : '关') + '</b></button>');
    parts.push('<button type="button" class="sel-chip' + (P.hot && P.hot.on ? ' on' : '')
      + '" data-chip="hot" title="' + esc(hotTitle(d)) + '">热门板块<b>'
      + (P.hot && P.hot.on ? (((d.hot_concepts || {}).boards || []).length + ' 个') : '关') + '</b></button>');
    parts.push('<button type="button" class="sel-chip' + (P.ntype && P.ntype.on ? ' on' : '')
      + '" data-chip="ntype" title="N 型结构开关（2026-11-01 主人定）：开 = 剔除「收盘 < 最近已确认缠论笔低点」的标的；关 = 不过滤，但「N型已破」标记始终展示。默认关。">N型结构<b>'
      + (P.ntype && P.ntype.on ? '剔已破' : '关') + '</b></button>');
    if (sigs.length > 1) {
      parts.push('<button type="button" class="sel-chip' + (sigPart ? ' on' : '')
        + '" data-chip="sig" title="只显示本组的部分形态/类型（不选＝全开）">类型<b>'
        + (sigPart ? (sigSel.length + '/' + sigs.length) : '全') + '</b></button>');
    }
    const mNow = maOf(S.group);
    parts.push('<button type="button" class="sel-chip' + (mNow.kdjOn ? ' on' : '')
      + '" data-chip="kdj" title="KDJ 过滤：J < 上限（本组独立记忆，默认关）">KDJ<b>' + (mNow.kdjOn ? '开' : '关') + '</b></button>');
    parts.push('<button type="button" class="sel-chip' + (mNow.maOn ? ' on' : '')
      + '" data-chip="ma" title="均线过滤：白线≥黄线×系数 且 收盘≥黄线×系数（本组独立记忆，默认关）">均线<b>' + (mNow.maOn ? '开' : '关') + '</b></button>');
    gf.forEach((f) => {
      if (f.type === 'pin_rsv') {
        parts.push('<button type="button" class="sel-chip' + (P.pin.on ? ' on' : '')
          + '" data-chip="pin" title="长 RSV≥下限 · 短 RSV≤上限">长短期<b>' + (P.pin.on ? '开' : '关') + '</b></button>');
      }
    });
    const html = parts.join('');
    if (S.html.fbar !== html) { S.html.fbar = html; S.el.fbar.innerHTML = html; }
  };

  const panelHtml = () => {
    const kind = S.panel;
    if (!kind) return '';
    const d = S.data || {};
    if (kind === 'pool') {
      const onSet = new Set(P.pools || []);
      return '<div class="sel-panel"><div class="sel-panel-hd"><b>股票池</b>'
        + '<span class="n">不选任一板块＝不显示任何票</span><button type="button" class="sel-mini" data-act="panel-close">关闭</button></div>'
        + '<div class="sel-opts">' + POOLS.map((p) => '<label class="sel-opt" title="' + esc(p.hint) + '">'
          + '<input type="checkbox" data-poolopt="' + p.key + '"' + (onSet.has(p.key) ? ' checked' : '')
          + '><span>' + esc(p.label) + '</span></label>').join('') + '</div>'
        + '<div class="sel-hint">含 ST 必须同时选板块；未勾「含ST」时剔除 ST/*ST。板块归属按代码前缀判定：主板 60/00、创业板 30、科创板 688、北交所 92。</div></div>';
    }
    if (kind === 'board') {
      const arr = P.boards || [];
      const list = arr.length
        ? arr.map((x, i) => '<span class="sel-brow"><label class="sel-opt">'
          + '<input type="checkbox" data-boardon="' + i + '"' + (x.on !== false ? ' checked' : '')
          + '><span>' + esc(x.name || x.code) + '</span></label><span class="c">' + (x.code ? esc(x.code) : '按名称') + '</span>'
          + '<button type="button" class="x" data-boarddel="' + i + '" title="从清单删除">×</button></span>').join('')
        : '<span class="sel-hint">清单为空 —— 点「同步自选池板块」或在上方输入框添加。</span>';
      const favN = ((S.opts && S.opts.favorites) || []).length;
      const catN = ((S.opts && S.opts.catalog) || []).length;
      return '<div class="sel-panel"><div class="sel-panel-hd"><b>板块筛选设置</b>'
        + '<span class="n">自选池收藏板块 ' + favN + ' 项 · 目录 ' + catN + ' 项</span>'
        + '<button type="button" class="sel-mini" data-act="panel-close">关闭</button></div>'
        + '<div class="sel-opts"><label class="sel-opt"><input type="checkbox" data-boardenable="1"'
        + (P.boardOn ? ' checked' : '') + '><span>启用板块筛选</span></label></div>'
        + '<div class="sel-hint">命中口径：按代码精确匹配个股的<b>二级行业 ∪ 三级行业 ∪ 概念</b>（取并集，任一命中即可）；'
        + '只填名称的按名称匹配。清空清单 = 不筛。与「热门板块」同时开启时两者也取并集。</div>'
        + '<div class="sel-frow"><input type="text" data-boardadd-inp placeholder="添加板块：名称或代码，如 881153.TI / 房地产">'
        + '<button type="button" class="sel-mini" data-act="board-add">添加</button>'
        + '<button type="button" class="sel-mini" data-act="board-sync">同步自选池板块</button></div>'
        + '<div class="sel-blist">' + list + '</div></div>';
    }
    if (kind === 'sig') {
      const sigs = ((d.group_sigs || {})[S.group]) || [];
      const cur = P.sigs && P.sigs[S.group];
      const on = (code) => !Array.isArray(cur) || cur.indexOf(code) >= 0;
      return '<div class="sel-panel"><div class="sel-panel-hd"><b>显示哪些 · '
        + esc((groupOf(S.group) || {}).name || S.group) + '</b>'
        + '<span class="n">不勾＝一种都不显示（如实空，不偷偷回退全开）</span>'
        + '<button type="button" class="sel-mini" data-act="panel-close">关闭</button></div>'
        + '<div class="sel-opts">' + sigs.map((x) => '<label class="sel-opt" title="' + esc(x.desc || x.code) + '">'
          + '<input type="checkbox" data-sigopt="' + esc(x.code) + '"' + (on(x.code) ? ' checked' : '')
          + '><span>' + esc(x.label) + ' · ' + esc(x.desc || x.code) + '</span></label>').join('') + '</div>'
        + '<div class="sel-frow"><button type="button" class="sel-mini" data-act="sig-all">全选</button>'
        + '<button type="button" class="sel-mini" data-act="sig-none">清空</button></div></div>';
    }
    if (kind === 'kdj') {
      const m = maOf(S.group);
      return '<div class="sel-panel"><div class="sel-panel-hd"><b>KDJ 过滤 · ' + esc(S.group || '') + '</b>'
        + '<button type="button" class="sel-mini" data-act="panel-close">关闭</button></div>'
        + '<div class="sel-opts"><label class="sel-opt"><input type="checkbox" data-kdj-on="1"'
        + (m.kdjOn ? ' checked' : '') + '><span>启用 KDJ 过滤（J < 上限）</span></label></div>'
        + '<div class="sel-frow"><label>J 上限</label><input type="number" step="0.5" data-kdj="jMax" value="' + esc(m.jMax) + '"></div>'
        + '<div class="sel-hint">本组独立记忆（' + esc(S.group || '') + '）。缺 J 值即判不通过，不插值、不补 0。'
        + (S.group === '周B1' ? '周线组默认 <b>0</b>（周线 KDJ 小于 0 才有意义）。' : '') + '</div></div>';
    }
    if (kind === 'ma') {
      const m = maOf(S.group);
      return '<div class="sel-panel"><div class="sel-panel-hd"><b>均线过滤 · ' + esc(S.group || '') + '</b>'
        + '<button type="button" class="sel-mini" data-act="panel-close">关闭</button></div>'
        + '<div class="sel-opts"><label class="sel-opt"><input type="checkbox" data-ma-on="1"'
        + (m.maOn ? ' checked' : '') + '><span>启用均线过滤（白线≥黄线、收盘≥黄线）</span></label></div>'
        + '<div class="sel-frow"><label>白线 ≥ 黄线 ×</label><input type="number" step="0.001" data-ma="shortOverLong" value="'
        + esc(m.shortOverLong) + '"><label>收盘 ≥ 黄线 ×</label><input type="number" step="0.001" data-ma="closeOverLong" value="'
        + esc(m.closeOverLong) + '"></div>'
        + '<div class="sel-hint">本组独立记忆（' + esc(S.group || '') + '）。白线＝短期均线 · 黄线＝长期均线（口径与走势列、距防线同源）。默认 0.995（允许 0.5% 容差）；任一值缺失即判不通过，不插值、不补 0。</div></div>';
    }
    if (kind === 'pin') {
      return '<div class="sel-panel"><div class="sel-panel-hd"><b>单针长短期过滤</b>'
        + '<button type="button" class="sel-mini" data-act="panel-close">关闭</button></div>'
        + '<div class="sel-opts"><label class="sel-opt"><input type="checkbox" data-pin-on="1"'
        + (P.pin.on ? ' checked' : '') + '><span>启用此过滤</span></label></div>'
        + '<div class="sel-frow"><label>长 RSV ≥</label><input type="number" step="1" data-pin="longMin" value="'
        + esc(P.pin.longMin) + '"><label>短 RSV ≤</label><input type="number" step="1" data-pin="shortMax" value="' + esc(P.pin.shortMax) + '"></div>'
        + '<div class="sel-hint">口径 = needle_daily_builder.needle_signals；缺值判不通过。</div></div>';
    }
    if (kind === 'poolview') {
      const pool = S.pool || {};
      const items = (pool.items || []).slice().sort((a, b) => (a.order || 0) - (b.order || 0));
      const slots = pool.slots || [];
      const cur = pool.is_current !== false;
      const bar = slots.length
        ? '<span class="sel-hint" style="margin:0">近 ' + slots.length + ' 个收盘日：</span>'
          + slots.map((s) => '<button type="button" class="sel-slot' + (s.date === pool.date ? ' on' : '')
            + '" data-slot="' + esc(s.date) + '" title="' + esc(s.date) + ' · ' + s.count + ' 只">'
            + esc(String(s.date || '').slice(5)) + '<i>' + s.count + '</i></button>').join('')
        : '<span class="sel-hint" style="margin:0">还没有快照（每天收盘后自动固化当日名单）。</span>';
      const list = items.length
        ? items.map((x) => '<div class="sel-pitem"><span class="nm">' + esc(x.name || x.code) + '</span>'
          + '<span class="mut">' + esc(String(x.code || '').split('.')[0]) + '</span>'
          + '<span class="mut">' + esc(x.group || '—') + '</span>'
          + '<span class="mut">' + esc(String(x.added_at || '').slice(5, 16)) + '</span>'
          + (cur ? '<button type="button" class="sel-star on" data-pool="' + esc(x.code) + '" title="从选股池移出（需二次点击）">×</button>' : '<span class="mut">—</span>')
          + '</div>').join('')
        : '<span class="sel-hint">该收盘日没有名单。</span>';
      return '<div class="sel-panel"><div class="sel-panel-hd"><b>选股池 · '
        + esc(pool.date || (S.data || {}).date || '—') + '（' + items.length + ' 只）</b>'
        + '<span class="n">最多保留 ' + (pool.keep || 5) + ' 个收盘日快照</span>'
        + '<button type="button" class="sel-mini" data-act="panel-close">关闭</button></div>'
        + '<div class="sel-slots">' + bar + '</div>'
        + '<div class="sel-hint">' + esc(pool.is_current === false
          ? '这是「' + (pool.date || '—') + '」的历史名单（非今日）；当日名单保留不清零。'
          : '这是当日精筛名单；结果表行尾 ☆ 可随时加票。')
        + '</div><div class="sel-plist">' + list + '</div></div>';
    }
    return '';
  };

  const paintPanels = () => {
    const html = panelHtml();
    if (S.html.panels !== html) { S.html.panels = html; S.el.panels.innerHTML = html; }
    S.el.panels.hidden = !html;
  };

  const paintTop = () => {
    if (S.el.btnModeStock) S.el.btnModeStock.className = 'sel-modebtn' + (isEtf() ? '' : ' on');
    if (S.el.btnModeEtf) S.el.btnModeEtf.className = 'sel-modebtn' + (isEtf() ? ' on' : '');
    if (isEtf()) {
      const e = S.etf || {};
      const dt = new Date();
      const ymd = dt.getFullYear() * 10000 + (dt.getMonth() + 1) * 100 + dt.getDate();
      const dnum = Number(String(e.date || '').replace(/-/g, ''));
      const stale = !!(dnum && dnum < ymd);
      S.el.legend.style.display = 'none';
      S.el.btnPool.style.display = 'none';
      S.el.btnLive.style.display = 'none';
      setSrc('etf');
      S.el.badgeDate.textContent = 'ETF ' + (e.date || '—');
      S.el.badgeFresh.textContent = e.ok ? ('快照 ' + (stale ? '旧' : 'ok')) : '不可用';
      S.el.badgeFresh.className = 'sel-badge ' + (!e.ok ? 'bad' : (stale ? 'warn' : 'ok'));
      S.el.badgeFresh.title = 'ETF 快照（盘后链 etf_snapshot 步产物，每日 16:50 前后覆盖）';
      S.el.badgeSrc.textContent = 'etf_snapshot';
      S.el.badgeSrc.title = '生成 ' + (e.generated_at || '—') + ' · 只读透传，前端只做筛选排序';
      const st = e.stats || {};
      S.el.sub.textContent = '股票型 ETF 全量 ' + (st.rows != null ? st.rows : '—')
        + ' 只 · 分类 ' + ((e.cats || []).length || '—') + ' 类 · 数据日 ' + (e.date || '—');
      S.el.btnPool.hidden = true;
      return;
    }
    S.el.btnPool.hidden = false;
    S.el.legend.style.display = '';
    S.el.btnPool.style.display = '';
    S.el.btnLive.style.display = '';
    S.el.legend.hidden = false;
    setSrc('stock');
    const d = S.data || {};
    const fr = d.freshness || {};
    const isLive = (d.mode || fr.mode) === 'intraday';
    S.el.badgeDate.textContent = d.date ? ('当日 ' + d.date) : '快照 —';
    const st = fr.state || 'unknown';
    S.el.badgeFresh.textContent = isLive ? '盘中预估' : ('快照 ' + st);
    S.el.badgeFresh.className = 'sel-badge ' + (isLive ? 'warn' : (st === 'fresh' ? 'ok' : (st === 'stale' ? 'bad' : 'warn')));
    S.el.badgeFresh.title = isLive
      ? ('盘中刷新产物：生成 ' + (((d.meta || {}).generated_at) || '—') + '（收盘后由盘后链 selectionsnap 定稿）')
      : ('快照日 ' + (fr.snapshot_date || '—') + ' · 应产日 ' + (fr.expected_date || '—') + ' · 应产时点 ' + (fr.produce_by || '18:00'));
    const meta = d.meta || {};
    S.el.badgeSrc.textContent = String(meta.source || '—');
    S.el.badgeSrc.title = '生成 ' + (meta.generated_at || '—') + ' · 产物 ' + (meta.producer || '—');
    const asof = d.asof || {};
    S.el.sub.textContent = '信号 ' + (asof.signal_date || '—')
      + ' · 行情 ' + (((asof.quote || [])[0]) || '—')
      + ' · 命中 ' + (((d.stats || {}).hits) != null ? d.stats.hits : '—')
      + ' · 打分 ' + (((d.stats || {}).scored) != null ? d.stats.scored : '—');
    const n = ((S.pool && S.pool.count) != null) ? S.pool.count : ((d.pool || {}).count || 0);
    S.el.poolCount.textContent = String(n);
    S.el.btnPool.className = 'sel-chip' + (n ? ' on' : '') + (S.panel === 'poolview' ? ' on' : '');
  };

  return {
    boardMatches, paintHead, paintStat, emptyHtml, paintSnapshot,
    paintTabs, paintFilterBar, paintPanels, paintTop,
  };
}
