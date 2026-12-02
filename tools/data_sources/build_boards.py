# -*- coding: utf-8 -*-
"""板块骨架取数 · 板块清单 / 成分 / 板块日线（源：eltdx 通达信 7709）。

产出两份库 + 一份 JSON（形状对齐 `docs/DATA_CONTRACT.md` §3 的 M1 / M2 / M5）：

| 契约 | 路径 | 内容 |
|---|---|---|
| M5 | `{data_dir}/ths_board.db` | `board`(L2) / `board_member` / `concept` / `concept_member` / `broad_index` / `broad_index_member` |
| M2 | `{data_dir}/amv_board.db::sector_daily` | 板块份额日序（share / d1 / d5 / d20） |
| —  | `{data_dir}/amv_board.db::store_meta` | 口径标识，面板 `/api/caliber.json` 靠 `engine` 判口径 |
| M1 | `{panel_dir}/sector_temp_latest.json` | L2 板块清单 + 当日涨跌幅 + 多空状态 |

## L2 板块怎么定（判定规则，按顺序）

1. `helpers.board_quotes()` 的合法分类只有 `('概念','风格','地区','一级行业','二级行业','三级行业','880行业','全部')`。
   **实测（2026-11-20，eltdx 3.3.2）：`二级行业` / `一级行业` / `三级行业` / `880行业` / `地区` 全部返回 0 行**，
   `全部` = 427 行且恰好 = `概念`(269) ∪ `风格`(158)，两者零交集。
   也就是说 `board_quotes` 的口径里**根本不存在行业板块**，靠 code 段/名称从 `全部` 里“推断”二级行业是不可能的
   （427 行里没有一行是行业）。所以走下面的回退。
2. **L2 候选 = 板块指数表 `codes.indices('sh')` 里以 `881` 开头的指数**：实测 467 只，名称是通达信二级行业名
   （煤炭开采 / 焦炭加工 / 油气开采 …），`bars.get('sh881xxx')` 拿得到日线（含成交额 amount）。
3. **归属（谁属于哪个板块）= `tdxhy.cfg` 第 6 列的 X 码前 5 位**（该文件由 eltdx 自己从 7709 下载到板块资料缓存，
   本脚本首次运行时自动触发下载）。实测 5670 行、A 股 5584 只全部有且只有一个 X 码，**一股天然只归一组**。
4. **候选板块 ↔ 行业分组的桥 = 成交额逐日比对**：同一组成分股当日成交额之和，与板块指数当日成交额，
   在最近若干个交易日的相对误差应 ≈ 0（实测 128/128 组都 ≤ 5e-8）。据此做 1:1 贪心指派，阈值 `1e-4`。
   匹配上的 128 个板块才写进 `board(sw_level=2)`；匹配不上的候选（实测 339 只，是三级/更细的指数）不冒充 L2，
   只计入 `_errors` 里的明细。**不用名称猜、不用硬编码映射表。**
5. `l1` 列存的是通达信一级分组码（`X` + 2 位，如 `X10`），`l1_src='tdxhy-x2'`。
   我们用的是通达信源，**不虚构申万一级名**——要申万名请自己映射。

## 份额口径（重要）

- `share = 板块当日成交额 / 当日全部 L2 板块成交额之和`（**成交额份额**，不是 AMV）。
  板块成交额取 881 板块指数日线的 `amount`（元），不是成分股求和（两者实测一致，见上一步）。
  当且仅当某板块当日缺 bar 时该板块当日不出行，分母只统计当日有 bar 的 L2 板块。
- `d1 = share(今) − share(上一交易日)`；`d5 = share(今) − share(5 个交易日前)`；`d20` 同理。
  **全部由同一份 share 序列差分得到**，落库后再回读校验，误差必须 < 1e-9。
- `amv` 列存的是**板块成交额（元）**——这列只用于展示，不参与判据；语义变更是因为口径换成了成交额份额。

## store_meta（面板靠它判口径）

| key | 值 |
|---|---|
| `caliber` | `成交额份额（eltdx 板块成交额）` |
| `engine` | `turnover_share v1（非 AMV）` ← **不含 `v9`，面板会挂「非 AMV 口径」提示条，这是对的** |
| `latest_date` | 本次落库的最新交易日 |
| `init_date` | 首次建库日期（本脚本跑成功的那天） |
| 其余 | `first_date` / `l2_boards` / `days` / `source` / `l2_rule` / `generator` / `built_at` |

## 多空状态（`sector_temp_latest.json`）

`state = '多' if 收盘 > MA10(收盘, 含当日) else '空'`。MA10 取板块指数日线最近 10 根收盘的算术均值；
不足 10 根时用现有根数（≥3）算并在 `_errors` 里记一条，不拿 0 顶。
`pct` 一律取板块指数日线（收盘 / 昨收 − 1）× 100，**不用 `board_quotes` 的 `change_pct`**（盘后可能为 None）。

## 用法

```powershell
python tools\\data_sources\\build_boards.py                       # 默认 {WS}/data，近 60 交易日
python tools\\data_sources\\build_boards.py --dry-run             # 只取不算写，报数
python tools\\data_sources\\build_boards.py --data-dir D:\\d --out-panel D:\\d\\panel --days 60
```

耗时（实测 2026-11-20，全量）：行情清单 1s + 467 只板块指数 60 根 8s + 全市场 5584 只日线（用于配对）81s
+ 269 个概念成分 51s + 宽基 ~10s，合计约 2.5 分钟。`--no-concepts` / `--no-broad` 可跳过后两段。
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]           # panel-v2
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = WS / "data"

# ---------------------------------------------------------------- 口径常量
L2_INDEX_PREFIX = "881"        # 通达信二级行业板块指数号段
MATCH_BARS = 3                 # 配对用最近 N 个交易日的成交额（多取几天抗停牌）
MATCH_ERR_MAX = 1e-4           # 配对相对误差上限（实测 ≤5e-8，留 3 个数量级余量）
MIN_MATCH_DAYS = 2             # 至少要有几天可比才认
SW_LEVEL_L2 = 2
LEVEL = "L2"

# 宽基指数：这里只列**指数代码**（不是行情数字），名称一律从行情端实时解析，解析不到就跳过并报错。
# 刻意不放 000001（上证指数 2229 只成分，F10 要翻 20+ 页，实测必超时）；宽基要的是“能当板块看”的组合。
BROAD_INDEX_CODES: Tuple[Tuple[str, str], ...] = (
    ("000300", "sh"), ("000905", "sh"), ("000852", "sh"), ("000016", "sh"),
    ("000688", "sh"), ("399001", "sz"), ("399006", "sz"), ("399005", "sz"),
)

CALIBER = "成交额份额（eltdx 板块成交额）"
ENGINE = "turnover_share v1（非 AMV）"

ERRORS: List[Dict[str, str]] = []
MISSED_GROUPS: List[Tuple[str, int]] = []      # 没配上板块指数的行业分组（明细进汇总）


# ---------------------------------------------------------------- 小工具
def _err(stage: str, msg: str) -> None:
    ERRORS.append({"stage": stage, "msg": msg})
    print(f"  [err:{stage}] {msg}")


def _log(msg: str) -> None:
    print(msg, flush=True)


def _now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def _full(code: str) -> str:
    """6 位代码 → eltdx 的 <market><code>。**只用于板块指数**：个股一律用行情端自带的 full_code。

    踩过的坑：北交所现在全在 `92` 号段，按「9 开头=沪市」判会把 358 只北交所股票全推成 `sh92xxxx`，
    取回 0 根 bar，于是行业分组成交额系统性偏低、配对全线失败（误差 1e-3 量级）。
    所以这里的规则先排除 `92`，个股则根本不走这条路径。
    """
    code = str(code).strip().lower()
    if len(code) == 8 and code[:2] in ("sh", "sz", "bj"):
        return code
    if code.startswith("92"):
        return "bj" + code
    if code.startswith(("88", "6", "9", "5")):
        return "sh" + code
    if code.startswith(("399", "0", "3", "1", "2")):
        return "sz" + code
    if code.startswith(("4", "8")):
        return "bj" + code
    raise ValueError(f"无法判定市场：{code!r}")




# ---------------------------------------------------------------- 取数
def _client():
    """建连前先把板块资料缓存目录钉死，tdxhy.cfg 才会落在可预期的位置。"""
    from eltdx import Client  # 延迟导入：--help 不需要装 eltdx

    os.environ.setdefault("ELTDX_BOARD_DATA_DIR", str(BOARD_CACHE))
    return Client(timeout=15)


def ensure_board_cache(client, cache_dir: Path) -> Optional[Path]:
    """确保 tdxhy.cfg 在位。返回路径，拿不到返回 None。"""
    cfg = cache_dir / "tdxhy.cfg"
    if cfg.is_file() and cfg.stat().st_size > 0:
        return cfg
    try:
        client.helpers.board_quotes(category="概念")      # 触发 eltdx 自己下载板块资料
    except Exception as exc:                              # noqa: BLE001
        _err("cache", f"触发板块资料下载失败：{type(exc).__name__}: {exc}")
    if not (cfg.is_file() and cfg.stat().st_size > 0):
        try:
            payload = client.resources.download_file("tdxhy.cfg")
            if isinstance(payload, (bytes, bytearray)) and payload:
                cache_dir.mkdir(parents=True, exist_ok=True)
                cfg.write_bytes(bytes(payload))
        except Exception as exc:                          # noqa: BLE001
            _err("cache", f"直接下载 tdxhy.cfg 失败：{type(exc).__name__}: {exc}")
    return cfg if cfg.is_file() and cfg.stat().st_size > 0 else None


def fetch_board_universe(client) -> Dict[str, Any]:
    """板块清单：全部 / 概念 / 风格 各一次，并记录行业类分类的实测行数。"""
    out: Dict[str, Any] = {"concepts": [], "styles": [], "industries": {}, "prepared_date": None}
    try:
        table = client.helpers.board_quotes(category="全部")
        out["prepared_date"] = str(table.prepared_date)
        out["all_count"] = table.count
    except Exception as exc:                              # noqa: BLE001
        _err("quotes", f"board_quotes(全部) 失败：{type(exc).__name__}: {exc}")
    for cat in ("概念", "风格"):
        try:
            rows = client.helpers.board_quotes(category=cat).rows
            out["concepts" if cat == "概念" else "styles"] = [
                {"code": r.code, "name": r.name} for r in rows
            ]
        except Exception as exc:                          # noqa: BLE001
            _err("quotes", f"board_quotes({cat}) 失败：{type(exc).__name__}: {exc}")
    for cat in ("二级行业", "一级行业", "880行业"):
        try:
            out["industries"][cat] = client.helpers.board_quotes(category=cat).count
        except Exception as exc:                          # noqa: BLE001
            out["industries"][cat] = f"ERR {type(exc).__name__}"
    return out


def fetch_index_names(client) -> Dict[str, str]:
    """三市指数表 → {6 位代码: 名称}。"""
    names: Dict[str, str] = {}
    for mkt in ("sh", "sz", "bj"):
        try:
            for row in client.codes.indices(mkt):
                names.setdefault(str(row.code), str(row.name))
        except Exception as exc:                          # noqa: BLE001
            _err("index", f"codes.indices({mkt}) 失败：{type(exc).__name__}: {exc}")
    return names


def fetch_stock_universe(client) -> Tuple[set, Dict[str, str], Dict[str, str]]:
    """A 股全清单 → (6 位代码集合, 代码→名称, 代码→行情端 full_code)。"""
    try:
        rows = client.codes.latest_stock_list()
    except Exception as exc:                              # noqa: BLE001
        _err("universe", f"latest_stock_list 失败：{type(exc).__name__}: {exc}")
        return set(), {}, {}
    pick = [r for r in rows if str(getattr(r, "category", "")) == "a_share"]
    codes = {str(r.code) for r in pick}
    names = {str(r.code): str(r.name) for r in pick}
    full = {str(r.code): str(r.full_code) for r in pick if getattr(r, "full_code", None)}
    return codes, names, full


def fetch_bars(client, codes: Sequence[str], count: int, label: str,
               full_map: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """批量日线 → {6 位代码: [bar, ...]}（只收非空）。个股传 full_map，别让本地规则猜市场。"""
    if not codes:
        return {}
    t0 = time.time()
    try:
        raw = client.bars.get([(full_map or {}).get(c) or _full(c) for c in codes],
                              period="day", count=count)
    except Exception as exc:                              # noqa: BLE001
        _err("bars", f"{label} 批量取日线失败：{type(exc).__name__}: {exc}")
        return {}
    out: Dict[str, Any] = {}
    empty = 0
    for full_code, page in raw.items():
        n = int(getattr(page, "count", 0) or 0)
        if not n:
            empty += 1
            continue
        out[full_code[2:]] = list(page.bars)
    _log(f"  · {label}: {len(out)} 只拿到日线（{empty} 只空），{time.time() - t0:.1f}s")
    return out


def load_groups(cfg: Path, universe: set) -> Dict[str, List[str]]:
    """tdxhy.cfg → {X 码前 5 位: [6 位代码]}（只保留 A 股全清单里有的）。"""
    groups: Dict[str, List[str]] = collections.defaultdict(list)
    for line in cfg.read_text(encoding="gbk", errors="replace").splitlines():
        parts = line.split("|")
        if len(parts) < 6:
            continue
        stock, xcode = parts[1].strip(), parts[5].strip()
        if len(stock) != 6 or not stock.isdigit() or not xcode:
            continue
        if universe and stock not in universe:
            continue
        groups[xcode[:5]].append(stock)      # X + 4 位 = 二级行业分组
    return {k: sorted(set(v)) for k, v in groups.items() if v}


# ---------------------------------------------------------------- 配对
def match_l2(groups: Dict[str, List[str]],
             board_bars: Dict[str, List[Any]],
             stock_amt: Dict[str, Dict[str, float]]) -> Tuple[Dict[str, Tuple[str, float]], Dict[str, float]]:
    """行业分组 ↔ 881 板块指数：按最近若干个交易日成交额做 1:1 贪心配对。"""
    board_amt: Dict[str, Dict[str, float]] = {}
    for code, bars in board_bars.items():
        board_amt[code] = {str(b.time.date()): float(b.amount or 0.0) for b in bars}
    all_dates = sorted({d for s in board_amt.values() for d in s})
    dates = all_dates[-MATCH_BARS:]
    if not dates:
        _err("match", "板块指数没有日线，无法配对")
        return {}, {}

    group_amt: Dict[str, Dict[str, float]] = {}
    for key, members in groups.items():
        tot: Dict[str, float] = collections.defaultdict(float)
        for m in members:
            for d, a in stock_amt.get(m, {}).items():
                tot[d] += a
        if tot:
            group_amt[key] = dict(tot)

    pairs: List[Tuple[float, str, str]] = []
    for key, tot in group_amt.items():
        for code, series in board_amt.items():
            errs: List[float] = []
            for d in dates:
                b = series.get(d)
                g = tot.get(d)
                if b is None or not g:
                    continue
                errs.append(abs(b - g) / g)
            if len(errs) >= MIN_MATCH_DAYS:
                pairs.append((sum(errs) / len(errs), key, code))
    pairs.sort()

    matched: Dict[str, Tuple[str, float]] = {}     # board code -> (group key, err)
    used_group: set = set()
    for err, key, code in pairs:
        if err > MATCH_ERR_MAX:
            break
        if key in used_group or code in matched:
            continue
        used_group.add(key)
        matched[code] = (key, err)
    _log(f"  · 配对：{len(matched)}/{len(group_amt)} 组 ↔ 板块（阈值 {MATCH_ERR_MAX:g}）")
    missed = sorted(set(group_amt) - used_group)
    if missed:
        MISSED_GROUPS[:] = [(k, len(groups[k])) for k in missed]
        sample = "、".join(f"{k}({len(groups[k])})" for k in missed[:6])
        more = f" 等 {len(missed)} 组" if len(missed) > 6 else ""
        _err("match", f"{len(missed)} 个行业分组没配上板块指数：{sample}{more}（明细见 _errors 汇总行）")
    return matched, {c: e for c, (_, e) in matched.items()}


# ---------------------------------------------------------------- 成分
def fetch_concept_members(client, concepts: Sequence[Dict[str, str]], universe: set) -> Tuple[Dict[str, List[str]], Dict[str, str]]:
    """概念成分：走 helpers.board_member_quotes（读本地板块资料 + 快照，比 F10 稳）。"""
    members: Dict[str, List[str]] = {}
    names = {c["code"]: c["name"] for c in concepts}
    t0 = time.time()
    for i, row in enumerate(concepts, 1):
        code = row["code"]
        try:
            table = client.helpers.board_member_quotes(code)
        except Exception as exc:                          # noqa: BLE001
            _err("concept", f"{code} {names.get(code, '')} 成分取不到：{type(exc).__name__}: {exc}")
            continue
        stocks = getattr(table, "raw_members", ()) or ()
        got = []
        for item in stocks:
            c = str(item.get("code", "")) if isinstance(item, dict) else str(item)
            if len(c) == 6 and c.isdigit() and (not universe or c in universe):
                got.append(c)
        members[code] = sorted(set(got))
        if i % 50 == 0:
            _log(f"  · 概念成分 {i}/{len(concepts)}，{time.time() - t0:.0f}s")
    _log(f"  · 概念成分：{len(members)}/{len(concepts)} 个板块拿到，{time.time() - t0:.1f}s")
    return members, names


def fetch_broad(client, index_names: Dict[str, str], universe: set) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
    """宽基指数清单 + 成分。单个失败只记账，不拖死整批。

    成分走 F10 网关（`skef10_zs_cfgsj_cfgjcsj`），实测会整片超时。所以：单指数最多试 2 次，
    连续失败 3 个就收手，剩下的指数照样写行（n_members=0）——宁可这张辅助表薄，不拿超时拖死整条链路。
    """
    rows: List[Dict[str, Any]] = []
    members: Dict[str, List[str]] = {}
    try:
        client.f10.timeout = 6.0                       # 单次别等 15s，网关挂了一个指数能耗掉半分钟
    except Exception:                                 # noqa: BLE001
        pass
    fails_in_a_row = 0
    for code, _mkt in BROAD_INDEX_CODES:
        name = index_names.get(code)
        if not name:
            _err("broad", f"宽基 {code} 在指数表里查不到名称，跳过")
            continue
        if fails_in_a_row >= 3:
            rows.append({"code": code, "name": name, "n_members": 0})
            members[code] = []
            continue
        stocks: List[str] = []
        last_exc: Optional[Exception] = None
        for _attempt in (1, 2):
            try:
                table = client.helpers.index_members(code)
                # IndexMemberTable 没有 .stocks（那是个 board 字段），成分在 .codes / .rows
                stocks = [str(s) for s in (getattr(table, "codes", ()) or ())]
                if not stocks:
                    stocks = [str(getattr(r, "code", "")) for r in (getattr(table, "rows", ()) or ())]
                if not stocks and int(getattr(table, "count", 0) or 0) > 0:
                    _err("broad", f"宽基 {code} {name} 返回 {table.count} 只但解析不出代码")
                last_exc = None
                break
            except Exception as exc:                  # noqa: BLE001
                last_exc = exc
                time.sleep(0.8)
        if last_exc is not None:
            fails_in_a_row += 1
            _err("broad", f"宽基 {code} {name} 成分取不到（2 次）：{type(last_exc).__name__}（n_members 记 0）")
        else:
            fails_in_a_row = 0
        kept = sorted({s for s in stocks if len(s) == 6 and s.isdigit() and (not universe or s in universe)})
        rows.append({"code": code, "name": name, "n_members": len(kept)})
        members[code] = kept
    if fails_in_a_row >= 3:
        _err("broad", "F10 网关连续失败，剩余宽基指数成分未拉取（行已写，n_members=0）")
    _log(f"  · 宽基：{len(rows)} 个指数，成分合计 {sum(len(v) for v in members.values())} 行")
    return rows, members


# ---------------------------------------------------------------- 计算
def compute_sector_daily(l2_bars: Dict[str, List[Any]], names: Dict[str, str],
                         days: int) -> Tuple[List[Tuple], str]:
    """份额序列 → sector_daily 行。返回 (rows, latest_date)。"""
    series: Dict[str, Dict[str, Tuple[float, float, float]]] = {}
    for code, bars in l2_bars.items():
        one: Dict[str, Tuple[float, float, float]] = {}
        for b in bars:
            close = float(b.close or 0.0)
            prev = float(getattr(b, "last_close_price_milli", 0) or 0) / 1000.0
            one[str(b.time.date())] = (float(b.amount or 0.0), close, prev)
        series[code] = one
    all_dates = sorted({d for s in series.values() for d in s})
    if not all_dates:
        return [], ""
    dates = all_dates[-days:]

    totals: Dict[str, float] = {}
    for d in dates:
        totals[d] = sum(series[c][d][0] for c in series if d in series[c])
        if not totals[d]:
            _err("daily", f"{d} 全部 L2 板块成交额合计为 0，该日跳过")
            dates = [x for x in dates if x != d]

    shares: Dict[Tuple[str, str], float] = {}
    amounts: Dict[Tuple[str, str], float] = {}
    for d in dates:
        for code in series:
            if d not in series[code]:
                continue
            amt = series[code][d][0]
            shares[(d, code)] = amt / totals[d]
            amounts[(d, code)] = amt

    rows: List[Tuple] = []
    for i, d in enumerate(dates):
        day = [(code, shares[(d, code)]) for code in series if (d, code) in shares]
        order = sorted(day, key=lambda kv: -kv[1])
        rank = {code: n + 1 for n, (code, _s) in enumerate(order)}
        for code, sh in day:
            def _diff(back: int) -> Optional[float]:
                if i - back < 0:
                    return None
                prev_key = (dates[i - back], code)
                if prev_key not in shares:
                    return None
                return sh - shares[prev_key]
            rows.append((d, LEVEL, code, names.get(code, code), amounts[(d, code)], sh,
                         rank[code], _diff(1), _diff(5), _diff(20)))
    return rows, dates[-1] if dates else ""


def verify_d1(db_path: Path) -> float:
    """落库后回读重算 |(share − share_prev) − d1|，返回最大误差。"""
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        worst = 0.0
        dates = [r[0] for r in con.execute("select distinct date from sector_daily order by date")]
        for i in range(1, len(dates)):
            for back, col in ((1, "d1"), (5, "d5"), (20, "d20")):
                if i - back < 0:
                    continue
                prev_d = dates[i - back]
                cur = {r["code"]: r for r in con.execute(
                    "select code,share,%s as dd from sector_daily where date=? and level='L2'" % col,
                    (dates[i],))}
                prev = {r["code"]: r["share"] for r in con.execute(
                    "select code,share from sector_daily where date=? and level='L2'", (prev_d,))}
                for code, row in cur.items():
                    if row["dd"] is None or code not in prev:
                        continue
                    worst = max(worst, abs((row["share"] - prev[code]) - row["dd"]))
        return worst
    finally:
        con.close()


def build_sector_temp(l2_bars: Dict[str, List[Any]], names: Dict[str, str], date: str) -> Tuple[Dict[str, Any], List[str]]:
    """收盘 vs MA10 判多空；pct 用日线自算。返回 (doc, 问题列表)。"""
    boards: List[Dict[str, Any]] = []
    problems: List[str] = []
    for code, bars in sorted(l2_bars.items()):
        by_date = {str(b.time.date()): b for b in bars}
        if date not in by_date:
            problems.append(f"{code} {names.get(code, '')} 在 {date} 没有日线，未进 sector_temp")
            continue
        bar = by_date[date]
        close = float(bar.close or 0.0)
        prev = float(getattr(bar, "last_close_price_milli", 0) or 0) / 1000.0
        if prev <= 0:
            earlier = [str(b.time.date()) for b in bars if str(b.time.date()) < date]
            if earlier:
                prev = float(by_date[max(earlier)].close or 0.0)
        if prev <= 0 or close <= 0:
            problems.append(f"{code} {names.get(code, '')} 昨收取不到，pct 无法自算")
            continue
        pct = (close / prev - 1.0) * 100.0
        closes = [float(b.close or 0.0) for b in bars if str(b.time.date()) <= date][-10:]
        if len(closes) < 3:
            problems.append(f"{code} {names.get(code, '')} 日线不足 3 根，MA10 不成立")
            continue
        if len(closes) < 10:
            problems.append(f"{code} {names.get(code, '')} 日线仅 {len(closes)} 根，MA10 按现有根数算")
        ma10 = sum(closes) / len(closes)
        boards.append({
            "code": code, "name": names.get(code, code), "level": LEVEL, "date": date,
            "state": "多" if close > ma10 else "空",
            "pct": round(pct, 4),
        })
    return ({"date": date, "boards": boards} if boards else {}, problems)


# ---------------------------------------------------------------- 落库
THS_DDL = (
    """CREATE TABLE IF NOT EXISTS board (
  code TEXT PRIMARY KEY, name TEXT NOT NULL, sw_level INTEGER,
  l1 TEXT, l1_src TEXT, n_members INTEGER, updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS board_member (
  board_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (board_code, stock))""",
    """CREATE TABLE IF NOT EXISTS concept (
  code TEXT PRIMARY KEY, name TEXT NOT NULL, n_members INTEGER, updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS concept_member (
  concept_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (concept_code, stock))""",
    """CREATE TABLE IF NOT EXISTS broad_index (
  code TEXT PRIMARY KEY, name TEXT NOT NULL, n_members INTEGER, updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS broad_index_member (
  index_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (index_code, stock))""",
)

AMV_DDL = (
    """CREATE TABLE IF NOT EXISTS sector_daily (
  date TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
  amv REAL NOT NULL, share REAL NOT NULL, rank INTEGER,
  d1 REAL, d5 REAL, d20 REAL,
  PRIMARY KEY (date, level, code))""",
    """CREATE TABLE IF NOT EXISTS store_meta (key TEXT PRIMARY KEY, value TEXT)""",
)


def write_ths_board(path: Path,
                    l2: Dict[str, Dict[str, Any]],
                    l2_members: Dict[str, List[str]],
                    concepts: Sequence[Dict[str, Any]],
                    concept_members: Dict[str, List[str]],
                    broad: Sequence[Dict[str, Any]],
                    broad_members: Dict[str, List[str]],
                    now: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        for ddl in THS_DDL:
            con.execute(ddl)
        # 只覆盖自己写的那批 code，不整表清空（别人往同一目录供数时不会被误删）
        for table, key_col, codes in (
            ("board", "code", list(l2)),
            ("concept", "code", [c["code"] for c in concepts]),
            ("broad_index", "code", [b["code"] for b in broad]),
        ):
            _delete_in(con, table, key_col, codes)
        for table, key_col, codes in (
            ("board_member", "board_code", list(l2_members)),
            ("concept_member", "concept_code", list(concept_members)),
            ("broad_index_member", "index_code", list(broad_members)),
        ):
            _delete_in(con, table, key_col, codes)

        con.executemany(
            "insert or replace into board(code,name,sw_level,l1,l1_src,n_members,updated_at)"
            " values(?,?,?,?,?,?,?)",
            [(c, r["name"], SW_LEVEL_L2, r["l1"], "tdxhy-x2", r["n_members"], now)
             for c, r in l2.items()])
        con.executemany("insert or replace into board_member(board_code,stock) values(?,?)",
                        [(c, s) for c, stocks in l2_members.items() for s in stocks])
        con.executemany("insert or replace into concept(code,name,n_members,updated_at) values(?,?,?,?)",
                        [(c["code"], c["name"], c["n_members"], now) for c in concepts])
        con.executemany("insert or replace into concept_member(concept_code,stock) values(?,?)",
                        [(c, s) for c, stocks in concept_members.items() for s in stocks])
        con.executemany("insert or replace into broad_index(code,name,n_members,updated_at) values(?,?,?,?)",
                        [(b["code"], b["name"], b["n_members"], now) for b in broad])
        con.executemany("insert or replace into broad_index_member(index_code,stock) values(?,?)",
                        [(c, s) for c, stocks in broad_members.items() for s in stocks])
        con.commit()
    finally:
        con.close()


def _delete_in(con: sqlite3.Connection, table: str, key_col: str, codes: Sequence[str]) -> None:
    codes = list(codes)
    for i in range(0, len(codes), 500):
        chunk = codes[i:i + 500]
        con.execute(f"delete from {table} where {key_col} in ({','.join('?' * len(chunk))})", chunk)


def write_amv_board(path: Path, rows: Sequence[Tuple], meta: Dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        for ddl in AMV_DDL:
            con.execute(ddl)
        if rows:
            dates = sorted({r[0] for r in rows})
            codes = sorted({r[2] for r in rows})
            con.execute(
                f"delete from sector_daily where level=? and date>=? and date<=?"
                f" and code in ({','.join('?' * len(codes))})",
                [LEVEL, dates[0], dates[-1], *codes])
            con.executemany(
                "insert or replace into sector_daily(date,level,code,name,amv,share,rank,d1,d5,d20)"
                " values(?,?,?,?,?,?,?,?,?,?)", rows)
        con.executemany("insert or replace into store_meta(key,value) values(?,?)",
                        [(k, str(v)) for k, v in meta.items()])
        con.commit()
    finally:
        con.close()


def write_sector_temp(panel_dir: Path, doc: Dict[str, Any]) -> Path:
    panel_dir.mkdir(parents=True, exist_ok=True)
    path = panel_dir / "sector_temp_latest.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


# ---------------------------------------------------------------- 主流程
def main(argv: Optional[Sequence[str]] = None) -> int:
    global BOARD_CACHE
    ap = argparse.ArgumentParser(description="板块骨架取数（eltdx 通达信）")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录，默认 {WS}/data")
    ap.add_argument("--out-panel", default=None, help="sector_temp_latest.json 落盘目录，默认 <data-dir>/panel")
    ap.add_argument("--days", type=int, default=60, help="板块日线保留交易日数，默认 60")
    ap.add_argument("--dry-run", action="store_true", help="只取数算数、不落库不落盘")
    ap.add_argument("--no-concepts", action="store_true", help="跳过概念成分（省 ~50s）")
    ap.add_argument("--no-broad", action="store_true", help="跳过宽基指数")
    args = ap.parse_args(argv)

    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir = Path(args.out_panel).expanduser().resolve() if args.out_panel else data_dir / "panel"
    BOARD_CACHE = data_dir / ".eltdx_cache"

    t_start = time.time()
    _log(f"[build_boards] data-dir={data_dir}")
    _log(f"[build_boards] panel-dir={panel_dir} days={args.days} dry-run={args.dry_run}")

    client = _client()
    try:
        cfg = ensure_board_cache(client, BOARD_CACHE)
        if cfg is None:
            _err("cache", "tdxhy.cfg 取不到：行业归属没有源，L2 建不出来")
            return _report(time.time() - t_start, hard_fail=True)

        _log("[1/6] 板块清单")
        uni = fetch_board_universe(client)
        _log(f"  · 全部 {uni.get('all_count')} 行；概念 {len(uni['concepts'])} / 风格 {len(uni['styles'])}；"
             f"行业类分类实测行数 {uni['industries']}")

        _log("[2/6] 全市场清单 + 指数表")
        universe, _stock_names, full_map = fetch_stock_universe(client)
        index_names = fetch_index_names(client)
        if not universe:
            _err("universe", "A 股清单为空，后续全部不成立")
            return _report(time.time() - t_start, hard_fail=True)
        candidates = sorted(c for c in index_names if c.startswith(L2_INDEX_PREFIX))
        _log(f"  · A 股 {len(universe)} 只；指数表 {len(index_names)} 个，其中 {L2_INDEX_PREFIX}* 候选 {len(candidates)} 个")

        _log("[3/6] 板块指数日线 + 全市场日线（配对用）")
        board_bars = fetch_bars(client, candidates, args.days, "板块指数")
        stock_bars = fetch_bars(client, sorted(universe), MATCH_BARS, "个股", full_map=full_map)
        stock_amt = {c: {str(b.time.date()): float(b.amount or 0.0) for b in bars}
                     for c, bars in stock_bars.items()}

        _log("[4/6] 配对 L2 + 成分")
        groups = load_groups(cfg, universe)
        _log(f"  · tdxhy.cfg 行业分组 {len(groups)} 个，覆盖 {sum(len(v) for v in groups.values())} 只")
        matched, match_err = match_l2(groups, board_bars, stock_amt)
        if not matched:
            _err("match", "一个 L2 板块都没配上，停止（不拿空壳冒充板块清单）")
            return _report(time.time() - t_start, hard_fail=True)

        stock_to_boards: Dict[str, List[str]] = collections.defaultdict(list)
        l2_members: Dict[str, List[str]] = {}
        for code in sorted(matched):
            key = matched[code][0]
            l2_members[code] = groups[key]
            for s in groups[key]:
                stock_to_boards[s].append(code)
        conflicts = {s: v for s, v in stock_to_boards.items() if len(v) > 1}
        if conflicts:
            # 先到先得：按板块码升序，第一个保留，后面的从这个板块里剔掉
            for stock, boards in sorted(conflicts.items()):
                keep = sorted(boards)[0]
                for code in boards:
                    if code != keep:
                        l2_members[code] = [s for s in l2_members[code] if s != stock]
            _err("conflict", f"{len(conflicts)} 只股票落在多个 L2，已按先到先得保留一个，名单见 conflicts.json")

        l2: Dict[str, Dict[str, Any]] = {}
        for code in sorted(matched):
            l2[code] = {
                "name": index_names.get(code, code),
                "l1": matched[code][0][:3],
                "n_members": len(l2_members[code]),
            }
        _log(f"  · L2 {len(l2)} 个，成分 {sum(len(v) for v in l2_members.values())} 行，冲突 {len(conflicts)} 只")
        _log(f"  · 最大配对误差 {max(match_err.values()):.2e}" if match_err else "")
        concept_rows: List[Dict[str, Any]] = []
        concept_members: Dict[str, List[str]] = {}
        if args.no_concepts:
            _log("  · 概念成分：已跳过（--no-concepts）")
        else:
            _log("[5/6] 概念成分")
            concept_members, _names = fetch_concept_members(client, uni["concepts"], universe)
            concept_rows = [{"code": c["code"], "name": c["name"], "n_members": len(concept_members.get(c["code"], []))}
                            for c in uni["concepts"] if c["code"] in concept_members]

        broad_rows: List[Dict[str, Any]] = []
        broad_members: Dict[str, List[str]] = {}
        if args.no_broad:
            _log("  · 宽基：已跳过（--no-broad）")
        else:
            _log("[5/6] 宽基指数")
            broad_rows, broad_members = fetch_broad(client, index_names, universe)

        _log("[6/6] 份额序列 / 多空 / 落库")
        l2_bars = {c: board_bars[c] for c in l2 if c in board_bars}
        missing_bars = [c for c in l2 if c not in board_bars]
        for c in missing_bars:
            _err("bars", f"L2 {c} {l2[c]['name']} 没有日线，未进 sector_daily")
        rows, latest_date = compute_sector_daily(l2_bars, {c: v["name"] for c, v in l2.items()}, args.days)
        if not rows or not latest_date:
            _err("daily", "sector_daily 没算出任何行")
            return _report(time.time() - t_start, hard_fail=True)
        dates = sorted({r[0] for r in rows})
        _log(f"  · sector_daily {len(rows)} 行 / {len(dates)} 天（{dates[0]} … {latest_date}）")

        temp_doc, temp_problems = build_sector_temp(l2_bars, {c: v["name"] for c, v in l2.items()}, latest_date)
        for p in temp_problems:
            _err("temp", p)
        if temp_doc:
            up = sum(1 for b in temp_doc["boards"] if b["state"] == "多")
            _log(f"  · sector_temp：{len(temp_doc['boards'])} 个 L2，多 {up} / 空 {len(temp_doc['boards']) - up}")
        prepared = uni.get("prepared_date")
        if prepared and prepared != latest_date:
            _err("date", f"行情端交易日 {prepared} ≠ 板块日线最新 {latest_date}（可能盘中或板块停牌）")

        now = _now_iso()
        meta = {
            "caliber": CALIBER,
            "engine": ENGINE,
            "latest_date": latest_date,
            "init_date": now[:10],
            "first_date": dates[0],
            "l2_boards": str(len(l2)),
            "days": str(len(dates)),
            "source": f"eltdx {_version()}（通达信 7709）",
            "l2_rule": "881 板块指数 × tdxhy.cfg X4 分组，成交额逐日比对 1:1 匹配",
            "generator": "tools/data_sources/build_boards.py",
            "built_at": now,
        }

        if args.dry_run:
            _log("  · dry-run：不落库、不落盘")
        else:
            write_ths_board(data_dir / "ths_board.db", l2, l2_members, concept_rows,
                            concept_members, broad_rows, broad_members, now)
            write_amv_board(data_dir / "amv_board.db", rows, meta)
            if temp_doc:
                write_sector_temp(panel_dir, temp_doc)
            if conflicts:
                (data_dir / "panel").mkdir(parents=True, exist_ok=True)
                (data_dir / "panel" / "boards_conflicts.json").write_text(
                    json.dumps(conflicts, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            worst = verify_d1(data_dir / "amv_board.db")
            _log(f"  · 落库回读校验：最大 |d1 误差| = {worst:.3e}")
            if worst >= 1e-9:
                _err("verify", f"d1/d5 与 share 差重算不一致（{worst:.3e} ≥ 1e-9）")

        _log("")
        _log("== 汇总 ==")
        _log(f"  L2 板块        : {len(l2)}")
        _log(f"  概念板块       : {len(concept_rows)}（成分 {sum(len(v) for v in concept_members.values())} 行）")
        _log(f"  宽基指数       : {len(broad_rows)}（成分 {sum(len(v) for v in broad_members.values())} 行）")
        _log(f"  board_member   : {sum(len(v) for v in l2_members.values())} 行")
        _log(f"  sector_daily   : {len(rows)} 行 / {len(dates)} 天")
        _log(f"  冲突股票       : {len(conflicts)}")
        _log(f"  最新交易日     : {latest_date}")
        return _report(time.time() - t_start, hard_fail=False)
    finally:
        try:
            client.close()
        except Exception:                                 # noqa: BLE001
            pass


def _report(elapsed: float, hard_fail: bool) -> int:
    if ERRORS:
        _log("")
        _log(f"== _errors（{len(ERRORS)} 条）==")
        for item in ERRORS:
            _log(f"  - [{item['stage']}] {item['msg']}")
    else:
        _log("  _errors: 0 条")
    if MISSED_GROUPS:
        _log(f"  · 没配上板块指数的行业分组 {len(MISSED_GROUPS)} 个（不冒充 L2）："
             + "、".join(f"{k}({n})" for k, n in MISSED_GROUPS[:20])
             + (" …" if len(MISSED_GROUPS) > 20 else ""))
    _log(f"  耗时           : {elapsed:.1f}s")
    return 1 if hard_fail else 0


def _version() -> str:
    try:
        from eltdx import __version__
        return str(__version__)
    except Exception:                                     # noqa: BLE001
        return "?"


BOARD_CACHE = DATA_DIR_DEFAULT / ".eltdx_cache"

if __name__ == "__main__":
    sys.exit(main())
