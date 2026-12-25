# Task B 回执：战报回放同场多宠秒切与横向对比（2026-12-26）

- **目标代码库**：`C:\Users\65442\Desktop\OH-WorkSpace\projects\panel-v2`
- **提交信息**：`feat(panel-v2): add sibling seat switcher and side-by-side comparison in campaign replay`（仅本地提交，未 `git push`、未打 tag）
- **严守边界**：零触碰 `app/plugins/agent_arena/frontend.js`（维持 599 行 0 diff）、`spectate_*`、`app/core/**`、`app/plugins/sim/**`、`tools/**`、`*_baseline.json` 与任何历史战役账本/事件日志。

---

## 1. 契约落地对照（B-1 ～ B-3）

### B-1｜后端战报详情附带同场参战伙伴列表（`siblings`）
- **`app/plugins/agent_arena/campaign_detail.py`（`build_campaign_detail`）**：
  1. **同场次伙伴自动识别**：扫描全席位 `replay_campaigns.json`（兼容 `replay_uids` / `active_replay_uid`）：
     - 优先精确匹配相同非空 `cohort_id`（单人局 `solo_*` 仅匹配自身，不误吸其他同预设历史局）；
     - 若当前战役无 `cohort_id`（历史旧局或自定义同开局），回退匹配无 `cohort_id` 且同 `start_date`（含 `blind_spec.start_date`、`day_reports[0]` 与 `state.json` 兜底）+ 同 `campaign_days` + 同 `blind_mode`（含 `state.meta.blind_mode` 兜底）的伙伴记录；同席位存在多条同起点记录时，按 `started_at` 时间戳距离当前战役最近的一条择优命中。
  2. **100% 向后兼容 `siblings` 载荷与 `O(N)` 查询优化**：保留原有顶层字段不变，新增 `siblings` 数组（稳定按席位槽序排列，切换伙伴时胶囊条不乱跳），每项完整包含 21 项契约字段：`agent_id`、`agent_name`、`chibi_skin`、`theme_color`、`theme_color_var`、`avatar`、`replay_uid`、`is_current`、`status`、`status_label`、`return_pct`、`final_equity`、`initial_cash`、`max_drawdown_pct`、`win_rate_pct`、`profit_factor`、`discipline_1r_rate_pct`、`trade_count`、`pass_count`、`violation_count` 及轻量日/节点级 `equity_curve`（含无采样点早期记录起止锚点兜底且 `sh_ret_pct/alla_ret_pct` 置 `None` 不污染基准线，超长序列保峰谷降采样）。路由支持 `include_siblings: int = 1`（默认开启；前端锁定同场队列后的热切与对比预取走 `?include_siblings=0`，且单次请求仅加载 1 次上证/全A基准复用于全席位，将整场多宠加载开销从 `O(N²)` 降至 `O(N)`）。
  3. **扫描加速与盲测代码归一化**：`read_campaign_events` 增加 `replay_uid` 字节级预筛（保持 `EVENTS_SCAN_MAX_BYTES` / `EVENTS_SCAN_MAX_LINES` 截断口径完全一致）；盲测局时间线额外对齐 `alias_to_code` 真实 `ts_code` 以保障跨宠同票聚合零串号。

### B-2｜战报顶栏「同场参战伙伴胶囊条」原地热切
- **`frontend/campaign_detail_view.js` + `frontend/campaign_replay_player.js` + `frontend/css.js`**：
  1. 当 `siblings.length >= 2` 时，战报顶栏右侧自动升级为可点击伙伴胶囊条（`.aa-sib-pill`，含宠物像素/扩展小头像、昵称、A 股红涨绿跌收益率与当前选中高亮态）；单宠独闯局保持原 `参战伙伴：xxx` 静态展示。
  2. 通过既有 `handleReplayAction(card, act, actBtn)` 扩展 `rep-switch-sibling` 等动作（零改动 `frontend.js`），内置客户端内存缓存 `detailCache` + 并发请求去重 `inflightMap` + 无条件递增 `reqSeq` 竞态保护 + 首开按 `agent_id` 队列锁定：首次热切原地无缝替换不塌陷，慢请求晚到仅写缓存不串台，二次来回切换 **0 网络请求、0 延迟**。
  3. 切换前若选中的 `selectedCode` 在目标宠物本场成交记录中同样存在，自动保留该股票代码，直接对比两只伙伴在同一只票上的日 K 买卖点与 1R 止损位。

### B-3｜「⚔️ 同场横向对比」模式
- **新建 `frontend/campaign_compare_view.js` + 扩展 `frontend/campaign_replay_chart.js`**：
  1. 顶栏伙伴胶囊旁提供 `👤 单宠细看` / `⚔️ 横向对比` 分段切换开关；切入横向对比即刻基于 `siblings` 零等待渲染净值赛马图与核心指标表，并后台并行补齐未缓存伙伴的 `detail` 混排时间线（若个别请求网络失败，显式展示 `⚠️ 已装载 k/N 宠明细` 与 `↻ 重试补齐` 按钮）。
  2. **同轴净值赛马叠加图**（`drawCampaignCompareEquityChart`）：将多宠异构盘中/日级采样点对齐至统一排序时间轴（完赛席位前向保持终局权益，进行中席位停于最新到达时刻），统一分配防撞色 `resolved_theme_color` 同步驱动图例/对比表/交锋流/Canvas 曲线 + 末端像素头像标签（`pad.right=116` + 正反向 14px 纵向防重叠夹逼）+ 上证/全A双基准线，支持鼠标悬停/点击准星多宠排名读数，并随 `panel:theme-change` 自动重绘。
  3. **核心指标横向对比表**：按收益率降序排定名次奖牌（🥇/🥈/🥉），并列展示最终收益/权益、最大回撤、平仓胜率、盈亏比 (PF)、1R 守纪率、成交/观望/违纪次数，点击任意行或按钮一键切入单宠回放。
  4. **联合决策与成交交锋流**：将同场各宠成交、止损、淘汰/观望与关键想法按 `(trade_date, sim_time)` 升序混排，附宠物头像与战袍色名字徽章及 `⚔️ 同票` 标记；支持按分类（全部 / 仅看买卖 / 仅看止损 / 仅看想法 / 淘汰观望）与按标的（含 `🤝 多宠同票` 一键交集与原生 `<select data-aa-rep-code-filter>`）过滤；点击任意记录立即切回该宠单视角、自动解除互斥过滤并滚动定位至对应 `timeline_idx`。

---

## 2. 改动/新建文件与行数红线核查（全部 ≤ 600 行，主题守门 0 违规）

| 文件路径 | 操作 | 行数 | 备注 |
|---|---|---:|---|
| `app/plugins/agent_arena/campaign_detail.py` | 修改 | 586 | 同场 `siblings` 发现（`cohort_id` 优先 + 同起点最近 `started_at` 回退）、`include_siblings` 开关与轻量净值曲线 |
| `app/plugins/agent_arena/frontend/campaign_detail_view.js` | 修改 | 389 | 顶栏同场伙伴胶囊条 + 单宠/横向对比开关接入 |
| `app/plugins/agent_arena/frontend/campaign_compare_view.js` | 新建 | 387 | 同轴净值对齐与防撞色模型、核心指标横向对比表、联合决策交锋流与失败重试 |
| `app/plugins/agent_arena/frontend/campaign_replay_player.js` | 修改 | 513 | 客户端 `detailCache`/`inflightMap`/`reqSeq` 零延迟防竞态热切、`selectedCode` 保留、跨宠跳点联动 |
| `app/plugins/agent_arena/frontend/campaign_replay_chart.js` | 修改 | 596 | 多宠同轴净值赛马 Canvas 绘制、双向防重叠末端头像与多宠悬停读数 |
| `app/plugins/agent_arena/frontend/css.js` | 修改 | 382 | `.aa-sib-pill` / `.aa-mode-seg` 全语义 Token 样式（零裸色、零硬编码时长） |
| `app/plugins/agent_arena/tests/test_invite_and_campaign_replay.py` | 修改 | 464 | 新增 `cohort_id` 精确匹配、回退隔离、`include_siblings=0`、无采样点基准不污染、`ORDER_PASS` 兜底单测 |
| `app/plugins/agent_arena/tests/test_invite_and_replay_ui.test.mjs` | 修改 | 429 | 新增胶囊热切缓存、慢请求防串台、席位锁定、同色去重、预取失败重试、同轴绘图与跳点单测 |
| `docs/arena_fix_report_20261226_taskB_campaign_compare.md` | 新建 | — | 本回执文档 |

---

## 3. 测试、盲审与真实账本核验

- **后端插件与全局门禁单测**：
  - `pytest app/plugins/agent_arena/tests app/tests/test_arch_guard.py app/tests/test_theme_guard.py app/tests/test_fe_motion_shield.py -q` → **96 passed**；
  - `pytest app/tests/test_fe_esm_syntax.py -q` → **4 passed**；
  - `python themes/tools/validate_theme.py --all --strict` → **6/6 PASS**（零裸 `#hex`/`rgba()`、`z-index <= 200`、零未声明变量）。
- **前端 Node 单测**：`node --test app/plugins/agent_arena/tests/test_invite_and_replay_ui.test.mjs app/tests/js/*.test.mjs` → **134 pass, 0 fail**。
- **独立对抗盲审（HANA 嗅嗅 `sess_0my3b0rq5_b7855c569d7d7887a3bb`）**：首轮提出 11 项加固建议（H1 缓存快路径竞态、H2 非对称回退席位锁定、H3 `include_siblings=0` 与单次基准加载降为 `O(N)`、M1 回退排除带 `cohort_id` 干扰项、M2 伙伴预取失败重试按钮、M3 合成锚点 `None` 基准、M4 `blind_mode`/`ORDER_PASS` 口径统一及 L1~L4），全部落盘并补齐确定性回归单测后二轮复核结论 **PASS**。
- **真实战役账本只读实测**：对 `xiaoqiao` / `zhixia` / `xiatian` 真实历史战役实测（如 `tm_20261221_1d29c6c4` 双宠局、`tm_20261222_b6d43bdb` 与 `tm_20261223_5012bc99` 三宠同场局），双向均对称识别全部同场伙伴并生成轻量同轴净值曲线。
