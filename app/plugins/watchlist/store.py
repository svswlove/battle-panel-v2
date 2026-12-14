# -*- coding: utf-8 -*-
"""watchlist 兼容层存储、缓存与文档规整基础设施。"""
from __future__ import annotations

import contextlib
import os
import re
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from fastapi import HTTPException

from app.core.contract import get_sim_context as _core_get_sim_context, is_replay as _core_is_replay
from app.shared.values import now_str
from app.shared.watchlist_groups import item_groups as _wl_item_groups, sync_item_groups as _wl_sync_item_groups

PANEL = "watchlist"
PANEL_QUOTES = "watchlist_quotes"

WATCH_GROUP_DEFAULT: Dict[str, str] = {"stock": "stock_default", "sector": "sector_default"}
WATCH_GROUP_DEFAULT_NAME: Dict[str, str] = {"stock": "自选", "sector": "板块"}
WATCH_GROUP_HOLDINGS_ID = "stock_holdings"
WATCH_GROUP_HOLDINGS_NAME = "持仓"

CACHE_TTL_S = 60.0
DB_TTL_S = 900.0
EOD_BATCH_TTL_S = 60.0
PAYLOAD_TTL_S = 6.0

_WATCH_LOCK = threading.Lock()
_CACHE: Dict[str, Tuple[float, Any]] = {}
_CACHE_LOCK = threading.Lock()

_DISK_NAME = "watchlist_enrich_cache"
_DISK_VERSION = 1
_DISK_DBS: Tuple[str, ...] = ("amv_board.db", "ths_board.db", "buy_signal.db")
_DISK_RECHECK_S = 30.0
_MISS = object()
_DISK: Dict[str, Any] = {
    "owner": None, "loaded": False, "stamps": {},
    "items": {}, "dirty": False, "next_check": 0.0,
}
_DISK_LOCK = threading.Lock()

_NAME_BAD = re.compile(r"^[\s?？\ufffd]*$")

# 无 ctx.quotes.resolve_global_index 时的内置外盘指数规范兜底表：key(大写) -> (canonical_code, 标准中文名)
_GLOBAL_INDEX_FALLBACK: Dict[str, Tuple[str, str]] = {
    "^N225": ("^N225", "日经225"),
    "^KS11": ("^KS11", "韩国KOSPI"),
    "NQ=F": ("NQ=F", "纳指期货"),
    "^IXIC": ("^IXIC", "纳斯达克"),
    "^GSPC": ("^GSPC", "标普500"),
    "^DJI": ("^DJI", "道琼斯"),
    "^HSI": ("^HSI", "恒生指数"),
    "A_DJI": ("A_DJI", "道琼斯"),
    "A_SPX": ("A_SPX", "标普500"),
    "A_IXIC": ("A_IXIC", "纳斯达克"),
    "A_NDX": ("A_NDX", "纳斯达克100"),
    "NK0Y": ("NK0Y", "日经225期指"),
    "C_NQJP": ("C_NQJP", "纳斯达克日本"),
    "D_NQKR": ("D_NQKR", "纳斯达克韩国"),
    "A_SOX": ("A_SOX", "费城半导体"),
    "A_HXC": ("A_HXC", "金龙中国指数"),
    "CNY0": ("CNY0", "富时A50期指"),
    "HSI": ("HSI", "恒生指数"),
    "HZ5017": ("HZ5017", "恒生科技指数"),
    "B_DAX": ("B_DAX", "德国DAX"),
}

_US_CODE_FALLBACK_RE = re.compile(
    r"^(?:US:([A-Za-z][A-Za-z0-9._-]{0,11})|([A-Za-z][A-Za-z0-9._-]{0,11})\.US)$",
    re.IGNORECASE,
)
_HK_CODE_FALLBACK_RE = re.compile(
    r"^(?:HK:(\d{4,5})|(\d{4,5})\.HK)$",
    re.IGNORECASE,
)


def _unescape_global(raw: Any) -> str:
    s = str(raw or "").strip()
    if "%" in s:
        s = re.sub(r"%5[eE]", "^", s)
        s = re.sub(r"%3[dD]", "=", s)
    return s.upper()


def _resolve_global_index(code: Any, ctx: Any = None) -> Optional[Dict[str, Any]]:
    """解析外盘/港美股规范信息；优先调 ctx.quotes.resolve_global_index，缺省兜底内置表与规范码正则。"""
    if not code:
        return None
    raw = str(code).strip()
    if not raw:
        return None
    facade = getattr(ctx, "quotes", None) if ctx is not None else None
    fn = getattr(facade, "resolve_global_index", None) if facade is not None else None
    if callable(fn):
        try:
            hit = fn(raw)
            if isinstance(hit, dict) and hit.get("code"):
                return hit
        except Exception:  # noqa: BLE001
            pass
    fb = _GLOBAL_INDEX_FALLBACK.get(_unescape_global(raw))
    if fb is not None:
        return {"code": fb[0], "name": fb[1]}
    m_us = _US_CODE_FALLBACK_RE.match(raw)
    if m_us is not None:
        ticker = (m_us.group(1) or m_us.group(2) or "").upper()
        if ticker:
            return {"code": f"{ticker}.US", "name": ticker, "kind": "美股"}
    m_hk = _HK_CODE_FALLBACK_RE.match(raw)
    if m_hk is not None:
        digits = (m_hk.group(1) or m_hk.group(2) or "").zfill(5)
        canon = f"{digits}.HK"
        return {"code": canon, "name": canon, "kind": "港股"}
    return None


def _is_global_code(code: Any, ctx: Any = None) -> bool:
    return _resolve_global_index(code, ctx=ctx) is not None


def _opt(owner: Any, name: str, default: Any) -> Any:
    return getattr(owner, name, default) if owner is not None else default


def _sim_context(ctx: Any = None) -> Any:
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    if sim is not None:
        fn = getattr(sim, "current", None) or getattr(sim, "get_sim_context", None)
        if callable(fn):
            try:
                cur = fn()
                if cur is not None:
                    return cur
            except Exception:  # noqa: BLE001
                pass
    return _core_get_sim_context()


def _is_sim_replay(ctx: Any = None) -> bool:
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    fn = getattr(sim, "is_replay", None) if sim is not None else None
    if callable(fn):
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            pass
    return bool(_core_is_replay())


def _sim_scope(ctx: Any = None, granularity: str = "stream") -> str:
    if not _is_sim_replay(ctx):
        return ""
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    fn = getattr(sim, "cache_scope", None) if sim is not None else None
    if callable(fn):
        try:
            sc = str(fn(granularity) or "")
            if sc and sc != "live":
                return sc
        except TypeError:
            try:
                sc = str(fn() or "")
                if sc and sc != "live":
                    return sc
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass
    c = _sim_context(ctx)
    wm = str(getattr(c, "daily_watermark", "") or getattr(c, "as_of_date", "") or "")
    rev = int(bool(getattr(c, "reveal", False)))
    if granularity == "daily":
        return f"replay:d:{wm}:r{rev}"
    sid = str(getattr(c, "session_id", "") or "")
    d8 = str(getattr(c, "as_of_date", "") or "")
    hms = str(getattr(c, "as_of_time", "") or "15:00:00")
    return f"replay:{sid}:{d8}:{hms}:w{wm}:r{rev}"


def _sim_now(ctx: Any = None) -> datetime:
    if not _is_sim_replay(ctx):
        return datetime.now()
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    eff_fn = getattr(sim, "effective_now", None) if sim is not None else None
    if callable(eff_fn):
        try:
            dt = eff_fn()
            if isinstance(dt, datetime):
                return dt
        except Exception:  # noqa: BLE001
            pass
    c = _sim_context(ctx)
    d8 = str(getattr(c, "as_of_date", "") or "").replace("-", "")[:8]
    hms = str(getattr(c, "as_of_time", "") or "15:00:00")
    if len(hms) == 5:
        hms += ":00"
    if len(d8) == 8 and d8.isdigit():
        try:
            return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
        except ValueError:
            pass
    return datetime.now()


def _sim_now_str(ctx: Any = None) -> str:
    if not _is_sim_replay(ctx):
        return now_str()
    return _sim_now(ctx).strftime("%Y-%m-%d %H:%M:%S")


def _scoped_key(key: str, ctx: Any = None, granularity: str = "stream") -> str:
    scope = _sim_scope(ctx, granularity=granularity)
    return f"{scope}|{key}" if scope else key


def _to_ts_code(code: Any, ctx: Any = None) -> Optional[str]:
    """6 位码 → ts_code；已是 ts_code 原样返回；放行外盘规范代码；非法 → None（含 15x 深市 ETF、920x 北交所）。"""
    if not code:
        return None
    s = str(code).strip()
    if len(s) == 9 and s[6] == "." and s[:6].isdigit() and s[7:].upper() in ("SH", "SZ", "BJ"):
        return s
    if len(s) == 6 and s.isdigit():
        if s[:3] == "920":
            return s + ".BJ"
        if s[0] in ("6", "5", "9"):
            return s + ".SH"
        if s[0] in ("0", "2", "3"):
            return s + ".SZ"
        if s.startswith("15"):
            return s + ".SZ"
        if s[0] in ("4", "8"):
            return s + ".BJ"
        return None
    g = _resolve_global_index(s, ctx=ctx)
    if g is not None:
        return str(g["code"])
    return None


def _cache_get(key: str, ttl: float = CACHE_TTL_S, ctx: Any = None) -> Tuple[bool, Any]:
    ck = _scoped_key(key, ctx=ctx)
    with _CACHE_LOCK:
        hit = _CACHE.get(ck)
    if hit is None:
        return False, None
    return ((time.monotonic() - hit[0]) < ttl), hit[1]


def _cache_put(key: str, value: Any, ctx: Any = None) -> None:
    ck = _scoped_key(key, ctx=ctx)
    with _CACHE_LOCK:
        _CACHE[ck] = (time.monotonic(), value)
        if len(_CACHE) > 4096:
            _CACHE.clear()


def _disk_get(key: str) -> Any:
    with _DISK_LOCK:
        return _DISK["items"].get(key, _MISS)


def _is_cached(key: str, ttl: float = DB_TTL_S, persist: bool = True, ctx: Any = None) -> bool:
    if _is_sim_replay(ctx):
        persist = False
    ok, _ = _cache_get(key, ttl, ctx=ctx)
    if ok:
        return True
    if persist:
        hit = _disk_get(key)
        if hit is not _MISS:
            _cache_put(key, hit, ctx=ctx)
            return True
    return False


def _store_cached(key: str, value: Any, persist: bool = True, ctx: Any = None) -> None:
    if _is_sim_replay(ctx):
        persist = False
    _cache_put(key, value, ctx=ctx)
    if persist:
        _disk_put(key, value)


def _chunks(seq: List[str], size: int = 400) -> Iterable[List[str]]:
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def _cached(key: str, build: Callable[[], Any], ttl: float = CACHE_TTL_S,
            persist: bool = False, ctx: Any = None) -> Any:
    if _is_sim_replay(ctx):
        persist = False
    ok, val = _cache_get(key, ttl, ctx=ctx)
    if ok:
        return val
    if persist:
        hit = _disk_get(key)
        if hit is not _MISS:
            _cache_put(key, hit, ctx=ctx)
            return hit
    val = build()
    _cache_put(key, val, ctx=ctx)
    if persist:
        _disk_put(key, val)
    return val


def _reset_cache(prefix: str = "") -> None:
    with _CACHE_LOCK:
        if not prefix:
            _CACHE.clear()
        else:
            for k in [x for x in _CACHE if x.startswith(prefix)]:
                _CACHE.pop(k, None)
    with _DISK_LOCK:
        _DISK["next_check"] = 0.0


def _reset_disk_state() -> None:
    with _DISK_LOCK:
        _DISK.update(owner=None, loaded=False, stamps={}, items={}, dirty=False, next_check=0.0)


@contextlib.contextmanager
def _db(ctx: Any, name: str) -> Iterator[Optional[Any]]:
    getter = getattr(ctx, "db_read", None)
    if not callable(getter):
        yield None
        return
    try:
        conn = getter(name)
    except Exception:  # noqa: BLE001
        yield None
        return
    try:
        yield conn
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def _rows(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    cur = conn.execute(sql, tuple(params))
    return [] if cur.description is None else [tuple(r) for r in cur.fetchall()]


def _db_stamps(ctx: Any) -> Dict[str, List[int]]:
    out: Dict[str, List[int]] = {}
    for name in _DISK_DBS:
        try:
            conn = ctx.db_read(name)
        except Exception:  # noqa: BLE001
            return {}
        try:
            rows = _rows(conn, "PRAGMA database_list")
        except Exception:  # noqa: BLE001
            return {}
        finally:
            with contextlib.suppress(Exception):
                conn.close()
        path = str(rows[0][2]) if rows and len(rows[0]) >= 3 else ""
        if not path:
            return {}
        try:
            st = os.stat(path)
        except OSError:
            return {}
        out[name] = [int(st.st_mtime_ns), int(st.st_size)]
    return out


def _disk_ensure(ctx: Any, owner: Any = None) -> None:
    if _is_sim_replay(ctx):
        return
    cache_owner = id(ctx)
    if (_DISK["loaded"] and _DISK["owner"] == cache_owner
            and time.monotonic() < float(_DISK["next_check"] or 0)):
        return
    ver = _opt(owner, "_DISK_VERSION", _DISK_VERSION)
    with _DISK_LOCK:
        now = time.monotonic()
        if (_DISK["loaded"] and _DISK["owner"] == cache_owner
                and now < float(_DISK["next_check"] or 0)):
            return
        stamps = _db_stamps(ctx)
        _DISK["next_check"] = time.monotonic() + _DISK_RECHECK_S
        if not stamps:
            _DISK.update(owner=cache_owner, loaded=True, stamps={}, items={}, dirty=False)
            return
        same_ctx = (_DISK["loaded"] and _DISK["owner"] == cache_owner)
        if same_ctx and _DISK["stamps"] == stamps:
            return
        doc: Any = None
        try:
            doc = ctx.json_read(_DISK_NAME)
        except Exception:  # noqa: BLE001
            doc = None
        usable = (isinstance(doc, dict)
                  and doc.get("version") == ver
                  and doc.get("stamps") == stamps
                  and isinstance(doc.get("items"), dict))
        _DISK.update(owner=cache_owner, loaded=True, stamps=stamps,
                     items=dict(doc["items"]) if usable else {},
                     dirty=not usable)


def _disk_put(key: str, value: Any) -> None:
    with _DISK_LOCK:
        items = _DISK["items"]
        items[key] = value
        if len(items) > 8192:
            items.clear()
        _DISK["dirty"] = True


def _disk_flush(ctx: Any, owner: Any = None) -> None:
    if _is_sim_replay(ctx):
        return
    ver = _opt(owner, "_DISK_VERSION", _DISK_VERSION)
    with _DISK_LOCK:
        if not _DISK["dirty"] or _DISK["owner"] != id(ctx):
            return
        payload = {"version": ver, "stamps": _DISK["stamps"],
                   "written_at": now_str(), "items": dict(_DISK["items"])}
        _DISK["dirty"] = False
    try:
        ctx.misc_write(_DISK_NAME, payload)
    except Exception:  # noqa: BLE001
        with _DISK_LOCK:
            _DISK["dirty"] = True
        return
    try:
        ctx.logger.info("enrich cache flush: %d items", len(payload["items"]))
    except Exception:  # noqa: BLE001
        pass


def _panel_getter(ctx: Any):
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    return getter


def _read_doc_lenient(ctx: Any) -> Dict[str, Any]:
    getter = _panel_getter(ctx)
    try:
        doc = getter(PANEL)
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="watchlist 未在插件清单声明：%s" % (exc,))
    except FileNotFoundError:
        return {}
    except Exception:  # noqa: BLE001
        return {}
    return doc if isinstance(doc, dict) else {}


def _read_doc_for_write(ctx: Any) -> Dict[str, Any]:
    getter = _panel_getter(ctx)
    try:
        doc = getter(PANEL)
    except FileNotFoundError:
        return {}
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="watchlist 未在插件清单声明：%s" % (exc,))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail="watchlist 读取失败，拒绝写入（防覆盖）：%s: %s" % (type(exc).__name__, exc),
        )
    if not isinstance(doc, dict):
        raise HTTPException(status_code=503, detail="watchlist 顶层不是对象，拒绝写入")
    return doc


def _write_doc(ctx: Any, payload: Dict[str, Any]) -> None:
    writer = getattr(ctx, "panel_write", None)
    if not callable(writer):
        raise HTTPException(status_code=500, detail="ctx.panel_write 不可用")
    try:
        writer(PANEL, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="watchlist 未在 data.write 声明：%s" % (exc,))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="watchlist 写入失败：%s" % (exc,))
    _reset_cache(_scoped_key("payload:", ctx=ctx))


def _read_panel_opt(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        return None
    try:
        data = getter(name)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def _norm_group(raw: Any, idx: int) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    gid = str(raw.get("id") or "").strip()
    kind = str(raw.get("kind") or "stock")
    if not gid or kind not in ("stock", "sector"):
        return None
    try:
        order = int(raw.get("order"))
    except (TypeError, ValueError):
        order = idx
    out = dict(raw)
    out["id"] = gid
    out["name"] = str(raw.get("name") or gid)
    out["kind"] = kind
    out["order"] = order
    return out


def _legacy_holdings_group_ids(doc: Dict[str, Any]) -> set[str]:
    """返回 doc['groups'] 中用户旧自建的个股「持仓」分组 id（与内置 stock_holdings 去重合并）。"""
    raw = doc.get("groups") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return set()
    out: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        gid = str(item.get("id") or "").strip()
        kind = str(item.get("kind") or "stock")
        name = str(item.get("name") or "").strip()
        if gid and gid != WATCH_GROUP_HOLDINGS_ID and kind == "stock" and name == WATCH_GROUP_HOLDINGS_NAME:
            out.add(gid)
    return out


def _groups_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = doc.get("groups") if isinstance(doc, dict) else None
    legacy_ids = _legacy_holdings_group_ids(doc)
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(raw, list):
        for idx, item in enumerate(raw):
            grp = _norm_group(item, idx)
            if grp is None or grp["id"] in legacy_ids or grp["id"] in seen:
                continue
            if grp["id"] == WATCH_GROUP_HOLDINGS_ID:
                grp["name"] = WATCH_GROUP_HOLDINGS_NAME
                grp["kind"] = "stock"
            seen.add(grp["id"])
            out.append(grp)
    if WATCH_GROUP_HOLDINGS_ID not in seen:
        out.append({
            "id": WATCH_GROUP_HOLDINGS_ID,
            "name": WATCH_GROUP_HOLDINGS_NAME,
            "kind": "stock",
            "order": -1,
        })
        seen.add(WATCH_GROUP_HOLDINGS_ID)
    for kind, gid in WATCH_GROUP_DEFAULT.items():
        if gid not in seen:
            grp = {"id": gid, "name": WATCH_GROUP_DEFAULT_NAME[kind], "kind": kind,
                   "order": 0 if kind == "stock" else 100}
            out.append(grp)
            seen.add(gid)
    out.sort(key=lambda g: (g.get("order", 0), g["id"]))
    return out


def _norm_item(raw: Any, idx: int, valid_gids: Sequence[str],
               legacy_ids: Optional[set[str]] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    code = str(raw.get("code") or raw.get("ts_code") or "").strip()
    if not code:
        return None
    kind = str(raw.get("kind") or "stock")
    if kind not in ("stock", "sector"):
        kind = "stock"
    try:
        order = int(raw.get("order"))
    except (TypeError, ValueError):
        order = idx
    out = dict(raw)
    out["kind"] = kind
    out["code"] = code
    out["name"] = str(raw.get("name") or "")
    out["added_at"] = str(raw.get("added_at") or "")
    out["order"] = order
    groups_list = _wl_item_groups(out, valid_gids=valid_gids, legacy_holdings_ids=legacy_ids)
    gid = str(raw.get("group") or "").strip()
    if legacy_ids and gid in legacy_ids:
        gid = WATCH_GROUP_HOLDINGS_ID
    _wl_sync_item_groups(out, groups_list, primary=gid if gid in groups_list else groups_list[0])
    return out


def _items_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return []
    legacy_ids = _legacy_holdings_group_ids(doc)
    gids = [g["id"] for g in _groups_of(doc)]
    out: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw):
        row = _norm_item(item, idx, gids, legacy_ids=legacy_ids)
        if row is not None:
            out.append(row)
    out.sort(key=lambda x: (x.get("order", 0), x.get("added_at", "")))
    return out


def _save(ctx: Any, doc: Dict[str, Any], items: List[Dict[str, Any]],
          groups: List[Dict[str, Any]]) -> Dict[str, Any]:
    valid = {g["id"]: g for g in groups}
    valid_ids = list(valid.keys())
    ordered = sorted(items, key=lambda x: (x.get("order", 0), x.get("added_at", "")))
    for i, item in enumerate(ordered):
        item["order"] = i
        gs = _wl_item_groups(item, valid_gids=valid_ids)
        gid = str(item.get("group") or "").strip()
        _wl_sync_item_groups(item, gs, primary=gid if gid in gs else gs[0])

    meta_src = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    meta = dict(meta_src)
    meta["schema_version"] = meta.get("schema_version") or "1.0.0"
    meta["document_type"] = meta.get("document_type") or "watchlist"
    meta["updated_at"] = _sim_now_str(ctx) if _is_sim_replay(ctx) else now_str()
    meta["source"] = "server"

    payload: Dict[str, Any] = dict(doc)
    payload["meta"] = meta
    payload["groups"] = groups
    payload["items"] = ordered
    _write_doc(ctx, payload)
    return payload


def _search_index(ctx: Any) -> Tuple[Dict[str, str], Dict[str, str]]:
    reader = getattr(ctx, "json_read", None)
    if not callable(reader):
        return {}, {}
    try:
        data = reader("stock_names")
    except Exception:  # noqa: BLE001
        return {}, {}
    if not isinstance(data, dict):
        return {}, {}
    names = data.get("names")
    etfs = data.get("etfs")
    return (names if isinstance(names, dict) else {},
            etfs if isinstance(etfs, dict) else {})


def _name_or_lookup(ctx: Any, code: str, name: Any) -> str:
    nm = str(name or "").strip()
    g = _resolve_global_index(code, ctx=ctx)
    if nm and not _NAME_BAD.match(nm):
        if g is not None and g.get("name") and nm.upper() == str(g.get("code") or code).strip().upper():
            return str(g["name"]).strip()
        return nm
    if g is not None and g.get("name"):
        return str(g["name"]).strip()
    try:
        names, etfs = _search_index(ctx)
    except Exception:  # noqa: BLE001
        names, etfs = {}, {}
    c6 = str(code or "").split(".")[0].strip().upper()
    hit = names.get(c6) or names.get(c6.lower()) or etfs.get(c6) or ""
    return str(hit).strip() or nm or c6


def _body_dict(body: Any) -> Dict[str, Any]:
    return body if isinstance(body, dict) else {}
