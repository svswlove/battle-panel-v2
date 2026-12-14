# BattlePanel AI 复盘工坊与 Agent 渐进式 Skill 接入指南

> 适用对象：BattlePanel 作战面板用户（含独立便携版与本地开发版），以及任意 AI Agent（Workbuddy / Claude Code / Cursor / Antigravity / Windsurf / Codex / 网页大模型）。
>
> **唯一权威源原则**：所有每日复盘的内容骨架、报纸视觉卡片语法糖、排版纪律与用户两池（持仓池 + 当日选股池）体检口径，统一维护在 [`app/examples/agent_skills/battle-panel/references/daily-review.md`](../examples/agent_skills/battle-panel/references/daily-review.md)。面板内工坊与外部 Agent 均实时读取该文件，**后续复盘规则升级只需改这一处，无需同步修改任何引导文档**。

---

## 一、两种使用方式（有 API / 无 API 全覆盖）

### 方式 A：面板内「✨ AI 复盘 / 提示词」工坊（最推荐，零配置上手）

在面板 **「选股」** 或 **「复盘」** 页右上角点击 **「✨ AI 复盘 / 提示词」** 按钮（复盘页空态引导卡也可一键打开）：

1. **有 API Key（面板内一键直出 + `0ms` 即时刷新）**：
   - 打开面板左侧边栏 **「⚙ 设置 → AI 模型接口」**，选择预设服务商或任意 OpenAI 兼容端点，填入 API Key（Windows DPAPI 本地加密落盘，仅界面脱敏展示）；
   - 在工坊弹窗内点击 **「⚡ API 一键生成」**，后端 `app/core/ai_review.py` 会实时读取最新契约 + 当日盘后数据 + 你的「持仓池 / 当日选股池」，直接生成报纸级复盘并自动刷新复盘页。
2. **无 API Key（一键复制给 Workbuddy / 网页 AI / 任意 Agent）**：
   - 在工坊弹窗中切换 **「📋 复制提示词」** 或 **「🧩 契约 Skill」** 页签：
     - **本地 Agent 提示词**：带真实本机目录、今日两池清单与 `battle-panel` 契约路径，发给 Workbuddy / Claude Code / Cursor / Antigravity 直接落盘；
     - **自带数据包完整提示词**：内嵌最新契约与当日紧凑盘后数据包，直接粘贴给网页端大模型（ChatGPT / DeepSeek / Claude / Gemini 等）即可生成完整 Markdown。

### 方式 B：桌面 `/setup` 引导页一键安装 `battle-panel` 渐进式技能

打开 BattlePanel 桌面引导页（首次启动自动打开，后续可右键托盘图标 → **数据源与同花顺 Key** → **打开 `/setup` 引导中心**），在第 3 步点击 **「📋 一键复制 AI 自动安装提示词」**（或从面板工坊「🧩 契约 Skill」页复制），粘贴给你的 AI Agent 即可自动安装并绑定本地工作区与数据目录。

> **老用户找回旧版数据包**：在引导页第 1 步「绑定已有数据包目录」点击 **「🤖 复制提示词让 AI 自动找回绑定」**，AI 会按 `references/migrate-old-data.md` 自动全盘定位旧 `amv_board.db` / `track_pool.db` 并安全迁移自愈。

---

## 二、渐进式披露目录结构（单 Skill · 按需加载）

随包附带的唯一技能目录位于 `app/examples/agent_skills/battle-panel/`：

```text
app/examples/agent_skills/battle-panel/
├── SKILL.md                       # 精简入口：自动安装 SOP + 任务路由 + 全局红线
└── references/                    # 平时不加载，命中具体任务才按需读取
    ├── daily-review.md            # 【唯一权威契约】每日复盘版式/卡片/两池体检 + 30 秒接入自有复盘
    ├── concept-tracker.md         # 概念追踪四分区总表 + AMV 多空硬规则 + 单概念概况
    ├── migrate-old-data.md        # 自动全盘找回旧版数据包、非破坏性迁移/绑定与底座自愈
    └── data-sources.md            # 本地 data/panel/*.json、用户两池、SQLite 与 HTTP API 速查
```

AI 执行自动安装时，会按自身环境自动落盘并生成 `workspace.json` 记住你的数据目录：
- **Claude Code**：`~/.claude/skills/battle-panel/`（或工作区 `.claude/skills/battle-panel/`）
- **Antigravity**：`~/.gemini/config/skills/battle-panel/`（或工作区 `.agents/skills/battle-panel/`）
- **Cursor**：`.cursor/skills/battle-panel/` + `.cursor/rules/battle-panel.mdc`
- **Codex / Windsurf / Workbuddy / 其他 Agent**：`.agents/skills/battle-panel/`

---

## 三、不变路径红线（其余内容细则一律以 `references/` 为准）

1. **每日复盘落盘位置**：`<WorkspaceDir>\夏天-activity\每日复盘\日复盘 YYYY-MM-DD.md`
   - `日复盘` 与日期之间**必须恰好一个半角空格**（`\x20`），后缀小写 `.md`，UTF-8 无 BOM，不可放进子文件夹。
   - 面板 API 直出后 `0ms` 即时刷新；外部 Agent 或手工新建文件最多等 `30 秒` 扫描刷新（改已有文件内容保存即生效）。
   - 完整报头、报纸视觉卡片、反文字墙规范、自有复盘 30 秒无损接入与预警草案联动（`data/panel_v2/review/alert_drafts_latest.json`）均以 [`references/daily-review.md`](../examples/agent_skills/battle-panel/references/daily-review.md) 为唯一准绳。
2. **概念总表落盘位置**：`<WorkspaceDir>\夏天-activity\概念追踪\概念与催化总表.md`（单概念概况位于 `{概念名}\概况.md`）
   - 四分区关键字与观察池表头规则以 [`references/concept-tracker.md`](../examples/agent_skills/battle-panel/references/concept-tracker.md) 为唯一准绳。
