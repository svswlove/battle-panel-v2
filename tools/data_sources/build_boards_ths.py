# -*- coding: utf-8 -*-
r"""板块骨架取数 · 同花顺 REST（90 个二级行业 / 230 个三级 / 概念 / 宽基成分）。

和 `build_boards.py`（eltdx 反推 128 个二级）**并列**的另一种选择，**只做清单 + 成分**：
不碰 AMV / 分箱 / 板块日线——`amv_board.db::sector_daily`、`sector_temp_latest.json`
全归 `build_boards.py`，本脚本一行都不写。

## 产出的库（形状与 `build_boards.py` 的 `ths_board.db` 完全一致）

`{data_dir}/ths_board.db`

| 表 | 主键 | 内容 |
|---|---|---|
| `board` | `code` | `sw_level` 2=二级行业 / 3=三级行业 |
| `board_member` | `(board_code, stock)` | 板块成分，`stock` 为 6 位代码 |
| `concept` | `code` | 概念板块 |
| `concept_member` | `(concept_code, stock)` | 概念成分 |
| `broad_index` | `code` | 宽基指数 |
| `broad_index_member` | `(index_code, stock)` | 宽基成分 |

`sw_level` 只是「层级」的历史字段名——这里是**同花顺行业**，不是申万。

## 口径（唯一源，禁自建映射）

- 行业清单 `GET /api/a-share-index/catalog/ths-index-list?tag=industry`
  → 实测 320 条 = **90 个 881xxx（二级） + 230 个 884xxx（三级）**，
  **按「二级 → 它的全部三级」顺序返回**，父子关系从返回顺序推，不按名称猜。
- 概念清单 `tag=cn_concept` → 实测 390 条（885 段 293 + 886 段 97）。
  生产 `data/ths_board.db` 里 `concept` 有 422 行，多出的 32 条是 **999 自建段**（另一条管线写的），
  不是同花顺的东西——本脚本不写、也不删（删除只按 885/886 号段）。
- 成分 `GET /api/a-share-index/constituents/ths-stock-list?thscode=...`，取 `ticker`（6 位）。

## l1 列（一级行业归属）

同花顺没有一级行业。本脚本**不虚构申万一级名**：

- 新写入的行 `l1=NULL`、`l1_src='none'`；
- 表里同 code 已有的申万口径归属（`l1_src` ∈ `sw` / `child-vote` / `parent`）**原样保留**，
  那是另一条管线的活，不能因为换个取数入口就把面板的一级下钻弄空；
- `tdxhy-x2` 这类**别的来源**的 l1 不继承——两套口径串在一张表里比空白更糟。

## API Key 怎么给（本脚本不内置、不落盘、不打印）

Key 是 `X-api-key` 请求头。二选一：

```json
{"headers": {"X-api-key": "<你的 key>"}}
```

```json
{"api_key": "<你的 key>"}
```

也接受「纯一行 key 文本」的文件。给法：`--key-file <path>` 或环境变量 `HITHINK_KEY`。
**任何日志、缓存、数据库里都不会出现 Key**（缓存只存响应体，Key 走 header 不进 URL）。

## 缓存

清单与成分按天缓存到 `tools/data_sources/_out/ths_cache/{YYYY-MM-DD}/`（已在 `.gitignore`）。
同一天重跑走缓存，`--force` 绕过。超过 `CACHE_KEEP_DAYS` 天的目录自动清（只认 `YYYY-MM-DD` 名字的目录）。

## 用法

```powershell
python tools\data_sources\build_boards_ths.py --key-file D:\keys\hithink.json
python tools\data_sources\build_boards_ths.py --dry-run --no-concepts
python tools\data_sources\build_boards_ths.py --data-dir D:\d --force
```

参数：`--data-dir`（默认 `{WS}/data`）、`--dry-run`、`--no-concepts`、`--force`，
另有 `--no-l3`（只留 90 个二级，省 230 次请求）、`--no-broad`（跳过宽基）。

## 失败怎么表现

- 某个板块成分拉不到 → 记 `_errors` 并打印，**该板块不写**（不拿 0 成分冒充板块）；
- 连续 5 个板块拉不到 → 判定通道不可用，整轮中止，**不落半成品**；
- 401/403 直接中止并提示 Key 无效（这是权限问题，重试没用）。

## 和 eltdx 版的关系

两套都是 881xxx，**但划分不同**（同花顺 90 / 通达信反推 128），同一个 code 在两套里不是同一个板块。
切换来源请换干净的 `--data-dir`：历史 `sector_daily` 是按 code 存的，混用等于把两个口径拼进一条时间序列。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]           # panel-v2
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = WS / "data"
CACHE_DIR = Path(__file__).resolve().parent / "_out" / "ths_cache"

BASE = "https://fuyao.aicubes.cn"
IDX_PREFIX = "/api/a-share-index"
CATALOG_PATH = IDX_PREFIX + "/catalog/ths-index-list"
CONS_PATH = IDX_PREFIX + "/constituents/ths-stock-list"

# 号段：881 二级行业 / 884 三级行业 / 885、886 概念。删除与兜底统计都按这三个前缀划分归属。
PREFIX_L2 = "881"
PREFIX_L3 = "884"
PREFIX_CONCEPT = ("885", "886")
PREFIX_INDUSTRY = (PREFIX_L2, PREFIX_L3)

SW_LEVEL_L2 = 2
SW_LEVEL_L3 = 3

# 只是「常见值」，用于提示口径是否变了，不参与判定、不硬改数量。
EXPECT_L2 = 90
EXPECT_L3 = 230

# 宽基指数：这里只列**公开的指数代码**（不是行情数字），名称是交易所通用名。
# 同花顺的成分接口认 .SH / .SZ / .CSI / .BJ 后缀。
BROAD_INDICES: Tuple[Tuple[str, str], ...] = (
    ("000001.SH", "上证综指"), ("399001.SZ", "深证成指"), ("399006.SZ", "创业板指"),
    ("000688.SH", "科创50"), ("000300.SH", "沪深300"), ("000905.SH", "中证500"),
    ("000852.SH", "中证1000"), ("000016.SH", "上证50"), ("899050.BJ", "北证50"),
    ("000510.CSI", "中证A500"), ("399303.SZ", "国证2000"),
)

# 已有的 l1 只有这些来源才继承（申万口径）；别的来源一律不继承。
PRESERVE_L1_SRC = ("sw", "child-vote", "parent")

FETCH_SLEEP = 0.1          # 每次真实网络请求后停一下，控制频率
RETRIES = 4
CONSEC_FAIL_LIMIT = 5      # 连续这么多个板块拉不到 → 通道不可用，中止
CACHE_KEEP_DAYS = 7
TIMEOUT = 30

STOCK_RE = re.compile(r"^\d{6}$")

ERRORS: List[Dict[str, str]] = []

# DDL 与 build_boards.py 逐字一致（形状契约，不许各写一套）。
DDL = (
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


# ---------------------------------------------------------------- 小工具
class ThsError(RuntimeError):
    """取数/口径类错误。消息里不得出现 Key。"""


def _log(msg: str) -> None:
    print(msg, flush=True)


def _err(stage: str, msg: str) -> None:
    ERRORS.append({"stage": stage, "msg": msg})
    print(f"  [err:{stage}] {msg}", flush=True)


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# ---------------------------------------------------------------- 凭据
def _extract_key(raw: str) -> Optional[str]:
    """从 JSON 配置 / 纯文本里挖出 key。**只返回值，不打日志**。"""
    raw = (raw or "").strip().lstrip("\ufeff")
    if not raw:
        return None
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except Exception:                                  # noqa: BLE001
            return None
        headers = {str(k).strip().lower(): v for k, v in (data.get("headers") or {}).items()}
        for name in ("x-api-key", "x-api_key", "apikey", "api-key"):
            if headers.get(name):
                return str(headers[name]).strip()
        for name in ("api_key", "apikey", "key", "x-api-key"):
            if data.get(name):
                return str(data[name]).strip()
        return None
    first = raw.splitlines()[0].strip().strip('"').strip("'").strip()
    return first or None


def resolve_key(key_file: Optional[str]) -> Tuple[Optional[str], str]:
    """→ (key, 来源说明)。拿不到时 key 为 None，说明写原因（不含 key 本身）。"""
    if key_file:
        p = Path(key_file).expanduser()
        if not p.is_file():
            return None, f"--key-file 指向的文件不存在：{p}"
        try:
            key = _extract_key(p.read_text(encoding="utf-8-sig", errors="replace"))
        except Exception as exc:                           # noqa: BLE001
            return None, f"--key-file 读取失败：{type(exc).__name__}: {exc}"
        if not key:
            return None, f"--key-file 里没解析出 Key（{p}）"
        return key, f"--key-file {p}"
    env = os.environ.get("HITHINK_KEY", "").strip()
    if env:
        return env, "环境变量 HITHINK_KEY"
    return None, "既没给 --key-file，也没有环境变量 HITHINK_KEY"


def _print_key_help(reason: str) -> None:
    _log("")
    _log(f"[build_boards_ths] 缺同花顺 API Key：{reason}")
    _log("")
    _log("  Key 从哪来：同花顺开放平台（fuyao.aicubes.cn）申请「A股指数 / a-share-index」数据权限，")
    _log("  控制台里那串 X-api-key 就是。付费接口，自己去开。")
    _log("")
    _log("  怎么给（二选一）：")
    _log('    1) --key-file <json>：内容 {"headers": {"X-api-key": "<你的 key>"}}')
    _log('       （也接受 {"api_key": "<你的 key>"}，或纯一行 key 文本）')
    _log("    2) 环境变量：$env:HITHINK_KEY='<你的 key>'（只对当前会话生效）")
    _log("")
    _log("  本脚本不内置 Key、不写盘、不打印；key 文件请放在仓库外，别提交。")


# ---------------------------------------------------------------- 取数
def _http_get(path: str, params: Dict[str, Any], key: str) -> Dict[str, Any]:
    """GET 一次，带重试。401/403 不重试（权限问题，重试没用）。"""
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"X-api-key": key, "Accept": "application/json"})
    last = ""
    for attempt in range(RETRIES):
        payload: Optional[Dict[str, Any]] = None
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code in (401, 403):
                raise ThsError(f"{path} 鉴权失败（HTTP {exc.code}）：Key 无效或没有该接口权限") from None
        except Exception as exc:                           # noqa: BLE001
            last = f"{type(exc).__name__}: {exc}"
        else:
            if not isinstance(payload, dict):
                last = "响应不是 JSON 对象"
            elif payload.get("code") != 0:
                raise ThsError(f"{path} 业务错误 code={payload.get('code')} msg={payload.get('message')}")
            else:
                return payload
        if attempt + 1 < RETRIES:
            time.sleep(1.5 * (attempt + 1))
    raise ThsError(f"{path} 连续 {RETRIES} 次失败：{last}")


def _cache_path(name: str) -> Path:
    return CACHE_DIR / _today() / f"{name}.json"


def _cached_get(path: str, params: Dict[str, Any], name: str, key: str,
                force: bool) -> Tuple[Dict[str, Any], bool]:
    """→ (payload, 是否命中缓存)。只缓存成功的响应；缓存里没有 Key。"""
    p = _cache_path(name)
    if p.is_file() and not force:
        try:
            return json.loads(p.read_text(encoding="utf-8")), True
        except Exception as exc:                           # noqa: BLE001
            _err("cache", f"缓存读坏，重拉：{p.name}（{type(exc).__name__}）")
    payload = _http_get(path, params, key)
    time.sleep(FETCH_SLEEP)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    return payload, False


def _prune_cache(keep_days: int = CACHE_KEEP_DAYS) -> int:
    """清掉超过 keep_days 天的缓存目录（只认 YYYY-MM-DD 命名的目录，别的不碰）。"""
    if not CACHE_DIR.is_dir():
        return 0
    cutoff = datetime.now() - timedelta(days=keep_days)
    removed = 0
    for d in CACHE_DIR.iterdir():
        if not d.is_dir():
            continue
        try:
            day = datetime.strptime(d.name, "%Y-%m-%d")
        except ValueError:
            continue
        if day < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    return removed


# ---------------------------------------------------------------- 解析
def parse_catalog(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    """清单响应 → [{code,name}]，保持服务端顺序（父子关系靠它）。"""
    items = ((payload or {}).get("data") or {}).get("item") or []
    out: List[Dict[str, str]] = []
    for it in items:
        code = str((it or {}).get("thscode") or "").strip()
        name = str((it or {}).get("name") or "").strip()
        if code:
            out.append({"code": code, "name": name})
    return out


def build_tree(items: Sequence[Dict[str, str]]) -> List[Dict[str, Any]]:
    """按清单顺序推「二级 ⊃ 它的全部三级」。段位不认识直接报错，不静默丢。"""
    tree: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    for it in items:
        num = it["code"].split(".")[0]
        if num.startswith(PREFIX_L2):
            cur = {"code": it["code"], "name": it["name"], "children": []}
            tree.append(cur)
        elif num.startswith(PREFIX_L3):
            if cur is None:
                raise ThsError(f"三级行业出现在任何二级之前：{it['code']}（清单顺序变了，父级推不出来）")
            cur["children"].append(it)
        else:
            raise ThsError(f"行业清单出现未知段位的代码：{it['code']}（只认 881 二级 / 884 三级）")
    return tree


def parse_constituents(payload: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """→ (6 位代码列表, 被丢掉的非 6 位 ticker)。保持服务端顺序并去重。"""
    items = ((payload or {}).get("data") or {}).get("item") or []
    seen: set = set()
    good: List[str] = []
    bad: List[str] = []
    for it in items:
        t = str((it or {}).get("ticker") or "").strip()
        if STOCK_RE.match(t):
            if t not in seen:
                seen.add(t)
                good.append(t)
        else:
            bad.append(t or "<空>")
    return good, bad


def fetch_members(code: str, label: str, key: str, force: bool,
                  stats: Dict[str, Any]) -> Optional[List[str]]:
    """取一个板块的成分。失败返回 None（调用方不写空板块），并记 _errors。"""
    try:
        payload, cached = _cached_get(CONS_PATH, {"thscode": code},
                                      "cons_" + code.replace(".", "_"), key, force)
    except ThsError as exc:
        stats["fail"] += 1
        stats["streak"] += 1
        stats["failed"].append(code)
        _err("cons", f"{label} {code} 成分取数失败：{exc}")
        if stats["streak"] >= CONSEC_FAIL_LIMIT:
            raise ThsError(f"连续 {CONSEC_FAIL_LIMIT} 个板块成分拉不到 → 判定通道不可用，"
                           f"本轮中止、不落半成品（已拉到的在当日缓存里，重跑可续）") from None
        return None
    stats["streak"] = 0
    if cached:
        stats["cached"] += 1
    good, bad = parse_constituents(payload)
    if bad:
        stats["bad"] += len(bad)
        stats["bad_samples"].extend(bad[:3])
    if not good:
        stats["empty"] += 1
        _err("cons", f"{label} {code} 成分返回 0 只，不写这个板块")
        return None
    return good


# ---------------------------------------------------------------- 落库
def _delete_in(con: sqlite3.Connection, table: str, key_col: str, codes: Sequence[str]) -> None:
    codes = list(codes)
    for i in range(0, len(codes), 500):
        chunk = codes[i:i + 500]
        con.execute(f"delete from {table} where {key_col} in ({','.join('?' * len(chunk))})", chunk)


def _preserved_l1(con: sqlite3.Connection) -> Dict[str, Tuple[str, str]]:
    """表里已有的申万口径归属：{code: (l1, l1_src)}。别的来源不继承。"""
    out: Dict[str, Tuple[str, str]] = {}
    try:
        rows = con.execute("select code, l1, l1_src from board").fetchall()
    except sqlite3.Error:
        return out
    for code, l1, src in rows:
        if l1 and str(src or "") in PRESERVE_L1_SRC:
            out[str(code)] = (str(l1), str(src))
    return out


def write_db(path: Path,
             boards: Dict[str, Dict[str, Any]],
             board_members: Dict[str, List[str]],
             concepts: Sequence[Dict[str, Any]],
             concept_members: Dict[str, List[str]],
             broad: Sequence[Dict[str, Any]],
             broad_members: Dict[str, List[str]],
             scope: Dict[str, bool],
             now: str) -> Dict[str, Any]:
    """写 ths_board.db。只替换本次真的拉到了的号段，别人的东西（999 自建概念等）不动。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        for ddl in DDL:
            con.execute(ddl)
        kept = _preserved_l1(con)
        stats: Dict[str, Any] = {"deleted": {}, "kept_l1": 0}

        # 二级行业：每次都替换（本脚本必拉）
        stats["deleted"]["board_881"] = con.execute(
            f"delete from board where substr(code,1,3)='{PREFIX_L2}'").rowcount
        con.execute(f"delete from board_member where substr(board_code,1,3)='{PREFIX_L2}'")
        if scope.get("l3"):
            stats["deleted"]["board_884"] = con.execute(
                f"delete from board where substr(code,1,3)='{PREFIX_L3}'").rowcount
            con.execute(f"delete from board_member where substr(board_code,1,3)='{PREFIX_L3}'")
        if scope.get("concepts"):
            stats["deleted"]["concept"] = con.execute(
                "delete from concept where substr(code,1,3) in ('885','886')").rowcount
            con.execute("delete from concept_member where substr(concept_code,1,3) in ('885','886')")
        if scope.get("broad"):
            codes = [b["code"] for b in broad]
            stats["deleted"]["broad"] = con.execute(
                f"select count(*) from broad_index where code in ({','.join('?' * len(codes))})",
                codes).fetchone()[0] if codes else 0
            _delete_in(con, "broad_index", "code", codes)
            _delete_in(con, "broad_index_member", "index_code", codes)

        board_rows = []
        for code, row in boards.items():
            if code in kept:
                l1, src = kept[code]
                stats["kept_l1"] += 1
            else:
                l1, src = None, "none"
            board_rows.append((code, row["name"], row["level"], l1, src, row["n_members"], now))

        con.executemany(
            "insert or replace into board(code,name,sw_level,l1,l1_src,n_members,updated_at)"
            " values(?,?,?,?,?,?,?)", board_rows)
        con.executemany("insert or replace into board_member(board_code,stock) values(?,?)",
                        [(c, s) for c, stocks in board_members.items() for s in stocks])
        con.executemany("insert or replace into concept(code,name,n_members,updated_at) values(?,?,?,?)",
                        [(c["code"], c["name"], c["n_members"], now) for c in concepts])
        con.executemany("insert or replace into concept_member(concept_code,stock) values(?,?)",
                        [(c, s) for c, stocks in concept_members.items() for s in stocks])
        con.executemany("insert or replace into broad_index(code,name,n_members,updated_at) values(?,?,?,?)",
                        [(b["code"], b["name"], b["n_members"], now) for b in broad])
        con.executemany("insert or replace into broad_index_member(index_code,stock) values(?,?)",
                        [(c, s) for c, stocks in broad_members.items() for s in stocks])
        con.commit()

        stats["leftovers"] = _foreign_rows(con, boards, concepts, broad, scope)
    finally:
        con.close()
    return stats


def _foreign_rows(con: sqlite3.Connection, boards: Dict[str, Dict[str, Any]],
                  concepts: Sequence[Dict[str, Any]], broad: Sequence[Dict[str, Any]],
                  scope: Dict[str, bool]) -> Dict[str, List[str]]:
    """表里不属于本次来源的残留：可能混了别的取数脚本，报出来，不静默。"""
    out: Dict[str, List[str]] = {}
    board_codes = [r[0] for r in con.execute("select code from board")]
    foreign = [c for c in board_codes
               if not str(c).startswith(PREFIX_INDUSTRY)
               or (str(c).startswith(PREFIX_L3) and not scope.get("l3"))]
    if foreign:
        out["board"] = foreign[:5]
    if scope.get("concepts"):
        concept_codes = [r[0] for r in con.execute("select code from concept")]
        foreign_c = [c for c in concept_codes if not str(c).startswith(PREFIX_CONCEPT)]
        if foreign_c:
            out["concept"] = foreign_c[:5]
    if scope.get("broad"):
        ours = {b["code"] for b in broad}
        foreign_b = [r[0] for r in con.execute("select code from broad_index")
                     if str(r[0]) not in ours]
        if foreign_b:
            out["broad_index"] = foreign_b[:5]
    return out


def verify_db(path: Path, boards: Dict[str, Dict[str, Any]],
              board_members: Dict[str, List[str]],
              concepts: Sequence[Dict[str, Any]],
              concept_members: Dict[str, List[str]],
              broad: Sequence[Dict[str, Any]],
              broad_members: Dict[str, List[str]]) -> List[str]:
    """落库回读：行数必须和内存里的一致，不一致就是写漏了。"""
    problems: List[str] = []
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        def _ids_in(table: str, col: str, codes: Sequence[str]) -> int:
            codes = list(codes)
            if not codes:
                return 0
            return con.execute(
                f"select count(*) from {table} where {col} in ({','.join('?' * len(codes))})",
                codes).fetchone()[0]

        checks = (
            ("board", _ids_in("board", "code", list(boards)), len(boards)),
            ("board_member", _ids_in("board_member", "board_code", list(board_members)),
             sum(len(v) for v in board_members.values())),
            ("concept", _ids_in("concept", "code", [c["code"] for c in concepts]), len(concepts)),
            ("concept_member", _ids_in("concept_member", "concept_code", list(concept_members)),
             sum(len(v) for v in concept_members.values())),
            ("broad_index", _ids_in("broad_index", "code", [b["code"] for b in broad]), len(broad)),
            ("broad_index_member", _ids_in("broad_index_member", "index_code", list(broad_members)),
             sum(len(v) for v in broad_members.values())),
        )
        for table, got, want in checks:
            if got != want:
                problems.append(f"{table} 回读 {got} 行 ≠ 写入 {want} 行")
    finally:
        con.close()
    return problems


# ---------------------------------------------------------------- 主流程
def _report(elapsed: float, hard_fail: bool) -> int:
    _log("")
    if ERRORS:
        _log(f"== _errors（{len(ERRORS)} 条）==")
        for item in ERRORS:
            _log(f"  - [{item['stage']}] {item['msg']}")
    else:
        _log("  _errors: 0 条")
    _log(f"  耗时           : {elapsed:.1f}s")
    return 1 if hard_fail else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="build_boards_ths.py",
        description="板块骨架取数（同花顺 REST）：90 个二级行业 + 三级 / 概念 / 宽基成分 → ths_board.db",
        epilog="Key：--key-file <json> 或环境变量 HITHINK_KEY；本脚本不内置、不打印任何 Key。",
    )
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT),
                    help="数据目录，默认 {WS}/data（只写其中的 ths_board.db）")
    ap.add_argument("--key-file", default=None,
                    help='凭据 JSON：{"headers":{"X-api-key":"..."}}；也接受 {"api_key":"..."} 或纯 key 文本')
    ap.add_argument("--dry-run", action="store_true", help="只取数报数，不落库")
    ap.add_argument("--no-concepts", action="store_true", help="跳过概念清单与成分（省 ~390 次请求）")
    ap.add_argument("--no-l3", action="store_true", help="跳过三级行业成分（省 230 次请求，只留 90 个二级）")
    ap.add_argument("--no-broad", action="store_true", help="跳过宽基指数成分")
    ap.add_argument("--force", action="store_true", help="忽略当日缓存，全部重拉")
    args = ap.parse_args(argv)

    t0 = time.time()
    data_dir = Path(args.data_dir).expanduser().resolve()
    _log(f"[build_boards_ths] data-dir={data_dir}")
    _log(f"[build_boards_ths] dry-run={args.dry_run} force={args.force} "
         f"concepts={not args.no_concepts} l3={not args.no_l3} broad={not args.no_broad}")

    key, why = resolve_key(args.key_file)
    if not key:
        _print_key_help(why)
        return 2
    _log(f"[0/6] 凭据：{why}")

    pruned = _prune_cache()
    if pruned:
        _log(f"  · 清理 {pruned} 个超过 {CACHE_KEEP_DAYS} 天的缓存目录")

    stats: Dict[str, Any] = {"fail": 0, "streak": 0, "failed": [], "cached": 0,
                             "bad": 0, "bad_samples": [], "empty": 0}

    _log("[1/6] 行业清单")
    try:
        payload, cached = _cached_get(CATALOG_PATH, {"tag": "industry"},
                                      "catalog_industry", key, args.force)
    except ThsError as exc:
        _err("catalog", f"行业清单取数失败：{exc}")
        return _report(time.time() - t0, hard_fail=True)
    try:
        tree = build_tree(parse_catalog(payload))
    except ThsError as exc:
        _err("catalog", str(exc))
        return _report(time.time() - t0, hard_fail=True)
    n_l2 = len(tree)
    n_l3 = sum(len(t["children"]) for t in tree)
    _log(f"  · 二级 {n_l2} / 三级 {n_l3}（{'当日缓存' if cached else '新拉'}）")
    if n_l2 == 0:
        _err("catalog", "行业清单为空，后面全不成立")
        return _report(time.time() - t0, hard_fail=True)
    if (n_l2, n_l3) != (EXPECT_L2, EXPECT_L3):
        _log(f"  ! 数量与常见值 {EXPECT_L2}/{EXPECT_L3} 不同：同花顺可能调过划分，按实际写，不硬改")

    _log("[2/6] 概念清单")
    concepts_meta: List[Dict[str, str]] = []
    if args.no_concepts:
        _log("  · 已跳过（--no-concepts）")
    else:
        try:
            cpayload, ccached = _cached_get(CATALOG_PATH, {"tag": "cn_concept"},
                                            "catalog_cn_concept", key, args.force)
        except ThsError as exc:
            _err("catalog", f"概念清单取数失败：{exc}（继续跑行业段，概念表不动）")
            args.no_concepts = True
        else:
            concepts_meta = parse_catalog(cpayload)
            _log(f"  · 概念 {len(concepts_meta)} 个（{'当日缓存' if ccached else '新拉'}）")
            if not concepts_meta:
                _err("catalog", "概念清单为空：概念段跳过")
                args.no_concepts = True

    _log("[3/6] 行业成分")
    boards: Dict[str, Dict[str, Any]] = {}
    board_members: Dict[str, List[str]] = {}
    try:
        for i, node in enumerate(tree, 1):
            m2 = fetch_members(node["code"], "二级", key, args.force, stats)
            if m2 is not None:
                boards[node["code"]] = {"name": node["name"], "level": SW_LEVEL_L2,
                                        "n_members": len(m2)}
                board_members[node["code"]] = m2
            if not args.no_l3:
                for ch in node["children"]:
                    m3 = fetch_members(ch["code"], "三级", key, args.force, stats)
                    if m3 is not None:
                        boards[ch["code"]] = {"name": ch["name"], "level": SW_LEVEL_L3,
                                              "n_members": len(m3)}
                        board_members[ch["code"]] = m3
            if i % 15 == 0 or i == n_l2:
                _log(f"  · 行业 {i}/{n_l2}（已拿板块 {len(boards)} 个，失败 {stats['fail']}，"
                     f"{time.time() - t0:.0f}s）")
    except ThsError as exc:
        _err("cons", str(exc))
        return _report(time.time() - t0, hard_fail=True)

    l2_boards = [c for c in boards if str(c).startswith(PREFIX_L2)]
    if not l2_boards:
        _err("cons", "一个二级行业都没拿到成分，停止（不拿空壳冒充板块清单）")
        return _report(time.time() - t0, hard_fail=True)

    concept_rows: List[Dict[str, Any]] = []
    concept_members: Dict[str, List[str]] = {}
    if args.no_concepts:
        _log("  · 概念成分：已跳过")
    else:
        _log("[4/6] 概念成分")
        try:
            for j, item in enumerate(concepts_meta, 1):
                mem = fetch_members(item["code"], "概念", key, args.force, stats)
                if mem is not None:
                    concept_members[item["code"]] = mem
                    concept_rows.append({"code": item["code"], "name": item["name"],
                                         "n_members": len(mem)})
                if j % 50 == 0 or j == len(concepts_meta):
                    _log(f"  · 概念 {j}/{len(concepts_meta)}（已拿 {len(concept_rows)} 个，"
                         f"失败 {stats['fail']}，{time.time() - t0:.0f}s）")
        except ThsError as exc:
            _err("cons", str(exc))
            return _report(time.time() - t0, hard_fail=True)

    broad_rows: List[Dict[str, Any]] = []
    broad_members: Dict[str, List[str]] = {}
    if args.no_broad:
        _log("  · 宽基：已跳过（--no-broad）")
    else:
        _log("[5/6] 宽基成分")
        try:
            for code, name in BROAD_INDICES:
                mem = fetch_members(code, "宽基", key, args.force, stats)
                if mem is not None:
                    broad_members[code] = mem
                    broad_rows.append({"code": code, "name": name, "n_members": len(mem)})
        except ThsError as exc:
            _err("broad", str(exc))

    scope = {"l3": not args.no_l3, "concepts": not args.no_concepts, "broad": not args.no_broad}
    n_members_l2 = sum(len(board_members[c]) for c in board_members if str(c).startswith(PREFIX_L2))
    n_members_l3 = sum(len(board_members[c]) for c in board_members if str(c).startswith(PREFIX_L3))

    _log("[6/6] 落库")
    db_path = data_dir / "ths_board.db"
    if args.dry_run:
        _log(f"  · dry-run：不写库（目标 {db_path}）")
    else:
        try:
            wstats = write_db(db_path, boards, board_members, concept_rows, concept_members,
                              broad_rows, broad_members, scope, _now_str())
        except sqlite3.Error as exc:
            _err("db", f"落库失败：{type(exc).__name__}: {exc}")
            return _report(time.time() - t0, hard_fail=True)
        deleted = ", ".join(f"{k} {v} 行" for k, v in wstats["deleted"].items() if v)
        _log(f"  · 已替换号段：{deleted or '无旧行'}")
        if wstats["kept_l1"]:
            _log(f"  · 保留原有申万一级归属 {wstats['kept_l1']} 行（本脚本不重算 l1）")
        for table, sample in (wstats.get("leftovers") or {}).items():
            _log(f"  ! {table} 表还有非本次写入的行（如 {', '.join(map(str, sample))}）——"
                 f"可能是别的取数脚本写的，也可能是本次跳过的号段；换干净 --data-dir 可避免口径混用")
        problems = verify_db(db_path, boards, board_members, concept_rows, concept_members,
                             broad_rows, broad_members)
        for p in problems:
            _err("verify", p)
        if not problems:
            _log("  · 回读校验：六张表行数与写入一致")

    _log("")
    _log("== 汇总 ==")
    _log(f"  二级行业       : {len(l2_boards)}（成分 {n_members_l2} 行）")
    _log(f"  三级行业       : {len([c for c in boards if str(c).startswith(PREFIX_L3)])}"
         f"（成分 {n_members_l3} 行）")
    _log(f"  概念           : {len(concept_rows)}（成分 {sum(len(v) for v in concept_members.values())} 行）")
    _log(f"  宽基指数       : {len(broad_rows)}（成分 {sum(len(v) for v in broad_members.values())} 行）")
    _log(f"  成分请求       : 失败 {stats['fail']} / 空 {stats['empty']} / 走缓存 {stats['cached']}")
    if stats["bad"]:
        _log(f"  非 6 位 ticker : 丢弃 {stats['bad']} 个（如 {', '.join(stats['bad_samples'])}）")
    _log(f"  目标库         : {db_path}{'（未写）' if args.dry_run else ''}")
    return _report(time.time() - t0, hard_fail=False)


if __name__ == "__main__":
    sys.exit(main())
