# -*- coding: utf-8 -*-
"""实盘只读账本存储与自选持仓同步（完全隔离纸面账本）。"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from app.core import _file_io, paths, stock_extract
from app.core.contract import get_hook

_LEDGER_LOCK = threading.Lock()
_WATCHLIST_LOCK = threading.Lock()

HOLDINGS_GROUP_ID, HOLDINGS_GROUP_NAME = "stock_holdings", "持仓"
DEFAULT_STOCK_GROUP_ID, DEFAULT_STOCK_GROUP_NAME = "stock_default", "自选"
DEFAULT_SECTOR_GROUP_ID, DEFAULT_SECTOR_GROUP_NAME = "sector_default", "板块"


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _env_path(key: str, default: Path) -> Path:
    v = os.environ.get(key)
    return Path(v).expanduser().resolve() if v else default


def _ws_dir() -> Path:
    return _env_path("PANEL_V2_WS", paths.WS)


def _data_dir() -> Path:
    return _env_path("PANEL_V2_DATA_DIR", paths.DATA_DIR)


def _out_dir() -> Path:
    return _env_path("PANEL_V2_OUT_DIR", paths.OUT_DIR)


def _ledger_path() -> Path:
    return _out_dir() / "real_ledger" / "ledger.json"


def _watchlist_path() -> Path:
    return _data_dir() / "panel" / "watchlist.json"


def _watchlist_backup_dir() -> Path:
    return _out_dir() / "backups" / "watchlist"


def _contract_ref_path() -> Path:
    return paths.PANEL_V2_DIR / "examples" / "agent_skills" / "battle-panel" / "references" / "real-ledger-import.md"


def _build_agent_import_prompt(ledger_path: Path) -> str:
    sample_json = json.dumps({
        "schema_version": "1.0.0", "read_only_for_trading": True, "updated_at": _now_str(),
        "positions": [{"code": "603175.SH", "code6": "603175", "name": "超颖电子", "qty": 1000, "cost_price": 42.50}],
        "trades": [{
            "trade_id": "tr_demo_20261214_603175_buy", "date": "20261214", "time": "09:35",
            "code": "603175.SH", "code6": "603175", "name": "超颖电子", "side": "BUY",
            "price": 42.50, "qty": 1000, "amount": 42500.0,
        }],
    }, ensure_ascii=False, indent=2)
    return (
        "请帮我识别我发送的券商持仓/交割单截图（或表格文本），并直接写入 BattlePanel 实盘只读账本：\n"
        f"- 工作区目录：{_ws_dir()}\n- 数据目录：{_data_dir()}\n"
        f"- 目标账本路径（严格路径，UTF-8 无 BOM，原子合并写入）：{ledger_path}\n"
        f"- 唯一导入契约（references/real-ledger-import.md）：{_contract_ref_path()}\n"
        "- 硬约束：\n"
        "  1. 顶层必须保留 `\"read_only_for_trading\": true`，严禁触碰 `data/panel_v2/paper/` 纸面账本；\n"
        "  2. 股票代码统一规整为 6 位 + `.SH/.SZ/.BJ`，自动剔除国债逆回购（888880/204*/1318*）与银证转账/利息/红利税等非成交行；\n"
        "  3. `trades` 按确定性 `trade_id` 幂等去重追加（不覆盖历史记录），`date` 为 `YYYYMMDD`，`time` 为 `HH:MM`，`side` 为 `BUY` 或 `SELL`；\n"
        "  4. 若无法直接写本地文件，请严格输出下方 JSON 格式代码块，我粘贴回面板即可一键导入。\n\n"
        f"【标准 JSON 样例】\n```json\n{sample_json}\n```"
    )


def _empty_ledger_doc() -> dict[str, Any]:
    return {"schema_version": "1.0.0", "read_only_for_trading": True, "updated_at": "", "positions": [], "trades": []}


def _read_ledger_doc() -> dict[str, Any]:
    p = _ledger_path()
    if not p.is_file():
        return _empty_ledger_doc()
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return _empty_ledger_doc()
    if not isinstance(doc, dict):
        return _empty_ledger_doc()
    return {
        "schema_version": str(doc.get("schema_version") or "1.0.0"),
        "read_only_for_trading": True,
        "updated_at": str(doc.get("updated_at") or ""),
        "positions": [x for x in (doc.get("positions") or []) if isinstance(x, dict)],
        "trades": [x for x in (doc.get("trades") or []) if isinstance(x, dict)],
    }


def _write_ledger_doc(doc: dict[str, Any]) -> dict[str, Any]:
    p = _ledger_path()
    payload = {
        "schema_version": str(doc.get("schema_version") or "1.0.0"),
        "read_only_for_trading": True, "updated_at": _now_str(),
        "positions": list(doc.get("positions") or []), "trades": list(doc.get("trades") or []),
    }
    _file_io.atomic_write_json_file(p, payload, indent=2)
    return payload


def _trade_sort_key(tr: dict[str, Any]) -> tuple[str, str, str]:
    return (str(tr.get("date") or ""), str(tr.get("time") or ""), str(tr.get("trade_id") or ""))


def _code_key(code: Any) -> str:
    s = str(code or "").strip().upper()
    return s.split(".", 1)[0] if "." in s else s


def _format_ledger_response(doc: dict[str, Any]) -> dict[str, Any]:
    p = _ledger_path()
    positions, trades = list(doc.get("positions") or []), list(doc.get("trades") or [])
    return {
        "ok": True, "read_only_for_trading": True, "ledger_path": str(p),
        "updated_at": str(doc.get("updated_at") or ""), "positions": positions, "trades": trades,
        "counts": {"positions": len(positions), "trades": len(trades)},
        "agent_import_prompt": _build_agent_import_prompt(p),
    }


def get_ledger() -> dict[str, Any]:
    with _LEDGER_LOCK:
        doc = _read_ledger_doc()
    return _format_ledger_response(doc)


def get_code_snapshot(ts_code: str) -> dict[str, Any]:
    raw = str(ts_code or "").strip().upper()
    if not raw:
        return {"trades": [], "cost_price": None}
    norm_ts, c6 = stock_extract.normalize_ts_code(raw)
    want_c6 = c6 or _code_key(raw)
    with _LEDGER_LOCK:
        doc = _read_ledger_doc()

    def _matches(rec: dict[str, Any]) -> tuple[bool, str]:
        rc = str(rec.get("code") or "").strip().upper()
        rc6 = str(rec.get("code6") or "").strip() or _code_key(rc)
        return bool((want_c6 and rc6 == want_c6) or (norm_ts and rc == norm_ts) or (rc == raw)), rc6

    matched_trades = []
    for tr in doc["trades"]:
        ok, tc6 = _matches(tr)
        if ok:
            matched_trades.append({
                "date": str(tr.get("date") or ""), "time": str(tr.get("time") or ""),
                "side": str(tr.get("side") or "").upper(), "price": float(tr.get("price") or 0.0),
                "qty": int(tr.get("qty") or 0), "amount": float(tr.get("amount") or 0.0),
                "name": str(tr.get("name") or ""), "trade_id": str(tr.get("trade_id") or ""),
                "code": str(tr.get("code") or norm_ts), "code6": tc6,
            })
    matched_trades.sort(key=_trade_sort_key)

    cost_price: float | None = None
    for pos in doc["positions"]:
        if _matches(pos)[0]:
            if int(pos.get("qty") or 0) > 0 and pos.get("cost_price") is not None:
                try:
                    cp_f = float(pos["cost_price"])
                    if cp_f > 0:
                        cost_price = round(cp_f, 4)
                except (TypeError, ValueError):
                    pass
            break
    return {"trades": matched_trades, "cost_price": cost_price}


def _read_watchlist_doc() -> dict[str, Any]:
    wpath = _watchlist_path()
    if wpath.is_file():
        try:
            doc = json.loads(wpath.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                return doc
        except Exception:  # noqa: BLE001
            pass
    return {
        "meta": {"schema_version": "1.0.0", "document_type": "watchlist", "updated_at": _now_str(), "source": "real_ledger"},
        "groups": [], "items": [],
    }


def _ensure_locked_stock_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [dict(g) for g in groups if isinstance(g, dict)]
    by_id = {str(g.get("id") or ""): g for g in out}
    min_ord = min((int(g.get("order") or 0) for g in out if g.get("kind") == "stock"), default=1)
    for gid, gname, order, prepend in (
        (HOLDINGS_GROUP_ID, HOLDINGS_GROUP_NAME, min(0, min_ord - 1), True),
        (DEFAULT_STOCK_GROUP_ID, DEFAULT_STOCK_GROUP_NAME, 1, False),
    ):
        if gid not in by_id:
            g = {"id": gid, "name": gname, "kind": "stock", "order": order, "locked": True}
            out.insert(0, g) if prepend else out.append(g)
            by_id[gid] = g
        else:
            by_id[gid]["kind"] = "stock"
            by_id[gid]["locked"] = True
            if not by_id[gid].get("name"):
                by_id[gid]["name"] = gname
    return out


def _invalidate_watchlist_cache() -> None:
    try:
        if callable(inv := get_hook("watchlist.invalidate")):
            inv()
    except Exception:  # noqa: BLE001
        pass


def _save_watchlist_doc(doc: dict[str, Any], *, tag: str = "real_ledger") -> None:
    wpath = _watchlist_path()
    if wpath.is_file():
        _file_io.backup_file_to_dir(wpath, _watchlist_backup_dir(), tag=tag, stamp=dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    meta = dict(doc.get("meta") or {})
    meta.setdefault("schema_version", "1.0.0")
    meta.setdefault("document_type", "watchlist")
    meta["updated_at"] = _now_str()
    doc["meta"] = meta
    _file_io.atomic_write_json_file(wpath, doc, indent=2)
    _invalidate_watchlist_cache()


def _find_stock_item(items: list[dict[str, Any]], c6: str, code: str) -> dict[str, Any] | None:
    return next((
        x for x in items
        if str(x.get("kind") or "stock") == "stock" and (_code_key(x.get("code")) == c6 or str(x.get("code") or "").upper() == code)
    ), None)


def _sync_positions_to_holdings_group(positions: list[dict[str, Any]]) -> int:
    from app.shared.watchlist_groups import add_group_membership, item_groups, sync_item_groups

    active = [p for p in positions if isinstance(p, dict) and int(p.get("qty") or 0) > 0]
    if not active:
        return 0
    with _WATCHLIST_LOCK:
        doc = _read_watchlist_doc()
        groups = _ensure_locked_stock_groups(list(doc.get("groups") or []))
        gmap = {str(g.get("id") or ""): g for g in groups}
        valid_gids, items, now_s, synced = list(gmap.keys()), [dict(x) for x in (doc.get("items") or []) if isinstance(x, dict)], _now_str(), 0
        for pos in active:
            code, name = str(pos.get("code") or "").strip().upper(), str(pos.get("name") or "").strip()
            c6 = str(pos.get("code6") or _code_key(code))
            if not code or not c6:
                continue
            if (hit := _find_stock_item(items, c6, code)) is not None:
                hit["code"] = code
                if name:
                    hit["name"] = name
                nxt_gs, _, _ = add_group_membership(item_groups(hit, valid_gids=valid_gids), HOLDINGS_GROUP_ID, gmap, kind="stock")
                sync_item_groups(hit, nxt_gs, primary=HOLDINGS_GROUP_ID)
            else:
                items.append({
                    "kind": "stock", "code": code, "name": name or code, "added_at": now_s,
                    "order": min((int(x.get("order") or 0) for x in items), default=0) - 1,
                    "group": HOLDINGS_GROUP_ID, "groups": [HOLDINGS_GROUP_ID],
                })
            synced += 1
        doc["groups"], doc["items"] = groups, items
        _save_watchlist_doc(doc, tag="sync_holdings")
    return synced


def parse_input(text: str = "", mode: str = "auto", image_data_url: str = "") -> dict[str, Any]:
    from app.core import local_ocr, trade_clock
    from app.shared.watchlist_groups import has_holdings

    ocr_text, ocr_meta, img_url = "", {}, str(image_data_url or "").strip()
    if img_url:
        ocr_text, ocr_meta = local_ocr.extract_text_from_image_data_url(img_url)
    combined = "\n".join(p for p in (str(text or "").strip(), ocr_text.strip()) if p)
    parsed = stock_extract.parse_broker_records(combined, data_dir=_data_dir())
    is_stocks_only = str(mode or "").strip().lower() == "stocks"

    doc = _read_watchlist_doc()
    stock_groups = [g for g in _ensure_locked_stock_groups(list(doc.get("groups") or [])) if str(g.get("kind") or "stock") == "stock"]
    stock_groups.sort(key=lambda g: (0 if g.get("id") == HOLDINGS_GROUP_ID else (1 if g.get("id") == DEFAULT_STOCK_GROUP_ID else 2), int(g.get("order") or 0)))
    holding_gids = {str(g.get("id") or "") for g in stock_groups if str(g.get("id") or "") == HOLDINGS_GROUP_ID or str(g.get("name") or "").strip() == HOLDINGS_GROUP_NAME}
    holding_c6s = {
        ck for it in (doc.get("items") or [])
        if isinstance(it, dict) and str(it.get("kind") or "stock") == "stock" and has_holdings(it, holding_gids) and (ck := _code_key(it.get("code")))
    }
    stocks_out = [
        {"code": str(s.get("code") or ""), "code6": (c6 := str(s.get("code6") or _code_key(s.get("code")))), "name": str(s.get("name") or ""), "in_holdings": c6 in holding_c6s}
        for s in parsed["stocks"]
    ]
    return {
        "ok": True, "stocks": stocks_out,
        "positions": [] if is_stocks_only else parsed["positions"],
        "trades": [] if is_stocks_only else parsed["trades"],
        "groups": stock_groups, "today_mmdd": trade_clock.selection_mmdd(),
        "ocr_used": bool(img_url), "ocr_lines": int(ocr_meta.get("lines") or 0), "ocr_text": ocr_text[:2000],
    }


def _derive_positions_from_trades(trades: list[dict[str, Any]], existing_positions: dict[str, dict[str, Any]], explicit_c6s: set[str]) -> None:
    by_code: dict[str, list[dict[str, Any]]] = {}
    for tr in sorted(trades, key=_trade_sort_key):
        if c6 := str(tr.get("code6") or _code_key(tr.get("code"))):
            by_code.setdefault(c6, []).append(tr)

    now_s = _now_str()
    for c6, trs in by_code.items():
        if c6 in explicit_c6s or ((cur := existing_positions.get(c6)) is not None and not cur.get("derived")):
            continue
        rem_qty, rem_cost, last_code, last_name = 0, 0.0, "", ""
        for tr in trs:
            side, qty, price, amt = str(tr.get("side") or "").upper(), int(tr.get("qty") or 0), float(tr.get("price") or 0.0), float(tr.get("amount") or 0.0)
            if amt <= 0 and price > 0 and qty > 0:
                amt = price * qty
            last_code, last_name = str(tr.get("code") or last_code), str(tr.get("name") or last_name)
            if side == "BUY" and qty > 0:
                rem_cost, rem_qty = rem_cost + amt, rem_qty + qty
            elif side == "SELL" and qty > 0 and rem_qty > 0:
                sell_q = min(qty, rem_qty)
                rem_cost = max(0.0, rem_cost - (rem_cost / rem_qty) * sell_q)
                rem_qty -= sell_q
        if rem_qty > 0:
            existing_positions[c6] = {
                "code": last_code or f"{c6}.{stock_extract.infer_exchange(c6)}", "code6": c6, "name": last_name,
                "qty": int(rem_qty), "cost_price": round(rem_cost / rem_qty, 4) if rem_cost > 0 else None,
                "derived": True, "updated_at": now_s,
            }
        elif cur is not None and cur.get("derived"):
            existing_positions.pop(c6, None)


def import_ledger(body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("导入参数必须是 JSON 对象")
    d_dir = _data_dir()
    cat = stock_extract.load_stock_catalog(d_dir)
    replace_positions, sync_holdings = bool(body.get("replace_positions", False)), bool(body.get("sync_holdings", True))
    in_positions, in_trades = [], []
    if raw_text := str(body.get("text") or "").strip():
        parsed = stock_extract.parse_broker_records(raw_text, data_dir=d_dir)
        in_positions.extend(parsed["positions"])
        in_trades.extend(parsed["trades"])
    for p in body.get("positions") if isinstance(body.get("positions"), list) else ():
        if (np := stock_extract._normalize_position_dict(p, cat)) is not None:
            in_positions.append(np)
    for t in body.get("trades") if isinstance(body.get("trades"), list) else ():
        if (nt := stock_extract._normalize_trade_dict(t, cat)) is not None:
            in_trades.append(nt)

    now_s, added_trades, skipped_trades = _now_str(), 0, 0
    with _LEDGER_LOCK:
        doc = _read_ledger_doc()
        trades_by_id = {tid: t for t in doc["trades"] if (tid := str(t.get("trade_id") or "").strip())}
        for nt in in_trades:
            if nt["trade_id"] in trades_by_id:
                skipped_trades += 1
            else:
                trades_by_id[nt["trade_id"]] = nt
                added_trades += 1
        merged_trades = sorted(trades_by_id.values(), key=_trade_sort_key)

        pos_by_c6 = {} if replace_positions else {c6: dict(p) for p in doc["positions"] if (c6 := str(p.get("code6") or _code_key(p.get("code"))))}
        explicit_c6s: set[str] = set()
        for np in in_positions:
            c6 = np["code6"]
            explicit_c6s.add(c6)
            if int(np.get("qty") or 0) <= 0:
                pos_by_c6.pop(c6, None)
            else:
                entry = {k: v for k, v in np.items() if k != "derived"}
                entry["updated_at"] = now_s
                pos_by_c6[c6] = entry
        if in_trades:
            _derive_positions_from_trades(merged_trades, pos_by_c6, explicit_c6s)
        doc["positions"] = sorted(pos_by_c6.values(), key=lambda x: str(x.get("code6") or ""))
        doc["trades"] = merged_trades
        saved = _write_ledger_doc(doc)

    synced = _sync_positions_to_holdings_group(saved["positions"]) if sync_holdings else 0
    resp = _format_ledger_response(saved)
    resp.update({"added_trades": added_trades, "skipped_trades": skipped_trades, "synced_holdings": synced})
    return resp


def delete_entry(body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("删除参数必须是 JSON 对象")
    scope = str(body.get("scope") or "").strip().lower()
    if scope not in ("trade", "position", "all_trades", "all_positions", "all"):
        raise ValueError(f"不支持的删除 scope：{scope!r}")
    target_id = str(body.get("id") or body.get("trade_id") or "").strip()
    target_c6 = _code_key(body.get("code") or body.get("code6") or "")

    with _LEDGER_LOCK:
        doc = _read_ledger_doc()
        positions, trades = list(doc["positions"]), list(doc["trades"])
        if scope == "trade":
            if not target_id:
                raise ValueError("删除单条交割单必须提供 id")
            kept = [t for t in trades if str(t.get("trade_id") or "") != target_id]
            deleted, trades = len(trades) - len(kept), kept
        elif scope == "position":
            if not target_c6:
                raise ValueError("删除单条持仓必须提供 code")
            kept = [p for p in positions if _code_key(p.get("code6") or p.get("code")) != target_c6]
            deleted, positions = len(positions) - len(kept), kept
        elif scope == "all_trades":
            deleted, trades = len(trades), []
        elif scope == "all_positions":
            deleted, positions = len(positions), []
        else:
            deleted, trades, positions = len(trades) + len(positions), [], []
        doc["positions"], doc["trades"] = positions, trades
        saved = _write_ledger_doc(doc)
    resp = _format_ledger_response(saved)
    resp["deleted"] = deleted
    return resp


def batch_add_watchlist(body: dict[str, Any]) -> dict[str, Any]:
    from app.core import trade_clock
    from app.shared.watchlist_groups import add_group_membership, is_mmdd_group, item_groups, sync_item_groups

    if not isinstance(body, dict):
        raise ValueError("批量加自选参数必须是 JSON 对象")
    cat = stock_extract.load_stock_catalog(_data_dir())
    raw_items: list[dict[str, str]] = []
    seen_c6: set[str] = set()

    def _collect(code_val: Any, name_val: Any = None) -> None:
        if (stk := stock_extract.resolve_stock_item(code_val, name_val, catalog=cat)) and stk["code6"] not in seen_c6:
            seen_c6.add(stk["code6"])
            raw_items.append(stk)

    for it in body.get("items") if isinstance(body.get("items"), list) else ():
        if isinstance(it, str):
            _collect(it)
        elif isinstance(it, dict):
            _collect(it.get("code") or it.get("ts_code") or it.get("code6"), it.get("name"))
    for c in body.get("codes") if isinstance(body.get("codes"), list) else ():
        _collect(c)

    want_group, auto_mmdd = str(body.get("group") or "").strip(), bool(body.get("auto_mmdd", False))
    added = moved = skipped = 0
    with _WATCHLIST_LOCK:
        doc = _read_watchlist_doc()
        groups = _ensure_locked_stock_groups(list(doc.get("groups") or []))
        gmap = {str(g.get("id") or ""): g for g in groups}
        items = [dict(x) for x in (doc.get("items") or []) if isinstance(x, dict)]

        if auto_mmdd:
            now_dt = dt.datetime.now()
            mmdd = trade_clock.selection_mmdd(now_dt)
            hit_g = next((g for g in groups if is_mmdd_group(g) and str(g.get("name") or "") == mmdd), None)
            gid = str(hit_g["id"]) if hit_g is not None else f"sel_{mmdd}"
            if gid not in gmap:
                same_ord = [int(g.get("order") or 0) for g in groups if g.get("kind") == "stock"]
                gmap[gid] = {"id": gid, "name": mmdd, "kind": "stock", "order": (max(same_ord) + 1) if same_ord else 2}
                groups.append(gmap[gid])
                def _mmdd_key(g: dict[str, Any]) -> tuple[int, str]:
                    nm = str(g.get("name") or "")
                    mm = int(nm[:2]) if len(nm) >= 2 and nm[:2].isdigit() else now_dt.month
                    diff = mm - now_dt.month
                    return (now_dt.year - 1 if diff > 6 else (now_dt.year + 1 if diff < -6 else now_dt.year), nm)
                drop_gs = sorted([g for g in groups if is_mmdd_group(g)], key=_mmdd_key, reverse=True)[3:]
                if drop_gs:
                    drop_ids = {str(g.get("id")) for g in drop_gs}
                    groups = [g for g in groups if str(g.get("id")) not in drop_ids]
                    gmap = {str(g.get("id") or ""): g for g in groups}
                    kept_items = []
                    for it in items:
                        if rem := [x for x in item_groups(it) if x not in drop_ids]:
                            sync_item_groups(it, rem)
                            kept_items.append(it)
                    items = kept_items
            gname = str(gmap[gid].get("name") or mmdd)
        else:
            gid = want_group or DEFAULT_STOCK_GROUP_ID
            if gid not in gmap:
                raise ValueError(f"未知分组：{gid}")
            if str(gmap[gid].get("kind") or "stock") != "stock":
                raise ValueError(f"分组类型不匹配：{gid} 不是个股分组")
            gname = str(gmap[gid].get("name") or gid)

        valid_gids, now_s = list(gmap.keys()), _now_str()
        for stk in raw_items:
            code, c6, name = stk["code"], stk["code6"], stk["name"]
            if (hit := _find_stock_item(items, c6, code)) is not None:
                hit["code"] = code
                if name:
                    hit["name"] = name
                nxt_gs, changed, switched_custom = add_group_membership(item_groups(hit, valid_gids=valid_gids), gid, gmap, kind="stock")
                sync_item_groups(hit, nxt_gs, primary=gid if gid in nxt_gs else None)
                moved, added, skipped = (moved + 1, added, skipped) if switched_custom else ((moved, added + 1, skipped) if changed else (moved, added, skipped + 1))
            else:
                items.append({
                    "kind": "stock", "code": code, "name": name or code, "added_at": now_s,
                    "order": min((int(x.get("order") or 0) for x in items), default=0) - 1,
                    "group": gid, "groups": [gid],
                })
                added += 1
        doc["groups"], doc["items"] = groups, items
        _save_watchlist_doc(doc, tag="batch_add")
    return {"ok": True, "added": added, "moved": moved, "skipped": skipped, "group": gid, "group_name": gname}
