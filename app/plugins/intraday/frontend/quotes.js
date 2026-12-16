// intraday 卡 · 实时行情 KPI（.mq-kpi 小卡 + AMV/MA10 背景迷你线）
import { esc, num, pct, clsUp as cls } from './format.js';
import { kTsPlayable } from './research.js';

export const AMV_CODE_ALIAS = { '880008.SH': 'ALL' };
export const amvAlias = (code) => AMV_CODE_ALIAS[code] || code;
export const SPARK_TTL_MS = 20000;

export function kCode(tsCode, label, name) {
  const ts = tsCode == null ? '' : String(tsCode).trim();
  if (!kTsPlayable(ts)) return '<span class="k-nolink">' + esc(label || '—') + '</span>';
  return '<span class="k-name" data-open-kline="' + esc(ts) + '" data-open-name="'
    + esc(name == null ? '' : name) + '" title="' + esc(ts) + '">' + esc(label || ts) + '</span>';
}

export function mqCard(q, spark) {
  const idx = amvAlias(q.code);
  const d = (spark && spark[idx]) || {};
  return '<div class="kpi mq-kpi" data-idx="' + esc(idx) + '">'
    + '<svg class="mq-spark" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true">'
    + '<path class="mq-spark-amv" d="' + esc(d.amv || '') + '"></path>'
    + '<path class="mq-spark-ma" d="' + esc(d.ma10 || '') + '"></path></svg>'
    + '<div class="k">' + kCode(q.code, q.name, q.name)
    + ' <span class="muted" style="font-size:0.6875rem">' + esc(q.code) + '</span></div>'
    + '<div class="v">' + num(q.price, 2) + '</div>'
    + '<div class="' + cls(q.change_pct) + '">' + pct(q.change_pct) + '</div>'
    + '<div class="src">' + esc(q.quote_time || '') + ' ｜ ' + esc(q.source || '') + '</div></div>';
}

export function mqHtml(quotes, spark) {
  const mq = quotes || [];
  if (!mq.length) return '<p class="muted">行情源不可达（见 meta.source）</p>';
  return '<div class="grid">' + mq.map((q) => mqCard(q, spark)).join('') + '</div>';
}

export function sparkCodes(quotes) {
  const seen = new Set();
  (quotes || []).forEach((q) => { const c = amvAlias(q && q.code); if (c) seen.add(c); });
  return [...seen];
}
