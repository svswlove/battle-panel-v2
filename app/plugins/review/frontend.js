// ============================================================================
// 复盘卡片 · 前端（docs/task_R3_concept_review.md，0.1.0 → 0.2.0）
// ----------------------------------------------------------------------------
// 行为基准 = 旧复盘 Tab（engine/web/index.html 8014 行 renderReviewMd 起）：
//   旧端降级链「图表模板 → 纸面 → v6 深色」是**自动**回退；本卡把它做成**显式三视图**
//   （图表 / 纸面 / 文档），每条视图仍保留同一条自动降级链，任一级取数失败即往下走一级：
//     · 图表：GET /api/review_chart.json → window.RVC.render(D, mount, mode)
//       （组件库 = 已收编至插件内 /plugins/review/frontend/vendor/review_chart.js，懒加载一次）
//       ok!==true / 缺 head+meta / 组件库不可用 / 渲染抛错 → 回退纸面
//     · 纸面：GET /api/review.md?paper=1 → paper:true 且未降级且有正文才算成功
//       （服务端派生 CSS 只作用于 `#panel-review .rv-paper`，故本卡把 root.id 设为
//        panel-review，与旧页容器同名；CSS 由本卡注入，卸载时移除）
//       → 失败回退 v6
//     · 文档 v6：GET /api/review.md?theme=<当前主题> → 正文 HTML + 图表插槽
//       （旧 7897 的 blockquote 成对转换逐字搬入：⚠→warning，💡/📊→highlight）
//   档位（简报 / 完整）沿用旧键 localStorage panel_rv_mode；缺省 brief。
//
// 主题：v6 与图表模板跟 document.documentElement 的 data-theme 走（themes.css 语义 token），
//   主题变化时清签名重取一次（旧端 MutationObserver 同口径）；纸面配色按旧端设计**固定**
//   （report-builder 暖白纸，不随主题变），故主题切换不动纸面视图。
//
// 端点（review 插件 mount=root，路径与旧端同名，故用绝对 /api/ 前缀）：
//   GET /api/review.md?theme=&date=     → v6 10 键
//   GET /api/review.md?paper=1          → 14 键（含 paper/masthead/css/footer）
//   GET /api/review_chart.json          → 图表模板 RV_DATA
//
// 契约（docs/CONTRACT.md §5）：
//   1. 原生 ES module，零 import、零构建；只操作自己的 root。
//   2. 只走 ctx.api.get；样式表从旧页逐字搬入（含旧页既有 --judge-* 暖橙三值），
//      本卡自有骨架一律 themes.css 语义 token。
//   3. 骨架只建一次，内容走字符串比对（内容没变不写 DOM，防闪）。
//   4. 不声明 refreshEvery（复盘 MD 日频）；保留 refresh() 占位 + 卡头手动刷新。
//   5. 个股名只带 data-kname / data-open-kline 占位，点击行为由旧页桥接接管。
// ============================================================================


import { esc, errText } from '/web/shared/format.js';
import { STYLE_ID, ensureReviewCss } from './frontend/css.js';
import {
  guideHtml, lsGetMode, lsSetMode, curTheme, chartsHtml,
  toplineHtml as topline, injectPaperCss, sixCard, fallbackHeadline, sixTempBar,
} from './frontend/views.js';

const STYLE_ID = 'review-card-css';
const PAPER_CSS_ID = 'review-paper-css';
const LS_MODE = 'panel_rv_mode';        // 与旧页同键：简报 / 完整
const RVC_SRC = '/plugins/review/frontend/vendor/review_chart.js';
// 2026-11-15（标注 N93 主人）：删「图表」视图——有效信息太少。默认落在「纸面」。
//   chart 的渲染函数与组件库懒加载代码保留（无入口不执行），仅从视图表与默认值里拿掉。
const VIEWS = [['paper', '纸面'], ['doc', '文档'], ['six', '六格']];

// ---------------------------------------------------------------- 表格个股名后处理
// 口径逐条照旧页 `kTsPlayable` + `wireReviewTableKNames`（engine/web/index.html）：
//   · 带市场后缀（.SH/.SZ/.BJ）→ 可跳；裸 6 位码仅当首位 ∈ {0,2,3,5,6,9}；
//   · 情形 A：本格是纯代码、相邻格是名称（含中文）→ 名称格变可点；
//   · 情形 B：名称与代码同格（`药明康德 603259`）→ 同格剥离代码。
// 差异：旧页挂 onclick 直调 KLineApp；本卡在 iframe 里，改成 data-open-kline 占位，
//   由 shell 的捕获阶段委托发 postMessage 给父页（R5 桥），**不在卡内复刻打开逻辑**。
function kTsPlayable(ts) {
  const s = (ts === null || ts === undefined) ? '' : String(ts).trim();
  if (!s) return false;
  if (/^\d{6}\.(SH|SZ|BJ)$/.test(s)) return true;
  return /^[023569]\d{5}$/.test(s);
}

function wireTableKNames(scope) {
  if (!scope || !scope.querySelectorAll) return 0;
  const hasCn = (s) => /[\u4e00-\u9fa5]/.test(s);
  let n = 0;
  scope.querySelectorAll('table tr').forEach((tr) => {
    const tds = Array.from(tr.children).filter((td) => td.tagName === 'TD');
    if (!tds.length) return;
    const codeAt = {};
    tds.forEach((td, i) => {
      if (td.classList.contains('k-name')) return;
      const t = (td.textContent || '').trim();
      if (kTsPlayable(t)) codeAt[i] = t;
    });
    tds.forEach((td, i) => {
      if (td.classList.contains('k-name')) return;         // 幂等：已转过
      if (td.querySelector('.k-name')) return;
      const raw = (td.textContent || '').trim();
      if (!raw) return;
      if (codeAt[i]) {
        // 情形 A：纯代码格 → 找相邻含中文的名称格
        const nb = [i + 1, i - 1].map((j) => tds[j]).filter(Boolean);
        const nmTd = nb.find((x) => !x.classList.contains('k-name')
          && !x.querySelector('.k-name') && hasCn((x.textContent || '').trim()));
        if (nmTd) {
          const nmTxt = (nmTd.textContent || '').trim();
          nmTd.innerHTML = '';
          nmTd.append(makeKName(nmTxt, codeAt[i]));
          n += 1;
        }
        return;
      }
      // 情形 B：名称 + 代码同格
      const m = raw.match(/(?:^|\s)(\d{6}(?:\.[A-Z]{2})?)(?:\s|$)/);
      if (!m) return;
      const code = m[1];
      if (!kTsPlayable(code)) return;
      const name = raw.replace(m[0], ' ').trim();
      if (!name) return;
      td.innerHTML = '';
      td.append(makeKName(name, code));
      n += 1;
    });
  });
  return n;
}

function makeKName(name, code) {
  const span = document.createElement('span');
  span.className = 'k-name';
  span.setAttribute('data-open-kline', code);
  span.setAttribute('data-open-name', name);
  span.setAttribute('title', code);
  span.textContent = name;
  return span;
}


const CSS_INLINE_COLOR = [
  "#panel-review .rv-md span[style*=\"#c0392b\"] { color:#FF6B6B !important; }",
  "#panel-review .rv-md span[style*=\"#d9a62e\"] { color:var(--rv-amber) !important; }",
  "#panel-review .rv-md span[style*=\"#4A6B4A\"] { color:var(--down) !important; }",
  "#panel-review .rv-md span[style*=\"#888\"] { color:var(--rv-ink3) !important; }",
  "#panel-review .rv-md span[style*=\"#bbb\"] { color:var(--rv-ink3) !important; }",
];
ensureReviewCss(CSS_INLINE_COLOR);

// 旧 7897：blockquote 语义与 md2html 同口径（⚠=warning，💡/📊=highlight）。
function convertBlockquotes(html) {
  return String(html || '').replace(/<blockquote>\s*<p>(⚠|💡|📊)([\s\S]*?)<\/blockquote>/g,
    (m, mark, rest) => {
      const cls = mark === '⚠' ? 'warning' : 'highlight';
      return '<div class="' + cls + '"><p>' + mark + rest + '</div>';
    });
}

const RVC_TIMEOUT_MS = 3000;
let rvcPromise = null;
function loadRvc() {
  if (typeof window !== 'undefined' && window.RVC) return Promise.resolve(window.RVC);
  if (rvcPromise) return rvcPromise;
  rvcPromise = new Promise((resolve) => {
    if (typeof document === 'undefined') { resolve(null); return; }
    let settled = false;
    const done = () => {
      if (settled) return;
      settled = true;
      resolve((typeof window !== 'undefined' && window.RVC) ? window.RVC : null);
    };
    const timer = setTimeout(done, RVC_TIMEOUT_MS);
    const finish = () => { clearTimeout(timer); done(); };
    const exist = document.getElementById('review-chart-lib');
    if (exist) {
      exist.addEventListener('load', finish);
      exist.addEventListener('error', finish);
      return;
    }
    const s = document.createElement('script');
    s.id = 'review-chart-lib';
    s.src = RVC_SRC;
    s.async = true;
    s.addEventListener('load', finish);
    s.addEventListener('error', finish);
    document.head.appendChild(s);
  });
  return rvcPromise;
}

// ---------------------------------------------------------------- 卡片
export default {
  cards: [{
    id: 'review.main',
    title: '每日复盘',
    slot: 'main',
    order: 60,

    async mount(root, ctx) {
      root.textContent = '';
      const api = ctx.api;
      // 卡间跳转（板块页顶部 → 复盘六格明细）：args.view 决定初始视图
      const argView = (ctx && ctx.card && ctx.card.args && ctx.card.args.view) || '';
      const argCell = (ctx && ctx.card && ctx.card.args && ctx.card.args.cell) || '';
      // 可选日期覆盖（args.date 或 URL ?sixdate=）：仅影响六格取数，便于回看/验收；默认跟复盘日
      let urlSixDate = '';
      try { urlSixDate = new URLSearchParams(location.search).get('sixdate') || ''; } catch (e) { /* ignore */ }
      const argDate = (ctx && ctx.card && ctx.card.args && ctx.card.args.date) || urlSixDate || '';
      const initView = ['paper', 'doc', 'six'].indexOf(argView) >= 0 ? argView : 'paper';
      const S = {
        alive: true,
        loading: false,
        view: initView,           // chart | paper | doc | six
        sixFocus: argCell,       // 跳转定位（板块页点哪格，就在六格视图里描边哪张卡）
        sixDate: argDate,        // 六格取数日期覆盖（空 = 跟复盘卡当前归属日）
        mode: lsGetMode(),       // brief | full（仅图表视图）
        data: null,
        html: Object.create(null),
        rvc: null,
        el: {},
        themeObs: null,
      };
      this._rv = S;

      const div = (cls, text) => {
        const d = document.createElement('div');
        if (cls) d.className = cls;
        if (text != null) d.textContent = text;
        return d;
      };

      const wrap = div('rv-card-root');
      // 纸面 CSS 与旧页样式都挂在 #panel-review 下：卡内再套一层同名容器承接作用域，
      // 旧页样式原样生效，且**不改 shell 的 host 元素**（宿主属性归 shell）。
      wrap.id = 'panel-review';
      const head = div('rv-card-hd');
      const vtabs = div('rv-vtabs');
      const modeBar = div('rv-vtabs');
      const gap = div('rv-sp-gap');
      const btnReload = document.createElement('button');
      btnReload.type = 'button';
      btnReload.className = 'rv-btn';
      btnReload.textContent = '刷新';
      btnReload.addEventListener('click', () => { load(true); });
      head.append(vtabs, modeBar, gap, btnReload);

      const status = div('rv-err');
      status.hidden = true;
      const note = div('rv-note-line');
      note.hidden = true;
      const body = div('rv-card-body');
      const foot = div('rv-src-foot', '数据源：/api/review.md?paper=1（纸面）· '
        + '/api/review.md?theme=（文档 v6）· /api/review_six.json（六格）。'
        + '本卡只读，零写盘；个股名只带 data-kname 占位，点击由旧页桥接接管。');

      wrap.append(head, status, note, body, foot);
      root.append(wrap);
      S.el = { head, vtabs, modeBar, status, note, body };

      const setHtml = (el, html, key) => {
        if (!el) return;
        if (S.html[key] === html) return;
        S.html[key] = html;
        el.innerHTML = html;
        // 表格里的个股名/代码 → data-open-kline 占位（旧页 wireReviewTableKNames 同口径）。
        // 放这里而不是每个 render 末尾：三条视图（图表/纸面/文档）的表格都经此写入，一处覆盖。
        try { wireTableKNames(el); } catch (e) { /* 后处理失败不阻断正文 */ }
      };
      const setStatus = (text) => {
        const el = S.el.status;
        if (!el) return;
        if (!text) { el.hidden = true; el.textContent = ''; return; }
        el.hidden = false;
        el.textContent = text;
      };
      const setNote = (text) => {
        const el = S.el.note;
        if (!el) return;
        if (!text) { el.hidden = true; el.textContent = ''; return; }
        el.hidden = false;
        el.textContent = text;
      };

      const renderHead = () => {
        setHtml(S.el.vtabs, VIEWS.map(([k, label]) =>
          '<button type="button" class="rv-vpill' + (S.view === k ? ' active' : '') + '" data-rvview="' + k
          + '" role="tab" aria-selected="' + (S.view === k ? 'true' : 'false') + '">' + label + '</button>').join(''),
        'vtabs');
        // 档位切换只对图表视图有意义（旧 rvModeBar 同口径）
        if (S.view !== 'chart') {
          setHtml(S.el.modeBar, '', 'modebar');
          S.el.modeBar.style.display = 'none';
          return;
        }
        S.el.modeBar.style.display = '';
        setHtml(S.el.modeBar, '<span class="src">视图</span>'
          + '<button type="button" class="rv-mode-btn' + (S.mode === 'brief' ? ' on' : '')
          + '" data-rvmode="brief">简报</button>'
          + '<button type="button" class="rv-mode-btn' + (S.mode === 'full' ? ' on' : '')
          + '" data-rvmode="full">完整</button>'
          + '<span class="src">简报=默认 6 块，其余收进「全窗明细」折叠；完整=全展开</span>', 'modebar');
      };


      // ---- 视图 1：图表模板 ----
      const renderChart = async () => {
        let d = null;
        try {
          const j = await api.get('/api/review_chart.json');
          if (j && j.ok === true && j.head && j.meta) d = j;
        } catch (e) { /* 装配失败 → 下走纸面 */ }
        if (!d) return { ok: false, why: '图表数据不可用' };
        const rvc = await loadRvc();
        if (!rvc) return { ok: false, why: '图表组件库未加载' };
        S.rvc = rvc;
        S.data = d;
        const key = [d.file || '', d.mtime_ns || '', (d.meta && d.meta.trade_date) || '',
          (d.meta && (d.meta.miss || []).length) || 0, S.mode].join('|');
        if (S.html['chart-key'] === key && body.querySelector('.rv-root')) return { ok: true };
        S.html['chart-key'] = key;
        const miss = (d.meta && d.meta.miss) || [];
        const missTip = miss.length
          ? '<span class="warn" title="' + esc(miss.join('；')) + '">⚠ ' + miss.length
            + ' 段数据源未对齐（悬停看明细）</span>'
          : '';
        setHtml(S.el.body, topline(d, '图表模板') + missTip + '<div id="rvChartMount"></div>', 'chart');
        const mount = body.querySelector('#rvChartMount');
        if (!mount) return { ok: false, why: '图表挂载点缺失' };
        try {
          rvc.render(d, mount, S.mode);
        } catch (e) {
          return { ok: false, why: '图表渲染失败：' + errText(e) };
        }
        setNote('');
        return { ok: true };
      };

      // ---- 视图 2：纸面（report-builder 暖白纸，配色固定不随主题） ----


      const renderPaper = async () => {
        let p = null;
        try {
          const j = await api.get('/api/review.md?paper=1');
          if (j && j.paper === true && !j.degraded && j.html) p = j;
        } catch (e) { /* 纸面不可用 → 下走 v6 */ }
        if (!p) return { ok: false, why: '纸面版不可用' };
        S.data = p;
        injectPaperCss(p.css || '');
        const key = [p.file || '', p.mtime_ns || '', (p.html || '').length, (p.css || '').length, 'paper'].join('|');
        if (S.html['paper-key'] === key && body.querySelector('.rv-paper')) return { ok: true };
        S.html['paper-key'] = key;
        setHtml(S.el.body, topline(p, '纸面')
          + '<div class="rv-paper"><div class="sheet">' + (p.masthead || '')
          + '<main class="doc">' + (p.html || '') + '</main>' + (p.footer || '') + '</div></div>', 'paper');
        setNote('');
        return { ok: true };
      };

      // ---- 视图 3：文档 v6（深色正文，跟主题） ----
      const renderDoc = async () => {
        const theme = curTheme();
        let d = null;
        try {
          d = await api.get('/api/review.md?theme=' + encodeURIComponent(theme));
        } catch (e) {
          const st = e && e.status;
          const payload = (e && e.payload) || {};
          // 缺 MD 不再甩一行裸报错：后端 detail 已含「缺什么 / 放哪里 / 怎么生成」，这里转成引导卡
          setNote('');
          setHtml(S.el.body, guideHtml(st === 404 ? '复盘 MD 缺失' : '复盘暂不可用',
            payload.detail || errText(e),
            '面板只读夏天-activity/每日复盘/，不会自己造文件；补齐后点右上「刷新」即可。'
            + (st ? '（HTTP ' + st + '）' : '')), 'doc-miss');
          return { ok: true };
        }
        if (!d) return { ok: false, why: '文档数据为空' };
        S.data = d;
        const html = convertBlockquotes(d.html || '');
        const key = [d.file || '', d.mtime_ns || '', html.length, theme].join('|');
        if (S.html['doc-key'] === key && body.querySelector('.rv-md')) return { ok: true };
        S.html['doc-key'] = key;
        const degradedHtml = d.degraded
          ? '<div class="warning"><p>⚠ 复盘渲染降级：' + esc(d.error || '渲染失败')
            + '（显示上一份成功内容）</p></div>'
          : '';
        setHtml(S.el.body, topline(d, '文档 v6') + degradedHtml
          + '<div class="rv-md">' + html + chartsHtml(d.charts) + '</div>', 'doc');
        setNote('');
        return { ok: true };
      };

      // ---- 视图 4：六格（卡片式，规格 v2） ----
      // 数据只读 GET /api/review_six.json（与板块页顶部同一份 JSON）；本视图不重算任何口径。


      const renderSix = async () => {
        // 「日期回看沿用复盘卡现有逻辑」：默认跟复盘卡归属日；可用 args.date / ?sixdate= 覆盖（回看/验收）。
        const want = S.sixDate || (S.data && (S.data.date || (S.data.meta || {}).trade_date)) || null;
        let d = null;
        let usedWant = false;
        let detail = '';
        try {
          d = await api.get('/api/review_six.json' + (want ? '?date=' + encodeURIComponent(want) : ''));
          usedWant = !!want;
        } catch (e) {
          detail = ((e && e.payload) || {}).detail || errText(e);
          if (want) {
            try { d = await api.get('/api/review_six.json'); } catch (e2) {
              d = null;
              detail = ((e2 && e2.payload) || {}).detail || errText(e2) || detail;
            }
          }
        }
        if (!d) {
          // 缺产物不再只闪一行「先跑 tools/review_six_build.py」：直接给引导卡（话术由后端 detail 统一）
          setStatus('');
          setNote('');
          setHtml(S.el.body, guideHtml('六格产物没生成', detail,
            '六格只读 data/panel 下的产物，面板不自己算、也不拿旧日期顶替；生成后点右上「刷新」。'),
            'six-miss');
          return { ok: true };
        }
        const meta = d.meta || {};
        const key = [meta.target_date, (d.cells || []).length, meta.generated_at || ''].join('|');
        if (S.html['six-key'] === key && body.querySelector('.rv-six')) return { ok: true };
        S.html['six-key'] = key;
        const srcNames = Object.keys(meta.sources || {}).join(' / ');
        // 口径说明（2026-11-20）：产物带了 meta.caliber_note（非 AMV 口径跑出来的六格）就以它为准，
        // 并明标「非 AMV 口径」——阈值是按 AMV 校准的，不说清楚会被当成我们的结论。
        // 没带就是生产默认口径，原样保留旧文案，不加戏。
        const caliberText = meta.caliber_note
          ? String(meta.caliber_note) + '（非 AMV 口径）'
          : 'd1/d5 = 份额Δ（pp）· pct = 板块指数涨跌（%）';
        const top = '<div class="src rv-topline">六格产物: ' + esc(meta.target_date || '—')
          + ' ｜ 生成: ' + esc(meta.generated_at || '—')
          + ' ｜ 口径: ' + esc(caliberText)
          + ' ｜ 源: ' + esc(srcNames || '—') + '</div>';
        setHtml(S.el.body, top + '<div class="rv-six">'
          + '<div class="rv-six-head"><b>' + esc(d.headline || fallbackHeadline(d)) + '</b></div>'
          + sixTempBar(d)
          + '<div class="rv-six-grid">' + (d.cells || []).map(sixCard).join('') + '</div>'
          + '<div class="rv-note">数据源：data/panel/review_six_cells_' + esc(String(meta.target_date || '').replace(/-/g, ''))
          + '.json（生成器 tools/review_six_build.py）。每格「依据」由数据层生成，动作字段由夏天写入，未写时显示「待填」。</div>'
          + '</div>', 'six');
        const drift = usedWant && want && meta.target_date && meta.target_date !== want;
        setNote(drift ? ('六格产物日期 ' + meta.target_date + ' 与复盘日 ' + want + ' 不一致（已显示产物日期）') : '');
        // 从板块页点格跳过来：定位到对应卡片（一次性）
        if (S.sixFocus) {
          const focusKey = String(S.sixFocus).replace(/[^A-Za-z0-9_]/g, '');
          const target = focusKey ? body.querySelector('.rv-six-card[data-key="' + focusKey + '"]') : null;
          if (target) {
            try { target.scrollIntoView({ block: 'nearest' }); } catch (e) { /* ignore */ }
            target.classList.add('focus');
            setTimeout(() => { try { target.classList.remove('focus'); } catch (e) { /* ignore */ } }, 1800);
          }
          S.sixFocus = '';
        }
        return { ok: true };
      };

      const RENDER = { chart: renderChart, paper: renderPaper, doc: renderDoc, six: renderSix };
      const CHAIN = { chart: ['chart', 'paper', 'doc'], paper: ['paper', 'doc'], doc: ['doc'], six: ['six'] };

      const load = async (force) => {
        if (!S.alive) return;
        // 加载中再次切视图（如刚点复盘就点六格）：记住最后一次请求，本轮结束后补跑
        if (S.loading) { S.pending = { force: !!force }; return; }
        S.loading = true;
        if (force) S.html = Object.create(null);
        renderHead();
        setStatus('');
        try {
          const chain = CHAIN[S.view] || CHAIN.doc;
          const fails = [];
          for (const view of chain) {
            if (!S.alive) return;
            const res = await RENDER[view]();
            if (!S.alive) return;
            if (res && res.ok) {
              if (view !== S.view) {
                const label = (VIEWS.find((v) => v[0] === view) || [view, view])[1];
                setNote('已自动回退到「' + label + '」：' + (fails.join('；') || '上一级不可用'));
              }
              return;
            }
            fails.push((res && res.why) || '不可用');
          }
          setStatus('复盘渲染失败：' + (fails.join('；') || '全部视图不可用'));
          setHtml(S.el.body, '<div class="rv-err">复盘渲染失败：' + esc(fails.join('；')) + '</div>', 'allfail');
        } finally {
          S.loading = false;
          if (S.pending) {
            const p = S.pending;
            S.pending = null;
            load(p.force);
          }
        }
      };
      S.load = load;

      // 事件委托：视图切换 / 档位切换（按钮随数据重绘，监听挂稳定的 wrap 上）
      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        const v = t.closest('[data-rvview]');
        if (v) {
          const next = v.getAttribute('data-rvview');
          if (next === S.view) return;
          S.view = next;
          S.html = Object.create(null);
          body.textContent = '';
          load(true);
          return;
        }
        const m = t.closest('[data-rvmode]');
        if (m) {
          const next = m.getAttribute('data-rvmode') === 'full' ? 'full' : 'brief';
          if (next === S.mode) return;
          S.mode = next;
          lsSetMode(next);
          S.html = Object.create(null);
          load(true);
        }
      });

      // 主题变化 → 重取 v6（图表走 CSS 变量瞬时适配，纸面固定配色不重渲染）；旧端 MutationObserver 同口径
      if (typeof MutationObserver !== 'undefined' && document.documentElement) {
        try {
          S.themeObs = new MutationObserver(() => {
            if (!S.alive || S.view !== 'doc') return;
            S.html = Object.create(null);
            load(true);
          });
          S.themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        } catch (e) { /* 监听失败不阻断卡片 */ }
      }

      await load(false);
    },

    async unmount() {
      const S = this._rv;
      if (!S) return;
      S.alive = false;
      if (S.themeObs) { try { S.themeObs.disconnect(); } catch (e) { /* ignore */ } }
      S.html = Object.create(null);
      const paper = document.getElementById(PAPER_CSS_ID);
      if (paper && paper.parentNode) paper.parentNode.removeChild(paper);
      this._rv = null;
    },

    // 不声明 refreshEvery（复盘 MD 日频）；保留 refresh() 契约占位 + 卡头手动刷新
    async refresh() {
      const S = this._rv;
      if (!S || !S.alive || S.loading) return;
      await S.load(false);
    },
  }],
};
