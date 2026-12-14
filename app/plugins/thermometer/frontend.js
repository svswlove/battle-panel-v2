// ============================================================================
// 情绪温度计 · 前端入口（projects/panel-v2，import 期零 DOM 副作用）
// ----------------------------------------------------------------------------
// 布局：Hero 弧形玻璃温度计仪表 + 伴随 KPI/操作姿态 Bento + 维度拆解 250 日分位标尺 Bento
//       + 近 60 日趋势 SVG（玻璃渐变面积填充 + 冰点/过热区间带 + 悬浮十字详情）+ 预警与动作。
// 只读各 owner 接口，不重算情绪分、不重算恐慌广度，缺数据一律标「缺」，不补值、不填 0。
// 两处口径：
//   1. 恐慌广度 `panic_score` 低值=恐慌、越高越热，与情绪指数同向；
//   2. 恐慌口径断点：此前三项口径 / 此后四项含量能，断点两侧不连线比较。
// ============================================================================

import { injectStyle } from './frontend/css.js';
import {
  EMOTION_WINDOW, num, pctRank, burstRate, splitSegments, decide, bandOf,
  heroZoneOf, buildGaugeGeometry, buildDimRulerModel, buildPrevComparisonModel,
  normDate8, fmtSignedPct, resolveLiveState, el,
} from './frontend/helpers.js';
import { extractZtLiveProgress, resolveBurstState } from './frontend/live_panels.js';
import { renderThermometer } from './frontend/sections.js';

export {
  num, pctRank, burstRate, splitSegments, decide, bandOf,
  heroZoneOf, buildGaugeGeometry, buildDimRulerModel, buildPrevComparisonModel,
  normDate8, fmtSignedPct, resolveLiveState, extractZtLiveProgress, resolveBurstState,
};

const LIVE_POLL_MS = 60000;
let activeCleanup = null;

export default {
  cards: [{
    id: 'thermometer.main',
    title: '情绪温度计',
    slot: 'main',
    order: 74,
    async mount(host, ctx) {
      if (this._thm && typeof this._thm.dispose === 'function') {
        this._thm.dispose();
        this._thm = null;
      }
      injectStyle();
      const root = el('div', 'thm-root');
      root.setAttribute('translate', 'no');
      root.classList.add('notranslate');
      host.append(root);

      const bar = el('div', 'thm-bar');
      const stamp = el('span', 'thm-bar-stamp', '读数读取中…');
      const hint = el('span', null, '只读接口 · 不重算分数');
      const grow = el('span', 'thm-grow');
      const btn = el('button', 'thm-btn', '刷新');
      btn.type = 'button';
      bar.append(stamp, hint, grow, btn);
      root.append(bar);

      let hasPainted = false;
      let loadSeq = 0;
      let alive = true;
      let inFlight = false;
      let pollTimer = null;

      function clearPollTimer() {
        if (pollTimer !== null) {
          clearInterval(pollTimer);
          pollTimer = null;
        }
      }

      function syncPollTimer(shouldPoll) {
        clearPollTimer();
        if (!alive || !shouldPoll) return;
        pollTimer = setInterval(() => {
          if (!alive) {
            clearPollTimer();
            return;
          }
          if (inFlight) return;
          load({ silent: true });
        }, LIVE_POLL_MS);
      }

      function showLoading(silent) {
        if (hasPainted) {
          if (!silent) hint.textContent = '刷新读数中…';
          return;
        }
        if (silent) return;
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

      async function load(opts) {
        if (!alive) return;
        const silent = !!(opts && opts.silent);
        const manual = !!(opts && opts.manual);
        const seq = ++loadSeq;
        inFlight = true;
        showLoading(silent);
        try {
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
              .catch(() => { meta = null; }),
          ]);
          if (!alive || seq !== loadSeq) {
            if (!alive) clearPollTimer();
            return;
          }

          let dims = null;
          let dimsErr = null;
          try {
            const params = new URLSearchParams();
            const set = (k, v) => { const n = num(v); if (n !== null) params.set(k, String(n)); };
            const todayDate = emotion && emotion.today ? normDate8(emotion.today.date || emotion.asof) : '';
            const panicFresh = !!(panic && todayDate && normDate8(panic.trade_date) === todayDate);
            if (emotion && emotion.today) {
              set('promo_rate', emotion.today.promotion_2b);
              set('promo_base', emotion.today.promotion_base);
              if (emotion.today.promotion_label) {
                params.set('promo_label', String(emotion.today.promotion_label));
              }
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
            dimsErr = err;
          }
          if (!alive || seq !== loadSeq) {
            if (!alive) clearPollTimer();
            return;
          }

          const today = (emotion && emotion.today) || null;
          if (!today) {
            clearPollTimer();
            showMessage(
              '情绪指数取不到，本页不出读数（缺数据不填 0）。\n'
              + '接口：GET /api/p/emotion/payload?history_days=60\n'
              + '原因：' + (emotionErr ? String(emotionErr.message || emotionErr) : '返回里没有 today') + '\n'
              + '补数据：检查 data/track_pool.db::sentiment 是否有 ts=\'close\' 行，或检查 kline 日线与 stock_names.json。'
            );
            return;
          }

          const hist = (emotion.history || []).slice(-EMOTION_WINDOW);
          const pdates = {};
          for (const p of ((panic && panic.series) || [])) pdates[p.date] = p;
          if (panic && today && normDate8(panic.trade_date) === normDate8(today.date) && num(panic.value) !== null) {
            pdates[today.date] = { ...(pdates[today.date] || {}), date: today.date, value: panic.value };
            if (panic.trade_date && panic.trade_date !== today.date) {
              pdates[panic.trade_date] = { ...(pdates[panic.trade_date] || {}), date: panic.trade_date, value: panic.value };
            }
          }

          const prev = hist.length > 1 ? hist[hist.length - 2] : null;
          const live = resolveLiveState(emotion, today);
          const shouldPoll = Boolean(live.isLive || live.livePhase === 'PREOPEN');
          hasPainted = true;
          activeCleanup = renderThermometer({
            root, bar, stamp, hint,
            d: { emotion, panic, meta, today, hist, prev, pdates, panicErr, dims, dimsErr },
            calm: () => { if (activeCleanup) { activeCleanup(); activeCleanup = null; } },
          });
          syncPollTimer(shouldPoll);
          if (manual && typeof document !== 'undefined' && typeof CustomEvent === 'function') {
            document.dispatchEvent(new CustomEvent('panel:toast', {
              detail: { text: live.isLive ? '情绪温度计已刷新（实时）' : '情绪温度计已刷新' },
            }));
          }
        } finally {
          if (seq === loadSeq) inFlight = false;
        }
      }

      btn.addEventListener('click', function () { load({ manual: true }); });
      this._thm = {
        load,
        dispose() {
          alive = false;
          clearPollTimer();
        },
      };
      await load();
    },

    async onSimClockChange(ev) {
      if (!ev || (!ev.dateChanged && !ev.revealChanged)) return;
      if (!this._thm || typeof this._thm.load !== 'function') return;
      await this._thm.load({ silent: true });
    },

    async unmount() {
      if (this._thm) {
        this._thm.dispose();
        this._thm = null;
      }
      if (activeCleanup) {
        activeCleanup();
        activeCleanup = null;
      }
    },
  }],
};
