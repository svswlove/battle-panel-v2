# -*- coding: utf-8 -*-
"""watchlist 存储、缓存与文档规整基础设施。"""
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

PANEL, PANEL_QUOTES = "watchlist", "watchlist_quotes"
WATCH_GROUP_DEFAULT = {"stock": "stock_default", "sector": "sector_default"}
WATCH_GROUP_DEFAULT_NAME = {"stock": "自选", "sector": "板块"}
WATCH_GROUP_HOLDINGS_ID, WATCH_GROUP_HOLDINGS_NAME = "stock_holdings", "持仓"

CACHE_TTL_S, DB_TTL_S, EOD_BATCH_TTL_S, PAYLOAD_TTL_S = 60.0, 900.0, 60.0, 6.0
_WATCH_LOCK, _CACHE_LOCK, _DISK_LOCK = threading.Lock(), threading.Lock(), threading.Lock()
_CACHE: Dict[str, Tuple[float, Any]] = {}

_DISK_NAME, _DISK_VERSION, _DISK_RECHECK_S = "watchlist_enrich_cache", 1, 30.0
_DISK_DBS = ("amv_board.db", "ths_board.db", "buy_signal.db")
_MISS = object()
_DISK: Dict[str, Any] = {
    "owner": None, "loaded": False, "stamps": {}, "items": {}, "dirty": False, "next_check": 0.0,
}

_NAME_BAD = re.compile(r"^[\s?？\ufffd]*$")
_GLOBAL_INDEX_FALLBACK: Dict[str, str] = {
    "^N225": "日经225", "^KS11": "韩国KOSPI", "NQ=F": "纳指期货", "^IXIC": "纳斯达克",
    "^GSPC": "标普500", "^DJI": "道琼斯", "^HSI": "恒生指数", "A_DJI": "道琼斯",
    "A_SPX": "标普500", "A_IXIC": "纳斯达克", "A_NDX": "纳斯达克100", "NK0Y": "日经225期指",
    "C_NQJP": "纳斯达克日本", "D_NQKR": "纳斯达克韩国", "A_SOX": "费城半导体",
    "A_HXC": "金龙中国指数", "CNY0": "富时A50期指", "HSI": "恒生指数",
    "HZ5017": "恒生科技指数", "B_DAX": "德国DAX",
}
_US_RE = re.compile(r"^(?:US:([A-Za-z][A-Za-z0-9._-]{0,11})|([A-Za-z][A-Za-z0-9._-]{0,11})\.US)$", re.I)
_HK_RE = re.compile(r"^(?:HK:(\d{4,5})|(\d{4,5})\.HK)$", re.I)

def _resolve_global_index(code: Any, ctx: Any = None) -> Optional[Dict[str, Any]]:
    raw = str(code or "").strip()
    if not raw:
        return None
    fn = getattr(getattr(ctx, "quotes", None), "resolve_global_index", None)
    if callable(fn):
        with contextlib.suppress(Exception):
            hit = fn(raw)
            if isinstance(hit, dict) and hit.get("code"):
                return hit
    key = re.sub(r"%3[dD]", "=", re.sub(r"%5[eE]", "^", raw)).upper() if "%" in raw else raw.upper()
    if key in _GLOBAL_INDEX_FALLBACK:
        return {"code": key, "name": _GLOBAL_INDEX_FALLBACK[key]}
    if m := _US_RE.match(raw):
        tk = (m.group(1) or m.group(2) or "").upper()
        if tk:
            return {"code": f"{tk}.US", "name": tk, "kind": "美股"}
    if m := _HK_RE.match(raw):
        canon = f"{(m.group(1) or m.group(2) or '').zfill(5)}.HK"
        return {"code": canon, "name": canon, "kind": "港股"}
    return None

def _is_global_code(code: Any, ctx: Any = None) -> bool:
    return _resolve_global_index(code, ctx=ctx) is not None

def _opt(owner: Any, name: str, default: Any) -> Any:
    return getattr(owner, name, default) if owner is not None else default

def _sim_call(ctx: Any, names: Sequence[str], *args: Any) -> Tuple[bool, Any]:
    sim = getattr(ctx, "sim", None)
    for name in (names if sim is not None else ()):
        if callable(fn := getattr(sim, name, None)):
            try:
                return True, fn(*args)
            except TypeError:
                if args:
                    with contextlib.suppress(Exception):
                        return True, fn()
            except Exception:  # noqa: BLE001
                pass
    return False, None

def _sim_context(ctx: Any = None) -> Any:
    ok, cur = _sim_call(ctx, ("current", "get_sim_context"))
    return cur if ok and cur is not None else _core_get_sim_context()

def _is_sim_replay(ctx: Any = None) -> bool:
    ok, val = _sim_call(ctx, ("is_replay",))
    return bool(val) if ok else bool(_core_is_replay())

def _sim_scope(ctx: Any = None, granularity: str = "stream") -> str:
    if not _is_sim_replay(ctx):
        return ""
    ok, sc = _sim_call(ctx, ("cache_scope",), granularity)
    if ok and sc and str(sc) != "live":
        return str(sc)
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
    ok, dt = _sim_call(ctx, ("effective_now",))
    if ok and isinstance(dt, datetime):
        return dt
    c = _sim_context(ctx)
    d8 = str(getattr(c, "as_of_date", "") or "").replace("-", "")[:8]
    hms = str(getattr(c, "as_of_time", "") or "15:00:00")
    if len(hms) == 5:
        hms += ":00"
    if len(d8) == 8 and d8.isdigit():
        with contextlib.suppress(ValueError):
            return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
    return datetime.now()

def _sim_now_str(ctx: Any = None) -> str:
    return _sim_now(ctx).strftime("%Y-%m-%d %H:%M:%S") if _is_sim_replay(ctx) else now_str()

def _scoped_key(key: str, ctx: Any = None, granularity: str = "stream") -> str:
    scope = _sim_scope(ctx, granularity=granularity)
    return f"{scope}|{key}" if scope else key

def _to_ts_code(code: Any, ctx: Any = None) -> Optional[str]:
    s = str(code or "").strip()
    if not s:
        return None
    if len(s) == 9 and s[6] == "." and s[:6].isdigit() and s[7:].upper() in ("SH", "SZ", "BJ"):
        return s
    if len(s) == 6 and s.isdigit():
        if s.startswith("920") or s[0] in ("4", "8"):
            return s + ".BJ"
        if s[0] in ("6", "5", "9"):
            return s + ".SH"
        if s[0] in ("0", "2", "3") or s.startswith("15"):
            return s + ".SZ"
        return None
    g = _resolve_global_index(s, ctx=ctx)
    return str(g["code"]) if g is not None else None

def _cache_get(key: str, ttl: float = CACHE_TTL_S, ctx: Any = None) -> Tuple[bool, Any]:
    with _CACHE_LOCK:
        hit = _CACHE.get(_scoped_key(key, ctx=ctx))
    return (False, None) if hit is None else ((time.monotonic() - hit[0]) < ttl, hit[1])

def _cache_put(key: str, value: Any, ctx: Any = None) -> None:
    ck = _scoped_key(key, ctx=ctx)
    with _CACHE_LOCK:
        _CACHE[ck] = (time.monotonic(), value)
        if len(_CACHE) > 4096:
            _CACHE.clear()

def _cache_lookup(key: str, ttl: float, persist: bool, ctx: Any) -> Tuple[bool, Any]:
    ok, val = _cache_get(key, ttl, ctx=ctx)
    if ok:
        return True, val
    if persist and not _is_sim_replay(ctx):
        with _DISK_LOCK:
            hit = _DISK["items"].get(key, _MISS)
        if hit is not _MISS:
            _cache_put(key, hit, ctx=ctx)
            return True, hit
    return False, None

def _is_cached(key: str, ttl: float = DB_TTL_S, persist: bool = True, ctx: Any = None) -> bool:
    return _cache_lookup(key, ttl, persist, ctx)[0]

def _store_cached(key: str, value: Any, persist: bool = True, ctx: Any = None) -> None:
    _cache_put(key, value, ctx=ctx)
    if persist and not _is_sim_replay(ctx):
        with _DISK_LOCK:
            items = _DISK["items"]
            items[key] = value
            if len(items) > 8192:
                items.clear()
            _DISK["dirty"] = True

def _chunks(seq: List[str], size: int = 400) -> Iterable[List[str]]:
    for i in range(0, len(seq), size):
        yield seq[i:i + size]

def _cached(key: str, build: Callable[[], Any], ttl: float = CACHE_TTL_S,
            persist: bool = False, ctx: Any = None) -> Any:
    ok, val = _cache_lookup(key, ttl, persist, ctx)
    if ok:
        return val
    val = build()
    _store_cached(key, val, persist=persist, ctx=ctx)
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
    if not callable(getattr(ctx, "db_read", None)):
        yield None
        return
    try:
        conn = ctx.db_read(name)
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
        with _db(ctx, name) as conn:
            if conn is None:
                return {}
            try:
                rows = _rows(conn, "PRAGMA database_list")
                path = str(rows[0][2]) if rows and len(rows[0]) >= 3 else ""
                st = os.stat(path) if path else None
            except Exception:  # noqa: BLE001
                return {}
            if st is None:
                return {}
            out[name] = [int(st.st_mtime_ns), int(st.st_size)]
    return out

def _disk_ensure(ctx: Any, owner: Any = None) -> None:
    if _is_sim_replay(ctx):
        return
    cid = id(ctx)
    if _DISK["loaded"] and _DISK["owner"] == cid and time.monotonic() < float(_DISK["next_check"] or 0):
        return
    ver = _opt(owner, "_DISK_VERSION", _DISK_VERSION)
    with _DISK_LOCK:
        if _DISK["loaded"] and _DISK["owner"] == cid and time.monotonic() < float(_DISK["next_check"] or 0):
            return
        stamps = _db_stamps(ctx)
        _DISK["next_check"] = time.monotonic() + _DISK_RECHECK_S
        if not stamps:
            _DISK.update(owner=cid, loaded=True, stamps={}, items={}, dirty=False)
            return
        if _DISK["loaded"] and _DISK["owner"] == cid and _DISK["stamps"] == stamps:
            return
        doc: Any = None
        with contextlib.suppress(Exception):
            doc = ctx.json_read(_DISK_NAME)
        usable = (isinstance(doc, dict) and doc.get("version") == ver
                  and doc.get("stamps") == stamps and isinstance(doc.get("items"), dict))
        _DISK.update(owner=cid, loaded=True, stamps=stamps,
                     items=dict(doc["items"]) if usable else {}, dirty=not usable)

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
    with contextlib.suppress(Exception):
        ctx.logger.info("enrich cache flush: %d items", len(payload["items"]))

def _read_doc(ctx: Any, strict: bool) -> Dict[str, Any]:
    if not callable(getattr(ctx, "panel_json", None)):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    try:
        doc = ctx.panel_json(PANEL)
    except FileNotFoundError:
        return {}
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"watchlist 未在插件清单声明：{exc}")
    except Exception as exc:  # noqa: BLE001
        if strict:
            raise HTTPException(status_code=503, detail=f"watchlist 读取失败，拒绝写入（防覆盖）：{type(exc).__name__}: {exc}")
        return {}
    if not isinstance(doc, dict):
        if strict:
            raise HTTPException(status_code=503, detail="watchlist 顶层不是对象，拒绝写入")
        return {}
    return doc

def _read_doc_lenient(ctx: Any) -> Dict[str, Any]:
    return _read_doc(ctx, False)

def _read_doc_for_write(ctx: Any) -> Dict[str, Any]:
    return _read_doc(ctx, True)

def _write_doc(ctx: Any, payload: Dict[str, Any]) -> None:
    if not callable(getattr(ctx, "panel_write", None)):
        raise HTTPException(status_code=500, detail="ctx.panel_write 不可用")
    try:
        ctx.panel_write(PANEL, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"watchlist 未在 data.write 声明：{exc}")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"watchlist 写入失败：{exc}")
    _reset_cache(_scoped_key("payload:", ctx=ctx))

def _read_panel_opt(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    if callable(getattr(ctx, "panel_json", None)):
        with contextlib.suppress(Exception):
            data = ctx.panel_json(name)
            if isinstance(data, dict):
                return data
    return None

def _safe_int(val: Any, default: int) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default

def _legacy_holdings_group_ids(doc: Dict[str, Any]) -> set[str]:
    raw = doc.get("groups") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return set()
    return {
        gid for it in raw if isinstance(it, dict)
        and (gid := str(it.get("id") or "").strip()) and gid != WATCH_GROUP_HOLDINGS_ID
        and str(it.get("kind") or "stock") == "stock"
        and str(it.get("name") or "").strip() == WATCH_GROUP_HOLDINGS_NAME
    }

def _groups_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = doc.get("groups") if isinstance(doc, dict) else None
    legacy_ids = _legacy_holdings_group_ids(doc)
    out, seen = [], set()
    if isinstance(raw, list):
        for idx, it in enumerate(raw):
            if not isinstance(it, dict):
                continue
            gid, kind = str(it.get("id") or "").strip(), str(it.get("kind") or "stock")
            if not gid or kind not in ("stock", "sector") or gid in legacy_ids or gid in seen:
                continue
            grp = {**it, "id": gid, "name": str(it.get("name") or gid), "kind": kind, "order": _safe_int(it.get("order"), idx)}
            if gid == WATCH_GROUP_HOLDINGS_ID:
                grp.update(name=WATCH_GROUP_HOLDINGS_NAME, kind="stock")
            seen.add(gid)
            out.append(grp)
    for gid, name, kind, order in (
        (WATCH_GROUP_HOLDINGS_ID, WATCH_GROUP_HOLDINGS_NAME, "stock", -1),
        (WATCH_GROUP_DEFAULT["stock"], WATCH_GROUP_DEFAULT_NAME["stock"], "stock", 0),
        (WATCH_GROUP_DEFAULT["sector"], WATCH_GROUP_DEFAULT_NAME["sector"], "sector", 100),
    ):
        if gid not in seen:
            out.append({"id": gid, "name": name, "kind": kind, "order": order})
    out.sort(key=lambda g: (g.get("order", 0), g["id"]))
    return out

def _items_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return []
    legacy_ids = _legacy_holdings_group_ids(doc)
    gids = [g["id"] for g in _groups_of(doc)]
    out: List[Dict[str, Any]] = []
    for idx, it in enumerate(raw):
        if not isinstance(it, dict) or not (code := str(it.get("code") or it.get("ts_code") or "").strip()):
            continue
        kind = str(it.get("kind") or "stock")
        row = {
            **it, "kind": kind if kind in ("stock", "sector") else "stock",
            "code": code, "name": str(it.get("name") or ""),
            "added_at": str(it.get("added_at") or ""), "order": _safe_int(it.get("order"), idx),
        }
        gs = _wl_item_groups(row, valid_gids=gids, legacy_holdings_ids=legacy_ids)
        gid = str(it.get("group") or "").strip()
        if legacy_ids and gid in legacy_ids:
            gid = WATCH_GROUP_HOLDINGS_ID
        _wl_sync_item_groups(row, gs, primary=gid if gid in gs else gs[0])
        out.append(row)
    out.sort(key=lambda x: (x.get("order", 0), x.get("added_at", "")))
    return out

def _save(ctx: Any, doc: Dict[str, Any], items: List[Dict[str, Any]], groups: List[Dict[str, Any]]) -> Dict[str, Any]:
    valid_ids = [g["id"] for g in groups]
    ordered = sorted(items, key=lambda x: (x.get("order", 0), x.get("added_at", "")))
    for i, item in enumerate(ordered):
        item["order"] = i
        gs = _wl_item_groups(item, valid_gids=valid_ids)
        gid = str(item.get("group") or "").strip()
        _wl_sync_item_groups(item, gs, primary=gid if gid in gs else gs[0])
    meta_src = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    meta = {
        **meta_src, "schema_version": meta_src.get("schema_version") or "1.0.0",
        "document_type": meta_src.get("document_type") or "watchlist",
        "updated_at": _sim_now_str(ctx), "source": "server",
    }
    payload = {**doc, "meta": meta, "groups": groups, "items": ordered}
    _write_doc(ctx, payload)
    return payload

def _search_index(ctx: Any) -> Tuple[Dict[str, str], Dict[str, str]]:
    if callable(getattr(ctx, "json_read", None)):
        with contextlib.suppress(Exception):
            data = ctx.json_read("stock_names")
            if isinstance(data, dict):
                names, etfs = data.get("names"), data.get("etfs")
                return (names if isinstance(names, dict) else {}, etfs if isinstance(etfs, dict) else {})
    return {}, {}

def _resolve_name(ctx: Any, code: str, raw: Any,
                  tables: Optional[Tuple[Dict[str, str], Dict[str, str]]] = None) -> str:
    nm = str(raw or "").strip()
    g = _resolve_global_index(code, ctx=ctx)
    if nm and not _NAME_BAD.match(nm):
        if g and g.get("name") and nm.upper() == str(g.get("code") or code).strip().upper():
            return str(g["name"]).strip()
        return nm
    if g and g.get("name"):
        return str(g["name"]).strip()
    names, etfs = tables if tables is not None else _search_index(ctx)
    c6 = str(code or "").split(".")[0].strip().upper()
    return str(names.get(c6) or names.get(c6.lower()) or etfs.get(c6) or "").strip() or nm or c6

def _name_or_lookup(ctx: Any, code: str, name: Any) -> str:
    return _resolve_name(ctx, code, name)

def _body_dict(body: Any) -> Dict[str, Any]:
    return body if isinstance(body, dict) else {}
