# Agent Arena 分阶段开发路线图与跨会话接力手册（S0 → S3）

> **目的**：本模块涉及多轮迭代，为避免单会话上下文膨胀，全流程按 **S0 → S1-A → S1-B → S1-V → S2 → S3** 拆分为独立可闭环的会话阶段。任何新会话只需读取本文件对应阶段区块 + [AGENT_ARENA_CHARTER.md](AGENT_ARENA_CHARTER.md) 即可零损耗接力开工。

---

## 0. 跨会话接力 SOP（每个新会话必读）

1. **开局最小阅读集（严禁通读全仓）**：
   - `docs/AGENT_ARENA_CHARTER.md`（S0 硬契约）
   - `docs/AGENT_ARENA_ROADMAP.md`（仅读「全局进度表」+ 当前待执行阶段施工单 + 文末「最新会话交接记录」）
   - 按需查阅 `docs/ARCHITECTURE.md` / `docs/DISASSEMBLY_GUIDE.md` 及目标改动文件。
2. **开工前先写「改动面」**：列出拟新增/修改文件、理由与验收命令；单文件严格 ≤ 600 行（`file_budget_guard` 对 `app/` 与 `tools/` 同时生效），`app/` 运行期严禁 `import tools.*`。
3. **收尾必做 4 件事**：
   - 跑通该阶段标注的 T0 / T1（必要时 T2）验收命令；
   - 更新本文件「总阶段进度表」状态与文末「最新会话交接记录」；
   - 追加登记 `OH-Works/文件修改日志/{YYYY-MM-DD}.md`（严禁覆盖旧记录，严禁自建 `.bak` 副本）；
   - 给用户输出下一阶段的「一键开工提示词」。

---

## 1. 总阶段进度表

| 阶段 | 名称 | 状态 | 建议会话数 | 核心里程碑 |
|---|---|---|---|---|
| **S0** | 架构宪章与分阶段路线图 | ✅ 已归档（待审阅） | 1（本会话） | 锁死 5 条零污染红线、BYOA 定位、零配置邀请/续命协议、MCP 白盒契约与分期切刀 |
| **S1-A** | 独立 MCP 网关 + 席位/永生存储 + Dojo 快测跑通 | ✅ 已完成 | 1 | 无 UI 即可粘贴邀请函接入一只真实外部 Agent，30 秒跑通 `dojo` 双盲局 + `live_paper` 设哨兵与 `arena_resume` 续命 |
| **S1-B** | `agent_arena` 单宠观战插件 + 哨兵 `--loop` 调度器 | ✅ 已完成 | 1 | 面板一键招募/续命、钻草丛架狙哨兵卡、简化 4 幕侦查直播、红笔改作业+淘汰股对照、4 态情绪+1 张锦囊、静默幽灵胶囊 |
| **S1-V** | 单宠试玩验证与 4 信号 Go/No-Go 评审 | ✅ 已完成（外部 Agent 活体全链路压测通过） | 活体模拟验收 | 用户审阅界面后批准跳过 1–2 周人工试玩，由本机 HANA 外部 Agent 完成两轮活体全链路压测并修复串味/交互缺陷，正式放行 S2 |
| **S2** | 单宠全功能深化（拆为 S2-A / S2-B） | ✅ 已完成（S2-A ✅ / S2-B ✅） | 2 | **S2-A（单宠全景时光机战役）**：独立 `tm_campaign` 战役（`set_active=False` 零污染）、网关全景工具与 `X-Sim-Session` 防剧透自动透传、可选防背题盲测罩、面板单宠全景战况与战役战报；**S2-B（单宠战绩与养成闭环）**：单宠净值走势曲线（对比大盘）、道场/战役历史成绩单、改口扛单纪律审计、流派视野与哨兵状态深化 |
| **S3** | 多宠「赛博斗蛐蛐」与重度养成（延后） | 🗓 延后（单宠做全后再启） | 3–4 | 多宠反同质化、多宠净值赛马跑道与同票交火警报、冥灯反买幽灵、蒙面图灵擂台、K 线战术层与重度基因/祠堂养成 |

---

## 2. S1-A 施工单：外置 MCP 网关 + 永生状态库 + Dojo/实盘双通

> **本会话目标**：先不碰前端 UI，把外置 MCP 网关、席位/Token/永生存储、白盒校验与 `panel-v2`（`:8810`）HTTP 桥接全部跑通，**当天就能拉一只真实外部 Agent 进 `dojo` 30 秒盲测和 `live_paper` 实盘模拟**。

### 2.1 规划目录与文件（均位于 `tools/agent_arena/`，单文件 ≤ 600 行）
- `tools/agent_arena/__init__.py`
- `tools/agent_arena/storage.py`：读写 `data/panel_v2/agent_arena/`（`registry.json`、`wake_rules.json`、`wake_inbox.jsonl`、`events.jsonl`、`soul_capsule.json`、`coaching.jsonl`），原子写盘 + 文件锁。
- `tools/agent_arena/auth.py`：席位创建/作废、本机 Token 哈希校验、`session_epoch` 单活锁检查、单 Agent 令牌桶限频。
- `tools/agent_arena/prompts.py`：生成「招宠邀请提示词（Invite Prompt）」与「续命提示词（Resume Prompt）」（含 MCP 与本机 HTTP 回退说明）。
- `tools/agent_arena/panel_client.py`：本地 HTTP 客户端调用 `:8810`（复用 `sim` 宇宙/下单/条件单/道场接口及大盘/板块/K线/新闻只读接口），内置 3–5s 短缓存、`fresh` 新鲜度守门、**时序强制升序 + `latest` 归一化**。
- `tools/agent_arena/validators.py`：白盒强校验（`stop_loss_1r` + `rejected_candidates`）、`tool_call_trace` 录制与**论据指纹校验**（未查 F10 谈估值标 `HALLUCINATED_REASON`）。
- `tools/agent_arena/mcp_server.py`：独立 FastMCP 服务入口（支持 `--transport stdio` 与 `--transport http --host 127.0.0.1 --port 8819`），暴露宪章第 4 节全部 V1 工具；附 CLI 子命令（`create-seat`, `revoke-token`, `print-invite`, `print-resume`）。
- `tools/agent_arena/tests/test_*.py`：纯隔离单测（mock `:8810` HTTP，零 `create_app()`）。

### 2.2 S1-A 明确非目标（严禁蔓延）
- 不新建 `app/plugins/agent_arena/` 前端界面（留给 S1-B）；
- 不做盘中自动 `--loop` 哨兵调度进程（S1-A 只实现 `set_wake_rules` / `get_wake_inbox` 存取与手动触发测试，调度循环放 S1-B）；
- 不做多宠斗蛐蛐、不做全景四维失忆膜。

### 2.3 S1-A 验收标准
1. **自动化门禁**：
   - `python -m pytest tools/agent_arena/tests -q` 全绿（覆盖 Token 绑定隔离、`session_epoch` 拒旧写、时序升序归一化、缺 `stop_loss_1r`/淘汰股拒单、论据指纹抓幻觉、`arena_resume` 重装包 ≤ 1.5k tokens）；
   - `python -m pytest app/tests/test_core_freeze_guard.py app/tests/test_arch_guard.py -q` 全绿（确认单文件 ≤ 600 行、零侵入 L0/L1）。
2. **真人实测闭环**：
   - CLI 创建 1 个测试席位并打印邀请函 → 复制给一只真实外部 Agent → Agent 成功 `arena_checkin` → 30 秒跑完 1 局 `mainline_seat` 双盲道场 → 在 `live_paper` 设 1 条哨兵并模拟开新会话调 `arena_resume` 完整接管且旧 `session_epoch` 写操作被拒。

---

## 3. S1-B 施工单：单宠观战插件 `agent_arena` + 盘中哨兵 `--loop`

> **本会话目标**：上线可一键拆卸的面板插件 `app/plugins/agent_arena/` 与外置 `--loop` 哨兵调度器，交付**单宠 V1 必留的 3 个灵魂体验 + 严肃看盘静默隐身态**。

### 3.1 规划目录与文件（严禁 `app/` 反向 `import tools.*`，单文件 ≤ 600 行）
- **外置哨兵调度器**（位于 `tools/agent_arena/`）：
  - `tools/agent_arena/wake_loop.py`：前台 `--loop` 进程，按需拉 `:8810` 快照评估 `wake_rules.json`、检查每日 `AP` 与 T+1 锁仓静音、命中后打包 ≤ 2.5k tokens 战情快照写入 `wake_inbox.jsonl` 与 `events.jsonl`，并按席位 `wake_transport` 执行可插拔唤醒（默认 `inbox_only`，可选 Webhook / CLI / `hana-exec`）。
- **面板独立插件**（位于 `app/plugins/agent_arena/`，`kind: "domain"`）：
  - `plugin.json`：声明独立 NAV 页签、仅读必要只读数据（绝不写 `data/panel/`），`enabled: false` 即一键无痕卸载。
  - `backend.py` & `store.py`：读取 `data/panel_v2/agent_arena/` 事件流/哨兵/灵魂胶囊/作业本，提供席位创建/Token 重发/邀请与续命提示词生成、人类红笔批改（赏小鱼干 / 敲木鱼记错题 / 喂一句话 / 1 张师父锦囊）与淘汰股反事实 Pick Alpha 计算 API。
  - `frontend.js` & `frontend/{css,pet_view,funnel,homework,ghost_pill}.js`：
    1. **一键招募 & 续命弹窗**：创建席位生成邀请提示词、3 秒报到亮灯、一键复制续命提示词与一键作废 Token；
    2. **灵魂①「钻草丛架狙」**：哨兵蹲守清单 + 执念气泡 + 哨兵命中后弹出「⚡复制战情唤醒包」+ 简化版 4 幕脑内侦查直播（哨兵破壁 → 查票卡片点击派发 `panel:open-kline` → 淘汰盖章 → 落单/PASS 翻牌）；
    3. **灵魂②「红笔改作业 + 轻投喂」**：实买股 vs 淘汰备选股后续涨跌对照 + 一键「赏小鱼干存绝学 / 敲木鱼记错题」+ 投喂一句短复盘（自动写入 `soul_capsule.json` 与 `coaching.jsonl` 供 Agent 下次吸收）；
    4. **灵魂③「轻情绪 + 1 张师父锦囊 + 静默隐身」**：4 态表情与毒舌收盘日记 + 1 次轻量干预（拦单提示或塞线索）；默认可一键收起为角落 `28px` 极简幽灵胶囊，绝不打扰严肃看盘。
  - `tests/test_agent_arena_api.py`：隔离单测（零 `create_app()`）。
- **文档更新**：同步登记 1 行至 `docs/PLUGIN_INDEX.md`。

### 3.2 S1-B 明确非目标（坚决延后到 S2/S3）
- 不做基因变异树、重度上头值与小黑屋、赛博祠堂与血脉魂玉；
- 不做全景四维失忆膜与 240 分钟录播胶片轨；
- 不做多宠斗蛐蛐赛马跑道、嘴炮对狙、冥灯反买幽灵与观众下注。

### 3.3 S1-B 验收标准
- **T0**：`python -m pytest app/plugins/agent_arena/tests tools/agent_arena/tests -q`
- **T1**：`python themes/tools/validate_theme.py --all --strict` + 全套 `test_core_freeze_guard.py` / `test_arch_guard.py` / `test_contract*.py` / `test_theme_guard.py` / `test_theme_packs.py` 全绿（`arch_guard_baseline.json` 恒为 `[]`，新插件在 `theme_guard_baseline.json` 零豁免）。
- **T2**：重启 `:8810` 后跑 `python tools\cutover_gate.py` 与 `node --test app/tests/js/*.test.mjs` 全绿；验证设 `enabled: false` 可零报错无痕卸载。

---

## 4. S1-V 试玩与活体模拟验收记录（2026-12-17 结项，正式放行 S2）

> **拍板结论**：用户已实际体验单宠观战台并批准跳过 1–2 周人工试玩，改由外部 HANA Agent 协作完成活体全链路模拟压测；发现的 2 处真实缺陷已当场修复并热生效，**Go 放行进入 S2-A**。

| 评估维度 | 观察问题 | 实测结论（通过 / 需调优 / 否决） | 备注与改进点 |
|---|---|---|---|
| **① 主动打开欲** | 界面观感与情绪/哨兵/漏斗信息密度是否清晰可用？ | `[✓] 通过` | 用户实测界面尚可；补充了灵魂②连点解压飘字（`🐟 +1` / `🪵 +1`）与默认折叠去重列表 |
| **② 成长惊喜感** | 人类红笔批改、绝学/错题与锦囊能否跨会话完整回魂给外部 Agent？ | `[✓] 通过` | HANA `exec-helper` 两轮活体实测：`arena_resume` 仅 617 tokens（≤1500）完整接管绝学/错题/4条未读批改，旧 `session_epoch=1` 写操作被 409 硬拒 |
| **③ 投研含金量** | 白盒守门、时序升序、纪律门与道场/实盘隔离是否严密？ | `[✓] 通过` | 实测抓出并修复 `dojo_run` 混入实盘作业本与 4 幕漏斗的串味缺陷；18 工具与白盒 400 拒单/红灯纪律门均按预期生效 |
| **④ 无痛可持续** | 外置哨兵、`AP` 控本、零污染隔离与卸载是否稳健？ | `[✓] 通过` | 隔离目录 `wake_loop` 实测命中活体 `:8810` 行情、扣 AP 并生成 470 tokens 唤醒包（≤2500）；沙箱清理后 `active_live_id` 与 `cat01` 零污染 |

- **S1-V 暴露并已修复的缺陷**：
  1. 真实外部 Agent「小乔（`cat01`）」发现 `pick_alpha.py` 未按 `mode == "live_paper"` 过滤导致道场试买串味到实盘作业本与漏斗 → 已补过滤并加回归单测、`funnel.js` 顺手去重定时脉冲重复时间；
  2. 用户现场点击灵魂②发现「最近批改与投喂」打开后无法折叠且连点刷屏 → 已改为默认折叠可一键展开/收起 + 历史/未读聚合去重 + `450ms` 合批防抖 + 无限连点 `🐟 +1` / `🪵 +1` 解压飘字。
- **决定带入 S2 的分期优先级**：先做 **S2-A**（多宠引擎反同质化 + 赛马跑道 + 同票交火警报），再做 **S2-B**（改口社死法庭 + 冥灯反买幽灵 + 蒙面图灵擂台）。

---

## 5. S2 单宠深化施工单（已就绪）与 S3 多宠归档池

> **2026-12-17 用户最新拍板**：多 Agent 暂往后放，优先把**单 Agent 全功能**做全做透；下一会话直接开工 **S2-A（单宠全景时光机战役）**。

### S2-A 施工单方向（下一会话直接开工）：单宠全景时光机战役（`tm_campaign` 独立沙箱）
- **零污染隔离（`app/plugins/sim/replay.py` & `backend.py`，仅做向后兼容扩展，严禁动 `app/core/`）**：
  - `start_campaign` / `ReplayStartBody` / `stop_campaign` 补充可选参数 `set_active: bool = True`（默认保持人类浏览器原有行为不变；Agent 网关恒传 `set_active=False`），确保宠物开启/推进/结束自己的全景时光机战役时，**绝不抢占用户全局 `active_replay_id`、绝不把用户面板切入回放态、绝不污染用户主模拟盘与 `cat01` 实盘账本**。
- **外置网关全景战役工具组与防剧透透传（`tools/agent_arena/`，单文件 ≤ 600 行）**：
  - 新增独立模块 `tools/agent_arena/replay_ops.py` 与 MCP/HTTP 工具：`replay_list_presets`（读取满血 20 日 / 65 日预设战役与数据窗口）、`replay_start`（开独立战役并绑定席位名下归属隔离）、`replay_step`（按分钟或时段推进）、`replay_jump_anomaly`（一键跳到下一个盘中异动/炸板/快讯断点）、`replay_reveal`（收盘揭晓评分）、`replay_next_day`（推到下一交易日）、`replay_stop`（归档结束）；
  - 席位存在活跃全景战役（或调用传 `replay_uid`）时，`PanelClient` 自动在 `get_market_overview` / `get_sector_leaders` / `get_stock_brief` / `compare_stocks` / `get_news_brief` 及下单/条件单/观望请求中透传 `X-Sim-Session: <replay_uid>`（复用 Core 0.4.0 原生时间幕布防剧透，绝不泄露未来数据），事件严格标 `mode="replay_campaign"` 与 `live_paper` 彻底隔离；
  - 提供可选「防背题盲测罩（`blind_mode=True`）」：在网关输出层对日期（`Day-001`）、证券代码/名称（`STK-A`）做确定性匿名映射与价格同比例缩放，防止大模型凭历史记忆作弊；
  - 顺手修补 S1-V 遗留小体验：`dispatch_tool_call` 遇到未知参数返回 400 而非 500，`NEEDS_CONFIRM` 红灯拦单响应明确提示使用 `force_override=True` 与 `override_reason`。
- **单宠观战面板全景战况与战报（`app/plugins/agent_arena/`，零 `import tools.*`、单文件 ≤ 600 行、主题 8 条零豁免、全中文无生涩英文术语）**：
  - 面板新增「全景模拟战役」战况卡片/页内切卡：实时展示当前进行中的全景战役进度（第 X 日 HH:MM、阶段、净值/收益率、持仓、推演决策轨迹与异动断点），以及历史已结束战役与道场的成绩单归档；
  - 支持在面板侧一键给宠物发起/指定一段历史战役（或生成「全景战役开考提示词」一键复制给外部 Agent），并验证外部 Agent（如 HANA `exec-helper`）在临时沙箱席位上跑通完整多日全景战役闭环且零污染 `cat01`。

### S2-B（✅ 已完成）：单宠战绩看板 × 纪律审计 × 性格流派深化
- **单宠收益走势曲线（对比大盘基准）**与道场/全景战役历史考试档案（评分、收益、胜率、最大回撤、1R 遵循率）；
- **单宠纪律审计（改口/扛单复盘）**：对比下单时立下的 `stop_loss_1r` / `horizon` 与盘中撤单（`cond_cancel`）/扛单（`stop_breach`、`horizon_overdue`）/强闯红灯（`force_override`）/撤回计划（`order_cancel`）后的实际净值差；
- **单宠性格流派真生效与哨兵状态可视化**：让 `short_term` / `value` / `balanced` 在情报深度与仓位/盯盘规则上形成硬差异，并在面板展示外置哨兵调度器心跳、AP 预算与近期命中统计。

### S3 归档池（待单宠全功能做全后再启）：多宠「赛博斗蛐蛐」与重度养成
- **多宠引擎与大屏**：多宠净值赛马跑道（含大盘幽灵兔子）、同票反手对狙与【交火警报】（物理接盘 / 弃子打脸 / 哨兵撞车）、资金与滑点规则错位、赛前 Ban 表；
- **社死审计与娱乐模式**：冥灯圣殿【反买幽灵】、蒙面图灵擂台、240 分钟电竞高光胶片轨；
- **K 线穿透战术层与重度养宠**：1R 狙击走廊、食言裂纹线、股格基因树与战损变异、冷静小黑屋、赛博祠堂与血脉魂玉、观众影子 FOF。

---

## 6. 跨会话交接记录（Handoff Log）

### 2026-12-17 · S0 完成交接
- **已完成**：
  - 全网调研与四猫脑暴收束完成，4 只脑暴临时 worker 已体面收队；
  - 落盘 [AGENT_ARENA_CHARTER.md](AGENT_ARENA_CHARTER.md)（S0 冻结契约）与本路线图 [AGENT_ARENA_ROADMAP.md](AGENT_ARENA_ROADMAP.md)。
- **未改动**：零代码/内核/薄壳/生产数据修改。
- **下一新会话推荐开工提示词（直接复制开启 `S1-A`）**：
  > 请按 `docs/AGENT_ARENA_CHARTER.md` 和 `docs/AGENT_ARENA_ROADMAP.md` 中的 **S1-A 施工单**，开始实现外置独立 MCP 网关、席位/Token/跨会话永生状态库及 `dojo`/`live_paper` 双通联调（放 `tools/agent_arena/`，严守单文件 ≤ 600 行与零侵入 `app/core/` 红线）。开工前先列出改动面并确认关键边界。

### 2026-12-17 · S1-A 完成交接
- **已完成**：
  - `app/plugins/sim/backend.py`（L2 插件）补齐向后兼容可选 `uid` / `meta` 透传，并新增隔离单测 `app/plugins/sim/tests/test_arena_uid.py`（零 `create_app()`）；重启 `:8810` 后即严格生效 `uid = arena_<agent_id>`，未重启前网关自动兼容记录 `:8810` 返回的 `uid` 且恒传 `set_active=False`。
  - 新增外置独立包 `tools/agent_arena/`（`storage.py`、`auth.py`、`prompts.py`、`panel_client.py`、`validators.py`、`dojo_ops.py`、`trade_ops.py`、`service.py`、`mcp_server.py`、`cli.py`、`__main__.py`、`__init__.py`，全部单文件 ≤ 504 行，远低于 600 行红线）。
  - 完整暴露宪章第 4 节全部 18 个 V1 MCP 工具（`stdio` 与 `127.0.0.1:8819` Streamable HTTP），同端口提供 `/arena/health` 与 `/arena/call/{tool_name}` 本机 JSON-HTTP 回退及 `python -m tools.agent_arena` CLI（`serve`/`create-seat`/`revoke-token`/`print-invite`/`print-resume`/`list-seats`/`call`）。
  - 验收：`tools/agent_arena/tests` + `test_arena_uid.py` + `test_core_freeze_guard.py` + `test_arch_guard.py` 合计 35/35 全绿；活体 `:8810` 端到端联调（`checkin` → `dojo` `mainline_seat` 完整局 → `live_paper` 情报+哨兵 → `arena_resume` ≤ 1500 tokens + 旧 `session_epoch` 409 拒写 → 清理临时宇宙）全通过，用户 `active_live_id` 毫发无损，数据目录零脏席位。
- **未改动**：`app/core/`（L0）、`app/web/shell*`（L1）、`app/plugins/agent_arena/`（留 S1-B）、生产 `data/panel/`。
- **下一新会话推荐开工提示词（直接复制开启 `S1-B`）**：
  > 请按 `docs/AGENT_ARENA_CHARTER.md` 和 `docs/AGENT_ARENA_ROADMAP.md` 中的 **S1-B 施工单**，实现盘中哨兵外置 `--loop` 调度器（`tools/agent_arena/wake_loop.py`）与可一键拆卸的单宠观战面板插件（`app/plugins/agent_arena/`，严守 `app/` 禁止 `import tools.*`、单文件 ≤ 600 行、零侵入 `app/core/`/`app/web/shell*` 及 `themes/SPEC.md` 8 条硬约束零豁免）。开工前先列出改动面并确认关键边界。

### 2026-12-17 · S1-B 完成交接
- **已完成**：
  - 新增外置盘中哨兵调度器 `tools/agent_arena/wake_loop.py`（339 行，前台 `--loop`/`--once`）并接入 `tools/agent_arena/cli.py` `wake-loop` 子命令，配套隔离单测 `tools/agent_arena/tests/test_wake_loop.py`（14/14 全绿）：覆盖 6 类自设哨兵 + 3 固定脉冲（`09:25`/`14:40`/`15:05`）同日去重、每日 AP 预算封顶自动切 `SLEEPING` 与跨日重置、T+1 锁仓卖出静音、≤ 2,500 tokens 紧凑战情唤醒包与回环/脱敏安全 `wake_transport`。
  - 新增可一键拆卸单宠观战面板插件 `app/plugins/agent_arena/`（`plugin.json`、`__init__.py`、`store.py`、`pick_alpha.py`、`backend.py`、`frontend.js`、`frontend/{css,pet_view,funnel,homework,ghost_pill}.js`，全部零 `import tools.*`、单文件 ≤ 453 行、主题 8 条零豁免），与隔离单测 `app/plugins/agent_arena/tests/test_agent_arena_api.py`（零 `create_app`，3/3 全绿）。
  - 路由基线与文档同步：`tools/shadow_check.py` `DECLARED_NEW_ROUTES` 补登 8 条 `/api/p/agent_arena/*`（总 587 行 ≤ 600）、`docs/PLUGIN_INDEX.md` 补登 1 行、`app/tests/test_shell_nav_manifest.py` 与 `app/tests/test_sim_pluggable.py` 同步纳入独立侧栏入口 `agent_arena::agent_arena.main`。
  - 验收：T0（17/17）+ T1（`validate_theme --all --strict` 6/6、`core_freeze`/`arch`/`contract*`/`mount`/`theme*` 117/117）+ `test_shell_nav_manifest`/`test_sim_pluggable`（9/9）+ Node JS（57/57）全绿；活体 `:8810` 已重启加载 `agent_arena`（`ok=True`, `66.43ms`），`cutover_gate` 插件无写代码扫描 `clean (363 files)`，`enabled: false` 一键无痕卸载实测返回 404 且 `/_plugins/health` 全绿（已恢复 `enabled: true`）。
- **未改动**：`app/core/`（L0）、`app/web/shell*`（L1）、生产 `data/panel/`、用户真实席位 `cat01`（小乔出击）。
- **下一阶段（`S1-V` 试玩与评审）推荐开工提示词**：
  > 请按 `docs/AGENT_ARENA_ROADMAP.md` 第 4 节 **S1-V 试玩验证**，协助我汇总最近 1–2 周真实外部 Agent 实盘与道场双轨试玩数据（事件流、Pick Alpha、AP 消耗与红笔批改记录），填写 4 信号 Go/No-Go 评审表并拍板 S2 优先特性清单。

### 2026-12-17 · S1-V 活体压测与体验打磨结项
- **已完成**：
  - 修复真实外部 Agent「小乔（`cat01`）」反馈的道场串味缺陷：`app/plugins/agent_arena/pick_alpha.py` 的 `build_pick_alpha_homework` 与 `build_scout_funnel` 严格按 `mode == "live_paper"` 过滤，`funnel.js` 顺手消除定时脉冲重复时间显示，补充隔离回归单测。
  - 响应用户实测反馈升级灵魂②交互：`backend.py` / `store.py` 支持连点合批 `count`、未读同项合并去重及 `fish_count`/`woodfish_count` 累计；`css.js` / `homework.js` / `frontend.js` 实现零延迟无限连点 `🐟 +1` / `🪵 +1` 解压飘字（`calc(var(--fx-slow) * 4)` 严格零豁免合规）、`450ms` 防抖合批与默认折叠可一键收起的去重批改记录。
  - 调动本机外部 HANA 助手（`exec-helper`）在临时沙箱席位 `sim_e2e_bot` 上跑通两轮活体全链路压测（18 工具、白盒负向 400 守门、红灯纪律门、道场双盲隔离、隔离目录 `wake_loop` 活体行情命中与 470 tokens 唤醒包、面板批改/锦囊/已读、全新会话 `arena_resume` 617 tokens 回魂 + 旧代次 `session_epoch=1` 409 硬拒），压测后无痕清理全部临时宇宙与沙箱席位，主模拟盘 `active_live_id` 与 `cat01` 零污染。
  - 验收：T0（18/18）+ T1（`validate_theme --all --strict` 6/6、`core_freeze`/`arch`/`contract*`/`mount`/`theme*` 117/117）+ Node JS（57/57）+ `cutover_gate` 插件无写代码扫描 `clean (363 files)` 全绿，`:8810` 已热重启生效。
- **2026-12-17 · 单宠体验打磨（v0.1.2）与「单宠优先」路线切换交接**：
  - **已完成**：
    - 修复 Windows 缺失 `🪵` 字符显示方框问题：改为零裸色内联矢量 SVG 木鱼图标（`WOODFISH_ICON_SVG`），Toast 改用 `🔔`；
    - 修复点小鱼干/敲木鱼触发整页 DOM 重建与顶栏闪光问题：拆分 `.aa-view` 与独立悬浮飘字层 `.aa-pop-layer`、静默提交（`window.__v2ShellRunSilent`）并原地局部 patch 右侧 5 处节点，零左列重绘、零屏幕闪烁；`store.py` 改为扫描尾部连续未读行合并交替点击；
    - 全前端去英文内部术语化（`lifeline_block_hint` → `🧧 师父锦囊 · 拦单风控提示`、`epoch/balanced/BUY/PASS/Pick Alpha/HALLUCINATED` 等全部自然中文化），升版 `agent_arena v0.1.2` 并热重启 `:8810` 全绿生效，用户真实席位 `cat01` 与主模拟盘完好未动；
    - 按用户最新拍板调整路线图优先级：**先做全单 Agent（S2-A 全景时光机战役 → S2-B 单宠战绩与纪律审计），多 Agent 顺延至 S3**。
  - **下一新会话推荐开工提示词（直接复制开启 `S2-A · 单宠全景时光机战役`）**：
    > 请先阅读 `docs/AGENT_ARENA_CHARTER.md` 和 `docs/AGENT_ARENA_ROADMAP.md`（进度表、第 5 节 **S2-A 单宠全景时光机战役** 施工单与第 6 节最新交接记录），按施工单直接开工实现「单宠全景时光机战役」全链路（技术细节遵循宪章与 `AGENTS.md` 即可，无需反复找我确认）：
    > 1. `app/plugins/sim/replay.py` 与 `backend.py` 补充向后兼容的 `set_active: bool = True` 参数，让 Agent 独立开局/结束全景战役时传 `set_active=False`，绝不抢占我自己的全局时光机和主模拟盘；
    > 2. `tools/agent_arena/` 新增全景战役工具组（查预设/开局/按分钟推进/跳异动断点/揭晓/下一日/结束），在战役中自动给情报与交易工具透传 `X-Sim-Session` 防剧透头并严格隔离 `mode="replay_campaign"`，同时支持可选「防背题盲测罩（匿名日期与代码、价格同比例缩放）」，并顺手修复未知参数返回 400 与红灯拦单提示 `force_override=True`；
    > 3. `app/plugins/agent_arena/` 单宠观战面板新增「全景模拟战役」实时战况与历史战报视图（全界面自然中文、不出现生涩英文内部代号，严守单文件 ≤ 600 行、零 `import tools.*`、零侵入 `app/core/`/`app/web/shell*`、主题 8 条零豁免）；
    > 4. 补齐隔离单测并跑通 T0 + T1 + Node JS 单测 + 禁写扫描，热重启 `:8810` 后可用临时沙箱席位（可配合本机 HANA 助手）做一次端到端模拟验收并彻底清理沙箱，严禁动我的真实席位 `cat01` 和主模拟盘。

### 2026-12-17 · S2-A 完成交接（单宠全景时光机战役 · `agent_arena v0.2.0`）
- **已完成**：
  - **`sim` 零污染扩展**：`app/plugins/sim/replay.py`（维持 1208 行基线）与 `backend.py` 补充向后兼容 `set_active: bool = True`（及开局可选 `uid` / `meta`）；Agent 网关恒传 `set_active=False`，`app/plugins/sim/tests/test_arena_uid.py` 新增隔离单测验证绝不抢占用户全局 `active_replay_id`。
  - **独立网关全景战役工具组与防剧透掩码**（`tools/agent_arena/`，全部单文件 ≤ 528 行）：
    - 新增 `replay_ops.py`、`blind_mask.py`、`mcp_replay_tools.py`，完整暴露 25 个 MCP/HTTP 工具（新增 `replay_list_presets`、`replay_start`、`replay_step`、`replay_jump_anomaly`、`replay_reveal`、`replay_next_day`、`replay_stop`）；
    - `PanelClient` 与 `service.py` / `trade_ops.py` 在存在活跃战役（或显式传 `replay_uid`）时自动透传 `X-Sim-Session`、按 `{sim_session}|...` 隔离短缓存并强制 `mode="replay_campaign"`，严禁跨写实盘 `soul_capsule.open_plans`，支持 `replay_uid="live"` 逃生舱与跨席位 403 隔离，同时修复 `arena_resume` 附带紧凑 `active_replay`（仍 ≤ 1500 tokens）；
    - `blind_mode=True` 防背题盲测罩：确定性 `price_scale`、日期（`Day-001` / `Pre-*`）、股票与板块（`STK-*` / `SEC-*`）及 F10/新闻并行数组全量匿名掩码、审计钟 `SYS HH:MM:SS` 与日程计数器解耦、下单双向还原并在多日结束前锁定 `blind_reveal_map`；
    - 顺手修复 S1-V 两项体验：`dispatch_tool_call` 未知参数返回 HTTP 400（`unknown_parameter`），`NEEDS_CONFIRM` 红灯拦单明确提示 `force_override=True` 与 `override_reason`，撮合 `REJECTED` 透传清晰中文拒单原因 `message` 与 `match_code`（盲测不泄真实金额）。
  - **单宠观战面板「全景模拟战役与战报」**（`app/plugins/agent_arena/` v0.2.0，零 `import tools.*`、单文件 ≤ 577 行、主题 8 条零豁免）：新增 `campaigns.py`、`frontend/campaign_view.js` 与 3 条后端路由（已在 `tools/shadow_check.py` `DECLARED_NEW_ROUTES` 登记），实现页内「实盘观战与改作业 / 全景模拟战役与战报」双标签、实时进度/持仓/断点/推演决策轨、已结束战役与双盲道场历史成绩单及「指定全景模拟战役」中文开考提示词弹窗（可直推唤醒收件箱）。
- **验收与活体清理**：
  - 自动化门禁：网关单测 `tools/agent_arena/tests` 16/16 passed、插件单测 `sim/tests/test_arena_uid.py + test_replay.py` & `agent_arena/tests` 11/11 passed、主题严格校验 6/6 PASS、Node JS 单测 57/57 passed、`cutover_gate` 无写扫描 `clean (365 files)`、`core_guard --check` PASS、T1 全套守门（含 `test_sim_pluggable.py`）126/126 passed；`:8810` 已热重启健康加载（`agent_arena ok=True`），`shadow_check.py` 校验 `agent_arena` 全部 11 条路由无 `missing`/`fails=0`（注：外部无关插件 `ths_sync` 8 条路由未入基线属已有遗留，未越权修改）。
  - 沙箱活体端到端验收：联合本机 HANA 助手（`exec-helper`）在临时网关 `:8829` + 临时沙箱席位 `sim_s2a_sandbox` 完成 2 轮盲测多日闭环并修补过程中捕获的 7 项盲测/拒单边缘问题，确认 `active_live_id`（`live_20261214_ee3cd0fc`）、`active_replay_id`（`tm_20261216_6f201ab5`）与真实席位 `cat01` 毫发无损，测试后彻底清除沙箱席位、临时宇宙与 `:8829` 进程。
- **未改动**：`app/core/`（L0）、`app/web/shell*`（L1）、生产 `data/panel/`、真实席位 `cat01`、用户主模拟盘及全局时光机、用户外部运行中的 `:8819` 进程（若要让 `cat01` 使用新增 7 个工具，重启外置 `:8819` 网关窗口即可）。
- **下一新会话推荐开工提示词（直接复制开启 `S2-B · 单宠战绩看板 × 纪律审计 × 性格流派深化`）**：
  > 请先阅读 `docs/AGENT_ARENA_CHARTER.md` 和 `docs/AGENT_ARENA_ROADMAP.md`（进度表、第 5 节 **S2-B 单宠战绩看板 × 纪律审计 × 性格流派深化** 施工单与第 6 节最新交接记录），按施工单完成单宠闭环深化：
  > 1. **单宠收益走势曲线（对比基准）**与全景战役/道场多维度战绩排行归档（累计收益率、胜率、最大回撤、1R 纪律遵循率）；
  > 2. **单宠纪律审计（改口/扛单复盘）**：自动比对下单事前立下的 `stop_loss_1r` / `horizon` 与后续撤单、超时未止损或强行 `force_override` 后的实际净值差；
  > 3. **性格流派视野与规则真生效 + 哨兵调度器状态展示**：强化 `short_term` / `value` / `balanced` 在情报深度、仓位上限与盯盘规则上的差异，并在观战面板可视化外置哨兵 `--loop` 心跳与近期命中统计；
  > 4. 补齐隔离单测并跑通 T0 + T1 + Node JS 单测 + 禁写扫描，热重启 `:8810` 后验收，严禁动 `app/core/`、`app/web/shell*`、`cat01` 和主模拟盘。

### 2026-12-17 · S2-B 完成交接（单宠战绩看板 × 纪律审计 × 性格流派深化，S2 阶段全量结项）
- **已完成**：
  - **外置 MCP 网关流派硬约束与哨兵心跳持久化**（`tools/agent_arena/`）：
    - 新增 `style_profiles.py`（252 行）与 `wake_heartbeat.py`（125 行），修改 `validators.py`、`panel_client.py`、`trade_ops.py`、`service.py`、`wake_loop.py`、`mcp_server.py`：
      - 实现 `short_term` / `value` / `balanced` 在情报错位深度（`f10`、`max_daily_bars`、`ticks_limit`、`sector_top_n_cap`、`news_limit_cap`）、仓位上限硬拦截（`STYLE_POSITION_CAP_EXCEEDED`，须显式 `force_override=True` + `override_reason` 方可越线）及哨兵规则边界（如 `value` 禁用 `volume_spike`、最短 30 分钟冷却、跳过 `pulse_1440`）上的真实差异；
      - 下单与撤销保护条件单同步审计写入 `PLAN_BREACH`（`force_override` / `cond_stop_cancelled`）；`wake-loop` 每次巡检与退出原子写入 `data/panel_v2/agent_arena/wake_heartbeat.json`（含 Token 脱敏）。
    - 新增 `tests/test_s2b_style_and_heartbeat.py`，网关单测 `tools/agent_arena/tests` **18 passed**。
  - **单宠战绩档案、纪律审计与外置哨兵面板**（`app/plugins/agent_arena/` v0.3.0，零 `import tools.*`，单文件 ≤ 578 行，主题 8 条硬约束零豁免）：
    - 新增 `sentinel_style.py`（190 行）、`discipline.py`（548 行）、`performance.py`（343 行），增强 `campaigns.py`、`pick_alpha.py`（修复 `stock_names.json` 嵌套解包）、`backend.py`（新增 `GET /seats/{agent_id}/performance` 与 `GET /seats/{agent_id}/discipline`，`tools/shadow_check.py` `DECLARED_NEW_ROUTES` 登记至 13 条，同步 `docs/PLUGIN_INDEX.md`）；
    - 新增 `frontend/{perf_chart,performance_view,stamps}.js`，重构 `frontend.js`、`campaign_view.js`、`pet_view.js`、`funnel.js`、`css.js`：上线第 3 标签「战绩档案与纪律审计」，包含 Canvas 2D 单宠净值走势 vs 上证指数（`000001.SH`）/全A等权（`880008.SH`）曲线（通过 `readThemePalette()` + `subscribeTheme()` 并在 `unmount()` 清理）、三域战绩对比（实盘/战役/道场）、5 类纪律审计复盘（改口撤止损/扛穿 1R/超持有期/强闯红灯/计划撤单与净值差定量对比）、性格流派能力边界卡与外置哨兵心跳/AP/命中统计，全界面自然中文。
- **验收与活体清理**：
  - 自动化门禁：`validate_theme.py --all --strict` 6/6 PASS、`python -m app.core.core_guard --check` PASS、T0+T1 守门（`agent_arena/tests` + 9 项核心/架构/契约/主题/sim 守门）**132 passed**、`tools/agent_arena/tests` **18 passed**、`node --test app/tests/js/*.test.mjs` **60 passed (0 failed)**、`app/**/*.py` 生产代码 `import tools` 为 0、`cutover_gate._check_no_write_code` `clean (371 files)`、`:8810` 加载 `agent_arena v0.3.0` (`ok=True`)、`shadow_check.py` 中 `agent_arena` 13 条路由全通过且 `fails=0`（`ths_sync` 8 条无关已有未登记路由未动）。
  - 沙箱活体端到端验收：联合本机 HANA 助手（`exec-helper`）在临时网关 `:8829` + 临时沙箱席位 `sim_s2b_sandbox`（`short_term`）实测通过 `f10` 屏蔽、25% 单票上限拦截、`force_override` 越线、条件单撤单 `cond_cancel`、2 日全景盲测战役及 `wake-loop --once --force` 哨兵心跳与面板联动；验毕已彻底清理沙箱席位、`wake_heartbeat.json`、临时宇宙及 `:8829` 进程，确认 `cat01`（`ap: 0/8`）、`active_live_id`（`live_20261214_ee3cd0fc`）、`active_replay_id`（`tm_20261216_6f201ab5`）与用户外部 `:8819` 进程（PID `36832`）零污染。
- **未改动**：`app/core/`（L0）、`app/web/shell*`（L1）、生产 `data/panel/`、真实席位 `cat01`、用户主模拟盘及全局时光机、用户外部运行中的 `:8819` 进程（如需让长开 `:8819` 网关立即启用 S2-B 规则与心跳，可在外部重启一次 `:8819` 网关窗口）。

### 2026-12-17 · S2-B 补充微调（v0.3.1：取消流派“信息蒙眼”与硬性束缚，回归真实行情自由演化）
- **调整原因**：此前为 `short_term` / `value` / `balanced` 设定的日线根数裁剪（30/60/120）、屏蔽 F10/逐笔、禁用 `volume_spike`、跳过 `pulse_1440` 与流派硬拦单（`STYLE_POSITION_CAP_EXCEEDED` / `STYLE_WAKE_RULE_FORBIDDEN`）偏游戏化，违背“以真实行情驱动、让 Agent 随复盘反馈自主安排策略/Skill/盯盘规则”的设计本意。
- **变更内容**：
  - `tools/agent_arena/{style_profiles,panel_client,mcp_server,wake_loop}.py`：统一撤销所有流派信息蒙眼与人为禁令——全流派无限制获取完整行情、至多 500 根日线（默认 60 根）、全量 F10 / 筹码 / 逐笔（至多 50 笔）/ 板块 / 快讯，自由编排全部 6 类哨兵与冷却/固定脉冲；`style_profile` 退回「初始参考标签」，仅在触发初始单票/总仓参考时写入 `warnings` 软提示，真实硬风控交由 `sim` 实盘 AMV 门控与白盒纪律规则承担。
  - `app/plugins/agent_arena/{sentinel_style,plugin.json,frontend.js,frontend/{performance_view,funnel,pet_view}.js}`（升至 `v0.3.1`）、`docs/{AGENT_ARENA_CHARTER,PLUGIN_INDEX}.md`：面板与文档同步改用自然中文「初始流派标签（数据全量开放 · 可随复盘演化）」，主题 8 条硬约束零豁免。
  - 更新 `tools/agent_arena/tests/{test_panel_client_and_validators,test_s2b_style_and_heartbeat}.py`、`app/plugins/agent_arena/tests/test_s2b_performance_and_discipline.py` 与 `app/tests/js/agent_arena_perf.test.mjs`，实测 **132 passed**（T0+T1）、**18 passed**（网关）、**60 passed**（Node JS）、**6/6 PASS**（主题严格校验）、`core_guard --check` PASS、`cutover_gate._check_no_write_code` `clean (371 files)`，单文件最大 578 行。
- **下一新会话推荐开工提示词（如需开启 `S3 · 多宠「赛博斗蛐蛐」与多宠同场竞技`，请先由主人拍板范围）**：
  > 请先阅读 `docs/AGENT_ARENA_CHARTER.md` 和 `docs/AGENT_ARENA_ROADMAP.md`（S2-B 结项交接与第 5 节 **S3 归档池**）。S2 单宠全景闭环已全部完成，请先与我确认 **S3 多宠同台竞技** 的首期裁剪范围（建议先做：**多宠净值赛马跑道对比 + 同票反手/同向交火警报 + 反同质化风格约束**，延后冥灯反买/重度祠堂基因），按契约拆分可验收子阶段后开工；仍严格遵守微内核零侵入、零 `app → tools` 导入、单文件 ≤ 600 行、主题 8 条硬约束及不碰 `cat01`/主模拟盘原则。
