# 作战面板 v2（panel-v2）项目全景梳理与维护手册

> 更新日期：2026-12-05 ｜ 服务端口：`http://127.0.0.1:8810/v2/` ｜ 核心版本：`0.3.2`（2026-12-05 产物契约派生白名单）
> 定位：项目树只留代码；换一台电脑能起；改一个域只动一个目录。

---

## 一、项目架构与当前定位

1. **最终架构形态**：`panel-v2` 采用「**薄核总线 + 20 个自包含域插件 + 原生 ES 模块零构建**」架构。所有 5 个历史 `compat*` 兼容插件已在批 4 按域吸收进业务插件（通过 `manifest.backend.root_entry` 在同插件内同时挂载 `/api/p/<id>/*` 与 `/api/*`），外部 `/api/**` 路由集与响应结构相对 `docs/baseline/` 100% 等价。
2. **运行边界**：
   - QMT 实盘自动下单已退役，面板定位为：**A 股盘后/盘中行情看板 + 交易纪律条件预警 + 本地模拟盘账本工作台**（`kill_switch` 仅保留只读状态展示）。
   - **唯一数据根**：运行产物、缓存与模拟盘账本统一外置在工作区 `<WS>/data/panel_v2/`（`PANEL_V2_OUT_DIR`）与 `<WS>/data/panel_v2/paper/`（`PANEL_V2_PAPER_DIR`），项目目录内零运行数据。
   - **双重架构守门**：`app/core/contract.py::load_plugin()` 在加载插件前强制执行 AST 扫描（与 `app/tests/test_arch_guard.py` 同源），存量棘轮已清零（`tools/arch_guard_baseline.json` 为空）。

---

## 二、分层目录速查

```text
projects/panel-v2/
├── app/
│   ├── core/                # 薄核总线与只读门面（main / paths / contract / _file_io / quotes / feed / prewarm / trade_clock / amvlive / notify）
│   ├── lib/                 # 随包口径纯函数库 & VENDOR.json 校验记录
│   ├── plugins/             # 20 个自包含业务插件（无 compat*，paper 引擎/broker/orders/state 已下沉至 plugins/paper/）
│   ├── web/                 # v2 独立静态外壳（themes.css / shell.html / shell.css / shell.js / v2_note*.js / legacy/shell.html）
│   └── tests/               # 跨插件契约、AST 架构守门、挂载守卫、缓存与标注测试
├── tools/
│   ├── daxiao/              # 大霄生产脚本（jzz_build.py, jzz_macro.py, eltdx_data.py）
│   ├── review/              # 六格生产与对账（review_six_build.py, review_six_reconcile.py）
│   ├── sector/              # 板块差异比对（diff_sector.py）
│   ├── market_temp/         # 880008 点位等市场温度脚本（index_880008_daily.py 等）
│   ├── emotion/             # 情绪证据导出（build_emotion_evidence.py）
│   ├── common/              # 名称表与拼音索引（build_stock_names.py, build_pinyin_index.py）
│   ├── data_sources/        # 独立取数适配器（eltdx / THS）
│   ├── score/               # 个股六维打分引擎
│   ├── schedule/            # 计划任务脚手架
│   └── *.py / *.ps1         # 门禁（cutover_gate / shadow_check / check_panel_consistency / ops_runner / restart_8810 等）
├── requirements.txt         # 基于 3.14.6 实测环境精确钉版本
└── docs/                    # 有效契约、一致性报告、基线快照(baseline/) 与历史归档(archive/)
```

---

## 三、20 个业务插件全景清单

> 图例：`mount=plugin` 挂载 `/api/p/<id>/...`；`mount=root` 直接挂 `/api/...`；声明 `root_entry` 的插件同时挂载两者。

### A. 侧栏导航主界面（13 个侧栏页签）

| 插件 ID | 中文名 | 挂载 | 侧栏序 | 核心职责与归位情况 |
|---|---|---|---|---|
| `dashboard` | 仪表盘 | `plugin` + `root_entry` | #1 (`5`) | 看门狗健康摘要、三道门、全局搜索、壳状态、`/{name}.json` 让路通配 |
| `sector` | 板块 | `plugin` + `root_entry` | #2 (`10`) | 板块树/排名/结构/贡献/分钟轨迹及原 `compat_sector`/`compat_misc` 板块根路由 |
| `intraday` | 盘中 | `plugin` | #3 (`15`) | 盘中广度、分钟轨迹、审计流水 |
| `event` | 事件 | `plugin` | #4 (`17`) | 纵向事件台账时间轴（只读 `夏天-activity/事件台账/`） |
| `alert` | 预警 | `plugin` + `root_entry` | #5 (`40`) | 交易纪律条件提醒与旧兼容预警根路由；已解耦 `engine` 依赖与旧写通道 |
| `watchlist` | 自选池 | `plugin` + `root_entry` | #6 (`50`) | 自选股/板块分组管理与 `/api/watchlist/*` 读写根路由（20s 轮询） |
| `concept` | 概念 | `root` | #7 (`55`) | 概念追踪总表与概念详情（`/api/concept.json`） |
| `selection` | 选股 | `root` + 域聚合 | #8 (`55`) | 盘后快照与盘中筛选，已完整吸收 `/api/selection*` 数据与偏好写端点 |
| `review` | 复盘 | `root` | #9 (`60`) | 每日复盘 MD + 六格摘要 + 已收编随包的 `frontend/vendor/review_chart.js`；纸面读新账本 `<OUT_DIR>/paper/` |
| `ops` | 后台 | `root` | #10 (`70`) | 运维看板、UI 批注、恐慌计算（`panic_calc.py`）与受控旧仓桥接（`ops_run.py` -> `tools/ops_runner.py`） |
| `thermometer` | 情绪温度计 | `plugin` + `root_entry` | #11 (`74`) | 四维情绪温度、880008 全 A 点位、`breadth_880.json`/`temperature_latest.json` 及经 `ctx.quotes` 降级取资金流 |
| `valuation` | 估值 | `plugin` | #12 (`75`) | 内嵌独立静态估值看板 `/peg/` |
| `daxiao` | 大霄观测 | `plugin` | #13 (`76`) | 四分支观测页，由 `tools/daxiao/jzz_build.py` 盘后产出 |

### B. 底座服务、全球弹窗与非侧栏单卡（7 个）

| 插件 ID | 中文名 | 挂载 | 职责与归位情况 |
|---|---|---|---|
| `kline` | K 线 | `plugin` + `root_entry` | 全局 K 线弹窗 + 日/周/分时/五档/筹码/逐笔/F10 全部根路由；随包前端（`frontend/`）；无 `sys.path` 篡改 |
| `paper` | 模拟交易 | `root` | 完整内化原 `app/core/paper/`（撮合/委托/条件单/状态/信号），原子写经 `core._file_io` 转口，独立 `app/cond_watch_v2.py` 同步支持 |
| `amv` | 活跃市值 | `plugin` + `root_entry` | 全站口径校验及 `/api/amv_*`、`/api/stock_amv/*`、`/api/amv_research` 等根路由 |
| `score` | 个股打分 | `plugin` | 六维打分结果消费与单卡 `score.main` |
| `emotion` | 情绪打分 | `plugin` | 基于 `track_pool.db` 的六因子情绪分数与单卡 `emotion.main` |
| `state_tree` | 多空状态树 | `plugin` | 多空判定状态树与单卡 `state_tree.main` |
| `news` | 消息 | `plugin` | 只读 `news.db`，经 `ingest.py` + `ctx.run_subprocess("news_ingest")` 按需拉取 |

---

## 四、剩余已知关注点

1. `sector` 卡切到「概念」子页签且无前置缓存时，`/api/p/sector/rank_recent?level=CONCEPT&days=80` 需关注查询耗时；
2. 窄屏（~642px）同时展开列表与 F10 侧栏时存在布局紧凑度优化空间；
3. 外部重运行数据（`track_pool.db`、`amv_board.db`、`夏天-activity/` 等）按数据原则独立维护，不随仓库代码分发。
