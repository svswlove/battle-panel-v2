# 作战面板 v2（Battle Panel v2）

**A 股板块轮动、主线雷达、K 线复盘与交易纪律一体化本地工作台**

[![tests](https://github.com/svswlove/battle-panel-v2/actions/workflows/tests.yml/badge.svg)](https://github.com/svswlove/battle-panel-v2/actions/workflows/tests.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)
![Frontend Zero-Build ESM](https://img.shields.io/badge/Frontend-Native%20ESM%20%7C%20Zero%20Build-F7DF1E?logo=javascript&logoColor=black)
![License MIT](https://img.shields.io/badge/License-MIT-blue)

> **薄核 + 19 个业务插件**架构，原生 ES 模块零前端构建，**2300+ 项自动化测试**与双重 AST 架构守门。
>
> 定位：面向个人交易者的「盘后复盘 + 盘中看板 + 交易纪律」本地工作台——**不是通用券商行情终端，也不下真实实盘单**。内置纯标准库 `--demo` 演示数据工具，零外部依赖即可一键点亮全部界面。

---

## 界面一览

> 以下截图均由本仓库内置 `tools/mainline_engine.py --demo` 与 `tools/seed_demo.py` 生成的 **100% 合成演示数据** 渲染，不含任何实盘持仓或真实行情结论。

### 1. 0AMV 主线雷达 v3（主题赛道 · 五段生命周期 · 个股角色分层）

自动归并主题赛道卡片，提供**起势萌芽 / 主升发酵 / 良性回调 / 高位拥挤预警 / 精准避坑 C** 五段周期筛选、拥挤度预警灯、**U40 主龙 / `<40亿微盘` / 容量中军** 三档角色徽章，以及可展开的 L2/L3/核心概念与寄生概念折叠抽屉。

![0AMV 主线雷达 v3 演示界面](docs/images/01_mainline_v3.png)

### 2. K 线 v2 深度复盘工作台（单股 · 分屏 · 多股并列）

基于 Lightweight Charts v5 构建的零构建原生 ESM 图表引擎（28 个模块化文件，硬守门单文件 ≤ 600 行、零裸色值）：支持日线/周线/分时/多分钟周期、可自由开关副图指标与拖拽主副图比例、**右键拖选区间筹码分布（70% 价值区 + POC 高亮，锚定数据坐标随图平移）** 以及左侧完整划线工具箱。

- **单股模式**：K 线主图占据主导视野，搭配成交量与 MACD 副图及右键区间筹码，专注单票结构与筹码成本分布。

![K 线 v2 单股模式演示界面](docs/images/02a_kline_single.png)

- **分窗口模式（分屏联动）**：左侧日线 K 线与成交量/MACD、右上所属板块与标的概览、右下 241 分钟分时走势同屏联动。

![K 线 v2 分窗口模式演示界面](docs/images/02b_kline_split.png)

- **多股并列模式（多股同屏对比）**：支持 2×2 至 4×4 自定义网格、多周期同步缩放与一键切换自选池/选股池，高效横向比对同板块多只标的形态强弱。

![K 线 v2 多股并列模式演示界面](docs/images/02c_kline_compare.png)

### 3. 盘后复盘纸面与六格雷达（温度区 · 仓位闸门 · 价量资金共振）

将盘后温度、仓位闸门、多头家数占比与六格分类（持续吸金 / 冷门流入 / 强共振 / 共振流出 / 杠杆背离 / 涨停梯队）收束进纸面阅读视图与结构化表格。

![盘后复盘纸面与六格演示界面](docs/images/03_review_six.png)

### 4. 全链路四泳道动态运维拓扑（19 插件 × 7 数据域 × 41 契约产物）

实时聚合启动守护、后台任务与常驻进程、7 大数据域（41 份契约产物）与 19 个业务插件的健康状态，支持一键追踪故障因果波及链路。

![四泳道动态运维拓扑演示界面](docs/images/04_ops_topology.png)

---

## 核心特性

- **全链路开源 + 一键开箱前台启动**：
  - **一键体验与启动**：[`tools/start_panel.py`](tools/start_panel.py)（附 `start_panel.bat` / `start_panel.sh`）——单条命令即可 `--demo` 3 秒点亮全 19 插件零 503 演示，或在真实模式下前台统一托管 **Web 服务（内置 LiveQuoteHub）+ 盘中自动刷新 + 交易日 16:15 自动盘后更新链**，Ctrl+C 一键干净退出、零系统计划任务污染；
  - **完整开源指标与引擎**：AMV v9 死筹源有界递推核心（[`tools/amv_engine.py`](tools/amv_engine.py)）、**0AMV 主线雷达 v3 完整版**（[`tools/mainline_v3.py`](tools/mainline_v3.py)，缺 `numpy/pandas` 时自动回退纯标准库 [`tools/mainline_engine.py`](tools/mainline_engine.py)）、全 A 日线与流通股本（[`tools/data_sources/build_kline.py`](tools/data_sources/build_kline.py)）、恐慌广度（[`tools/data_sources/build_panic_breadth.py`](tools/data_sources/build_panic_breadth.py)）、HCL 高切低（[`tools/data_sources/build_hcl.py`](tools/data_sources/build_hcl.py)）、开源六维打分（[`tools/score_engine.py`](tools/score_engine.py)）以及公用版经典规则选股引擎与自定义公式插槽（[`tools/selection_engine.py`](tools/selection_engine.py) + [`tools/selection_public_core.py`](tools/selection_public_core.py)，同日互斥去重、0 绿砖，支持一键复制外部 Agent 提示词导入自定义策略，详见 [`docs/SELECTION_SLOT_GUIDE.md`](docs/SELECTION_SLOT_GUIDE.md)）。
- **K 线 v2 复盘引擎**：全量原生 ES 模块 + M3 语义 CSS 变量，零打包即改即刷；内置右键区间筹码、划线持久化、分屏/并列对比、个股评分条与右侧信息抽屉。
- **统一盘中实时叠加中枢**：[`app/core/live_quotes.py`](app/core/live_quotes.py)（`LiveQuoteHub` 单连接中枢）+ 五态交易时钟 + [`app/shared/live_overlay.py`](app/shared/live_overlay.py) 跨插件叠加，消除盘中及 15:00–16:40 盘后固化过渡期的 T-1 回退问题。
- **数据口径唯一性与优雅降级**：
  - **一个指标一个 owner**：产物归生产方，消费插件统一经 `PluginContext` 读取，不跨目录直连、不静默重算；
  - **缺数据就标缺**：无外部数据时 19 个插件仍可健康挂载，缺失端点如实返回 503/空态，零 500 崩溃；
  - **双重 AST 架构守门**：加载期 + pytest 拦截插件越权导入 `app.core.*`、篡改 `sys.path`、直连数据库/行情源或追踪运行数据目录。

---

## 系统架构

```mermaid
flowchart LR
    UI["浏览器原生 ESM 壳 (app/web/)\n暗黑/白天/护眼 · 悬停预览 · 动效"] <-->|"REST / JSON"| CORE["FastAPI 薄核 (app/core/)\nPluginContext · LiveQuoteHub · TradeClock · Prewarm"]
    CORE --> PLUGINS["19 个隔离业务插件 (app/plugins/*)\nplugin.json + backend.py + frontend.js + tests/"]
    PLUGINS -->|"白名单只读 ctx.panel_json / ctx.db_read / ctx.lib"| DATA["只读数据层 (<WS>/data/)\nSQLite 基础库 + 41 份契约 JSON"]
    DEMO["公开仓纯标准库工具 (tools/)\nmainline_engine.py · seed_demo.py · score_engine.py"] -.->|"--demo / --data-dir 隔离落盘"| DATA
```

### 目录结构

```text
app/
  core/          薄核总线与只读门面（main / paths / contract / live_quotes / quotes / feed / prewarm / trade_clock / notify）
  plugins/       19 个业务插件，每目录四件套：plugin.json + backend.py(+root_routes.py) + frontend.js + tests/
  shared/        跨插件纯只读辅助（live_overlay / holdings / plugin_kit）
  web/           零构建静态壳（shell.html / shell.js / shell_nav.js / shell_hover_card.js / shell_fx.js / themes.css）
  lib/           随包口径纯函数库（amv_contrib / amv_regime / amv_struct_tag / panel_scores / indicators / panic_breadth）
config/          panel_artifacts.json（41 份数据产物契约清单）
docs/            契约文档、架构图与 DEMO 截图（docs/images/）
tools/           公开仓工具链（amv_engine.py / mainline_v3.py / mainline_engine.py / live_collector.py / daily_update.py / seed_demo.py / score_engine.py / data_sources/*）
```

### 19 个业务插件一览

| 域 | 核心能力 | 插件（共 19 个） |
|---|---|---|
| **板块与主线** | 0AMV 主线雷达 v3、资金异动、网格/四象限、成员贡献与分钟轨迹 | `sector` `amv` |
| **K 线与估值** | K 线 v2（区间筹码/划线/多周期/并列对比）、F10、个股估值 | `kline` `valuation` |
| **选股与打分** | 盘后/盘中选股与 ETF 筛选、六维打分（纯后端数据插件） | `selection` `score` |
| **复盘与模拟盘** | 每日复盘纸面/MD 渲染、盘后六格、模拟交易账本与撮合、仪表盘 | `review` `paper` `dashboard` |
| **纪律与运维** | 条件预警（不下单）、盘中监控、事件台账、四泳道动态运维拓扑 | `alert` `intraday` `event` `ops` |
| **自选与资讯** | 自选池分组/关键位/实时徽标、概念知识库、只读按需快讯 | `watchlist` `concept` `news` |
| **市场情绪** | 市场温度计（880008）、情绪打分（纯后端）、大霄观测 | `thermometer` `emotion` `daxiao` |

---

## 快速开始

### 方式 0：Windows 绿色桌面版开箱（推荐新手 · 零 Python 安装）

不想折腾 Python 环境？前往仓库 **Releases** 下载 `BattlePanel-Portable-win64.zip`（内置便携 Python 3.12 + 独立暗色 WebView2 桌面窗口 + 托盘管家 + 1.5MB 一键热更新），解压到非系统盘目录后双击 `BattlePanel.exe` 即可按 `/setup` 引导 3 秒体验 DEMO 或接入真实数据。

👉 详细图文步骤（SmartScreen 放行、同花顺扶摇 API Key 配置、90/128 口径防串味、离线补丁导入与脱敏排障卡）请见 **[`docs/PORTABLE_GUIDE.md`](docs/PORTABLE_GUIDE.md)**。

---

### 源码运行（开发者 / 自定义环境）

需要 **Python 3.12+**（本地已验证 Python 3.14）。

```bash
pip install -r requirements.txt
```

### 方式 A：零数据一键体验完整 DEMO（3 秒点亮全 19 插件）

无需任何外部数据库或行情客户端，单条命令自动生成隔离 DEMO 工作区、启动面板并打开浏览器：

```powershell
python tools/start_panel.py --demo
```

### 方式 B：真实行情一键开箱（含盘中刷新 + 盘后自动更新）

```powershell
pip install -r requirements-full.txt          # 含 eltdx + numpy + pandas（启用完整 0AMV 主线雷达 v3）
python tools/start_panel.py --init            # 首次自动拉取全链路数据并启动（后续直接 python tools/start_panel.py）
```

> 单前台窗口协同托管 Web 服务 + 交易时段 60s 盘中刷新 + 交易日 16:15 自动盘后更新链；Ctrl+C 优雅关闭全部子任务，不向系统写入计划任务或隐藏守护进程。

（如需手动分步调试 DEMO 工作区，也可继续单独运行 `tools/seed_demo.py`：）

```powershell
# 1. 生成全 19 插件 DEMO 演示目录（默认隔离在系统临时目录，绝不碰生产数据）
$demo = Join-Path $env:TEMP "panel_v2_demo"
python tools/seed_demo.py --out $demo

# 2. 指向演示目录启动面板并打开浏览器
$env:PANEL_V2_WS = $demo
$env:PANEL_V2_DATA_DIR = Join-Path $demo "data"
$env:PANEL_V2_OUT_DIR = Join-Path $demo "data\panel_v2"
$env:PANEL_V2_PAPER_DIR = Join-Path $demo "data\panel_v2\paper"
python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8811
# 浏览器打开 http://127.0.0.1:8811/v2/
```

### 方式 C：空壳启动或接入自有基础数据

```bash
# 空数据目录起壳（19 个插件均可加载，缺数据端点返回 503/空态，零崩溃）
python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8810
# Windows 也可直接运行 .\run.ps1
```

若已具备符合 [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) 结构的本地 SQLite 基础库，可直接运行随仓开源的完整生产版主线引擎（需 `numpy` + `pandas`；极简纯标准库环境可改用兜底版 `tools/mainline_engine.py`）：

```bash
# 完整生产口径（推荐，默认写入 <data_dir>/panel/amv_mainline_v3_latest.json，可用 --out 指定路径）
python tools/mainline_v3.py --data-dir /path/to/your_data

# 无 numpy/pandas 时的纯标准库轻量兜底版
python tools/mainline_engine.py --data-dir /path/to/your_data --out /path/to/output_dir
```

### 环境变量

| 变量 | 含义 | 默认值 |
|---|---|---|
| `PANEL_V2_WS` | 工作区根目录（外部 `data/` 所在） | 项目上溯两级 |
| `PANEL_V2_DATA_DIR` | 只读数据目录 | `<WS>/data` |
| `PANEL_V2_OUT_DIR` | 面板运行产物/缓存/心跳根目录 | `<WS>/data/panel_v2` |
| `PANEL_V2_PAPER_DIR` | 模拟交易账本目录 | `<WS>/data/panel_v2/paper` |
| `PANEL_V2_PLUGINS` | 插件目录 | `app/plugins` |
| `PANEL_KLINE_LOCAL` | `1` 时日线优先读本地 `track_pool.db` | `0` |
| `PANEL_V2_LIVE_QUOTES` | `1` 时启用盘中 `LiveQuoteHub`（需可选 `eltdx`） | 按需启用 |

---

## 数据层与开源边界

**本公开仓库仅包含代码与演示工具，项目树内零运行数据、零私有策略参数与零实盘账本。**

| 数据类 | 位置 | 说明 |
|---|---|---|
| 契约快照 JSON | `<WS>/data/panel/*.json` | 主线雷达 v3、复盘六格、自选池、选股快照、预警待办、运维状态等（共 41 份契约定义于 `config/panel_artifacts.json`） |
| 基础 SQLite 库 | `<WS>/data/*.db` | `amv_board.db`、`ths_board.db`、`ths_index.db`、`track_pool.db`、`buy_signal.db` |
| 知识库 Markdown | `<WS>/夏天-activity/`（可自定义） | 每日复盘与概念追踪目录，复盘/概念页按需只读渲染 |
| 面板自产与模拟盘 | `<WS>/data/panel_v2/` | 温度计、大霄、F10/实时缓存、`paper/` 模拟账本 |

---

## 测试、架构守门与脱敏检查

```bash
# 全仓 Python 测试（与 GitHub Actions CI 一致）
python -m pytest app tools -q

# 公开仓路径脱敏扫描（统计模式，加 --apply 执行清理）
python tools/sanitize_paths.py
```

- **AST 架构守门**：`app/tests/test_arch_guard.py` 与 `app/core/contract.py::load_plugin()` 双重拦截插件越权导入、修改 `sys.path`、直连库/行情源及 git 追踪运行数据目录，棘轮基线已清零。
- **前端 ESM 与契约守门**：`app/tests/test_fe_esm_syntax.py`、`app/plugins/kline/tests/test_kline_v2_contract.py`、`tools/test_mainline_engine.py`、`tools/shadow_check.py`。

---

## 文档导航

| 文档 | 说明 |
|---|---|
| [`docs/PORTABLE_GUIDE.md`](docs/PORTABLE_GUIDE.md) | Windows 绿色桌面版开箱指南（下载、SmartScreen、同花顺 Key、热更新与排障） |
| [`docs/PROJECT_MAP.md`](docs/PROJECT_MAP.md) | 项目全景图与插件维护清单 |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | 插件总线与 `PluginContext` 契约 |
| [`docs/UNIFIED_LIVE_QUOTES_ARCH.md`](docs/UNIFIED_LIVE_QUOTES_ARCH.md) | 统一盘中实时行情中枢架构设计 |
| [`docs/DATA_CONTRACT.md`](docs/DATA_CONTRACT.md) | 复盘六格数据形状与约束 |
| [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) | 数据来源与自备库补齐方式 |
| [`docs/CONTENT_SPEC.md`](docs/CONTENT_SPEC.md) | 复盘 MD 与概念知识库格式规范 |
| [`themes/README.md`](themes/README.md) | 主题工坊子项目 3 分钟上手与 `.zip` 导入指南 |
| [`themes/SPEC.md`](themes/SPEC.md) | 主题系统 v2 正式规范（7 大模块预设 + K 线联动 + 新页面合规契约） |

---

## 许可与免责声明

- 开源协议：[MIT License](LICENSE)。
- **不构成任何投资建议**：本项目仅作为个人行情展示、复盘整理与交易纪律辅助工具，所有投资决策、收益与风险均由使用者自行承担。
