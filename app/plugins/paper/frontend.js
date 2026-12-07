// ============================================================================
// 纸面交易卡 · 前端批次 2b（docs/task_fe_batch2b.md）
// ----------------------------------------------------------------------------
// 行为基准 = 旧端 engine/web/kline_order.js（69KB 下单弹窗）+ engine/web/index.html 账本区：
//   · 550-603   orderBodyHtml      下单表单（代码/价格/数量/限价-市价/数量快捷档/数量锁）
//   · 655-722   condBodyHtml       条件单表单（COND_LABEL 九类 + 每类显隐与提示文案）
//   · 33-53     COND_LABEL / COND_HINT / STATUS_CN   逐字照搬
//   · 752-755   SIGNALS            信号买入五档
//   · 784-791   condCondCore       条件单触发参数文本
//   · 1121-1209 submit / submitCond / cancelOrder / cancelCond  写请求口径
//   · 3063-3158 index.html 账本区 KPI / 持仓表 / 成交（本卡取纸面口径）
//
// 契约（任务书 §3/§4 + docs/CONTRACT.md §5）：
//   1. 原生 ES module，零 import、零构建；只操作自己的 root。
//   2. 读走 ctx.api.get，写一律 ctx.api.post；paper 插件 mount=root，故路径全部是绝对 /api/…
//      （/api/p/paper/* 不存在，不能走插件相对路径）。
//   3. 颜色一律 themes.css 语义 token，本文件零裸 hex。
//   4. 写操作纪律（v2 壳第一张写卡）：
//      ① 所有写请求走 ctx.api.post；② 下单/加条件单必须过**模态确认弹层**（遮罩 + 只有一个确认按钮，
//         Enter 不触发，必须鼠标点击）；③ 提交中按钮 disabled + 「提交中…」，防双击重复下单；
//      ④ 失败回执**原样**渲染（不吞 4xx/5xx、不重试写请求）；⑤ 读刷新只走 GET，写失败不影响读。
//   5. 撤单 / 立即评估属「行内二次点击」：第一次点亮「确认…」，4 秒内第二次才真正 POST。
//   6. refreshEvery: 20000（账户 + 委托 20s）；写成功后立即手动重拉。
// ============================================================================


import { ensurePaperCss } from './frontend/css.js';
import {
  esc, code6, errText, COND_LABEL, COND_HINT, STATUS_CN,
  isNum, num, money, toNum, cn, pad2, clampLot, condTriggerText,
  secHtml, ordersHtml, condsHtml, feedHtml,
} from './frontend/sections.js';
import { makeDomHelpers, buildPaperForms, createModalController, bindPaperEvents } from './frontend/forms.js';

ensurePaperCss();
const TOAST_MS = 3200;
const NOTE_TAG = 'panel';
const TRADE_MODE = 'paper';

function accountHtml(S) {
  const A = S.account;
  if (!A) return '<p class="pp-muted">账户读取中…（/api/paper_account）</p>';
  if (A.__error) {
    if (A.__status === 404) {
      // 旧口径（index.html:3334）：账本文件未生成 = 尚无纸面成交，属正常空态
      return '<p class="pp-muted">纸面账本未生成（尚无纸面成交）——首次纸面成交后自动出现。</p>';
    }
    return '<p class="pp-err">账户读取失败：' + esc(A.__error) + '</p>';
  }
  const a = A.account || {};
  const rows = A.positions_list || [];
  const frozen = S.frozen || {};
  const kpis = [
    ['总资产', money(a.total_asset)],
    ['可用', money(a.available_cash)],
    ['持仓市值', money(a.market_value)],
    ['浮动盈亏', money(a.unrealized_pnl)],
    ['挂单冻结', money(a.frozen_cash)],
    ['单笔上限(10%)', money(a.single_order_cap)],
  ].map((kv) => '<div class="pp-kpi"><div class="k">' + esc(kv[0]) + '</div><div class="v">'
    + esc(kv[1]) + '</div></div>').join('');
  let html = '<div class="pp-kv">' + kpis + '</div>';
  if (!rows.length) {
    return html + '<p class="pp-muted" style="margin-top:6px">无纸面持仓（账本已生成，当前空仓）</p>';
  }
  const heads = ['代码 / 名称', '数量', '可卖', '成本', '现价', '市值', '盈亏', '冻结'];
  const body = rows.map((p) => {
    const stale = p.price_source === 'cost_fallback';
    const fz = frozen[p.ts_code];
    return '<tr>'
      + '<td data-open-kline="' + esc(p.ts_code || '') + '" data-open-name="' + esc(p.name || '') + '">'
      + esc(p.name || code6(p.ts_code)) + '<span class="pp-code">'
      + esc(code6(p.ts_code)) + '</span></td>'
      + '<td class="n">' + num(p.qty, 0) + '</td>'
      + '<td class="n">' + num(p.available_qty, 0) + '</td>'
      + '<td class="n">' + num(p.cost_price, 3) + '</td>'
      + '<td class="n"' + (stale ? ' title="无实时行情，回退成本价（不编造）"' : '') + '>'
      + num(p.last_price, 3) + (stale ? '<span class="pp-code">成本</span>' : '') + '</td>'
      + '<td class="n">' + money(p.market_value) + '</td>'
      + '<td class="n ' + (Number(p.pnl_amount) > 0 ? 'up' : (Number(p.pnl_amount) < 0 ? 'down' : ''))
      + '">' + money(p.pnl_amount) + '</td>'
      + '<td class="n">' + (fz == null ? '—' : num(fz, 0)) + '</td>'
      + '</tr>';
  }).join('');
  html += '<table class="pp-tbl" style="margin-top:6px"><thead><tr>'
    + heads.map((h, i) => '<th' + (i ? ' class="n"' : '') + '>' + esc(h) + '</th>').join('')
    + '</tr></thead><tbody>' + body + '</tbody></table>';
  html += '<p class="pp-src" style="margin-top:4px">纸面口径：'
    + esc((a.updated_at || '—')) + ' ｜ 现价缺失项回退成本价并标「成本」（不编造）'
    + ' ｜ 冻结股数取自 /api/ledger 的 frozen_by_code</p>';
  return html;
}
export default {
  cards: [{
    id: 'paper.main',
    title: '纸面交易',
    slot: 'main',
    order: 45,
    refreshEvery: 20000,

    async mount(root, ctx) {
      root.textContent = '';
      const api = ctx.api;
      const S = {
        ctx: ctx,
        root: root,
        api: api,
        alive: true,
        loading: false,
        submitting: false,
        account: null,
        list: null,
        ledger: null,
        feed: null,
        frozen: {},
        html: Object.create(null),
        toastTimer: null,
        armTimer: null,
        modal: null,
        condType: 'stop_loss',
        el: {},
      };
      this._pp = S;

      const wrap = document.createElement('div');
      wrap.className = 'pp-card';
      const { div, btn, input, seg, segVal } = makeDomHelpers(wrap);


      // ---- 卡头 ----
      const top = div('pp-top');
      const title = div('pp-title', '纸面交易');
      const badgePaper = div('pp-badge paper', '纸面');
      badgePaper.title = '本卡只做纸面交易：账本 mode=paper，无实盘下单通道';
      const badgeMode = div('pp-badge', 'mode ' + TRADE_MODE);
      const sub = div('pp-sub', '');
      const btnReload = btn('pp-btn', '刷新', { 'data-refresh': '1' });
      top.append(title, badgePaper, badgeMode, sub, btnReload);

      const status = div('pp-err');
      status.hidden = true;
      const toast = div('pp-toast', '');
      toast.hidden = true;

      const secAcc = div('pp-sec');
      const secForm = div('pp-sec');
      const secOrders = div('pp-sec');
      const secConds = div('pp-sec');
      const secCondForm = div('pp-sec');
      const feedBar = div('pp-feed');
      const src = div('pp-src', '数据源：/api/paper_account（账户）· /api/order/list（当日委托 + 条件单 + 指标）'
        + '· /api/ledger?mode=paper（冻结股数）· /api/paper/feed/status（行情诊断）。'
        + '写端点一律 POST：/api/order/place · /api/order/cancel · /api/condition/add'
        + ' · /api/condition/cancel · /api/condition/evaluate（force=1）。'
        + '本卡不写任何文件，账本写入全在 core 的纸面服务；实盘通道不存在。');

      wrap.append(top, status, secAcc, secForm, secOrders, secConds, secCondForm, feedBar, toast, src);
      root.append(wrap);

      S.el = { top, badgeMode, sub, status, toast, secAcc, secForm, secOrders, secConds, secCondForm,
        feedBar };

      // 防闪写入：内容没变就不碰 DOM（与 dashboard / battle_plan 卡同一策略）
      const setHtml = (el, html, key) => {
        if (!el) return;
        if (S.html[key] === html) return;
        S.html[key] = html;
        el.innerHTML = html;
      };
      const showToast = (text) => {
        if (!S.el.toast) return;
        S.el.toast.textContent = text;
        S.el.toast.hidden = false;
        if (S.toastTimer) clearTimeout(S.toastTimer);
        S.toastTimer = setTimeout(() => { if (S.el.toast) S.el.toast.hidden = true; }, TOAST_MS);
      };
      const setStatus = (text, isErr) => {
        const el = S.el.status;
        if (!el) return;
        if (!text) { el.hidden = true; el.textContent = ''; return; }
        el.hidden = false;
        el.className = isErr ? 'pp-err' : 'pp-okbar';
        el.textContent = text;   // 回执原样：不截断、不改写、不重试
      };

      const helpers = { div, btn, input, seg };
      const {
        inpCode, nameEcho, inpPrice, rowPrice, labPrice, priceUnit, inpQty, btnLock, chips, inpName,
        infoLine, btnSubmit, cCount, cBody, selCType, cHint, cFields, cQtyHint, inpCQty,
        selCValid, inpOco, buildCondFields,
      } = buildPaperForms({ secForm, secCondForm, S, helpers });
      const { closeModal, onModalKey, openModal } = createModalController({ root, S, helpers });
      // 线类条件单提示（旧 737-750 lineCondText，指标来自 /api/order/list 的 metrics）
      const lineCondText = () => {
        const t = S.condType;
        const m = (S.list && S.list.metrics) || {};
        const code = String(inpCode.value || '').trim();
        if (!code) return '先填代码（指标 ATR14 / MA5 与持仓成本按代码取）';
        const key = Object.keys(m).find((k) => code6(k) === code6(code));
        const mm = (key ? m[key] : null) || {};
        const atr = toNum(mm.atr14);
        const ma5 = toNum(mm.ma5);
        const pos = positionsOf(code);
        const cost = pos ? toNum(pos.cost_price) : null;
        if (t === 'breakeven_stop') {
          if (!atr) return 'ATR14 取不到，暂不能设（需 14 根日线）';
          return '成本 ' + num(cost, 3) + ' · ATR14 ' + num(atr, 3)
            + ' → 浮盈达 ' + num(atr * 1.5, 3) + ' 后跌回 ' + num(cost, 3) + ' 卖出';
        }
        if (ma5 == null || !atr) return 'MA5 / ATR 取不到（需 5~14 根日线），暂不能设';
        return 'MA5 ' + num(ma5, 3) + ' · ATR14 ' + num(atr, 3)
          + ' → 盘中跌破 ' + num(ma5 - 0.3 * atr, 3) + '｜14:57 后跌破 ' + num(ma5, 3) + ' 卖出';
      };

      // 持仓查表（代码可能是 6 位或带后缀）
      const positionsOf = (raw) => {
        const pos = (S.list && S.list.account && S.list.account.positions) || {};
        const key = Object.keys(pos).find((k) => code6(k) === code6(raw));
        return key ? pos[key] : null;
      };
      const resolveName = (raw) => {
        const c = String(raw || '').trim();
        if (!c) return '';
        const p = positionsOf(c);
        if (p && p.name) return String(p.name);
        const cs = ((S.list && S.list.conditions) || []).find((x) => code6(x.code) === code6(c) && x.name);
        return cs ? String(cs.name) : '';
      };

      const syncNameEcho = () => {
        const nm = resolveName(inpCode.value);
        const c = String(inpCode.value || '').trim();
        nameEcho.textContent = !c ? '' : (nm ? nm : '（无名称记录，按代码提交）');
      };
      inpCode.addEventListener('input', syncNameEcho);

      // 价格框随委托方式显隐（旧 597-599：市价单不填价）
      const syncPriceRow = () => {
        const market = segVal('otype') === 'market';
        rowPrice.hidden = market;
        labPrice.hidden = market;
        inpPrice.hidden = market;
        priceUnit.hidden = market;
        if (market) inpPrice.value = '';
      };

      // 数量锁（旧 501-513 / 561-567：锁只对买入生效，卖出永远可改）
      let qtyLocked = false;
      const syncLock = () => {
        const buy = segVal('side') === 'buy';
        const locked = buy && qtyLocked;
        inpQty.readOnly = locked;
        if (locked) inpQty.className = 'pp-w is-locked';
        else inpQty.className = 'pp-w';
        if (btnSubmit) btnSubmit.className = 'pp-btn submit' + (buy ? '' : ' sell');
        btnLock.textContent = '数量锁：' + (locked ? '开' : '关');
        btnLock.className = 'pp-btn' + (locked ? ' danger' : '');
        chips.className = 'pp-chips' + (locked ? ' is-dis' : '');
      };

      // 快捷档（旧 1074-1096：买入按可用资金×比例÷价，卖出按可卖×比例）
      const applyQuick = (r) => {
        const buy = segVal('side') === 'buy';
        const ratio = Number(r) || 0;
        if (buy) {
          const cash = toNum(((S.list || {}).account || {}).available_cash);
          const px = toNum(inpPrice.value);
          if (cash == null || !px || px <= 0) {
            showToast('先填价格（买入快捷档按可用资金 ÷ 价格算）');
            return;
          }
          const n = clampLot(cash / px * ratio);
          inpQty.value = String(n > 0 ? n : 100);
        } else {
          const p = positionsOf(inpCode.value);
          const avail = p ? Number(p.available_qty || 0) : 0;
          if (!avail) { showToast('该代码无可用持仓'); return; }
          const n = ratio >= 1 ? avail : Math.floor(avail * ratio / 100) * 100;
          inpQty.value = String(n > 0 ? n : 100);
        }
      };

      // ------------------------------------------------------------ 渲染
      const render = () => {
        const L = S.list || {};
        S.el.badgeMode.textContent = 'mode ' + (L.mode || TRADE_MODE);
        S.el.sub.textContent = [L.date ? ('委托日 ' + L.date) : '',
          (S.ledger && S.ledger.asof) ? ('账本 ' + S.ledger.asof) : ''].filter(Boolean).join(' · ');

        const a = (S.account && S.account.account) || {};
        const posN = ((S.account && S.account.positions_list) || []).length;
        setHtml(S.el.secAcc, secHtml('账户（纸面账本）', posN ? (posN + ' 只持仓') : '空仓', accountHtml(S)), 'acc');
        setHtml(S.el.secOrders, secHtml('当日委托', ((L.orders || []).length) + ' 笔', ordersHtml(S)), 'orders');
        const condAll = L.conditions || [];
        const condActive = condAll.filter((c) => String(c.status) === 'ACTIVE').length;
        setHtml(S.el.secConds, secHtml('条件单', '监控中 ' + condActive + ' / 共 ' + condAll.length + ' 条',
          condsHtml(S)), 'conds');
        setHtml(S.el.feedBar, feedHtml(S.feed), 'feed');

        // 表单旁的读数（只改文本，不动输入框，防打字被刷新吞掉）
        const cash = a.available_cash;
        const p = positionsOf(inpCode.value);
        infoLine.textContent = '可用 ' + money(cash)
          + (isNum(a.frozen_cash) && Number(a.frozen_cash) > 0 ? '（挂单冻结 ' + money(a.frozen_cash) + '）' : '')
          + (p ? ' ｜ 该票持仓 ' + num(p.qty, 0) + ' 股 · 可卖 ' + num(p.available_qty, 0) + ' 股' : '');
        cQtyHint.textContent = (function () {
          const t = S.condType;
          const side = t === 'time_order' ? (segVal('cside') || 'buy') : null;
          const isBuy = t === 'breakout_buy' || t === 'rebound_buy' || t === 'signal_buy'
            || (t === 'time_order' && side === 'buy');
          if (isBuy) return '可用资金 ' + money(cash);
          const pp = positionsOf(inpCode.value);
          const held = pp ? Number(pp.qty || 0) : 0;
          const av = pp ? Number(pp.available_qty || 0) : 0;
          const lock = Math.max(0, held - av);
          return '持有 ' + held + ' 股 · 可卖 ' + av + ' 股'
            + (lock ? '（其中 ' + lock + ' 股今日买入，T+1 未解锁）' : '');
        })();
        cCount.textContent = (S.account && S.account.account) ? '可用 ' + money(a.available_cash) : '';
        const lineHint = cFields.querySelector('[data-cond="linehint"]');
        if (lineHint) lineHint.textContent = lineCondText();
      };

      // ------------------------------------------------------------ 取数（GET，失败只降级那一块）
      const load = async () => {
        if (!S.alive || S.loading) return;
        S.loading = true;
        try {
          const [acct, list, ledger, feed] = await Promise.all([
            api.get('/api/paper_account').catch((e) => ({ __error: errText(e), __status: e && e.status })),
            api.get('/api/order/list').catch((e) => ({ __error: errText(e) })),
            api.get('/api/ledger?mode=paper').catch((e) => ({ __error: errText(e) })),
            api.get('/api/paper/feed/status').catch((e) => ({ __error: errText(e) })),
          ]);
          if (!S.alive) return;
          S.account = acct;
          S.list = list;
          S.ledger = ledger;
          S.feed = feed;
          const frozen = {};
          ((ledger && ledger.positions) || []).forEach((r) => {
            if (r && r.code) frozen[r.code] = r.frozen_qty;
          });
          S.frozen = frozen;
          syncNameEcho();
          render();
        } finally {
          S.loading = false;
        }
      };
      S.load = load;

      // ------------------------------------------------------------ 写操作
      const orderSubmit = async () => {
        const side = segVal('side') === 'buy' ? 'buy' : 'sell';
        const otype = segVal('otype') === 'limit' ? 'limit' : 'market';
        const code = String(inpCode.value || '').trim();
        const qty = Math.floor(toNum(inpQty.value) || 0);
        const price = toNum(inpPrice.value);
        const name = String(inpName.value || '').trim() || resolveName(code);
        setStatus('', false);
        try {
          const res = await api.post('/api/order/place', {
            code: code, side: side, qty: qty,
            price: otype === 'limit' ? price : null,
            order_type: otype, name: name, note: NOTE_TAG,
          });
          const o = (res && res.order) || {};
          const w = ((res && res.warnings) || []).join('；');
          if (String(o.status) === 'FILLED') {
            setStatus('已成交 ' + num(o.filled_qty, 0) + ' 股 @ ' + num(o.filled_price, 3), false);
            showToast('已成交 ' + num(o.filled_qty, 0) + ' 股 @ ' + num(o.filled_price, 3));
          } else {
            setStatus('委托已受理：' + (o.paper_order_id || '—') + '（' + cn(STATUS_CN, o.status) + '）'
              + (w ? ' · ' + w : ''), false);
            showToast('委托已受理 ' + (o.paper_order_id || ''));
          }
          S.html = Object.create(null);   // 回执到达 → 以服务端为准重绘
          await load();
        } catch (e) {
          // 失败回执原样渲染（core 的 detail 带机器码，如（closed）/（no_quote））；不重试
          setStatus('下单失败：' + errText(e), true);
          showToast('下单失败');
        }
      };

      const condSubmit = async () => {
        const t = S.condType;
        const code = String(inpCode.value || '').trim();
        const qty = Math.floor(toNum(inpCQty.value) || 0);
        const name = String(inpName.value || '').trim() || resolveName(code);
        const payload = {
          code: code, type: t, qty: qty, name: name,
          order_type: segVal('cotype') || 'market',
          confirm_count: Number(segVal('cconf') || 1),
          note: NOTE_TAG,
        };
        const vd = Number(selCValid.value || 0);
        if (vd > 0) {
          const d = new Date(Date.now() + vd * 86400000);
          payload.valid_until = '' + d.getFullYear() + pad2(d.getMonth() + 1) + pad2(d.getDate());
        }
        if (t === 'time_order') {
          const atEl = cFields.querySelector('[data-cond="at"]');
          payload.at = (atEl && atEl.value) || '14:55';
          payload.side = segVal('cside') || 'buy';
        } else if (t === 'signal_buy') {
          const sigEl = cFields.querySelector('[data-cond="sig"]');
          payload.signal = (sigEl && sigEl.value) || 'BREAKOUT';
        } else if (t === 'breakeven_stop' || t === 'ma5_break') {
          payload.buffer_atr = 0.3;      // 与旧系统 stop_buffer_atr 同口径
        } else {
          if (t === 'trailing_sell' || t === 'rebound_buy') {
            const pctEl = cFields.querySelector('[data-cond="pct"]');
            payload.pct = toNum(pctEl && pctEl.value);
          }
          const bufv = segVal('cbuf');
          if (bufv && Number(bufv) > 0) payload.buffer_atr = Number(bufv);
          const trigEl = cFields.querySelector('[data-cond="trig"]');
          payload.trigger_price = toNum(trigEl && trigEl.value);
        }
        if (inpOco.checked) payload.group = 'OCO-' + code + '-' + Date.now();
        setStatus('', false);
        try {
          const res = await api.post('/api/condition/add', payload);
          const c = (res && res.condition) || {};
          setStatus('条件单已挂 ' + (c.cond_id || '') + '（' + cn(COND_LABEL, c.type)
            + ' · ' + condTriggerText(c) + '）', false);
          showToast('条件单已挂 ' + (c.cond_id || ''));
          S.html = Object.create(null);
          await load();
        } catch (e) {
          setStatus('条件单提交失败：' + errText(e), true);
          showToast('条件单提交失败');
        }
      };

      const cancelOrder = async (oid) => {
        setStatus('', false);
        try {
          const res = await api.post('/api/order/cancel', { order_id: oid });
          setStatus('已撤单 ' + ((res && res.order_id) || oid) + '（' + cn(STATUS_CN, (res || {}).status) + '）', false);
          showToast('已撤单 ' + oid);
          S.html = Object.create(null);
          await load();
        } catch (e) {
          setStatus('撤单失败（' + oid + '）：' + errText(e), true);
          showToast('撤单失败');
        }
      };

      const cancelCond = async (cid) => {
        setStatus('', false);
        try {
          const res = await api.post('/api/condition/cancel', { cond_id: cid });
          setStatus('已撤条件单 ' + ((res && res.condition && res.condition.cond_id) || cid), false);
          showToast('已撤条件单 ' + cid);
          S.html = Object.create(null);
          await load();
        } catch (e) {
          setStatus('撤条件单失败（' + cid + '）：' + errText(e), true);
          showToast('撤条件单失败');
        }
      };

      const runEvaluate = async () => {
        setStatus('', false);
        try {
          const res = await api.post('/api/condition/evaluate?force=1', {});
          const n = (k) => ((res && res[k]) || []).length;
          const qn = Object.keys((res && res.quotes) || {}).length;
          setStatus('评估完成：触发 ' + n('triggered') + ' · 撤销 ' + n('cancelled')
            + ' · 过期 ' + n('expired') + ' · 补成交 ' + n('filled')
            + ' · 行情 ' + qn + ' 只'
            + (qn === 0 ? '（无 feed 时行情为空属正常：行情源未启动）' : ''), false);
          showToast('已评估一轮');
          S.html = Object.create(null);
          await load();
        } catch (e) {
          setStatus('评估失败：' + errText(e), true);
        }
      };

      bindPaperEvents({
        wrap, S,
        els: { inpCode, inpPrice, inpQty, inpCQty, cBody, cFields, cHint, selCType, selCValid },
        fns: {
          segVal, syncPriceRow, syncLock, render, load, showToast, setStatus,
          applyQuick, resolveName, openModal, orderSubmit, condSubmit, lineCondText,
          cancelOrder, cancelCond, runEvaluate, buildCondFields,
          getQtyLocked: () => qtyLocked, setQtyLocked: (v) => { qtyLocked = v; },
        },
      });
      syncPriceRow();
      syncLock();

      await load();
    },

    async unmount() {
      const S = this._pp;
      if (!S) return;
      S.alive = false;
      if (S.toastTimer) clearTimeout(S.toastTimer);
      if (S.armTimer) clearTimeout(S.armTimer);
      if (S.modal) {
        document.removeEventListener('keydown', S.modalKey, true);
        if (S.modal.parentNode) S.modal.parentNode.removeChild(S.modal);
        S.modal = null;
      }
      S.html = Object.create(null);
      this._pp = null;
    },

    // 20s 自动刷新（账户 + 委托）；页面不可见由 shell 跳过；弹层开着/提交中不刷新
    async refresh() {
      const S = this._pp;
      if (!S || !S.alive || S.loading || S.submitting) return;
      if (S.modal) return;
      await S.load();
    },
  }],
};
