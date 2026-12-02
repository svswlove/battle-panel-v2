# 个股打分引擎（六维加权 · 开源可用版）

`tools/score_engine.py` 算出全 A 每只票的六维加权分，产物喂给面板打分页
（`app/plugins/score`，只读 `<out>/latest.json`，不参与计算）。

这份引擎与生产版 `夏天-activity/工具/stock_score_engine.py` **同一套打分口径**，
差别只在**取数层**：生产版绑着 AMV 活跃市值库和 track_pool 取数面板，这份把每个因子
拆成「原生 / 替代 / 缺」三档，在只有通达信日线的机器上也能跑，并把降级写进产物。

> 一句话记住：**分数可比，数据源不一定相同。** 是不是原生口径，看 `meta.caliber` 和
> `meta.source_status`，别默认「跑出来就是 AMV 口径」。

---

## 1. 快速开始

```bash
# 手上什么都没有：造一套自洽演示数据，就地问跑（离线、纯标准库）
python tools/score_engine.py --demo

# 有自己的数据目录
python tools/score_engine.py --data-dir D:\mydata --out D:\out\score --calibrate

# 只算不落盘 / 只算前 300 只联调
python tools/score_engine.py --dry-run --limit 300

# 跟另一份产物对表（总分最大差、评级一致率、各维差）
python tools/score_engine.py --compare D:\other\score\latest.json
```

依赖：Python 3.10+，**标准库即可**（sqlite3 / json / urllib）。eltdx 与腾讯行情都是可选：
装了就连，连不上就按「缺」记账。

## 2. 参数

| 参数 | 作用 |
|---|---|
| `--data-dir` | 数据目录（`ths_board.db` / `amv_board.db` / `track_pool.db` / `ths_index.db` / `panel/sector_temp_latest.json`）。默认 `<工作区>/data` |
| `--out` | 产物目录，写 `latest.json` + `runs/score_<asof>.json` + `cache/`。默认 `<panel-v2>/data/panel_v2/score` |
| `--date` | 打分日 `YYYY-MM-DD` / `YYYYMMDD`；不给就取数据源最新日（不拿系统日期凑） |
| `--config` | 配置文件，默认 `<out>/score_config.json` |
| `--calibrate` | 由当日实测分布反解评级边界并写回配置，同时回填本次评级 |
| `--dry-run` | 只算不落盘 |
| `--limit` | 只算前 N 只（联调用；注意份额类指标此时只在样本内归一） |
| `--index-src` | 沪深300 序列来源：`auto`（默认，ths → kline → eltdx）/ `ths` / `kline` / `eltdx`。`kline` 用于与生产版严格对表 |
| `--offline` | 不连 eltdx、不拉腾讯快照（缺的维度按缺记账） |
| `--compare` | 与另一份 `latest.json` 对表 |
| `--demo` / `--demo-dir` / `--seed` | 造自洽演示数据（拒绝写工作区与仓库），随机种子固定则数据固定。`--demo` 下产物固定落 `<demo-dir>/out/score`，忽略 `--out`（避免演示写进真目录） |

## 3. 产物格式（契约）

顶层 `{"meta": {...}, "rows": [...]}`，`rows` 每一条 31 个字段，与生产版逐字段一致
（`code6 / sector_code / sector_name / ts_code / name / score / score_in_sector /
dim_fund..dim_quality / p_* 子项百分位 / n_dims / rank / rank_in_sector / grade`）。
消费方 `app/plugins/score/backend.py` 按字节托管这份 JSON，前端按字段渲染，格式变了就是破契约。

`meta` 里对消费方有意义的：

| 键 | 含义 |
|---|---|
| `asof` | 打分日（数据归属日，不是生成日） |
| `generated_at` | 生成时间 |
| `caliber` | 口径串，降级时逐项点名（见 §5） |
| `caliber_note` | 一句话：是不是原生六维口径 |
| `degraded` | 降级条目列表（哪维替代了什么、哪维缺了） |
| `weights` / `weights_effective` / `weight_renormalized` | 标准权重 / 实际生效权重 / 是否重归一化 |
| `factors_available` / `factors_missing` | 参与总分的因子 / 整维缺的因子 |
| `grade_cutoffs` / `grade_labels` / `grade_note` | 评级边界、档位名、边界是否生效及原因 |
| `coverage` / `distribution` / `grades` | 覆盖率、分数分布、评级分布 |
| `sources` / `source_status` | 每维取数口径（字符串 / 结构化） |
| `price` / `sector` / `sector_temp` / `valuation` / `quality` / `universe` | 各维明细；`sector_temp` 与生产版同形 |
| `warnings` | 提示（asof 反推、边界未标定等） |

多出来的键只增不改：老消费方按名取值，不受影响。

## 4. 六维口径

子项先做**当日横截面百分位**（0-100，并列取平均名次；有效样本 < 30 整列判不可用），
维度分 = 子项百分位加权平均，总分 = Σ(维度分 × 权重)。

| 维度（权重） | 子项 | 算法 | 方向 |
|---|---|---|---|
| fund 资金（0.30） | `fund_w1/3/5/10/20` | 个股「占全市场比重」的 w 日变化量；窗口权重 0.15/0.20/0.25/0.25/0.15 | 正向 |
| sector 板块（0.20） | `sector_temp` | 板块温度 = 板块 AMV 环比 · 板块涨跌幅 · 板块权重变化 三项，在 L2 层内各取百分位后等权 | 正向 |
| trend 趋势（0.20） | `trend_ma` / `trend_excess` | MA5>MA20、MA20>MA60 各 50 分；20 日相对沪深300 超额（%） | 正向 |
| volprice 量价（0.15） | `vp_turnover` / `vp_volratio` | 20 日平均换手率；5 日均量 / 60 日均量 | 换手率**负向**、量比正向 |
| value 估值（0.10） | `val_pe` / `val_pb` | PE-TTM、PB 当日横截面；亏损 PE≤0、净资产为负 → 缺项 | **负向** |
| quality 质量（0.05） | `q_roe` / `q_growth` | ROE、净利同比（PIT：公告日 ≤ asof 的最新报告期） | 正向 |

几条硬规则：

- **缺项不顶 0、不顶 50**：子项缺 → 维度内权重重分；整个维度缺 → 权重按比例重分给其余维。
- **样本门槛 `MIN_XS = 30`**：横截面不足 30 只时不做百分位（不编造排名）。
- **陈旧门槛 `STALE_BARS = 5`**：个股最后一根 K 线落后全市场最新日超过 5 个交易日，趋势/量价判缺（长期停牌不拿旧均线打分）。
- **板块内分 `score_in_sector`**：不含板块维（板块温度对同板块个股是常数，没有区分度），权重分给其余五维。
- **名次用未舍入分数算**：舍入会把不等变成相等，制造假并列；并列取最小名次。

## 5. 降级矩阵（这份引擎的核心）

| 维度 | 原生源 | 替代源（依次） | 全缺时 |
|---|---|---|---|
| fund | `amv_board.db::stock_amv + daily_total` | eltdx 个股日线**成交额占全市场比重**的 w 日变化（`turnover_share`） | 整维缺 |
| sector | `panel/sector_temp_latest.json`（板块温度） | `ths_index.db::index_daily` 板块指数当日涨跌幅（`board_pct`）→ 成分股等权涨幅（`member_pct`） | 整维缺 |
| trend | `track_pool.db::kline + factor + float_shares_events`（前复权 + PIT 股本） | eltdx `bars.get(adjust=qfq)` 前复权日线（同算法） | 整维缺 |
| volprice | 同上（换手率 = 成交量 ÷ 当日 PIT 流通股本） | 同上（股本用当前快照，非 PIT） | 整维缺 |
| value | `<out>/cache/valuation_<date>.json` → 腾讯批量行情 `qt.gtimg.cn` | —（没有 PE/PB 就整维跳过，不拿 EPS 反推） | 整维缺 |
| quality | `track_pool.db::fundamental`（PIT） | —（ROE 不能从日线推，不编） | 整维缺 |

**整维缺时权重重归一化到 1.0**，例：只剩 fund/trend/volprice/value 时

```
资金 0.30→0.4000 · 趋势 0.20→0.2667 · 量价 0.15→0.2000 · 估值 0.10→0.1333  （合计 1.0，逐项相加精确等于 1）
```

`meta.caliber` 的尾巴就是这件事的台账，形状固定：

```
六维加权（资金 0.4/趋势 0.2667/量价 0.2/估值 0.1333）；…；缺项重分不顶替；
fund=turnover_share(替代)；sector=缺；trend=eltdx_daily(替代)；volprice=eltdx_daily(替代)；
value=valuation_snapshot(原生)；quality=缺；weights=重归一化
```

六维都在原生源上时，尾巴就是 `六维全原生口径；weights=原权重`。

没有行业归属时（例如 `--data-dir` 里没有 `ths_board.db`），`rank_in_sector` 一律为空、
`dim_sector` 为空——不把全市场名次冒充成板块内名次。

## 6. 评级与标定

评级边界**不预设**：`--calibrate` 由当日实测分布反解 S/A/B/C/D 的五档边界
（分位 90/70/30/10），写进配置的 `grade_cutoffs`，并把本次排序的评级直接回填进产物。

配置里同时记一份**口径指纹** `calibration.mode_signature`（每个因子的状态 + 生效权重）。
下次跑如果口径变了（比如从原生掉到降级），旧边界自动作废、评级留空、`meta.grade_note`
写明原因——拿 AMV 口径标出来的边界去套成交额口径的分数，等于编评级。

配置默认落在 `<out>/score_config.json`（跟着产物走，不进版本库）。

## 7. 接到面板上

面板插件读 `paths.OUT_DIR / "score" / "latest.json"`，所以把产物目录的**父级**指给
`PANEL_V2_OUT_DIR`：

```powershell
$env:PANEL_V2_OUT_DIR = "D:\out"        # 前提：产物在 D:\out\score\latest.json
cd <panel-v2>
python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8899
```

验证端点：`/api/p/score/meta`（新鲜度 + 覆盖 + 口径）、`/api/p/score/rows`（原始行）、
`/api/p/score/map`（`{code6: [score, grade, rank]}` 扁平映射）。
**别拿 8810 试**：那是常驻生产端口。

## 8. 实测记录（2026-11-20，全 A）

数据：生产 `data/` 目录，`asof = 2026-11-20`，5580 只。生产版同日跑一次到临时目录做参照。

| 场景 | 总分最大绝对差 | 平均差 | 完全相等 | 评级一致率 | 耗时 |
|---|---|---|---|---|---|
| 同源对表 `--index-src kline`（与生产版同源同参） | **2.24** | 0.001 | 5348 / 5580 | **100.00%** | 8.5s |
| 默认 `--index-src auto`（沪深300 补齐到 20261120） | 10.65 | 1.913 | 296 / 5580 | 86.52% | 8.4s |
| 降级（只有 eltdx，无 amv/track_pool/ths_board） | — | — | — | — | 133.2s |

三组数字怎么读：

1. **同源对表 2.24 分、评级 100% 一致**：说明六维算法本身是逐式复刻的。差的那一只（600681 百川能源）
   是浮点并列：`ma5` 与 `ma20` 在有理数下精确相等（`Fraction` 验算差 = 0），生产版 numpy 成对求和
   得出 `+4.4e-16` 判 True、本版朴素求和得精确 0 判 False。该票趋势维 96.80 → 85.57，连带 231 只票的
   趋势百分位因并列名次变化偏移 0.01（这些 0.01 又大多被权重摊平，最终只有 232 只票总分差 > 0）。
   **没有为了对齐把这处改回去**：按浮点噪声打的分不是分。
2. **默认模式 10.65 分、评级 86.52%**：差异 100% 来自 trend 维。生产版那次沪深300 序列停在
   `20261106`（eltdx 取不到、退到停更的 `track_pool.kline`），`trend_excess` 覆盖率 **0%**，
   趋势维实际只剩均线排列；本版默认走 `ths_index.db` 的真实指数日线（至 20261120，与 eltdx
   `sh000300` 收盘 3954.57 对得上），`trend_excess` 覆盖率 100%，趋势维变成两个子项。
   **这是补了生产版缺的那一半，不是口径漂移**；要严格对表就 `--index-src kline`。
3. **降级 133.2s、5580 行**：只有 eltdx 时 `fund=turnover_share(替代)`、`sector=缺`、
   `trend/volprice=eltdx_daily(替代)`、`value=腾讯快照(原生)`、`quality=缺`，生效权重
   0.4/0.266667/0.2/0.133333 合计精确 1.0，产物照常可喂面板（`/rows` 200、`/map` 5584 条；
   这一套口径没标定过，评级全空——不拿 AMV 口径的边界套成交额口径的分）。

## 9. 已知偏差与限制

- **成交额份额 ≠ 资金**：代替口径只说明「钱过手的比重」，不区分主动买卖、不含大单结构。横截面排序可用，跨日强度不能当 AMV 用。
- **eltdx 流通股本不是 PIT**：eltdx 不给历史股本序列，降级口径的 20 日换手率用「今天股本算昨天换手」，带解禁/增发事件时会偏。原生口径（track_pool）是逐日 as-of 对齐的。
- **`--limit` 会改分母**：份额类指标（fund_w*）只在样本内归一，联调可以，出结论别用。
- **无 PE/PB 就没有估值维**：不拿每股收益反推 PE（报告期口径不明，推出来就是编）。
- **沪深300 缺则趋势维只剩均线排列**：相对超额这一子项会缺，趋势分退化成 0/50/100 三档。
- **eltdx 只给「最近 N 根」**（默认 70 根，够 60 日均线 + 20 日窗口）：拿它跑很久以前的 `--date` 会因窗口不足而缺项。补历史日期请用本地库（`track_pool.db`）。
- **不做回测 / IC / 参数搜索 / 敏感性检验**（与生产版同一条边界）。
- **评级边界绑定口径**：换数据源后必须重跑 `--calibrate`，否则评级留空（这是设计，不是故障）。

## 10. 文件

| 文件 | 职责 |
|---|---|
| `tools/score_engine.py` | CLI：参数、编排、摘要打印、落盘 |
| `tools/score/config.py` | 权重 / 资金窗口 / 评级边界；整因子缺源时的权重重归一化 |
| `tools/score/stats.py` | 横截面百分位、加权平均（缺项重分）、分位数、名次（纯标准库） |
| `tools/score/caliber.py` | 口径台账：primary / substitute / missing → `meta.caliber` |
| `tools/score/sources.py` | 六维取数入口，每维「原生 → 替代 → 缺」三档 |
| `tools/score/tdx.py` | eltdx 适配层（唯一 import eltdx 的地方，可选依赖） |
| `tools/score/compose.py` | 子项 → 维度 → 总分 → 名次 → 评级 → 产物（格式契约唯一出口） |
| `tools/score/compare.py` | 两份产物对表 |
| `tools/score/demo.py` | 自洽演示数据（离线可跑，拒绝写工作区） |

板块骨架可用 `tools/data_sources/build_boards.py` 自己建（不需要任何 Key），
它产出的 `ths_board.db` / `sector_daily` / `sector_temp_latest.json` 正好是本引擎的输入。
