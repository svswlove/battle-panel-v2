# 作战面板 v2 · A 股复盘与交易纪律工作台

[![tests](https://github.com/svswlove/battle-panel-v2/actions/workflows/tests.yml/badge.svg)](https://github.com/svswlove/battle-panel-v2/actions/workflows/tests.yml)

> A 股板块轮动、选股、K 线、复盘、预警的一体化面板。**薄核 + 插件**架构，24 个业务插件各管一块，口径只有一份实现。
>
> 定位：给个人交易者用的「看板 + 纪律工具」，不是通用行情终端，也不下单。

## 这是什么

一个跑在浏览器里的本地工作台（`127.0.0.1:8810`），把盘后到盘中的判断串成一条线：

| 域 | 看什么 | 插件 |
|---|---|---|
| 板块 | 板块树/排名/贡献分解/结构标签/分钟轨迹 | `sector` `compat_sector` |
| 选股 | 盘后快照 + 盘中刷新、筛选偏好、买点信号 | `selection` |
| 个股 | 日线/分钟 K、筹码（L2）、多空状态树、估值 | `kline` `compat_kline` `state_tree` `valuation` |
| 复盘 | 每日复盘 MD 渲染、六格摘要、纸面账本 | `review` `paper` `dashboard` |
| 纪律 | 作战表、预警条件单、急停、交易模式 | `battle_plan_rw` `alert` `ops` |
| 自选 | 自选池/分组/富化徽标/关键位 | `watchlist` `compat_watchlist` |
| 消息 | 一屏看完「跟我有关的快讯」（默认只显示命中持仓/关注池的，四视图：我的票/可交易/全部/未分类） | `news` |
| 其他 | 市场温度、情绪、AMV 活跃市值、概念知识库 | `thermometer` `emotion` `amv` `concept` |

数据口径原则（本项目的第一原则）：

- **一个指标一个 owner**：产物归生产插件，消费方经 core 读，不重算、不直连别人的目录；
- **缺数据就标缺**：宁可 503「数据不可用」，也不编造或用近似值迁就；
- **插件只经 `ctx` 摸数据**：禁止自己 `sqlite3.connect`，禁止跨插件 import。

## 架构

```
app/
  core/        薄核：启动、插件扫描、路由挂载、生命周期、健康检查、静态壳、契约(ctx)
  plugins/     23 个域插件，每个目录一份 plugin.json + backend.py + frontend.js + tests/
  web/         壳页 shell.html / shell.js / shell.css
  lib/         随包口径库（5 个纯函数模块 + VENDOR.json 记来源哈希）
docs/          契约、任务书、迁移记录（CONTRACT.md 是插件总线唯一权威）
tools/         运维与构建脚本
```

插件通过 `PluginContext` 拿数据，读写全部走白名单（`app/core/paths.py`）：

```python
ctx.panel_json("watchlist")        # 只读生产 JSON（白名单内）
ctx.db_read("amv_board.db")        # 只读 SQLite（白名单内）
ctx.state_write("kill_switch", x)  # 受控写：备份 + 原子替换 + 审计
ctx.lib("amv_regime").sma          # 口径库，只暴露声明过的纯函数
```

单插件加载失败不影响整站：core 只 warning，其余插件照常挂载。

## 快速开始

需要 Python 3.10+。

```bash
pip install -r requirements.txt
python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8810
# 打开 http://127.0.0.1:8810/v2/
```

Windows 也可以直接 `.\run.ps1`。

环境变量（都有默认值，独立部署时通常只需要第一个）：

| 变量 | 含义 | 默认 |
|---|---|---|
| `PANEL_V2_WS` | 工作区根（`data/`、`engine/`、`夏天-activity/` 所在） | 项目上溯两级 |
| `PANEL_V2_DATA_DIR` | 数据目录 | `<WS>/data` |
| `PANEL_V2_OUT_DIR` | 插件产物/缓存（纸面账本也在这里） | `<项目>/data/panel_v2` |
| `PANEL_V2_PLUGINS` | 插件目录 | `app/plugins` |

## 数据层：需要自备（重要）

**本仓库只含代码，不含任何行情数据与交易记录。** 面板是这条数据链路的消费端，源头是若干盘后脚本与行情客户端。要看到真实内容，需要自己准备：

| 数据 | 位置 | 说明 |
|---|---|---|
| 生产快照 JSON | `<WS>/data/panel/*.json` | 自选池、选股快照、作战表、预警、AMV 实时快照等 20 余份 |
| 板块/行情库 | `<WS>/data/*.db` | `amv_board.db`（逐股活跃市值日序）、`ths_board.db`（板块成分）、`ths_index.db`（板块指数日线）、`track_pool.db`、`buy_signal.db`、`amv_minute.db` |
| 知识库 | `<WS>/夏天-activity/概念追踪/`、`每日复盘/` | Markdown 目录，复盘页按需渲染 |
| 行情客户端 | `eltdx`（可选依赖） | 盘中快照/分钟线；不可用则相关字段留空或降级 |

**空手起也能跑**：没有上述数据时，核心与 22 个插件照常加载（`alert` 需要旧引擎模块，单独部署时缺），109 个 GET 接口的实测分布是

```
200 -> 50 个（不依赖数据的页面与元信息）
503 -> 37 个（如实报「数据不可用」，前端显示缺数据而不是弹故障）
400/404/422 -> 22 个（参数缺失或路径不存在）
500 -> 0 个
```

也就是说：clone 下来直接起服务，界面能打开、导航能用，只是各页面基本是空的。

### 让面板有数据

空壳状态下有三个层次可选，从轻到重：

| 想干什么 | 怎么做 |
|---|---|
| 先看一眼完整效果 | `python tools/seed_demo.py`（造一份自洽的演示数据 + 示例复盘 + 示例概念总表，数字是假的） |
| 用自己的数据跑 | 按 `docs/DATA_CONTRACT.md` 的形状准备文件，跑 `python tools/review_six_build.py --date YYYY-MM-DD` |
| 每天自动更新 | 跑 `tools/data_sources/` 下的取数脚本（通达信行情，需 `pip install eltdx`），再跑六格生成器 |

数据从哪来、哪些能自己配齐、哪些配不了，全部列在 `docs/DATA_SOURCES.md`。

### 侧边栏的三个按钮

打开 `http://127.0.0.1:8810/v2/`（**注意是 `/v2/`，不是根路径**）后，左侧竖排是：

- **搜索**：股票 / ETF / 板块，同时覆盖自选与选股结果
- **标注清单**：面板自带的分析批注（元素级点选 → 写意见 → 四个阶段推进），存在 `engine/state/ui_notes.json`；不是浏览器插件，也不依赖外部工具
- **设置**：引擎状态 / 主题 / 字号 / 服务管理 / 急停

看不到这三个按钮，基本是打开错了入口（根路径）或静态资源没加载完——F12 看 Console 有没有红色报错。

### 文档地图

| 文档 | 讲什么 |
|---|---|
| `docs/CONTRACT.md` | 插件总线契约（改插件先看） |
| `docs/DATA_CONTRACT.md` | 六格要什么数据、什么形状、什么约束 |
| `docs/DATA_SOURCES.md` | 数据来源清单，哪些自带脚本、哪些要自备 |
| `docs/CONTENT_SPEC.md` | 复盘 MD 与概念知识库怎么写才能被解析 |
| `docs/review_six_contract.md` | 六格自己的口径定义与阈值 |

## 消息页（`news` 插件）的数据从哪来

这是全站唯一「数据不由本仓生产」的页面，三件事必须说清：

**一、数据来源**：只读 `data/news/news.db`（任务书 `OH-Works/任务书/2026-11-21_消息页面设计.md`）。
库由 `projects/news-events` 产出（S0 抓取财联社+东财、S1 规则打 usability、精确去重成组），
面板**不重算任何指标、不改打标**，只读；「我的票」的代码集合只读 `data/panel/focus_levels.json`。
两个缺口都按红线处理：库里没数据 → 503 并在页面顶部说出来；关注池文件缺失 → 「我的票」chip 置灰标「关注池不可用」，
**不退化成空列表**（空列表会被读成「今天没有我的票」）。

**二、为什么是每小时**：采集是计划任务 `NewsEvents_Hourly` 每小时跑一次，页面**不可能比库更新**。
所以页面不挂轮询（`refreshEvery` 不声明），只在打开时读一次库，之后靠顶部「立即抓取」或整点自动入库刷新。
盘中想看最新的，点一次「立即抓取」（约 2–4 秒，服务端 60 秒冷却），不必等整点。

**兜底触发（不是轮询）**：页面打开时，如果采集器最后一次**成功抓取**落后超过 **75 分钟**，
前台会静默跑一次增量，再默默刷新计数与「数据截至」。四个约束：

1. **判据用 `last_success_at` 落后，不用 `MAX(source_ts)`**——后者在周末/深夜永远落后，会变成白跑。
2. **本页只试一次**（内存标记）+ 服务端 60 秒冷却，多标签/刷新都绕不过。
3. **静默**：不转圈、不弹错、不打断阅读；失败就失败，顶部黄色的「采集掉队」已经说明问题。
4. **日志标 `trigger=page`**（`projects/panel-v2/data/panel_v2/logs/news_ingest.log`），人工点击是 `trigger=manual`，便于以后算账。

它补的是「计划任务没按时触发」这一个洞，不替代修调度：任务本身正常时，页面根本不会走到这条分支。

**三、掉队怎么看出来**：顶部「数据截至」取库内 `MAX(source_ts)`，**不是当前时间**（拿当前时间冒充就是骗人）。旁边同时记着采集器最后一次成功抓取的时间，两种情况分别标黄：

| 现象 | 含义 | 怎么办 |
|---|---|---|
| `采集掉队：最后一次成功抓取在 N 分钟前` | 抓取根本没跑（计划任务停了/被禁） | 查 `NewsEvents_Hourly` 任务与 `data/news/logs/ingest-*.log` |
| `源站 N 分钟无新条目（采集正常）` | 抓取在跑，源站没新消息（周末/深夜常见） | 正常，不用管 |
| 命令行对照 | `python -X utf8 -m news_events status` → 看 `cursor` / `last_success_at` | 两者应与页面一致 |

更细的排障（单源失败、缺口、空返回）看 `docs/news_contract.md` 与采集侧 `projects/news-events/README.md`。

### 采集由谁触发：三道闸

2026-11-21 起，采集的**触发**由三个入口共担，它们都只做一件事：调同一个 `news_ingest.run()`，
所以抓取逻辑、限流、失败域隔离全部只有一份。

| 入口 | 谁 | 什么条件 | 备注 |
|---|---|---|---|
| `schedule` | **面板进程内线程**（`app/core/news_scheduler.py`） | 每 60s 判一次，`last_success_at` 落后 **55 分钟**才跑；启动后先等 3 分钟 | **主力**。计划任务 `NewsEvents_Hourly` 连续五轮不触发后接管（2026-11-21） |
| `page` | 消息页打开时的兜底 | 落后 **75 分钟**，本页只试一次 | 静默，不弹错；补的是「线程/任务都挂了」的极端情况 |
| `manual` | 顶部「立即抓取」按钮 | 人点就跑 | 盘中想看最新时用 |

**优先级与互斥**：三者没有优先级——**谁先到谁跑**，其余被同一把服务端 60 秒冷却挡下。
三道闸的阈值故意错开（55 / 75 / 随时），是为了避免「两个入口同时判定该抓」：
线程在 55 分钟就开始盯，页面只在本页首次挂载且已经 75 分钟没动静时才出手，手动随时但同样吃冷却。

**失败不抩堆**：定时线程一轮失败只记日志，下一轮至少隔 5 分钟；撞上冷却不算失败（说明别人正在跑），
下一轮再看。健康位（`source_state.status`）与页面顶部黄条是给人看的唯一出口，
线程自己不弹窗、不推送、不重试轰炸。

**怎么确认线程活着**：`projects/panel-v2/data/panel_v2/news_scheduler_status.json`（每轮覆盖写），
里面有 `alive / stale_min / runs / last_result`；每次实际执行另落一行到
`projects/panel-v2/data/panel_v2/logs/news_ingest.log`（`trigger=schedule|page|manual`）。

## 测试

```bash
python -m pytest app/tests app/plugins app/lib -q     # 1785 passed, 3 skipped
```

测试按插件分目录（`app/plugins/<id>/tests/`），核心契约与跨插件口径在 `app/tests/`。
几个门禁值得知道：`test_single_source.py`（同一口径不许有第二份实现）、`test_web_single_source.py`（vendored 文件必须与源一致）、各插件的契约测试（返回字段逐字对齐）。

**CI**：每次推送 / PR，GitHub Actions 在干净的云端 Windows 机器上装依赖并跑同一套测试。
云端没有本机的生产数据，因此 41 条「对着真实数据断言」的用例会被自动跳过
（`app/conftest.py` 里的 `needs_data` 清单），其余 1744 条照常跑；本地有数据时一条都不跳。
实测：无数据环境 `1691 passed, 80 skipped`（其中 41 条是本机制跳过），有数据环境 `1785 passed, 3 skipped`。

## 目录与约定

- 插件四件套：`plugin.json`（manifest，含版本与数据声明）+ `backend.py`（`register(ctx) -> APIRouter`）+ `frontend.js`（页面卡）+ `tests/`。
- 插件目录内的文件只由该插件改；跨插件通信一律经 core。
- 前端零构建：原生 ES 模块 + CSS 变量，改完刷新即生效。
- 桌面外壳 `shell/` 是 .NET + WebView2，可选，不影响网页端使用。

## 已知边界

- `alert` 插件依赖旧引擎的 `add_alert` / `alert_store` 模块（条目结构唯一实现），单独部署时会加载失败（其余插件不受影响）。
- K 线弹窗复用一套旧页 K 线模块（`engine/web/` 下的 js），这些资源不随本仓库分发，缺它们时弹窗不完整。
- L2 筹码（主力动向）来自通达信协议客户端，需要本地 `.cah` 缓存与 7709 行情通道：取数客户端在 `tools/data_sources/tdx_l2_fetch.py`（需自备 `TDX_HOME` 与凭据），`.cah` 到筹码峰的解析聚合由 K 线插件负责。
- 盘中实时字段依赖 `eltdx`；不可用时如实留空，不做近似替代。
- 纸面复盘的样式表来自 Hana 宿主的 skill 资源（`~/.hanako/skills/report-builder/report.css`），
  没有这个文件时纸面渲染会降级（如实报错不伪造页面）。

## 许可

MIT，见 `LICENSE`。

**不构成投资建议。** 本项目是行情展示与纪律工具，收益与风险都由使用者自己承担。
