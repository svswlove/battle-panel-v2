# 复权因子对账与自愈方案（2026-12-07 落地）

> 起因：面板「日线本地库优先」上线前复核，发现本地前复权因子会**静默**少一次除权息。
> 本文是顾问评审后的方案 + 当晚落地结果。P0–P2 已完成，P3（把本地优先设为默认）待观察。

## 1. 现象与根因（实测）

- 本地 `factor` 由 vipdoc 的 gbbq 文件（通达信客户端离线缓存，最后更新 **2026-11-23**）解析；
  之后发生的除权息没进文件，`track_local_daily.py` 每次仍用同一份旧文件整票重算 → 缺口反复写回。
- 实例：`000333.SZ` 2026-11-30 每 10 股派 5 元未入库 → 11-30 之前历史前复权价整体偏高 **0.50 元**。
- 全市场：5574 只里 **76 只**有此类缺口（`track_gbbq_patch.py` 补 45931 行 factor）。
- **第二层根因（当晚新发现）**：还有 346 只票的 factor 与权息事件对不上——事件在库里、
  因子却没重算（或个别日期缺行）。它们不是"两源分歧"，是**本地自己的残账**。

## 2. 结构（已落地）

| 层 | 职责 | 落点 |
|---|---|---|
| 事件正本 | `corp_action(ts_code, event_date, m, c, source, updated_at)`，`source ∈ gbbq/eltdx/manual`；**加法口径**：gbbq 只能加、删不掉别人补的 | `track_pool.db` |
| 冲突台账 | `corp_action_conflict`：同日期两源参数不一致只记不判（等人查公告） | 同上 |
| 采集 | ① 每日盘后 `track_local_daily` 把 gbbq 事件并入正本；② `track_gbbq_patch` 用 eltdx 补缺 | 盘后链 |
| 对账/自愈 | `track_factor_reconcile.py`：本地 vs eltdx 前复权价逐日比 240 根 → ok / auto_healed / known_diff | 盘后链 |
| 健康台账 | `factor_health(ts_code, status, anchor_date, local_close, remote_close, diff, checked_at, detail)` | 同上 |
| 门禁 | 写库：事件指纹回退则拒写；接口：`factor_health` 判过不可信的票本地日线不用 | `track_local_daily` / `kline` 插件 |
| 状态灯 | `GET /api/health/factor` → 顶栏「因子 LOCAL ✓ / N 只待查」 | 面板 |

**指数码不进权息表**：eltdx 权息接口只收 6 位数字，给 `000001.SH`（上证指数）拉会拿到
`000001`（平安银行）的分红 → 指数被减掉 0.61 点。`is_index_like()` 在 `import_events`
入口直接拒收（SH 000/880/999、SZ 399），`purge_index_events()` 清历史残留；面板侧指数
日线也不走本地库（本地指数序列与 eltdx 有 0.6 点级差异，没弄清前不拿它当底）。

**两源不一致以谁为准**：运行期以 eltdx 为准（本地段与 eltdx 末段口径不一致会产生假跳空）；
真相定论必须查交易所/巨潮实施公告。当晚 346 只全部通过"用正本重算因子"收敛，
没有一只是真正的参数分歧——说明先把本地账做对，比急着判谁对更重要。

## 3. 静默丢失的三道防线

1. **写库门禁**：重算某票前校验 `new_event_count >= old_event_count` 且
   `new_last_event_date >= old_last_event_date`（`--force` 可越）。旧文件永远覆盖不了新补丁。
2. **接口门禁**：`PANEL_KLINE_LOCAL=1` 时，`factor_health` 里 `known_diff/mismatch` 的票
   本地日线一律不用 → 当次请求回退 eltdx。即使盘后链漏检，看盘也不会看到错价。
3. **状态灯**：绿=全部对得上（自愈是正常工作，只在文字里报数）；黄=未解释差异 1–5 只；红=补后不收敛或 >5 只。点开看具体票。

## 4. 当晚落地结果（2026-12-07 00:00）

- `corp_action`：64154 条事件 / 6012 票（gbbq 64079 + eltdx 75）。
- 全市场对账 5574 只，耗时 161 秒：**ok 5227 / auto_healed 346 / 未解释 0**。
  - `auto_healed` 全部是“因子重算”收敛（如 301282 重算 1016 行、000513 重算 1276 行）；
  - 北交所 920xxx 的缺因子行也在这一步补齐（如 920879 重算 242 行）。
- 修完写入端后再跑一次全市场（158 秒）：**5573 ok / 1 skipped_index / 0 自愈 / 0 未解释**——
  即重跑幂等，账已齐。
- `000333.SZ` 复核：与 eltdx 完全对齐（差 0.0），`corp_action` 15 条事件含 2026-11-30 派 5 元。
- **写入端第二个缺陷（当晚抓出并修）**：`track_local_daily` 旧写法是「DELETE 整票 + 只插 vipdoc 日期」
  → vipdoc 没有、库里有的日期（从 eltdx 补进来的历史、北交所）factor 行被删，前复权价退回未复权
  （实测 920519.BJ 2025-12-09 因此差 0.30 元）。改为按 **kline 全部日期**算系数、`INSERT OR REPLACE`，
  再删 kline 里不存在的孤儿行。修后 `--force` 重算四只复核票，最大差仍为 0.0 / 0.0043。
- 生产 8810 的取数口径未变：`PANEL_KLINE_LOCAL` 仍默认关。

## 5. 待做

- **P3**：把 `track_factor_reconcile --all` 接进盘后链（在 `track_local_daily` 之后）；
  连续 5 个交易日无未解释差异后，再把 `PANEL_KLINE_LOCAL=1` 设为默认。
- 每周五做一次全市场兜底对账（当前就是全市场，成本 161s，可直接每天跑）。
- 若将来出现真 `known_diff`：查巨潮/交易所实施公告定论，不许在两源里挑一个直接改。
