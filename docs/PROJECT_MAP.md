# 作战面板 v2（panel-v2）项目全景梳理与维护手册

> 梳理日期：2026-11-25 ｜ 服务端口：`http://127.0.0.1:8810/v2/` ｜ 核心版本：`0.3.1`
> 定位：面向后续重构、插件拆装与二期演进的一线开发维护地图。

---

## 一、项目背景与当前真实定位

1. **历史演进**：`panel-v2` 由工作区旧版 V1（`engine/` + 8800/8002/8801 三端口）采用「**薄核 + 插件化 + 原生 ES 模块零构建**」架构重构而来。2026-10-26 旧三端口退役，`127.0.0.1:8810` 的 `/v2/` 与 `/` 已全面收口为新外壳入口（`/legacy/` 仅保留只读回滚与 K 线底层依赖资源）。
2. **当前运行态边界（QMT 关停后）**：
   - 旧版用于自动实盘交易的 QMT 执行通道（58610）已关停，面板**不再承担真实自动下单职责**。
   - 系统实际定位为：**A 股盘后/盘中行情分析看板 + 交易纪律条件预警 + 本地模拟盘账本工作台**。
   - **架构核心原则**：一个指标一个 Owner、插件禁止跨目录直连库或互相 import、所有数据读写经 `PluginContext`（`ctx`）白名单通道。

---

## 二、分层目录速查

```text
projects/panel-v2/
├── app/
│   ├── core/                # 薄核（main.py, paths.py, contract.py, quotes.py, trade_clock.py,
│   │   ├── paper/           #      prewarm.py, notify.py, ops_run.py, news_ingest.py）
│   │   └── tests/           # 模拟盘核心引擎（broker / orders / state / service）& 核心测试
│   ├── lib/                 # 随包口径纯函数库 & VENDOR.json 校验记录
│   ├── plugins/             # 26 个业务/兼容插件目录（每个插件自成域）
│   ├── web/                 # v2 独立静态外壳（/static/*）
│   │   ├── themes.css       # [独立] Google Material 3 三套主题唯一真相源（dark/light/eyecare）
│   │   ├── shell.html       # 壳模板（rail 侧栏 + main 舞台 + 设置抽屉 + 搜索面板）
│   │   ├── shell.css / .js  # 壳样式、切页调度、双层延迟遮蔽、快捷键/右键/弹窗桥
│   │   ├── v2_note*.js      # 页面批注拾取与清单流转面板
│   │   └── legacy/shell.html# 仅保留旧壳回滚模板（受 test_web_single_source 严格约束）
│   └── tests/               # 跨插件契约、壳桥、动效与标注测试
├── tools/                   # jzz_build.py, cutover_gate.py, sync_vendor.py, restart_8810.ps1 等
├── data/panel_v2/           # 插件运行产物、盘后缓存(_cache)、纸面账本(paper)、备份审计(backups)
└── docs/                    # 契约 docs/CONTRACT.md、运维 daily_ops.md 及历史交付归档
```

> **静态资源缓存机制**：`app/core/main.py` 对 `/static/*` 与 `/plugins/*` 均下发 `Cache-Control: no-cache, must-revalidate`，修改前端文件后浏览器刷新即可生效，无需重启 8810。

---

## 三、26 个插件四象限全景清单

> 图例：`mount=plugin` 路由前缀为 `/api/p/<id>/...`；`mount=root` 路由直接挂在 `/api/...`；侧栏导航顺序由 `app/web/shell.js` 中 `NAV` 数组决定（不在 `NAV` 中的卡仍可通过 `?card=<pluginId>::<cardId>` 访问）。

### A. 核心自研主界面（10 个侧栏页签 + 1 个全局弹窗）

| 插件 ID | 中文名 | 挂载 | 侧栏序 | 核心职责与依赖 | 维护关注点 |
|---|---|---|---|---|---|
| `dashboard` | 仪表盘 | `plugin` | #1 (`5`) | 模拟盘账本（KPI/持仓/成交/活跃单/流水）、三道门状态灯、看门狗摘要；3s 轮询 | 本轮已净空 V1 实盘切换/急停/auto_buy 徽章；撤单按钮当前只读提示（可接 `paper` 撤单 API） |
| `alert` | 预警 | `plugin` | #2 (`40`) | 交易纪律预警条件单管理与提醒（不下单） | 强依赖工作区 `engine` 旧预警模块；独立无引擎环境可能加载降级 |
| `intraday` | 盘中 | `plugin` | #3 (`15`) | 盘中广度、分钟轨迹、审计流水（读 `amv_live_sector_track` 与 `thermometer` 产物） | 模块化拆分在 `frontend/*.js` |
| `event` | 事件 | `plugin` | #4 (`17`) | 纵向事件台账时间轴（只读 `夏天-activity/事件台账/`） | 人工录入源，纯展示 |
| `sector` | 板块 | `plugin` | #5 (`10`) | 板块轮动排行/结构标签/贡献分解 + 板块详情弹窗（读多份 `.db` 与 `amv_*` 口径库） | 内部切「概念」子页签时 `/rank_recent?level=CONCEPT` & `board_flow` 存在 504 超时风险 |
| `concept` | 概念 | `root` | #6 (`55`) | 概念追踪总表与概念详情（只读 `夏天-activity/概念追踪/` Markdown） | 挂在 `/api/concept.json`，依赖 `ths_board.db` |
| `review` | 复盘 | `root` | #7 (`60`) | 每日复盘 MD 渲染与六格摘要（只读 `夏天-activity/每日复盘/`） | 随 `data-theme` 同步切换主题 |
| `watchlist` | 自选池 | `plugin` | #8 (`50`) | 自选股/板块分组管理与富化徽标；**唯一 20s 自动轮询页面** | 写操作走 `/api/watchlist/*`（`compat_watchlist`）；切页需保护不误触发顶栏加载胶囊 |
| `selection` | 选股 | `root` | #9 (`55`) | 盘后选股快照消费、筛选偏好、买点信号展示 | 数据体量较大（~840KB），切页依赖外壳遮蔽层 |
| `ops` | 后台 | `root` | #10 (`70`) | 运维健康看板（计划任务/常驻进程/数据新鲜度）与全站 UI 批注存储（`/api/ui_notes/*`） | 批注写 `engine/state/ui_notes.json`；计划任务列表依赖 `OH-Works/自动化治理/登记册` |
| `kline` | K 线 | `plugin` | 全局弹窗 | 全局 K 线弹窗主入口（`legacy_modal.js` + `legacy/modal.*` + 筹码/信号标签）；简卡不占侧栏 | **底层依赖 `engine/web/kline_lc.js` / `kline_f10.js`**；窄屏（~640px）同时开双侧栏时工具栏挤压 |

---

### B. 底座服务与非侧栏排障卡（6 个）

| 插件 ID | 中文名 | 挂载 | 职责与上下游关系 | 维护关注点 |
|---|---|---|---|---|
| `paper` | 模拟交易 | `root` | 包装 `app/core/paper/`，提供 `/api/ledger`、下单、条件单等唯一模拟盘 API | 从 K 线弹窗下单入口调用；`dashboard` 只读消费 `/api/ledger?mode=paper` |
| `amv` | 活跃市值 | `plugin` | 提供 `/api/p/amv/caliber.json` 给外壳校验 AMV 口径完整度；含 `amv.main` / `amv.hcl` 排障卡 | 全站口径提示条（`#banner-caliber`）唯一上游 |
| `score` | 个股打分 | `plugin` | 提供 `/api/p/score/map` 六维打分数据 | 被 `sector`、`selection`、`watchlist` 只读消费，侧栏入口已撤除 |
| `emotion` | 情绪打分 | `plugin` | 基于 `track_pool.db` 提供情绪底层指标（`emotion.payload`） | 被 `thermometer` 消费，侧栏入口已撤除 |
| `state_tree` | 多空判定状态树 | `plugin` | 基于 `amv_board.db` 与 `amv_state_tree` 口径库的多空树 | 仅保留 `?card=state_tree::state_tree.main` 单卡入口 |
| `news` | 消息 | `plugin` | 快讯展示（只读 `news.db`） | 2026-11-21 已撤侧栏入口与后台定时抓取，仅保留按需现拉 `/api/news/ingest` |

---

### C. 外部移植模块（3 个，独立可拆 · 待二期专项重做）

| 插件 ID | 中文名 | 挂载 | 侧栏序 | 数据来源与当前现状 | 二期优化方向 |
|---|---|---|---|---|---|
| `thermometer` | 情绪温度计 | `plugin` | #11 (`74`) | 消费 `emotion` + `/api/panic` + `index_880008_series.json`（`OH_PostCloseChain` 产出） | 优化移动端/窄屏（~640px）顶部 KPI 与四维拆解标签排版挤压，统一 M3 卡片层次 |
| `valuation` | 估值 | `plugin` | #12 (`75`) | 内嵌外部静态产物 `/peg/`（iframe），通过测量 `document.body` 背景亮度传递 `?mode=light\|dark` | 当前强依赖外部生成页结构；后续可逐步内化为原生卡片组件 |
| `daxiao` | 大霄观测 | `plugin` | #13 (`76`) | 复刻 `https://jzzglod.site/` 四分支：底部区间看板（5因子+手算器+指数PE卡片） / 摘苹果 / 好股票 / 九维评分卡（3D星图+卡片墙+详情弹窗）；由 `tools/jzz_build.py` 盘后生成 `data/panel_v2/daxiao/daxiao_latest.json` | **前端已完成对标重做（v0.2.0）**；后端仍留两点已知债：① 评分卡第 8 维「盈利边际变化」未收敛缺失；② 受 80 只财报软预算限制 |

#### 标准插件拆卸 / 下线 SOP
若需临时禁用或彻底移除任意插件（如未来独立重构或下线外部移植页）：
1. **热停用（可随时恢复）**：修改 `app/plugins/<id>/plugin.json` 的 `"enabled": false` 并重启 8810；同时从 `app/web/shell.js` 的 `NAV` 数组中移除对应条目（若未移除，壳找不到对应卡时会自动隐藏该栏位）。
2. **彻底拆卸**：删除 `app/plugins/<id>/` 目录 + 移除 `shell.js` 中 `NAV` 条目 → 若有盘后链步骤（如 `tools/jzz_build.py` 在 `engine/tools/postclose_chain.py` 的 `daxiao_obs`），同步在链上摘除步骤并归档产物目录 `data/panel_v2/<id>/` → 运行全量 `pytest` 确认无其他插件或契约依赖它。

---

### D. V1 迁移兼容层与历史遗留（6 个 `mount=root` 无头插件）

| 插件 ID | 现状分类 | 挂载端点范围 | 处置建议 |
|---|---|---|---|
| `compat` | **现役兼容** | `/api/dashboard.json`, `/api/gates`, `/api/shell/search`, `/api/shell/status`, `/api/{name}.json` | 被壳、`dashboard` 等广泛调用，短期继续保留 |
| `compat_kline` | **现役兼容** | `/api/kline/*`, `/api/intraday/*`, `/api/f10/*` | 服务 K 线弹窗主链路，需排查 `/api/intraday/null` 400 传参防御 |
| `compat_watchlist` | **现役兼容** | `/api/watchlist/*` | 服务自选池读写（`ctx.panel_write("watchlist")`） |
| `compat_sector` | **现役兼容** | 旧端板块兼容接口 | 低维护 |
| `compat_misc` | **现役兼容** | 杂项只读兼容端点 | 低维护 |

*(注：`battle_plan_rw`、`app/core/main.py::POST /api/shell/kill` 与 `WRITABLE_PANEL["battle_plan"]` 已于 2026-11-25 清理退役。)*

---

## 四、V1 历史残留与已知债（供后续逐批清理）

1. **K 线底层共享耦合**：
   - `app/plugins/kline/frontend/legacy_modal.js` 仍通过根静态路由 `/legacy_root` 加载旧仓 `engine/web/kline_lc.js`、`kline_f10.js`、`kline_draw.js` 等脚本。
3. **跨主题色适配注意事项**：
   - `app/web/themes.css` 现已完全独立于 `engine/web/themes.css`，三套 Google Material 3 主题为 `dark`（黑夜模式·默认）、`light`（白天模式）、`eyecare`（护眼模式·暖纸低蓝光）。
   - 所有组件严禁写死 `#hex` 或 `rgb/rgba` 色值，必须消费语义 Token；`engine/web/kline_lc.js` 与 `valuation` 通过检测 `document.body` 背景亮度（阈值 `140`）自适应明暗，因此浅色/护眼主题背景色需保持高亮度（`light` `#f8fafd`、`eyecare` `#f3ede2`）。
4. **已知未修实机问题**：
   - `sector` 卡切到「概念」子页签时 `/api/p/sector/rank_recent?level=CONCEPT&days=80` 超时 504；
   - `kline` 弹窗切到「分时」子态时曾出现 `/api/intraday/null` 400 请求；
   - ~642px 窄窗口下 `kline` 弹窗同时展开列表和 F10 侧栏时中间区域重叠、`thermometer` 顶部 KPI 文本挤压；
   - `projects/panel-v2/` 根目录遗留历史 `_tmp*`、`_vis`、`_bump.py` 脚本与 `docs/` 下逾百份历史交接报告，后续可按周清理归档。
