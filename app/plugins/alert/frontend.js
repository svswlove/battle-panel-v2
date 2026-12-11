// 预警页卡片（2026-11-07 预警页重建任务书 §二；01:50 按主人要求改卡片式）
//
// 布局口径（主人原话）：
//   · 按股票一张卡，防线做成徽标——还活着的点亮，已经破了的熄灭；
//   · 启用的卡正常显示，被临时冻结的卡整卡变灰。
//
// 只做提醒：页面里**没有**任何下单、持仓、账户、仓位入口（§七 禁止事项）。
// 数据全部来自一个读端点 `/api/p/alert/alert/list`；写全部走 `/api/p/alert/alert/write`。
// 状态/出口/来源/类型的中文名一律后端下发（唯一源 = engine/common/alert_schema.py + add_alert.TYPE_CN），
// 徽标文案也由后端拼好（`badge` 字段），前端只负责画。


import { esc, fmtNum } from '/web/shared/format.js';
import { ensureCss } from './frontend/css.js';
import { unlockAudio, beep, renderForm, createCardInteractions } from './frontend/form.js';
import { renderDp } from './frontend/decision.js';

const num = (v, d) => fmtNum(v, d == null ? 2 : d, '—');
const div = (cls, txt) => { const d = document.createElement('div'); if (cls) d.className = cls; if (txt != null) d.textContent = txt; return d; };
const btn = (label, cls, act, data) => {
  const b = document.createElement('button');
  b.type = 'button'; b.className = 'al-btn' + (cls ? ' ' + cls : '');
  b.textContent = label;
  Object.entries(data || {}).forEach(([k, v]) => { b.dataset[k] = String(v); });
  if (act) b.dataset.act = act;
  return b;
};
export default {
  cards: [{
    id: 'alert.main',
    title: '预警',
    slot: 'main',
    order: 40,
    refreshEvery: 15000,
    async mount(root, ctx) {
      ensureCss();
      root.textContent = '';
      const wrap = div('al-card');
      root.append(wrap);

      const st = {
        data: null, formOpen: false, lastFlowTs: null, booted: false,
        loading: false,
        soundOn: false, msg: '', msgErr: false, open: {},
        dp: null, dpErr: '', dpOpen: {},
        form: { type: 'PRICE_BELOW', code: '', name: '', value: '', line: 'white', ma: 'ma5',
                dir: 'down', target: 'auto', window: '09:35-14:55', source: 'session' },
      };

      const post = (body) => ctx.api.post('/alert/write', body);



      function stateText(p) {
        // 2026-11-07：PUSHED 只代表「出口已执行」，要把送达程度接在后面（入队/已发出/已确认）
        // 2026-11-11：来源 auto 命中后不触达（静默），显示「命中·静默」而不是「已交付」
        const base = p.state_cn || p.state || '';
        const dv = p.delivery || {};
        if (p.state === 'PUSHED' && dv.status === 'silent') return '命中·静默';
        if (p.state === 'PUSHED' && dv.status_cn) return base + '·' + dv.status_cn;
        return base;
      }

      function originChip(p) {
        const el = div('org o-' + (p.origin || 'auto'), p.origin_cn || '');
        el.title = p.notify ? '来源：' + (p.origin_cn || '') + '（命中会推送）'
          : '来源：' + (p.origin_cn || '') + '（只落盘，不推 QQ / 不弹窗 / 不出声）';
        return el;
      }

      function planRow(p) {
        const row = div('wc-row' + (p.lit ? '' : ' dead'));
        const left = div('', (p.badge || '') + ' · ' + stateText(p));
        const mid = div('', '');
        mid.append(div('', p.condition_text || ''));
        if (p.broken) {
          mid.append(div('wc-foot', '已跌破（关注池判破 ' + (p.broken_since || '') + '）'));
        }
        const cr = p.close_review || null;
        if (cr && cr.result) {
          const d = cr.result === '回踩不破'
            ? `收盘确认：低 ${fmt(cr.low)} 碰过，收 ${fmt(cr.close)} 守住`
            : (cr.result === '跌破'
              ? `收盘确认：低 ${fmt(cr.low)} 碰过，收 ${fmt(cr.close)} 跌破了`
              : `收盘确认：${cr.result}`);
          mid.append(div('wc-foot', d));
        }
        const ops = div('ops');
        ops.append(btn(p.enabled ? '停' : '启', '', 'toggle', { dp: p.dp_id, en: p.enabled ? '1' : '0' }));
        ops.append(btn('删', 'danger', 'remove', { dp: p.dp_id }));
        row.append(left, mid, ops);
        const foot = div('wc-foot', (p.kind_cn || '') + ' · ' + (p.window || '—') + ' · ');
        foot.append(originChip(p));
        left.append(foot);
        return row;
      }

      const fmt = (v) => (v == null || !isFinite(Number(v)) ? '—' : Number(v).toFixed(2));

      const { closeCardMenu, openCardMenu, startPress } = createCardInteractions({ st, post, render, load, div, wrap });

      function card(g) {
        const frozen = !!g.frozen;
        const el = div('wc' + (frozen ? ' frozen' : '') + (g.exit === 'L1' ? ' sys' : (g.lit ? ' armed' : '')));

        el.dataset.key = g.key;
        const hd = div('wc-hd');
        const nameEl = div('wc-name', g.name || g.code || '—');
        if (g.code) {
          // 壳的 K 线桥（capture 阶段）认得这两个属性：点名称直接弹 K 线弹窗
          nameEl.dataset.openKline = g.code;
          nameEl.dataset.openName = g.name || '';
          nameEl.title = '点名称看 K 线（右键更多）';
        }
        hd.append(nameEl);
        if (g.code) hd.append(div('wc-code', g.code));
        if (frozen) hd.append(div('wc-tag', '已冻结'));
        hd.append(div('wc-count', g.total + ' 道 · ' + g.lit + ' 亮'));
        hd.onclick = () => { st.open[g.key] = !st.open[g.key]; render(); };
        hd.title = '左键展开明细，右键菜单';
        el.addEventListener('contextmenu', (ev) => {
          ev.preventDefault();
          openCardMenu(ev.clientX, ev.clientY, g);
        });
        // 拖动落点：拖到哪张卡上就插到它前面
        el.addEventListener('pointerdown', (ev) => startPress(ev, g.key, el));
        const fr = document.createElement('button');
        fr.type = 'button'; fr.className = 'wc-freeze';
        fr.textContent = frozen ? '恢复' : '冻结';
        fr.dataset.act = 'freeze';
        fr.dataset.key = g.key;
        fr.dataset.code = g.code || '';
        fr.dataset.exit = g.exit || '';
        fr.dataset.en = frozen ? '1' : '0';
        hd.append(fr);
        el.append(hd);

        const badges = div('wc-badges');
        (g.plans || []).forEach(p => {
          const b = document.createElement('button');
          b.type = 'button';
          const near = typeof p.prox === 'number';
          b.className = 'bdg ' + (p.lit ? 'lit' : 'dead') + (near ? ' near' : '') + (p.hot ? ' hot' : '') + (p.broken ? ' broken' : '') + (p.origin === 'auto' ? ' au' : '');
          if (near) {
            if (b.style && b.style.setProperty) b.style.setProperty('--prox', String(p.prox));
            else b.style['--prox'] = String(p.prox);
          }
          b.title = (p.theme || '') + '｜' + stateText(p) + '｜' +
            (typeof p.dist_pct === 'number' ? '离防线 ' + p.dist_pct.toFixed(1) + '%' : '') + '｜' +
            (p.window || '') + '｜' + (p.origin_cn || '') + (p.notify ? '（会推送）' : '（不推送）');
          b.dataset.act = 'badge';
          b.dataset.dp = p.dp_id;
          const dot = document.createElement('span'); dot.className = 'dot';
          b.append(dot, document.createTextNode(p.badge || p.kind_cn || ''));
          badges.append(b);
        });
        el.append(badges);

        const foot = div('wc-foot');
        foot.append(div('', '亮 ' + g.lit + ' / ' + g.total));
        if (typeof g.push === 'number' && g.push < g.total) {
          foot.append(div('', '会推送 ' + g.push));
        }
        const hitTs = (g.plans || []).filter(p => p.last_hit && p.last_hit.ts)
          .map(p => String(p.last_hit.ts)).sort();
        if (hitTs.length) foot.append(div('', '最近命中 ' + hitTs[hitTs.length - 1].slice(5, 16)));
        if (g.exit === 'L1') foot.append(div('', '系统级 · 唤醒夏天'));
        el.append(foot);

        if (st.open[g.key]) {
          const rows = div('wc-rows');
          (g.plans || []).forEach(p => rows.append(planRow(p)));
          el.append(rows);
        }
        return el;
      }



      function render() {
        closeCardMenu();
        const d = st.data || {};
        wrap.textContent = '';

        const top = div('al-top');
        const k = div('al-kpis');
        const stats = d.stats || {};
        [['监控中', stats.monitoring || 0], ['今日命中', stats.hit_today || 0],
         ['启用', stats.enabled || 0], ['手工关闭', stats.closed || 0]].forEach(([n, v]) => {
          const b = div('al-kpi'); b.innerHTML = '<b>' + esc(v) + '</b>' + esc(n); k.append(b);
        });
        top.append(k, div('al-spacer'));

        const chBox = div('al-ch');
        const chNames = { page: '页内', sound: '声音', qq: 'QQ' };
        const ch = d.channels || {};
        Object.keys(chNames).forEach(code => {
          const on = !!ch[code];
          if (code === 'sound') st.soundOn = on;
          chBox.append(btn(chNames[code] + (on ? ' ✓' : ''), 'al-chbtn' + (on ? ' on' : ''), 'ch', { ch: code }));
        });
        top.append(chBox, btn('收盘确认', '', 'review'), btn('＋ 新增预警', 'pri', 'form-open'));
        wrap.append(top);
        if (st.msg) wrap.append(div('al-msg' + (st.msgErr ? ' err' : ''), st.msg));
        wrap.append(renderForm(d, { st, div, btn, render }));
        wrap.append(renderDp({ st, div, btn }));

        // ---- 条件（按股票一张卡）
        const groups = d.groups || [];
        const bo = stats.by_origin || {};
        const pushN = (bo.manual || 0) + (bo.review || 0);
        wrap.append(div('al-sec', '条件（' + (d.plans || []).length + ' 条 / ' + groups.length + ' 只'
          + ' · 会推送 ' + pushN + (bo.auto ? ' · 自选池静默 ' + bo.auto : '') + '）'));
        const grid = div('al-grid');
        if (!groups.length) grid.append(div('al-empty', '还没有条件。用右上「新增预警」，或在 K 线图上右键「设置预警」。'));
        groups.forEach(g => grid.append(card(g)));
        wrap.append(grid);

        // ---- 今日流水
        const flow = d.flow || [];
        wrap.append(div('al-sec', '今日流水（' + flow.length + '）'));
        const fl = div('al-flow');
        if (!flow.length) fl.append(div('al-empty', '今日还没有状态跃迁。监控中的条件进入窗口后会在这里留痕。'));
        const cn = {};
        ((d.enums && d.enums.states) || []).forEach(x => { cn[x.code] = x.name; });
        flow.slice(0, 30).forEach(r => {
          const row = div('al-fr');
          row.append(div('t', String(r.ts || '').slice(11)));
          row.append(div('s', (r.theme || r.dp_id || '') + '　' +
            (cn[r.from] || r.from || '—') + ' → ' + (cn[r.to] || r.to || '—') +
            (r.reason ? '　' + r.reason : '')));
          const dsc = [];
          (r.trigger_values || []).forEach(t => dsc.push(t.metric + '=' + num(t.value, 3)));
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
        wrap.append(fl);

        // ---- 今日异动（只读）
        const todo = d.todo || {};
        wrap.append(div('al-sec', '今日异动（只读，来自 alert_todo）'));
        const td = div('al-todo');
        (todo.alerts || []).slice(0, 8).forEach(a => {
          td.append(div('al-td ' + (a.level === 'danger' ? 'danger' : ''),
            '· ' + (a.message || '') + (a.ts ? '（' + String(a.ts).slice(11, 16) + '）' : '')));
        });
        (todo.todos || []).slice(0, 5).forEach(t => {
          td.append(div('al-td', '· ' + (t.text || '')));
        });
        if (!(todo.alerts || []).length && !(todo.todos || []).length) {
          td.append(div('al-empty', '今日无异动（非盘中快照时这里可能是上一交易日的）。'));
        }
        wrap.append(td);

        const nh = d.notify || {};
        wrap.append(div('al-note',
          '存储：' + ((d.paths && d.paths.store) || '—') + '\n' +
          'QQ 通道：' + (nh.configured ? '已配置' : '未配置') +
          (nh.last_ok_ts ? '，最近成功 ' + nh.last_ok_ts : '') +
          (nh.consecutive_fails ? '，连续失败 ' + nh.consecutive_fails : '') + '\n' +
          '徽标：亮 = 防线还在盯着；划掉 = 这道防线今天已经破了/已失效；带 ✓ = 收盘确认「回踩不破」（当天最低碰过、收盘没丢）。' +
          '点线边的徽标 = 自选池派生的（只记不推）。点股票名看 K 线，右键卡片有更多操作；按住卡片 0.3 秒可以拖动换位置（顺序会存下来，冻结也不动位置）；' +
          '默认排序 = 离防线最近的排前面，没行情的排最后。整卡冻结 = 这只票的预警全部暂停。' +
          '声音需先点一次「声音」开关解锁（浏览器限制）。'));

        bind(wrap);
      }

      async function load(force) {
        if (st.loading && !force) return;
        st.loading = true;
        try {
          const [d, dp] = await Promise.all([
            ctx.api.get('/alert/list'),
            ctx.api.get('/alert/decision_points').catch(e => ({ ok: false, detail: (e && e.message) || String(e) })),
          ]);
          st.dp = dp || null;
          st.dpErr = (dp && dp.ok === false) ? (dp.detail || dp.error || '接口异常') : '';
          const prev = st.lastFlowTs;
          st.data = d;
          const flow = d.flow || [];
          const newest = flow.length ? flow[0] : null;
          if (st.booted && newest && newest.ts !== prev) {
            const hits = flow.filter(r => r.ts !== prev && ['PUSHED', 'WOKEN'].indexOf(r.to) >= 0
              && r.origin !== 'auto');
            if (hits.length && (st.data.channels || {}).sound) beep();
          }
          if (newest) st.lastFlowTs = newest.ts;
          st.booted = true;
          render();
        } catch (e) {
          wrap.textContent = '';
          wrap.append(div('al-msg err', '加载失败：' + (e && e.message ? e.message : e)));
        } finally {
          st.loading = false;
        }
      }

      function bind(scope) {
        scope.querySelectorAll('[data-act]').forEach(el => {
          el.onclick = async (ev) => {
            if (ev && ev.stopPropagation) ev.stopPropagation();
            const act = el.dataset.act;
            if (act === 'form-open') { st.formOpen = true; st.msg = ''; render(); return; }
            if (act === 'form-close') { st.formOpen = false; st.msg = ''; render(); return; }
            if (act === 'badge') {
              const dp = el.dataset.dp;
              const g = (st.data.groups || []).find(x => (x.plans || []).some(p => p.dp_id === dp));
              if (g) { st.open[g.key] = true; st.msg = ''; render(); }
              return;
            }
            if (act === 'wake-switch') {
              // 唤醒总开关（2026-11-16）：关 = 不叫醒夏天，评估与事件落盘照常。
              // 关闭是「止血」方向，先弹一次确认防手滑；开启不拦。
              const on = el.dataset.en === '1';
              if (!on && typeof window !== 'undefined' && typeof window.confirm === 'function'
                  && !window.confirm('关闭后 wake_eval 不再新建会话叫醒夏天（评估照常跑、命中照常落盘、面板照常显示）。确定关闭？')) {
                return;
              }
              try {
                const r = await ctx.api.post('/alert/wake_switch', { enabled: on, by: 'panel' });
                if (!r || !r.ok) throw new Error((r && r.error) || '写入失败');
                st.msg = '唤醒总开关已' + (on ? '开启（会叫醒夏天）' : '关闭（不会叫醒夏天）') +
                  '（' + ((r.switch && r.switch.updated_at) || '') + '）';
                st.msgErr = false;
                await load(true);
              } catch (e) {
                st.msg = '切换唤醒开关失败：' + (e.message || e);
                st.msgErr = true;
                render();
              }
              return;
            }
            if (act === 'review') {              try {
                const r = await post({ action: 'review_close' });
                if (!r.ok) throw new Error(r.error || '确认失败');
                const s = r.stats || {};
                st.msg = '收盘确认（' + (r.trade_date || '') + '）：回踩不破 ' + (s['回踩不破'] || 0) +
                  ' 条，跌破 ' + (s['跌破'] || 0) + ' 条，未触及 ' + (s['未触及'] || 0) + ' 条';
                st.msgErr = false;
                await load(true);
              } catch (e) { st.msg = '确认失败：' + (e.message || e); st.msgErr = true; render(); }
              return;
            }
            if (act === 'freeze') {
              const on = el.dataset.en === '1';
              try {
                const r = await post({ action: 'toggle_group', code: el.dataset.code,
                  exit: el.dataset.exit, enabled: on });
                if (!r.ok) throw new Error(r.error || '写入失败');
                await load(true);
              } catch (e) { st.msg = '冻结失败：' + (e.message || e); st.msgErr = true; render(); }
              return;
            }
            if (act === 'ch') {
              const code = el.dataset.ch;
              const cur = Object.assign({}, (st.data && st.data.channels) || {});
              cur[code] = !cur[code];
              if (code === 'sound' && cur.sound) unlockAudio();
              try {
                const r = await post({ action: 'channels', channels: { [code]: cur[code] } });
                if (!r.ok) throw new Error(r.error || '写入失败');
                await load(true);
              } catch (e) {
                st.msg = '开关失败：' + (e.message || e); st.msgErr = true; render();
              }
              return;
            }
            if (act === 'toggle') {
              const en = el.dataset.en === '1';
              try {
                const r = await post({ action: 'toggle', dp_id: el.dataset.dp, enabled: !en });
                if (!r.ok) throw new Error(r.error || '写入失败');
                await load(true);
              } catch (e) { st.msg = '开关失败：' + (e.message || e); st.msgErr = true; render(); }
              return;
            }
            if (act === 'remove') {
              if (!window.confirm('删除这条预警？删除后不再提醒，流水保留。')) return;
              try {
                const r = await post({ action: 'remove', dp_id: el.dataset.dp });
                if (!r.ok) throw new Error(r.error || '删除失败');
                await load(true);
              } catch (e) { st.msg = '删除失败：' + (e.message || e); st.msgErr = true; render(); }
              return;
            }
            if (act === 'add') {
              const f = st.form;
              const body = {
                action: 'add', type: f.type, code: (f.code || '').trim(), name: (f.name || '').trim(),
                line: f.line, ma: f.ma, dir: f.dir, target: f.target,
                window: (f.window || '').trim() || '09:35-14:55', source: f.source,
                value: f.value === '' ? null : Number(f.value),
                dynamic: ['LINE_BELOW', 'MA_BELOW', 'MA_ABOVE'].indexOf(f.type) >= 0,
              };
              try {
                const r = await post(body);
                if (!r.ok) throw new Error(r.error || '写入失败');
                st.msg = r.duplicate ? '这条已经存在，没有重复加' :
                  ('已加入：' + (r.dp_id || '') + ((r.warnings || []).length ? '（' + r.warnings.join('；') + '）' : ''));
                st.msgErr = false;
                st.formOpen = false;
                await load(true);
              } catch (e) { st.msg = '加入失败：' + (e.message || e); st.msgErr = true; render(); }
              return;
            }
          };
        });
      }

      await load(false);
      return {
        refresh: () => load(false),
        unmount: () => { wrap.textContent = ''; },
      };
    },
  }],
};
