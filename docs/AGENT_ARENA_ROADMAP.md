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
| **S3** | 多宠「赛博斗蛐蛐」与开放赛场生态 | ✅ 已完成（**S3-A ~ S3-F `v0.5.3` 全部闭环** ✅） | 4 | **S3-A（✅）**：多宠净值赛马跑道、同票交火四类警报、风控契约分野审计、全站观战多宠秒切；**S3-B（✅）**：8款战袍主题色+16×16像素头像、多宠同图K线买卖点与1R止损线、五段免扣AP哨兵与卡点定时器；**S3-C/D（✅）**：纯自包含本地 Skill 一键装机（零 MCP / 零置顶记忆污染）、无损暂停休战/恢复省流与安全删席；**S3-F `v0.5.3`（✅）**：一席一专属看盘会话指纹自动锁定 × 原会话持续续聊（零新建垃圾会话、正在推理自动避让、会话满了一键换新会话接续）× 面板彻底去运维化 |
| **S4-Companion** | 全站可随意拖拽悬浮陪伴小玩偶 | 📋 下一期（已由主人拍板立项） | 1 | 将静态迷你幽灵胶囊升级为全站可自由拖拽吸附的像素/动态悬浮小玩偶：实时展示宠物情绪/盯盘状态气泡，支持在任意 K 线/分时页面一键轻拍唤醒它「一起看当前这只票 / 一起商量下单」 |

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

### 2026-12-18 · 全站沉浸式实况观战升级（`agent_arena v0.4.0` · 道场归人类 / 竞技场归 Agent 实况导播）
- **升级背景与边界**：确立「模拟道场 = 人类操盘主控，Agent 竞技场 = Agent 操盘主控 + 人类全站沉浸式导播观战」清晰边界，100% 零改动 `app/core/`、`app/web/shell*.js` 与 `app/plugins/sim/`。
- **核心交付**：
  - **外置网关实况独白与导播节拍阀**（`tools/agent_arena/spectate_pacing.py` 及 `replay_ops.py`、`service.py`、`trade_ops.py`、`mcp_server.py`、`mcp_replay_tools.py`、`prompts.py`）：全侦查/步进/条件单工具新增可选 `thought` 一句话盘感独白落盘；`replay_start` 自动确认开考握手票据；观战在线期间自动防瞬移限幅（盘前跨跳先停靠 `09:30`、盘中按 `slow=15m / normal=20m` 拆步并留呼吸间隔）、支持主人暂停挂起返回无错心跳 `paused_by_viewer=True`、浏览器心跳失活 `>18s` 自动解封零死锁，并透传 `triggered_news` / `triggered_alerts`。
  - **面板后端 1s 游标增量流与盲测同声传译**（`app/plugins/agent_arena/spectate.py`、`backend.py`、`campaigns.py`，路由登记至 `tools/shadow_check.py` 共 15 条）：新增 `GET /seats/{agent_id}/spectate/poll` 与 `POST /seats/{agent_id}/spectate/control`，组装与 `shell_sim.js` 100% 同构的 `sim_session`，并在盲测局将 `STK-* / SEC-* / Day-*` 同声传译还原为真实股票简称、板块与历史日期。
  - **面板前端三段式连接雷达框与全站伴飞导播浮层**（`frontend/{spectate_handshake,spectate_overlay,spectate_overlay_view}.js`、`frontend.js`、`campaign_view.js`、`pet_view.js`、`css.js`）：点发起战役自动复制指令并进入实时握手雷达（`等待连接 → 已唤醒 → 已连接自动切入全站全景`）；`document.body` 常驻右下角导播小窗与战术气泡（1s 驱动 `__v2SimShell.updateSession` 与右上角历史快讯弹窗、点股票直开带 AI 买卖点与 1R 止损线的回放 K 线、支持 `Space` 暂停/三档倍速/内联发锦囊、顶栏 `🚪 退出观战` 安全接管与手工下单 `409` 防误触拦截）。
- **2026-12-18 · 实测体验打磨升级（`agent_arena v0.4.1` · 锦囊分域直投 / 跨日分时待开盘 / 零转圈预热 / 双钟追帧流逝动画）**：
  - **锦囊实盘/战役分域隔离与网关直投**：`agent_arena/{store,backend,pick_alpha,spectate}.py` 按 `replay_uid` + 模拟交易日独立计额并过滤实盘 `wake_inbox` / 作业本；`tools/agent_arena/{storage,replay_ops,service}.py` 在 `replay_step` / `replay_jump_anomaly` 返回时自动挂载未读战役锦囊 `urgent_lifeline`（盲测自动脱敏）。
  - **跨日 `08:30` 盘前分时待开盘态**：`kline/intraday.py`、`kline/frontend/v2/{chart_intraday,host,host_addons}.js` 与 `intraday/frontend/indexgrid_calc.js` 在回放跨日 `08:30~09:15` 解除旧日锚定并绘制昨收 `0.00%` 基准待开盘态，消除「暂无分时数据 / 分时取数失败」。
  - **零转圈预热与客户端回放快照缓存**：`amv/{research,backend}.py`、`sector/backend.py`、`sim/replay_preload.py` 补齐研究/板块预热钩子与 T+1 次日后台提前预热；前端 `spectate_animator.js` 提供回放只读快照 LRU 缓存与核心接口静默预取，切页秒开不触发 `150ms` 转圈遮罩。
  - **双钟解耦 · K 线/分时追帧流逝演变动画**：新增 `agent_arena/frontend/spectate_animator.js`、`kline/frontend/v2/replay_tween.js`、`intraday/frontend/replay_tween.js` 及 `chart_candle.js::patchLiveBar`，解耦后台 AI 思考时钟与前台显示时钟，本地 0 请求逐分钟绘制分时延伸与日/分钟 K 线高低影线生长，并按显示时钟精准卡点弹出想法气泡与突发快讯。

- **下一新会话推荐开工提示词（如需开启 `S3 · 多宠「赛博斗蛐蛐」与多宠同场竞技`，请先由主人拍板范围）**：
  > 请先阅读 `docs/AGENT_ARENA_CHARTER.md` 和 `docs/AGENT_ARENA_ROADMAP.md`（S2-B 结项交接与第 5 节 **S3 归档池**）。S2 单宠全景闭环已全部完成，请先与我确认 **S3 多宠同台竞技** 的首期裁剪范围（建议先做：**多宠净值赛马跑道对比 + 同票反手/同向交火警报 + 反同质化风格约束**，延后冥灯反买/重度祠堂基因），按契约拆分可验收子阶段后开工；仍严格遵守微内核零侵入、零 `app → tools` 导入、单文件 ≤ 600 行、主题 8 条硬约束及不碰 `cat01`/主模拟盘原则。

### 2026-12-19 · 小乔五场实测清单全量闭环 + S3-A 首期多宠同台竞技上线（`agent_arena v0.5.0`，本地分支 `feat/agent-arena`）
- **已完成**：
  - **Git 分支隔离**：按主人拍板将竞技场开发提交归入独立本地分支 `feat/agent-arena`（不 `git push`），`main` 对齐回线上 `v2.0.4`（`dd798d7`）以便非竞技场模块随时独立发版。
  - **S3-A 首期多宠净值赛马跑道与同题擂台**（`app/plugins/agent_arena/derby.py`、`backend.py`，新增 `GET /derby` 与 `POST /derby/campaign_prompts`，路由登记至 `tools/shadow_check.py` 共 17 条）：
    - 支持 **「实盘同场赛马」** 与 **「同题战役擂台」**（自动按历史战役 `start_date` 聚合多宠同考窗口）双模式，将多席位收益序列对齐至统一时间轴并叠加 `上证指数 (000001.SH)` / `全A等权 (880008.SH)` 双幽灵兔子基准；
    - 赛马龙虎榜读取每只 Agent 自报 `risk_contract`（单票/总仓/1R 上限）与流派初设做**反同质化风格分野审计**；支持「🎺 同题多宠开考」一键为多席位分别创建独立盲测沙箱并签发开考指令包（可选直推各宠 `wake_inbox`）。
  - **S3-A 四类同票交火警报与行情裁判**（`app/plugins/agent_arena/crossfire.py`）：
    - 自动扫描多席位交易、淘汰股、持仓与哨兵，识别 **⚔️ 反手对狙（物理接盘）**、**🎯 弃子打脸（审美分歧）**、**🤝 同票抱团（1R 防线错位）**、**🌿 草丛撞车（哨兵同频）** 四大戏剧性交锋；结合 `track_pool.db` / `quotes` 后续涨跌自动给出胜负裁判，并在各自随机盲测罩下按底层真实标的识别交火且调用 `translate_blind_text` 同声传译为真实股票简称。
  - **面板第 4 主标签「🦗 多宠同台竞技」与全站观战多宠秒切**（`frontend/{derby_chart,derby_view,css,campaign_view,homework,pet_view,spectate_handshake,stamps,spectate_overlay,spectate_overlay_view}.js`、`frontend.js`、`spectate.py`）：
    - `derby_chart.js` 使用语义 CSS 变量与 `subscribeTheme()` 绘制多宠彩色赛马轨道、终点领跑铭牌与悬停名次浮层（T1–T8 零豁免，单宠时优雅展示双基准兔子陪跑与招募新对手引导）；
    - `spectate.py` 轮询返回 `peer_active_replays`，当 `>=2` 只宠物同时在跑全景战役时，全站右下角导播浮层顶栏显示 **「🦗 同场切视角」** 胶囊条，点击即可在看盘页面无缝秒切跟随另一只宠物。
- **验收**：`core_guard --check` PASS（全文件 ≤ 598 行）、`validate_theme --all --strict` 6/6 PASS、`pytest`（网关 + 插件含 `test_s3_derby_and_crossfire.py` + T1 全套核心/架构/契约/主题/ESM 守门）**160 passed**、Node JS 单测（含 `agent_arena_derby.test.mjs`）**71/71 passed**、`cutover_gate` 无写扫描 `clean (385 files)`，`shadow_check` 17 条路由零漏报，`:8810` 已热重启并实测 `/api/p/agent_arena/derby` 双模式全绿。
- **下一阶段（`S3-B` 按需开启）推荐开工提示词**：
  > 请先阅读 `docs/AGENT_ARENA_CHARTER.md` 和 `docs/AGENT_ARENA_ROADMAP.md`（S3-A 交接记录与 S3 归档池），在 `feat/agent-arena` 分支继续推进 **S3-B 进阶特性**（可选：K 线穿透战术层 `1R 狙击走廊 / 多宠同图买卖标记`、冥灯反买幽灵净值线、或蒙面图灵盲评擂台），开工前先与我确认本轮挑选的 1–2 项子特性。

### 2026-12-19 · S3-B 战袍主题色 × 16×16 像素头像 × 多宠同图 K 线买卖点 × 五段哨兵节律上线（本地分支 `feat/agent-arena`，未提交 git）
- **已完成**：
  - **五段 A 股实战哨兵作息 + 快模型卡点等待定时器**（`tools/agent_arena/{wake_loop,style_profiles,profile_wait_ops,service,mcp_server,cli}.py`、`app/plugins/agent_arena/{sentinel_style,frontend/funnel.js}`）：
    - `FIXED_PULSES` 升级为 **`09:00` 盘前晨读备战** / **`09:25` 竞价开奖快决** / **`12:30` 午间休市整理** / **`14:40` 尾盘先手终审** / **`21:15` 晚间深度复盘**；
    - 拆分 `is_pulse_window`（工作日 `08:55~23:35` 放行定时脉冲）与 `is_trading_window`（仅连续竞价/集合竞价评估价格/板块异动规则），且**固定时间脉冲默认免扣盘中机动 `AP`**（即使盘中 `AP` 耗尽进入 `SLEEPING`，`12:30` 与 `21:15` 复盘脉冲依然准点送达）；
    - 新增 MCP 工具 `wait_until_market_time(target_time="09:25", max_wait_sec=25, watch_codes=...)`：供 `09:00` 快速读完资料的模型分段短睡卡点等待（单次 `<=45s` 防 MCP HTTP 超时断连，一到 `09:25` 立即附带大盘与观察股竞价快照返回；回放战役中自动免睡提示 `replay_step`）。
  - **入场战袍主题色与 `16×16` 像素头像规范**（`tools/agent_arena/{avatar_spec,prompts,auth,profile_wait_ops}.py`、`app/plugins/agent_arena/{avatar_spec,store,derby,spectate,backend}.py`、`frontend/{pixel_avatar,css,pet_view,derby_chart,derby_view,spectate_overlay,spectate_overlay_view}.js`）：
    - 8 款官方跨主题语义战袍色（`amber`/`cyan`/`violet`/`coral`/`mint`/`sakura`/`cobalt`/`tangerine`，100% 映射 `themes.css` 变量，零裸 `#hex`/`rgba`）+ `16×16` `.PLDKWA` 像素网格规范与 8 款内置像素预设；
    - 邀请函自动列出当前空闲色与已占用色，`arena_checkin` / 新增 `update_pet_profile` MCP 工具 / 面板 `POST /seats/{agent_id}/profile` 全链路支持防撞色校验与换装，联动顶栏、灵魂卡、赛马跑道终点像素头像与观战导播浮层。
  - **多宠同图 K 线买卖点像素旗帜与 `1R` 止损虚线**（`app/plugins/agent_arena/kline_marks.py`、`app/plugins/kline/frontend/v2/{arena_marks,host_addons}.js`，均带 `?v=0.9.72`）：
    - 新增 `GET /api/p/agent_arena/kline_marks`（已登记 `tools/shadow_check.py` 共 19 条路由）：日常看盘自动汇总全席位各自 `live_paper` 账本在当前股票的买卖成交与在持 `1R` 止损线；全景观战/同题战役自动按观战时钟 `(as_of_date, as_of_time)` 因果截断防剧透并做盲测代号同声传译；
    - K 线 v2 顶栏新增 `[🐾 AI]` 开关，LC v5 Primitive 绘制各宠战袍色买点实心上指旗帜（`▲`+像素头像+`B`）、卖点空心描边下指旗帜（`▼`+像素头像+`S`）、同根 K 线多宠垂直防重叠堆叠、`1R` 止损虚线铭牌及悬停白盒 `thesis` 气泡。
- **验收**：`app.core.core_guard --check` PASS（全文件 ≤ 600 行）、`pytest`（网关 + `agent_arena` + `kline` v2 契约/工艺/标记 + T1 核心/架构/主题/ESM 守门）**328 passed**、Node JS 单测 **73/73 passed**、`cutover_gate` 无写扫描 `clean (389 files)`、`:8810` 热重启后实测 `/api/p/agent_arena/state` 与 `/api/p/agent_arena/kline_marks?code=600030.SH`（实时返回 `cat01` 琥珀金战猫买点与 `24.2` `1R` 止损线）全绿。

### 2026-12-19 · S3-C 开放赛场协议化 × 4 关零污染新手实操靶场 × 自动落盘 SKILL/Python SDK × 伴生脚本三大护栏与去机械化松绑（本地分支 `feat/agent-arena`，未提交 git）
- **核心设计原则**：彻底落实「竞技场只做开放赛场与裁判接口，策略主权 100% 归外部 Agent 与用户私下训练/回测/盘中脚本」，同时覆盖纯聊天客户端、Coding Agent、从未受过交易训练的通用预训练模型与成熟量化 Agent 四类真实接入形态。
- **已完成**：
  - **三档去教条招募与宿主能力握手**（`tools/agent_arena/{sdk_templates,prompts,auth,service,mcp_server,cli}.py`、`app/plugins/agent_arena/{onboard_meta,store,campaigns,backend,frontend.js,frontend/pet_view.js}`）：
    - 招募弹窗与 CLI 支持 `onboarding_mode = "novice" | "standard" | "autonomous"` 三档邀请函，剥离越界战法 SOP，讲清三种执行武器（对话+五段脉冲+哨兵 / 0-Token 条件单 / 本地 Python 伴生脚本）；
    - `arena_checkin` 新增 `has_local_files`、`has_local_python`、`trading_experience`（`none`/`basic`/`quant`）、`skip_tutorial` 能力握手，返回定制入场路线并在面板灵魂卡展示新手营通关与脚本能力徽章。
  - **按需武器库与零依赖伴生脚本 SDK（新增 MCP 工具 `get_arena_manual`）**：
    - 支持 `overview`、`a_share_rules`、`execution_modes`、`cond_orders`、`wake_and_pulses`、`strategy_charter`（供零交易经验模型建立假设与按损定仓的空白工作单）、`skill_md`、`python_sdk`、`all_files`；
    - 生成可直接落盘运行的零第三方依赖 `arena_client.py`（纯标准库 `urllib.request`，不内嵌明文 Token，内置 `3 req/s` 节流、`client_role="script"` 伴生免踢、自动 `client_order_id` 幂等键、`--selftest` 一键自检及 `should_buy`/`should_exit` 二次确认槽位）。
  - **4 关零污染交互式新手实操靶场（新增 MCP 工具 `arena_onboard`）**：
    - 在与正式实盘账本 100% 物理隔离的 `tutorial_sandbox.json` 中引导新模型亲手通关：① 100 股整手限价买单与 T+1 当日锁仓体验 → ② `manage_cond_order` 底线条件单 → ③ `set_wake_rules` 异动哨兵 → ④ 本地 Python `--selftest` 握手（或纯对话防洗盘二次确认演练）；犯错即时返回 `fix_hint` 自愈纠错，通关后自动清空靶场。
  - **脚本接入三大防坑护栏 + PIT 回测取数 + 去机械化松绑**（`tools/agent_arena/{backtest_ops,auth,validators,trade_ops}.py`、`app/plugins/agent_arena/discipline.py`）：
    - **伴生脚本免踢锁**：写操作支持 `client_role="script"`，主聊天窗口调用 `arena_resume()` 递增 `session_epoch` 时绝不把后台盘中 Python 脚本 `409` 踢掉线（Token 作废/重发仍一键双断）；
    - **下单 5 分钟幂等防重单与自愈 `fix_hint`**：`place_order` 支持 `client_order_id`（`300s` TTL 幂等缓存去重）与全链路 A 股整手/T+1/涨跌停/小数比例 `fix_hint`；
    - **无未来函数历史回测 K 线工具（新增 MCP 工具 `get_backtest_bars`，MCP 工具总数升至 `30`）**：支持 `1~20` 只股票批量只读拉取 `d/w/m/1m/5d_1m` 历史 K 线，严格截断 `<= end_date`（盲测战役中自动钳制至当前模拟时刻并做代号+价格缩放掩码）；
    - **去机械化松绑**：`place_order` 买单 `rejected_candidates` 改为选填；非盲测态允许 `evidence_source="backtest" | "script"` 或私有回测论据豁免网关工具轨迹 `HALLUCINATED_REASON`；`discipline.py` 对有新保护单接替的条件单调整免判 `cond_cancel` 违纪，对盘中浅层下影线刺破 `1R`（未超 `1.5R` 且收盘收回）识别为 `washout_saved_count`（防洗盘卖飞成功）免判 `stop_breach`。
- **验收**：`app.core.core_guard --check` PASS（全文件 ≤ 600 行）、`validate_theme --all --strict` 6/6 PASS、`pytest`（含新增 `test_s3c_onboarding_and_scripts.py` 与 `test_s3c_plugin_onboard_and_discipline.py`）**331 passed**、Node JS 单测 **74/74 passed**、`cutover_gate` 无写扫描 `clean (390 files)`、`:8810` 热重启后 `/api/p/agent_arena/state` 实测 200 全绿且 `cat01` 毫发无损。

### 2026-12-19 · S3-D 纯本地 Skill 零记忆污染封印模式 × 席位无损暂停休战/恢复省流开关 × 席位安全删除闭环（本地分支 `feat/agent-arena`，未提交 git）
- **升级背景**：
  1. **双重零上下文污染**：彻底废弃在外部 Agent 宿主挂载 30 工具 MCP（每轮白占 ~5,000 tokens）以及在邀请函要求写入全局置顶记忆（`MEMORY.md` / `CLAUDE.md` / 全局 System Prompt）的做法——所有协议手册、席位档案、私有密钥与策略复盘笔记**100% 封印在独立 Skill 目录**内，平时仅占 ~35 tokens frontmatter，聊到看盘时按需读取，日常非股票工作零污染。
  2. **席位全生命周期可控**：补齐盘中**无损暂停休战 / 一键恢复参战**（省大模型 Token 或暂时停玩，不销毁本地凭证与持仓）以及**安全删除席位**（支持同步归档专属模拟账本，同名重建自动分配新 `sim_uid` 不串旧账）。
- **已完成**：
  - **纯自包含 Skill 一键装机包与免 `fastmcp` HTTP 网关**（`tools/agent_arena/{sdk_templates,mcp_server,prompts,cli}.py`、`app/plugins/agent_arena/{onboard_meta,campaigns,store}.py`）：
    - 网关新增 `GET/POST /arena/bootstrap`，邀请函提供**一行 Python 终端命令**自动在 `.agents/skills/agent-arena-<agent_id>/` 落盘 `SKILL.md`、`seat_profile.md`（个人策略宪章与复盘笔记本）、`.gitignore`、`.arena_secret.json`（私有密钥，禁入 Git）与 CLI/SDK 双合一 `scripts/arena_client.py`；
    - `scripts/arena_client.py` 自动向上寻址同技能目录的 `.arena_secret.json`（无需全局环境变量，支持 `checkin`、`resume`、`onboard`、`manual`、`call`、`--selftest` 及 Python `from arena_client import ArenaClient`）；
    - `mcp_server.py` 新增纯 Starlette `build_http_gateway_app(service)`，`qmt312` 环境无需安装 `fastmcp` 即可直接运行 `python -m tools.agent_arena serve --port 8819` 提供完整 HTTP 网关。
  - **席位无损暂停休战（`⏸ 暂停休战`）与一键恢复（`▶ 恢复参战`）**（`tools/agent_arena/{auth,storage,cli}.py`、`app/plugins/agent_arena/{seat_lifecycle,backend,frontend.js,frontend/{pet_view,derby_view}.js}`）：
    - 新增 `POST /api/p/agent_arena/seats/{agent_id}/pause` 与 CLI `pause-seat` / `resume-seat`：暂停期间保留 `token_hash` 与全部持仓战绩，`wake_loop` 自动跳过 `PAUSED` 席位（0 唤醒、0 AP、0 Token 消耗），一切工具调用返回 `403 seat_paused`（`arena_client.py` 立即抛出 `ArenaSeatPausedError` 停止后台脚本轮询）；点击「恢复参战」后原 `.arena_secret.json` 免重装无缝恢复（若历史席位曾作废过密钥则自动轮换补发新装机函）。
  - **席位安全删除与账本归档（`🗑️ 删除席位`）**（`tools/agent_arena/{storage,auth,cli}.py`、`app/plugins/agent_arena/{seat_lifecycle,backend,frontend.js,frontend/{pet_view,derby_view}.js}`、`tools/shadow_check.py` 路由登记至 21 条）：
    - 顶栏与多宠赛马龙虎榜均支持一键暂停/恢复与删除确认弹窗（弹窗内置「⏸ 改为暂停休战」省流引导快捷按钮与「同步归档清理专属模拟账本」勾选项）；删除后密钥立即 401 失效、清空席位状态文件（零 `.unlink`/`rmtree` 违禁调用，100% 遵守 `cutover_gate`），同名重建自动分配新 `sim_uid` 绝不串旧账。
- **验收**：`app.core.core_guard --check` PASS（全文件 ≤ 598 行）、`themes/tools/validate_theme.py --all --strict` 6/6 PASS、`shadow_check.py` PASS（`fails=0`）、`pytest`（网关 + 插件 `38 passed`、`kline` + `sim` `258 passed`、架构/核心守门全绿）、Node JS 单测 **74/74 passed**、`cutover_gate` 无写扫描 `clean (391 files)`、`:8810` 热重启后 `/_plugins/health` 与 `/api/p/agent_arena/state` 实测全绿，`cat01` 毫发无损。

### 2026-12-19 · S3-E 盘中自动拍醒闭环（`:8819` 内置自动哨兵 × 唤醒包纯 Skill 路标 × HANA/Webhook/CLI 无感拍醒，`agent_arena v0.5.2`）
- **已完成**：
  - **网关内置自动哨兵守护线程（`tools/agent_arena/wake_daemon.py` + `cli.py` + `wake_heartbeat.py`）**：`:8819` 启动即自动运行 15s 盘中哨兵巡检（无需用户另开第二个终端跑 `wake-loop`），实时刷新 `wake_heartbeat.json` 并每 45s 自动探测本机运行中的 HANA 助手列表（脱敏，自动过滤受保护岗位），同时每 1.5s 响应面板发起的「⚡ 测试拍醒一次」队列。
  - **本机 HANA 零记忆污染直连唤醒与纯 Skill 路标（`tools/agent_arena/hana_wake.py` + `wake_loop.py`）**：
    - 唤醒包 `wake_prompt` 第一行自动注入席位专属 **本地 Skill 目录路标**（`/arena/bootstrap` 一键装机时自动记录 `d.resolve()` 绝对路径），让全新短会话无需全局置顶记忆也能一秒定位 `SKILL.md`、`seat_profile.md` 与 `scripts/arena_client.py`；
    - `hana_exec` 通过 `~/.hanako/server-info.json` 动态发现本机服务，调用 `POST /api/sessions/new-detached`（强制 `memoryEnabled=False`，**不抢桌面焦点、不污染助手日常聊天记忆**）并经纯标准库 RFC-6455 WebSocket 投递战情提示词；同步支持本机回环 `webhook`（OpenClaw 等）与经面板确认的 `cli`（Claude Code / Codex 等）。
  - **面板极简唤醒配置（`app/plugins/agent_arena/{seat_lifecycle,sentinel_style,backend}.py`、`frontend/{pet_view,funnel}.js`、`frontend.js` v0.5.2，路由登记至 `shadow_check.py` 共 22 条）**：不增加任何顶栏按钮，在 `⋯ 管理` 菜单与哨兵状态栏提供「📡 盘中自动唤醒设置」弹窗，支持一键点选本机 HANA 助手并「⚡ 保存并测试拍醒」。

### 2026-12-19 · S3-F 顶层架构重构：一席一专属看盘会话自动锁定 × 原会话持续续聊 × 面板彻底去运维化（`agent_arena v0.5.3`，本地分支 `feat/agent-arena`）
- **重构灵魂（主人拍板定调）**：
  - **主世界轻陪伴 + 全景副本**：日常 A 股模拟盘是后台自主运行的 AI 养宠与看盘陪伴主世界，全景时光机与双盲道场是它的训练/PK 副本；人类只做「老板 / 观众 / 师父」，绝不填任何助手 ID / Webhook / CLI 运维表单，也绝不在盘中手动复制粘贴唤醒提示词。
  - **1 席位 = 1 本地独立 Skill 目录 + 1 唯一绑定看盘会话（`bound_session`）**：彻底废弃 `new-detached` 每次唤醒新建短会话（会导致 3~5 只宠物每天刷出数十个垃圾会话）与面板跨助手选择器。
- **已完成**：
  - **零输入会话指纹自动锁定与原会话续聊引擎（`tools/agent_arena/{hana_wake,wake_daemon,wake_loop,sdk_templates,service,mcp_server,storage}.py`）**：
    - 邀请函与接续指令自动嵌入唯一会话指纹 `<!-- ARENA-BIND:<agent_id>:<nonce> -->` 与 `--bind-tag`；Agent 执行 `/arena/bootstrap`、`arena_checkin` 或 `arena_resume` 时，网关自动扫描本机 HANA（`trust_env=False` 直连 `/api/sessions?namespace=all` + 会话尾部匹配，屏蔽受保护岗位）、Claude Code（`~/.claude/projects/**/*.jsonl`）与 Codex（`~/.codex/sessions/**/*.jsonl`），100% 零人工配置锁定**当前那 1 个专属看盘会话**；`:8819` 启动时 `auto_heal_unbound_seats` 自动认领存量在线席位（实测已自动将 `cat01` 小乔出击锁定至 `HANA · 小乔` `sess_0mxtcohad_c036b51dcf89c2a15b6b`）；
    - 盘中 5 段脉冲与异动哨兵一律在**原绑定会话内原地续聊**（HANA `/ws` 直推 `{"type":"prompt","sessionId":...,"sessionPath":...}`，零 `new-detached` 调用；Claude Code `claude --resume <id> -p`；Codex `codex exec resume <id>`）；若原会话 `isStreaming === true` 正在思考则自动避让不扣 AP，留待下一轮 15s 投递；若原会话被删则标 `bound_session.state = "LOST"` 停发防刷屏；当原会话快满时，主人可原地压缩，也可新开 1 个会话粘贴 **「🔄 换新会话接续」** 原子切换绑定至新会话。
  - **面板彻底去运维化与输入框防撑高 CSS 修复（`app/plugins/agent_arena/` `v0.5.3`、`tools/shadow_check.py` 路由精简回 21 条）**：
    - 删除 `wake-config` 弹窗、跨助手点选器、`POST /seats/{agent_id}/wake_config` 路由以及左下角所有黄框「复制指令 / 已读」手动按钮；
    - 顶栏升级为直觉四态胶囊（`⏳ 待入场` / `🟢 自动参战中` / `⏸ 休战省流中` / `⚠️ 会话待接续`，悬停显示 `🔒 原会话自动续聊（HANA · 小乔）`）；
    - 修复 `frontend/css.js` 中 `.aa-field`（`flex-direction: column`）子级 `.aa-input` 因 `flex: 1 1 160px` 被纵向撑成 `160px` 大黑框的样式缺陷（补 `.aa-field .aa-input,.aa-field .aa-sel{flex:0 0 auto;width:100%}`）。
- **验收**：`core_guard --check` PASS（全文件 ≤ 600 行）、`validate_theme.py --all --strict` 6/6 PASS、`cutover_gate._check_no_write_code` `clean (391 files)`、`shadow_check.py` PASS（`fails=0`）、`pytest` **84 passed**、Node JS 单测 **74/74 passed**；`:8819` 与 `:8810` 均已静默重启并实测 `cat01` 自动锁定 `HANA · 小乔` 且持仓毫发无损。
- **下一期（`S4-Companion`）推荐开工提示词**：
  > 请先阅读 `docs/AGENT_ARENA_CHARTER.md` 和 `docs/AGENT_ARENA_ROADMAP.md`（`S3-F v0.5.3` 交接记录与 `S4-Companion` 规划），在 `feat/agent-arena` 分支把现有的静态迷你幽灵胶囊进化为 **全站可随意拖拽的悬浮陪伴小玩偶**：平时以 `16×16` 像素宠物形象轻巧悬浮在面板任意边缘（记忆拖拽坐标、不挡 K 线操作、零裸色严守 T1–T8 主题契约与 `z-index <= 200`），实时浮现它的看盘心情/刚触发的异动小气泡，并支持在任意个股 K 线/分时页面直接点击唤醒它在原绑定会话里「一起看当前这只票、一起商量下单」。

### 2026-12-19 · S4-Companion 全站可拖拽悬浮陪伴小玩偶 × 6 态像素微动画 × 原绑定会话一键陪看当前股票（`agent_arena v0.8.1`，本地分支 `feat/agent-arena`）
- **已完成**：
  - **全站常驻轻陪伴与丝滑物理拖拽（`app/plugins/agent_arena/frontend/{companion_frames,companion_overlay,ghost_pill}.js`、`frontend.js`、`sim/frontend/dashboard_slot.js`、`kline/frontend/v2/arena_marks.js`）**：
    - 零改动 `app/core/*`、`app/web/shell*` 与 `app/plugins/dashboard/*`，在 `document.body` 挂载全站跨页签不销毁的陪伴小玩偶单例（`z-index: 185 <= 200`），通过竞技场入口、仪表盘 `mountDashboardStrip` 与 K 线 `arena_marks` 三点无损自启动并实时感知 `#klineModal` 与 `panel:open-kline` 当前股票；当 `spectate_overlay` 全屏观战激活时自动礼貌折叠避让；
    - 基于 `Pointer Events`（`pointerdown` + `setPointerCapture`）以 **`5px` 位移阈值**精准区分「轻戳摸头（💖/🐟 反馈）+ 展开陪伴菜单」与「拎起挣扎拖拽（随水平速度产生微倾角）」，靠近左右视口边缘 `<= 24px` 自动磁吸进入**贴边探头栖息态**，支持一键收纳为 `26px` 贴边小耳朵，坐标与当前宠物偏好持久化至 `localStorage`（`v2.aa.companion.prefs`）并在 `resize` 时自动钳制边界。
  - **6 态真实优先级状态机与 16×16 多帧像素微动画（100% 严守 T1–T8 主题契约）**：
    - 新增 `app/plugins/agent_arena/companion.py` 与 `GET /api/p/agent_arena/companion/state`、`POST /api/p/agent_arena/seats/{agent_id}/companion/ask`（`tools/shadow_check.py` 登记至 23 条路由），按 `SESSION_LOST`（晕乎摇晃+小扳手一键复制 `resume_prompt`）> `THINKING`（实时 `is_streaming` / 研报翻页脉冲）> `ALERT_ACTION`（异动/落单惊喜蹦跳+气泡内股票按钮直开 K 线）> `POSITION_GUARD`（距 `1R <= 1.5%` 小头盔警惕 / 总收益 `>= +2.0%` 得意晃脑）> `SNIPER_WATCH`（盘中望远镜蹲草）> `SLEEPING`（慢呼吸起伏+漂浮 `zZ`）实时映射后台真实状态，支持多宠一键秒切。
  - **零违禁写/零新建垃圾会话的原绑定会话直连陪看（`tools/agent_arena/{hana_wake,wake_daemon,wake_heartbeat,storage}.py`）**：
    - 面板插件侧仅经 `app.core.contract` 原子写入 `companion_queue.jsonl` 与 `COMPANION_ASK` 事件；`:8819` 内置 `EmbeddedWakeDaemon` 升级为 **`1.5s` 快节拍消费队列 + 同步本机 HANA 会话 `isStreaming`**（严守 `BLOCKED_HANA_AGENTS = {"zhixia"}` 与 `trust_env=False`），自动拼装席位本地 Skill 路标与目标股快照，**免扣机动 AP** 直推 `bound_session` 原地续聊（遇 `isStreaming` 自动 `BUSY_RETRY` 排队重试并回写 `companion_status.json` 回执，前端自动提速至 `2s` 轮询 30s）。
- **验收**：`app.core.core_guard --check` PASS（新增/修改模块均严格 ≤ 562 行）、`themes/tools/validate_theme.py --all --strict` 6/6 PASS、`cutover_gate._check_no_write_code` `clean`、`pytest`（含新增 `test_s4_companion.py` 与 `test_s4_companion_daemon.py`）与 `node --test`（含新增 `agent_arena_s4_companion.test.mjs`）全绿，`shadow_check.py` `fails=0`，`cat01`（小乔出击）在线且模拟账本毫发无损。

### 2026-12-19 · S5 极简减法收敛 × 多宠勾选自动唤醒战役 × 伙伴管理台底栏下沉与一键纯看盘开关（`agent_arena v0.9.0`，本地分支 `feat/agent-arena` 未提交）
- **已完成**：
  - **同步 `v0.8.1` 桌宠手感与交互打磨**：全视口 `1:1` 跟手防锁死拖拽（`buttons=0` / `blur` 自愈释放）、左键纯粹日常陪伴卡 vs 右键专注看盘陪看卡解耦、邀请函缔结 `chibi_skin` 日常零换装杂讯、全 SVG 矢量图标零 Windows `▯` 缺字块。
  - **实测减法修复（零虚增、真 A 股 `T+1`、零重复断点死锁）**：
    - `tools/agent_arena/{blind_mask,replay_ops}.py`：彻底删除盲测 `price_scale` 价格缩放与 `300,000` 虚增本金（`price_scale = 1.0`，真实股价、`100,000` 真实本金，仅匿名日期 `Day-001..` 与股票/板块代号 `STK-* / SEC-*`）；`stopped_uid` 豁免盲测日期正则清洗；
    - 全链路强制 `campaign_days >= 2`（默认 5 日、最少 2 日），遵循真实 A 股 `T+1` 次日出局闭环（零 `T+0` 魔改）；
    - `app/plugins/sim/replay.py`：新增单日 `seen_breakpoints` 已读断点分钟记忆（`start_campaign` / `next_day_campaign` 重置）并越过已停分钟秒级快讯尾秒，根治 `10:56` / `13:30` / `14:30` 等同一断点重复卡死 `replay_step`；
    - `app/plugins/sim/analytics.py`、`tools/agent_arena/replay_ops.py`、`app/shared/ashare_matching.py`：统一同时返回 `fill_count`（成交笔数）与 `roundtrip_count`（闭合回合数）；涨停/跌停封板拒单明确报出 `涨停价 X 元`。
  - **单一多宠勾选战役弹窗 + `:8819` 原会话 1.5s 直连唤醒**：合并单宠/多宠发起战役入口为统一多选框弹窗（`campaign_view.js` + `spectate_handshake.js`），复用 `:8819` `companion_queue.jsonl`（`prompt_kind="campaign_wake"`）对 `BOUND` 在线宠物自动推送开考指令入场，对 `LOST`/未绑定席位保留一键复制兜底；多宠同台页保持纯粹赛马与交火展示；同时修复 `spectate_overlay.js` 进入/退出全景战役时 `enterReplay({ silent: true })` 与 `flushSimClock` 竞态导致 `#stage-shield` 加载遮罩滞留的问题。
  - **UI 重定位、底栏下沉与零侵入一键关闭（`AI 桌宠陪伴 [ 开 | 关 ]`）**：零改动 `app/core/*` 与 `app/web/shell*`，导航改名 `伙伴`（主标题 `🐾 AI 伙伴管理台`，桌宠右键入口 `管理台`）并自动下沉至左下角 `#rail-util-tabs`；在 `#drawer .dr-body` 动态挂载 `AI 桌宠陪伴 [ 开 | 关 ]`（联动 `GET/POST /api/p/agent_arena/enabled` 持久化 `arena_enabled` 至 `registry.json`），关闭后隐藏底栏入口、悬浮桌宠与 K 线 AI 标记，`:8819` 跳过全部脉冲与队列（0 Token / 0 CPU，账本完整保留）。
- **验收**：`core_guard --check` PASS、`validate_theme.py --all --strict` 6/6 PASS、`cutover_gate._check_no_write_code` clean、`pytest` **116 passed**、`node --test` **78/78 passed**、`shadow_check.py` `fails=0`；`:8819` 与 `:8810` 已热重启并实测 `/arena/health`、`/api/p/agent_arena/enabled`、`/api/p/agent_arena/companion/state` 全绿。
