# 全景模拟解锁「事件」页与随时间弹窗快讯规划方案

> **文档状态**：规划定稿（仅架构与落地设计，不含业务代码改动）  
> **适用范围**：`panel-v2` 全景模拟（时光机回放态 `mode="replay"`）  
> **涉及模块**：`app/plugins/news/`、`app/plugins/event/`、`app/plugins/sim/`、`app/web/shell_sim.js`、`app/web/shell.css`

---

## 1. 背景与目标

当前全景模拟（`app/plugins/sim/replay.py`）将 `event` 列在 `DEFAULT_LOCKED_PLUGINS` 中（连同 `concept` / `valuation` / `ops` / `daxiao`）。但在真实盘中推演里，突发政策、地缘事件、公司公告与盘面催化往往是行情拐点的直接诱因——缺少随回放时间轴自然涌现的快讯流，会显著削弱「全景沉浸感」。

本方案目标分为两层：
1. **安全解锁「事件」页（Tab 1「今日快讯」）**：在回放态移除 `event` 侧栏整页锁，按回放时钟实时呈现历史当日截至当前分钟的快讯流，并隔离实盘关注池、采集告警与远程抓取动作；同时对 Tab 2「事件时间轴」（事后台账）做好防剧透护栏。
2. **随时间轴实时屏幕弹窗**：在步进推进（`+1m` / `+5m` / 自动播放 / 跳转时段）过程中，将新到达的高价值快讯在屏幕右上角以非侵入浮层实时弹出，支持点击标的直达 K 线、点击标题看全文、防刷屏聚合与 S 级可选自动暂停。

---

## 2. 核心设计铁律：单一数据源防口径分叉（SSOT）

现有 `news` 插件已建成完整且经过契约测试的清洗与分级体系：
- **清洗与 4 级语义去重 + 5 护栏**：`app/plugins/news/cleaning.py`（`clean_title_show`、`cluster_rows`、`merge_cluster`、`pick_representative`）。
- **g2.0 统一分级引擎**：`app/plugins/news/grading.py` + `app/plugins/news/rules/grading_rules_v2.json`（输出 `grade ∈ {S, A, B, C}`、`grade_label`、`grade_why`、`category`、`is_noise`、`major`、`major_why`、`major_subject`、`importance`）。

> [!IMPORTANT]
> **防口径分叉硬约束**：
> 1. **严禁**在 `sim` 或 `event` 插件中复制、简化或另写任何新闻分级、关键词打标或语义去重逻辑（包括替代 `replay.py:1431-1458` 现有的裸查 `news_raw` 逻辑）。
> 2. 所有回放态快讯列表、计数与弹窗候选，**必须**统一经由 `news` 插件暴露的只读服务/Core Hook 产出，确保「事件页看到的等级与合并簇」和「屏幕上弹出的快讯」100% 同源一致。
> 3. **禁止跨插件直接 `import app.plugins.news.*`**（遵守插件边界与 `test_arch_guard.py`）：由 `news` 在 `register(ctx)` 中注册只读 Core Hook（如 `news.replay_delta`），`sim` 通过 `ctx.call_hook(...)` 调用；当 `news` 插件被禁用或卸载时，`sim` 自动静默降级为无快讯弹窗、零报错。

---

## 3. 因果截断与防剧透设计

### 3.1 `news.db` 时间帷幕与“先截断再聚簇”原则

`app/core/sim_clock.py::apply_sqlite_time_veil` 已为 `news.db` 挂载 SQLite `TEMP VIEW` 时间帷幕：
- `news_raw`：`WHERE source_ts <= sim_epoch`（`sim_epoch` 为回放 `as_of_date + as_of_time` 在 `Asia/Shanghai` 的 Unix 秒）
- `news_group`：`WHERE first_source_ts <= sim_epoch`

但存在一个容易忽略的**未来函数陷阱**：若先对全天快讯做 `cluster_rows()` + `grade_row()` 再按 `source_ts <= sim_epoch` 过滤，**下午的跨源转载会提前抬高上午该事件簇的 `group_sources >= 2`**，从而在 `grading.py::compute_major` 中提前触发 `event_multi`（将原本仅单源的 A/B 级在上午误升为 S 级）。

**因果铁律**：
1. 每次评估或查询必须严格在 **`source_ts <= sim_epoch`** 的截断集合上执行 `cluster_rows` 与 `grade_row`。
2. 性能优化：单日快讯量通常仅数百至千余条，可在 `news` 插件内按 `(session_id, date8, sim_epoch)` 做轻量短缓存，或按 1 分钟/增量窗口复用已提取的原始行特征（`_extract_features` 为单条纯函数，零未来依赖），保证单步增量评估耗时 `< 10ms`。

### 3.2 增量弹窗窗口 `(prev_epoch, curr_epoch]` 与同簇去重

当回放时钟从 `prev_epoch` 推进到 `curr_epoch`（`curr_epoch > prev_epoch`）：
1. 仅在 `source_ts <= curr_epoch` 的截断数据集上完成聚簇与 `g2.0` 分级，得到当前时刻的簇集合 `C(curr_epoch)`。
2. 筛选满足 **“窗口内有新到条目”** 的簇：簇内存在成员 `m` 满足 `prev_epoch < m.source_ts <= curr_epoch`。
3. **会话级防重复弹窗表**（内存态，随 `session_id + date8` 隔离，切日或退出清空）：
   - 记录 `emitted_clusters: dict[cluster_key, emitted_grade]`，其中 `cluster_key` 取该簇首发代表条 `rep.uid`（因 `pick_representative` 按 `MIN(source_ts)` 选首发，后续新转载并入该簇时 `rep.uid` 保持不变）。
   - 若 `cluster_key` 从未弹过 → 进入触发判定。
   - 若 `cluster_key` 已弹过，仅当**等级发生实质跃升**（如由 `A/B` 因多源确认跃升为 `S`，记 `upgraded: true`）才允许补弹一次“多源升级确认”，否则静默更新事件页计数、不再重复弹窗。
4. **首帧防历史洪峰**：刚启动战役（如落在 `09:25` 或 `09:30`）时，将 `<= init_epoch` 的早间/盘前快讯直接记为已读基线（可在事件页查看，不一次性轰炸弹窗）；仅从用户开始推进时钟后的增量窗口触发弹窗。

### 3.3 回放态「我的票（`mine`）」与周边防剧透补齐

| 风险点 | 当前现状 | 回放态改造口径 |
|---|---|---|
| `mine` 关注池来源 | `news/backend.py::_focus_info` 读实盘 `focus_levels.json` | 在 `sim_panel_json("focus_levels")` 映射回放宇宙沙箱的 `watchlist ∪ positions`（`source="sim:replay"`），使 `mine` 与回放持仓/自选 100% 对齐，杜绝实盘今日自选串入历史 |
| 采集健康度告警 | `news/backend.py::_health` 用 `datetime.now(TZ)` 对比历史 `source_ts` | 回放态使用 `sim_clock.effective_now(sim_ctx)`，不展示“采集掉队 NNNN 分钟”红字误报 |
| 远程抓取按钮与自动抓取 | `event/frontend.js` 在滞后 `>75m` 时自动调用 `POST /api/news/ingest` | 回放态禁用手动/自动 `ingest`，顶部栏隐藏「抓取最新」与定时设置弹窗，显示 `REPLAY · 截至 HH:MM` |
| 事件页日期导航 | `news/backend.py::_dates()` 返回最新 7 个交易日 | 经 `news.db` 时间帷幕自动截断 `<= sim_date`，顶部栏在回放态隐藏向未来翻日按钮 |
| Tab 2「事件时间轴」 | `event/backend.py` 读 `event_ledger/*.json`，含事后 `状态`/`一句话结论` 与未来节点 | **Phase 1**：`reveal=False` 时在事件页内锁定 Tab 2 并提示「事件台账含事后结论，破壁揭晓后解锁」；**Phase 3**：可选支持按 `date_iso <= sim_date` 截断节点并遮蔽 `status`/`conclusion` |

---

## 4. 弹窗触发策略、防刷屏冷却与交互设计

### 4.1 准入分级策略（严格绑定 `g2.0`）

| 触发模式 | 弹窗准入条件 | 视觉级别 | 默认状态 |
|---|---|---|---|
| **S 必看 + 我的票（推荐默认）** | `grade == "S"` **或** (`mine == True` 且 `grade in ("S", "A")`) | S 级高强调（红/金语义 token），A 级标准强调 | **默认开启** |
| **仅 S 级必看** | `grade == "S"` | S 级高强调 | 可切换 |
| **S + A 级全弹** | `grade in ("S", "A")` | S / A 区分徽章 | 可切换 |
| **静默模式** | 不弹窗（仅 HUD/侧栏事件徽标微动提示未读数） | 无浮层 | 可切换 |

> `grade == "B"`（常规行情播报/观点）与 `grade == "C"`（`is_noise=True` 营销软文/U5 低噪）**永不触发屏幕弹窗**，仅在事件页对应视图中可查。

### 4.2 防刷屏与冷却机制

1. **单步多条自动聚合**：单次 `step`（尤其是 `+5m`、`10:00`/`13:00` 跳转或 `jump_anomaly`）命中多条候选快讯时，后端按优先级 `S > mine+A > A`、同级按 `source_ts` 倒序排列，前端合并为**单张浮层卡片**：
   - 卡片内最多展开 **3 条**摘要，超出部分展示 `+N 条新快讯 · 打开事件页查看全部`。
2. **冷却节流（Cooldown）**：
   - 正常手动步进 / `0.5x` / `1x` / `2x`：若距离上次非 S 级弹窗 `< 4s`（墙钟时间），新到达的 A 级快讯合入当前未关闭浮层并刷新计数，不重复触发入场动效与提示音。
   - **S 级免冷却**：S 级必看与命中持仓的 S 级催化不受 A 级冷却抑制，立即置顶展示。
   - **Turbo 极速模式（`fast=True`）**：自动抑制 A 级弹窗，仅保留 S 级（或在退出 Turbo 时汇总未读条数），防止 `120ms/步` 高频流逝造成视觉闪烁。
3. **单槽位管理与自动消失**：
   - 独立容器 `#sim-news-pop`（位于右上角 HUD 下方，与 `#sim-alert-toast` 模拟预警弹窗垂直错开不重叠），同一时刻最多 1 个浮层。
   - 未触发自动暂停时：A 级 `7s`、S 级 `10s` 后自动淡出（鼠标悬停暂停倒计时）；触发自动暂停时常驻直至用户点击关闭或继续播放。

### 4.3 S 级可选自动暂停

- 开关配置：`news_auto_pause`（三档枚举，存于 `localStorage` 并透传给 `/replay/step`）：
  - `"mine_s"`（默认）：仅当命中「我的票（自选/持仓）的 S 级实质催化」时自动暂停自动播放。
  - `"all_s"`：任意全市场 S 级必看均自动暂停。
  - `"off"`：仅弹窗提示，不打断自动播放。
- 急停行为与现有模拟预警完全一致：
  - 后端 `step_campaign` 仅在多分钟步进（或 `target_time` 跳转）且命中 `auto_pause` 规则时，将 `final_hms` 精确截断至该条快讯到达的分钟（`<= planned_hm`），避免跳过关键交易窗口；
  - 前端 `shell_sim.js` 收到 `news_auto_paused === true` 后调用 `stopAutoplay({ flush: true })`，在浮层标题栏展示 `已自动暂停` 徽标。

### 4.4 弹窗交互与视觉合规（严守 `themes/SPEC.md`）

- **快捷交互**：
  - 点击关联股票胶囊 → 派发 `panel:open-kline` 直达该股回放态 K 线/分时；
  - 点击快讯标题 → 跳转事件页并打开该条快讯详情模态框（含完整正文与合并来源列表）；
  - 右上角提供快捷「静音/设置」小按钮与「✕」关闭按钮。
- **主题合规（零豁免）**：
  - 零裸 `#hex` / `rgb()` / `rgba()`，半透明底色统一使用 `color-mix(in srgb, var(--panel) 92%, transparent)` 等语义 token；
  - 层级使用 `var(--z-*)`（不硬编码任意大 `z-index`）；
  - 入场/退场过渡使用 `var(--fx-fast)` / `var(--fx-base)` 与 `var(--ease-*)`；
  - 所有交互按钮具备 `:focus-visible`、`:active` 反馈。

---

## 5. 系统架构与数据流

### 5.1 单一数据源与模块协作图

```mermaid
flowchart TD
    DB["news.db (只读 SQLite)"] --> VEIL["sim_clock.apply_sqlite_time_veil\nTEMP VIEW: source_ts <= sim_epoch"]
    SANDBOX["回放宇宙沙箱\nwatchlist + positions"] --> FOCUS["sim_panel_json('focus_levels')"]

    VEIL --> NEWS_ENG["news 插件唯一引擎\ncleaning.py (4级语义聚簇) +\ngrading.py (g2.0 S/A/B/C 分级)"]
    FOCUS --> NEWS_ENG

    NEWS_ENG --> API_NEWS["/api/p/news/meta, /list, /item"]
    NEWS_ENG --> HOOK["Core Hook: news.replay_delta\n(只读增量簇查询)"]

    API_NEWS --> EVENT_UI["event/frontend.js\nTab1 今日快讯 (监听 sim-clock-change)\nTab2 事件时间轴 (揭晓前锁定)"]

    HOOK --> SIM_STEP["sim/replay.py::step_campaign\n窗口 (prev_epoch, curr_epoch] +\n会话去重 + S级可选急停"]
    SIM_STEP --> STEP_RESP["POST /api/p/sim/replay/step\n返回 triggered_news[] & news_auto_paused"]
    STEP_RESP --> SHELL_SIM["app/web/shell_sim.js\n冷却聚合 + 自动暂停 +\n#sim-news-pop 浮层渲染"]

    SHELL_SIM --> KLINE["panel:open-kline\n跳转个股 K 线"]
    SHELL_SIM --> OPEN_EV["panel:open-card\n跳转事件页详情"]
```

### 5.2 步进触发与防刷屏时序图

```mermaid
sequenceDiagram
    participant HUD as shell_sim.js (Chrono HUD)
    participant SIM as sim/replay.py (step_campaign)
    participant NEWS as news Hook (news.replay_delta)
    participant EV as event/frontend.js (事件页)

    HUD->>SIM: POST /api/p/sim/replay/step {minutes, news_popup_mode, news_auto_pause}
    SIM->>NEWS: call_hook("news.replay_delta", d8, prev_epoch, planned_epoch, focus_codes)
    Note over NEWS: 1. 挂载 news.db TEMP VIEW (<= planned_epoch)<br/>2. cleaning.cluster_rows 语义聚簇<br/>3. grading.grade_row g2.0 分级<br/>4. 筛选窗口内新到/升级簇
    NEWS-->>SIM: delta_clusters[] (含 grade/mine/rep_uid/source_ts/codes)
    SIM->>SIM: 过滤会话已弹表 emitted_clusters<br/>若命中 auto_pause 则截断 final_hms
    SIM-->>HUD: {session, triggered_alerts, triggered_news, news_auto_paused}
    alt news_auto_paused == true
        HUD->>HUD: stopAutoplay({flush: true})
    end
    alt triggered_news 非空且通过冷却策略
        HUD->>HUD: 聚合渲染 #sim-news-pop (最多展3条)
    end
    HUD->>EV: dispatch panel:sim-clock-change
    EV->>EV: 刷新今日快讯列表 (零 ingest 请求)
```

---

## 6. 接口契约草案

### 6.1 `news` 插件新增内部只读 Hook：`news.replay_delta`

在 `app/plugins/news/backend.py::register(ctx)` 中注册：
- **输入参数**：
  - `date8: str`（回放交易日 `YYYYMMDD`）
  - `prev_ts: int`（上一步 Unix 秒，左开）
  - `curr_ts: int`（目标步 Unix 秒，右闭）
  - `focus_codes: set[str] | None`（回放沙箱 6 位股票代码集合，用于计算 `mine`）
- **输出**：`list[dict]`，每条为已聚簇并经 `grade_row` 分级的标准快讯精简对象：
  ```json
  {
    "cluster_key": "cls_20260401_00123",
    "uid": "cls_20260401_00123",
    "source_ts": 1775007300,
    "time": "09:35",
    "title_show": "央行开展 1500 亿元逆回购操作",
    "grade": "S",
    "grade_label": "S 必看",
    "grade_why": "subject_and_event:央行+降准",
    "category": "宏观政策",
    "mine": false,
    "codes": ["600036"],
    "names": ["招商银行"],
    "group_sources": 2,
    "merged_count": 1
  }
  ```

### 6.2 `POST /api/p/sim/replay/step` 响应增量字段（向后兼容）

在现有 `{ session, breakpoint_hit, breakpoint_msg, notice, events, triggered_alerts, persisted }` 基础上新增可选字段：
- `triggered_news: list[dict]`：本步通过准入策略且未在当前会话重复弹出过的快讯列表（已按 `S > mine+A > A` 排序）。
- `news_auto_paused: bool`：是否因 S 级快讯触发自动暂停。

---

## 7. 分期落地计划

| 阶段 | 核心交付 | 涉及文件 | 风险与门禁 |
|---|---|---|---|
| **Phase 1：解锁事件页 + 因果护栏** | 1. 从 `DEFAULT_LOCKED_PLUGINS`（后端 `replay.py` 与前端 `shell_sim.js`）移除 `event`；<br>2. `replay.py::sim_panel_json` 补齐 `focus_levels` 回放沙箱映射；<br>3. `news/backend.py` 回放态适配 `_health()` 虚拟时钟；<br>4. `event/frontend.js` 监听 `panel:sim-clock-change` 刷新、回放态禁用 `ingest`、并在 `reveal=False` 时锁定 Tab 2「事件时间轴」。 | `replay.py`、`shell_sim.js`、`news/backend.py`、`event/frontend.js` | 严守 `shell_sim.js <= 520` 行（必要时将弹窗渲染抽离为 `shell_sim_news.js`） |
| **Phase 2：实时弹窗 + 冷却 + S 级急停** | 1. `news/backend.py` 注册 `news.replay_delta` Hook，同时将 `replay.py::_scan_breakpoints` 的裸查 `news_raw` 统一迁至该 Hook；<br>2. `step_campaign` 返回 `triggered_news` 与 `news_auto_paused`；<br>3. 新增 `app/web/shell_sim_news.js`（浮层组件 + 冷却聚合 + 偏好开关）并在 `shell_sim.js` 接线，`shell.css` 补充零裸色样式。 | `news/backend.py`、`replay.py`、`shell_sim.js`、`shell_sim_news.js`、`shell.css` | 严守 `themes/SPEC.md` 零裸色、`test_arch_guard.py` 跨插件零直导 |
| **Phase 3：台账因果模式与体验打磨** | 1. 可选支持 `event/backend.py` 在回放态按 `date_iso <= sim_date` 截断节点并隐藏事后 `status`/`conclusion`；<br>2. 弹窗增加「本步不再提示此类」/ 轻音效开关与侧栏未读计数角标。 | `event/backend.py`、`event/frontend/timeline_view.js`、`shell_sim_news.js` | 保持实盘 `event` 契约 100% 向后兼容 |

---

## 8. 测试与验收清单

### 8.1 后端单测（`pytest`）
- [ ] **因果零未来泄露**：构造上午 10:00 单源快讯 + 下午 14:00 跨源转载的测试库，验证 `sim_time=10:05` 时 `group_sources == 1`、绝不因下午转载提前触发 `event_multi` 升级 S 级。
- [ ] **单一数据源一致性**：对比 `news` 的 `/api/p/news/list` 与 `news.replay_delta` 在同一 `(date8, sim_epoch, focus_codes)` 下的 `grade` / `major` / `mine` / `merged_count`，断言字段 100% 一致。
- [ ] **沙箱关注池隔离**：验证回放态 `focus_levels` 读取回放宇宙 `watchlist ∪ positions`，修改实盘 `focus_levels.json` 不影响回放态 `mine` 判定。
- [ ] **去重与升级补弹**：同一簇在 `10:00`（A 级）已弹出，`10:02` 新增同级转载不重复弹；`10:05` 新增权威源转载导致升为 S 级时允许补弹一次。
- [ ] **S 级自动暂停精确截断**：`step(minutes=10)` 跨过 `10:03` 的 S 级快讯且开启 `auto_pause="all_s"` 时，`final_hms` 精确停在 `10:03:00`，不泄露 `10:04..10:10` 的快讯。
- [ ] **可插拔降级**：禁用 `news` 插件后，`step_campaign` 正常返回 `triggered_news: []`，无异常抛出。

### 8.2 前端与门禁测试（`node --test` + `pytest`）
- [ ] `node --test app/tests/js/shell_sim.test.mjs` 及新增 `shell_sim_news.test.mjs`：覆盖多条聚合（最多展 3 条）、A 级冷却节流、S 级免冷却、Turbo 抑制 A 级、退出回放与禁用 `sim` 时 DOM/定时器零残留。
- [ ] `python themes/tools/validate_theme.py --all --strict` 与 `pytest app/tests/test_theme_guard.py app/tests/test_arch_guard.py -q` 全绿。

### 8.3 端到端实屏验收
- [ ] 启动历史有快讯的交易日战役，侧栏「事件」可正常点击进入，Tab 1「今日快讯」无“采集掉队”误报且无「抓取最新」按钮，Tab 2「事件时间轴」在破壁揭晓前正确锁定。
- [ ] 推进时钟跨过 S 级 / 命中自选快讯分钟：右上角平滑弹出 `#sim-news-pop`（不遮挡 HUD 与 `#sim-alert-toast`），点击标的跳转 K 线、点击标题打开详情；S 级开启自动暂停时自动播放正确停止。
- [ ] 退出回放后，浮层销毁、事件页恢复实盘最新日期与「抓取最新」功能、Tab 2 解锁恢复。
