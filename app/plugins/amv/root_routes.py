# -*- coding: utf-8 -*-
"""amv 插件根路径兼容路由（/stock_amv 与 amv_live/amv_regime/position_cap/amv_research，批 4 迁入）。"""
from __future__ import annotations

import contextlib
import os
import threading
import time
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

from app.core import paths as core_paths

AMV_DB = "amv_board.db"

def _digits(raw: Any, n: int = 6) -> str:
    """取前 n 位纯数字（'881166.TI' → '881166'）；不足 → 原串 strip。"""
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:n] if len(s) >= n else str(raw or "").strip()


@contextlib.contextmanager
def _conn(ctx: Any, name: str) -> Iterator[Any]:
    """取只读连接；库不可用 → 交出 None（调用方返回骨架/404，不抛穿）。"""
    conn = None
    try:
        conn = ctx.db_read(name)
    except FileNotFoundError:
        conn = None
    except PermissionError:
        conn = None
    except Exception:  # noqa: BLE001 - 其余不可用按降级处理（不伪装成 500）
        conn = None
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


def _rows(conn: Any, sql: str, params: Tuple[Any, ...] = ()) -> List[Any]:
    """执行查询；SQL/表缺失 → 空表（不同 SQLite 版本列差异不该炸端点）。"""
    try:
        return list(conn.execute(sql, params))
    except Exception:  # noqa: BLE001
        return []


# ================================================================ 11. /stock_amv/{ts_code}

def build_stock_amv(ctx: Any, ts_code: Any, days: Any) -> Dict[str, Any]:
    """个股活跃市值序列（旧 8800 `api_stock_amv` → `tdx_sector_api.stock_amv`）。

    旧端源 = `amv_tdx.db::stock_state(date,alive,sh)`（近 31 日）；该库已退役换成
    `amv_board.db`（同一张 `stock_state` 表、同一列名，仍在白名单内），故照旧端同一 SQL 取。

    返回 `{code, ts_code, dates, alive, sh, note}`（旧端逐键）；无该股快照 → 404
    + 旧端同一句 detail（前端显示「无 AMV 数据」）。
    """
    code6 = _digits(ts_code, 6)
    if not code6 or not code6.isdigit():
        raise HTTPException(status_code=404, detail="无该股 state 快照（state 仅保留近 31 日）")
    try:
        n = max(1, min(int(days or 120), 500))
    except (TypeError, ValueError):
        n = 120
    with _conn(ctx, AMV_DB) as conn:
        if conn is None:
            raise HTTPException(status_code=503,
                                detail="%s 不可读（未在白名单/文件缺失）" % AMV_DB)
        rows = _rows(conn,
                     "SELECT date,alive,sh FROM stock_state WHERE stock=? "
                     "ORDER BY date DESC LIMIT ?", (code6, n))
    if not rows:
        raise HTTPException(status_code=404, detail="无该股 state 快照（state 仅保留近 31 日）")
    rows = list(reversed(rows))
    return {"code": code6, "ts_code": str(ts_code),
            "dates": [r[0] for r in rows],
            "alive": [r[1] for r in rows],
            "sh": [r[2] for r in rows],
            "note": "活跃市值 = alive × 前复权收盘 × 流通股本；alive 为 0~1 无量纲活跃度"}



def _panel(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    """读 panel JSON；缺失/不可读 → None（调用方决定 404 还是降级，不抛穿）。"""
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        return None
    try:
        data = getter(name)
    except Exception:  # noqa: BLE001 - 缺文件/越权一律按「不可得」处理
        return None
    return data if isinstance(data, dict) else None

def _panel_or_404(ctx: Any, name: str) -> Dict[str, Any]:
    """透传类端点：文件缺失 → 404 + detail（任务书 §2.1 口径）。"""
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    try:
        return getter(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="%s.json 不存在：%s" % (name, exc))
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="%s 未在插件清单声明：%s" % (name, exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail="%s 读取失败：%s" % (name, exc))


def _name_index(ctx: Any) -> Dict[str, str]:
    """代码→名称（`ctx.json_read("stock_names")` 的 `names` 段：6 位码→名称）。"""
    reader = getattr(ctx, "json_read", None)
    if not callable(reader):
        return {}
    try:
        data = reader("stock_names")
    except Exception:  # noqa: BLE001 - 名表不可用不阻断持仓展示
        return {}
    names = data.get("names") if isinstance(data, dict) else None
    return names if isinstance(names, dict) else {}


def _suffix_of(code6: str) -> Optional[str]:
    """6 位码 → 交易所后缀；无法判定 → None（不猜、不下发）。

    ⚠ 与旧端的**唯一实质差异**：旧端 `common.names.name_map()` 的键是**完整 ts_code**
    （`688012.SH`，后缀来自 TDX 官方名表），这里 `ctx.json_read("stock_names")` 只有 6 位码，
    后缀必须**从号段推断**。判定顺序（先窄后宽，避免 9 开头被一律判成 SH）：
      920xxx               → BJ（北交所新号段）
      880/881/884/885      → SH（同花顺板块指数）
      4xxxxx / 8xxxxx      → BJ
      5xxxxx / 6xxxxx / 9x → SH
      0xxxxx / 1xxxxx / 3x → SZ
    推断不出 → None（结果里不出现，宁可少召回也不下发错后缀）。
    """
    if len(code6) != 6 or not code6.isdigit():
        return None
    if code6.startswith("920"):
        return "BJ"
    if code6[:3] in ("880", "881", "884", "885"):
        return "SH"
    head = code6[0]
    if head in "48":
        return "BJ"
    if head in "569":
        return "SH"
    if head in "013":
        return "SZ"
    return None

RS_TTL = 120.0                 # 收盘口径缓存 TTL（旧端 `_RS_TTL`）
# 实时口径缓存 TTL（旧端 `api_amv_research` 里的 `20.0` 字面值）。
# 快照本身已带 25s 缓存（`app/core/amvlive.py`），这里再压一层是为了不重复跑装配
# （全A 榜每条带 SVG，一次装配不轻）。
RS_TTL_LIVE = 20.0
RS_MEMBER_CAP = 100            # 成分股表最多下发 100 行（2026-10-26 主人定：「看太多也没有意义，
                               #   按排序方式返回前 100 只就够」）。`n_members` 始终为真值总数
RS_ALL_CAP = 300               # 全A 榜最多 300 行（按指数贡献取头部）
RS_DAYS_MIN, RS_DAYS_MAX = 12, 60
RS_DAYS_DEFAULT = 30
RS_PREHEAT = 11                # 首端多取几日供 MA10 起算（days + 10 ⇒ 多 10 日，取 11 保险）
RS_SPARK_W, RS_SPARK_H, RS_SPARK_PAD = 100.0, 26.0, 2.0
RS_LEVELS = ("L2", "L3", "CONCEPT")
RS_LEVEL_LABEL = {"L2": "同花顺二级", "L3": "同花顺三级", "CONCEPT": "自建"}
# 北交号段（口径源 `夏天-activity/工具/bj_scope.py` → `track_local_rebuild.BJ_CODE_PREFIXES`）。
RS_BJ_PREFIXES = ("92", "43", "83", "87", "88")

_RS_CACHE: Dict[tuple, Tuple[float, Any]] = {}
_RS_CACHE_LOCK = threading.Lock()
_RS_CACHE_MAX = 24


def _rs_is_bj(code: Any) -> bool:
    """是否北交所（号段判定，与 `bj_scope.is_bj` 同口径；见模块头差异 4）。"""
    return str(code)[:2] in RS_BJ_PREFIXES


_CUSTOM_CODE_FN: List[Any] = []   # 2026-10-25：自建板块码判据缓存（唯一源 ths_board_pool.is_custom_code）


def _is_custom_board(code: Any) -> bool:
    """是否自建板块码（999 段）。唯一源 = `夏天-activity/工具/ths_board_pool.is_custom_code`。

    2026-10-25：概念层改只算自建板块后，凡「能当板块点进去看走势/排名/成分」的入口
    都必须过本判据；纯名字反查/个股概念标签不过滤（主人定的分界线）。
    读不到工具目录（插件不应直接依赖业务工具）→ 保守返回 True（不过滤、不丢板块）。
    """
    with _RS_CACHE_LOCK:
        cached_fn = _CUSTOM_CODE_FN[0] if _CUSTOM_CODE_FN else ...
    if cached_fn is ...:
        import importlib.util  # noqa: PLC0415
        p = str(core_paths.SUMMER_TOOLS_DIR / "ths_board_pool.py")
        fn = None
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location("_pv_ths_board_pool", p)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            fn = m.is_custom_code
        with _RS_CACHE_LOCK:
            if not _CUSTOM_CODE_FN:
                _CUSTOM_CODE_FN.append(fn)
            cached_fn = _CUSTOM_CODE_FN[0]
    return True if cached_fn is None else cached_fn(code)


def _rs_cache_get(key: tuple, ttl: float) -> Optional[Any]:
    with _RS_CACHE_LOCK:
        hit = _RS_CACHE.get(key)
    if hit and (time.time() - hit[0]) < ttl:
        return hit[1]
    return None


def _rs_cache_put(key: tuple, value: Any) -> None:
    with _RS_CACHE_LOCK:
        _RS_CACHE[key] = (time.time(), value)
        if len(_RS_CACHE) > _RS_CACHE_MAX:
            for k in list(_RS_CACHE)[:-_RS_CACHE_MAX]:
                _RS_CACHE.pop(k, None)


# ---------------------------------------------------------------- 盘后落盘缓存（2026-11-07）
#
# 主人：「收盘后的数据就已经固定下来了，没必要每次都重拉重算」。
# 本端冷启动首次 6.8s（_rs_base 读 25 万行建矩阵），而且只在进程内存里；
# 重启后第一个打开盘中页的人又要等一次。把**收盘口径**结果写进
# `data/panel_v2/_cache/compat/amv_research.json`，按 amv_board.db / ths_board.db
# 的 mtime+size 失效：库不变就重启后也能秒开，库更新了（每天盘后重建）就重算一次。
#
# 边界：
#   · 只缓存 want_live=False 的结果（实时口径随快照变，不落盘）；
#   · 盘后时段（周末 / 16:10 后 / 09:15 前）把 live 参数当 0——收盘后快照已停，
#     结果与收盘口径一致；盘中仍按 live 请求实时算。
#     **16:10 的依据**（主人 2026-11-07 校正）：15:00 只是收市，数据还没重建完，
#     15:00–16:10 之间引用的仍是盘中/前一日库；收盘取数主链 `OH_PostCloseChain`
#     周一～五 16:10 才跑（登记册 A1 T36）。
#   · 读坏/写坏只退化为现算，不影响正确性。
_RS_DISK_NAME = "amv_research"
_RS_DISK_DBS = ("amv_board.db", "ths_board.db")


def _rs_is_postclose(ctx: Any) -> bool:
    """收盘后（数据固定）时段。唯一口径 = core `trade_clock.postclose()`
    （非交易日，或交易日 >= 16:40；16:40 = 链 READY_DEADLINE，16:21 才写完主库）。

    日历不可用/门面缺失 → 返回 False（宁可现算，不拿旧值当固定值）。
    """
    try:
        return bool(ctx.trade_clock.postclose())
    except Exception:  # noqa: BLE001 - 不可用就按“未就绪”处理
        return False


def _rs_disk_version(ctx: Any) -> str:
    """两个源库的 mtime+size；任一不可读 → 空串（不落盘）。"""
    parts: List[str] = []
    for name in _RS_DISK_DBS:
        try:
            conn = ctx.db_read(name)
        except Exception:  # noqa: BLE001 - 缺库/未声明 → 不缓存
            return ""
        try:
            rows = conn.execute("PRAGMA database_list").fetchall()
        except Exception:  # noqa: BLE001
            return ""
        finally:
            with contextlib.suppress(Exception):
                conn.close()
        p = str(rows[0][2]) if rows and len(rows[0]) >= 3 else ""
        if not p:
            return ""
        try:
            st = os.stat(p)
        except OSError:
            return ""
        parts.append("%s:%d:%d" % (name, st.st_mtime_ns, st.st_size))
    return "|".join(parts)


def _rs_disk_key(key: tuple) -> str:
    return "|".join(str(x) for x in key)


def _rs_db_latest(ctx: Any) -> str:
    """amv_board.db::stock_amv 最新交易日（数据日，不是生成时间）；不可读 → 空串。"""
    try:
        conn = ctx.db_read("amv_board.db")
    except Exception:  # noqa: BLE001
        return ""
    try:
        row = conn.execute("SELECT MAX(date) FROM stock_amv").fetchone()
        return str(row[0]) if row and row[0] else ""
    except Exception:  # noqa: BLE001
        return ""
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def _rs_disk_get(ctx: Any, key: tuple, version: str) -> Optional[Dict[str, Any]]:
    if not version:
        return None
    try:
        doc = ctx.cache_read(_RS_DISK_NAME)
    except Exception:  # noqa: BLE001 - 首次/未声明/损坏 → 现算
        return None
    if not isinstance(doc, dict) or doc.get("version") != version:
        return None
    items = doc.get("items")
    if not isinstance(items, dict):
        return None
    hit = items.get(_rs_disk_key(key))
    if not isinstance(hit, dict):
        return None
    # 铁律（主人 2026-11-07）：数据日必须等于当前库的最新日，
    # 不能把昨天的缓存当今天的结果返回（哪怕 mtime 因回填/拷贝没变）。
    if str(hit.get("asof") or "") != _rs_db_latest(ctx):
        return None
    return hit


def _rs_disk_put(ctx: Any, key: tuple, version: str, payload: Dict[str, Any]) -> None:
    if not version:
        return
    try:
        doc = ctx.cache_read(_RS_DISK_NAME)
    except Exception:  # noqa: BLE001
        doc = None
    if not isinstance(doc, dict) or doc.get("version") != version or not isinstance(doc.get("items"), dict):
        doc = {"version": version, "items": {}}
    doc["items"][_rs_disk_key(key)] = payload
    try:
        ctx.cache_write(_RS_DISK_NAME, doc)
    except Exception:  # noqa: BLE001 - 写失败只是下次多算一次
        pass


def _rs_pool(ctx: Any, level: str) -> Tuple[Dict[str, str], Dict[str, List[str]], str]:
    """板块池 → (names{code:name}, members{code:[stock6]}, 中文标签)。唯一源 = `ths_board.db`。

    口径澄清（旧端 2026-10-18 主人当场纠错）：这是**同花顺行业板块，不是申万**。
    二级码 881xxx.TI、三级码 884xxx.TI；表里的 `sw_level` 只是「层级」的历史字段名。

    2026-10-25 概念层口径切换（主人定）：CONCEPT 层只留**自建段**（999，当前仅 999001 物理AI）。
    本函数是「板块入口」（研究页概念层能点进去看走势/排名/成分），故必须过滤；
    纯名字反查/个股概念标签仍读全表。判据唯一源 = ths_board_pool.is_custom_code。
    """
    names: Dict[str, str] = {}
    members: Dict[str, List[str]] = {}
    conn = ctx.db_read("ths_board.db")
    try:
        if level == "CONCEPT":
            names = {str(c): n for c, n in conn.execute("SELECT code,name FROM concept")
                     if _is_custom_board(str(c))}
            for c, s in conn.execute("SELECT concept_code, stock FROM concept_member"):
                if str(c) in names:
                    members.setdefault(str(c), []).append(str(s))
            return names, members, RS_LEVEL_LABEL["CONCEPT"]
        sw = 3 if level == "L3" else 2
        names = {str(c): n for c, n in conn.execute(
            "SELECT code,name FROM board WHERE sw_level=?", (sw,))}
        for c, s in conn.execute(
                "SELECT m.board_code, m.stock FROM board_member m "
                "JOIN board b ON b.code=m.board_code WHERE b.sw_level=?", (sw,)):
            if str(c) in names:
                members.setdefault(str(c), []).append(str(s))
    finally:
        with contextlib.suppress(Exception):
            conn.close()
    return names, members, RS_LEVEL_LABEL.get(level, RS_LEVEL_LABEL["L2"])


def _rs_ffill(vals: Sequence[Optional[float]]) -> List[float]:
    """前值填充（None → 上一有效值）：停牌按 0 入均线会把 MA 拖低，产生假多空。"""
    out: List[float] = []
    last = 0.0
    for v in vals:
        if v is None:
            out.append(last)
        else:
            last = float(v)
            out.append(last)
    return out


def _rs_spark(series: Sequence[Optional[float]],
              ma: Sequence[Optional[float]]) -> Optional[Dict[str, Any]]:
    """近 N 日 AMV + MA10 → 多空分段 path（viewBox 100×26）。旧端 `_rs_spark` 逐行照搬。

    多空规则：该点 AMV ≥ MA10 → 多头（红）；否则空头（绿）。切点回接上一点保证视觉连续；
    缺点（停牌 NULL）断线。返回 {up,dn,ma,bias,up_last}；点数不足 → None。
    """
    n = len(series)
    pts = [v for v in series if v is not None] + [v for v in ma if v is not None]
    if len(pts) < 4:
        return None
    lo, hi = min(pts), max(pts)
    if hi <= lo:
        hi = lo + 1.0
    w, h, pad = RS_SPARK_W, RS_SPARK_H, RS_SPARK_PAD
    span = h - 2 * pad

    def X(i: int) -> int:
        return int(round(i / (n - 1) * w)) if n > 1 else 0

    def Y(v: float) -> int:
        return int(round(h - pad - (v - lo) / (hi - lo) * span))

    runs: List[Tuple[bool, List[Tuple[int, int]]]] = []
    brk = True
    for i, v in enumerate(series):
        if v is None:
            brk = True
            continue
        m = ma[i] if i < len(ma) else None
        if m is None:
            brk = True
            continue
        up = v >= m
        if not runs or runs[-1][0] != up:
            runs.append((up, [runs[-1][1][-1]] if (runs and not brk) else []))
        elif brk:
            runs.append((up, []))
        runs[-1][1].append((X(i), Y(v)))
        brk = False
    out = {"up": "", "dn": "", "ma": ""}
    for up, p in runs:
        if len(p) < 2:
            continue
        out["up" if up else "dn"] += "M" + "L".join("%d,%d" % xy for xy in p) + " "
    mpts = [(X(i), Y(v)) for i, v in enumerate(ma) if v is not None]
    if len(mpts) >= 2:
        out["ma"] = "M" + "L".join("%d,%d" % xy for xy in mpts)
    last = None
    for i in range(n - 1, -1, -1):
        if series[i] is not None and i < len(ma) and ma[i] is not None:
            last = (series[i], ma[i])
            break
    out["bias"] = round((last[0] / last[1] - 1.0) * 100, 2) if (last and last[1]) else None
    out["up_last"] = (last[0] >= last[1]) if last else None
    return out


def _rs_base(ctx: Any, level: str, days: int) -> Dict[str, Any]:
    """重活一次（按 level+days 缓存 RS_TTL 秒）：日期窗 / 逐股 AMV 矩阵 / 两日 alive-sh / 板块池 / 板块日序。

    设计初心与旧端 `_rs_base` 一致：把「读 25 万行 + 聚合 90 板块」与「按选中板块出表」拆开，
    重活只随交易日/级别/窗口变，不随选中板块变（否则换一个板块就要重跑 1.1s）。
    """
    ck = ("_base", level, days)
    hit = _rs_cache_get(ck, RS_TTL)
    if hit is not None:
        return hit
    names_s, members_s, label = _rs_pool(ctx, level)
    conn = ctx.db_read("amv_board.db")
    try:
        row = conn.execute("SELECT MAX(date) FROM stock_amv").fetchone()
        d1 = row[0] if row else None
        if not d1:
            return {"ok": False, "detail": "stock_amv 无数据"}
        tot_rows = conn.execute(
            "SELECT date,total FROM daily_total WHERE date<=? AND total IS NOT NULL ORDER BY date DESC LIMIT ?",
            (d1, days + RS_PREHEAT),
        ).fetchall()
        if tot_rows:
            tot = {d: v for d, v in tot_rows}
            dates = sorted(tot)
        else:
            tot = {d: v for d, v in conn.execute(
                "SELECT date,total FROM daily_total WHERE date<=?", (d1,))}
            dates = [r[0] for r in conn.execute(
                "SELECT DISTINCT date FROM stock_amv WHERE date<=? ORDER BY date DESC LIMIT ?",
                (d1, days + RS_PREHEAT))]
            dates = sorted(d for d in dates if tot.get(d))
        if len(dates) < 3:
            return {"ok": False, "detail": "交易日不足"}
        d0, d1 = dates[-2], dates[-1]
        T0, T1 = float(tot[d0]), float(tot[d1])
        pos = {d: i for i, d in enumerate(dates)}
        nD = len(dates)
        ser: Dict[str, List[Optional[float]]] = {}
        for d, s, a in conn.execute(
                "SELECT date,stock,amv FROM stock_amv WHERE date>=? AND date<=?", (dates[0], d1)):
            idx_d = pos.get(d)
            if idx_d is None:
                continue
            r = ser.get(str(s))
            if r is None:
                r = ser[str(s)] = [None] * nD
            r[idx_d] = (float(a) if a is not None else 0.0)
        st: Dict[str, Dict[str, Tuple[Optional[float], Optional[float]]]] = {}
        for d in (d0, d1):
            box: Dict[str, Tuple[Optional[float], Optional[float]]] = {}
            for s, al, sh in conn.execute(
                    "SELECT stock,alive,sh FROM stock_state WHERE date=?", (d,)):
                box[str(s)] = (float(al) if al is not None else None,
                               float(sh) if sh is not None else None)
            st[d] = box
    finally:
        with contextlib.suppress(Exception):
            conn.close()

    # 板块池剔北交（与 amv_live 聚合 mask 同源）⇒ Σ成分股 == 板块值，成分股表与板块同口径
    pools: Dict[str, List[str]] = {}
    for c, ms in members_s.items():
        lst = [s for s in ms if not _rs_is_bj(s)]
        if lst:
            pools[c] = lst
    bser: Dict[str, List[float]] = {}
    for c, lst in pools.items():
        acc = [0.0] * nD
        for s in lst:
            r = ser.get(s)
            if r is None:
                continue
            for i in range(nD):
                if r[i]:
                    acc[i] += r[i]
        bser[c] = acc
    out = {"ok": True, "names": names_s, "label": label, "dates": dates,
           "d0": d0, "d1": d1, "T0": T0, "T1": T1, "nD": nD,
           "ser": ser, "st": st, "pools": pools, "bser": bser}
    _rs_cache_put(ck, out)
    return out


def _rs_v(ser: Dict[str, List[Optional[float]]], s: str, i: int) -> float:
    """取某票第 i 个交易日的 AMV（缺行/停牌 NULL → 0.0，与 v9 聚合 contrib=0 同语义）。"""
    r = ser.get(s)
    if r is None:
        return 0.0
    v = r[i]
    return 0.0 if v is None else float(v)


def _rs_note(level: str) -> str:
    note = ("指数贡献‰ = Δ占比（与「日内演化」同式）；分项 + 大盘基准 = 指数贡献；"
            "缩略线 = 活跃市值对 MA10（与工作台详情卡同规则），红多/绿空")
    if level == "CONCEPT":
        note += "；自建板块多对多归属，各板块贡献**不可相加**（合计不为 0）"
    return note


def _rs_stale_for(level: str) -> Optional[Dict[str, Any]]:
    """同层级最近一次成功的板块级结果（EOD 重建窗口期兜底，旧端 2026-10-22 晚同款）。"""
    best: Optional[Tuple[float, Dict[str, Any]]] = None
    with _RS_CACHE_LOCK:
        items = list(_RS_CACHE.items())
    for k, v in items:
        if not (isinstance(k, tuple) and len(k) >= 5 and k[0] == level):
            continue
        if isinstance(v, tuple) and len(v) > 1 and isinstance(v[1], dict) and v[1].get("ok"):
            if best is None or v[0] > best[0]:
                best = (v[0], v[1])
    return best[1] if best else None


def build_amv_research(ctx: Any, level: Any = "L2", code: Any = "", days: Any = 30,
                       live: Any = 0, scope: Any = "board") -> Dict[str, Any]:
    """板块与个股研究（旧 8800 `api_amv_research` 同字段）：板块排名 + 成分股排名 + 贡献分项 + 缩略线。

    参数：`level`=L2/L3/CONCEPT（非法 → L2）；`code`=选中板块（缺省取贡献第一名）；
          `scope`=board（中栏=成分股）/all（中栏=全A个股）；`days`=缩略线交易日数（12–60，默认 30）；
          `live`=1 请求实时口径（旧端 `_rs_live` 同口径，快照经 core 门面 `ctx.amv_live` 拿）；
          取不到快照 → 分子分母全回收盘口径，`live_mode=false` + `live_err` 标原因。
    返回键与旧端逐字一致：
      `{ok, asof, prev, live_mode, live_date, live_err, level, level_label, n, total_pct, note,
        boards[], sel, sel_name, sel_contrib, n_members, sel_parts, members[], scope}`
    """
    lvl = str(level or "L2").upper()
    if lvl not in RS_LEVELS:
        lvl = "L2"
    try:
        days_n = max(RS_DAYS_MIN, min(int(days or RS_DAYS_DEFAULT), RS_DAYS_MAX))
    except (TypeError, ValueError):
        days_n = RS_DAYS_DEFAULT
    try:
        want_live = bool(int(live or 0))
    except (TypeError, ValueError):
        want_live = False
    sel_code = str(code or "").strip()
    scope = "all" if str(scope or "").lower() == "all" else "board"

    # 2026-11-07 盘后落盘：先查内存缓存，再查磁盘（命中回填内存），最后才调 `_rs_base`。
    if _rs_is_postclose(ctx):
        want_live = False           # 收盘后快照已停：统一走收盘口径
    key = (lvl, sel_code, days_n, 1 if want_live else 0, scope)
    hit = _rs_cache_get(key, RS_TTL_LIVE if want_live else RS_TTL)
    if hit is not None:
        return hit

    disk_ver = _rs_disk_version(ctx)
    disk_key = key
    if not want_live:
        disk_hit = _rs_disk_get(ctx, disk_key, disk_ver)
        if disk_hit is not None:
            _rs_cache_put(key, disk_hit)
            return disk_hit

    try:
        parts_fn = ctx.lib("amv_contrib").parts
        sma_fn = ctx.lib("amv_regime").sma
    except Exception as exc:  # noqa: BLE001 - 口径库不可用 = 本端点无法算，不编造
        raise HTTPException(status_code=503,
                            detail="口径库不可用：%s: %s" % (type(exc).__name__, exc))

    base = _rs_base(ctx, lvl, days_n)
    if not base.get("ok"):
        # 收盘后 EOD 重建 amv_board.db 的窗口期：回退到同层级**最近一次成功结果**并打 stale 标记
        # （面板体现为「保留最后一刻数据 + 未更新」，而不是整卡空白）。
        stale = _rs_stale_for(lvl)
        if stale is not None:
            p = dict(stale)
            p["stale"] = True
            return p
        return {"ok": False, "detail": base.get("detail"), "boards": [], "members": []}

    names_s, label = base["names"], base["label"]
    d0, d1, T0, T1, nD = base["d0"], base["d1"], base["T0"], base["T1"], base["nD"]
    ser, st, pools, bser = base["ser"], base["st"], base["pools"], base["bser"]
    # ---- 实时口径（2026-10-24 接，旧端 `_rs_live` 同口径）----
    # 只换「分子」：快照日 > d1（EOD 还没含当日）→ 基期 d1、分母 T1；
    # 快照日 <= d1（EOD 已含当日）→ 基期 d0、分母 T0。当日双算的保护与旧端逐行一致。
    snap = None
    live_err = None
    if want_live:
        panel = None
        try:
            panel = getattr(ctx, "amv_live", None)
        except Exception as exc:  # noqa: BLE001 - 未声明权限 / core 旧版 → 如实降级
            live_err = "%s: %s" % (type(exc).__name__, exc)
        if panel is None:
            # 契约未提供（core 版本过低 / manifest 未声明 data.amv_live）→ 如实降级
            live_err = live_err or ("core 未提供 ctx.amv_live（manifest.data.amv_live 未声明），"
                                    "live=1 已回退收盘口径")
        else:
            try:
                snap = panel.snapshot()
            except Exception as exc:  # noqa: BLE001 - 门面不可用 = 回退收盘口径，不招摘
                snap = None
                live_err = "%s: %s" % (type(exc).__name__, exc)
            if snap is not None and str(snap.get("date") or "") < str(d1):
                snap = None                 # 快照归属日比 EOD 还旧 → 不采信（不拿旧 tick 充实时）
            # 2026-11-19（主人：「数据突然消失 / 可能是双口径」）：
            #   当日快照只回来 1443/6168 只（coverage 23%）→ 实时 all_amv 只剩 EOD 的 23%，
            #   分母缩水把分项放大到几百 ‰（截图：停牌/缺数 -375.854、大盘基准 +440.708），
            #   而 v2 盘中卡的指数贡献不走这个残缺分母——所以一张卡正常、一页爆表。
            #   闸：实时 all_amv 与 EOD 同日口径偏离 >50% → 判为残缺，回退收盘口径（不编造）。
            if snap is not None:
                try:
                    _a = float(snap.get("all_amv") or 0.0)
                    _b = float(T1 or 0.0)
                    if _a <= 0 or _b <= 0 or not (0.5 <= _a / _b <= 2.0):
                        live_err = ("实时快照覆盖不足（全A AMV %.2f 万亿 vs EOD %.2f 万亿），"
                                    "已回退收盘口径" % (_a / 1e12, _b / 1e12))
                        snap = None
                except (TypeError, ValueError):
                    snap = None
                    live_err = "实时快照字段异常，已回退收盘口径"
            if snap is None and live_err is None:
                try:
                    live_err = panel.last_error()   # 空快照 / 超时 / 异常原因（可能为 None）
                except Exception:  # noqa: BLE001 - 门面无 last_error 就当无原因
                    live_err = None
    _use_d1 = snap is not None and bool(snap.get("date")) and str(snap["date"]) > str(d1)
    i_base = (nD - 1) if _use_d1 else (nD - 2)
    d_base = d1 if _use_d1 else d0
    T_base = T1 if _use_d1 else T0
    lvs = snap.get("stocks") if snap else None
    T1v = float(snap.get("all_amv")) if (snap and snap.get("all_amv") is not None) else T1

    def _x1(s: str) -> float:
        """当日分子：有快照取快照逐股 AMV（缺行 → 0.0），否则取 EOD 末日值（旧端同文）。"""
        if lvs is None:
            return _rs_v(ser, s, nD - 1)
        row = lvs.get(s)
        return float(row[0]) if row else 0.0

    def _a1s1(s: str) -> Tuple[Any, Any]:
        """当日 alive/sh：有快照取快照行，否则取 st[d1]（旧端同文）。"""
        if lvs is None:
            return st[d1].get(s) or (None, None)
        row = lvs.get(s)
        return (row[1], row[2]) if row else (None, None)

    # ---- 板块主表：s1 用快照聚合（旧端 `sum(_x1(s) for s in lst)`），否则用 EOD 末值 ----
    rows: List[Dict[str, Any]] = []
    for c, lst in pools.items():
        bs = bser[c]
        s1 = (sum(_x1(s) for s in lst) if lvs is not None else bs[-1])
        s0 = bs[i_base]
        if s1 <= 0 or s0 <= 0:
            continue
        # 加权涨跌%（Σ涨跌分项 / Σ基期AMV）——与四分项同源，零额外行情依赖
        px_sum = base_sum = 0.0
        for s in lst:
            x0, x1 = _rs_v(ser, s, i_base), _x1(s)
            if x0 <= 0 or x1 <= 0:
                continue
            a0, sh0 = st[d_base].get(s) or (None, None)
            a1, sh1 = _a1s1(s)
            p = parts_fn(x0, x1, a0, sh0, a1, sh1)
            px_sum += p[0]
            base_sum += x0
        # 多取 10 日仅供 MA10 起算：否则前 9 个点无均线 → 整条缩略线只画出右半段
        full = [(v if v > 0 else None) for v in bs[-(days_n + 10):]]
        maf = sma_fn(_rs_ffill(full), 10)
        sp = _rs_spark(full[-days_n:], maf[-days_n:])
        rows.append({
            "c": c, "n": names_s.get(c, c),
            "contrib": round((s1 / T1v - s0 / T_base) * 1000.0, 3),
            "amv_pct": round((s1 / s0 - 1.0) * 100.0, 2),
            "px_pct": round(px_sum / base_sum * 100.0, 2) if base_sum > 0 else None,
            "bias": sp["bias"] if sp else None,
            "up": sp["up_last"] if sp else None,
            "sp": {"up": sp["up"], "dn": sp["dn"], "ma": sp["ma"]} if sp else None,
        })
    rows.sort(key=lambda x: -x["contrib"])
    for i, r in enumerate(rows):
        r["rk"] = i + 1
    selset = {r["c"] for r in rows}
    sel = sel_code if sel_code in selset else (rows[0]["c"] if rows else "")
    sel_row = next((r for r in rows if r["c"] == sel), None)

    members: List[Dict[str, Any]] = []
    n_members = 0
    sel_parts = None
    nmap = _name_index(ctx)

    def _ts_of(s: str) -> str:
        return s + "." + (_suffix_of(s) or "SZ")

    def _mk(s: str) -> Optional[Dict[str, Any]]:
        """单只个股一行（贡献/AMV/涨跌/缩略线）—— 成分股表与全A榜同一套算法。"""
        x0, x1 = _rs_v(ser, s, i_base), _x1(s)
        if x0 <= 0 and x1 <= 0:
            return None
        a0, sh0 = st[d_base].get(s) or (None, None)
        a1, sh1 = _a1s1(s)
        serr = ser.get(s) or []
        full = [(v if (v is not None and v > 0) else None) for v in serr[-(days_n + 10):]]
        maf = sma_fn(_rs_ffill(full), 10)
        sp = _rs_spark(full[-days_n:], maf[-days_n:])
        if x0 > 0 and x1 > 0:
            ra = (a1 / a0) if (a0 and a0 > 0 and a1 and a1 > 0) else 1.0
            pxp = (x1 / x0 / ra - 1.0) * 100.0    # p1/p0−1（amv/alive 反解，零额外行情依赖）
        else:
            pxp = None
        ts = _ts_of(s)
        return {
            "c": s, "ts": ts,
            "n": nmap.get(s) or nmap.get(ts) or s,
            "contrib": round((x1 / T1v - x0 / T_base) * 1000.0, 3),
            "amv_pct": round((x1 / x0 - 1.0) * 100.0, 2) if (x0 > 0 and x1 > 0) else None,
            "px_pct": round(pxp, 2) if pxp is not None else None,
            "bias": sp["bias"] if sp else None,
            "up": sp["up_last"] if sp else None,
            "sp": {"up": sp["up"], "dn": sp["dn"], "ma": sp["ma"]} if sp else None,
        }

    if scope == "all" or sel:
        if scope == "all":
            # 全A：先只算贡献排序（两次查表 + 一次除法），取前 N 才算缩略线——不拿 5000 条 SVG 打爆下传
            cand: List[Tuple[str, float]] = []
            for s in ser:
                x0, x1 = _rs_v(ser, s, i_base), _x1(s)
                if x0 > 0 and x1 > 0:
                    cand.append((s, x1 / T1v - x0 / T_base))
            cand.sort(key=lambda t: -t[1])
            n_members = len(cand)
            for s, _ in cand[:RS_ALL_CAP]:
                m = _mk(s)
                if m:
                    members.append(m)
        else:
            # 先算贡献排序并截断至 RS_MEMBER_CAP，再算 SVG 缩略线（同 scope==all 策略）
            cand_m: List[Tuple[str, float]] = []
            for s in pools.get(sel, []):
                x0, x1 = _rs_v(ser, s, i_base), _x1(s)
                if x0 <= 0 and x1 <= 0:
                    continue
                cand_m.append((s, x1 / T1v - x0 / T_base))
            cand_m.sort(key=lambda t: -t[1])
            n_members = len(cand_m)
            for s, _ in cand_m[:RS_MEMBER_CAP]:
                m = _mk(s)
                if m:
                    members.append(m)
        members.sort(key=lambda x: -x["contrib"])
        for i, r in enumerate(members):
            r["rk"] = i + 1

    # 贡献分项：只要选中了板块就算（与中栏看全A还是看成分股无关——右栏详情始终对着选中板块）
    if sel and sel in pools:
        try:
            pp = [0.0] * 5
            for s in pools[sel]:
                x0, x1 = _rs_v(ser, s, i_base), _x1(s)
                if x0 <= 0 and x1 <= 0:
                    continue
                a0, sh0 = st[d_base].get(s) or (None, None)
                a1, sh1 = _a1s1(s)
                q = parts_fn(x0, x1, a0, sh0, a1, sh1)
                for k in range(5):
                    pp[k] += q[k]
            bsel = bser.get(sel) or []
            amv0 = bsel[i_base] if (0 <= i_base < len(bsel)) else 0.0
            sel_parts = {
                "px": round(pp[0] / T1v * 1000.0, 3),
                "sh": round(pp[1] / T1v * 1000.0, 3),
                "act": round(pp[2] / T1v * 1000.0, 3),
                "new": round(pp[3] / T1v * 1000.0, 3),
                "susp": round(pp[4] / T1v * 1000.0, 3),
                "den": round(-amv0 * (T1v / T_base - 1.0) / T1v * 1000.0, 3),
                "total": (sel_row or {}).get("contrib"),
                "cover": round((pp[0] + pp[1] + pp[2] + pp[3] + pp[4]
                                - amv0 * (T1v / T_base - 1.0)) / T1v * 1000.0, 3),
            }
        except Exception:  # noqa: BLE001 - 分项失败不影响主表
            sel_parts = None

    # 全A 汇总分项（2026-11-06 主人：全A 视图下也要看 AMV 贡献分项分解）。
    # 只对 scope=all 算，口径与板块分项同一套 parts_fn / T1v / T_base：
    #   四档 = Σ 逐股 parts（单边缺数也计入，与板块分支同条件）；
    #   大盘基准 = −T_base×(T1v/T_base−1)（全A 以自己为分母），合计恒 0‰——
    #   与板块页指数层「沪深全A」的 contrib 同一恒等式（合计 0.000‰ 是自洽证据，不是缺数）。
    all_parts = None
    if scope == "all":
        try:
            ap = [0.0] * 5
            n_calc = 0
            for s in ser:
                if _rs_is_bj(s):
                    continue                # 与板块页「沪深全A」同口径：剔北交所（5223 只）
                x0, x1 = _rs_v(ser, s, i_base), _x1(s)
                if x0 <= 0 and x1 <= 0:
                    continue
                n_calc += 1
                a0, sh0 = st[d_base].get(s) or (None, None)
                a1, sh1 = _a1s1(s)
                q = parts_fn(x0, x1, a0, sh0, a1, sh1)
                for k in range(5):
                    ap[k] += q[k]
            all_parts = {
                "px": round(ap[0] / T1v * 1000.0, 3),
                "sh": round(ap[1] / T1v * 1000.0, 3),
                "act": round(ap[2] / T1v * 1000.0, 3),
                "new": round(ap[3] / T1v * 1000.0, 3),
                "susp": round(ap[4] / T1v * 1000.0, 3),
                "den": round(-T_base * (T1v / T_base - 1.0) / T1v * 1000.0, 3),
                # 合计实算不硬写 0：明细（stock_amv 全部行）与 daily_total 完全对齐时
                # 自然为 0；万一两边口径有缺口，这个值如实把差额摆出来，不藏。
                "total": round((sum(ap) - T_base * (T1v / T_base - 1.0)) / T1v * 1000.0, 3),
                "n_calc": n_calc,
            }
        except Exception:  # noqa: BLE001 - 分项失败不影响主表
            all_parts = None

    payload = {
        "ok": True, "asof": (snap.get("asof") if (snap and snap.get("asof")) else d1),
        "prev": d_base,
        "live_mode": bool(snap), "live_date": (snap.get("date") if snap else None),
        "live_err": (live_err or None) if want_live else None,
        "level": lvl, "level_label": label, "n": len(rows),
        "total_pct": round((T1v / T_base - 1.0) * 100.0, 3),
        "note": _rs_note(lvl),
        "boards": rows, "sel": sel,
        "sel_name": names_s.get(sel, sel),
        "sel_contrib": sel_row["contrib"] if sel_row else None,
        "n_members": n_members, "sel_parts": sel_parts, "members": members,
        "scope": scope,
    }
    # 只在 scope=all 追加：board 模式的键集必须与旧端逐字一致（不加多余键）
    if all_parts is not None:
        payload["all_parts"] = all_parts
    _rs_cache_put(key, payload)
    # 只落“有内容且数据日与库一致”的结果；空榜/取数夹生一律不写。
    if not want_live and payload.get("boards") and str(payload.get("asof") or ""):
        _rs_disk_put(ctx, key, disk_ver, payload)
    return payload

def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/stock_amv/{ts_code}")
    def stock_amv(ts_code: str, days: int = Query(default=120)) -> Dict[str, Any]:
        return build_stock_amv(ctx, ts_code, days)

    @router.get("/amv_live.json")
    def amv_live_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "amv_live")

    @router.get("/amv_regime_latest.json")
    def amv_regime_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "amv_regime_latest")

    @router.get("/position_cap_latest.json")
    def position_cap_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "position_cap_latest")

    @router.get("/amv_research.json")
    def amv_research_json(level: str = Query(default="L2"), code: str = Query(default=""),
                          days: int = Query(default=30), live: int = Query(default=0),
                          scope: str = Query(default="board")) -> Dict[str, Any]:
        return build_amv_research(ctx, level=level, code=code, days=days,
                                  live=live, scope=scope)

    @router.get("/amv_research")
    def amv_research(level: str = Query(default="L2"), code: str = Query(default=""),
                     days: int = Query(default=30), live: int = Query(default=0),
                     scope: str = Query(default="board")) -> Dict[str, Any]:
        return build_amv_research(ctx, level=level, code=code, days=days,
                                  live=live, scope=scope)

    return router
