---
name: battle-panel
description: BattlePanel 作战面板 v2 内置只读权威协作契约。面向订阅制 AI 宿主（Tier 1: HANA / Claude Code / Codex / Gemini CLI；Tier 2: Workbuddy/Cursor；Tier 3: 豆包/网页端），按工单路径直读命中章节并输出至沙箱 output/ 目录，由面板提交闸门校验并原子落盘。
---

# BattlePanel 作战面板 · 内置只读权威协作契约

> 本目录随 BattlePanel 面板热更新**整体只读内置**，是唯一权威契约源（Single Source of Truth）。采用**渐进式披露（Progressive Disclosure）**：按工单 `task.md` 指引只读取命中的 `references/` 单文件，不浪费上下文。

## 1. 内置只读权威源与工单直读规范（已废弃全量复制）

- **无需再把本目录完整复制到全局 skills，也无需新建手写 `workspace.json`**：
  - BattlePanel 通过 `TaskRun` 工单（`<DataDir>/panel_v2/agent_runs/<run_id>/task.md`）动态注入所有路径（统一 POSIX 正斜杠）与本机便携 Python 绝对路径；
  - 外部宿主按 `task.md` 中列出的只读路径**直读**本文件及命中章节即可，规则随面板热更新永不漂移；
  - 若希望在日常对话中快速唤起，可由用户显式在面板点击安装极轻门牌（`SKILL.md` <= 30 行 + 3 行 `locator.json` 指向 `state/launcher.json` 与面板端口），零业务正文副本；
  - 历史遗留的旧版 `workspace.json` 仅作只读兼容参考，不再写入或依赖。
- **沙箱输出纪律**：执行面板工单时，仅允许写入工单指定的 `<run_dir>/output/` 文件（如 `draft.md`、`draft.json`、可选 `alert_drafts.json`），交由面板提交闸门执行信封校验、结构熔断、乐观锁比对与 `os.replace` 原子落盘。

---

## 2. 渐进式披露 · 按需加载路由表

> **重要**：执行任务时，**只读取下表命中的 reference 文件**，不要一次性把所有参考文件全读进上下文。

| 任务类型 / 意图 | 允许宿主层级 | 按需读取的参考文件 | 工单产物与最终落点 |
|---|---|---|---|
| `daily_review`：写每日复盘 / 接入自有复盘 | Tier 1 / 2 / 3 | `references/daily-review.md` + `references/data-sources.md` | 工单 `output/draft.md` → `<WorkspaceDir>/夏天-activity/每日复盘/日复盘 YYYY-MM-DD.md`（可选 `output/alert_drafts.json` → `panel_v2/review/alert_drafts_latest.json`） |
| `concept_master`：更新概念追踪全量总表 | **仅限 Tier 1 / 2（需本地 FS）** | `references/concept-tracker.md` + `references/data-sources.md` | 工单 `output/draft.md` → `<WorkspaceDir>/夏天-activity/概念追踪/概念与催化总表.md`（Tier 3 硬拦截 `TIER_NOT_SUPPORTED`） |
| `concept_card`：新增/更新单概念概况卡 | Tier 1 / 2 / 3 | `references/concept-tracker.md` + `references/data-sources.md` | 工单 `output/draft.md` → `<WorkspaceDir>/夏天-activity/概念追踪/{概念名}/概况.md` |
| `stock_deep` / `quick_ask`：个股报告 / 随手问 | Tier 1 / 2 / 3 | `references/data-sources.md` | 仅留存工单 `output/` 或剪贴板，**严禁写入** `每日复盘/` 或 `概念追踪/` |
| `ledger_extract`：持仓/交割单结构化提取 | Tier 1 / 2 / 3 | `references/real-ledger-import.md` | 工单 `output/draft.json`（或剪贴板 JSON 块）供前端预览确认，不自动覆写 `ledger.json` |
| **找回旧版数据包并安全迁移/绑定** | Tier 1 / 2 | `references/migrate-old-data.md` | `<PortableRoot>/data/` 与 `<PortableRoot>/state/launcher.json` |

---

## 3. 全局三条铁律（所有任务必须严守）

1. **严禁编造数字**：所有涨跌幅、成交额、连板数、分数、仓位上限必须来自 `<DataDir>` 真实文件或本地 HTTP 接口；读不到的字段一律写 `—`，绝不臆测补齐。
2. **仅写工单 `output/`、严禁直碰生产库**：执行工单时只允许以 **UTF-8 无 BOM** 写入 `<run_dir>/output/`（由面板提交闸门校验并原子写入生产目标路径）；严禁直接修改 `<DataDir>/*.db` 或 `<DataDir>/panel/*.json`。
3. **增量维护、防内容暴跌**：更新 `概念与催化总表.md` 时先读工单 `input/baseline.md` 或原总表增量维护，完整保留四分区二级标题与用户手工记录；若有效行数较原稿暴跌超过 40% 将触发熔断拦截。
