<div align="center">

# BattlePanel v2 · 作战面板

**面向 A 股研究、盘中观测与规则化模拟训练的本地优先智能作战终端**

*Local-first A-share trading & research terminal with cross-chart linkage, rule-accurate replay dojo, and zero-pollution AI companions.*

[![tests](https://github.com/svswlove/battle-panel-v2/actions/workflows/tests.yml/badge.svg)](https://github.com/svswlove/battle-panel-v2/actions/workflows/tests.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)
![Frontend Zero-Build ESM](https://img.shields.io/badge/Frontend-Native%20ESM%20%7C%20Zero%20Build-F7DF1E?logo=javascript&logoColor=black)
![Plugins 25](https://img.shields.io/badge/Plugins-25%20Isolated%20Modules-0F172A)
![License MIT](https://img.shields.io/badge/License-MIT-blue)

[核心能力](#核心能力矩阵) · [界面预览](#界面一览) · [系统架构](#系统架构) · [快速开始](#快速开始) · [交流社群](#社区与交流)

</div>

> **定位与边界**：把实时盘面结构、板块演化、历史盲测道场与多席位 AI 伙伴收拢进同一张本地工作台——**确定性计算归代码，大模型只做研判与交互**，不是通用券商行情终端，也不下真实实盘单。内置纯标准库 `--demo` 演示数据工具，零外部依赖即可 3 秒点亮界面。

---

## 核心能力矩阵

| 模块 | 核心能力 | 解决的实战问题 |
|---|---|---|
| **实时页面与联动看盘** | 统一 `LiveQuoteHub` 盘中实时叠加、多指数/分时/K 线跨图联动、分屏与多股并列对比 | 消除多窗口切换损耗，避免盘中与盘后过渡期 T-1 回退 |
| **板块与概念** | 0AMV 主线雷达 v3（五段生命周期）、梯队结构、风格四象限、概念知识库与成员贡献 | 从孤立涨跌转向主线演化、身位层级与轮动节奏 |
| **估值与选股** | 多维评分、公用规则选股与自定义公式插槽、个股 F10/估值与 ETF 穿透联动 | 将散落的估值与筛选维度收敛为可复核、可扩展的研究视图 |
| **模拟道场（Sim / Arena）** | A 股 T+1 / 涨跌停真实规则撮合、经典历史战役回放与防前视双盲训练 | 在无后视镜偏差、不透支实盘资金的前提下磨炼执行纪律 |
| **AI 伙伴** | 多席位桌宠常驻、零污染独立 Skill 目录与渐进式场景路由、拖拽投喂与跨会话无损接续 | 按交易场景隔离规则与语境，告别长提示词串味与上下文污染 |
| **盘中实时事件** | 盘中异动与快讯流聚合、两层同源事件折叠与噪音清洗 | 合并重复播报，保留首次触发与关键增量变化 |
| **龙队提示与穿透率** | 多指数穿透率零轴归零横比、顶部共用联动日期指示器、盘中异动与核心 ETF 观测 | 减少画布遮挡，直观对比大资金承接力度与跨指数相对偏离 |
| **后台运维与主题工坊** | 四泳道动态运维拓扑、插件化健康监控；多套预设主题（含星河巡礼粒子与彩蛋）与 `.zip` 主题包导入 | 兼顾长时间盯盘舒适度、视觉辨识度与全链路可观测性 |

---

## 重点特性一览

### 1. 实时页面与 K 线 v2 深度联动
- **统一盘中实时叠加中枢**：[`app/core/live_quotes.py`](app/core/live_quotes.py)（`LiveQuoteHub` 单连接中枢）+ 五态交易时钟 + [`app/shared/live_overlay.py`](app/shared/live_overlay.py) 跨插件叠加，消除盘中及 15:00–16:40 盘后固化过渡期的 T-1 回退问题。
- **K 线 v2 零构建引擎**：基于 Lightweight Charts v5 构建的原生 ES 模块图表（硬守门单文件 ≤ 600 行、零裸色值），支持单股 / 分屏联动 / 多股并列（2×2 至 4×4）、**右键拖选区间筹码分布（70% 价值区 + POC）** 与左侧完整划线工具箱。

### 2. 板块与概念
- **0AMV 主线雷达 v3**：自动归并主题赛道卡片，提供**起势萌芽 / 主升发酵 / 良性回调 / 高位拥挤预警 / 精准避坑 C** 五段周期筛选、拥挤度预警灯、**U40 主龙 / `<40亿微盘` / 容量中军** 三档角色徽章，以及可展开的 L2/L3/核心概念与寄生概念抽屉。
- 串联行业/概念知识库、风格四象限与分钟级板块轨迹，便于定位趋势核心与轮动切换。

### 3. 估值与选股
- 整合开源六维打分（[`tools/score_engine.py`](tools/score_engine.py)）、公用版规则选股引擎与自定义公式插槽（[`tools/selection_engine.py`](tools/selection_engine.py) + [`tools/selection_public_core.py`](tools/selection_public_core.py)，详见 [`docs/SELECTION_SLOT_GUIDE.md`](docs/SELECTION_SLOT_GUIDE.md)），打通个股估值、F10 与 ETF 筛选联动。

### 4. 模拟道场（`sim`）
- 贴近 A 股制度的模拟撮合与风控约束（T+1、涨跌停限制等），支持经典历史战役回放与防前视（anti-lookahead）双盲训练模式。
- 操作轨迹、持仓与复盘记录完全隔离于生产数据之外，适合日常盘感训练与纪律核对。

### 5. AI 伙伴（`agent_arena`）
- **多席位桌面陪伴**：多个 AI 伙伴席位以轻量桌面形象常驻，按真实运行状态实时切换反馈，支持独立启停与拖拽投喂（股票 / 板块 / 指数 / 文本片段）。
- **零污染独立 Skill 目录**：每个席位拥有独立 Skill 配置与渐进式路由入口，按日常伴盘、实盘竞技、战役回放与盘后复盘按需载入规则，避免考场口径污染日常对话。
- **跨会话接续与钉选回复卡**：支持会话绑定保护、回复结果回收与固定回复卡片展示，切换页面或跨会话重启不中断语境。

### 6. 盘中实时事件（同源折叠）
- 汇总盘中异动与快讯信息流，通过两层同源事件折叠机制合并重复播报，保留原始条数与关键时间线，降低高频刷屏噪音。

### 7. 龙队盘中操作提示与多指数穿透率
- 多指数穿透率联动矩阵支持**零轴归零横向对比**（零轴对齐模式下左轴直接从 `0.0%` 起算，免去心算差值），并配备**顶部共用联动日期指示器**，大幅减少悬停浮层对画布的遮挡。
- 配合盘中异动观测与核心 ETF 追踪，提供直观的盘中结构与承接参照。

### 8. 酷炫后台与主题工坊
- **四泳道动态运维拓扑**：实时聚合后台任务、数据域契约产物与业务插件健康状态，一键追踪故障波及链路。
- **主题工坊（`themes/`）**：统一语义 CSS 变量驱动，支持琉璃暗夜、晴雪丝绸、松烟暖纸及**星河巡礼**（内置加速度响应粒子拖尾与彩蛋记录持久化）等预设，并支持 `.zip` 主题包一键导入。详见 [`themes/README.md`](themes/README.md)。

---

## 界面一览

> 以下现有截图均由仓库内置 `tools/mainline_engine.py --demo` 与 `tools/seed_demo.py` 生成的 **100% 合成演示数据** 渲染，不含任何实盘持仓或真实行情结论。

### 1. 0AMV 主线雷达 v3（主题赛道 · 五段生命周期 · 个股角色分层）

![0AMV 主线雷达 v3 演示界面](docs/images/01_mainline_v3.png)

### 2. K 线 v2 深度复盘工作台（单股 · 分屏 · 多股并列）

- **单股模式**：K 线主图 + 成交量/MACD 副图 + 右键区间筹码分布。

![K 线 v2 单股模式演示界面](docs/images/02a_kline_single.png)

- **分窗口模式（分屏联动）**：日线 K 线、所属板块概览与 241 分钟分时同屏联动。

![K 线 v2 分窗口模式演示界面](docs/images/02b_kline_split.png)

- **多股并列模式（多股同屏对比）**：2×2 至 4×4 自定义网格、多周期同步缩放。

![K 线 v2 多股并列模式演示界面](docs/images/02c_kline_compare.png)

### 3. 盘后复盘纸面与六格雷达（温度区 · 仓位闸门 · 价量资金共振）

![盘后复盘纸面与六格演示界面](docs/images/03_review_six.png)

### 4. 全链路四泳道动态运维拓扑（插件 × 数据域 × 契约产物）

![四泳道动态运维拓扑演示界面](docs/images/04_ops_topology.png)

<!-- 可选补充展示槽位：保存对应截图/GIF 至 docs/images/ 后取消注释即可 -->
<!-- ![模拟道场与双盲回放](docs/images/05_sim_dojo.png) -->
<!-- ![AI 伙伴多席位桌面陪伴](docs/images/06_ai_companion.gif) -->
<!-- ![龙队盘中提示与多指数穿透率](docs/images/07_dragon_penetration.png) -->
<!-- ![主题工坊：星河巡礼](docs/images/08_theme_galaxy.png) -->

---

## 系统架构

```mermaid
flowchart TB
  subgraph UI["浏览器原生 ESM 外壳与主题层 (app/web/ · themes/)"]
    T["主题工坊<br/>多套预设 · 星河巡礼粒子 · .zip 主题包"]
    W["25 个业务插件视图<br/>实时联动 · 板块主线 · 估值选股 · 模拟道场 · 事件折叠 · 龙队穿透"]
    C["AI 伙伴交互层<br/>多席位桌宠 · 拖拽投喂 · 固定回复卡"]
  end

  subgraph CORE["FastAPI 薄核总线 (app/core/)"]
    H["PluginContext · LiveQuoteHub · TradeClock · Prewarm"]
  end

  subgraph DATA["只读数据层与独立状态 (&lt;WS&gt;/data/)"]
    D["SQLite 基础库 + 契约 JSON 产物"]
    S["独立模拟道场台账 / 零污染 Skill 目录"]
  end

  DEMO["公开仓工具链 (tools/)<br/>start_panel · mainline_v3 · seed_demo · score_engine"] -.->|"--demo / --data-dir 隔离落盘"| D
  T --> W
  T --> C
  W <-->|"REST / JSON"| H
  C <--> H
  H -->|"白名单只读 ctx.panel_json / ctx.db_read / ctx.lib"| D
  H <--> S
```

### 架构原则
- **一个指标一个 owner**：产物归生产方，消费插件统一经 `PluginContext` 只读访问，不跨目录直连、不静默重算。
- **缺数据优雅降级**：无外部数据时插件仍可健康挂载，缺失端点如实返回 503/空态，零 500 崩溃。
- **双重 AST 架构守门**：加载期与 pytest 双重拦截越权导入 `app.core.*`、篡改 `sys.path`、直连数据库/行情源或追踪运行数据目录。

### 目录结构

```text
app/
  core/          薄核总线与只读门面（main / paths / contract / live_quotes / quotes / feed / prewarm / trade_clock / notify）
  plugins/       25 个业务插件（每目录规范：plugin.json + backend.py + frontend.js + tests/）
  shared/        跨插件纯只读辅助（live_overlay / holdings / plugin_kit）
  web/           零构建静态壳（shell.html / shell.js / shell_nav.js / shell_theme.js / shared/）
  lib/           随包口径纯函数库（amv_contrib / amv_regime / amv_struct_tag / panel_scores / indicators / panic_breadth）
config/          panel_artifacts.json（数据产物契约清单）
themes/          主题工坊预设与可导入主题包规范
docs/            契约文档、架构图与演示截图（docs/images/）
tools/           公开仓工具链（start_panel.py / amv_engine.py / mainline_v3.py / mainline_engine.py / seed_demo.py / score_engine.py / agent_arena/）
```

### 25 个业务插件一览

| 域 | 核心能力 | 插件（共 25 个） |
|---|---|---|
| **板块与主线** | 0AMV 主线雷达 v3、资金异动、网格/四象限、成员贡献与分钟轨迹 | `sector` `amv` |
| **K 线与估值** | K 线 v2（区间筹码/划线/多周期/并列对比）、完美图表、F10、个股估值 | `kline` `perfect_chart` `valuation` |
| **选股与打分** | 盘后/盘中选股与 ETF 筛选、六维打分（纯后端数据插件） | `selection` `score` |
| **模拟与 AI 伙伴** | 真实规则模拟道场与双盲回放、多席位 AI 桌宠竞技与陪伴、模拟盘账本 | `sim` `agent_arena` `paper` |
| **复盘与总览** | 每日复盘纸面/MD 渲染、盘后六格、仪表盘 | `review` `dashboard` |
| **纪律、事件与运维** | 条件预警（不下单）、盘中监控与龙队穿透、事件台账、四泳道动态运维拓扑 | `alert` `intraday` `event` `ops` |
| **自选与资讯** | 自选池分组/关键位/实时徽标、概念知识库、同源折叠快讯 | `watchlist` `concept` `news` |
| **市场情绪** | 市场温度计（880008）、情绪打分（纯后端）、大霄观测 | `thermometer` `emotion` `daxiao` |
| **数据源适配** | QMT / TDX 行情源适配与同花顺同步 | `feed_qmt` `quotes_tdx` `ths_sync` |

---

## 快速开始

### 方式 0：Windows 绿色桌面版开箱（推荐新手 · 零 Python 安装）

不想折腾 Python 环境？前往仓库 **Releases** 下载 `BattlePanel-Portable-win64.zip`（内置便携 Python 3.12 + 独立暗色 WebView2 桌面窗口 + 托盘管家 + 1.5MB 一键热更新），解压到非系统盘目录后双击 `BattlePanel.exe` 即可按 `/setup` 引导 3 秒体验 DEMO 或接入真实数据。

详细图文步骤（SmartScreen 放行、同花顺扶摇 API Key 配置、90/128 口径防串味、离线补丁导入与脱敏排障卡）请见 **[`docs/PORTABLE_GUIDE.md`](docs/PORTABLE_GUIDE.md)**。

### 源码运行（开发者 / 自定义环境）

需要 **Python 3.12+**（本地已验证 Python 3.14）。

```bash
pip install -r requirements.txt
```

### 方式 A：零数据一键体验完整 DEMO（3 秒点亮界面）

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

如需手动分步调试 DEMO 工作区，也可单独运行 `tools/seed_demo.py`：

```powershell
# 1. 生成隔离 DEMO 演示目录（默认在系统临时目录，绝不碰生产数据）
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
# 空数据目录起壳（缺数据端点返回 503/空态，零崩溃）
python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8810
# Windows 也可直接运行 .\run.ps1
```

若已具备符合 [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) 结构的本地 SQLite 基础库，可直接运行主线引擎：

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
| 契约快照 JSON | `<WS>/data/panel/*.json` | 主线雷达 v3、复盘六格、自选池、选股快照、预警待办、运维状态等（契约定义于 `config/panel_artifacts.json`） |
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

- **AST 架构守门**：`app/tests/test_arch_guard.py` 与 `app/core/contract.py::load_plugin()` 双重拦截插件越权导入、修改 `sys.path`、直连库/行情源及 git 追踪运行数据目录。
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
| [`docs/AI_AGENT_SKILLS_GUIDE.md`](docs/AI_AGENT_SKILLS_GUIDE.md) | AI 伙伴 Skill 隔离与接入指南 |
| [`themes/README.md`](themes/README.md) | 主题工坊子项目 3 分钟上手与 `.zip` 导入指南 |
| [`themes/SPEC.md`](themes/SPEC.md) | 主题系统 v2 正式规范（预设模块 + K 线联动 + 合规契约） |

---

## 社区与交流

如果你正在使用 **BattlePanel** 进行 A 股研究、模拟道场训练，或希望参与主题包与插件共创，欢迎扫码加入 QQ 交流群（群内仅作工具与技术交流，不提供荐股或带单服务）：

<div align="center">
  <img src="docs/images/qq_group_qr.png" alt="BattlePanel QQ 交流群二维码" width="220" />
  <br />
  <sub>扫码加入交流群 · 获取更新动态、主题包分享与问题反馈</sub>
</div>

---

## 许可与免责声明

- 开源协议：[MIT License](LICENSE)。
- **不构成任何投资建议**：本项目仅作为个人行情展示、复盘整理、历史回放与交易纪律辅助工具，所有投资决策、收益与风险均由使用者自行承担。
