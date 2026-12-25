# 作战面板宠物模拟盘（全景战役 `replay_*` & 双盲道场 `dojo_*`）提速与省 Token 优化交付报告

- **交付日期**：2026-12-26
- **覆盖范围**：`tools/agent_arena/`（`:8819` 竞技场网关、渐进式技能包、CLI SDK）+ `app/plugins/agent_arena/campaigns.py`（战役唤醒提示词）
- **独立盲审**：HANA `嗅嗅`（`agent-mrpwrdpx`，会话 `sess_0my3fvglt_abc4fe7a99a19ba38156`，首轮检出 1 P0 / 1 P1 / 3 P2 全部闭环，二轮复核 **PASS**）

## 1. 优化前痛点诊断（生产真实遥测）

实盘脉冲已具备 `wake_context_pack.py` 首屏内联底座，但模拟盘此前仅复用了静态说明书分章与单工具 `compact=True`，存在三大瓶颈：

1. **每步 3~8 次串行工具往返拖慢响应**：
   - `xiaoqiao`：`tm_20261223_5012bc99`（10 日战役）共 **632** 次调用（`replay_step: 199`、`get_market_overview: 202`、`get_stock_brief: 185`）；`tm_20261222_b6d43bdb`（5 日战役）共 **465** 次调用（`get_stock_brief: 266`、`replay_step: 94`、`get_market_overview: 69`）。
   - `zhixia`：`tm_20261223_4a1e4330` 共 **363** 次调用；`tm_20261222_271e7e96` 共 **290** 次调用。
   - `xiatian`：`tm_20261223_e2c7c816` 共 **309** 次调用；`tm_20261225_e4a2c9e9` 单步 `09:45` 连调 8 次 `get_stock_brief`。
2. **回执载荷每步重复夹带全量历史冗余字段**：
   - `replay_*` 原始 `session` 随步进累积 `breakpoints`、重复 `account/preload/locked_plugins` 及别名键，第 60 步单次约 **2,857 tokens/步**（百步累计 ~28.5 万 tokens），且 `replay_reveal` 双重回传 `reveal` 与 `session.reveal_data`。
   - `dojo_*` 单票每步重传 240 根日线字典 + 60 根分时字典（约 **15,541 tokens/步**），主线多票重传 6×25 `mini_bars`（约 **4,701 tokens/步**）。
3. **考场 Skill 规约过于单薄且 CLI 缺少单回合合并调用**：
   - 原 `references/exam-replay.md` 仅 10 行基础纪律，未引导一步巡检或禁止同会话重复重读 `.md`；`arena_client.py` 每次仅支持单工具 `call`，同刻「建仓 + 预挂 `QUEUED_T1` 止损条件单」或多股补查需多次启动子进程与 LLM 轮次。

## 2. 核心架构落地

### 2.1 网关载荷瘦身与步进内联 `pulse`（`tools/agent_arena/sim_context_pack.py` 等）
- **`replay_start` / `replay_step` / `replay_jump_anomaly` / `replay_next_day` 默认内联 `pulse`**：
  - `pulse.market`：AMV 体制、趋势基准仓位参考、情绪分/阶段、恐慌状态、涨跌及涨跌停广度、昨日涨停与连板高度；
  - `pulse.top_sectors`：主线 Top 3 板块（级别、涨幅、分歧标记与前排领涨龙头）；
  - `pulse.focus_quotes`：自动聚合显式 `focus_codes`（支持明牌代码与盲测 `STK-*` 代号，上限 6 只）+ 异动/预警命中股 + 当前持仓 + 自选股，单次直出最新价、涨跌幅、买卖一档价量、量比、近 5 个**已收盘**交易日 `support_5d` / `resistance_5d` / `ma5`（开盘首步及显式 `focus_codes` 额外附带 `prev_5d_bars`）。
  - **严格 PIT 防前视**：`_hm5` 兼容单/双数字小时（如 `"9:45:00"` -> `"09:45"`），盘中 `< 15:00` 严格剔除当日及未来未收盘日线；主人暂停观战（`paused_by_viewer=True`）时自动跳过 `pulse` 拉取。
  - **盲测/半盲零泄密与 1 步直连下单**：`pulse` 统一走 `_maybe_mask_and_save` 掩码并持久化新增代号映射（剔除盲测无代码龙头防漏真名，`semi_blind` 支持 `code_bp_locked` 正规锚点锁定与全字段归一化）；同时向 `ToolTraceRecorder` 写入原地合并的单槽 `replay_inline_pulse` 轨迹（百步仅占 1/80 槽位，绝不冲刷早期 F10/快讯证据），使基于 `pulse` 量价信号的买单无需多跑一次 `get_stock_brief` 即可合法成交，而伪造未查 F10/快讯/筹码仍精准触发 `HALLUCINATED_REASON`（排除 `PS:` 附言误伤并支持按淘汰候选股独立归属核验）。
- **`replay_*` 会话与破壁瘦身（默认 `compact=True`，`compact=False` 无损回退）**：
  - `compact_replay_session` 剥离历史 `breakpoints`、`account`、`preload`、`locked_plugins` 与别名键，单步 `session` 体积立降 **> 80%**；
  - `compact_replay_reveal` 在 `compact=True` 下消除双重 `session.reveal_data`，裁剪超长复盘正文并标注 `*_total` / `*_truncated`。
- **`dojo_*` 分级增量瘦身（默认 `compact=True`）**：
  - 单票首局返回最近 35 日紧凑 `bars_csv` + 30 根分时 CSV，后续 `dojo_step` / `dojo_order` / `dojo_reveal` 仅传最近 5 日 `bars_tail_csv` 与最新尾部，单步载荷立降 **> 90%**；
  - 主线多票（`mainline_seat`）首局保留升序 `mini_bars`，后续步进置 `mini_bars_omitted=True` 并保留 `latest_bar`，单步载荷立降 **> 75%**。

### 2.2 考场技能规约升级与 CLI `batch` 合并快车道
- **`references/exam-replay.md`、`manual_topics.py`（新增 `exam_and_dojo` 章节）、`prompts.py` 与 `campaigns.py`**：
  - 确立「`replay_step(..., focus_codes=[...], thought=...)` 一步推进 + 盯盘」快车道 SOP，严禁每步机械连调三大侦查工具、严禁同会话反复重读本地 `.md`、严禁推演中途在聊天框刷屏（保留 `≤45` 字 `thought` 观战气泡）。
- **`sdk_templates.py`（`ArenaClient.batch_call` & `arena_client.py batch`）**：
  - 支持单次命令合并执行 `1~12` 条工具调用（兼容嵌套 `{"tool":"...","args":{...}}` 与扁平写法，支持 `--args-file`），适合「`place_order` 建仓 + `manage_cond_order` 预挂 `QUEUED_T1` 止损」或同刻多票深挖；
  - 硬性禁止单次 `batch` 包含 `> 1` 个时钟推进工具（`multiple_clock_steps_forbidden`）；
  - 中途遇 HTTP 4xx、`ok=False` 拒单或 `403 seat_paused` 时，一律向 **stdout** 完整输出已完成步骤回执 `results` 与 `stopped_at` 并返回非零退出码（1 或 3），彻底杜绝盲目重试导致重复下单。

## 3. 验证与门禁结果

- 新增专项测试 `tools/agent_arena/tests/test_sim_perf_pack_20261226.py`（覆盖载荷压缩率、PIT 防前视、单数字小时回归、盲测/半盲零泄密、证据指纹单槽合并与候选股分标核验、CLI `batch` 正常/限步/半途报错/暂停回执、技能与唤醒提示词契约）。
- 全套回归：`tools/agent_arena/tests` + `app/plugins/agent_arena/tests` **176 passed, 1 skipped**；`sim` + `core_freeze` + `arch_guard` + `contract` + `historical_bugs_pbt` 全绿；前端 Node JS **128/128 passed**；所有改动/新增 `.py` 文件严格 **≤ 593 行**（上限 600 行），`SKILL.md` **26 行**（上限 55 行）。
