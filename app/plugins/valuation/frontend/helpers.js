// valuation 卡片纯辅助函数（无 DOM 依赖，import 期零副作用，供 frontend.js 与离线单测共用）。

const STOCK_CODE_RE = /^\d{6}$/;

export function fmtSize(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
  return Math.round(n / 1024) + ' KB';
}

export function fmtAge(seconds) {
  const s = Number(seconds) || 0;
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + ' 分钟前';
  if (s < 86400) return Math.round(s / 3600) + ' 小时前';
  return Math.round(s / 86400) + ' 天前';
}

/**
 * 将 `/meta` 返回的产物元信息归一为外层工具条的新鲜度/偏旧警示胶囊状态。
 */
export function describeArtifactStatus(meta) {
  if (!meta || !meta.available) {
    return {
      state: 'missing',
      badge: '产物缺失',
      detail: '尚未生成，请先刷新数据',
      title: (meta && meta.reason) || '估值产物不存在',
    };
  }
  const timeText = String(meta.mtime_text || '未知时间');
  const sizeText = fmtSize(meta.size);
  const ageText = fmtAge(meta.age_seconds);
  if (meta.stale) {
    return {
      state: 'stale',
      badge: '偏旧警示',
      detail: `${timeText} · ${sizeText} · ${ageText}（建议重跑）`,
      title: `产物已超过 20 小时未更新（${ageText}），建议点击右侧「刷新数据」重新生成`,
    };
  }
  return {
    state: 'fresh',
    badge: '产物新鲜',
    detail: `${timeText} · ${sizeText} · ${ageText}`,
    title: `产物更新于 ${timeText}（${ageText}）`,
  };
}

/**
 * 基于父页 `data-theme-base`（优先）或计算后底色亮度推导 iframe `?mode=light|dark`。
 * 不使用 rgb/rgba 字面量正则，只提取数字通道值。
 */
export function resolvePanelMode(themeBase, bodyBgColor) {
  const base = String(themeBase || '').trim().toLowerCase();
  if (base === 'light' || base === 'dark') return base;
  const nums = String(bodyBgColor || '').match(/\d+(?:\.\d+)?/g);
  if (!nums || nums.length < 3) return 'dark';
  const lum = 0.299 * Number(nums[0]) + 0.587 * Number(nums[1]) + 0.114 * Number(nums[2]);
  return lum > 140 ? 'light' : 'dark';
}

/**
 * 从只读 iframe 文档中提取当前可见的 PEG 筛选股票列表（供 K 线多股并列透传）。
 * 优先定位触发股票所在的表（默认 `#poolTable`），保留表格当前筛选与排序顺序。
 */
export function collectFrameStockList(doc, targetCode) {
  if (!doc) return null;
  const poolTbl = doc.getElementById ? doc.getElementById('poolTable') : null;
  let tbl = null;
  const cleanTarget = String(targetCode || '').trim();
  if (cleanTarget && STOCK_CODE_RE.test(cleanTarget)) {
    const inPool = poolTbl && poolTbl.querySelector
      ? poolTbl.querySelector('tbody tr[data-code="' + cleanTarget + '"]')
      : null;
    const hit = inPool || (doc.querySelector
      ? doc.querySelector('table tbody tr[data-code="' + cleanTarget + '"]')
      : null);
    tbl = hit && hit.closest ? hit.closest('table') : null;
  }
  if (!tbl) tbl = poolTbl;
  if (!tbl || !tbl.querySelectorAll) return null;

  const rows = tbl.querySelectorAll('tbody tr[data-code]');
  const out = [];
  const seen = Object.create(null);
  for (let i = 0; i < rows.length; i++) {
    const tr = rows[i];
    if (tr.hidden || (tr.style && tr.style.display === 'none')) continue;
    const code = String((tr.dataset && tr.dataset.code) || tr.getAttribute('data-code') || '').trim();
    if (!STOCK_CODE_RE.test(code) || seen[code]) continue;
    seen[code] = 1;
    const rawName = (tr.dataset && tr.dataset.name) || tr.getAttribute('data-name') || '';
    out.push({ code, name: String(rawName).trim().slice(0, 24) });
  }
  return out.length >= 2 ? out : null;
}

/**
 * 校验并构造 `panel:open-kline` 详情载荷，附带当前 PEG 筛选列表。
 */
export function buildStockOpenDetail(doc, payload) {
  if (!payload || typeof payload !== 'object') return null;
  const code = String(payload.code == null ? '' : payload.code).trim();
  if (!STOCK_CODE_RE.test(code)) return null;
  const name = String(payload.name == null ? '' : payload.name).trim().slice(0, 24);
  const list = collectFrameStockList(doc, code);
  return list ? { code, name, list } : { code, name };
}

/**
 * 校验并构造 `panel:open-card`（跳板块卡）详情载荷。
 */
export function buildIndustryOpenDetail(payload) {
  if (!payload || typeof payload !== 'object') return null;
  const industry = String(payload.name == null ? '' : payload.name).trim().slice(0, 40);
  if (!industry) return null;
  return { pluginId: 'sector', args: { industry } };
}
