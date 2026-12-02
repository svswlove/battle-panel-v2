# 通达信 L2 `.cah` 取数

把通达信客户端缓存的 L2 逐日数据（`.cah`，88 字节/条）从 7709 行情端口直接拉下来，落成本地文件。
取回内容与客户端自己缓存的文件字节级一致，所以下游解析器不必区分来源。

目录里两个脚本：

| 文件 | 干什么 |
|---|---|
| `tdx_l2_cred.py` | 生成 `cmd=0x000b` 要的 280 字节凭据 blob（Blowfish-ECB） |
| `tdx_l2_fetch.py` | 建连 → 鉴权 → 拉 `.cah`，可选与本地客户端缓存逐字节比对 |

协议链路（全部在 7709）：

```
TCP <host>:7709
  -> cmd=0x000b  280B 凭据
  -> cmd=0x0fdb  30B 身份帧（GBK「通达信」+ f32 7.73 + 'zyb64'）
  -> cmd=0x0fcc  20B 请求体（市场 + 6 位代码 + 条数 700 + u16 回退偏移）
  <- 16B 传输头 + zlib 体
  => 解压后 24B 帧头 + N×88B 记录；去掉 24B 头即客户端原生 .cah
```

## 前置条件

- Python 3.10+，依赖 `pycryptodome`（`pip install pycryptodome`）
- 本机装有通达信客户端：要它的主站列表、二进制里的密钥、登录后的 token——这三样都得你自己从**自己的**客户端取
- 能出网连 7709

## 1. 配 `TDX_HOME`

脚本不硬编码任何客户端路径，全靠环境变量 `TDX_HOME` 指到安装目录：

```
set TDX_HOME=D:\tdx                      # cmd
$env:TDX_HOME='D:\tdx'                   # PowerShell（当前会话）
```

该目录下应当有：

```
%TDX_HOME%\zd_zyb\Connect.cfg     # [HQHOST] 段的主站列表
%TDX_HOME%\zd_zyb\vipdoc          # 客户端数据目录，只有 --verify 用，只读
```

没设 `TDX_HOME` 时脚本会直接报错并提示该配什么；也可以用 `--cfg <Connect.cfg 路径>` 单独指定配置，
或 `--host ip[:port]` 跳过配置直连一台主站。

## 2. 先生成凭据

凭据不随仓库分发，本机生成一份即可（同一台机器上长期可用）。

**密钥**：通达信客户端的硬编码常量，20 字节，位于 `TdxW.exe` 的 `.rdata` 段，RVA `0x90B0E0`。
本仓库不保存它，脚本也不会内置默认值；用十六进制编辑器或调试器跳到该 RVA 读 20 字节即可。
拿到后放进环境变量或文件：

```
set TDX_L2_KEY=<20 字节密钥>                     # 或 40 位十六进制文本
python tools/data_sources/tdx_l2_cred.py --key-file key.txt --token <token> --out ...   # 也可以走文件
```

**token**：客户端登录后的 SSO token，12 字节 ASCII。从内存或一次抓包里读一次就行，
同一台机器多次重启保持不变；换机是否变化未验证。

```
python tools/data_sources/tdx_l2_cred.py ^
    --token <12 字节 token> ^
    --out tools/data_sources/_out/l2_cred_blob.bin
```

产物默认落在 `tools/data_sources/_out/l2_cred_blob.bin`（该目录已在 `.gitignore` 里）。
想确认生成的东西读得回来：

```
python tools/data_sources/tdx_l2_cred.py --check tools/data_sources/_out/l2_cred_blob.bin
```

## 3. 用法

```bash
# 单票：最新 700 条
python tools/data_sources/tdx_l2_fetch.py --code 600036

# 多票：复用同一条连接
python tools/data_sources/tdx_l2_fetch.py --code 600036 --code 300750 --code 000001

# 深窗口：2100 条 = off 1400/700/0 三个窗口拼接
python tools/data_sources/tdx_l2_fetch.py --code 600036 --records 2100

# 单窗但末条往回退 700 个交易日（等同于客户端按方向键缩小 K 线的动作）
python tools/data_sources/tdx_l2_fetch.py --code 600036 --offset 700

# 与客户端本地缓存逐字节比对（需要 TDX_HOME 指向装过客户端的那份）
python tools/data_sources/tdx_l2_fetch.py --code 600036 --verify

# 计时：首票含建连+鉴权，后续票是同连接往返
python tools/data_sources/tdx_l2_fetch.py --code 600036 --code 300750 --bench --repeat 3
```

常用参数：

| 参数 | 含义 |
|---|---|
| `--code` | 6 位代码，可重复；也接受 `sh600036` / `sz000001` |
| `--offset N` | 交易日回退偏移：窗口末条 = 最新往前 N 个交易日，0 = 最新 |
| `--records N` | 深窗口总条数，按 700 一窗多次取再拼接 |
| `--cred-file` | 凭据 blob 路径，默认 `_out/l2_cred_blob.bin` |
| `--cfg` / `--host` | 指定配置文件 / 直接指定主站 |
| `--verify` | 与客户端本地 `.cah` 比对（按日期交集逐字节比） |
| `--out` | 落盘目录，默认 `tools/data_sources/_out/l2_cah` |
| `--per-conn` | 每条连接最多发几次取数请求后主动重连，默认 8 |
| `--no-write` / `--quiet` | 只拉不落盘 / 不打印过程 |

输出文件名：`sh600036.cah`、深窗口加后缀 `sh600036_2100.cah`、`--offset` 加 `sh600036_off700.cah`。

## 4. 数据格式

- 单条 88 字节，偏移 0 是 u32 交易日序号（升序，非 YYYYMMDD）
- 本工具产出的文件 = N×88 字节（单窗 700 条，深窗口 N×700 条），无额外头尾；24 字节帧头在落盘前已剥掉
- 深窗口拼接后断言日期严格升序，切窗假设不成立会直接报错，不会返回错序数据
- 客户端自己的 `vipdoc/.../eday/*.cah` 会跨日累积，条数可能远超 700（实测一份样本 2478 条、回溯到 2016 年）；`--verify` 因此按日期交集逐字节比，而不是要求整体相同

## 5. 已知边界

- **同一连接第 11 次取数必被服务端断连**：是计数制，跟速率、等待时长都无关（连发 10 次后睡 20 秒再发第 11 次照样被关）。所以脚本默认每连接发 8 次就主动重连，留 2 次余量；`--per-conn` 可调，但调到 10 就没有重试余地了。
- **每窗口固定 700 条**，要更长历史只能靠 `--offset` / `--records` 多窗拼；服务端给不出更早数据时会报「历史不足」。客户端本地 `.cah` 条数会超过 700，那是它自己日积月累攒的，不是服务端一次给的。
- **`--offset` 是交易日回退，不是自然日**，返回的是那一窗的 700 条，不是截断后的前 N 条。
- **token 可能过期或换机失效**（未验证），失效表现为 0x000b 被拒，重新取一次 token 再生成凭据即可。
- 只做单线程串行；大批量（全市场）要自己加并发控制和失败重取，本目录不做。
- 连接级异常（超时 / 被关）会自动重连重试一次；数据级不符（长度、条数、日期序）不重试，那是口径问题，该报错。

实测记录：拉 `sh601595` 最新窗口 700 条，与客户端本地 `.cah` 在 **689 个重叠交易日逐字节一致**；`--records 2100` 拼出 20180327..20261120 共 2100 条，窗口衔接无重叠无缺口。

## 6. 边界声明

本目录只提供**怎么把数据取下来**。

- `.cah` 到筹码峰、指标、图形的解析与聚合由面板 K 线插件负责，不在本目录。
- 不提供账号、不提供 token、不提供代取服务；能不能取到取决于你自己的客户端与网络。
- 密钥与 token 一律走环境变量或本机文件，**不要提交进任何仓库**。`.gitignore` 已排除 `tools/data_sources/_out/`、`*.cah`、`*.blob`。

---

## 7. 板块骨架：`build_boards.py`（板块清单 / 成分 / 板块日线）

一条命令把六格的 M1 / M2 / M5 三份源建出来，不动 `app/`、不跑生成器。

| 契约 | 产出 |
|---|---|
| M5 | `{data_dir}/ths_board.db`：`board`(L2) / `board_member` / `concept` / `concept_member` / `broad_index` / `broad_index_member` |
| M2 | `{data_dir}/amv_board.db::sector_daily`（share / d1 / d5 / d20）+ `store_meta` |
| M1 | `{panel_dir}/sector_temp_latest.json`（L2 板块 + 涨跌幅 + 多空） |

```powershell
python tools\data_sources\build_boards.py                       # 默认 {WS}/data，近 60 交易日
python tools\data_sources\build_boards.py --dry-run             # 只取数算数，不落库不落盘
python tools\data_sources\build_boards.py --data-dir D:\d --out-panel D:\d\panel --days 60
python tools\data_sources\build_boards.py --no-concepts --no-broad   # 省掉 F10/概念那两段
```

### 7.1 L2 板块怎么定（别信「从全部里按 code 段推断」）

`board_quotes` 的合法分类有 8 个，但**实测 `二级行业` / `一级行业` / `三级行业` / `880行业` / `地区` 全部返回 0 行**；
`全部` 427 行恰好 = `概念`(269) ∪ `风格`(158)，零交集——**那个口径里根本没有行业板块**，所以推不出来。走三级回退：

1. **候选**：`codes.indices('sh')` 里 `881` 开头的指数，实测 467 只，名字就是通达信二级行业名（煤炭开采 / 焦炭加工 / 油气开采 …）。
2. **归属**：`tdxhy.cfg` 第 6 列 X 码前 5 位（`X` + 4 位）当二级行业分组，实测 128 组、A 股 5584 只全部有且只有一个 X 码 —— 一股天然只归一组。
   这个文件由 eltdx 自己从 7709 下载，落在 `{data_dir}/.eltdx_cache/`（脚本首次运行自动触发）。
3. **架桥**：同组成分股当日成交额之和 vs 板块指数当日成交额，最近 3 个交易日的相对误差应 ≈ 0（实测 ≤5.1e-8）。
   据此做 1:1 贪心配对，阈值 `1e-4`。配上 128/128；匹配不上的候选（实测 339 只，更细的指数）**不冒充 L2**，只进 `_errors` 明细。

不写死任何名称映射表。`l1` 列存通达信一级分组码（`X10` 这类）+ `l1_src='tdxhy-x2'`，**不虚构申万一级名**。

### 7.2 份额口径

- `share = 板块当日成交额 / 当日全部 L2 板块成交额之和`（**成交额份额**，不是 AMV）。板块成交额取 881 指数日线的 `amount`（元）。
- `d1 / d5 / d20` 全部由同一份 share 序列差分而来，**落库后回读重算**校验，要求 < 1e-9。
- `amv` 列存的是板块成交额（元）——这列只用于展示，不参与判据。
- `store_meta` 一定写这四条：`caliber=成交额份额（eltdx 板块成交额）`、`engine=turnover_share v1（非 AMV）`、`latest_date`、`init_date`。
  `engine` 不含 `v9`，所以面板会挂「非 AMV 口径」提示条 —— 这是**正确行为**。另写 `first_date / l2_boards / days / source / l2_rule / generator / built_at`。

### 7.3 多空与涨跌幅

`state = '多' if 收盘 > MA10(收盘, 含当日) else '空'`；`pct` 一律用板块指数日线自算（收盘/昨收−1），
不用 `board_quotes.change_pct`（盘后可能为 None）。取不到的 pct 不写 None，直接记账并剔出该板块。

### 7.4 实测（2026-11-20 收盘后）

| 项 | 值 |
|---|---|
| L2 板块 | 128（配对 128/128，最大相对误差 5.11e-08） |
| 概念 / 宽基 | 269（成分 46882 行）/ 8（成分 1100–1600 行，F10 每次可能掉 1–2 个指数） |
| `board_member` 行数 | 5584（一股多 L2 冲突 0 只） |
| `sector_daily` | 7680 行 = 60 天 × 128 板块（2026-08-21 … 2026-11-20），当日 Σshare = 1.000000 |
| 最大 \|d1 误差\| | 0.000e+00（落库回读重算） |
| 耗时 | 182–233s（个股日线 81–100s + 概念成分 20–23s，其余几秒） |
| 六格 | 带着这套源跑 `review_six_build.py --allow-degraded --dry-run` 一次通过：格1=12 格2=35 格3=0 格4=40 格5=1 HHI=0.082 |

### 7.5 踩过的坑

- **北交所全在 `92` 号段**：按「9 开头 = 沪市」判会把 358 只推成 `sh92xxxx`，取回 0 根 bar，行业分组成交额系统性偏低 1e-3 量级，配对全线失败。现在个股一律用行情端自带的 `full_code`，本地不猜市场。
- **`helpers.board_members()` 给的是「分红记录」不是成分**：880515 返回 124 条记录 / 80 只股票，而真实成分 88 只。概念成分改用 `board_member_quotes()`（读本地板块资料，带完整性校验），实测 269/269 全拿到、通达信88 = 88 只、1 秒 5 个。
- **F10 网关（`index_members` / `board_members`）会整片超时**：宽基成分是唯一走 F10 的地方，单指数最多试 2 次、连续 3 个失败就收手，行照写、`n_members` 记 0，不拿超时拖死整条链路。
- **`000001` 上证指数别当宽基去拉**：2229 只成分、20+ 页，实测必超时。要的是「能当板块看」的组合。

---

## 8. 两种板块来源怎么选

`ths_board.db` 有两套建法，选哪个决定六格里板块的**名字和数量**：

| | 同花顺（`build_boards_ths.py`） | eltdx（`build_boards.py`） |
|---|---|---|
| 二级行业数 | 90 | 128（反推配对） |
| 要 Key | 要（付费，自己去申请） | 不要 |
| 和我们历史数据可比 | 是 | 否（板块划分不同） |
| 成分覆盖 | 完整 | 完整 |

- **同花顺那套**就是 `data/ths_board.db` 的口径：90 个二级行业码（881xxx）和名字跟生产库逐个一致（2026-11-20 实测 90/90、0 差异），所以接得上历史 `sector_daily`、历史复盘和六格。
- **eltdx 那套不要 Key**，靠 881 板块指数与 `tdxhy.cfg` 分组做成交额比对反推，配出 128 个二级行业——数量多 38 个，但划分和命名都不是同花顺的，跟历史数据不可比。
- 两个脚本都只建**板块骨架**。`build_boards.py` 另外写 `amv_board.db::sector_daily` 和 `sector_temp_latest.json`；`build_boards_ths.py` **这两样都不写**，也不碰 AMV / 份额 / 日线。

**切换来源必须换干净的 `--data-dir`，历史 `sector_daily` 绝不混用。** 那张表按 `code` 存，两套的板块码都长 `881xxx` 但含义不同——同一个 code 在两套里不是同一个板块，混着跑等于把两个口径拼进一条时间序列，份额和排名会出现无法解释的跳变。

### 8.1 `build_boards_ths.py`（同花顺 REST）

```powershell
# 冷跑一次：723 次请求，约 3 分钟
python tools\data_sources\build_boards_ths.py --key-file D:\keys\hithink.json --data-dir D:\ths_data

# 当天再跑走缓存（1~2 秒）；要强制重拉加 --force
python tools\data_sources\build_boards_ths.py --key-file D:\keys\hithink.json --data-dir D:\ths_data

# 只验链路不落库 / 只要 90 个二级行业
python tools\data_sources\build_boards_ths.py --dry-run
python tools\data_sources\build_boards_ths.py --no-l3 --no-concepts --no-broad
```

| 参数 | 作用 |
|---|---|
| `--data-dir` | 落 `{data_dir}/ths_board.db`，默认 `{WS}/data` |
| `--key-file` | 凭据 JSON（见下），也可用环境变量 `HITHINK_KEY` |
| `--dry-run` | 只取数报数，不写库 |
| `--no-concepts` | 跳过概念清单与成分（省 390 次请求） |
| `--no-l3` | 跳过三级行业成分（省 230 次请求，只留 90 个二级） |
| `--no-broad` | 跳过宽基成分 |
| `--force` | 忽略当日缓存，全部重拉 |

**Key 怎么给。** 去同花顺开放平台（`fuyao.aicubes.cn`）申请「A股指数 / a-share-index」权限，拿到的 `X-api-key` 写进一个 JSON：

```json
{"headers": {"X-api-key": "<你的 key>"}}
```

也接受 `{"api_key": "<你的 key>"}` 或纯一行 key 文本。**key 文件放仓库外，别提交**。脚本不内置 Key，日志、缓存、数据库里都不会出现它（Key 走请求头，不进 URL）。

**写哪几张表。** `board`（90 二级 + 230 三级）/ `board_member` / `concept`（390，885+886 段）/ `concept_member` / `broad_index`（11）/ `broad_index_member`，形状与 `build_boards.py` 的 `ths_board.db` 逐字一致。

**替换范围。** 只删自己的号段：`board` 的 881/884、`concept` 的 885/886、`broad_index` 自己那几个 code。生产库里 999 自建概念（32 条）和 `ALL` / `880823.SH` 这类别的来源的行**不动**，但会在日志里点名报出来——看到「表里还有非本次来源的行」就该换干净目录。

**`l1` 不归它管。** 同花顺没有一级行业，脚本**不虚构**申万一级：新写行 `l1=NULL, l1_src='none'`；表里同 code 已有的申万归属（`sw` / `child-vote` / `parent`）原样保留，`tdxhy-x2` 这类别的来源不继承。要一级行业就自己映射后回写。

**缓存与失败。** 清单与成分按天缓存在 `tools/data_sources/_out/ths_cache/{YYYY-MM-DD}/`（已 gitignore，超 7 天自动清），`--force` 绕过。某个板块成分拉不到 → 记 `_errors`、该板块不写；连续 5 个拉不到 → 整轮中止、不落半成品；Key 无效立刻停（服务端回 `code=2003 Invalid or revoked API key`）。

### 8.2 实测对照（2026-11-20 收盘后）

| 项 | 新脚本 | 生产 `data/ths_board.db` |
|---|---|---|
| 二级行业 | 90（成分 5581 行） | 90（成分 5580 行） |
| 三级行业 | 230（成分 4712 行） | 230（成分 4711 行） |
| 概念 | 390（成分 70691 行） | 422 = 390 THS + 32 自建 999 段（THS 段同为 70691 行） |
| 宽基 | 11（成分 7289 行） | 12（多 `ALL` / `880823.SH` 两个非 THS 来源） |
| 二级行业码与名字 | 与生产库 90/90 逐个一致，0 差异 | — |
| 冷跑耗时 | 179s（723 次请求，0 失败） | — |
| 当日缓存重跑 | 1.0~1.2s | — |

成分的零星差异来自日期：L2 差 1 行、`000001.SH` 差 3 只，是 11-15 → 11-20 之间新上市的票（新库里多出来的是 `920067`），不是口径问题。概念 THS 段的成分集合与生产库**逐行一致**（双向差集均为 0）。


