# BattlePanel AI Agent 渐进式 Skill 接入指南（自动安装 · 复盘 & 概念追踪）

> 适用对象：BattlePanel 独立便携版内测用户，以及你正在使用的 AI Agent（Claude Code / Cursor / Antigravity / Windsurf / Codex 等）。
>
> 未来版本将支持面板内直连大模型一键生成；在当前内测阶段，BattlePanel 已内置**单一渐进式披露（Progressive Disclosure）技能包** `battle-panel`：平时只保留极简入口 `SKILL.md`，命中具体任务时才按需加载对应 `references/*.md`，既省上下文又能全自动安装！

---

## 一、最快上手：在引导页一键复制，发给 AI 自动安装

打开 BattlePanel 桌面引导页（首次启动自动打开，后续可右键右下角托盘图标 → **数据源与同花顺 Key** → **打开 `/setup` 引导中心**），在第 3 步点击 **「📋 一键复制 AI 自动安装提示词」**，直接粘贴给你的 AI Agent 即可（引导页会自动填入你本机的真实路径，零手工修改！）。

如果你想手动复制，把下方 `<你的BattlePanel目录>` 换成你解压 `BattlePanel.exe` 的路径（例如 `D:\BattlePanel`）：

```text
请读取我本地 BattlePanel 作战面板内置的渐进式 Skill 入口文件：
<你的BattlePanel目录>\app\examples\agent_skills\battle-panel\SKILL.md

请按文件中的「自动安装流程」将该 battle-panel 技能目录（含 SKILL.md 与 references/）自动安装到你的本地技能库，并绑定我的作战面板工作区与数据目录：
- 工作区目录：<你的BattlePanel目录>
- 数据目录：<你的BattlePanel目录>\data

安装完成后告诉我一声，并简要确认当前 data/panel/ 下最新交易日的数据状态即可（后续我说「写今天复盘」或「更新概念追踪」时再按需读取对应 reference 执行）。
```

---

## 二、渐进式披露目录结构（单 Skill · 按需加载）

便携版随包附带的唯一技能目录位于 `app/examples/agent_skills/battle-panel/`：

```text
app/examples/agent_skills/battle-panel/
├── SKILL.md                       # 精简入口：自动安装 SOP + 任务路由 + 全局红线
└── references/                    # 平时不加载，命中具体任务才按需读取
    ├── daily-review.md            # 每日复盘文件名/报头/可点K线契约 + 自有复盘 30 秒无损接入
    ├── concept-tracker.md         # 概念追踪四分区总表 + AMV 多空硬规则 + 单概念概况
    ├── migrate-old-data.md        # 自动全盘找回旧版数据包、非破坏性迁移/绑定与底座自愈
    └── data-sources.md            # 本地 data/panel/*.json、SQLite 表结构与 HTTP API 速查
```

> **老用户找不到之前用 Agent 部署的旧数据？** 直接在 BattlePanel 引导页第 1 步「绑定已有数据包目录」卡片中点击 **「🤖 复制提示词让 AI 自动找回绑定」** 发给你的 AI Agent，它会自动全盘定位旧 `amv_board.db` / `track_pool.db`、安全迁入新版并完成底座升级，引导页会自动检测并变绿就绪！

AI 执行自动安装时，会按自身环境自动落盘并生成 `workspace.json` 记住你的数据目录：
- **Claude Code**：`~/.claude/skills/battle-panel/`（或工作区 `.claude/skills/battle-panel/`）
- **Antigravity**：`~/.gemini/config/skills/battle-panel/`（或工作区 `.agents/skills/battle-panel/`）
- **Cursor**：`.cursor/skills/battle-panel/` + `.cursor/rules/battle-panel.mdc`
- **Codex / Windsurf / 其他 Agent**：`.agents/skills/battle-panel/`

---

## 三、核心契约速查（面板只认位置，不挑文风）

完整细节见 `docs/CONTENT_SPEC.md` 及上述 `references/` 分册，最容易踩坑的 4 条红线如下：

1. **复盘文件路径**：`<PortableRoot>\夏天-activity\每日复盘\日复盘 YYYY-MM-DD.md`
   - `日复盘` 与日期之间**必须恰好一个半角空格**（`\x20`），后缀小写 `.md`，不要放进子文件夹。
   - 首行写 `# 日复盘 YYYY-MM-DD（周X · 标签1 · 标签2）`；报头速览带仅认 6 个白名单标签：`数据时点`、`口径`、`温度`、`指令`、`执行说明`、`备注`。
   - 新建文件后最多等 **30 秒**刷新页面即可看到（改内容保存即刻生效）。
2. **概念总表路径**：`<PortableRoot>\夏天-activity\概念追踪\概念与催化总表.md`
   - 必须包含 4 个 `##` 分区关键字：`活跃概念`、`观察池`、`产业链链位映射`、`已归档`。
   - **观察池表头硬坑**：多空列必须包含 `多空` 二字（如 `AMV 多空`），不能简写成 `AMV`。
   - 单概念详情放在 `<PortableRoot>\夏天-activity\概念追踪\{概念名}\概况.md`。
3. **表格股票自动变可点 K 线（带复盘日历史分时）**：在复盘表格里写 `| 万辰集团 | 300972 |` 或 `万辰集团 300972`，点击自动透传复盘交易日直开当天历史分时 + 日线。
4. **自有复盘 30 秒接入 & 可选预警联动**：无需改写正文结构，按第 1 条命名保存即可直接享受报纸级排版；如需把明日盯盘关键位推到「预警」页顶部一键确认，可按 `references/daily-review.md` §6 写入 `<PortableRoot>\data\panel_v2\review\alert_drafts_latest.json`（≤3 条）。
