# 作战面板 v2 · A 股复盘与交易纪律工作台

[![tests](https://github.com/svswlove/battle-panel-v2/actions/workflows/tests.yml/badge.svg)](https://github.com/svswlove/battle-panel-v2/actions/workflows/tests.yml)

> A 股板块轮动、选股、K 线、复盘、预警的一体化面板。**薄核 + 插件**架构，**20 个业务插件**各管一块，口径只有一份实现。
>
> 定位：给个人交易者用的「看板 + 纪律工具」，不是通用行情终端，也不下真实实盘单。

## 这是什么

一个跑在浏览器里的本地工作台（`127.0.0.1:8810`），把盘后到盘中的判断串成一条线：

| 域 | 看什么 | 插件（共 20 个） |
|---|---|---|
| 板块 | 板块树/排名/贡献分解/结构标签/分钟轨迹（含根兼容路由） | `sector` |
| 选股 | 盘后快照 + 盘中刷新、筛选偏好、买点信号 | `selection` |
| 个股 | 日线/分钟/周线 K 线、F10、筹码（L2）、多空状态树、估值 | `kline` `state_tree` `valuation` |
| 复盘 | 每日复盘 MD 渲染、图表组件、六格摘要、模拟交易账本与撮合引擎 | `review` `paper` `dashboard` |
| 纪律 | 预警条件单（不下单）、盘中监控、事件台账、运维健康 | `alert` `intraday` `event` `ops` |
| 自选 | 自选池/分组/富化徽标/关键位（含根读写路由） | `watchlist` |
| 消息 | 只读按需快讯视图（我的票/可交易/全部/未分类） | `news` |
| 其他 | 市场温度计、情绪打分、AMV 活跃市值、个股六维打分、概念知识库、大霄观测 | `thermometer` `emotion` `amv` `score` `concept` `daxiao` |

> 注：原 `compat`、`compat_kline`、`compat_sector`、`compat_watchlist`、`compat_misc` 五个兼容插件已按域吸收进对应业务插件（经 `backend.root_entry` 暴露 `/api/*` 根路由）；`battle_plan_rw` 与急停写入口已退役。

数据口径原则：

- **一个指标一个 owner**：产物归生产插件，消费方经 core 读，不重算、不跨目录直连；
- **缺数据就标缺**：宁可 503/空态「数据不可用」，也不编造或用近似值迁就；
- **插件只经 `ctx` 摸数据**：禁止自连数据库、自连行情源、修改 `sys.path` 或跨插件 `import`（`load_plugin()` 加载期 AST 硬守门）。

## 架构

```text
app/
  core/        薄核总线与只读门面（main / paths / contract / _file_io / quotes / feed / prewarm / trade_clock / amvlive / notify）
  plugins/     20 个业务插件，每目录一套 plugin.json + backend.py(+root_routes.py) + frontend.js + tests/（paper 引擎已完全归位）
  web/         独立静态壳 shell.html / shell.js / shell.css / themes.css / legacy/shell.html
  lib/         随包口径纯函数库（amv_regime / indicators / l2_mf / amv_state_tree / panic_breadth + VENDOR.json）
docs/          有效契约与运维文档（历史交接件归档在 docs/archive/，基线冻结在 docs/baseline/）
tools/         域生产脚本（daxiao/ review/ sector/ market_temp/ emotion/ common/ data_sources/ score/ schedule/）与门禁工具
```

插件通过 `PluginContext` 拿数据，读写与子进程全部走白名单（`app/core/paths.py`）：

```python
ctx.panel_json("watchlist")          # 只读生产 JSON（白名单内）
ctx.db_read("amv_board.db")          # 只读 SQLite（白名单内，query_only=ON）
ctx.lib("amv_regime").sma            # 口径纯函数库
ctx.run_subprocess("review_six_build") # 受控白名单子进程
```

单插件加载失败不影响整站：core 记录错误并跳过，其余插件照常挂载。

## 快速开始

需要 Python 3.12+（本地运行环境为 3.14.6）。

```bash
pip install -r requirements.txt
python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8810
# 打开 http://127.0.0.1:8810/v2/
```

Windows 也可以直接 `.\run.ps1`。

环境变量：

| 变量 | 含义 | 默认 |
|---|---|---|
| `PANEL_V2_WS` | 工作区根（`data/`、`engine/`、`夏天-activity/` 所在） | 项目上溯两级 |
| `PANEL_V2_DATA_DIR` | 只读生产数据目录 | `<WS>/data` |
| `PANEL_V2_OUT_DIR` | 面板运行产物/缓存/心跳根目录 | `<WS>/data/panel_v2` |
| `PANEL_V2_PAPER_DIR` | 模拟交易唯一账本目录 | `<WS>/data/panel_v2/paper` |
| `PANEL_V2_PLUGINS` | 插件目录 | `app/plugins` |

## 数据层：需要自备（重要）

**本仓库只含代码，项目树内零运行数据与产物。** 完整数据需工作区外部 `<WS>/data/` 配合：

| 数据 | 位置 | 说明 |
|---|---|---|
| 生产快照 JSON | `<WS>/data/panel/*.json` | 自选池、选股快照、预警、AMV 实时快照等 |
| 板块/行情库 | `<WS>/data/*.db` | `amv_board.db`、`ths_board.db`、`ths_index.db`、`track_pool.db`、`buy_signal.db` |
| 知识库 | `<WS>/夏天-activity/概念追踪/`、`每日复盘/` | Markdown 目录，复盘页按需渲染 |
| 面板自产与模拟盘 | `<WS>/data/panel_v2/` | 大霄、温度计、F10 缓存、消息抓取日志、`paper/` 新账本 |
| 行情客户端 | `eltdx`（可选依赖） | 盘中快照/分钟线/F10；不可用则留空或降级 |

**空目录起壳也能跑**：无上述外部数据时，20 个插件仍可全部健康加载，界面与导航可正常打开，缺数据端点如实返回 503/空态，零 500 崩溃。

### 让面板有数据

| 想干什么 | 怎么做 |
|---|---|
| 先看演示数据 | `python tools/seed_demo.py` |
| 跑六格复盘摘要 | `python tools/review/review_six_build.py --date YYYY-MM-DD` |
| 每日更新 | 跑 `tools/data_sources/` 下的取数脚本后再跑六格/大霄/温度计脚本 |

### 侧边栏入口

打开 `http://127.0.0.1:8810/v2/` 后，左侧竖排工具按钮为：

- **搜索**：股票 / ETF / 板块模糊检索
- **标注清单**：页面批注（由 `ops` 持久化到 `<WS>/data/panel_v2/backups/ui_notes/` 及对应后端存储）
- **设置**：引擎状态灯 / 主题（dark/light/eyecare）/ 字号 / 服务重启与只读急停状态

### 文档地图

| 文档 | 讲什么 |
|---|---|
| `docs/PROJECT_MAP.md` | 项目全景图与 20 插件维护清单 |
| `docs/CONTRACT.md` | 插件总线契约 |
| `docs/DATA_CONTRACT.md` | 六格数据形状与约束 |
| `docs/DATA_SOURCES.md` | 数据来源与补齐方式 |
| `docs/CONTENT_SPEC.md` | 复盘 MD 与概念知识库格式规范 |
| `docs/review_six_contract.md` | 六格口径定义与阈值 |

## 消息页（`news` 插件）

- 数据源：只读 `data/news/news.db`（由独立仓库 `projects/news-events` 采集）与 `data/panel/focus_levels.json`。
- 触发方式：原常驻线程 `app/core/news_scheduler.py` 已退役归档至 `docs/archive/retired_code/news_scheduler.py`；当前由 `app/plugins/news/ingest.py` 通过 `ctx.run_subprocess("news_ingest")` 承接页面兜底（落后 75 分钟触发一次）与手动「立即抓取」（60 秒冷却），日志落 `<WS>/data/panel_v2/logs/news_ingest.log`。

## 测试与架构守门

```bash
python -m pytest app tools -q
```

- 全量测试覆盖 `app/tests`、`app/core/tests`、`app/plugins/*/tests`、`app/lib` 与 `tools/`，CI 与本地统一入口。
- `app/tests/test_arch_guard.py` + `app/core/contract.py::load_plugin()` 构成运行期 + pytest 双重 AST 架构守门，拦截插件越权 `import app.core.*`、`sys.path` 篡改、跨插件目录读取、直连库/行情源以及仓库追踪 `data/` / `_vis/`；棘轮基线已清零（`tools/arch_guard_baseline.json` 为空）。
- `tools/shadow_check.py` 与 `tools/cutover_gate.py` 按 `docs/baseline/` 冻结基线硬拦截路由与顶层字段回退及插件写代码。

## 目录与约定

- 插件四件套：`plugin.json` + `backend.py`（`register(ctx)`，可选 `root_entry` 挂 `/api/*`）+ `frontend.js` + `tests/`。
- 前端零构建：原生 ES 模块 + M3 语义 CSS 变量，改完刷新即生效；K 线与复盘图表静态资源已随包收敛在 `app/plugins/kline/frontend/` 与 `app/plugins/review/frontend/vendor/`。
- 桌面外壳 `shell/` 是 .NET + WebView2，可选，不影响网页端使用。

## 许可

MIT，见 `LICENSE`。

**不构成投资建议。** 本项目是行情展示与纪律工具，收益与风险都由使用者自己承担。
