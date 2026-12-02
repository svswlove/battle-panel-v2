# event 插件契约（事件页 · 一期）

> 2026-11-21 ｜ 数据正本 = `OH-Works/任务书/2026-11-21_事件时间轴设计.md` §2（字段/值域一律以那份为准，本文件只写**取数通道与页面口径**）

## 1. 是什么

「事件」是台账的**纵向**时间轴：一条事件一份台账，节点是政策/产业的台阶，跨度以月计。
与「消息」（日频、刚刚发生了什么）是两层东西——消息页的禁用「时间轴」按钮已按任务书 §3.1 撤掉。

## 2. 数据通道（只读）

| 层 | 名字 | 位置 |
|---|---|---|
| core 白名单 | `READABLE_TEXT_DIR["event_ledger"]` | `app/core/paths.py` |
| manifest 声明 | `data.text = ["event_ledger"]` | 本目录 `plugin.json` |
| 取数 | `ctx.text_dir("event_ledger")` → 扫 `*.json` | `backend.py::load_events` |

- **只读**：只 `open(..., "r")`；不写台账、不改 schema、不生成缓存（`cutover_gate` 静态扫描守门）。
- 文件名 `_` 开头跳过（`_README.md` 等非台账文件）。
- 台账缺失 → `503`（「数据未部署」语义，不伪造成「今天没有事件」）；单份坏 → 跳过 + `warnings`，其余照常出。
- 不为读台账新开任意路径后门：沿用 `data.text` 目录级白名单（与 concept / review 同一条通道）。

## 3. 口径（页面显示的唯一来源，前端不重算）

| 字段 | 算法 | 备注 |
|---|---|---|
| `days_ago` | `Asia/Shanghai 今天 − 最近进展日` | 用**当前日期**，不取 `_meta.录入日期`（验收 §3） |
| `quiet` | `days_ago > 90` | 恰好 90 天不算安静（「超过 90 天」） |
| `span_days` | `最近进展日 − 起始日` | 任一端是月精度 → 页面显示「约」 |
| `gap_days` | `本节点 − 上一节点` | 首节点为 `null`；月精度按**当月 1 日**归一 |
| `gap_approx` | 本节点或上一节点 `precision != "day"` | 页面把「间隔」写成「约 N 天」并注明原因 |

- 月精度节点：`date = "YYYY-MM"` + `date_precision: "month"`；归一为当月 1 日参与排序/相减，展示仍为 `YYYY-MM` 并挂「月」标记。
- 排序：`quiet` 沉底 → `最近进展日` 倒序 → 名称（稳定，不随文件遍历顺序漂）。
- 状态/类型原样透传；四值之外只记 `warnings` 并给中性样式，**不静默改写台账**。

## 4. 端点

`GET /api/p/event/data`

```json
{"ok": true, "today": "2026-11-21", "dir": "...", "quiet_days": 90,
 "count": 5, "quiet_count": 1, "warnings": [],
 "events": [{"id", "name", "topic", "status", "start", "start_precision", "last",
             "last_precision", "span_days", "days_ago", "quiet", "node_count",
             "conclusion", "targets": [{"code", "name", "role"}],
             "nodes": [{"date", "date_iso", "precision", "type", "title", "fact",
                        "impact", "source", "note", "gap_days", "gap_approx"}]}]}
```

5 份台账合计几十个节点，一次下发；不做分页、不做详情端点（一期无筛选/搜索）。

## 5. 卡片（`event.main`）

- 布局：左侧事件列表 `240px` + 右侧**顺序轴**（不做真实时间比例、不做缩放拖拽、不做动画，任务书 §3.4）。
- 列表每行：名称 · 状态点 · 最近进展/距今/节点数；安静事件灰显并加「安静」标。
- 节点圆点（只用灰阶/填充差异，不用彩色）：政策实心 / 产业半实心 / 公司空心 / 盘面小点；未知类型虚线空心。
- 相邻节点之间**必须**显式写「间隔 N 天」（月精度相邻写「约」）。
- 点节点展开事实/影响/来源/备注/关联标的（手风琴，一次一个）；关联标的带 `data-open-kline` 占位，点击由壳的全局委托打开 K 线。
- 颜色只用 `themes.css` 中性 token（`--fg/--fg-strong/--dim/--line/--line-soft/--card2`），禁用 `--accent/--up/--down/--warn`。
- 不声明 `refreshEvery`：台账是人录的，轮询只会制造错觉。

## 6. 验收（一期）

任务书 §5 五条：节点与研报逐条对得上（5 个节点）、间隔可手工复核、距今用当前日期、安静 >90 天沉底标灰、全页无彩色/无图表库/无动画。
测试：`pytest app/plugins/event/tests -q`（数据口径 + 前端静态守卫 + NAV 接线）。

## 7. 下一期（不在本期范围）

二期：台账补到 5–8 条后加筛选与搜索；三期：节点挂 `news.db` 证据 uid，点开看当时的快讯。
