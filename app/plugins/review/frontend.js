// ============================================================================
// 复盘卡片 · 前端（docs/task_R3_concept_review.md，0.1.0 → 0.3.4）
// ----------------------------------------------------------------------------
// 视图（纸面 / 文档 / 六格），自动降级链（纸面 → 文档 v6）：
//     · 纸面：GET /api/review.md?paper=1 → paper:true 且未降级且有正文才算成功
//       （服务端派生 CSS 只作用于 `#panel-review .rv-paper`，故本卡把 root.id 设为
//        panel-review，与旧页容器同名；CSS 由本卡注入，卸载时移除）
//       → 失败回退 v6
//     · 文档 v6：GET /api/review.md?theme=<当前主题> → 正文 HTML + 图表插槽
//       （旧 7897 的 blockquote 成对转换逐字搬入：⚠→warning，💡/📊→highlight）
//     · 六格：GET /api/review_six.json → 六格卡片
//   （旧「图表模板」视图及 vendor 组件库已于第三阶段整链退役。）
//
// 主题：v6 跟 document.documentElement 的 data-theme 走（themes.css 语义 token），
//   主题变化时清签名重取一次（旧端 MutationObserver 同口径）；纸面配色按旧端设计**固定**
//   （report-builder 暖白纸，不随主题变），故主题切换不动纸面视图。
//
// 端点（review 插件 mount=root，路径与旧端同名，故用绝对 /api/ 前缀）：
//   GET /api/review.md?theme=&date=     → v6 10 键
//   GET /api/review.md?paper=1          → 14 键（含 paper/masthead/css/footer）
//   GET /api/review_six.json            → 六格卡片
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
import { createDragonPenetration } from '/web/shared/dragon_penetration.js';
import { STYLE_ID, ensureReviewCss } from './frontend/css.js';
import { CSS_CRAFT } from './frontend/craft_css.js';
import {
  guideHtml, curTheme, chartsHtml,
  toplineHtml as topline, injectPaperCss, sixCard, fallbackHeadline, sixTempBar,
} from './frontend/views.js';

const PAPER_CSS_ID = 'review-paper-css';
// 2026-11-15（标注 N93 主人）：删「图表」视图；2026-12-15 追加第四视图「龙队穿透」（单源复用共享组件）。
const VIEWS = [['paper', '纸面'], ['doc', '文档'], ['six', '六格'], ['penetration', '龙队穿透']];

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

const NAME_COL_RE = /标的|名称|简称|个股|股票|龙头|核心|代表|领涨/;
const NON_NAME_COL_RE = /行业|板块|概念|赛道|主线|信号|触发|动作|阶段|催化|逻辑|备注|原因|点评|评级|状态|方向|归因|结论|仓位/;
const INLINE_STK_RE = /([\u4e00-\u9fa5A-Za-z*][\u4e00-\u9fa5A-Za-z0-9*]{1,9})\s*[（(\[【/\s]\s*([023569]\d{5}(?:\.(?:SH|SZ|BJ))?)\s*[）)\]】]?/g;

function wireInlineCodeText(el) {
  if (!el || el.classList.contains('k-name') || el.querySelector('.k-name, a, button, code, pre')) return 0;
  const raw = (el.textContent || '').trim();
  if (!raw || !/[023569]\d{5}/.test(raw)) return 0;
  INLINE_STK_RE.lastIndex = 0;
  let m;
  let last = 0;
  let count = 0;
  const frag = document.createDocumentFragment();
  while ((m = INLINE_STK_RE.exec(raw)) !== null) {
    const nm = (m[1] || '').trim();
    const code = (m[2] || '').trim();
    if (!nm || !kTsPlayable(code) || !/[\u4e00-\u9fa5]/.test(nm)) continue;
    if (m.index > last) frag.append(document.createTextNode(raw.slice(last, m.index)));
    frag.append(makeKName(m[0], code, nm));
    last = m.index + m[0].length;
    count += 1;
  }
  if (!count) return 0;
  if (last < raw.length) frag.append(document.createTextNode(raw.slice(last)));
  el.innerHTML = '';
  el.append(frag);
  return count;
}

export function wireTableKNames(scope) {
  if (!scope || !scope.querySelectorAll) return 0;
  const hasCn = (s) => /[\u4e00-\u9fa5]/.test(s);
  let n = 0;
  scope.querySelectorAll('table').forEach((tbl) => {
    const thRow = tbl.querySelector('thead tr') || tbl.querySelector('tr');
    const headers = thRow
      ? Array.from(thRow.children).map((c) => (c.textContent || '').trim())
      : [];
    const isNameCol = (idx) => {
      const h = headers[idx] || '';
      return Boolean(h && NAME_COL_RE.test(h) && !NON_NAME_COL_RE.test(h) && !/代码/.test(h));
    };
    const isNonNameCol = (idx) => {
      const h = headers[idx] || '';
      return Boolean(h && NON_NAME_COL_RE.test(h));
    };
    tbl.querySelectorAll('tr').forEach((tr) => {
      const tds = Array.from(tr.children).filter((td) => td.tagName === 'TD');
      if (!tds.length) return;
      const codeAt = {};
      tds.forEach((td, i) => {
        if (td.classList.contains('k-name') || td.querySelector('.k-name')) return;
        const t = (td.textContent || '').trim();
        if (kTsPlayable(t)) codeAt[i] = t;
      });
      tds.forEach((td, i) => {
        if (td.classList.contains('k-name') || td.querySelector('.k-name')) return;
        const raw = (td.textContent || '').trim();
        if (!raw) return;
        if (codeAt[i]) {
          // 情形 A：纯代码格 → 优先表头认领的名称列，其次左邻(i-1)再右邻(i+1)，绝不误点行业/信号列
          const candIdx = [i - 1, i + 1].filter((j) => tds[j] && !tds[j].classList.contains('k-name')
            && !tds[j].querySelector('.k-name') && hasCn((tds[j].textContent || '').trim()));
          let nmIdx = candIdx.find((j) => isNameCol(j));
          if (nmIdx === undefined) nmIdx = candIdx.find((j) => !isNonNameCol(j));
          let resolvedName = '';
          if (nmIdx !== undefined) {
            const nmTd = tds[nmIdx];
            resolvedName = (nmTd.textContent || '').trim();
            nmTd.innerHTML = '';
            nmTd.append(makeKName(resolvedName, codeAt[i], resolvedName));
            n += 1;
          }
          // 代码格自身也变为可点，点标的或点代码均可直达 K 线
          td.innerHTML = '';
          td.append(makeKName(codeAt[i], codeAt[i], resolvedName || codeAt[i]));
          n += 1;
          return;
        }
        // 情形 B：名称 + 代码同格（支持空格、括号、斜杠或单格多只）
        const hitN = wireInlineCodeText(td);
        if (hitN > 0) { n += hitN; return; }
        const m = raw.match(/(?:^|\s)(\d{6}(?:\.[A-Z]{2})?)(?:\s|$)/);
        if (!m) return;
        const code = m[1];
        if (!kTsPlayable(code)) return;
        const name = raw.replace(m[0], ' ').trim();
        if (!name) return;
        td.innerHTML = '';
        td.append(makeKName(name, code, name));
        n += 1;
      });
    });
  });
  // 正文列表/段落中的显式「名称(002563)」/「名称（600519）」同步变可点
  scope.querySelectorAll('.rv-paper .doc li, .rv-paper .doc p, .rv-md li, .rv-md p').forEach((el) => {
    n += wireInlineCodeText(el);
  });
  return n;
}

function makeKName(text, code, openName) {
  const span = document.createElement('span');
  span.className = 'k-name';
  span.setAttribute('data-open-kline', code);
  const nm = openName || text;
  if (nm) span.setAttribute('data-open-name', nm);
  span.setAttribute('title', (nm && nm !== code ? nm + ' · ' : '') + code + ' · 点击看 K 线');
  span.textContent = text;
  return span;
}

function buildPaperToc(scope) {
  const nav = scope && scope.querySelector('.rv-paper-toc');
  const doc = scope && scope.querySelector('.rv-paper .doc');
  if (!nav || !doc) return;
  const items = [];
  const hero = doc.querySelector('.rvp-hero');
  if (hero) {
    hero.setAttribute('data-rvsec', '0');
    items.push('核心结论');
  }
  doc.querySelectorAll('section.sec').forEach((sec) => {
    const h = sec.querySelector('h2.sec-h');
    if (!h) return;
    const num = ((h.querySelector('.s-num') || {}).textContent || '').trim();
    const ttl = ((h.querySelector('.s-t') || {}).textContent || '').trim();
    if (!ttl) return;
    const clean = ttl.replace(/[（(][\s\S]*$/, '').replace(/[·\-—].*$/, '').trim();
    const short = clean.length > 4 ? clean.slice(0, 4) : clean;
    sec.setAttribute('data-rvsec', String(items.length));
    items.push(num ? (num + ' ' + short) : short);
  });
  if (items.length < 3) { nav.hidden = true; return; }
  nav.hidden = false;
  nav.innerHTML = items.map((lb, i) =>
    '<button type="button" class="rv-paper-toc-btn" data-rvjump="' + i + '">' + esc(lb) + '</button>'
  ).join('');
}


const CSS_INLINE_COLOR = [
  "#panel-review .rv-md span[style*=\"#c0392b\"] { color:#FF6B6B !important; }",
  "#panel-review .rv-md span[style*=\"#d9a62e\"] { color:var(--rv-amber) !important; }",
  "#panel-review .rv-md span[style*=\"#4A6B4A\"] { color:var(--down) !important; }",
  "#panel-review .rv-md span[style*=\"#888\"] { color:var(--rv-ink3) !important; }",
  "#panel-review .rv-md span[style*=\"#bbb\"] { color:var(--rv-ink3) !important; }",
];
ensureReviewCss(CSS_INLINE_COLOR.concat(CSS_CRAFT));

// 旧 7897：blockquote 语义与 md2html 同口径（⚠=warning，💡/📊=highlight）。
function convertBlockquotes(html) {
  return String(html || '').replace(/<blockquote>\s*<p>(⚠|💡|📊)([\s\S]*?)<\/blockquote>/g,
    (m, mark, rest) => {
      const cls = mark === '⚠' ? 'warning' : 'highlight';
      return '<div class="' + cls + '"><p>' + mark + rest + '</div>';
    });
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
      const initView = ['paper', 'doc', 'six', 'penetration'].indexOf(argView) >= 0 ? argView : 'paper';
      const S = {
        alive: true,
        loading: false,
        view: initView,           // paper | doc | six | penetration
        sixFocus: argCell,       // 跳转定位（板块页点哪格，就在六格视图里描边哪张卡）
        sixDate: argDate,        // 六格取数日期覆盖（空 = 跟复盘卡当前归属日）
        data: null,
        ledger: null,
        ledgerOpen: false,
        pen: null,               // 龙队穿透共享组件实例（仅 penetration 视图存活）
        html: Object.create(null),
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
      const gap = div('rv-sp-gap');
      const btnAiReview = document.createElement('button');
      btnAiReview.type = 'button';
      btnAiReview.className = 'rv-btn';
      btnAiReview.textContent = '✨ AI 复盘 / 提示词';
      btnAiReview.title = '一键调用 API 生成今日复盘，或复制提示词与契约 Skill 给 Workbuddy 等 Agent';
      btnAiReview.addEventListener('click', () => {
        try {
          document.dispatchEvent(new CustomEvent('panel:open-ai-review', {
            detail: { source: 'review', date: (S.data && S.data.date) || '' }, bubbles: true, cancelable: true,
          }));
        } catch (e) { /* ignore */ }
      });
      const btnReload = document.createElement('button');
      btnReload.type = 'button';
      btnReload.className = 'rv-btn';
      btnReload.textContent = '刷新';
      btnReload.addEventListener('click', async () => {
        await load(true);
        try { document.dispatchEvent(new CustomEvent('panel:toast', { detail: '✓ 复盘已刷新' })); } catch (e) { /* ignore */ }
      });
      head.append(vtabs, gap, btnAiReview, btnReload);

      const status = div('rv-err');
      status.hidden = true;
      const note = div('rv-note-line');
      note.hidden = true;
      const ledgerBar = div('rv-ledger-bar');
      ledgerBar.hidden = true;
      const body = div('rv-card-body');
      const foot = div('rv-src-foot', '数据源：本地复盘纸面版 · 文档版 · 板块六格 · 判断台账。本卡只读，零写盘；点击个股名可直达当日历史分时与 K 线。');

      wrap.append(head, status, note, ledgerBar, body, foot);
      root.append(wrap);
      S.el = { head, vtabs, status, note, ledgerBar, body };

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
      };

      // ---- 视图 1：纸面（report-builder 暖白纸，配色固定不随主题） ----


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
          + '<nav class="rv-paper-toc" aria-label="章节快速跳转" hidden></nav>'
          + '<div class="rv-paper"><div class="sheet">' + (p.masthead || '')
          + '<main class="doc">' + (p.html || '') + '</main>' + (p.footer || '') + '</div></div>', 'paper');
        buildPaperToc(S.el.body);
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
            + (st ? '（HTTP ' + st + '）' : ''),
            st === 404 ? '<button type="button" class="rv-btn" data-rv-open-ai="1">✨ 打开 AI 复盘与契约提示词工坊</button>' : ''), 'doc-miss');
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
        setHtml(S.el.body, topline(d, '文档') + degradedHtml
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
          ? String(meta.caliber_note) + '（非活跃市值口径）'
          : '1日/5日份额变动（百分点）· 板块指数涨跌（%）';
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

      const renderLedger = () => {
        const box = S.el.ledgerBar;
        const lg = S.ledger;
        if (!box || !lg || !lg.ok) {
          if (box) box.hidden = true;
          return;
        }
        const st = lg.stats_30d || {};
        const rateTxt = st.hit_rate_pct != null ? (st.hit_rate_pct + '%（' + (st.hit || 0) + '/' + (st.closed || 0) + '）') : '—';
        const pendN = lg.pending_count || 0;
        const verN = (lg.today_verified || []).length;
        const curIso = (S.data && S.data.date) || lg.asof || '';
        const showSim = Boolean(lg.has_miss || (curIso && lg.asof && curIso !== lg.asof));
        const headHtml = '<div class="rv-lg-hd">'
          + '<button type="button" class="rv-lg-toggle" data-rvlg-toggle="1" aria-expanded="' + (S.ledgerOpen ? 'true' : 'false') + '">'
          + '🎯 判断台账兑现带 · 近30日命中率 <b>' + esc(rateTxt) + '</b> · 待验 <b>' + pendN + '</b> · 当日核销 <b>' + verN + '</b>'
          + (S.ledgerOpen ? ' ▴' : ' ▾') + '</button>'
          + '<div class="rv-lg-ops">'
          + '<button type="button" class="rv-lg-btn" data-rvopen="alert.main">🔔 预警台</button>'
          + (showSim ? '<button type="button" class="rv-lg-btn" data-rvopen="sim.main" data-rvdate="' + esc(curIso) + '">⏳ 时光机该日</button>' : '')
          + '</div></div>';
        let bodyHtml = '';
        if (S.ledgerOpen) {
          const pRows = (lg.pending || []).map((x) =>
            '<li><span class="rv-lg-tag is-pend">待验</span><b>' + esc(x.due || '') + '</b> ' + esc(x.claim || '')
            + ' <small>(' + esc(x.test || '') + ')</small></li>').join('');
          const vRows = (lg.today_verified || []).map((x) =>
            '<li><span class="rv-lg-tag ' + (x.status === 'hit' ? 'is-hit' : (x.status === 'miss' ? 'is-miss' : 'is-void')) + '">'
            + esc(x.status === 'hit' ? '命中' : (x.status === 'miss' ? '未中' : '作废')) + '</span>'
            + esc(x.claim || '') + (x.actual ? ' <small>实测：' + esc(x.actual) + '</small>' : '') + '</li>').join('');
          bodyHtml = '<ul class="rv-lg-list">' + (vRows + pRows || '<li>暂无待验或当日核销记录</li>') + '</ul>';
        }
        box.hidden = false;
        box.innerHTML = headHtml + bodyHtml;
      };

      const fetchLedger = async () => {
        try {
          const dt = (S.data && S.data.date) || S.sixDate || '';
          const url = '/api/review_ledger.json' + (dt ? ('?date=' + encodeURIComponent(dt)) : '');
          const res = await api.get(url);
          if (!S.alive) return;
          S.ledger = res;
          renderLedger();
        } catch (e) { /* 台账不可用时静默降级不阻塞复盘正文 */ }
      };

      const destroyPen = () => {
        if (S.pen) {
          try { S.pen.destroy(); } catch (e) { /* ignore */ }
          S.pen = null;
        }
      };

      const renderPenetration = async () => {
        destroyPen();
        setStatus('');
        setNote('');
        S.el.body.textContent = '';
        const host = div('rv-pen-host');
        S.el.body.appendChild(host);
        const reviewDate = S.sixDate || (S.data && (S.data.date || (S.data.meta || {}).trade_date)) || '';
        S.pen = createDragonPenetration(host, { api, mode: 'review', reviewDate });
        await S.pen.load(true);
        return { ok: true };
      };

      const RENDER = { paper: renderPaper, doc: renderDoc, six: renderSix, penetration: renderPenetration };
      const CHAIN = { paper: ['paper', 'doc'], doc: ['doc'], six: ['six'], penetration: ['penetration'] };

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
              fetchLedger();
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

      // 窗口捕获阶段拦截复盘内个股点击：先于 shell_overlays.js document 捕获，透传复盘日历史分时并保留同表列表
      const onWinCaptureClick = (ev) => {
        if (!S.alive || ev.defaultPrevented) return;
        if (typeof window !== 'undefined' && window.__v2Note && typeof window.__v2Note.isOn === 'function' && window.__v2Note.isOn()) return;
        const t = ev.target;
        if (!t || !t.closest || !wrap.contains(t)) return;
        const kn = t.closest('[data-open-kline]');
        if (!kn) return;
        const code = (kn.getAttribute('data-open-kline') || '').trim();
        const name = kn.getAttribute('data-open-name') || (kn.textContent || '').trim();
        const dRaw = (S.data && S.data.date) || '';
        const date8 = String(dRaw).replace(/-/g, '').slice(0, 8);
        if (!code || !/^\d{8}$/.test(date8)) return;
        ev.stopPropagation();
        try {
          kn.dispatchEvent(new CustomEvent('panel:open-kline', {
            detail: { code, name, intradayDate: date8 },
            bubbles: true,
            cancelable: true,
          }));
        } catch (e) { /* ignore */ }
      };
      if (typeof window !== 'undefined') {
        window.addEventListener('click', onWinCaptureClick, true);
        S.winClick = onWinCaptureClick;
      }
      const onAiGenerated = () => {
        if (!S.alive) return;
        destroyPen();
        S.view = 'paper';
        S.html = Object.create(null);
        load(true);
      };
      document.addEventListener('panel:review-generated', onAiGenerated);
      S.onAiGenerated = onAiGenerated;

      // 事件委托：视图切换（按钮随数据重绘，监听挂稳定的 wrap 上）
      wrap.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        const openAi = t.closest('[data-rv-open-ai]');
        if (openAi) {
          try {
            document.dispatchEvent(new CustomEvent('panel:open-ai-review', {
              detail: { source: 'review-empty', date: S.sixDate || '' }, bubbles: true, cancelable: true,
            }));
          } catch (e) { /* ignore */ }
          return;
        }
        const lgTgl = t.closest('[data-rvlg-toggle]');
        if (lgTgl) {
          S.ledgerOpen = !S.ledgerOpen;
          renderLedger();
          return;
        }
        const openCard = t.closest('[data-rvopen]');
        if (openCard) {
          const cardId = openCard.getAttribute('data-rvopen');
          const dIso = openCard.getAttribute('data-rvdate') || '';
          const detail = dIso ? { cardId, ctx: { date: dIso } } : { cardId };
          try { document.dispatchEvent(new CustomEvent('panel:open-card', { detail })); } catch (e) { /* ignore */ }
          return;
        }
        const kn = t.closest('[data-open-kline]');
        if (kn) {
          const code = kn.getAttribute('data-open-kline') || '';
          const name = kn.getAttribute('data-open-name') || (kn.textContent || '').trim();
          const dRaw = (S.data && S.data.date) || '';
          const date8 = String(dRaw).replace(/-/g, '').slice(0, 8);
          if (code) {
            ev.stopPropagation();
            const detail = /^\d{8}$/.test(date8) ? { code, name, intradayDate: date8 } : { code, name };
            try { document.dispatchEvent(new CustomEvent('panel:open-kline', { detail })); } catch (e) { /* ignore */ }
          }
          return;
        }
        const v = t.closest('[data-rvview]');
        if (v) {
          const next = v.getAttribute('data-rvview');
          if (next === S.view) return;
          if (S.view === 'penetration') destroyPen();
          S.view = next;
          S.html = Object.create(null);
          body.textContent = '';
          load(true);
          return;
        }
        const j = t.closest('[data-rvjump]');
        if (j) {
          const idx = Number(j.getAttribute('data-rvjump'));
          const targets = body.querySelectorAll('.rv-paper .doc [data-rvsec]');
          const el = targets[idx];
          if (el && el.scrollIntoView) {
            const reduced = typeof matchMedia === 'function'
              && matchMedia('(prefers-reduced-motion: reduce)').matches;
            el.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
          }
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
      if (S.winClick && typeof window !== 'undefined') {
        try { window.removeEventListener('click', S.winClick, true); } catch (e) { /* ignore */ }
      }
      if (S.onAiGenerated) {
        try { document.removeEventListener('panel:review-generated', S.onAiGenerated); } catch (e) { /* ignore */ }
      }
      if (S.themeObs) { try { S.themeObs.disconnect(); } catch (e) { /* ignore */ } }
      if (S.pen) { try { S.pen.destroy(); } catch (e) { /* ignore */ } S.pen = null; }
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

    async onSimClockChange(ev) {
      if (!ev || (!ev.dateChanged && !ev.revealChanged)) return;
      const S = this._rv;
      if (!S || !S.alive) return;
      S.data = null;
      await S.load(false);
    },
  }],
};
