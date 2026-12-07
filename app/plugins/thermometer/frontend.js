// ============================================================================
// 情绪温度计 · 前端（2026-10-29，projects/panel-v2）
// ----------------------------------------------------------------------------
// 一屏看完：从读数到动作。八段固定顺序：
//   ① 四格 KPI（每格带前一日对比）  ② 温度计刻度条  ③ 今日盘面指标格（原始值 + 分位）
//   ④ 今日 vs 昨日对比表            ⑤ 近 60 交易日趋势图（三线，含恐慌口径断点）
//   ⑥ 预警区                        ⑦ 现在该做什么  ⑧ 信号→动作表
//
// **本卡不产数**：两个读数各有 owner，本卡只取、只画。
//   · 情绪指数 / 六因子 / 盘面原始值 / stage → GET /api/p/emotion/payload（emotion 插件，口径 v1.1）
//   · 恐慌广度 / 四项 / 成交额 / 量能        → GET /api/panic（core panic_calc → 旧仓 panic_breadth）
//   · 恐慌口径断点 / 序列库行数              → GET /api/p/thermometer/meta（本插件的 backend）
// 前端不重算情绪分、不重算恐慌广度、不改任何一侧口径；缺数据一律显示「缺」，不填 0。
//
// 两处口径判断（页面上都要写明，避免「同一张图两种算法」）：
//   1. **恐慌广度方向**：旧仓 `panic_score()` 是「低值 = 恐慌」（10 极冰 / 90 过热），
//      与情绪指数**同向**（越高越热），不是反向对冲。图例逐条写清，不让人读反。
//   2. **恐慌口径断点**：2026-10-29 起四项含量能，此前 1264 行是三项。图上竖线标注，
//      断点两侧分段（历史虚线 / 今日实心点），**不连线跨断点比较**。
//
// 分位口径（页面格子里的小字）：情绪侧 = 60 日窗口含当日、（小于当日 + 0.5×等于）/ 样本数，
// 样本 <5 显示「缺」——与 `emotion/engine.pct_rank` 同式（本卡只是在展示层排序，
// 不参与任何打分）；恐慌侧直接用 /api/panic 给的分位（250 日窗口）。两者分母不同，格子内标注。
//
// 契约（docs/CONTRACT.md §5）：原生 ES module、零 import、零构建、只操作自己的 root。
// 日频页面，不声明 refreshEvery；顶栏「刷新」按钮手动重取。
// ============================================================================

import { injectStyle } from './frontend/css.js';
import { EMOTION_WINDOW, num, pctRank, burstRate, splitSegments, decide, bandOf, el } from './frontend/helpers.js';
import { renderThermometer } from './frontend/sections.js';

// 纯函数仍从入口导出，供 node 单测直接 import
export { num, pctRank, burstRate, splitSegments, decide, bandOf };
// ---------------------------------------------------------------- 卡片
export default {
  cards: [{
    id: 'thermometer.main',
    title: '情绪温度计',
    slot: 'main',
    order: 74,
    async mount(host, ctx) {
      injectStyle();
      const root = el('div', 'thm-root');
      // 浏览器翻译扩展会把数字再塑一遍（页面上成对出现 3534 / 1866、0.90× 之类），
      // 交易读数不能被「翻译」改写，整块标成不翻译。
      root.setAttribute('translate', 'no');
      root.classList.add('notranslate');
      host.append(root);

      // 顶栏
      const bar = el('div', 'thm-bar');
      const stamp = el('span', null, '读数读取中…');
      const hint = el('span', null, '只读接口 · 不重算分数');
      const grow = el('span', 'thm-grow');
      const btn = el('button', 'thm-btn', '刷新');
      btn.type = 'button';
      bar.append(stamp, hint, grow, btn);
      root.append(bar);

      let cleanup = null;
      let hasPainted = false;

      function showLoading() {
        if (hasPainted) {
          hint.textContent = '刷新读数中…';
          return;
        }
        const box = el('div', 'thm-loading');
        box.append(el('i', 'thm-spin'), el('span', null, '正在读取市场情绪与恐慌分位…'));
        root.textContent = '';
        root.append(bar, box);
      }

      function showMessage(text) {
        const msg = el('div', 'thm-msg');
        msg.textContent = text;
        root.textContent = '';
        root.append(bar, msg);
      }

      async function load() {
        showLoading();
        let emotion = null;
        let panic = null;
        let meta = null;
        let emotionErr = null;
        let panicErr = null;
        await Promise.all([
          ctx.api.get('/api/p/emotion/payload?history_days=' + EMOTION_WINDOW)
            .then((v) => { emotion = v; })
            .catch((err) => { emotionErr = err; }),
          ctx.api.get('/api/panic')
            .then((v) => { panic = v; })
            .catch((err) => { panicErr = err; }),
          ctx.api.get('/meta')
            .then((v) => { meta = v; })
            .catch(() => { meta = null; }),   // 口径元信息拿不到不阻断页面：断点用常量兜底，行数显示「缺」
        ]);

        // 四维拆解：上游事实（晋级率、全A中位/量能的分位与原始值）由本层透传给插件后端，
        // 四维打分只在后端算一处（见 dims.py）。上游缺哪个就不传，后端会把该项标「缺」。
        // **恐慌侧只在「/api/panic 的 trade_date 等于情绪侧数据日」时透传**：非交易时段
        // （如零点后至开盘前）该接口会按设计「回落到库内最后一行」并标 mode=closed，
        // 拿它当今日读数就是拿隔夜旧行冒充——一律不传，后端标缺。
        let dims = null;
        let dimsErr = null;
        try {
          const params = new URLSearchParams();
          const set = (k, v) => { const n = num(v); if (n !== null) params.set(k, String(n)); };
          const todayDate = emotion && emotion.today ? String(emotion.today.date || '') : '';
          const panicFresh = !!(panic && todayDate && String(panic.trade_date || '') === todayDate);
          if (emotion && emotion.today) {
            set('promo_rate', emotion.today.promotion_2b);
            set('promo_base', emotion.today.promotion_base);
          }
          if (panic && panicFresh) {
            const items = {};
            for (const it of (panic.items || [])) items[it.key] = it;
            if (items.median) { set('panic_median', items.median.value); set('panic_median_q', items.median.percentile); }
            if (items.amount) { set('panic_amount', items.amount.value); set('panic_amount_q', items.amount.percentile); }
          }
          const qs = params.toString();
          dims = await ctx.api.get('/dims' + (qs ? '?' + qs : ''));
        } catch (err) {
          dimsErr = err;   // 四维拿不到不影响上方读数：该段显示「缺」+ 原因
        }

        const today = (emotion && emotion.today) || null;
        if (!today) {
          showMessage(
            '情绪指数取不到，本页不出读数（缺数据不填 0）。\n' +
            '接口：GET /api/p/emotion/payload?history_days=60\n' +
            '原因：' + (emotionErr ? String(emotionErr.message || emotionErr) : '返回里没有 today') + '\n' +
            '补数据：检查 data/track_pool.db::sentiment 是否有 ts=\'close\' 行。'
          );
          return;
        }
        const hist = (emotion.history || []).slice(-EMOTION_WINDOW);
        const pdates = {};
        for (const p of ((panic && panic.series) || [])) pdates[p.date] = p;
        // 只有在「接口数据日 = 情绪侧数据日」时，才把它的当天点并进曲线（否则该接口
        // 已按设计回落到库内旧行，再并进来就是把隔夜旧值画成今日点）
        if (panic && today && String(panic.trade_date || '') === String(today.date || '') && num(panic.value) !== null) {
          pdates[panic.trade_date] = { date: panic.trade_date, value: panic.value };
        }

        const prev = hist.length > 1 ? hist[hist.length - 2] : null;
        hasPainted = true;
        cleanup = renderThermometer({
          root, bar, stamp, hint,
          d: { emotion, panic, meta, today, hist, prev, pdates, panicErr, dims, dimsErr },
          calm: () => { if (cleanup) { cleanup(); cleanup = null; } },
        });
      }

      btn.addEventListener('click', function () { load(); });
      await load();
    },

    async unmount() {
      // 图表只挂了 mousemove 监听，节点随卡片移除即失效；无定时器需要清。
    },
  }],
};
