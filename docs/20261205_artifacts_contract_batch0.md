# 2026-12-05 · 产物契约 Batch 0（改动面）

> 状态：改动面已定，等顾问 review 后落码。
> 范围：只做「一份契约 + 链尾体检 + 读白名单派生」。**不动任何写方**。

## 1. 要解决的两件事

1. 盘后那批 json 谁产、谁消费、几点前必须就位，现在没有任何一处写清楚。
2. `data/panel` 里 409 个 json、85 个写盘脚本，`ops_status.json` 的体检只有 12 项；链某一步静默失败，
   面板要等人自己发现。

## 2. 现场证据（实测，2026-12-05）

| 事实 | 证据 |
|---|---|
| `data/panel/*.json` 共 409 个 | `Get-ChildItem data\panel\*.json` |
| 在线插件通过 `manifest.data.panel` 声明的名字共 25 个 | 扫 `app/plugins/*/plugin.json` |
| 另有 5 个走 `data.json`（stock_names / hcl_latest / pinyin_index / kline_indicator_settings / watchlist_enrich_cache） | 同上 |
| 3 份盘后产物被插件直读（不经白名单）：`panel_v2/score/latest.json`、`panel_v2/thermometer/index_880008_series.json`、`panel_v2/daxiao/daxiao_latest.json` | `score/backend.py:47`、`thermometer/backend.py:124`、`daxiao/backend.py:30` |
| `ops_status.freshness` 12 项，其中 `score` 恒「未知」 | 快照 `updated_at=2026-12-04 19:21:19`，`score.state=未知` |
| `score` 未知的真因 = **路径写错**，不是没产物 | 工作树未提交的 `engine/ops/ops_status.py` 把 `_PANEL_V2_DATA` 从 `projects/panel-v2/data/panel_v2`（项目内，按规矩无数据）改成 `data/panel_v2`；文件实际 mtime `2026-12-04 16:59:31` |
| `ops_status.json` 唯一写方 = `engine/ops/ops_status.py`（链里 `opssnap` 步 + 面板 30s 重建） | `OUT_FILE` + `build(write=True)`，全仓无第二个写方 |
| 链尾顺序 = `… → evening → daxiao_index → panic → opssnap`（末步） | `engine/tools/postclose_chain.py::run_chain` Phase 3/4 + `engine/tests/test_postclose_chain.py` 断言 `calls[-1]=="opssnap"` |
| 读白名单硬编码在 `app/core/paths.py::READABLE_PANEL`（27 项）/ `READABLE_JSON`（5 项） | 全仓 `paths.READABLE_PANEL` 7 处消费（contract.py 校验、dashboard 通配路由、ops/panic_calc…） |

## 3. 契约文件

新建 `projects/panel-v2/config/panel_artifacts.json` —— **唯一真源**，同时当三件东西用：
读白名单、体检清单、归属台账。现有 12 项 freshness 是它的子集。

- 位置理由：panel-v2 是 git 仓库（契约随代码走版本），engine 侧按
  `<WS>/projects/panel-v2/config/panel_artifacts.json` 读同一份；两边都能用环境变量覆盖（测试用）。
- 路径字段一律写**相对工作区**的 posix 路径（`data/panel/xxx.json`），由读者各自拼绝对路径，
  不写盘符、不写死机器。

字段（按任务书给定，另加 `source` / `freshness_rule.date_field` 两个实现必需项）：

```json
"amv_regime_latest": {
  "key": "amv_regime_latest",
  "label": "AMV大盘双轨状态",
  "path": "data/panel/amv_regime_latest.json",
  "tier": "critical",
  "owner": "amv",
  "producer": {"chain_step": "amv_regime", "script": "夏天-activity/工具/amv_regime_export.py", "cadence": "daily"},
  "depends_on": ["amv_board"],
  "freshness_rule": {"date_field": "date", "check_by": "链 panel 段", "deadline_hhmm": "17:00", "max_lag_trading_days": 0},
  "required_keys": ["date", "state"],
  "migration": {"active_writer": "postclose_chain", "shadow_path": null}
}
```

- `source.kind = "json"`（默认）取 `date_field`（点号路径，如 `meta.trade_date`）当数据日；取不到退 mtime 日期。
- `source.kind = "db"`：`{"kind":"db","path":"data/track_pool.db","sql":"SELECT MAX(trade_date) FROM kline"}`。
  只进体检，不进 panel 读白名单（库有另一份白名单 `READABLE_DB`）。
- `consumers` **不写进契约**：由 core 启动时扫 `app/plugins/*/plugin.json` 的 `data.panel` / `data.json` 反算。
- 覆盖：25（panel）+ 5（json）+ 3（panel_v2 直读产物）+ 5（库体检）= 38 条。
- `_meta.unclaimed`：409 − 已认领 = 观察池，**只记数量与复核命令，不逐个认领**（逐个认领会把契约变成
  409 行没人维护的清单）。
- `_meta.exclusions`：按日期命名的文件族（`review_six_cells_*`、`etf_snapshot_<date>` 等）与
  Markdown 知识库（`概念追踪/`）表达不了单文件白名单，明确写出「不在本契约范围」。

## 4. 代码改动（5 个文件 + 1 个测试文件）

| 文件 | 改什么 | 为什么 |
|---|---|---|
| `panel-v2/config/panel_artifacts.json` | **新增** | 唯一真源 |
| `panel-v2/app/core/paths.py` | `READABLE_PANEL` / `READABLE_JSON` 改为从契约派生；原硬编码字典降级为 `_…_LEGACY` 回退分支 | 白名单/体检清单/台账三合一，不开第二本账 |
| `engine/ops/panel_artifacts.py` | **新增**：读契约 + 评估新鲜度（json/db 两种源）+ 输出 ops 口径行 | 评估逻辑只写一次；`ops_status.py` 与链尾共用 |
| `engine/ops/ops_status.py` | `build_freshness` 改为优先从契约取行，异常/开关关闭时执行原 12 项代码 | 保持**唯一写方**不变，字段格式一字不改 |
| `engine/tools/postclose_chain.py` | `run_chain` 末尾（`opssnap` 之后）加 `_check_artifacts()`；新增 `--health-only` 只跑体检 | 链尾体检 + 当天告警；`--health-only` 给演练留口 |
| `panel-v2/app/tests/test_panel_artifacts_contract.py` | **新增**：manifest 声明 ⊆ 契约、派生字典 ⊆/== 硬编码集、回退分支可用 | 验收①② 的守门 |
| `engine/tests/test_panel_artifacts_health.py` | **新增**：缺产物/过期 → 判 stale 且告警体含 key+chain_step+owner；DB 源；legacy 回退 | 验收③ 的守门 |

**关键设计（避免双写竞态）**：链尾体检**不写** `ops_status.json`——它只读契约、算状态、推告警。
`freshness` 那一段仍由 `ops_status.py` 这一个写方落盘，只是数据来源换成契约。
若让链尾自己覆盖写 `freshness`，面板 30s 重建会把它盖回去，一天到晚互相打脸。

告警：只对 `tier=critical` 且状态 ∈ {陈旧, 未知} 推 `PANEL_ARTIFACT_STALE`，
`dedup_key=panel_artifact:<key>:<date>`，正文带 `key / chain_step / owner / 数据日 / 文件路径`。

## 5. 回滚开关（两层）

1. `PANEL_ARTIFACTS_CONTRACT=0` → 两侧同时回退：core 拿回 `_LEGACY_READABLE_PANEL` / `_LEGACY_READABLE_JSON`，
   `ops_status` 拿回旧 12 项体检，链尾体检直接跳过（panel 侧需重启 8810；engine 侧下次链启动生效）。
2. `OPS_FRESHNESS_SOURCE` 不单开——新鲜度口径本来就该两边一致（顾问 Q1），只留一个开关，
   避免「面板走旧、告警走新」的脑裂。

默认模式**不静默降级**：契约缺失 / 语法错 / 字段缺失 / 路径越界 → 启动即 RuntimeError。
理由：白名单被悄悄换成旧副本，等于新登记的产物「声明了却读不到」，症状藏在插件健康页里；
启动就报错远好于线上带病跑。回滚要人明确动手，不靠文件丢了自动发生。

演练入口：`python engine/tools/postclose_chain.py --health-only`
（配 `PANEL_ARTIFACTS_PATH` 指向临时契约副本可只让某条 critical 失真；**该模式不推告警**，
不吃当天真实链尾的告警额度。非交易日自动退到最近交易日体检。）

## 6. 验收

| # | 验收项 | 怎么证 |
|---|---|---|
| ① | 在线插件实际读的盘后 json 100% 纳入契约 | 测试扫 23 个 `plugin.json` 的 `data.panel`/`data.json` 断言 ⊆ 契约键 |
| ② | `freshness` 的「未知」= 0 | 契约给 score/thermometer 显式 `date_field`（`meta.asof` / `meta.merged_last`），不再靠 mtime 猜；跑一次 `ops_status.py --print` 看 12+ 项无「未知」 |
| ③ | critical 缺失/过期当天告警且带 key+chain_step+owner | 临时契约副本演练 + 单测断言告警正文 |
| ④ | panel-v2 无回归 | `pytest app/tests`（365 过）+ 20 个插件测试目录（1772 过）；`engine/tests/test_postclose_chain.py` 无需改（体检是 `main()` 内联，不入 `STEP_IDS`，`calls[-1]` 仍是 `opssnap`） |

## 7. 本批不做（Batch 1/2 边界）

- 不做「一次取数门面把新鲜度一起带出来」（Batch 1）。
- 不动任何写盘脚本、不搬 engine 脚本进 panel-v2、不加计划任务/常驻进程。
- 盘中的配额影子记账、双源真值裁定、写方迁移（Batch 1/2）。

## 8. 落码后实测（2026-12-05 23:30）

- 一次全量体检：38 条，非新鲜 4 条，critical 未就位 1 条；`ops_status.freshness` 38 条，**未知 0 条**。
- 现场捞到的真问题：**`daxiao`（大霄观测产物）数据日停在 2026-12-03** —— 12-04 那天 `daxiao_obs`/`daxiao_index`
  没把产物刷到当天。这正是本批要的「当天就知道」，以前没人看得见。
- 演练（临时契约副本，不碰生产产物、不推告警）：
  - 缺失：`selection_latest` 指向不存在文件 → critical 未就位，日志带 `key/owner=selection/step=selectionsnap`；
  - 过期：文件 mtime 是今天、内部 `date=20261128` → 判陈旧（证明**没有**退回 mtime）。
- 回退：`PANEL_ARTIFACTS_CONTRACT=0` → 两侧拿回旧白名单与旧 12 项（单测覆盖）。

## 9. 与初版方案的差异（顾问复核后改的）

1. 体检**不写** `ops_status.json`，只告警；freshness 仍由 `ops_status.py` 唯一写（防面板 30 秒重建打脸）。
2. `date_field` 取不到**不回退 mtime**，直接判陈旧；文件缺失/损坏/缺必填键一律陈旧，不落「未知」。
3. 人工维护物（作战表/自选池/筛选偏好/预警计划/ETF 映射/拼音索引）改 `exists_only`，放弃「宽松滞后天数」。
4. 删掉本批不消费的 `migration` 字段；`producer` 只留 `chain_step` + `cadence`，链步骤存在性由单测硬断言。
5. 契约加 `whitelist_group`，派生严格按组过滤（`direct`/`db` 不得混进读白名单）。
6. 告警去重键用目标交易日 `date_compact`，且只在交易日推。
7. 回滚只留一个开关（`PANEL_ARTIFACTS_CONTRACT`），契约坏了**硬失败**不静默降级。
