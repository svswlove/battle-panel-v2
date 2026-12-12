# 数据源总表 · 哪些能自己配齐，哪些配不了

> 2026-11-20 ｜ 读者：想把这套面板在自己机器上跑起来的人
> 配套：`docs/DATA_CONTRACT.md`（文件形状）、`docs/CONTENT_SPEC.md`（文档怎么写）

## 一句话

面板主干现已可完整配齐：板块、全 A 日线与流通股本、**AMV v9 活跃市值本体与三件套（regime / breadth / position_cap）**、恐慌广度、涨停情绪、两市成交额与全 A 880008 都有公开免费源与仓库自带的纯标准库脚本，一条 `python tools/daily_update.py` 即可跑通。仓库仍保留私有边界的三块：**私盘选股公式与个股/板块精调打分**、**第三方 L2 主力动向公式**、**你自己的交易记录与复盘判断**（只能自己写）。

---

## 1. 分类

| 标记 | 含义 |
|---|---|
| ✅ 自带脚本 | 仓库里有取数脚本，跑一条命令就有 |
| 🔧 自备 | 公开数据，但要你自己接（选哪家、怎么落盘你定） |
| 🧠 自建指标 | 我们自己的计算方法，不公开算法 |
| ✍️ 人工 | 你的判断、你的账户，机器产不出来 |

---

## 2. 面板吃的东西一览

| 数据 | 落到哪 | 用来干什么 | 状态 |
|---|---|---|---|
| 板块清单 + 成分 | `data/ths_board.db` | 板块树、归属、HHI 分母 | ✅ 自带脚本，两种源可选：同花顺（90 个，要 Key）`tools/data_sources/build_boards_ths.py` / 通达信（128 个，不要 Key）`tools/data_sources/build_boards.py` |
| 全 A 不复权日线 + 流通股本 | `data/track_pool.db` (`kline` / `float_anchor`) | AMV v9 递推输入、恐慌广度、复盘基线 | ✅ 自带脚本（`tools/data_sources/build_kline.py`，纯 `eltdx`，自动增量） |
| **活跃市值引擎（AMV v9 本体）** | `data/amv_board.db`、`sector_temp_latest.json`、`amv_regime_latest.json`、`amv_breadth_latest.json`、`position_cap_latest.json`、`all_a_latest.json` | 板块「钱」维度、六格 1/2/4/5 格、大盘双轨多空、广度与仓位闸门 | ✅ **已开源**（`tools/amv_engine.py` + `tools/amv/*`，纯标准库零 numpy，见 §3） |
| 个股日线 / 快照 | 引擎内存 + `data/panel/*.json` | K 线、自选富化 | ✅ 通达信行情（`eltdx`），抓法见 `engine/collectors/eltdx_adapter.py` |
| 涨停池 + 连板高度 | `hithink_{date}_limitup.json`、`sector_ladder_{date}.json` | 六格第 6 格、情绪 | ✅ 自带脚本（`tools/data_sources/build_sentiment.py`） |
| 情绪读数（涨停/跌停家数） | `data/track_pool.db::sentiment` | 情绪档、复盘首屏 | ✅ 自带脚本（同上） |
| 恐慌广度（冰点监控） | `data/panel/panic_breadth.json` | 实时页冰点监控、情绪温度计 | ✅ 自带脚本（`tools/data_sources/build_panic_breadth.py`，支持纯 eltdx 零 vipdoc 冷启动） |
| HCL 高切低（行业离散度） | `data/hcl_latest.json` | 板块轮动与高低切换温度 | ✅ 自带脚本（`tools/data_sources/build_hcl.py`，纯标准库，支持本地库或 eltdx） |
| 盘中实时快照与板块轨迹 | `amv_live.json`、`amv_live_sector_track.json`、`intraday.json`、`watchlist_quotes.json` | 实时页、盘中板块轨迹、自选实时报价 | ✅ 自带脚本（`tools/live_collector.py --once / --loop`，前台运行，纯公开快照 + AMV v9） |
| 两市成交额 | `data/ths_index.db::index_daily` | 复盘温度区、缩量判断 | ✅ 自带脚本（同上） |
| 个股名称表 | `data/stock_names.json` | 名称反查、搜索 | ✅ 通达信全量清单，`tools/common/build_stock_names.py` |
| 两融余额 | `sentiment.rz_bal` 等 | 资金主体三层 | 🔧 交易所公开数据，自接 |
| ETF 份额与申赎 | 复盘用，不落库 | 资金主体三层 | 🔧 公开接口，自接 |
| 概念知识库 | `夏天-activity/概念追踪/` | 概念页 | ✍️ 自己写，格式见 `docs/CONTENT_SPEC.md` |
| 每日复盘正文 | `夏天-activity/每日复盘/` | 复盘页 | ✍️ 自己写，模板在 `examples/templates/` |
| 自选池 / 作战表 / 持仓 | `data/panel/watchlist.json` 等 | 自选页、纪律页 | ✍️ 你自己的账户与计划 |
| **选股公式 / 个股与板块精调打分 / 主力动向** | `selection_latest.json`、`stock_scores_latest.json` 等 | 私有实盘策略域 | 🧠 不公开私盘公式；公开仓提供 `score_engine.py` / `mainline_engine.py` 开源降级基线 |
| **个股筹码（L2 逐笔）** | 由 `.cah` 解析 | K 线筹码峰 | 🔧 取数客户端已给（§4），解析与聚合由 K 线插件完成 |

---

## 3. 活跃市值（AMV v9）开源引擎与口径契约

AMV v9 死筹源有界递推引擎现已完整开源在 `tools/amv/` 与 `tools/amv_engine.py`（纯 Python 标准库，零 `numpy` 硬依赖）：

- **核心参数**：半衰期 `H = 8.75`、换手幂次 `P = 1.0`、校准系数 `K = 1.0122611396835115`、冷启初值 `INIT_RATIO = 0.5`。
- **单步命令**：
  ```bash
  # 1. 拉取全 A 不复权日线 + 流通股本（首次默认 260 日，后续自动增量）
  python tools/data_sources/build_kline.py

  # 2. 运行 AMV v9 引擎（写 amv_board.db + sector_temp / regime / breadth / position_cap / all_a）
  python tools/amv_engine.py

  # 或者直接跑完整每日更新链（boards -> kline -> amv -> sentiment -> panic -> index880008 -> six）
  python tools/daily_update.py
  ```
- **市场范围约定**：`stock_amv` 保留全 A（含北交所 43/83/87/92），供 K 线个股四态读取；板块与全市场汇总（`daily_total` / `sector_daily` / `stock_top`）剔除北交所，`daily_total = sum(L2 AMV)` 保证 `sum(L2 share) == 1.0`。
- **防误覆盖护栏**：若目标 `amv_board.db` 的 `store_meta.init_date < 2010-01-01`（多年历史生产库），`--full` 会默认拒绝覆盖，需显式 `--force-full`。

**契约**：`amv_board.db::store_meta` 中的 `engine` 含 `v9` 时，面板 `/api/p/amv/caliber.json` 判定 `is_amv = true` 且不挂「非 AMV 口径」告警条；如果跳过 `kline`/`amv` 仅使用 `build_boards.py` 的成交额份额替代口径（`engine = turnover_share v1（非 AMV）`），面板会自动挂提示条并允许六格以 `--allow-degraded` 正常运行。

---

## 4. 通达信 L2（个股筹码）

个股筹码峰来自通达信 L2 的 `.cah` 数据。取数客户端我们给：

- 入口：`tools/data_sources/tdx_l2_fetch.py`（7709 直连，`cmd=0x0fcc`，一次固定回 700 条，深窗口靠交易日回退偏移拼三个窗口）
- 凭据：`cmd=0x000b` 的 280 字节 blob 用 Blowfish-ECB 加密，密钥硬编码在客户端里，脚本里带生成器
- 边界：**给的是"怎么把数据拿下来"**。`.cah` 到筹码峰（逐价成交量分布）的解析与聚合，是面板 K 线插件的活，那部分要你自己接或直接用仓库里的实现

不提供的东西：任何账号、任何代取服务、任何绕过授权的手段。你自己机器上的通达信客户端你负责。

---

## 5. 一键演示（什么数据都没有时，全 19 插件零 500 / 零 503）

```bash
python tools/seed_demo.py
```

造一套覆盖全部 19 个业务插件的自洽演示工作区（包含 `amv_board.db` 全表、情绪 41 列库、恐慌广度 95 日序列、HCL、盘中实时与轨迹、自选/预警/事件台账/快讯库/估值占位页与复盘六格）。数字均显式标注 `DEMO`，形状与真实完全一致，用来开箱即看全部界面与对照数据契约。

盘中实时采集（前台运行，不建系统计划任务）：

```bash
python tools/live_collector.py --once                # 单次刷新盘中 4 份实时产物
python tools/live_collector.py --loop --interval 60  # 前台每 60 秒循环刷新（Ctrl+C 停止）
```

---

## 6. 配置成面板能读的样子

面板读数据目录由环境变量控制：

| 变量 | 默认 | 说明 |
|---|---|---|
| `PANEL_V2_WS` | 项目上溯两级 | 工作区根，面板从这里找 `data/` 和 `夏天-activity/` |
| `PANEL_V2_DATA_DIR` | `<WS>/data` | 数据目录 |
| `PANEL_V2_OUT_DIR` | `<项目>/data/panel_v2` | 面板自己的产物 |

把你的数据目录指过去，起面板，打开 `http://127.0.0.1:8810/v2/`。

---

## 7. 免责与边界

- 本仓库不含任何行情数据、成分数据、交易记录。所有取数脚本都是「客户端」，跑到你自己的机器上、拉到你自己的目录。
- 数据源的可用性、频率限制、是否合规，由你使用的源决定，不由本仓库保证。
- 板块口径（通达信板块 vs 同花顺板块 vs 申万行业）数量与名称都不同，换了源，历史数据不要混用。
