# BattlePanel AI 协作与内置只读技能接入指南

> 适用对象：BattlePanel 作战面板用户（含独立便携版与本地开发版），以及现有订阅制 AI 工具（HANA / Claude Code / Codex / Workbuddy / Cursor / 豆包等网页端大模型）。
>
> **免配大模型 API Key**：BattlePanel 已彻底退役内置大模型 API Key 模式，不再需要配置或加密任何 LLM API Key。（同花顺扶摇**行情** API Key 与大模型无关，仍仅用于 90 板块 + 390 概念盘后日更，详见 [`PORTABLE_GUIDE.md`](./PORTABLE_GUIDE.md) 第 5 节。）

---

## 一、核心原则：内置只读权威源与 `app/` vs `data/` 物理隔离

两套重技能（`battle-panel` 与 `agent-arena`）作为**只读权威源**直接内置在面板代码层中，随每次 1.5MB 热更新自动同步升级，**无需再把整套重技能拷贝到全局 skills 目录**：

```text
BattlePanel/
├── app/                                 # 【只读热更层】每次 1.5MB 热更原子替换（严禁 AI 修改）
│   └── examples/agent_skills/
│       ├── battle-panel/                # 复盘 / 概念追踪 / 数据速查 / 老数据迁移 / 账本导入
│       │   ├── SKILL.md
│       │   └── references/
│       │       ├── daily-review.md      # 每日复盘唯一权威契约
│       │       ├── concept-tracker.md   # 概念追踪四分区总表规范
│       │       ├── migrate-old-data.md  # 老版数据包找回与底座自愈规范
│       │       ├── real-ledger-import.md
│       │       └── data-sources.md      # 本地 JSON / SQLite / HTTP API 速查
│       └── agent-arena/                 # 伴侣竞技场 :8819 本地执行与协议规范
│           └── SKILL.md
├── runtime/                             # 内置便携 Python 3.12（提示词会自动透出正斜杠路径）
├── data/                                # 【私有数据层】行情库、复盘联动、账本、竞技场状态（热更绝不触碰）
│   ├── panel/
│   └── panel_v2/
│       ├── review/alert_drafts_latest.json
│       ├── real_ledger/ledger.json
│       └── agent_arena/registry.json
├── state/
│   ├── launcher.json                    # 唯一路由指针（app_dir / workspace_dir / data_dir）
│   └── secrets.dpapi                    # 仅存同花顺扶摇行情 API Key（DPAPI 本机加密）
└── 夏天-activity/                        # 用户私有 Markdown 复盘与概念追踪文档（热更绝不触碰）
```

---

## 二、新一代四档 AI 接入体验（按需零配置）

进入面板后，首次点击右上角 AI 按钮即可按你的工具习惯直接使用以下四档能力：

| 档位 | 适用工具 | 体验方式 |
|---|---|---|
| **1. HANA / CLI 后台直驱** | 本机已安装 HANA / Claude Code / Codex CLI | 面板直接调度本机已登录订阅制 CLI 在后台读盘后数据与内置权威契约并落盘，结果自动上屏刷新 |
| **2. Workbuddy 3 行工单自动监听** | Workbuddy 等桌面 Agent | 一键复制极简 3 行工单（只指本地指针与权威源），粘贴发出后，面板后台自动监听目标 Markdown 落盘并即时刷新上屏 |
| **3. 豆包 / 网页端复制 + 回填** | 豆包 / ChatGPT / DeepSeek / Claude 网页端 | 一键复制含最新契约与紧凑盘后数据包（含两池状态）的提示词，网页生成后一键粘贴回填面板，自动校验并落盘 |
| **4. 伴侣竞技场 `:8819` 本地执行** | 接入 AI 伴侣竞技场的本机 Agent | 受桌面管家按需托管（见下方准入边界），无席位时零占用、随主进程整树回收 |

### 伴侣竞技场 `:8819` 的本地执行准入边界
- **仅监听本机回环**：绑定 `127.0.0.1:8819`（`tools.agent_arena serve`），不暴露公网，不注册系统常驻服务。
- **按需启停与整树回收**：仅当 `data/panel_v2/agent_arena/registry.json` 开启陪伴且存在席位（或用户显式请求启动）时拉起，绑定 Windows Job Object，随主进程退出或热更自动回收。
- **严格隔离写权限**：外部/本机执行体仅可通过白名单协议与竞技场交互，状态隔离落盘在 `data/panel_v2/agent_arena/`，**严禁越权读写 `app/` 代码层、修改行情库 `*.db` 或触碰 `state/secrets.dpapi`**。

---

## 三、桌面 `/setup` 引导中心的极轻门牌与老数据迁移

1. **极轻口头唤醒门牌（可选，≤30 行纯路由指针）**：
   - 仅当你希望**日常直接在聊天框口头喊 AI 查面板**时，才需要在 `/setup` 第 3 步点击 **「📌 复制极轻口头唤醒门牌提示词（可选）」**。
   - 门牌内所有本机路径均已统一转为正斜杠（`/`），兼容 Windows 中文用户名与空格路径；
   - **只引导 AI 记录 `<PortableRoot>/state/launcher.json` 指针，不拷贝 `references/` 等重文件**。后续每次口头唤醒，AI 先读 `launcher.json` 再按需直读内置权威源，面板每日多次热更永不漂移。
2. **老用户自动找回旧版数据包**：
   - 在 `/setup` 第 1 步点击 **「🤖 复制提示词让 AI 自动找回绑定」**，提示词会直接指向内置 `examples/agent_skills/battle-panel/references/migrate-old-data.md`，并自动显式填入本机便携 Python 路径（`"<PortableRoot>/runtime/python.exe"`，若存在），由 AI 非破坏性地完成搜盘、迁移/绑定与 `bootstrap_standalone.py --ws "<TargetWs>" --data-dir "<TargetData>" --offline` 底座自愈（显式传参，避免落入只读 `app/` 目录）。

---

## 四、不变路径红线（全部使用正斜杠，UTF-8 无 BOM）

1. **每日复盘落盘位置**：`<WorkspaceDir>/夏天-activity/每日复盘/日复盘 YYYY-MM-DD.md`
   - `日复盘` 与日期之间恰好一个半角空格，后缀小写 `.md`，不可放进子文件夹。
   - 复盘版式、视觉卡片、两池体检与预警草案（`data/panel_v2/review/alert_drafts_latest.json`）均以内置 [`references/daily-review.md`](../examples/agent_skills/battle-panel/references/daily-review.md) 为唯一权威源。
2. **概念总表落盘位置**：`<WorkspaceDir>/夏天-activity/概念追踪/概念与催化总表.md`（单概念概况位于 `{概念名}/概况.md`）
   - 四分区关键字与观察池表头规则以内置 [`references/concept-tracker.md`](../examples/agent_skills/battle-panel/references/concept-tracker.md) 为唯一权威源。
3. **严禁越界写盘**：除上述文档路径与 `data/panel_v2/review/alert_drafts_latest.json`、`data/panel_v2/real_ledger/ledger.json`、`data/panel/watchlist.json`（按对应规范备份同步）外，严禁修改 `data/*.db`、`app/**` 或其他 `data/panel/*.json`。
