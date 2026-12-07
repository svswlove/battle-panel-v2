# -*- coding: utf-8 -*-
"""watchlist 兼容层存储、缓存与文档规整基础设施。"""
from __future__ import annotations

import contextlib
import os
import re
import threading
import time
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from fastapi import HTTPException

from app.shared.values import now_str

PANEL = "watchlist"
PANEL_QUOTES = "watchlist_quotes"

WATCH_GROUP_DEFAULT: Dict[str, str] = {"stock": "stock_default", "sector": "sector_default"}
WATCH_GROUP_DEFAULT_NAME: Dict[str, str] = {"stock": "自选", "sector": "板块"}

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


def _opt(owner: Any, name: str, default: Any) -> Any:
    return getattr(owner, name, default) if owner is not None else default


def _to_ts_code(code: Any) -> Optional[str]:
    """6 位码 → ts_code；已是 ts_code 原样返回；非法 → None（含 15x 深市 ETF、920x 北交所）。"""
    if not code:
        return None
    s = str(code).strip()
    if len(s) == 9 and s[6] == "." and s[:6].isdigit() and s[7:].upper() in ("SH", "SZ", "BJ"):
        return s
    if len(s) != 6 or not s.isdigit():
        return None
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


def _cache_get(key: str, ttl: float = CACHE_TTL_S) -> Tuple[bool, Any]:
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is None:
        return False, None
    return ((time.monotonic() - hit[0]) < ttl), hit[1]


def _cache_put(key: str, value: Any) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic(), value)
        if len(_CACHE) > 4096:
            _CACHE.clear()


def _disk_get(key: str) -> Any:
    with _DISK_LOCK:
        return _DISK["items"].get(key, _MISS)


def _is_cached(key: str, ttl: float = DB_TTL_S, persist: bool = True) -> bool:
    ok, _ = _cache_get(key, ttl)
    if ok:
        return True
    if persist:
        hit = _disk_get(key)
        if hit is not _MISS:
            _cache_put(key, hit)
            return True
    return False


def _store_cached(key: str, value: Any, persist: bool = True) -> None:
    _cache_put(key, value)
    if persist:
        _disk_put(key, value)


def _chunks(seq: List[str], size: int = 400) -> Iterable[List[str]]:
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def _cached(key: str, build: Callable[[], Any], ttl: float = CACHE_TTL_S,
            persist: bool = False) -> Any:
    ok, val = _cache_get(key, ttl)
    if ok:
        return val
    if persist:
        hit = _disk_get(key)
        if hit is not _MISS:
            _cache_put(key, hit)
            return hit
    val = build()
    _cache_put(key, val)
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
    _reset_cache("payload:")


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


def _groups_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = doc.get("groups") if isinstance(doc, dict) else None
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(raw, list):
        for idx, item in enumerate(raw):
            grp = _norm_group(item, idx)
            if grp is None or grp["id"] in seen:
                continue
            seen.add(grp["id"])
            out.append(grp)
    for kind, gid in WATCH_GROUP_DEFAULT.items():
        if gid not in seen:
            grp = {"id": gid, "name": WATCH_GROUP_DEFAULT_NAME[kind], "kind": kind,
                   "order": 0 if kind == "stock" else 100}
            out.append(grp)
            seen.add(gid)
    out.sort(key=lambda g: (g.get("order", 0), g["id"]))
    return out


def _norm_item(raw: Any, idx: int, valid_gids: Sequence[str]) -> Optional[Dict[str, Any]]:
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
    gid = str(raw.get("group") or "").strip()
    if gid not in valid_gids:
        gid = WATCH_GROUP_DEFAULT[kind]
    out = dict(raw)
    out["kind"] = kind
    out["code"] = code
    out["name"] = str(raw.get("name") or "")
    out["added_at"] = str(raw.get("added_at") or "")
    out["order"] = order
    out["group"] = gid
    return out


def _items_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return []
    gids = [g["id"] for g in _groups_of(doc)]
    out: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw):
        row = _norm_item(item, idx, gids)
        if row is not None:
            out.append(row)
    out.sort(key=lambda x: (x.get("order", 0), x.get("added_at", "")))
    return out


def _save(ctx: Any, doc: Dict[str, Any], items: List[Dict[str, Any]],
          groups: List[Dict[str, Any]]) -> Dict[str, Any]:
    valid = {g["id"]: g for g in groups}
    ordered = sorted(items, key=lambda x: (x.get("order", 0), x.get("added_at", "")))
    for i, item in enumerate(ordered):
        item["order"] = i
        gid = str(item.get("group") or "").strip()
        if gid not in valid:
            gid = WATCH_GROUP_DEFAULT.get(str(item.get("kind") or "stock"), "stock_default")
        item["group"] = gid

    meta_src = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    meta = dict(meta_src)
    meta["schema_version"] = meta.get("schema_version") or "1.0.0"
    meta["document_type"] = meta.get("document_type") or "watchlist"
    meta["updated_at"] = now_str()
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
    if nm and not _NAME_BAD.match(nm):
        return nm
    try:
        names, etfs = _search_index(ctx)
    except Exception:  # noqa: BLE001
        names, etfs = {}, {}
    c6 = str(code or "").split(".")[0].strip().upper()
    hit = names.get(c6) or names.get(c6.lower()) or etfs.get(c6) or ""
    return str(hit).strip() or nm or c6


def _body_dict(body: Any) -> Dict[str, Any]:
    return body if isinstance(body, dict) else {}
