# 复权因子对账与自愈方案（2026-12-07 定稿，待落地）

> 起因：面板「日线本地库优先」上线前复核，发现本地前复权因子会**静默**少一次除权息。
> 本文件是顾问评审后的落地方案，不是已完成项。P0 起按顺序做，每步有验收。

## 1. 现象与根因（已实测）

- 本地 `factor` 由 vipdoc 的 gbbq 文件（通达信客户端离线缓存，最后更新 **2026-11-23**）解析而成；
  之后发生的除权息没进文件，`track_local_daily.py` 每次仍用同一份旧文件整票重算 → 缺口反复写回。
- 实例：`000333.SZ` 2026-11-30 每 10 股派 5 元未入库 → 11-30 之前历史前复权价整体偏高 **0.50 元**。
- 全市场：5574 只里 **76 只**有此类缺口（已用 `track_gbbq_patch.py` 补 45931 行 factor，000333 复核对齐）。
- 补后仍 **11/121** 只有 0.01–0.30 元差异，属「事件集合相同、前复权价不同」——
  不是缺事件，需单独定性（疑似累乘公式/类别过滤/eltdx 自身不自洽）。

## 2. 目标结构（顾问定稿）

在 `track_pool.db` 内把权息事件独立成表，切断 gbbq 文件对 factor 的直接覆写权：

| 层 | 职责 | 落点 |
|---|---|---|
| 事件事实层 | `corp_action(ts_code, event_date, category, m, c, source, updated_at)` + `factor_health`；因子只从 `corp_action` 算 | `track_pool.db` |
| 采集层 | 盘后增量：先用本地 kline 扫「未复权昨收 vs 今开」异常跳空筛疑似除权票（正常日 0–几十只），只对疑似票拉 eltdx `capital_changes`；每周五全市场兜底 | 盘后链 |
| 对账/自愈层 | 每票取 1 个早期锚点（近 240 根起点日）比对本地 vs eltdx 前复权价；缺事件→自动补+重算+复核（`auto_healed`）；集合一致但仍有差→进 `known_diff` 隔离，人工定论 | 盘后链 |
| 告警/降级层 | 黄灯：有自愈 / gbbq mtime 落后 >1 交易日 / 新增未解释差异 1–5 只；红灯：自愈后仍不收敛、未解释差异 >5 只 → 运行期强制 `/api/kline` 回退 eltdx | 盘后链 + 接口 |

**两源不一致以谁为准**：运行期以 eltdx 为准（本地段与 eltdx 末段口径不一致会产生假跳空）；
真相定论必须查交易所/巨潮实施公告，不在两源里拍脑袋选。

## 3. 静默丢失的三道防线

1. **写库门禁（防回退断言）**：重算某票前校验 `new_event_count >= old_event_count` 且
   `new_last_event_date >= old_last_event_date`（除非 `--force-rebuild`）。直接封死「旧文件覆盖新补丁」。
2. **接口衔接门禁**：`PANEL_KLINE_LOCAL=1` 时，用补最后一根时的重合日比对
   `abs(local_close - eltdx_close) <= 0.01`；不通过→当次请求透明回退 eltdx 现取，并记 `factor_health`。
3. **前端状态灯**：`/api/health/factor` 驱动，显示模式（LOCAL/FALLBACK）、最近对账日、当日自愈数、未解释差异数；黄/红可点开看异常票。

## 4. 落地顺序与验收

- **P0（先做）**：11 只差异的书面定论（查公告 + 查 `category != 1` 事件 + 核 `build_cum` 公式）；
  `track_local_daily.py` 加防回退断言。
  验收：空跑一次增量，`000333.SZ` factor 保持 `(1.0, -4.3)` 不被回滚；陈旧 gbbq 明确报错/告警。
- **P1**：`corp_action`/`factor_health` 落库，因子改从 `corp_action` 算；盘后增量 + 单日跳空自愈；
  开关 `FACTOR_SOURCE=eltdx|gbbq`。
  验收：清空 factor 仅从 `corp_action` 全量重建，全市场单锚点比对（除 known_diff）价差 >0.01 元票数 = 0；连跑两次幂等。
- **P2**：接口重合日断言 + 自动降级；`/api/health/factor` + 前端状态灯。
  验收：注入故障（删 000333 的 2026-11-30 事件并重算），`PANEL_KLINE_LOCAL=1` 下请求该票必须自动降级且价格与 eltdx 一致，状态灯转红；跑一次自愈后转绿。
- **P3**：每周全市场兜底；连续 5 个交易日无未解释差异，再把 `PANEL_KLINE_LOCAL=1` 设为默认。

## 5. 现状（2026-12-07 03:15）

- `PANEL_KLINE_LOCAL` **默认关**，生产 8810 行为未变。
- `track_gbbq_patch.py` 已落地（幂等、只补不改历史口径、只 UPDATE 变化的 factor 行）。
- **未做**：P0 的防回退断言与 11 只定论。**风险**：下一次盘后 `track_local_daily` 会覆盖本次 76 只补丁。
