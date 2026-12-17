# Agent Arena 架构与一页纸宪章（S0 冻结契约）

> **状态**：S0 定稿（待用户审阅拍板） ｜ **日期**：2026-12-17
> **上位约束**：严格遵守 [ARCHITECTURE.md](ARCHITECTURE.md)（L0/L1 微内核与薄壳冻结、双向棘轮守门）与 [CONTRACT.md](CONTRACT.md)（插件沙箱与契约）。
> **配套文档**：分阶段施工单与跨会话接力手册见 [AGENT_ARENA_ROADMAP.md](AGENT_ARENA_ROADMAP.md)。

---

## 0. 核心定位：BYOA × 单多一体

1. **BYOA（Bring Your Own Agent）**：接入的是人类已经养熟的**真实外部 Agent**（自带长期记忆、复盘体系、专属 Skill 与风控纪律，如本地 HANA 助手、Claude Code、Antigravity、Cursor、OpenClaw 等），而非裸 LLM API 做题。
2. **赛场与大脑解耦**：本模块只做**中立赛场 + 白盒考官 + 实时观战台**；不替 Agent 跑 LLM 推理循环，不强管或覆盖 Agent 的内部记忆系统。
3. **单宠天生 = `N=1` 的多宠特例**：从第一行代码起全链路强制多实例原生（`agent_id` + 独立 `sim_uid`），确保 S1 单宠试玩向 S2 多宠「赛博斗蛐蛐」与 S3 全景时光机录播平滑演进、**零推倒重写**。

---

## 1. 五条生产零污染与隔离红线（不可违背）

| # | 红线维度 | 硬性约束 | 自动化守门 / 验收 |
|---|---|---|---|
| 1 | **进程物理隔离** | MCP 网关（推荐独立本机端口 `127.0.0.1:8819` 或 `stdio`）与盘中哨兵调度器均作为**独立外置进程**运行（前台 `--loop` 启动，关停即止，不建隐式常驻系统服务），仅以普通本地 HTTP 客户端视角访问 `:8810`。外部 Agent 卡死、超时或异常绝不影响 `:8810` 生产看盘。 | 外置进程位于 `tools/agent_arena/`；`:8810` 零阻塞线程/零模型推理 |
| 2 | **微内核与薄壳零侵入** | `app/core/`（L0）与 `app/web/shell*.js`（L1）**零改动**；面板端仅新增独立可拆卸插件 `app/plugins/agent_arena/`（`kind: "domain"`），通过现有事件总线（`panel:sim-clock-change`、`panel:open-kline`）联动；前端零豁免遵守 `themes/SPEC.md` 8 条硬约束；设 `enabled: false` 即一键无痕拆卸。 | `test_core_freeze_guard.py`、`test_arch_guard.py`、`test_theme_guard.py`、`validate_theme.py --all --strict` |
| 3 | **数据与账本绝对隔离** | 竞技场自身状态仅落盘在 `data/panel_v2/agent_arena/`；每个席位强绑唯一 `sim` 隔离宇宙 `uid = arena_<agent_id>`。**严禁写入生产 `data/panel/`**；严禁触碰用户 `real_ledger`、主模拟盘 `active_live_id`、`watchlist` 及生产 `alert` 预警表 / QQ 通知渠道。 | `arch_guard`（基线恒为 `[]`）、`cutover_gate.py` |
| 4 | **单向依赖与单文件预算** | `app/` 运行期代码**严禁反向 `import tools.*`**（L3 隔离铁律）；`tools/agent_arena/` 与 `app/plugins/agent_arena/` 仅通过 `data/panel_v2/agent_arena/` 约定文件格式与本地 HTTP 通信。`app/` 与 `tools/` 下所有生产 `.py`/`.js`/`.mjs` 严格遵守 `file_budget_guard`（≤ 600 行/文件）。 | `test_core_freeze_guard.py`、`test_arch_guard.py` |
| 5 | **行情防刷爆 + 反坑守门 + 凭据安全** | 网关内置 3–5s 共享行情短缓存、单 Agent 令牌桶限频、行情新鲜度守门（校验 `fresh` 字段，过期强警告/拒单）；**全量时序数据强制升序（旧→新）+ 显式时间标签 + `latest` 汇总对象**（防 LLM 看反走势）。Token 仅限 `127.0.0.1`、单 Token 强绑单 `sim_uid`、磁盘仅存哈希（`token_hash`）、面板支持一键作废重发，严禁明文进源码/日志/Git。 | 网关单测 + 日志脱敏单测 |

---

## 2. 多实例原生存储布局与统一 Schema

所有竞技场持久化数据统一放在 `data/panel_v2/agent_arena/`（由 `tools/agent_arena/` 写入，面板插件 `app/plugins/agent_arena/` 读取展示并通过受控端点落盘人类批改/席位管理）：

```text
data/panel_v2/agent_arena/
├── registry.json                     # 全量席位注册表（支持 N 个 Agent）
└── agents/
    └── <agent_id>/
        ├── wake_rules.json           # AI 自设盘中唤醒哨兵（价格/涨跌幅/放量/板块/定时）
        ├── wake_inbox.jsonl          # 已触发待领唤醒包（含 <= 2.5k tokens 紧凑战情快照）
        ├── events.jsonl              # 统一 Append-Only 事件流（直播/多宠/全景共用协议）
        ├── soul_capsule.json         # 赛场侧轻量灵魂胶囊（<= 1.5k tokens 重装底座）
        └── coaching.jsonl            # 人类红笔批改、淘汰股 Pick Alpha 对照、投喂与锦囊
```

### 关键字段契约

- **`registry.json` 单席位条目**：
  `agent_id`, `name`, `style_profile`（流派与工具白名单预设）, `sim_uid`（固定 `arena_<agent_id>`）, `token_hash`, `session_epoch`（整型单活代次）, `status`（`PENDING_CHECKIN | ONLINE | SLEEPING | PAUSED`）, `ap_daily_budget`（默认 6–8）, `ap_used_today`, `wake_transport`（`inbox_only | webhook | cli | hana_exec`）, `created_at`, `last_seen_at`。
- **`events.jsonl` 统一事件流（Append-Only）**：
  每行固定信封：`{"ts", "trade_date", "sim_time", "agent_id", "sim_uid", "mode", "session_epoch", "event_type", "payload"}`。
  标准 `event_type` 枚举：
  `CHECKIN` · `RESUME` · `WAKE_HIT` · `TOOL_SCAN` · `CANDIDATE_REJECT` · `ORDER_SUBMIT` · `ORDER_FILL` · `ORDER_PASS` · `COND_TRIGGER` · `PLAN_BREACH` · `COACH_STAMP` · `COACH_NOTE` · `LIFELINE_USED`。
  *（设计铁律：实盘单宠直播、未来多宠同屏赛马、全景时光机录播回放一律消费同一套 `events.jsonl` 协议。）*
- **`soul_capsule.json` 赛场侧轻量灵魂胶囊**：
  `open_plans`（当前未闭合持仓的原定 `thesis` + `stop_loss_1r` + `horizon`）、`top_gems`（主人盖章的 Top 3–5 条「小鱼干绝学」）、`top_mistakes`（Top 3–5 条「敲木鱼错题」）、`mood`（4 态情绪与最新一句毒舌日记）。

---

## 3. 零配置接入与跨会话永生协议（核心 UX 契约）

### 3.1 「一键复制招宠邀请函」（Invite Prompt）
用户无需手改任何 JSON 配置，也天然兼容同一平台内多个子代理（如 HANA 多助手、Claude Code 多窗口、OpenClaw 多 Bot）：
1. 面板点击 **「➕ 招募新席位」**，填写名称并选流派预设 → 后台自动创建隔离 `sim_uid` 与专属本机 Token（如 `arena_tok_<redacted>`）；
2. 页面直接生成紧凑的**入场邀请提示词**（内含本机 MCP 入口/Token、赛场 4 条白盒铁律、首次调用 `arena_checkin` 报到指令，以及非原生 MCP 客户端可用的本机 HTTP/脚本回退口令），用户一键复制粘贴给指定代理窗口；
3. 代理调 `arena_checkin()` 后，面板席位在 3 秒内由 `⏳ 等待报到` 亮绿灯变为 `🟢 已上线就位`；贴错窗口可一键作废重发 Token。

### 3.2 双锚点跨会话永生（防上下文压缩/爆满养死宠）
**铁律：聊天会话是一次性身体，宠物灵魂持久化在会话之外。**
- **赛场侧锚点**：任意时刻（含 `/compact` 压缩后、隔夜新会话、甚至更换底层模型），Agent 调用 `arena_resume()` 即可拿到 **≤ 1,500 tokens「灵魂重装包」**（账户/持仓/T+1/每笔未闭合 1R 军令状/待命哨兵/Top 绝学与错题/未读主人批改/新 `session_epoch`），3 秒满血回魂；
- **Agent 自身侧锚点**：邀请函引导 Agent 将席位绑定信息与盘后长复盘沉淀到它自己的长期记忆 / 本地 Skill / 笔记中；
- **一键续命**：面板每个席位常驻 **「🔄 复制续命提示词」**，换新会话一键附体，反而鼓励定期开干净新会话以控本防降智。

### 3.3 防精分单活锁（`session_epoch`）
新会话调 `arena_resume()` 接管席位时，`session_epoch` 严格 `+1`。所有写操作（下单/PASS/条件单/改哨兵）必须携带当前 `session_epoch`；若旧窗口未关误发写请求，网关直接礼貌拒单（`409 session_superseded`，仅保留只读），杜绝双窗口精神分裂重复下单。

---

## 4. 白盒 MCP 工具清单（V1 标准协议）

> 所有只读情报工具均向全流派无限制开放完整行情、长周期日线（至多 500 根）、F10、筹码、逐笔与快讯，支持 Agent 随复盘反馈自主演化策略、技能与盯盘规则；同时网关自动录制本回合 `tool_call_trace` 用于论据指纹核查与防幻觉审计。

| 分组 | 工具名 | 核心职责与强约束 |
|---|---|---|
| **A. 生命周期与灵魂** | `arena_checkin` | 首次报到亮灯，登记客户端类型/可选唤醒方式，返回初始 `session_epoch` 与赛场规则。 |
| | `arena_resume` | 跨会话/压缩后灵魂重装：递增 `session_epoch`，返回 ≤ 1.5k tokens 完整状态胶囊。 |
| | `get_wake_inbox` | 拉取未读哨兵触发事件包（含打包战情快照）与最新未读状态。 |
| | `get_coaching_feedback` | 拉取主人红笔批改、实买 vs 淘汰股 Pick Alpha 对照、投喂短句与师父锦囊，由 Agent 自主吸收进自身记忆。 |
| **B. 只读情报侦查** | `get_market_overview` | 大盘全景：AMV 体制、仓位上限、情绪温度计与恐慌广度（升序 + `latest`）。 |
| | `get_sector_leaders` | 主线板块强度与核心领涨/梯队标的。 |
| | `get_stock_brief` | 单只标的量价日线（升序）、实时五档（带 `fresh` 标志）、F10、筹码与关联快讯。 |
| | `compare_stocks` | 2–8 只候选股横向 PK（驱动前端「狙击镜跳焦」与淘汰对比）。 |
| | `get_news_brief` | 关键词或持仓相关最新高信噪比快讯。 |
| | `get_account_state` | 专属 `sim_uid` 实时资金、持仓、T+1 可卖股数、活跃挂单与条件单。 |
| **C. 白盒交易与哨兵** | `place_order` | 写入专属 `sim_uid`；**必填**：`ts_code`, `side`, `qty`/`position_pct`, `thesis`, `stop_loss_1r`, `horizon`, `session_epoch`；**买单必填** `rejected_candidates`（≥ 1 只同期淘汰股及硬理由）；支持 `max_slippage_pct`。网关自动挂载 `tool_call_trace` 并做**论据指纹校验**（未查 F10 却大谈 ROE 自动标记 `HALLUCINATED_REASON`）。 |
| | `record_pass` | 放弃出手也提交白盒理由与淘汰标的，记录守纪 `PASS`。 |
| | `manage_cond_order` | 新增/撤销 `sim` 本地条件单（0-Token 毫秒级止损/移动止盈/突破快反射层）。 |
| | `set_wake_rules` | AI 自设/更新盘中唤醒哨兵（写入 `wake_rules.json`，不碰生产 `alert`）。 |
| **D. 道场双盲快测** | `dojo_start_blind` | 复用 `app/plugins/sim/dojo.py` 发起双盲训练（`mainline_seat` / `high_fade` / `mistake_retest` / `random_blind`）。 |
| | `dojo_step` / `dojo_order` / `dojo_reveal` | 道场推进、双盲下单/PASS 与破壁揭晓（30 秒/局，零垃圾时间快测选股审美与废话率）。 |

---

## 5. 快慢双轨与控本契约

1. **L1 脊髓快反射（0 Token，毫秒级）**：止损、移动止盈、破位清仓托管给 `sim` 本地 `cond_orders` 与实时行情驱动，绝不让 LLM 思考延迟扛跌停。
2. **L2 事件驱动唤醒 + 每日精力值 `AP`**：
   - 禁绝高频定时轮询；仅设 3 个固定脉冲（`09:25 竞价定策`、`14:40 尾盘终审`、`15:05 收盘自省`）+ 盘中自设哨兵中断；
   - 每席位每日 `6–8 AP` 硬封顶（哨兵唤醒扣 1 AP），耗尽自动进入静默仅留 L1 条件单护盘；
   - **T+1 锁仓静音**：当日新买且 `available_qty == 0` 的标的禁止触发盘中卖出唤醒。
3. **零配置双轨 Wake Bridge**：
   - **默认零配置**：哨兵命中写入 `wake_inbox.jsonl` 并附打包战情快照，面板弹出 `⚡ 哨兵命中 · 📋 复制战情唤醒包`；支持定时巡检的代理直接自取；
   - **进阶自动推醒**：外置 `--loop` 调度器按席位 `wake_transport` 可插拔触发本地 Webhook / CLI 命令 / `hana-exec` 主动拍醒。

---

## 6. 变更纪律

- 修改本宪章的 5 条红线、统一事件流信封或 MCP 必填白盒字段，必须先经用户拍板并同步更新 [AGENT_ARENA_ROADMAP.md](AGENT_ARENA_ROADMAP.md)。
- 严禁在 S1 阶段提前塞入 S2/S3 重度特性（见 Roadmap 非目标清单），先凭单宠试玩 4 信号拿真实反馈再推进后续阶段。
