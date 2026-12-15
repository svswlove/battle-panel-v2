// 选股卡内联设置托盘（股票池 / 流通市值 / 自选板块自动补全 / 形态 / KDJ / 均线 / 长短期 / 全部筛选 / 选股池）
import { POOLS, LS_MCAP } from './css.js';
import { esc } from './cells.js';
import { ZG_CLEAN_GROUPS, ML_FILTER_OPTS, maDefaultJ, normMcap } from './prefs.js';

const POOL_PRESETS = [
  { key: 'main', label: '仅主板', pools: ['mainboard'] },
  { key: 'main_cy', label: '主板+创', pools: ['mainboard', 'chinext'] },
  { key: 'all_nost', label: '全A去ST', pools: ['mainboard', 'chinext', 'star', 'bse'] },
  { key: 'all', label: '全选', pools: ['mainboard', 'chinext', 'star', 'bse', 'st'] },
];
const MCAP_PRESETS = [
  { key: 'none', label: '不限', min: '', max: '' },
  { key: 'ge40', label: '≥40亿', min: '40', max: '', ge40: true },
  { key: '40-300', label: '40–300亿', min: '40', max: '300' },
  { key: '50-500', label: '50–500亿', min: '50', max: '500' },
  { key: '100-', label: '≥100亿', min: '100', max: '' },
];
const KDJ_PRESETS = [
  { key: '0', label: 'J<0', val: 0 }, { key: '13', label: 'J<13', val: 13 },
  { key: '50', label: 'J<50', val: 50 }, { key: '80', label: 'J<80', val: 80 },
  { key: 'default', label: '恢复默认', val: null },
];
const MA_PRESETS = [
  { key: '1.000', label: '严格 1.000', val: 1.0 },
  { key: '0.995', label: '默认 0.995', val: 0.995 },
  { key: '0.985', label: '宽松 0.985', val: 0.985 },
];
const PIN_PRESETS = [
  { key: '80,30', label: '默认 ≥80/≤30', lo: 80, hi: 30 },
  { key: '85,25', label: '更严 ≥85/≤25', lo: 85, hi: 25 },
];
const LVL_BADGE = {
  L2: { cls: 'l2', text: 'L2' }, L3: { cls: 'l3', text: 'L3' }, CONCEPT: { cls: 'con', text: '概念' },
};

export const POOL_PRESET_MAP = Object.fromEntries(POOL_PRESETS.map((p) => [p.key, p.pools]));

export function createPanelRenderer({ S, P, maOf, groupOf }) {
  const boardMatches = (raw) => {
    const cat = ((S.opts && S.opts.catalog) || []);
    const q = String(raw || '').trim();
    if (!q) return null;
    const up = q.toUpperCase();
    return cat.find((x) => String(x.code).toUpperCase() === up)
      || cat.find((x) => x.name === q)
      || cat.find((x) => String(x.name).toLowerCase().indexOf(q.toLowerCase()) >= 0)
      || null;
  };

  const boardSuggestions = (raw) => {
    const q = String(raw || '').trim().toLowerCase();
    const have = new Set((P.boards || []).map((x) => String(x.code || '').toUpperCase()).filter(Boolean));
    const haveNames = new Set((P.boards || []).map((x) => String(x.name || '').toLowerCase()).filter(Boolean));
    const notAdded = (x) => {
      const c = String(x.code || '').toUpperCase();
      const n = String(x.name || '').toLowerCase();
      return !(c && have.has(c)) && !(n && haveNames.has(n));
    };
    if (!q) {
      const favs = ((S.opts && S.opts.favorites) || []).filter(notAdded);
      return favs.slice(0, 8);
    }
    const cat = ((S.opts && S.opts.catalog) || []);
    const scored = [];
    for (let i = 0; i < cat.length; i++) {
      const x = cat[i];
      if (!notAdded(x)) continue;
      const nm = String(x.name || '').toLowerCase();
      const cd = String(x.code || '').toLowerCase();
      const ni = nm.indexOf(q);
      const ci = cd.indexOf(q);
      if (ni < 0 && ci < 0) continue;
      const rank = (nm === q || cd === q) ? 0 : (ni === 0 || ci === 0 ? 1 : 2);
      const lvl = x.level === 'L2' ? 0 : (x.level === 'L3' ? 1 : 2);
      scored.push({ x, rank, lvl });
    }
    scored.sort((a, b) => (a.rank - b.rank) || (a.lvl - b.lvl) || a.x.name.localeCompare(b.x.name));
    return scored.slice(0, 12).map((s) => s.x);
  };

  const boardSugsHtml = (raw) => {
    const list = boardSuggestions(raw);
    if (!list.length) {
      return String(raw || '').trim()
        ? '<span class="sel-hint" style="margin:0">目录无匹配项，点「添加」可按名称加入。</span>'
        : '';
    }
    return list.map((x) => {
      const lv = LVL_BADGE[x.level] || { cls: '', text: x.level || '板块' };
      return '<button type="button" class="sel-bsug-item" data-board-pick-code="' + esc(x.code || '')
        + '" data-board-pick-name="' + esc(x.name || x.code || '') + '" title="点击一键加入自选板块筛选">'
        + '<span class="sel-bsug-lvl ' + lv.cls + '">' + esc(lv.text) + '</span>'
        + '<span>' + esc(x.name || x.code) + '</span></button>';
    }).join('');
  };

  const paintBoardSuggestions = (raw) => {
    const box = S.el.panels && S.el.panels.querySelector('[data-board-sugs]');
    if (box) box.innerHTML = boardSugsHtml(raw);
  };

  const samePools = (arr) => {
    const cur = (P.pools || []).slice().sort().join(',');
    return cur === arr.slice().sort().join(',');
  };

  const poolPresetsHtml = () => '<div class="sel-presets">'
    + POOL_PRESETS.map((p) => '<button type="button" class="sel-preset'
      + (samePools(p.pools) ? ' on' : '') + '" data-pool-preset="' + p.key + '">'
      + esc(p.label) + '</button>').join('') + '</div>';

  const poolChecksHtml = () => {
    const onSet = new Set(P.pools || []);
    return '<div class="sel-opts">' + POOLS.map((p) => '<label class="sel-opt" title="' + esc(p.hint) + '">'
      + '<input type="checkbox" data-poolopt="' + p.key + '"' + (onSet.has(p.key) ? ' checked' : '')
      + '><span>' + esc(p.label) + '</span></label>').join('') + '</div>';
  };

  const mcapControlsHtml = () => {
    const curMin = S.mcap.min === '' ? '' : String(S.mcap.min);
    const curMax = S.mcap.max === '' ? '' : String(S.mcap.max);
    const presets = '<div class="sel-presets">' + MCAP_PRESETS.map((p) => {
      const on = curMin === p.min && curMax === p.max;
      const attr = p.ge40 ? 'data-act="mcap-ge40"' : ('data-mcap-preset="' + p.key + '"');
      return '<button type="button" class="sel-preset' + (on ? ' on' : '') + '" ' + attr + '>'
        + esc(p.label) + '</button>';
    }).join('') + '</div>';
    const row = '<div class="sel-frow"><span class="sel-fpair"><label>流通市值</label>'
      + '<input type="number" step="10" min="0" data-mcap="min" placeholder="下限" value="' + esc(curMin)
      + '" aria-label="流通市值下限"><span>–</span>'
      + '<input type="number" step="10" min="0" data-mcap="max" placeholder="上限" value="' + esc(curMax)
      + '" aria-label="流通市值上限"><span>亿</span></span>'
      + '<button type="button" class="sel-mini" data-act="mcap-apply">应用</button></div>';
    return presets + row;
  };

  const kdjPresetsHtml = (m) => '<div class="sel-presets">'
    + KDJ_PRESETS.map((p) => {
      const on = p.val != null && m.kdjOn && Math.abs(Number(m.jMax) - p.val) < 1e-6;
      return '<button type="button" class="sel-preset' + (on ? ' on' : '')
        + '" data-kdj-preset="' + p.key + '">' + esc(p.label) + '</button>';
    }).join('') + '</div>';

  const maPresetsHtml = (m) => '<div class="sel-presets">'
    + MA_PRESETS.map((p) => {
      const on = m.maOn && Math.abs(Number(m.shortOverLong) - p.val) < 1e-6
        && Math.abs(Number(m.closeOverLong) - p.val) < 1e-6;
      return '<button type="button" class="sel-preset' + (on ? ' on' : '')
        + '" data-ma-preset="' + p.key + '">' + esc(p.label) + '</button>';
    }).join('') + '</div>';

  const pinPresetsHtml = () => '<div class="sel-presets">'
    + PIN_PRESETS.map((p) => {
      const on = P.pin.on && Number(P.pin.longMin) === p.lo && Number(P.pin.shortMax) === p.hi;
      return '<button type="button" class="sel-preset' + (on ? ' on' : '')
        + '" data-pin-preset="' + p.key + '">' + esc(p.label) + '</button>';
    }).join('') + '</div>';

  const sigChecksHtml = (sigs) => {
    const cur = P.sigs && P.sigs[S.group];
    const on = (code) => !Array.isArray(cur) || cur.indexOf(code) >= 0;
    return '<div class="sel-opts">' + sigs.map((x) => '<label class="sel-opt" title="' + esc(x.desc || x.code) + '">'
      + '<input type="checkbox" data-sigopt="' + esc(x.code) + '"' + (on(x.code) ? ' checked' : '')
      + '><span>' + esc(x.label) + ' · ' + esc(x.desc || x.code) + '</span></label>').join('') + '</div>'
      + '<div class="sel-frow"><button type="button" class="sel-mini" data-act="sig-all">全选</button>'
      + '<button type="button" class="sel-mini" data-act="sig-none">清空</button></div>';
  };

  const panelHtml = () => {
    const kind = S.panel;
    if (!kind) return '';
    const d = S.data || {};
    const hd = (title, note, extra) => '<div class="sel-panel-hd"><b>' + esc(title) + '</b>'
      + (note ? '<span class="n">' + esc(note) + '</span>' : '')
      + '<span class="sel-panel-acts">' + (extra || '')
      + '<button type="button" class="sel-mini" data-act="panel-close">关闭</button></span></div>';

    if (kind === 'pool') {
      return '<div class="sel-panel">' + hd('股票池', '不选任一板块＝不显示任何票')
        + poolPresetsHtml() + poolChecksHtml()
        + '<div class="sel-hint">含 ST 必须同时选板块；未勾「含ST」时剔除 ST/*ST。板块归属按代码前缀判定：主板 60/00、创业板 30、科创板 688、北交所 92。</div></div>';
    }
    if (kind === 'mcap') {
      return '<div class="sel-panel">' + hd('流通市值筛选', '按流通市值剔除过小庄股或超大盘')
        + mcapControlsHtml()
        + '<div class="sel-hint">设了上下限时，缺流通市值字段的标的一律滤除（不猜值）。点击「≥40亿」可一键切换防小盘噪音。</div></div>';
    }
    if (kind === 'board') {
      const arr = P.boards || [];
      const list = arr.length
        ? arr.map((x, i) => '<span class="sel-brow"><label class="sel-opt">'
          + '<input type="checkbox" data-boardon="' + i + '"' + (x.on !== false ? ' checked' : '')
          + '><span>' + esc(x.name || x.code) + '</span></label><span class="c">' + (x.code ? esc(x.code) : '按名称') + '</span>'
          + '<button type="button" class="x" data-boarddel="' + i + '" title="从清单删除（需二次点击）">×</button></span>').join('')
        : '<span class="sel-hint">清单为空 —— 输入关键词从目录点选，或点「同步自选池板块」。</span>';
      const favN = ((S.opts && S.opts.favorites) || []).length;
      const catN = ((S.opts && S.opts.catalog) || []).length;
      return '<div class="sel-panel">'
        + hd('自选板块筛选', '自选池收藏 ' + favN + ' 项 · 目录 ' + catN + ' 项')
        + '<div class="sel-opts"><label class="sel-opt"><input type="checkbox" data-boardenable="1"'
        + (P.boardOn ? ' checked' : '') + '><span>启用自选板块筛选</span></label></div>'
        + '<div class="sel-frow"><input type="text" data-boardadd-inp placeholder="搜索二级/三级行业或概念名称/代码，如 机器人 / 881153.TI">'
        + '<button type="button" class="sel-mini" data-act="board-add">添加</button>'
        + '<button type="button" class="sel-mini" data-act="board-sync">同步自选池板块</button></div>'
        + '<div class="sel-bsugs" data-board-sugs>' + boardSugsHtml('') + '</div>'
        + '<div class="sel-blist">' + list + '</div>'
        + '<div class="sel-hint">按代码精确匹配个股的<b>二级行业 ∪ 三级行业 ∪ 概念</b>（任一命中即通过）；清单为空 = 不筛。</div></div>';
    }
    if (kind === 'sig') {
      const sigs = ((d.group_sigs || {})[S.group]) || [];
      return '<div class="sel-panel">'
        + hd('显示形态 · ' + ((groupOf(S.group) || {}).name || S.group), '不勾＝一种都不显示（如实空，不回退全开）')
        + sigChecksHtml(sigs) + '</div>';
    }
    if (kind === 'kdj') {
      const m = maOf(S.group);
      const defJ = maDefaultJ(S.group);
      return '<div class="sel-panel">' + hd('KDJ 过滤 · ' + (S.group || ''), '本组独立记忆，默认 J<' + defJ)
        + '<div class="sel-opts"><label class="sel-opt"><input type="checkbox" data-kdj-on="1"'
        + (m.kdjOn ? ' checked' : '') + '><span>启用 KDJ 过滤（J < 上限）</span></label></div>'
        + kdjPresetsHtml(m)
        + '<div class="sel-frow"><label>J 上限</label><input type="number" step="0.5" data-kdj="jMax" value="'
        + esc(m.jMax) + '"></div>'
        + '<div class="sel-hint">缺 J 值即判不通过，不插值、不补 0。'
        + (S.group === '周B1' ? '周线组默认 <b>0</b>（周线 KDJ 小于 0 才有意义）。' : '') + '</div></div>';
    }
    if (kind === 'ma') {
      const m = maOf(S.group);
      return '<div class="sel-panel">' + hd('均线过滤 · ' + (S.group || ''), '本组独立记忆，默认 0.995')
        + '<div class="sel-opts"><label class="sel-opt"><input type="checkbox" data-ma-on="1"'
        + (m.maOn ? ' checked' : '') + '><span>启用均线过滤（白线≥黄线、收盘≥黄线）</span></label></div>'
        + maPresetsHtml(m)
        + '<div class="sel-frow"><span class="sel-fpair"><label>白线 ≥ 黄线 ×</label><input type="number" step="0.001" data-ma="shortOverLong" value="'
        + esc(m.shortOverLong) + '"></span><span class="sel-fpair"><label>收盘 ≥ 黄线 ×</label><input type="number" step="0.001" data-ma="closeOverLong" value="'
        + esc(m.closeOverLong) + '"></span></div>'
        + '<div class="sel-hint">白线＝短期均线 · 黄线＝长期均线（与走势列同源）。默认 0.995（0.5% 容差）；缺值即判不通过。</div></div>';
    }
    if (kind === 'pin') {
      return '<div class="sel-panel">' + hd('单针长短期过滤', 'needle_daily_builder.needle_signals 口径')
        + '<div class="sel-opts"><label class="sel-opt"><input type="checkbox" data-pin-on="1"'
        + (P.pin.on ? ' checked' : '') + '><span>启用长短期 RSV 过滤</span></label></div>'
        + pinPresetsHtml()
        + '<div class="sel-frow"><span class="sel-fpair"><label>长 RSV ≥</label><input type="number" step="1" data-pin="longMin" value="'
        + esc(P.pin.longMin) + '"></span><span class="sel-fpair"><label>短 RSV ≤</label><input type="number" step="1" data-pin="shortMax" value="'
        + esc(P.pin.shortMax) + '"></span></div>'
        + '<div class="sel-hint">长 RSV 衡量大周期低位，短 RSV 衡量短线超卖；缺值判不通过。</div></div>';
    }
    if (kind === 'all') {
      const m = maOf(S.group);
      const sigs = ((d.group_sigs || {})[S.group]) || [];
      const mlKey = P.mainline || 'off';
      const boardsOn = (P.boards || []).filter((x) => x.on !== false).length;
      const boardsAll = (P.boards || []).length;
      return '<div class="sel-panel">'
        + hd('全部筛选 · ' + (S.group || ''), '全局与当前分组条件一站式查看与调整',
          '<button type="button" class="sel-mini" data-act="reset-all">重置全部</button>')
        + '<div class="sel-all-grid">'
        + '<div class="sel-all-sec"><div class="sel-all-title">股票池</div>' + poolPresetsHtml() + poolChecksHtml() + '</div>'
        + '<div class="sel-all-sec"><div class="sel-all-title">流通市值</div>' + mcapControlsHtml() + '</div>'
        + '<div class="sel-all-sec"><div class="sel-all-title">0AMV 主线与角色</div>'
        + '<div class="sel-seg" role="group" aria-label="0AMV 主线筛选">'
        + ML_FILTER_OPTS.map((o) => '<button type="button" class="sel-seg-btn'
          + (mlKey === o.key ? ' on' : '') + '" data-mlopt="' + o.key + '" title="'
          + esc(o.tip) + '">' + esc(o.label) + '</button>').join('') + '</div>'
        + '<div class="sel-hint" style="margin:2px 0 0">基于 amv_mainline_latest.json 主线池，即点即滤。</div></div>'
        + '<div class="sel-all-sec"><div class="sel-all-title"><span>自选板块</span><span class="mut">'
        + boardsOn + ' / ' + boardsAll + ' 项启用</span></div>'
        + '<div class="sel-frow"><label class="sel-opt"><input type="checkbox" data-boardenable="1"'
        + (P.boardOn ? ' checked' : '') + '><span>启用自选板块筛选</span></label>'
        + '<button type="button" class="sel-mini" data-panel="board">管理板块清单</button>'
        + '<button type="button" class="sel-mini" data-act="board-sync">同步收藏</button></div></div>'
        + '<div class="sel-all-sec"><div class="sel-all-title">形态与结构（' + esc(S.group || '') + '）</div>'
        + '<div class="sel-opts">'
        + (ZG_CLEAN_GROUPS.has(S.group)
          ? '<label class="sel-opt"><input type="checkbox" data-zgclean-chk="1"'
            + (P.zgClean !== false ? ' checked' : '') + '><span>精纯公式</span></label>' : '')
        + '<label class="sel-opt"><input type="checkbox" data-ntype-chk="1"'
        + (P.ntype && P.ntype.on ? ' checked' : '') + '><span>N型结构剔破</span></label></div>'
        + (sigs.length > 1 ? sigChecksHtml(sigs) : '') + '</div>'
        + '<div class="sel-all-sec"><div class="sel-all-title">技术指标（' + esc(S.group || '') + ' 独立记忆）</div>'
        + '<div class="sel-frow"><span class="sel-fpair"><label class="sel-opt"><input type="checkbox" data-kdj-on="1"'
        + (m.kdjOn ? ' checked' : '') + '><span>KDJ J &lt;</span></label>'
        + '<input type="number" step="0.5" data-kdj="jMax" value="' + esc(m.jMax) + '"></span>' + kdjPresetsHtml(m) + '</div>'
        + '<div class="sel-frow"><label class="sel-opt"><input type="checkbox" data-ma-on="1"'
        + (m.maOn ? ' checked' : '') + '><span>均线</span></label>'
        + '<span class="sel-fpair"><label>白/黄≥</label><input type="number" step="0.001" data-ma="shortOverLong" value="' + esc(m.shortOverLong) + '"></span>'
        + '<span class="sel-fpair"><label>收/黄≥</label><input type="number" step="0.001" data-ma="closeOverLong" value="' + esc(m.closeOverLong) + '"></span></div>'
        + (S.group === '单针'
          ? '<div class="sel-frow"><label class="sel-opt"><input type="checkbox" data-pin-on="1"'
            + (P.pin.on ? ' checked' : '') + '><span>长短期</span></label>'
            + '<span class="sel-fpair"><label>长≥</label><input type="number" step="1" data-pin="longMin" value="' + esc(P.pin.longMin) + '"></span>'
            + '<span class="sel-fpair"><label>短≤</label><input type="number" step="1" data-pin="shortMax" value="' + esc(P.pin.shortMax) + '"></span></div>' : '')
        + '</div></div></div>';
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
      return '<div class="sel-panel">'
        + hd('选股池 · ' + (pool.date || (S.data || {}).date || '—') + '（' + items.length + ' 只）',
          '最多保留 ' + (pool.keep || 5) + ' 个收盘日快照')
        + '<div class="sel-slots">' + bar + '</div>'
        + '<div class="sel-hint">' + esc(pool.is_current === false
          ? '这是「' + (pool.date || '—') + '」的历史名单（非今日，只读不可移出）；当日名单保留不清零。'
          : '这是当日精筛名单；结果表行尾 ☆ 可随时加票。')
        + '</div><div class="sel-plist">' + list + '</div></div>';
    }
    if (S.panel === 'slots' && S.slotsCtl) return S.slotsCtl.panelHtml();
    return '';
  };

  const paintPanels = () => {
    const html = panelHtml();
    if (S.html.panels !== html) { S.html.panels = html; S.el.panels.innerHTML = html; }
    S.el.panels.hidden = !html;
  };

  return { boardMatches, boardSuggestions, paintBoardSuggestions, paintPanels };
}

export function createPanelActions({
  S, P, maOf, pr, tb, savePrefs, writeMa, armAction, showToast, repaint, repaintSearchOnly, setPanel,
}) {
  const applyMcap = (explicitMin, explicitMax, keepPanel) => {
    const hasExplicit = explicitMin !== undefined || explicitMax !== undefined;
    let loV, hiV;
    if (hasExplicit) {
      loV = explicitMin === '' || explicitMin == null ? NaN : parseFloat(explicitMin);
      hiV = explicitMax === '' || explicitMax == null ? NaN : parseFloat(explicitMax);
    } else {
      const lo = S.el.panels.querySelector('[data-mcap="min"]');
      const hi = S.el.panels.querySelector('[data-mcap="max"]');
      loV = lo ? parseFloat(lo.value) : NaN;
      hiV = hi ? parseFloat(hi.value) : NaN;
    }
    S.mcap = normMcap({ min: isFinite(loV) ? loV : '', max: isFinite(hiV) ? hiV : '' });
    try { localStorage.setItem(LS_MCAP, JSON.stringify(S.mcap)); } catch (e) { /* 忽略 */ }
    P.mcap = { min: S.mcap.min, max: S.mcap.max };
    savePrefs();
    S.el.vp.scrollTop = 0;
    repaint(!!keepPanel);
  };
  S.applyMcap = applyMcap;

  const addBoardItem = (code, name) => {
    const item = { code: String(code || ''), name: String(name || code || ''), on: true };
    if (!item.code && !item.name) return;
    const exists = (P.boards || []).some((x) => (item.code && x.code === item.code) || (!item.code && x.name === item.name));
    if (!exists) P.boards.push(item);
    P.boardOn = true;
    savePrefs(); S.el.vp.scrollTop = 0; repaint();
  };

  const addBoardFromInput = () => {
    const inp = S.el.panels.querySelector('[data-boardadd-inp]');
    const raw = ((inp && inp.value) || '').trim();
    if (!raw) return;
    const hit = pr.boardMatches(raw);
    addBoardItem(hit ? hit.code : '', hit ? hit.name : raw);
    if (!hit) showToast('「' + raw + '」不在二级行业/概念目录里，已按名称加入');
  };

  const clearFilter = (key) => {
    if (key === 'search') { S.query = ''; S.el.vp.scrollTop = 0; repaintSearchOnly(); tb.paintFilterBar(); return; }
    if (key === 'pool') P.pools = POOLS.map((p) => p.key);
    else if (key === 'mcap') { applyMcap('', ''); return; }
    else if (key === 'mainline') P.mainline = 'off';
    else if (key === 'grade') { S.gradeFilter = ''; S.el.vp.scrollTop = 0; repaint(); return; }
    else if (key === 'pconly') { S.pcOnly = false; S.el.vp.scrollTop = 0; repaint(); return; }
    else if (key === 'board') P.boardOn = false;
    else if (key === 'sig') delete P.sigs[S.group];
    else if (key === 'kdj') { writeMa({ kdjOn: false }); S.el.vp.scrollTop = 0; repaint(); return; }
    else if (key === 'ma') { writeMa({ maOn: false }); S.el.vp.scrollTop = 0; repaint(); return; }
    else if (key === 'ntype') P.ntype = { on: false };
    else if (key === 'zgclean') P.zgClean = false;
    else if (key === 'pin') P.pin.on = false;
    savePrefs(); S.el.vp.scrollTop = 0; repaint();
  };

  const resetAllFilters = () => {
    P.pools = POOLS.map((p) => p.key);
    S.mcap = { min: '', max: '' }; P.mcap = { min: '', max: '' };
    try { localStorage.setItem(LS_MCAP, JSON.stringify(S.mcap)); } catch (e) { /* 忽略 */ }
    P.mainline = 'off'; P.boardOn = false; P.ntype = { on: false }; P.pin.on = false; P.zgClean = true;
    delete P.sigs[S.group];
    const mCur = Object.assign({}, maOf(S.group), { kdjOn: false, maOn: false });
    P.maBy = P.maBy || {}; P.maBy[S.group] = mCur;
    if (S.group === 'B1') P.ma = Object.assign({}, P.ma || {}, mCur);
    S.query = ''; S.gradeFilter = ''; S.pcOnly = false; savePrefs(); S.el.vp.scrollTop = 0; repaint();
    showToast('已重置当前筛选条件');
  };

  const handleFilterClick = (t) => {
    const mlBtn = t.closest('[data-mlopt]');
    if (mlBtn) {
      const v = mlBtn.getAttribute('data-mlopt');
      if (v && v !== P.mainline) { P.mainline = v; savePrefs(); S.el.vp.scrollTop = 0; repaint(); }
      return true;
    }
    const grBtn = t.closest('[data-grade]');
    if (grBtn) {
      const gv = grBtn.getAttribute('data-grade') || '';
      const next = (gv && S.gradeFilter === gv) ? '' : gv;
      if (next !== S.gradeFilter) { S.gradeFilter = next; S.el.vp.scrollTop = 0; repaint(); }
      return true;
    }
    const tog = t.closest('[data-toggle]');
    if (tog) {
      const kind = tog.getAttribute('data-toggle');
      if (kind === 'zgclean') { P.zgClean = !(P.zgClean !== false); savePrefs(); S.el.vp.scrollTop = 0; repaint(); return true; }
      if (kind === 'pconly') { S.pcOnly = !S.pcOnly; S.el.vp.scrollTop = 0; repaint(); return true; }
      if (kind === 'ntype') { P.ntype = { on: !(P.ntype && P.ntype.on) }; savePrefs(); S.el.vp.scrollTop = 0; repaint(); return true; }
      if (kind === 'kdj' || kind === 'ma') {
        writeMa({ [kind === 'kdj' ? 'kdjOn' : 'maOn']: !maOf(S.group)[kind === 'kdj' ? 'kdjOn' : 'maOn'] });
        S.el.vp.scrollTop = 0; repaint(); return true;
      }
      if (kind === 'pin') { P.pin.on = !P.pin.on; savePrefs(); S.el.vp.scrollTop = 0; repaint(); return true; }
      if (kind === 'board') {
        if (!(P.boards || []).length) { setPanel('board'); return true; }
        P.boardOn = !P.boardOn; savePrefs(); S.el.vp.scrollTop = 0; repaint(); return true;
      }
    }
    const pan = t.closest('[data-panel]');
    if (pan) { setPanel(pan.getAttribute('data-panel')); return true; }
    const clrF = t.closest('[data-clear-filter]');
    if (clrF) { clearFilter(clrF.getAttribute('data-clear-filter')); return true; }
    const pp = t.closest('[data-pool-preset]');
    if (pp) {
      const arr = POOL_PRESET_MAP[pp.getAttribute('data-pool-preset')];
      if (arr) { P.pools = arr.slice(); savePrefs(); S.el.vp.scrollTop = 0; repaint(); }
      return true;
    }
    const mp = t.closest('[data-mcap-preset]');
    if (mp) {
      const k = mp.getAttribute('data-mcap-preset');
      const mapV = { none: ['', ''], '40-300': ['40', '300'], '50-500': ['50', '500'], '100-': ['100', ''] }[k];
      if (mapV) applyMcap(mapV[0], mapV[1]);
      return true;
    }
    const kp = t.closest('[data-kdj-preset]');
    if (kp) {
      const k = kp.getAttribute('data-kdj-preset');
      if (k === 'default') writeMa({ jMax: maDefaultJ(S.group) });
      else { const v = parseFloat(k); if (isFinite(v)) writeMa({ jMax: v, kdjOn: true }); }
      S.el.vp.scrollTop = 0; repaint(); return true;
    }
    const map = t.closest('[data-ma-preset]');
    if (map) {
      const v = parseFloat(map.getAttribute('data-ma-preset'));
      if (isFinite(v)) { writeMa({ shortOverLong: v, closeOverLong: v, maOn: true }); S.el.vp.scrollTop = 0; repaint(); }
      return true;
    }
    const pinp = t.closest('[data-pin-preset]');
    if (pinp) {
      const [lo, hi] = String(pinp.getAttribute('data-pin-preset') || '').split(',').map(parseFloat);
      if (isFinite(lo) && isFinite(hi)) { P.pin.longMin = lo; P.pin.shortMax = hi; P.pin.on = true; savePrefs(); S.el.vp.scrollTop = 0; repaint(); }
      return true;
    }
    const bpick = t.closest('[data-board-pick-code]');
    if (bpick) { addBoardItem(bpick.getAttribute('data-board-pick-code'), bpick.getAttribute('data-board-pick-name')); return true; }
    const bdel = t.closest('[data-boarddel]');
    if (bdel) {
      armAction(bdel, '×', '确认删？', 'x', () => {
        const i = Number(bdel.getAttribute('data-boarddel'));
        if (!isNaN(i)) P.boards.splice(i, 1);
        if (!P.boards.length) P.boardOn = false;
        savePrefs(); repaint();
      });
      return true;
    }
    const act = t.closest('[data-act]');
    if (!act) return false;
    const a = act.getAttribute('data-act');
    if (a === 'panel-close') { S.panel = ''; S.html.panels = null; pr.paintPanels(); tb.paintFilterBar(); tb.paintTop(); return true; }
    if (a === 'mcap-apply') { applyMcap(); return true; }
    if (a === 'mcap-ge40') { applyMcap((String(S.mcap.min) === '40' && S.mcap.max === '') ? '' : '40', ''); return true; }
    if (a === 'search-clear') { S.query = ''; S.el.vp.scrollTop = 0; repaintSearchOnly(); tb.paintFilterBar(); return true; }
    if (a === 'reset-all') { resetAllFilters(); return true; }
    if (a === 'board-add') { addBoardFromInput(); return true; }
    if (a === 'board-sync') {
      const favs = ((S.opts && S.opts.favorites) || []);
      if (!favs.length) { showToast('自选池里还没有收藏板块（自选池 → 板块组）'); return true; }
      const have = new Set((P.boards || []).map((x) => x.code).filter(Boolean));
      let added = 0;
      favs.forEach((f) => {
        if (f.code && !have.has(f.code)) { P.boards.push({ code: f.code, name: f.name || f.code, on: true }); have.add(f.code); added++; }
      });
      if (added) P.boardOn = true;
      savePrefs(); repaint();
      showToast(added ? ('已同步 ' + added + ' 个板块') : '清单已是最新');
      return true;
    }
    if (a === 'sig-all' || a === 'sig-none') {
      if (a === 'sig-all') delete P.sigs[S.group]; else P.sigs[S.group] = [];
      savePrefs(); S.el.vp.scrollTop = 0; repaint(); return true;
    }
    if (a === 'toggle-lp-watch') {
      S.showLpWatch = !S.showLpWatch; S.el.vp.scrollTop = 0; S.html.regime = null; S.html.empty = null; repaint(true); return true;
    }
    return false;
  };

  const handleFilterChange = (t) => {
    const poolOpt = t.getAttribute('data-poolopt');
    if (poolOpt) {
      const set = new Set(P.pools || []);
      if (t.checked) set.add(poolOpt); else set.delete(poolOpt);
      P.pools = ['mainboard', 'chinext', 'star', 'bse', 'st'].filter((k) => set.has(k));
      savePrefs(); S.el.vp.scrollTop = 0; repaint(); return;
    }
    if (t.getAttribute('data-boardenable')) { P.boardOn = !!t.checked; savePrefs(); S.el.vp.scrollTop = 0; repaint(S.panel === 'board'); return; }
    const bOn = t.getAttribute('data-boardon');
    if (bOn != null) { const i = Number(bOn); if (P.boards[i]) P.boards[i].on = !!t.checked; savePrefs(); repaint(S.panel === 'board'); return; }
    const sigOpt = t.getAttribute('data-sigopt');
    if (sigOpt) {
      const sigs = (((S.data || {}).group_sigs || {})[S.group]) || [];
      const cur = Array.isArray(P.sigs[S.group]) ? P.sigs[S.group].slice() : sigs.map((x) => x.code);
      const idx = cur.indexOf(sigOpt);
      if (t.checked && idx < 0) cur.push(sigOpt);
      if (!t.checked && idx >= 0) cur.splice(idx, 1);
      if (cur.length === sigs.length) delete P.sigs[S.group];
      else P.sigs[S.group] = sigs.map((x) => x.code).filter((c) => cur.indexOf(c) >= 0);
      savePrefs(); S.el.vp.scrollTop = 0; repaint(true); return;
    }
    if (t.getAttribute('data-zgclean-chk')) { P.zgClean = !!t.checked; savePrefs(); S.el.vp.scrollTop = 0; repaint(true); return; }
    if (t.getAttribute('data-ntype-chk')) { P.ntype = { on: !!t.checked }; savePrefs(); S.el.vp.scrollTop = 0; repaint(true); return; }
    if (t.getAttribute('data-kdj-on')) { writeMa({ kdjOn: !!t.checked }); S.el.vp.scrollTop = 0; repaint(); return; }
    if (t.getAttribute('data-ma-on')) { writeMa({ maOn: !!t.checked }); S.el.vp.scrollTop = 0; repaint(); return; }
    const kdjKey = t.getAttribute('data-kdj'), maKey = t.getAttribute('data-ma'), pinKey = t.getAttribute('data-pin');
    if (kdjKey) { const v = parseFloat(t.value); if (isFinite(v)) writeMa({ [kdjKey]: v }); repaint(true); return; }
    if (maKey) { const v = parseFloat(t.value); if (isFinite(v)) writeMa({ [maKey]: v }); repaint(true); return; }
    if (t.getAttribute('data-pin-on')) { P.pin.on = !!t.checked; savePrefs(); S.el.vp.scrollTop = 0; repaint(); return; }
    if (pinKey) { const v = parseFloat(t.value); if (isFinite(v)) P.pin[pinKey] = v; savePrefs(); repaint(true); return; }
    if (t.getAttribute('data-mcap')) applyMcap(undefined, undefined, true);
  };

  const handleFilterKeydown = (ev) => {
    if (ev.key !== 'Enter' || !ev.target || !ev.target.getAttribute) return;
    if (ev.target.getAttribute('data-mcap')) { ev.preventDefault(); applyMcap(); }
    else if (ev.target.hasAttribute('data-boardadd-inp')) { ev.preventDefault(); addBoardFromInput(); }
  };

  return { applyMcap, handleFilterClick, handleFilterChange, handleFilterKeydown };
}
