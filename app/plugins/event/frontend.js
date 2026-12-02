// ============================================================================
// 事件卡 · v0.1.0（2026-11-21，任务书 OH-Works/任务书/2026-11-21_事件时间轴设计.md）
// ----------------------------------------------------------------------------
// 左侧事件列表（240px）+ 右侧**顺序轴**。一条事件一条轴：政策/产业/公司的台阶，
// 跨度以月计，不按真实时间比例排版（任务书 §3.3：稀疏节点按真比例排会浪费半屏）。
//
// 契约（docs/CONTRACT.md §5）：
//   1. 原生 ES module，零 import、零构建；只操作自己的 el；不写全局变量。
//   2. 数据只走 ctx.api.get('/data')；台账归后端读，卡内不拼路径、不重算任何指标。
//   3. 颜色一律 themes.css 语义 token，零裸 hex；**全页无彩色**（任务书 §5.5）：
//      节点类型只用灰阶与填充差异，状态只用点形差异，多空含义不落色。
//   4. 零动画、零图表库（任务书 §3.4）；只有「展开/收起」这一种交互。
//   5. 不声明 refreshEvery：台账是人录的，页面上不需要轮询制造“在动”的错觉。
//
// 交互：点左列表切事件；点轴上的节点展开事实/影响/来源/关联标的（手风琴，一次一个）。
// 关联标的带 data-open-kline 占位（沿用壳的委托，卡内不复刻打开逻辑）。
// ============================================================================

const STYLE_ID = 'event-card-css';
const QUIET_HINT = '安静超过 90 天的事件沉底并标灰——「多久没动静」本身就是判断依据';

const CSS = `
.ev-card{display:grid;grid-template-columns:240px minmax(0,1fr);gap:14px;align-items:start}
@media(max-width:860px){.ev-card{grid-template-columns:1fr}}

/* ---- 左：事件列表 ---- */
.ev-list{background:var(--card2);border-radius:var(--radius-sm);padding:8px;min-width:0}
.ev-list-hd{display:flex;align-items:baseline;justify-content:space-between;gap:8px;
  padding:2px 6px 8px;color:var(--dim);font-size:11px}
.ev-list-hd b{color:var(--fg);font-size:12px;font-weight:600}
.ev-items{display:flex;flex-direction:column;gap:4px}
.ev-item{display:block;width:100%;text-align:left;font-family:inherit;cursor:pointer;
  background:transparent;color:var(--fg);border:1px solid transparent;
  border-left:2px solid transparent;border-radius:var(--radius-sm);padding:6px 7px}
.ev-item:hover{background:var(--card3,var(--card))}
.ev-item.on{background:var(--card);border-color:var(--line);border-left-color:var(--fg-strong)}
.ev-item.quiet{opacity:.5}
.ev-item.quiet.on{opacity:.8}
.ev-item-top{display:flex;align-items:flex-start;gap:6px}
.ev-item-name{flex:1 1 auto;min-width:0;font-size:12.5px;line-height:1.35}
.ev-item-sub{display:block;margin-top:3px;color:var(--dim);font-size:10.5px;
  font-variant-numeric:tabular-nums;line-height:1.4}
.ev-sdot{flex:0 0 auto;width:7px;height:7px;margin-top:4px;border-radius:50%;
  border:1px solid var(--dim);background:transparent;box-sizing:border-box}
.ev-sdot.s-ferment{background:var(--fg-strong);border-color:var(--fg-strong)}
.ev-sdot.s-landed{background:var(--dim);border-color:var(--dim)}
.ev-sdot.s-faded{background:transparent;border-color:var(--line)}
.ev-sdot.s-watch{background:transparent;border-color:var(--dim);border-style:dashed}
.ev-legend{margin-top:8px;padding:6px 6px 2px;border-top:1px solid var(--line-soft);
  color:var(--dim);font-size:10px;line-height:1.7}
.ev-legend i{display:inline-block;vertical-align:middle;margin-right:4px}
.ev-legend .sp{display:inline-block;width:10px}

/* ---- 右：顺序轴 ---- */
.ev-main{min-width:0}
.ev-head{padding:0 2px 10px;border-bottom:1px solid var(--line-soft)}
.ev-name{font-size:16px;font-weight:700;color:var(--fg-strong)}
.ev-topic{display:inline-block;margin-left:8px;padding:0 6px;border-radius:var(--radius-sm);
  border:1px solid var(--line);color:var(--dim);font-size:10.5px;line-height:1.6;vertical-align:2px}
.ev-meta{margin-top:6px;color:var(--dim);font-size:11.5px;font-variant-numeric:tabular-nums;line-height:1.6}
.ev-concl{margin-top:6px;font-size:12px;line-height:1.65;color:var(--fg)}
.ev-warn{margin-top:8px;padding:5px 8px;border-radius:var(--radius-sm);
  background:var(--card2);color:var(--dim);font-size:10.5px;line-height:1.6}
.ev-flow{margin-top:12px;display:flex;flex-direction:column}

.ev-node{display:grid;grid-template-columns:16px 88px minmax(0,1fr);gap:10px;
  align-items:start;cursor:pointer;border-radius:var(--radius-sm);padding:3px 4px 3px 0}
.ev-node:hover{background:var(--card2)}
.ev-node:focus-visible{outline:1px solid var(--dim);outline-offset:1px}
.ev-dot{justify-self:center;width:10px;height:10px;margin-top:5px;border-radius:50%;
  box-sizing:border-box;border:1px solid var(--fg-strong)}
.ev-dot.t-policy{background:var(--fg-strong)}
.ev-dot.t-industry{background:linear-gradient(90deg,var(--fg-strong) 0 50%,transparent 50% 100%)}
.ev-dot.t-company{background:transparent}
.ev-dot.t-market{width:6px;height:6px;margin-top:7px;background:var(--dim);
  border-color:var(--dim);border-radius:50%}
.ev-dot.t-unknown{background:transparent;border-style:dashed;border-color:var(--dim)}
.ev-date{color:var(--fg);font-size:11.5px;font-variant-numeric:tabular-nums;line-height:1.6;
  padding-top:2px;white-space:nowrap}
.ev-date .m{padding:0 3px;margin-left:2px;border:1px solid var(--line);border-radius:3px;
  color:var(--dim);font-size:9px}
.ev-ti{display:flex;align-items:baseline;gap:6px;min-width:0}
.ev-ty{flex:0 0 auto;color:var(--dim);font-size:10px}
.ev-title{color:var(--fg);font-size:12.5px;line-height:1.55}
.ev-node.on .ev-title{color:var(--fg-strong);font-weight:600}

.ev-detail{margin:2px 0 4px 26px;padding:8px 10px;border-left:1px solid var(--line);
  background:var(--card2);border-radius:0 var(--radius-sm) var(--radius-sm) 0}
.ev-detail .row{display:grid;grid-template-columns:38px minmax(0,1fr);gap:8px;
  font-size:11.5px;line-height:1.7;padding:2px 0}
.ev-detail .k{color:var(--dim)}
.ev-detail .v{color:var(--fg);word-break:break-word}
.ev-detail .v.tgt{display:flex;flex-wrap:wrap;gap:4px 12px}
.ev-tgt{display:inline-flex;gap:5px;align-items:baseline;font-size:11.5px}
.ev-tgt .cd{color:var(--dim);font-variant-numeric:tabular-nums}
.ev-tgt .rl{color:var(--dim);font-size:10.5px}
.ev-tgt[data-open-kline]{cursor:pointer}
.ev-tgt[data-open-kline]:hover{text-decoration:underline}
.ev-tgt.plain{color:var(--fg)}

.ev-gap{display:grid;grid-template-columns:16px 88px minmax(0,1fr);gap:10px;
  height:32px;align-items:center}
.ev-gap-line{justify-self:center;width:1px;height:100%;background:var(--line)}
.ev-gap-txt{grid-column:3;color:var(--dim);font-size:10.5px;font-variant-numeric:tabular-nums}
.ev-foot{margin-top:12px;padding-top:8px;border-top:1px solid var(--line-soft);
  color:var(--dim);font-size:10.5px;line-height:1.8}
.ev-empty{padding:28px 8px;color:var(--dim);font-size:12px;line-height:1.8;word-break:break-all}
`;

const esc = (s) => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

// 值域 → ASCII 类名（台账四值原样展示，只借类名选样式）
const ST_CLS = { '发酵中': 's-ferment', '已落地': 's-landed', '已消退': 's-faded', '待观察': 's-watch' };
const TY_CLS = { '政策': 't-policy', '产业': 't-industry', '公司': 't-company', '盘面': 't-market' };

const num = (v) => (v == null || !Number.isFinite(Number(v)) ? '—' : String(Number(v)));

function agoText(days) {
  const n = Number(days);
  if (!Number.isFinite(n)) return '距今 —';
  if (n < 0) return '日期在未来';
  return n === 0 ? '今天' : '距今 ' + n + ' 天';
}

function spanText(ev) {
  if (ev.span_days == null) return '跨度 —';
  const approx = ev.start_precision !== 'day' || ev.last_precision !== 'day';
  return '跨度 ' + (approx ? '约 ' : '') + ev.span_days + ' 天';
}

function gapText(n) {
  if (n.gap_days == null) return '';
  return '间隔 ' + (n.gap_approx ? '约 ' : '') + n.gap_days + ' 天'
    + (n.gap_approx ? '（相邻节点有月精度，按当月 1 日相减）' : '');
}

function dateHtml(raw, precision) {
  return esc(raw) + (precision === 'month' ? '<span class="m" title="日期精度只到月">月</span>' : '');
}

function targetsHtml(ev) {
  const list = ev.targets || [];
  if (!list.length) return '<span class="k">—</span>';
  return list.map((t) => {
    const playable = /^[0236]\d{5}$/.test(t.code) || /^\d{6}\.(SH|SZ|BJ)$/.test(t.code);
    const label = esc(t.name || t.code);
    const code = t.code ? '<span class="cd">' + esc(t.code) + '</span>' : '';
    const role = t.role ? '<span class="rl">' + esc(t.role) + '</span>' : '';
    if (playable) {
      return '<span class="ev-tgt" data-open-kline="' + esc(t.code) + '" data-open-name="'
        + esc(t.name) + '" title="打开 K 线">' + label + code + role + '</span>';
    }
    return '<span class="ev-tgt plain" title="无 A 股代码">' + label + code + role + '</span>';
  }).join('');
}

function nodeHtml(n, i) {
  const ty = esc(n.type || '—');
  const tcls = TY_CLS[n.type] || 't-unknown';
  const rows = [
    ['事实', n.fact],
    ['影响', n.impact],
    ['来源', n.source],
    ['备注', n.note],
  ].filter((r) => r[1]);
  const detail = rows.map((r) => '<div class="row"><span class="k">' + r[0] + '</span><span class="v">'
    + esc(r[1]) + '</span></div>').join('')
    + '<div class="row"><span class="k">关联标的</span><span class="v tgt" data-k="tgt"></span></div>';
  return '<div class="ev-node" data-i="' + i + '" role="button" tabindex="0" aria-expanded="false">'
    + '<span class="ev-dot ' + tcls + '"></span>'
    + '<span class="ev-date">' + dateHtml(n.date, n.precision) + '</span>'
    + '<span class="ev-ti"><span class="ev-ty">' + ty + '</span>'
    + '<span class="ev-title">' + esc(n.title) + '</span></span>'
    + '</div>'
    + '<div class="ev-detail" data-d="' + i + '" hidden>' + detail + '</div>';
}

export default {
  cards: [{
    id: 'event.main',
    title: '事件',
    slot: 'main',
    order: 17,

    async mount(el, ctx) {
      if (!document.getElementById(STYLE_ID)) {
        const st = document.createElement('style');
        st.id = STYLE_ID;
        st.textContent = CSS;
        document.head.append(st);
      }
      const root = document.createElement('div');
      root.className = 'ev-card';
      root.innerHTML = '<div class="ev-list" data-k="side"></div>'
        + '<div class="ev-main" data-k="main"></div>';
      el.textContent = '';
      el.append(root);

      const $side = root.querySelector('[data-k="side"]');
      const $main = root.querySelector('[data-k="main"]');
      const S = { data: null, sel: null, open: null };

      let data;
      try {
        data = await ctx.api.get('/data');
      } catch (err) {
        const detail = (err && err.payload && err.payload.detail) || (err && err.message) || err;
        $main.innerHTML = '<div class="ev-empty"><b>事件台账不可用</b><br>' + esc(detail) + '</div>';
        $side.innerHTML = '';
        return;
      }
      S.data = data || {};
      const events = Array.isArray(S.data.events) ? S.data.events : [];

      function renderSide() {
        if (!events.length) {
          $side.innerHTML = '<div class="ev-list-hd"><b>事件</b><span>0</span></div>'
            + '<div class="ev-empty">台账目录里还没有事件。<br>唯一源：'
            + esc(S.data.dir || '') + '</div>';
          return;
        }
        const rows = events.map((ev) => {
          const on = ev.id === S.sel ? ' on' : '';
          const quiet = ev.quiet ? ' quiet' : '';
          const quietChip = ev.quiet ? '<span title="' + esc(QUIET_HINT) + '">安静</span> · ' : '';
          return '<button type="button" class="ev-item' + on + quiet + '" data-id="' + esc(ev.id) + '">'
            + '<span class="ev-item-top"><span class="ev-item-name">' + esc(ev.name) + '</span>'
            + '<i class="ev-sdot ' + (ST_CLS[ev.status] || '') + '" title="' + esc(ev.status || '—') + '"></i>'
            + '</span>'
            + '<span class="ev-item-sub">最近 ' + esc(ev.last || '—') + ' · ' + agoText(ev.days_ago)
            + ' · ' + num(ev.node_count) + ' 节点</span>'
            + '<span class="ev-item-sub">' + quietChip + esc(ev.topic || '') + '</span>'
            + '</button>';
        }).join('');
        $side.innerHTML = '<div class="ev-list-hd"><b>事件</b><span>' + events.length + ' 条 · 安静 '
          + num(S.data.quiet_count) + '</span></div>'
          + '<div class="ev-items" data-k="items">' + rows + '</div>'
          + '<div class="ev-legend">'
          + '<div><i class="ev-sdot s-ferment"></i>发酵中<i class="sp"></i>'
          + '<i class="ev-sdot s-landed"></i>已落地</div>'
          + '<div><i class="ev-sdot s-faded"></i>已消退<i class="sp"></i>'
          + '<i class="ev-sdot s-watch"></i>待观察</div>'
          + '<div>' + esc(QUIET_HINT) + '。</div>'
          + '</div>';
        const items = $side.querySelectorAll('.ev-item');
        for (let i = 0; i < items.length; i++) {
          items[i].addEventListener('click', () => {
            S.sel = items[i].getAttribute('data-id');
            S.open = null;
            renderSide();
            renderMain();
          });
        }
      }

      function renderMain() {
        const ev = events.find((e) => e.id === S.sel);
        if (!ev) {
          $main.innerHTML = '<div class="ev-empty">左侧选一条事件。</div>';
          return;
        }
        const warn = (S.data.warnings || []).length
          ? '<div class="ev-warn">台账校验：' + S.data.warnings.length + ' 条提示 —— '
            + esc(S.data.warnings.slice(0, 3).join('；')) + '</div>'
          : '';
        const nodes = ev.nodes || [];
        const flow = nodes.map((n, i) => {
          const gap = i === 0 ? '' : '<div class="ev-gap"><span class="ev-gap-line"></span>'
            + '<span class="ev-gap-txt">' + esc(gapText(n)) + '</span></div>';
          return gap + nodeHtml(n, i);
        }).join('');
        $main.innerHTML = '<div class="ev-head">'
          + '<div><span class="ev-name">' + esc(ev.name) + '</span>'
          + (ev.topic ? '<span class="ev-topic">' + esc(ev.topic) + '</span>' : '') + '</div>'
          + '<div class="ev-meta">' + esc(ev.start || '—') + ' → ' + esc(ev.last || '—')
          + ' · ' + spanText(ev) + ' · ' + num(ev.node_count) + ' 节点 · '
          + agoText(ev.days_ago) + ' · 状态 ' + esc(ev.status || '—') + '</div>'
          + (ev.conclusion ? '<div class="ev-concl">' + esc(ev.conclusion) + '</div>' : '')
          + warn
          + '</div>'
          + '<div class="ev-flow">' + (flow || '<div class="ev-empty">这条事件还没有节点。</div>') + '</div>'
          + '<div class="ev-foot">节点圆点只表类型：● 政策 / ◐ 产业 / ○ 公司 / · 盘面；灰阶与填充差异，'
          + '不表多空。间隔 = 相邻节点日历天差（月精度节点按当月 1 日相减，标「约」）。'
          + '「距今」按 ' + esc(S.data.today || '今天') + ' 计，不取台账里的录入日期。</div>';

        const body = $main.querySelector('.ev-flow');
        const nodeEls = body.querySelectorAll('.ev-node');
        for (let i = 0; i < nodeEls.length; i++) {
          const n = nodeEls[i];
          const toggle = () => {
            const idx = Number(n.getAttribute('data-i'));
            S.open = S.open === idx ? null : idx;
            syncOpen();
          };
          n.addEventListener('click', toggle);
          n.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
              e.preventDefault();
              toggle();
            }
          });
        }
        // 关联标的是**事件级**（台账 §2.1），节点展开时同一份，不按节点伪造归属
        const tgts = $main.querySelectorAll('[data-k="tgt"]');
        for (let i = 0; i < tgts.length; i++) tgts[i].innerHTML = targetsHtml(ev);
        syncOpen();
      }

      function syncOpen() {
        const nodes = $main.querySelectorAll('.ev-node');
        const details = $main.querySelectorAll('.ev-detail');
        for (let i = 0; i < nodes.length; i++) {
          const on = Number(nodes[i].getAttribute('data-i')) === S.open;
          nodes[i].classList.toggle('on', on);
          nodes[i].setAttribute('aria-expanded', on ? 'true' : 'false');
        }
        for (let i = 0; i < details.length; i++) {
          details[i].hidden = Number(details[i].getAttribute('data-d')) !== S.open;
        }
      }

      S.sel = events.length ? events[0].id : null;
      renderSide();
      renderMain();
    },
  }],
};
