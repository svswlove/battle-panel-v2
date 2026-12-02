# 数据供给契约（对外）· v1.0

> 读者：想在自己机器上跑出「复盘六格」的第三方（用 akshare / tushare / 自建脚本供数的人）。
> 本文回答一个问题：**我要准备哪些文件、长什么样，`tools/review_six_build.py` 才能零改动算出六格。**
>
> 与 `docs/review_six_contract.md` 的区别：那份写的是**我们自己的口径定义**（AMV 活跃市值份额、判据阈值、输出字段）；本文写的是**输入端形状**（文件路径、字段、单位、硬约束），不规定你必须用哪个数据商。

---

## 0. 一条规则：契约就是文件形状

六格生成器不认数据商，只认文件。你的适配器产出形状对的文件 → 生成器原样算 → 六格出来。生成器不知道也不关心这些数字是 akshare 拉的、tushare 拉的，还是你自己算的。

代价是：**你写错一个字段，它不会猜，直接报错退出。** 这是有意的——宁可报「缺源」，不拿旧值或近似值顶替。

---

## 1. 链路

```
你的数据源（akshare / tushare / 券商导出 / 手工填）
        │  适配器（自己写，参考 tools/data_ingest_akshare.py）
        ▼
下列文件与表  ──►  tools/review_six_build.py  ──►  data/panel/review_six_cells_latest.json
                                                        │
                                                        ▼
                                                 面板「复盘 → 六格」视图
```

适配器只做一件事：把数据落成下面第 3 节的形状。**不要改生成器、不要改插件、不要在面板前端重算。**

---

## 2. 输入分三档

| 档 | 含义 | 缺失后果 |
|---|---|---|
| **必须（M）** | 六格判据直接依赖 | 生成器报错退出，不落盘 |
| **可选（O）** | 只影响顶部「温度区」与闸门 | 加 `--allow-degraded` 时降级为「未提供」；不加则报错 |
| **不由契约管** | 面板其他模块（选股、板块、K 线）的数据 | 与本契约无关 |

### M · 必须

| # | 位置 | 内容 |
|---|---|---|
| M1 | `data/panel/sector_temp_latest.json` | L2 板块清单 + 当日涨跌幅 + 多空状态 |
| M2 | `data/amv_board.db::sector_daily` | 板块份额日序（share / d1 / d5） |
| M3 | `data/panel/sector_ladder_{YYYYMMDD}.json` | 当日涨停总家数 |
| M4 | `<涨停池目录>/hithink_{YYYYMMDD}_limitup.json` | 逐股涨停名单（分母与第 6 格） |
| M5 | `data/ths_board.db::board + board_member` | 股票 → L2 板块的互斥归属 |
| M6 | `data/track_pool.db::sentiment` | 涨停 / 跌停家数等情绪读数 |

默认目录如上；换目录用 `--data-dir` / `--panel-dir` / `--pool-dir`（见第 6 节）。

### O · 可选

| # | 位置 | 内容 |
|---|---|---|
| O1 | `data/panel/amv_regime_latest.json` | AMV 总值 / MA10 / 多空状态 / 切换日 |
| O2 | `data/panel/position_cap_latest.json` | 仓位闸门 % |
| O3 | `data/panel/amv_breadth_latest.json` | 多头家数占比及其序列 |
| O4 | `data/ths_index.db::index_daily` | 沪 000001.SH + 深 399001.SZ 的成交额 |

---

## 3. 字段级规格

> 所有日期：目标交易日**当天**必须存在。生成器会逐份核对 `date`，任何一份停在上一交易日就整体退出——不许拿旧值顶替。

### M1 `data/panel/sector_temp_latest.json`

只消费 `level == "L2"` 的板块。

```json
{
  "date": "2026-11-20",
  "boards": [
    {"code": "881101.TI", "name": "种植业与林业", "level": "L2",
     "date": "2026-11-20", "state": "空", "pct": -1.9975}
  ]
}
```

| 字段 | 类型 | 必需 | 说明 |
|---|---|---|---|
| `date` | str `YYYY-MM-DD` | 是 | 必须 == 目标日 |
| `boards[].code` | str | 是 | 板块唯一码；M2 与 M5 用同一个 code 关联 |
| `boards[].name` | str | 是 | 展示名 |
| `boards[].level` | str | 是 | 必须为 `"L2"`，其余行忽略 |
| `boards[].date` | str | 是 | 每个板块自身也得 == 目标日 |
| `boards[].state` | str | 是 | `"多"` / `"空"`。判据按字面比较，不要用英文或数字 |
| `boards[].pct` | float | 是 | 板块指数当日涨跌幅，单位 **%**（-1.9975 表示 -2.00%） |

> 其余字段（weight / amv / ma10 等）可以不带。

### M2 `data/amv_board.db` 表 `sector_daily`

```sql
CREATE TABLE sector_daily (
  date TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
  amv REAL NOT NULL, share REAL NOT NULL, rank INTEGER,
  d1 REAL, d5 REAL, d20 REAL,
  PRIMARY KEY (date, level, code));
```

| 字段 | 单位 | 必需 | 说明 |
|---|---|---|---|
| `date` | `YYYY-MM-DD` | 是 | 目标日必须已有行 |
| `level` | 文本 | 是 | 六格取 `'L2'` |
| `code` / `name` | 文本 | 是 | 与 M1 的 code 对齐 |
| `share` | **小数**（0.0287 = 2.87%） | 是 | 该板块占全市场总量之比；同一天所有 L2 板块 Σshare ≈ 1 |
| `amv` | 与 `share` 同量纲的总量（我们用「亿元」级的元） | 是 | 只用于展示，不参与判据 |
| `d1` | **小数** | 是 | `share(今日) − share(上一交易日)` |
| `d5` | **小数** | 是 | `share(今日) − share(5 个交易日前)` |

**硬校验（生成器会重算，不一致直接退出）**：对每个 code，
`abs((share − share_prev) − d1) < 1e-9` 且 `abs((share − share_5d_ago) − d5) < 1e-9`。
所以你的适配器必须自己把 `share` 序列算出来，再由序列差分得到 d1/d5——不要用数据商现成的「资金净流入」充数。

历史要求：目标日之前至少要各有一个交易日（算 d1）与 5 个交易日（算 d5）的行，否则 d1/d5 会缺失，该板块进不了大部分格。

### M3 `data/panel/sector_ladder_{YYYYMMDD}.json`

只读两个字段，其余随意：

```json
{"trade_date": "2026-11-20", "limitup_total": 26}
```

| 字段 | 必需 | 说明 |
|---|---|---|
| `trade_date` | 是 | 必须 == 目标日 |
| `limitup_total` | 是 | **必须 == M4 的涨停总家数**（两源交叉校验，不等就退出） |

### M4 `<涨停池目录>/hithink_{YYYYMMDD}_limitup.json`

文件名严格 `hithink_YYYYMMDD_limitup.json`（日期无横线）。

```json
{
  "date": "20261120",
  "data": {
    "data": {
      "item": [
        {"ticker": "600000", "continue_day_cnt": 1, "name": "示例股份"}
      ],
      "pagination": {"total": 1}
    }
  }
}
```

| 字段 | 必需 | 说明 |
|---|---|---|
| `date` | 是 | `YYYYMMDD`，必须 == 目标日 |
| `data.data.item[]` | 是 | 逐股涨停名单，`len(item)` 必须 == `pagination.total` |
| `item[].ticker` | 是 | **6 位**股票代码（不带 .SH/.SZ），用来查 M5 |
| `item[].continue_day_cnt` | 是 | 连板数，首板填 1。用它算首板数 / 2 板+ / 市场高度 / HHI 分母 |

### M5 `data/ths_board.db` 表 `board` + `board_member`

```sql
CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER, ...);
CREATE TABLE board_member (board_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (board_code, stock));
```

| 约束 | 说明 |
|---|---|
| `board.sw_level = 2` | 只有这些行被当成 L2 板块；`code` 必须与 M1、M2 的 code 一致 |
| 一股只归一个 L2 | 实测我们的数据 0 只多属；你的数据若出现一只股属两个 L2，生成器**报错停止**（互斥假设被打破，HHI 会重复计数）。建映射时自己先合并成唯一归属 |
| `stock` 为 6 位代码 | 与 M4 的 `ticker` 对齐 |

第 6 格的分母 = 当日全部涨停家数；分子 = 归到各 L2 的家数。**归不上的涨停股计入 `unmapped`，不进分子**——所以缺失的映射会让 HHI 偏低，不是报错。覆盖率会写在产物 `coverage` 字段里，自己盯。

### M6 `data/track_pool.db` 表 `sentiment`

```sql
CREATE TABLE sentiment (trade_date TEXT NOT NULL, ts TEXT NOT NULL, ... , PRIMARY KEY (trade_date, ts));
```

| 字段 | 必需 | 说明 |
|---|---|---|
| `trade_date` | 是 | `YYYYMMDD`，必须 == 目标日 |
| `ts` | 是 | 取 `'close'` 那一行 |
| `zt_total` / `dt_total` | 是 | 全口径涨停 / 跌停家数 |
| `zt_pure` / `dt_pure` | 否 | 剔 ST 后的口径，缺失显示 null |
| `stage` / `stage_note` | 否 | 情绪阶段文本 |
| `premium` | 否 | 昨涨停今日溢价 %；我们没有源，恒空，缺失不报错 |
| `lb2plus` / `height` | 否 | 与 M4 统计交叉校验用，不一致只警告不拦 |

表可以只有这几列；生成器 `select *`，多余列不影响。

### O1 `data/panel/amv_regime_latest.json`

```json
{"date": "2026-11-20", "amv": 130227.84, "ma10": 141184.75, "state": "空",
 "pct": -2.36, "resonance": true,
 "last_switch": {"date": "2026-11-13", "mark": "多转空", "trigger": "共振", "dir": "空"},
 "recent_switches": [{"date": "2026-11-13", "dir": "空"}]}
```

| 字段 | 说明 |
|---|---|
| `amv` / `ma10` | 总量与 10 日均值，同量纲；只影响顶部总述与雷达 |
| `state` | `"多"` / `"空"` |
| `pct` | 总量当日变化 %，用于「份额迁移的价格剥离」列（可选，缺则该列 null） |
| `last_switch.date` | **必须落在 M2 的交易日序列里**，否则算不出「第几天」→ 报错 |
| `recent_switches[]` | 用于判「多转空 / 空转多」 |

### O2 `data/panel/position_cap_latest.json`

```json
{"trade_date": "2026-11-20", "final_pct": 15, "base_pct": 30,
 "cap_amount": 71039.51, "total_asset": 473596.75,
 "factors": [{"name": "多头家数", "value": "12.38% < 20%", "mult": 0.8}], "note": null}
```

### O3 `data/panel/amv_breadth_latest.json`

```json
{"date": "2026-11-20",
 "market": {"ratio": 0.1238, "multi": false, "valid": true,
            "series": [{"date": "2026-11-19", "ratio": 0.1422}]}}
```

`ratio` 是**小数**（0.1238 = 12.38%）；`series` 里至少要有目标日之前的一个点，才能算环比 pp。

### O4 `data/ths_index.db` 表 `index_daily`

```sql
CREATE TABLE index_daily (date TEXT, code TEXT, turnover REAL, ... , PRIMARY KEY (date, code));
```
需 `code ∈ {000001.SH, 399001.SZ}`、`date` 为 `YYYYMMDD`、`turnover` 单位**元**。缺该日 → 成交额一栏显示「缺源」，不报错。

---

## 4. 口径替代：你必须做一次选择

六格的 `d1` / `d5` 在我们的系统里是 **AMV 活跃市值份额的变化**（活跃市值 = 我们自建指标，按个股活跃度加权，没有公开数据源）。**这条口径你复刻不了**，也不需要复刻——你需要选一个可算的替代，并把口径写进产物。

| 替代口径 | 怎么算 | 代价 |
|---|---|---|
| **成交额份额**（推荐） | `share_i = 板块 i 当日成交额 / 当日全市场成交额` | 与 AMV 相关性最高，能保留「钱在板块间迁移」的语义；日间波动比 AMV 大 |
| 流通市值份额 | `share_i = 板块 i 流通市值 / 全市场流通市值` | 变化极慢，d1/d5 常年接近 0，六格大部分会空 |
| 涨跌幅加权份额 | 成交额 × 当日涨跌方向 | 会混入价格，不建议——六格第 4 格专门判「价与钱背离」，混了就自相矛盾 |

选定后：

1. 把口径写进产物的 `meta.caliber_note`（生成器会原样透传，面板顶部那一行会显示它）。
2. 不要把成交额写成 `amv` 字段名以外的东西——`amv` 只用于展示，语义变了不影响判据，但请在 `caliber_note` 里说明。
3. 同一份产物里口径必须唯一。不要今天成交额、明天流通市值，否则 d1 会变成两套口径的差。

### 4.1 板块来源也是口径的一部分（2026-11-20）

除了份额口径，**板块划分本身**也得标清楚——不同源的二级行业数量与名称都不一样：

| 来源 | 二级行业数 | 要凭据 | 与我们历史数据可比 |
|---|---|---|---|
| 同花顺 THS REST | 90（881xxx.TI） | 要（付费 Key，自己申请） | 是 |
| 通达信 eltdx | 128（反推配对） | 不要 | 否（划分不同） |
| 自建 | 随你 | — | 否 |

在 `amv_board.db::store_meta` 里多写一个键：

```
board_source = ths | eltdx | custom
```

面板靠它与 `caliber` / `engine` 一起判断「手上这份数据能不能和我们的结论并列看」。
**切换板来源后，历史的 `sector_daily` 不要混用**——同一张表里混两套板块划分，d1/d5 会变成板块定义变化的差，不是资金迁移。

推荐做法：探测到同花顺凭据就用 ths，没有就降级 eltdx，并把选择写进日志与 `board_source`（`tools/daily_update.py --board-source auto` 就是这么做的）。

---

## 5. 生成器会拦什么（写适配器时照着自查）

1. 任一 M 档文件缺失 → `缺源：<路径>`
2. 任一源 `date` ≠ 目标日 → `拒绝用旧值顶替`
3. M2 里 `d1/d5` 与 `share` 差重算不一致 → 直接退出
4. M3 的 `limitup_total` ≠ M4 的 `pagination.total` → 直接退出
5. M4 的 `len(item)` ≠ `pagination.total` → 直接退出
6. M5 出现一股多 L2 → 直接退出
7. O1 的 `last_switch.date` 不在交易日序列里 → 直接退出（这一条在降级模式下也拦）

不拦但会写进 `warnings`：涨停股未能归入任何 L2、`premium` 为空、成交额缺源、`sentiment.lb2plus/height` 与 M4 统计不一致。

---

## 6. 跑起来

```bash
# 1) 严格模式（生产口径，缺任一源就报错）
python tools/review_six_build.py --date 2026-11-20

# 2) 降级模式（只有 M 档，温度区留空）
python tools/review_six_build.py --date 2026-11-20 --allow-degraded

# 3) 目录不在默认位置
python tools/review_six_build.py --date 2026-11-20 \
  --data-dir /path/to/data --panel-dir /path/to/data/panel --pool-dir /path/to/pool

# 4) 只看会算出什么，不落盘
python tools/review_six_build.py --date 2026-11-20 --allow-degraded --dry-run
```

产物：`data/panel/review_six_cells_{YYYYMMDD}.json` 与 `review_six_cells_latest.json`（面板读 `_latest`）。

想看效果但手上没数据：`python tools/seed_demo.py`（生成一份自洽的演示数据集，含复盘 MD 与概念总表）。

---

## 7. 适配器边界

参考实现：`tools/data_ingest_akshare.py`。它必须满足：

- **只写数据，不调用生成器**；生成器由用户自己跑（或适配器结尾可选调用）。
- **只写契约里列出的路径**，不碰 `app/`、不改插件、不写 `data/panel` 里契约之外的文件。
- **口径写在文件里**：`meta.caliber_note` 与脚本头注释都写明用的是哪种份额口径。
- **失败不静默**：某个源拉不到就报清楚，不要用 0 或上一日值填。
- 依赖只进 `requirements-optional.txt`，不污染主 `requirements.txt`。

---

## 8. 已知边界

- 六格判据的阈值（`TOP_N`、`PCT_COLD_MAX`、`PCT_LEV_MIN`、`D1_LEV_MIN`）是我们盘中复盘时定的初值，针对 AMV 口径。换成成交额份额后波动更大，杠杆背离那格的 `|d1| ≥ 0.02pp` 门槛可能偏松——自己看两天再调，调了写在你的部署笔记里。
- 板块的 L2 划分由你的数据源决定（东财行业 ≈ 90 个，申万二级 ≈ 124 个）。数量不同只影响 HHI 的绝对值和板块名，不影响六格判据逻辑。
- 本契约不含任何行情数据与交易记录，仓库也不含。数据自备。
