# panel-v2 · 每日自动更新（调度层）

`tools/daily_update.py` 一条命令串行编排全部公开数据取数/生成脚本，`tools/schedule/` 放挂计划任务的脚手架。

| 顺序 | 做什么 | 谁在干 |
|---|---|---|
| 1 boards | 板块清单 / 成分 / 60 日份额 → `ths_board.db`、`amv_board.db`、`sector_temp_latest.json` | `build_boards_ths.py`（同花顺）或 `build_boards.py`（eltdx） |
| 2 sentiment | 涨停池 / 情绪 / 两市成交额 → `hithink_*_limitup.json`、`sector_ladder_*.json`、`track_pool.db`、`ths_index.db` | `build_sentiment.py` |
| 3 six | 六格 → `review_six_cells_<日期>.json` + `_latest.json` | `review_six_build.py --allow-degraded` |

## 1. 手动跑一次

```powershell
cd <panel-v2>
python tools\daily_update.py                  # 最新交易日，默认目录（工作区根 data/）
python tools\daily_update.py --dry-run        # 只打印每一步的命令，不执行、不落盘
python tools\daily_update.py --skip boards    # 只更新其余步骤（板块库已有）
python tools\daily_update.py --only index880008,margin_market,dragon_market
```

新增公开数据步骤（2026-12-22 补齐，全部免 Key、零私有路径）：

- `margin_market`：全市场两融日序列（`market_temp/margin_market_daily.py`，eltdx F10），紧随 `index880008` 执行以便关联全 A 成交额。
- `dragon_market`：全市场龙虎榜日汇总（`market_temp/dragon_market_daily.py`，东财公开数据中心）。
- `etf_minute`：ETF 5 分钟共振检测（`data_sources/build_etf_minute.py`，eltdx 分钟线），紧随 `etf_snapshot` 执行，产出 `etf_minute_flow_<日期>.json` 与 `_latest.json`。
- 已由现有步骤覆盖：`fupan_all_a`（`amv` 步内 `export_all_a_880008` 产出 `all_a_latest.json`）、`sector_temp`（`boards`/`amv` 产出 `sector_temp_latest.json`）、`sector_ladder` 全市场计数（`sentiment` 步产出 `sector_ladder_<日期>.json`）。
- 未并入（依赖私有凭据/本地文件或无面板消费端）：`index_flow`（需 TDX L2 280B 凭据，温度计已自动回退 `eltdx money_flow.daily('sh880008')`）、`etfsignal`（私有 `buy_signal/core.py` 未入开源版）、`sector_snap` 与 `sector_anomaly`（依赖私有 `sector_group`/概念追踪文件且 `app/` 无消费端）。

指到别处（沙盒 / 另一套数据）：

```powershell
python tools\daily_update.py --data-dir D:\panel\data --panel-dir D:\panel\data\panel --pool-dir D:\panel\pool
```

要点：

- **板块源**：`--board-source auto|ths|eltdx`，缺省 auto。有同花顺凭据（环境变量 `HITHINK_KEY` 或 `--ths-key-file <文件>`，只判存在性、不读内容）且 `build_boards_ths.py` 在位 → 走 THS（90 个板块）；否则回落 eltdx（128 个板块），并在开头打一行提示。`--board-source ths` 是硬要求，缺凭据或缺脚本会直接报错说缺什么。
  **注意（2026-11-20 实测）**：`build_boards_ths.py` 目前只写 `ths_board.db` 清单/成分，`amv_board.db::sector_daily` 与 `sector_temp_latest.json` 仍只有 `build_boards.py` 在写。所以选 THS 时 boards 会在「份额序列没到位」处硬失败，不会偷偷拿 eltdx 的份额序列顶上去（口径不同不混用）。
- **耗时**：boards ≈190s + sentiment ≈126s + six ≈3s，约 5.5 分钟。
- **退出码**：全成功 `0`；只有降级（sentiment 失败但六格跑成）`0`（汇总标黄）；boards 或 six 失败 `1`。
- **失败传播**：boards 失败 → 后续全跳过（没板块算不出六格）；sentiment 失败 → 六格照跑并标降级。
- **写盘边界**：只往 `--data-dir` / `--panel-dir` / `--pool-dir` 写，外加 `<data-dir>/logs/daily_update_<时间>.log`。

## 2. 挂每日任务

### Windows（schtasks，工作日 17:30 盘后主链 + 22:15 龙队穿透）

```powershell
# 先看一眼要执行的命令（默认就是 dry-run，不会真注册；默认同时包含 17:30 主链与 22:15 龙队穿透）
powershell -File tools\schedule\register_windows.ps1 -DryRun

# 确认无误再真注册（可自定义 -Time / -DragonTime / -DragonTaskName，或用 -SkipDragon 仅注册主链）
powershell -File tools\schedule\register_windows.ps1 -Apply -Time 17:30 -DragonTime 22:15

# 卸载
powershell -File tools\schedule\register_windows.ps1 -Unregister -Apply
```

可选参数：`-PythonPath <python.exe>`（默认取 `$env:PANEL_V2_PYTHON`，再退到 PATH 上的 python）、`-WorkDir <仓库路径>`（默认按脚本位置推断）、`-TaskName <主链任务名>`、`-DragonTaskName <龙队穿透任务名，默认 PanelV2_DragonPenetration>`、`-DragonTime <HH:mm，默认 22:15>`、`-IncludeDragon` / `-SkipDragon`。

注册出来的是「当前用户 + 仅当登录时运行 + 普通权限」，不存密码。日志写 `<仓库>\_logs\scheduled_daily_update.log` 与 `<仓库>\_logs\scheduled_dragon_penetration.log`（追加）。

### Linux / macOS（cron）

```bash
crontab -e
# 抄 tools/schedule/crontab.example 里的实际条目，把路径改成自己的：
30 17 * * 1-5 cd /opt/panel-v2 && /opt/panel-v2/.venv/bin/python tools/daily_update.py \
    >> /var/log/panel-v2/daily_update.log 2>&1; echo "[$(date '+\%F \%T')] exit=$?" >> /var/log/panel-v2/daily_update.log

# 交易日 22:15 龙队多指数穿透率官档日更（--wait-retry 应对 21:45–22:50 放数窗口）
15 22 * * 1-5 cd /opt/panel-v2 && /opt/panel-v2/.venv/bin/python -X utf8 tools/dragon_penetration_build.py --update-today --wait-retry \
    >> /var/log/panel-v2/dragon_penetration.log 2>&1; echo "[$(date '+\%F \%T')] exit=$?" >> /var/log/panel-v2/dragon_penetration.log
```

三个坑写在 `crontab.example` 里了：cron 的 PATH 极简（一律绝对路径）、cron 用系统时区（不是 `Asia/Shanghai` 就先改时区）、crontab 里 `%` 要转义。

## 3. 怎么验证跑成功了

**看汇总表**（日志尾部，或手动跑时的屏幕输出）：`boards / sentiment / six` 三行状态 + 「板块源」列 + 六格命中数。

**看产物时间戳**——比「我以为它跑了」可靠：

```powershell
# Windows
Get-ChildItem data\amv_board.db, data\ths_board.db, data\panel\sector_temp_latest.json,
              data\panel\sector_ladder_*.json, data\panel\review_six_cells_*.json |
  Sort-Object LastWriteTime -Descending | Select-Object -First 6 Name, LastWriteTime
```

```bash
# Linux / macOS
ls -l --time-style=full-iso data/amv_board.db data/panel/sector_temp_latest.json \
      data/panel/sector_ladder_$(date +%Y%m%d).json data/panel/review_six_cells_$(date +%Y%m%d).json
```

判据：`sector_temp_latest.json`、`sector_ladder_<今天>.json`、`review_six_cells_<今天>.json` 的 mtime 都应该是今天收盘后那一刻；`amv_board.db` 的 `store_meta.latest_date` 应该等于最近一个交易日：

```powershell
python -c "import sqlite3;c=sqlite3.connect('data/amv_board.db');print(dict(c.execute('select key,value from store_meta')))"
```

**看任务本身**：`schtasks /Query /TN PanelV2_DailyUpdate /V /FO LIST`（Windows）或 `crontab -l`（Linux）。
