# panel-v2 全站 10 页面重构与后台修复总计划（蜂群自主执行规范）

> **编制日期**：2026-12-11  
> **适用范围**：`projects/panel-v2/` 内除已完成重构的 **K 线插件 (`kline`)** 与 **主题引擎 (`app/web/themes/*`)** 之外的全部 10 个业务页面 / 模块。  
> **执行模式**：新会话蜂群协调者（`/swarm`）按 4 波次并行委派执行，全程自主决策、自主测试、自主视觉验收，严守主会话上下文保护。

---

## 1. 总览与不变红线（Governance & Craft Baseline）

### 1.1 视觉与工艺统一基准
所有 10 个目标模块必须无缝融入已完成并验证的三大旗舰主题包（`app/web/themes.css` + `app/web/themes/base_craft.css` + `app/web/shell_fx.js`）：
- **三大主题**：`dark`（琉璃暗夜）、`light`（晴雪丝绸）、`eyecare`（松烟暖纸）。
- **零裸色硬编码**：所有 CSS / JS / SVG 严禁出现裸 `#hex`、`rgb()`、`rgba()`，100% 使用 `themes.css` 语义变量（`--bg`, `--surface`, `--surface-2`, `--border`, `--text`, `--muted`, `--accent`, `--up`, `--down`, `--warn` 等）。
- **特效与交互兼容**：
  - 核心卡片容器优先使用 `.card` / `.pv-card` / `.dash-card` / `.kpi` / `.gate-lamp` 等已接入 `shell_fx.js` 的标准类名，自动获得卡片内裁切的 hover 柔光聚光灯与全视口点击涟漪。
  - 零屏闪、零布局抖动、无内部双重嵌套滚动条、弹窗/抽屉过渡平滑（150–220ms cubic-out）。
- **模块化与单文件护栏**：
  - 单 JS/CSS 文件尽量 ≤ 600 行；复杂页面拆分至 `app/plugins/<id>/frontend/*.js`。
  - 原生 ES module，零外部 CDN 依赖；`import` 期零 DOM 依赖、零副作用（确保 Node `.mjs` 单测可直接 `import`）。

### 1.2 架构与协作红线
- **目录边界**：严禁修改 `projects/panel-v2/` 外部任何文件（旧 8800/8002/8801、`engine/` 源码只读不改），唯一例外是每次波次验收后追加登记 `OH-WorkSpace\OH-Works\文件修改日志\{YYYY-MM-DD}.md`。
- **零垃圾文件**：严禁自建 `.bak` 副本；不提交 `data/`、`__pycache__`、`.pytest_cache`。
- **Core 洁癖**：严禁在 `app/core/main.py` 引入业务领域词（`amv`, `kline`, `battle_plan`, `ths_board`）。
- **已完工模块默认不动**：`app/plugins/kline/` 与 `app/web/themes/*` 已完成终验，默认不修改。
- **后端热重启纪律**：凡波次修改了后端 Python 文件（如 Wave 1 的 `ops`、`intraday`、`tools/ops_runner.py`），必须以**独立脱离进程**方式重启 8810 面板服务（勿将其绑死在短命终端的子进程树中），并用 `GET http://127.0.0.1:8810/api/health` 确认返回 `200 OK`。
- **已知无关前置单测说明**：`app/plugins/thermometer/tests/test_thermometer_contract.py::test_upstream_readings_agree_on_up_count` 为既有的上游读数口径差异，**严禁修改 `thermometer` 后端读数计算逻辑**去“凑过”它。

---

## 2. 10 个目标模块逐项技术与视觉规格

| # | 模块 | 优先级 | 改动范围 | 核心目标 |
|---|---|---|---|---|
| 1 | `ops`（后台） | P0 | `app/plugins/ops/` + `tools/ops_runner.py` | 修复收盘后停机误报异常；失败任务全链路一键重跑 + 日志；视觉升级 |
| 2 | `intraday`（实时） | P0 | `app/plugins/intraday/` | 顶部双大窗（左全A+国证2000 vs 右美日韩时间轴联动）+ 3×3 指数矩阵 + 标签化工作台 |
| 3 | `dashboard`（仪表盘） | P0 | `app/plugins/dashboard/` | 玻璃风控闸门条 + KPI Bento 网格 + 持仓/委托/成交分页工作台 |
| 4 | `alert`（预警） | P1 | `app/plugins/alert/` | 彻底重构 UI/交互（价格防线标尺 + 滑出式新建抽屉），严守纯预警零下单红线 |
| 5 | `selection`（选股） | P1 | `app/plugins/selection/` | 卡片网格默认视图（保留列表切换）+ 评级/板块/评分微条 + 列表透传 K 线并列 |
| 6 | `event`（事件） | P1 | `app/plugins/event/` | 双模工作台：默认「今日快讯流」（只读复用 `news` 实时流）+「事件时间轴」（原台账） |
| 7 | `valuation`（估值） | P2 | `app/plugins/valuation/` | 主题同步 `skin.js` 桥接重构 + 表格/散点图排版美化 + 过滤池透传 K 线 |
| 8 | `concept`（概念） | P2 | `app/plugins/concept/` | 现代主从分栏 / 热度卡视图 + 清晰跟踪笔记 + 成分股一键进 K 线并列 |
| 9 | `thermometer`（温度计） | P2 | `app/plugins/thermometer/frontend*` | 半圆弧玻璃温度计 Hero + 维度分位尺 + 60 日趋势图重绘（后端零改动） |
| 10 | `v2_note`（标注） | P3 | `app/web/v2_note*.js`, `v2_notes_panel*.js` | 轻量视觉收口：克制半透明浮动胶囊 + 抽屉对齐三主题玻璃语言 |

---

### ① `ops`（后台页面 — P0 功能修复 + 视觉升级）

#### 实地核验根因 A：收盘后正常停机被误报为「异常」
- **实测现象**：非交易时段（`meta.in_session=False`）调用 `/api/ops/topology` 时，`daemons_down=4, daemons_idle=0, incidents_count=6`，其中 4 条红色告警正是 `tick_feed`、`alert_eval`、`exit_executor`、`wake_eval`——它们均为盘中专用常驻进程，收盘后由 watchdog 主动休眠（原始快照中 `status="停"` 且 `watchdog="IDLE"`）。
- **代码根因**：
  1. `app/plugins/ops/topology.py::_daemon_health()`（约 L464–L477）先判定 `if status in ("停", "已停", "DOWN", "挂", "失败"): return "error", "已停"`，未优先检查 `watchdog == "IDLE"` 或 `in_session is False and dname in INTRADAY_NAMES`。
  2. `app/plugins/ops/frontend/tables.js::renderAlerts()`（约 L119–L122）与 `renderClassicTables()` 直接把 `x.status === '停'` 判为「常驻已停」告警，未结合 `x.watchdog === 'IDLE'` 或 `meta.in_session === false` 归一化。
- **修复规格**：
  1. 在 `app/plugins/ops/topology.py` 中升级 `_daemon_health(daemon, *, in_session=None, is_intraday=False)`：
     - 当 `status in ("停", "已停", "DOWN")` 且（`str(daemon.get("watchdog") or "").strip().upper() == "IDLE"` 或 `(in_session is False and is_intraday)`）时，归一化返回 `("idle", "休市待机")`。
     - 计入 `daemons_idle`、**不计入** `daemons_down`、**不生成** `incidents`。
     - 仅在盘中（`in_session=True` 且 `watchdog != "IDLE"`）停机，或非盘中常驻（如 `panel-8810`、`watchdog`、`daemon_guard`、`dashboard_builder`、`finqa-server`）停机时才报 `error`。
  2. 同步修正 `app/plugins/ops/frontend/tables.js`：`renderAlerts` 过滤掉休市待机进程；常驻明细表中对应行显示 `休市待机`（或 `窗口外`）配 `ops-idle` 灰色胶囊，不计入红色告警。

#### 实地核验根因 B：失败任务缺少一键重跑 + 非红线维护任务不可触发
- **实测现象**：当日 `OH_PostCloseChain`（收盘后全量取数主链）与 `OH_WsLint_Daily`（每日工作区结构守门）均显示 `status=失败`，但：
  1. 顶部故障波及条（`inspector.js::renderIncidentStrip`）和「要处理」卡片（`tables.js::renderAlerts`）没有任何直接重跑按钮；
  2. `OH_WsLint_Daily` 不在旧仓 `manual.enabled` 中，导致 `can_run=False`，全页面都无法重跑。
- **修复规格**：
  1. **只读核验** `engine/ops/ops_status.py` 中 `run_manual` 的白名单与锁逻辑后，在 `projects/panel-v2/tools/ops_runner.py` 与 `app/plugins/ops/topology.py` 为**非红线、幂等的数据/维护类计划任务**增加安全白名单兜底（如 `OH_WsLint_Daily`、`OH_LogRotate_Daily`、`OH_GitSnapshot_Daily`、`OH-TempCleanup-Weekly` 等；**严格铁律：`redline=True` 与任何交易/下单/退出类任务永不可触发**），在旧仓 `run_manual` 不支持该任务名时经白名单 `schtasks /run /tn <name>` + 进程锁 + 冷却保护触发。
  2. **全链路一键重跑 UI**：
     - 在 `renderIncidentStrip`、`renderAlerts`、「计划任务·现役」表（失败任务按钮高亮为 `重跑`，正常可跑任务为 `手动更新`）以及节点排障面板头部，统一为 `can_run && !redline` 的任务提供直接的 **「一键重跑」** 按钮；
     - 针对 `OH_PostCloseChain` 在故障条额外展示失败步骤名（复用 `meta.postclose_steps`）；
     - 点击重跑后：按钮切换为 `重跑中…` 禁用态 → 调用 `POST /api/ops/run` → 顶部状态条提示回执 → 自动轮询刷新拓扑/快照 → 旁边附「查看日志」一键打开失败日志抽屉。
  3. **视觉升级**：对齐三主题玻璃语言，优化顶部指挥条、KPI 胶囊与表格层级；已退役项继续默认折叠收起。

#### 验收标准
- `python -m pytest app/plugins/ops/tests -q` 全绿（新增覆盖「盘后 `watchdog=IDLE` 归一化为 `idle`」与「盘中停机仍报 `error`」及「白名单重跑/红线拦截」单测）。
- 重启 8810 后，非交易时段 `GET /api/ops/topology` 返回 `daemons_down == 0`、`daemons_idle >= 4`，`incidents` 不再含 4 个盘中进程。
- `ego-browser` 实测三主题下页面视觉清爽，失败任务卡片上可直接看到「一键重跑」与「查看日志」。

---

### ② `intraday`（实时页面 — P0 彻底重构 + 美日韩外盘同轴对比）

#### 已验证数据源与架构设计（国内直连最稳主源优先，与 A 股 7709 物理隔离）
- **主源 1：`eltdx.MacExClient`（独立 7727 端口 `MAC_EX_HOSTS` + 独立 `_EX_LOCK`，0.04s 国内直连、免代理、零限流，绝不占用 A 股 7709）**：
  - 经 `app/core/quotes_ex.py::global_ex_ticks` 封装并由 `app/core/quotes.py` 转口，直供美股现货 `A_DJI` / `A_SPX` / `A_IXIC` 390 根完整分时，并在无代理时提供日韩亚盘曲线兜底（`NK0Y` / `C_NQJP` / `D_NQKR`）。
- **主源 2：腾讯国内 CDN (`web.ifzq.gtimg.cn/appstock/app/usMinute/query`，`use_proxy=False`)**：
  - 当美股盘前 `eltdx` 清零时自动接管 `us.IXIC` / `us.INX` / `us.DJI`（完整 391 根 1 分钟分时，免代理）。
- **主源 3：新浪国内直连 (`hq.sinajs.cn`，`use_proxy=False`)**：
  - **`hf_NQ`（纳指期货）** 实测 **0 秒实时无延迟**，每次并行拉取并缝合到 `NQ=F` 曲线尾端（消除 CME Yahoo 10 分钟延迟，并带内存滚动缓存）；日韩现货使用有效代码 `b_NKY`（日经225）与 `b_KOSPI`（韩国KOSPI，修补 Yahoo 14:00 截断）。
- **官方日韩分时补全：Yahoo Finance v8 (`query1.finance.yahoo.com`)**：
  - 仅用于拉取日经 225 / KOSPI / 纳指期货的官方历史分钟曲线（30s TTL 缓存），断代理时自动无感退化到 `eltdx + 新浪 + 腾讯` 纯国内源（实测 0.43s 完整出图）。
- **A 股分时数据源（严格只读，不重算口径）**：
  - 继续只读 `GET /api/p/kline/intraday/{ts_code}` 与 `GET /api/p/kline/intraday_multi/{ts_code}?days=2`。

#### 后端新增规格
- 新建 `app/plugins/intraday/global_indices.py` 并在 `app/plugins/intraday/backend.py` 注册 `GET /api/p/intraday/global-indices`。
- 实现要求：
  - `ThreadPoolExecutor` 并发拉取 + 30 秒内存 TTL 缓存 + 单标局部容错（任一外盘超时/失败只标该标 `stale/error`，绝不拖慢或打挂接口）。
  - 输出两套对齐好的百分比序列供前端直接渲染：
    1. `asian_beijing`：以北京时间 `08:00–15:00` 为时间轴（标注 `09:30–15:00` A 股交易段），含 `日经225 (^N225)`、`韩国KOSPI (^KS11)`、`纳指期货 (NQ=F)`，每点给出北京时间 `HH:MM` 与相对昨收涨跌幅 `%`。
    2. `overnight_norm`：归一化到 `0%–100%` 交易日进度（与 A 股 241 格一一映射），含 `纳斯达克 (^IXIC)`、`标普500 (^GSPC)`、`道琼斯 (^DJI)`、`日经225`、`KOSPI`，用于隔夜美股走势形态与当日 A 股形态的直接对比。

#### 前端重构布局（告别旧版 10 节垂直堆砌）
1. **顶部 Hero Dual-Stage（左右 50% / 50% 等高玻璃大窗 + 双向时间轴联动十字光标）**：
   - **左大窗「A 股核心对照」**：
     - 将 `全A (880008)` 与 `国证2000 (399303.SZ)` 从旧多股网格中独立提拔到左大窗同屏叠加绘制；
     - 共享 0% 发光零轴与自适应对称涨跌幅坐标轴；底部叠加柔和半透明量比/成交额对比柱；
     - 窗头实时显示两者涨跌幅与 **大小盘剪刀差（`国证2000 - 全A`）**；提供可选快捷叠加胶囊（`沪深300`、`创业板指`）。
   - **右大窗「美日韩外盘联动」**：
     - 窗头双模式切换：
       - **盘中同轴（默认）**：绘制 `日经225` + `韩国KOSPI` + `纳指期货 (NQ=F)`，横轴与左窗北京时间 `09:30–15:00` 精准同轴（左侧带 `08:00–09:30` 亚盘早盘引导带）；
       - **隔夜美股复盘**：绘制 `纳斯达克` + `标普500` + `道琼斯` + `日经225` + `KOSPI`，按交易日进度与左窗联动；
     - 窗头带独立曲线显隐开关与最新涨跌幅胶囊。
   - **双向时间轴联动**：鼠标在左大窗任意时刻移动时，右大窗在对应时刻同步出现联动虚线十字光标与多标的数值浮层；鼠标在右大窗移动时，左大窗同步联动！
2. **中段「核心指数 3×3 矩阵」**：
   - 从原 10/11 只指数中移除已升级到左大窗的 `全A` 与 `国证2000`，将余下 9 只 A 股核心指数以对称 **3×3 玻璃卡片网格**呈现（升级 `indexgrid.js` 与 `indexgrid.css.js`）：
     - 保留零重算口径、拖拽排序、点击跳 K 线；
     - 升级卡片视觉、清晰均价线与量比背景、支持悬停读数；保留「分时网格 / 紧凑卡」视图切换。
3. **底段「标签化盘中工作台」**：
   - 将原垂直堆叠的次级模块整合为顶部轻量摘要条 + 分段 Tabs（`板块轨迹` / `恐慌冰点` / `盘中进化` / `个股研究` / `盘口审计`），默认展示最常用 Tab，其余按需懒激活，彻底消除冗长滚屏。

#### 验收标准
- `python -m pytest app/plugins/intraday/tests -q` 及现有 Node 单测全绿（补充 `global_indices.py` 缓存/降级/时间对齐单测）。
- 重启 8810 后实测 `GET /api/p/intraday/global-indices` 返回真实数据。
- `ego-browser` 实测左右双大窗联动光标、3×3 矩阵对称不拉伸、三主题切换与零 console error。

---

### ③ `dashboard`（仪表盘 — P0 视觉与信息架构重构）

- **数据契约保持不变**：继续只读 `/api/ledger?mode=paper`、`/api/p/dashboard/dashboard`、`/api/p/dashboard/gates`，保留 3s 刷新。
- **代码拆分**：将 581 行的 `app/plugins/dashboard/frontend.js` 拆分为 `frontend.js` + `frontend/{css,hero,tables}.js`（每文件 ≤ 400 行）。
- **视觉与交互重塑**：
  1. **顶部风控三闸门 Hero 条**：三盏玻璃状态灯（市场状态 / 仓位上限 / 风控闸门）+ 实际仓位 vs 上限横向进度尺 + 实时脉动呼吸点。
  2. **账户核心 KPI Bento 网格**：6 张雕塑感玻璃卡片（总资产、当日盈亏、累计收益、可用资金、持仓市值、仓位占比），带数字 tabular-nums 对齐与盈亏语义微光。
  3. **持仓 / 活跃委托 / 历史成交 分页工作台**：持仓表精简视觉噪声，新增行内盈亏进度微条与止损/防线距离胶囊；点击个股跳 K 线并将持仓股池透传给 K 线并列模式。
- **验收**：`pytest app/plugins/dashboard/tests -q` 全绿 + `ego-browser` 三主题验收。

---

### ④ `alert`（预警页面 — P1 彻底重构）

- **不可违背红线**：严守「纯预警、零下单 / 零持仓 / 零账户 / 零仓位」契约，确保 `app/plugins/alert/tests` 所有红线契约测试 100% 通过。
- **改造范围**：`app/plugins/alert/frontend.js` + `frontend/{css,decision,form}.js`。
- **视觉与交互重塑**：
  1. **吸顶预警指挥条**：状态计数胶囊（`已触发` / `监控中` / `今日决策点` / `已静默`）、分段筛选器、实时搜索框、声音提醒开关、主按钮 `+ 新建预警`。
  2. **滑出式玻璃表单抽屉**：新建 / 编辑预警改为右侧平滑抽屉，不再把主列表挤得七零八落。
  3. **可视化价格防线标尺卡片**：
     - 已触发预警置顶并用柔和语义描边高亮；
     - 每张个股卡片内置 **横向价格标尺（Price Ruler）**，直观标示当前价相对触发价 / 止损线 / 目标线的百分比距离；
     - 提供快捷操作（编辑、静默/恢复、删除、跳 K 线）及可折叠的决策记录区。
- **验收**：`pytest app/plugins/alert/tests -q` 全绿 + `ego-browser` 实测筛选、抽屉开关、三主题适配。

---

### ⑤ `selection`（选股页面 — P1 卡片式布局重构）

- **改造范围**：`app/plugins/selection/frontend.js` + `frontend/{cells,css,etf,live,panels,prefs,toolbar}.js`。
- **视觉与交互重塑**：
  1. **默认卡片网格视图（Card-First）**：响应式 3–4 列玻璃 Bento 卡片，同时右上角保留 1-click 持久化的 **「卡片 / 紧凑列表」** 切换按钮。
  2. **单股卡片信息层级**：
     - 顶栏：股名 + 代码 + 评分等级胶囊（`S / A / B`）+ 实时涨跌幅 + 自选星标；
     - 中段：所属主线/板块标签 + 评分进度微条 + 核心入选触发理由（精简不溢出）；
     - 底栏：现价 / 换手 / 估值关键值 + 点击卡片直达 K 线，并**将当前筛选后的选股池完整透传给 K 线多股并列**。
  3. **工具条与 ETF 子视图统一**：池子切换 Tabs、等级/板块筛选芯片、排序、搜索全面对齐三主题玻璃语言，ETF 视图同步卡片化打磨。
- **验收**：`pytest app/plugins/selection/tests -q` 全绿 + `ego-browser` 实测卡片↔列表切换、K 线联动、三主题。

---

### ⑥ `event`（事件页面 — P1 升级为「今日快讯流 + 重大事件轴」双模工作台）

- **解决痛点**：旧版仅读 `event_ledger` 静态台账（仅 5 份手工文件），长期不更新，不符合用户「看当天快讯」的原始预期。
- **契约保护**：**保持 `app/plugins/event/backend.py` 与 `GET /api/p/event/data` 100% 不变**，不新增重复数据库读取，遵循「一个数据源一个 owner」原则。
- **前端重构（`app/plugins/event/frontend.js` + 可拆 `frontend/` 子模块）**：
  1. **Tab 1（默认）：「今日快讯」**：
     - 前端直接只读调用 `news` 插件现成端点 `GET /api/p/news/meta` 与 `GET /api/p/news/list`；
     - 以清爽的**实时垂直时间轨**呈现当日快讯（时间戳节点 + 重要度胶囊 + 标题/首句摘要 + 来源标签 + 关联个股可点击胶囊直达 K 线）；
     - 顶部提供视图芯片（`必看 / 跟我有关 / 可交易 / 全部`）、关键词过滤、数据截至时间与定时自动刷新。
  2. **Tab 2：「事件时间轴」**：
     - 将原有 `event_ledger` 数据重构为精致玻璃竖向时间轴，保留状态过滤（`发酵中 / 待观察 / 已落地 / 已消退`）、月精度 `约 N 天` 准确标识、安静事件折叠沉底与关联标的跳 K 线。
- **验收**：`pytest app/plugins/event/tests -q` 全绿 + `ego-browser` 实测「今日快讯」实时有数据且可切换「事件时间轴」，三主题适配。

---

### ⑦ `valuation`（估值页面 — P2 皮肤桥接与交互体验重塑）

- **契约保护**：**严格保持只读托管模式，严禁复制或修改 `peg_dashboard.html` 原产物**。
- **改造范围**：`app/plugins/valuation/frontend.js` + `app/plugins/valuation/frontend/skin.js`。
- **视觉与交互重塑**：
  1. **主题联动 `skin.js` 全面重塑**：监听主题包切换，将 `dark` / `light` / `eyecare` 全部语义变量与字体/圆角/阴影参数实时同步注入 iframe：
     - 表头吸顶玻璃毛玻璃背景、清晰列间距与右对齐数字、行 hover 柔光高亮、细窄主题化滚动条；
     - 顶部散点图与底部对比榜卡片圆角/留白统一，修复过挤与字体割裂。
  2. **外层工具条升级**：产物新鲜度/偏旧警示胶囊、快捷刷新、保留并验证行点击跳 K 线且把当前 PEG 筛选列表带入 K 线多股并列。
- **验收**：`pytest app/plugins/valuation/tests -q` 全绿 + `ego-browser` 三主题下 iframe 内外浑然一体。

---

### ⑧ `concept`（概念页面 — P2 现代主从视图重塑）

- **改造范围**：`app/plugins/concept/frontend.js`（拆分 `frontend/` 保持单文件 ≤ 600 行）。
- **视觉与交互重塑**：
  - 升级为 **左/上可检索概念热度卡列表 + 右/下概念跟踪详情分栏**：
    - 概念卡清晰展示概念名、热度/强度微条、成分股数、最新跟踪摘要；
    - 详情面板提供舒适排版的概念跟踪 Markdown 笔记 + 成分股交互芯片/迷你卡（点击直达 K 线并带入该概念成分股列表供多股并列）。
- **验收**：`pytest app/plugins/concept/tests -q` 全绿 + `ego-browser` 三主题验收。

---

### ⑨ `thermometer`（温度计页面 — P2 前端视觉重构，后端严禁改动）

- **铁律**：**严禁修改 `app/plugins/thermometer/breadth.py`、`dims.py`、`dims_flow.py`、`backend.py`**。
- **改造范围**：仅限 `app/plugins/thermometer/frontend.js` 与 `app/plugins/thermometer/frontend/{charts,css,helpers,sections}.js`。
- **视觉重塑**：
  1. **Hero 弧形玻璃温度计仪表**：半圆弧渐变色温刻度 + 当日大字温度值 + 区间状态胶囊（`冰点 / 偏冷 / 中性 / 偏热 / 过热`）+ 较昨日变化与操作姿态提示。
  2. **维度拆解 Bento 网格**：各情绪/广度维度统一采用水平 250 日分位标尺卡片，一眼看清结构强弱。
  3. **近 60 日趋势 SVG 图**：玻璃渐变面积填充 + 冰点/过热参考区间带 + 平滑悬浮十字光标与日期详情卡。
- **验收**：前端单测 & `ego-browser` 三主题验收（已知无关单测 `test_upstream_readings_agree_on_up_count` 保持原状不触碰）。

---

### ⑩ `v2_note` / `v2_notes_panel`（标注功能 — P3 轻量收口打磨）

- **改造范围**：`app/web/v2_note.js`、`app/web/v2_note_dom.js`、`app/web/v2_notes_panel.js`、`app/web/v2_notes_panel_view.js`（轻量样式与交互收口，不改数据契约）。
- **优化点**：
  - 右下角浮动「标注」按钮改为更克制的半透明玻璃微胶囊，默认不抢戏、不遮挡 K 线图例与底部控件；
  - 标注面板抽屉完全继承三主题玻璃 token。

---

## 3. 4-Wave 蜂群并行执行协议（零文件冲突 + 保护协调者上下文）

### 协调者工作纪律
1. **严格保护主上下文**：协调者**不亲自阅读或改写各插件长源码**；每波用 `swarm` 工具（`action: "add"`, `workspace: "inherit"`，因各 Worker 负责的插件目录 100% 不相交，零冲突）并行派出 Worker，每个 Worker 独立负责自己目录的读码、重构、跑单测并汇报。
2. **波次闭环**：每波全部 Worker 完成后 → 协调者执行波次单测/服务重启（如有后端改动）→ 用 `ego-browser` 实测该波次所有页面在 `dark` / `light` / `eyecare` 三主题下的真实渲染与控制台零报错 → 追加登记 `OH-Works\文件修改日志\{YYYY-MM-DD}.md` → `swarm kill` 清理已完成 Worker → 立即进入下一波。
3. **自主推进**：除非遇到环境硬阻断，否则全程自主决策并连续跑完 Wave 1 → Wave 4。

### 波次编排

| 波次 | 并行 Worker 与独占目录 | 波次门禁 |
|---|---|---|
| **Wave 1** | `ops-worker` (`app/plugins/ops/` + `tools/ops_runner.py`)<br>`intraday-worker` (`app/plugins/intraday/`)<br>`dashboard-worker` (`app/plugins/dashboard/`) | 3 插件 pytest + Node 单测 → **独立重启 8810 并校验 `/api/health` 200** → 校验 `/api/ops/topology` 与 `/api/p/intraday/global-indices` → `ego-browser` 三主题实测 → 登记修改日志 |
| **Wave 2** | `alert-worker` (`app/plugins/alert/`)<br>`selection-worker` (`app/plugins/selection/`)<br>`event-worker` (`app/plugins/event/`) | 3 插件 pytest + Node 单测（重点确认 `alert` 零下单红线 & `event` 原契约）→ `ego-browser` 三主题与交互实测 → 登记修改日志 |
| **Wave 3** | `valuation-worker` (`app/plugins/valuation/`)<br>`concept-worker` (`app/plugins/concept/`)<br>`thermometer-worker` (`app/plugins/thermometer/frontend*`) | 3 插件前端/契约单测 → `ego-browser` 三主题实测 → 登记修改日志 |
| **Wave 4** | `notes-worker` (`app/web/v2_note*.js`, `v2_notes_panel*.js`) | 全站核心 + 插件 `pytest` + 全部 Node `.mjs` 单测 + `python tools\shadow_check.py --once` + `python tools\cutover_gate.py` + `ego-browser` 全站 10 页三主题终审 → 登记修改日志 + 输出终验交付报告 |

---

## 4. 关键环境速查
- **工作目录**：`OH-WorkSpace\projects\panel-v2`
- **本地面板地址**：`http://127.0.0.1:8810`
- **Shell 环境**：Windows PowerShell 5.1（使用 `;` 分隔命令，严禁 `&&` / `||`；输出中文时设置 UTF-8 编码）
- **文件修改日志**：`OH-WorkSpace\OH-Works\文件修改日志\{YYYY-MM-DD}.md`
