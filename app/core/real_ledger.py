# -*- coding: utf-8 -*-
"""实盘只读账本存储与自选持仓同步（完全隔离纸面账本）。

存储位置：`<OUT_DIR>/real_ledger/ledger.json`（默认 `data/panel_v2/real_ledger/ledger.json`）。
硬边界：
- 顶层固定 `"read_only_for_trading": true`，仅作 K 线买卖点标注与持仓池同步，绝不驱动任何交易执行；
- 绝不触碰 `data/panel_v2/paper/` 纸面账本；
- 每次调用动态读取 `PANEL_V2_OUT_DIR` / `PANEL_V2_DATA_DIR` / `PANEL_V2_WS` 以支持测试完全隔离。
"""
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

HOLDINGS_GROUP_ID = "stock_holdings"
HOLDINGS_GROUP_NAME = "持仓"
DEFAULT_STOCK_GROUP_ID = "stock_default"
DEFAULT_STOCK_GROUP_NAME = "自选"
DEFAULT_SECTOR_GROUP_ID = "sector_default"
DEFAULT_SECTOR_GROUP_NAME = "板块"


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _ws_dir() -> Path:
    env_ws = os.environ.get("PANEL_V2_WS")
    return Path(env_ws).expanduser().resolve() if env_ws else paths.WS


def _data_dir() -> Path:
    env_d = os.environ.get("PANEL_V2_DATA_DIR")
    return Path(env_d).expanduser().resolve() if env_d else paths.DATA_DIR


def _out_dir() -> Path:
    env_o = os.environ.get("PANEL_V2_OUT_DIR")
    return Path(env_o).expanduser().resolve() if env_o else paths.OUT_DIR


def _ledger_path() -> Path:
    return _out_dir() / "real_ledger" / "ledger.json"


def _watchlist_path() -> Path:
    return _data_dir() / "panel" / "watchlist.json"


def _watchlist_backup_dir() -> Path:
    return _out_dir() / "backups" / "watchlist"


def _contract_ref_path() -> Path:
    return (
        paths.PANEL_V2_DIR
        / "examples"
        / "agent_skills"
        / "battle-panel"
        / "references"
        / "real-ledger-import.md"
    )


def _build_agent_import_prompt(ledger_path: Path) -> str:
    ref_path = _contract_ref_path()
    ws_dir = _ws_dir()
    data_dir = _data_dir()
    sample_json = json.dumps(
        {
            "schema_version": "1.0.0",
            "read_only_for_trading": True,
            "updated_at": _now_str(),
            "positions": [
                {
                    "code": "603175.SH",
                    "code6": "603175",
                    "name": "超颖电子",
                    "qty": 1000,
                    "cost_price": 42.50,
                }
            ],
            "trades": [
                {
                    "trade_id": "tr_demo_20261214_603175_buy",
                    "date": "20261214",
                    "time": "09:35",
                    "code": "603175.SH",
                    "code6": "603175",
                    "name": "超颖电子",
                    "side": "BUY",
                    "price": 42.50,
                    "qty": 1000,
                    "amount": 42500.0,
                }
            ],
        },
        ensure_ascii=False,
        indent=2,
    )
    return (
        "请帮我识别我发送的券商持仓/交割单截图（或表格文本），并直接写入 BattlePanel 实盘只读账本：\n"
        f"- 工作区目录：{ws_dir}\n"
        f"- 数据目录：{data_dir}\n"
        f"- 目标账本路径（严格路径，UTF-8 无 BOM，原子合并写入）：{ledger_path}\n"
        f"- 唯一导入契约（references/real-ledger-import.md）：{ref_path}\n"
        "- 硬约束：\n"
        "  1. 顶层必须保留 `\"read_only_for_trading\": true`，严禁触碰 `data/panel_v2/paper/` 纸面账本；\n"
        "  2. 股票代码统一规整为 6 位 + `.SH/.SZ/.BJ`，自动剔除国债逆回购（888880/204*/1318*）与银证转账/利息/红利税等非成交行；\n"
        "  3. `trades` 按确定性 `trade_id` 幂等去重追加（不覆盖历史记录），`date` 为 `YYYYMMDD`，`time` 为 `HH:MM`，`side` 为 `BUY` 或 `SELL`；\n"
        "  4. 若无法直接写本地文件，请严格输出下方 JSON 格式代码块，我粘贴回面板即可一键导入。\n\n"
        "【标准 JSON 样例】\n"
        f"```json\n{sample_json}\n```"
    )


def _empty_ledger_doc() -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "read_only_for_trading": True,
        "updated_at": "",
        "positions": [],
        "trades": [],
    }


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
    positions = [x for x in (doc.get("positions") or []) if isinstance(x, dict)]
    trades = [x for x in (doc.get("trades") or []) if isinstance(x, dict)]
    return {
        "schema_version": str(doc.get("schema_version") or "1.0.0"),
        "read_only_for_trading": True,
        "updated_at": str(doc.get("updated_at") or ""),
        "positions": positions,
        "trades": trades,
    }


def _write_ledger_doc(doc: dict[str, Any]) -> dict[str, Any]:
    p = _ledger_path()
    payload = {
        "schema_version": str(doc.get("schema_version") or "1.0.0"),
        "read_only_for_trading": True,
        "updated_at": _now_str(),
        "positions": list(doc.get("positions") or []),
        "trades": list(doc.get("trades") or []),
    }
    _file_io.atomic_write_json_file(p, payload, indent=2)
    return payload


def _trade_sort_key(tr: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(tr.get("date") or ""),
        str(tr.get("time") or ""),
        str(tr.get("trade_id") or ""),
    )


def _format_ledger_response(doc: dict[str, Any]) -> dict[str, Any]:
    p = _ledger_path()
    positions = list(doc.get("positions") or [])
    trades = list(doc.get("trades") or [])
    return {
        "ok": True,
        "read_only_for_trading": True,
        "ledger_path": str(p),
        "updated_at": str(doc.get("updated_at") or ""),
        "positions": positions,
        "trades": trades,
        "counts": {
            "positions": len(positions),
            "trades": len(trades),
        },
        "agent_import_prompt": _build_agent_import_prompt(p),
    }


def get_ledger() -> dict[str, Any]:
    """读取当前实盘只读账本并返回完整结构与外部 AI 一键导入提示词。"""
    with _LEDGER_LOCK:
        doc = _read_ledger_doc()
    return _format_ledger_response(doc)


def get_code_snapshot(ts_code: str) -> dict[str, Any]:
    """按 `code6` 或 `ts_code` 查询单股交割记录与持仓成本价（供 K 线买卖点叠加）。"""
    raw = str(ts_code or "").strip().upper()
    if not raw:
        return {"trades": [], "cost_price": None}
    norm_ts, c6 = stock_extract.normalize_ts_code(raw)
    want_c6 = c6 or (raw.split(".", 1)[0] if "." in raw else raw)

    with _LEDGER_LOCK:
        doc = _read_ledger_doc()

    matched_trades: list[dict[str, Any]] = []
    for tr in doc["trades"]:
        tc = str(tr.get("code") or "").strip().upper()
        tc6 = str(tr.get("code6") or "").strip() or (tc.split(".", 1)[0] if "." in tc else tc)
        if (want_c6 and tc6 == want_c6) or (norm_ts and tc == norm_ts) or (tc == raw):
            matched_trades.append({
                "date": str(tr.get("date") or ""),
                "time": str(tr.get("time") or ""),
                "side": str(tr.get("side") or "").upper(),
                "price": float(tr.get("price") or 0.0),
                "qty": int(tr.get("qty") or 0),
                "amount": float(tr.get("amount") or 0.0),
                "name": str(tr.get("name") or ""),
                "trade_id": str(tr.get("trade_id") or ""),
                "code": str(tr.get("code") or norm_ts),
                "code6": tc6,
            })
    matched_trades.sort(key=_trade_sort_key)

    cost_price: float | None = None
    for pos in doc["positions"]:
        pc = str(pos.get("code") or "").strip().upper()
        pc6 = str(pos.get("code6") or "").strip() or (pc.split(".", 1)[0] if "." in pc else pc)
        if (want_c6 and pc6 == want_c6) or (norm_ts and pc == norm_ts) or (pc == raw):
            qty = int(pos.get("qty") or 0)
            cp = pos.get("cost_price")
            if qty > 0 and cp is not None:
                try:
                    cp_f = float(cp)
                    if cp_f > 0:
                        cost_price = round(cp_f, 4)
                except (TypeError, ValueError):
                    pass
            break

    return {"trades": matched_trades, "cost_price": cost_price}


# ---------------------------------------------------------------- 自选池读写与持仓同步辅助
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
        "meta": {
            "schema_version": "1.0.0",
            "document_type": "watchlist",
            "updated_at": _now_str(),
            "source": "real_ledger",
        },
        "groups": [],
        "items": [],
    }


def _ensure_locked_stock_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """确保个股锁定分组 `stock_holdings`（「持仓」）与 `stock_default`（「自选」）存在。"""
    out = [dict(g) for g in groups if isinstance(g, dict)]
    by_id = {str(g.get("id") or ""): g for g in out}

    if HOLDINGS_GROUP_ID not in by_id:
        min_ord = min((int(g.get("order") or 0) for g in out if g.get("kind") == "stock"), default=1)
        g_hold = {
            "id": HOLDINGS_GROUP_ID,
            "name": HOLDINGS_GROUP_NAME,
            "kind": "stock",
            "order": min(0, min_ord - 1),
            "locked": True,
        }
        out.insert(0, g_hold)
        by_id[HOLDINGS_GROUP_ID] = g_hold
    else:
        by_id[HOLDINGS_GROUP_ID]["kind"] = "stock"
        by_id[HOLDINGS_GROUP_ID]["locked"] = True
        if not by_id[HOLDINGS_GROUP_ID].get("name"):
            by_id[HOLDINGS_GROUP_ID]["name"] = HOLDINGS_GROUP_NAME

    if DEFAULT_STOCK_GROUP_ID not in by_id:
        g_def = {
            "id": DEFAULT_STOCK_GROUP_ID,
            "name": DEFAULT_STOCK_GROUP_NAME,
            "kind": "stock",
            "order": 1,
            "locked": True,
        }
        out.append(g_def)
        by_id[DEFAULT_STOCK_GROUP_ID] = g_def
    else:
        by_id[DEFAULT_STOCK_GROUP_ID]["kind"] = "stock"
        by_id[DEFAULT_STOCK_GROUP_ID]["locked"] = True
        if not by_id[DEFAULT_STOCK_GROUP_ID].get("name"):
            by_id[DEFAULT_STOCK_GROUP_ID]["name"] = DEFAULT_STOCK_GROUP_NAME

    return out


def _invalidate_watchlist_cache() -> None:
    try:
        inv = get_hook("watchlist.invalidate")
        if callable(inv):
            inv()
    except Exception:  # noqa: BLE001
        pass


def _save_watchlist_doc(doc: dict[str, Any], *, tag: str = "real_ledger") -> None:
    wpath = _watchlist_path()
    if wpath.is_file():
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        _file_io.backup_file_to_dir(wpath, _watchlist_backup_dir(), tag=tag, stamp=stamp)
    meta = dict(doc.get("meta") or {})
    meta.setdefault("schema_version", "1.0.0")
    meta.setdefault("document_type", "watchlist")
    meta["updated_at"] = _now_str()
    doc["meta"] = meta
    _file_io.atomic_write_json_file(wpath, doc, indent=2)
    _invalidate_watchlist_cache()


def _code_key(code: Any) -> str:
    s = str(code or "").strip().upper()
    return s.split(".", 1)[0] if "." in s else s


def _sync_positions_to_holdings_group(positions: list[dict[str, Any]]) -> int:
    """将 `qty > 0` 的实盘持仓原子同步到 `watchlist.json` 的 `stock_holdings` 分组（不覆盖自建组与选股组）。"""
    from app.shared.watchlist_groups import (
        add_group_membership,
        item_groups,
        sync_item_groups,
    )

    active = [p for p in positions if isinstance(p, dict) and int(p.get("qty") or 0) > 0]
    if not active:
        return 0
    with _WATCHLIST_LOCK:
        doc = _read_watchlist_doc()
        groups = _ensure_locked_stock_groups(list(doc.get("groups") or []))
        gmap = {str(g.get("id") or ""): g for g in groups}
        valid_gids = list(gmap.keys())
        items = [dict(x) for x in (doc.get("items") or []) if isinstance(x, dict)]
        now_s = _now_str()
        synced = 0
        for pos in active:
            code = str(pos.get("code") or "").strip().upper()
            c6 = str(pos.get("code6") or _code_key(code))
            name = str(pos.get("name") or "").strip()
            if not code or not c6:
                continue
            hit = next(
                (
                    x
                    for x in items
                    if str(x.get("kind") or "stock") == "stock"
                    and (_code_key(x.get("code")) == c6 or str(x.get("code") or "").upper() == code)
                ),
                None,
            )
            if hit is not None:
                hit["code"] = code
                if name:
                    hit["name"] = name
                cur_gs = item_groups(hit, valid_gids=valid_gids)
                nxt_gs, _, _ = add_group_membership(cur_gs, HOLDINGS_GROUP_ID, gmap, kind="stock")
                sync_item_groups(hit, nxt_gs, primary=HOLDINGS_GROUP_ID)
            else:
                nxt_ord = min((int(x.get("order") or 0) for x in items), default=0) - 1
                items.append({
                    "kind": "stock",
                    "code": code,
                    "name": name or code,
                    "added_at": now_s,
                    "order": nxt_ord,
                    "group": HOLDINGS_GROUP_ID,
                    "groups": [HOLDINGS_GROUP_ID],
                })
            synced += 1
        doc["groups"] = groups
        doc["items"] = items
        _save_watchlist_doc(doc, tag="sync_holdings")
    return synced


def parse_input(text: str = "", mode: str = "auto", image_data_url: str = "") -> dict[str, Any]:
    """解析任意文本/表格/JSON（可选本地离线 OCR 截图），并返回自选分组、当前交易日选股 MMDD 与持仓状态。"""
    from app.core import local_ocr, trade_clock
    from app.shared.watchlist_groups import has_holdings

    d_dir = _data_dir()
    raw_text = str(text or "")
    ocr_text = ""
    ocr_meta: dict[str, Any] = {}
    img_url = str(image_data_url or "").strip()
    if img_url:
        ocr_text, ocr_meta = local_ocr.extract_text_from_image_data_url(img_url)
    combined = "\n".join(part for part in (raw_text.strip(), ocr_text.strip()) if part)

    parsed = stock_extract.parse_broker_records(combined, data_dir=d_dir)
    if str(mode or "").strip().lower() == "stocks":
        positions: list[dict[str, Any]] = []
        trades: list[dict[str, Any]] = []
    else:
        positions = parsed["positions"]
        trades = parsed["trades"]

    doc = _read_watchlist_doc()
    all_groups = _ensure_locked_stock_groups(list(doc.get("groups") or []))
    stock_groups = [g for g in all_groups if str(g.get("kind") or "stock") == "stock"]
    stock_groups.sort(key=lambda g: (0 if g.get("id") == HOLDINGS_GROUP_ID else (1 if g.get("id") == DEFAULT_STOCK_GROUP_ID else 2), int(g.get("order") or 0)))

    holding_gids = {
        str(g.get("id") or "")
        for g in stock_groups
        if str(g.get("id") or "") == HOLDINGS_GROUP_ID or str(g.get("name") or "").strip() == HOLDINGS_GROUP_NAME
    }
    holding_c6s: set[str] = set()
    for it in doc.get("items") or []:
        if not isinstance(it, dict):
            continue
        if str(it.get("kind") or "stock") != "stock":
            continue
        if has_holdings(it, holding_gids):
            ck = _code_key(it.get("code"))
            if ck:
                holding_c6s.add(ck)

    stocks_out: list[dict[str, Any]] = []
    for stk in parsed["stocks"]:
        c6 = str(stk.get("code6") or _code_key(stk.get("code")))
        stocks_out.append({
            "code": str(stk.get("code") or ""),
            "code6": c6,
            "name": str(stk.get("name") or ""),
            "in_holdings": c6 in holding_c6s,
        })

    return {
        "ok": True,
        "stocks": stocks_out,
        "positions": positions,
        "trades": trades,
        "groups": stock_groups,
        "today_mmdd": trade_clock.selection_mmdd(),
        "ocr_used": bool(img_url),
        "ocr_lines": int(ocr_meta.get("lines") or 0),
        "ocr_text": ocr_text[:2000],
    }


def _derive_positions_from_trades(
    trades: list[dict[str, Any]],
    existing_positions: dict[str, dict[str, Any]],
    explicit_c6s: set[str],
) -> None:
    """对尚无显式持仓记录的标的，按时间顺序计算净剩余股数 >0 与加权买入均价推导持仓。"""
    by_code: dict[str, list[dict[str, Any]]] = {}
    for tr in sorted(trades, key=_trade_sort_key):
        c6 = str(tr.get("code6") or _code_key(tr.get("code")))
        if not c6:
            continue
        by_code.setdefault(c6, []).append(tr)

    now_s = _now_str()
    for c6, trs in by_code.items():
        if c6 in explicit_c6s:
            continue
        cur = existing_positions.get(c6)
        # 已有显式（非推导）持仓则不覆盖
        if cur is not None and not cur.get("derived"):
            continue
        rem_qty = 0
        rem_cost = 0.0
        last_code = ""
        last_name = ""
        for tr in trs:
            side = str(tr.get("side") or "").upper()
            qty = int(tr.get("qty") or 0)
            price = float(tr.get("price") or 0.0)
            amt = float(tr.get("amount") or 0.0)
            if amt <= 0 and price > 0 and qty > 0:
                amt = price * qty
            last_code = str(tr.get("code") or last_code)
            last_name = str(tr.get("name") or last_name)
            if side == "BUY" and qty > 0:
                rem_cost += amt
                rem_qty += qty
            elif side == "SELL" and qty > 0:
                if rem_qty > 0:
                    avg = rem_cost / rem_qty
                    sell_q = min(qty, rem_qty)
                    rem_qty -= sell_q
                    rem_cost = max(0.0, rem_cost - avg * sell_q)
        if rem_qty > 0:
            avg_cost = round(rem_cost / rem_qty, 4) if rem_cost > 0 else None
            existing_positions[c6] = {
                "code": last_code or f"{c6}.{stock_extract.infer_exchange(c6)}",
                "code6": c6,
                "name": last_name,
                "qty": int(rem_qty),
                "cost_price": avg_cost,
                "derived": True,
                "updated_at": now_s,
            }
        elif cur is not None and cur.get("derived"):
            existing_positions.pop(c6, None)


def import_ledger(body: dict[str, Any]) -> dict[str, Any]:
    """导入实盘持仓与交割单（幂等去重 + 缺失持仓推导 + 可选同步自选持仓组）。"""
    if not isinstance(body, dict):
        raise ValueError("导入参数必须是 JSON 对象")

    d_dir = _data_dir()
    cat = stock_extract.load_stock_catalog(d_dir)

    replace_positions = bool(body.get("replace_positions", False))
    sync_holdings = bool(body.get("sync_holdings", True))
    raw_text = str(body.get("text") or "").strip()

    in_positions: list[dict[str, Any]] = []
    in_trades: list[dict[str, Any]] = []

    if raw_text:
        parsed = stock_extract.parse_broker_records(raw_text, data_dir=d_dir)
        in_positions.extend(parsed["positions"])
        in_trades.extend(parsed["trades"])

    if isinstance(body.get("positions"), list):
        for p in body["positions"]:
            np = stock_extract._normalize_position_dict(p, cat)
            if np is not None:
                in_positions.append(np)

    if isinstance(body.get("trades"), list):
        for t in body["trades"]:
            nt = stock_extract._normalize_trade_dict(t, cat)
            if nt is not None:
                in_trades.append(nt)

    now_s = _now_str()
    added_trades = 0
    skipped_trades = 0

    with _LEDGER_LOCK:
        doc = _read_ledger_doc()

        # 1) 合并交割单（按确定性 trade_id 幂等去重）
        trades_by_id: dict[str, dict[str, Any]] = {}
        for old_t in doc["trades"]:
            tid = str(old_t.get("trade_id") or "").strip()
            if tid:
                trades_by_id[tid] = old_t

        for nt in in_trades:
            tid = nt["trade_id"]
            if tid in trades_by_id:
                skipped_trades += 1
            else:
                trades_by_id[tid] = nt
                added_trades += 1

        merged_trades = sorted(trades_by_id.values(), key=_trade_sort_key)

        # 2) 合并持仓
        pos_by_c6: dict[str, dict[str, Any]] = {}
        if not replace_positions:
            for old_p in doc["positions"]:
                c6 = str(old_p.get("code6") or _code_key(old_p.get("code")))
                if c6:
                    pos_by_c6[c6] = dict(old_p)

        explicit_c6s: set[str] = set()
        for np in in_positions:
            c6 = np["code6"]
            explicit_c6s.add(c6)
            if int(np.get("qty") or 0) <= 0:
                pos_by_c6.pop(c6, None)
            else:
                entry = dict(np)
                entry.pop("derived", None)
                entry["updated_at"] = now_s
                pos_by_c6[c6] = entry

        # 3) 若仅导入 trades 且某股无显式持仓记录，则按净剩余股数 >0 推导持仓
        if in_trades:
            _derive_positions_from_trades(merged_trades, pos_by_c6, explicit_c6s)

        merged_positions = sorted(pos_by_c6.values(), key=lambda x: str(x.get("code6") or ""))
        doc["positions"] = merged_positions
        doc["trades"] = merged_trades
        saved = _write_ledger_doc(doc)

    synced_holdings = 0
    if sync_holdings:
        synced_holdings = _sync_positions_to_holdings_group(saved["positions"])

    resp = _format_ledger_response(saved)
    resp.update({
        "added_trades": added_trades,
        "skipped_trades": skipped_trades,
        "synced_holdings": synced_holdings,
    })
    return resp


def delete_entry(body: dict[str, Any]) -> dict[str, Any]:
    """按 `scope` 删除单条/全部交割单或持仓记录，并原子更新 `ledger.json`。"""
    if not isinstance(body, dict):
        raise ValueError("删除参数必须是 JSON 对象")
    scope = str(body.get("scope") or "").strip().lower()
    if scope not in ("trade", "position", "all_trades", "all_positions", "all"):
        raise ValueError(f"不支持的删除 scope：{scope!r}")

    target_id = str(body.get("id") or body.get("trade_id") or "").strip()
    target_code = str(body.get("code") or body.get("code6") or "").strip().upper()
    target_c6 = _code_key(target_code)

    deleted = 0
    with _LEDGER_LOCK:
        doc = _read_ledger_doc()
        positions = list(doc["positions"])
        trades = list(doc["trades"])

        if scope == "trade":
            if not target_id:
                raise ValueError("删除单条交割单必须提供 id")
            kept = [t for t in trades if str(t.get("trade_id") or "") != target_id]
            deleted = len(trades) - len(kept)
            trades = kept
        elif scope == "position":
            if not target_c6:
                raise ValueError("删除单条持仓必须提供 code")
            kept = [
                p
                for p in positions
                if _code_key(p.get("code6") or p.get("code")) != target_c6
            ]
            deleted = len(positions) - len(kept)
            positions = kept
        elif scope == "all_trades":
            deleted = len(trades)
            trades = []
        elif scope == "all_positions":
            deleted = len(positions)
            positions = []
        elif scope == "all":
            deleted = len(trades) + len(positions)
            trades = []
            positions = []

        doc["positions"] = positions
        doc["trades"] = trades
        saved = _write_ledger_doc(doc)

    resp = _format_ledger_response(saved)
    resp["deleted"] = deleted
    return resp


def batch_add_watchlist(body: dict[str, Any]) -> dict[str, Any]:
    """批量将股票加入 `watchlist.json` 指定分组（支持 `auto_mmdd` 09:00 交易日选股口径与三类非互斥）。"""
    from app.core import trade_clock
    from app.shared.watchlist_groups import (
        add_group_membership,
        is_mmdd_group,
        item_groups,
        sync_item_groups,
    )

    if not isinstance(body, dict):
        raise ValueError("批量加自选参数必须是 JSON 对象")

    d_dir = _data_dir()
    cat = stock_extract.load_stock_catalog(d_dir)

    raw_items: list[dict[str, str]] = []
    seen_c6: set[str] = set()

    def _collect(code_val: Any, name_val: Any = None) -> None:
        stk = stock_extract.resolve_stock_item(code_val, name_val, catalog=cat)
        if not stk or stk["code6"] in seen_c6:
            return
        seen_c6.add(stk["code6"])
        raw_items.append(stk)

    if isinstance(body.get("items"), list):
        for it in body["items"]:
            if isinstance(it, str):
                _collect(it, None)
            elif isinstance(it, dict):
                _collect(it.get("code") or it.get("ts_code") or it.get("code6"), it.get("name"))
    if isinstance(body.get("codes"), list):
        for c in body["codes"]:
            _collect(c, None)

    want_group = str(body.get("group") or "").strip()
    auto_mmdd = bool(body.get("auto_mmdd", False))

    added = 0
    moved = 0
    skipped = 0
    with _WATCHLIST_LOCK:
        doc = _read_watchlist_doc()
        groups = _ensure_locked_stock_groups(list(doc.get("groups") or []))
        gmap = {str(g.get("id") or ""): g for g in groups}
        items = [dict(x) for x in (doc.get("items") or []) if isinstance(x, dict)]

        if auto_mmdd:
            now_dt = dt.datetime.now()
            mmdd = trade_clock.selection_mmdd(now_dt)
            hit_g = next((g for g in groups if is_mmdd_group(g) and str(g.get("name") or "") == mmdd), None)
            if hit_g is not None:
                gid = str(hit_g["id"])
            else:
                gid = f"sel_{mmdd}"
                if gid not in gmap:
                    same_ord = [int(g.get("order") or 0) for g in groups if g.get("kind") == "stock"]
                    new_g = {
                        "id": gid,
                        "name": mmdd,
                        "kind": "stock",
                        "order": (max(same_ord) + 1) if same_ord else 2,
                    }
                    groups.append(new_g)
                    gmap[gid] = new_g
                    # 仅保留最近 3 个日期组；剪枝时只剥离过期日期组归属，绝不误删持仓/自选标的
                    def _mmdd_key(g: dict[str, Any]) -> tuple[int, str]:
                        nm = str(g.get("name") or "")
                        mm = int(nm[:2]) if len(nm) >= 2 and nm[:2].isdigit() else now_dt.month
                        diff = mm - now_dt.month
                        yr = now_dt.year - 1 if diff > 6 else (now_dt.year + 1 if diff < -6 else now_dt.year)
                        return (yr, nm)

                    mmdd_gs = sorted([g for g in groups if is_mmdd_group(g)], key=_mmdd_key, reverse=True)
                    drop_gs = mmdd_gs[3:]
                    if drop_gs:
                        drop_ids = {str(g.get("id")) for g in drop_gs}
                        groups = [g for g in groups if str(g.get("id")) not in drop_ids]
                        gmap = {str(g.get("id") or ""): g for g in groups}
                        kept_items: list[dict[str, Any]] = []
                        for it in items:
                            rem = [x for x in item_groups(it) if x not in drop_ids]
                            if rem:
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

        valid_gids = list(gmap.keys())
        now_s = _now_str()
        for stk in raw_items:
            code = stk["code"]
            c6 = stk["code6"]
            name = stk["name"]
            hit = next(
                (
                    x
                    for x in items
                    if str(x.get("kind") or "stock") == "stock"
                    and (_code_key(x.get("code")) == c6 or str(x.get("code") or "").upper() == code)
                ),
                None,
            )
            if hit is not None:
                hit["code"] = code
                if name:
                    hit["name"] = name
                cur_gs = item_groups(hit, valid_gids=valid_gids)
                nxt_gs, changed, switched_custom = add_group_membership(cur_gs, gid, gmap, kind="stock")
                sync_item_groups(hit, nxt_gs, primary=gid if gid in nxt_gs else None)
                if switched_custom:
                    moved += 1
                elif changed:
                    added += 1
                else:
                    skipped += 1
            else:
                nxt_ord = min((int(x.get("order") or 0) for x in items), default=0) - 1
                items.append({
                    "kind": "stock",
                    "code": code,
                    "name": name or code,
                    "added_at": now_s,
                    "order": nxt_ord,
                    "group": gid,
                    "groups": [gid],
                })
                added += 1

        doc["groups"] = groups
        doc["items"] = items
        _save_watchlist_doc(doc, tag="batch_add")

    return {
        "ok": True,
        "added": added,
        "moved": moved,
        "skipped": skipped,
        "group": gid,
        "group_name": gname,
    }
