---
name: battle-panel
description: BattlePanel 作战面板 v2 官方协作技能。支持将本技能一键自动安装到 AI Agent 本地技能库、自动全盘找回并绑定旧版数据包、读取本地真实行情数据生成报纸级每日复盘（或无损接入自有复盘）、以及维护概念与催化四分区总表与概况。
---

# BattlePanel 作战面板 · 渐进式 AI 协作技能

> 本技能采用**渐进式披露（Progressive Disclosure）**设计：平时只需保留本入口文件，命中具体任务时再按需读取 `references/` 下对应单文件，不浪费上下文。适用于 Claude Code、Cursor、Antigravity、Windsurf、Codex 等任意可读写本地文件的 AI Agent。

## 1. 自动安装与工作区绑定 SOP（收到安装提示词时立即执行）

当用户让你「安装本技能」或直接粘贴了 BattlePanel 引导页的自动安装提示词时，按以下 4 步一次性完成，无需向用户反问基础路径：

1. **确定工作区与数据目录**：
   - 优先使用用户提示词中给出的 `工作区目录 (<WorkspaceDir>)` 与 `数据目录 (<DataDir>)`；
   - 若未显式给出，先检查 `<Root>/state/launcher.json`（若存在则直接读取其中的工作区/数据目录配置）；否则从本 `SKILL.md` 路径向上推导（若位于 `<Root>/app/examples/agent_skills/battle-panel/SKILL.md`，则 `<WorkspaceDir> = <Root>`、`<DataDir> = <Root>/data`）。
2. **自动检测当前 Agent 环境并完整复制本技能目录**（含 `SKILL.md` 与 `references/` 全部参考文件）：
   - **Claude Code**：优先安装到 `~/.claude/skills/battle-panel/`（若无全局写权限则安装到当前工作区 `.claude/skills/battle-panel/`）
   - **Antigravity**：优先安装到 `~/.gemini/config/skills/battle-panel/`（或当前工作区 `.agents/skills/battle-panel/`）
   - **Cursor**：复制到 `.cursor/skills/battle-panel/`，并在 `.cursor/rules/battle-panel.mdc` 写入一条轻量规则（声明当用户提及复盘、概念追踪或 BattlePanel 时读取 `.cursor/skills/battle-panel/SKILL.md`）
   - **Codex / Windsurf / 其他通用 Agent**：复制到 `.agents/skills/battle-panel/`（若当前项目根目录存在 `AGENTS.md`，可提示用户或按授权追加一行技能路径指针）
3. **写入工作区绑定文件 `workspace.json`**：
   - 在**已安装的技能目录**内新建 `workspace.json`（UTF-8 无 BOM），写入：
     ```json
     {
       "workspace_dir": "<WorkspaceDir>",
       "data_dir": "<DataDir>",
       "updated_at": "<YYYY-MM-DD>"
     }
     ```
   - 以后无论用户在任何目录开启新对话，先读同目录下的 `workspace.json` 即可直接定位面板数据与文档目录。
4. **安装自检并回报用户**：
   - 确认目标目录下 `SKILL.md` 与 `references/daily-review.md`、`references/concept-tracker.md`、`references/data-sources.md`、`references/migrate-old-data.md`、`references/real-ledger-import.md` 全部就位；
   - 读取 `<DataDir>/panel/amv_regime_latest.json`（若存在）检查最新交易日，向用户输出一句简洁确认：
     > ✅ `battle-panel` 技能已自动安装完成并绑定数据目录 `<DataDir>`（当前最新数据日期：`YYYY-MM-DD`）。随时对我说「写今天复盘」「接入我的复盘」「导入持仓/交割单」或「更新概念追踪」即可！

---

## 2. 渐进式披露 · 按需加载路由表

> **重要**：执行日常任务时，**只读取下表命中的 reference 文件**，不要一次性把所有参考文件全读进上下文。

| 用户意图 | 按需读取的参考文件 | 输出落点 |
|---|---|---|
| **写每日复盘** / **把用户自有复盘接入面板** | `references/daily-review.md` + `references/data-sources.md` | `<WorkspaceDir>/夏天-activity/每日复盘/日复盘 YYYY-MM-DD.md`（可选联动：`<DataDir>/panel_v2/review/alert_drafts_latest.json`） |
| **识图/粘贴导入持仓、交割单或股票列表** | `references/real-ledger-import.md` | `<DataDir>/panel_v2/real_ledger/ledger.json` + `<DataDir>/panel/watchlist.json`（网页 AI 则输出标准 JSON） |
| **更新概念追踪总表** / **新增或归档概念** / **写概念概况** | `references/concept-tracker.md` + `references/data-sources.md` | `<WorkspaceDir>/夏天-activity/概念追踪/概念与催化总表.md` 及 `{概念名}/概况.md` |
| **找回电脑里的旧版数据包并自动迁移/绑定** | `references/migrate-old-data.md` | `<PortableRoot>/data/` 与 `<PortableRoot>/state/launcher.json` |
| **仅查询今日盘面 / 主线 / 选股 / 情绪 / 快讯数据** | 仅 `references/data-sources.md` | 直接在对话中回答（只读不写盘） |

若同目录存在 `workspace.json`，先读取它获取 `<WorkspaceDir>` 与 `<DataDir>`；否则优先查 `<Root>/state/launcher.json`，再回退当前便携包目录。

---

## 3. 全局三条铁律（所有任务必须严守）

1. **严禁编造数字**：所有涨跌幅、成交额、连板数、分数、仓位上限必须来自 `<DataDir>` 真实文件或本地 HTTP 接口；读不到的字段一律写 `—`，绝不臆测补齐。
2. **严格遵守白名单落盘、不碰生产库**：只允许以 **UTF-8 无 BOM** 写入 `<WorkspaceDir>/夏天-activity/每日复盘/` 与 `<WorkspaceDir>/夏天-activity/概念追踪/` 下的 Markdown 文件，以及 3 处白名单联动 JSON：`<DataDir>/panel_v2/review/alert_drafts_latest.json`（复盘盯盘草案 ≤3 条）、`<DataDir>/panel_v2/real_ledger/ledger.json`（只读真实账本）与 `<DataDir>/panel/watchlist.json`（仅按 `real-ledger-import.md` 写前备份并同步持仓/自选）；严禁修改 `<DataDir>/*.db` 或其他 `<DataDir>/panel/*.json`。
3. **增量维护、保留手工记录**：更新 `概念与催化总表.md` 时先读原文再增量更新，保留用户手工维护的条目；退潮概念移入 `## 已归档`，不要无故清空。
