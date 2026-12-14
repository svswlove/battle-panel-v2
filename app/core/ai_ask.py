# -*- coding: utf-8 -*-
"""核心极简 AI 随手问引擎：单源只读上下文装配 + SSE 流式转发 + 内置提示词。

职责：
1. 只读汇总 panel-v2 既有单源产物与插件只读 Hook（绝不重算指标、绝不写 `data/panel/`）；
2. 提供 `/api/ai/ask/{prompts,prompt,stream}` 三个极简端点，支撑全站右键问股/板块/快讯与 K 线 AI 诊断；
3. 为 `app/core/ai_mcp.py` 复用同一套单源取数函数（零重复代码）。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, AsyncIterator

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.core import ai_service, paths, real_ledger, sim_clock, stock_extract
from app.core.contract import get_hook

_STREAM_SEM = asyncio.Semaphore(4)
_MAX_STOCK_CTX_CHARS = 4000
_MAX_NEWS_TEXT_CHARS = 2000
_MAX_HISTORY_MSGS = 6
_MAX_HISTORY_CHARS = 2500
_MAX_CLIENT_CTX_CHARS = 3000

GLOBAL_SAFETY_PREAMBLE = (
    "你是严谨务实的 A 股买方投研助手，严格基于下方作战面板提供的实时只读事实快照回答。\n"
    "【不可违背铁律】\n"
    "1. 严禁编造任何未给出的价格、涨跌幅、成交额、财务数据或新闻；缺失项一律写 `—`。\n"
    "2. 结论直接、精炼、面向实战决策，不输出冗长免责套话或英文内部枚举名。\n"
    "3. 仅给出条件观察位与风险提示，绝不替用户下买卖指令；文末仅附一句：以上基于面板快照分析，不构成投资建议。"
)

BUILTIN_PROMPTS: list[dict[str, Any]] = [
    {
        "id": "stock_quick",
        "scope": "stock",
        "title": "⚡ 一眼体检",
        "default": True,
        "requires_holding": False,
        "max_tokens": 900,
        "instruction": (
            "用不超过 180 字、严格 4 行给出盘中速览：\n"
            "1) **定性**：主线核心 / 跟随 / 排雷警戒；\n"
            "2) **位置量价**：相对近期高低位与均线位置；\n"
            "3) **核心矛盾**：当前最关键的支撑或压制；\n"
            "4) **观察禁区**：值得关注的确认条件与防守红线。"
        ),
    },
    {
        "id": "stock_deep",
        "scope": "stock",
        "title": "📊 深度诊断",
        "default": False,
        "requires_holding": False,
        "max_tokens": 2048,
        "instruction": (
            "按 4 个小节给出清晰紧凑的深度诊断：\n"
            "1) **趋势与关键位**（结合近期日线区间与均线）；\n"
            "2) **板块与主线卡位**（结合所属行业/AMV 主线等级）；\n"
            "3) **基本面与排雷**（结合 F10、v6 评分、DNA 毒性、暗中派发与近 7 日快讯）；\n"
            "4) **攻防条件剧本**（观察确认点与止损底线）。"
        ),
    },
    {
        "id": "stock_risk",
        "scope": "stock",
        "title": "🚨 排雷与异动归因",
        "default": False,
        "requires_holding": False,
        "max_tokens": 1200,
        "instruction": (
            "重点做排雷与异动归因：检查是否存在 DNA 高危/恶庄前科、5m 暗中派发、高位放量滞涨或借消息诱多风险，"
            "结合近 7 日快讯判断催化真伪，最后给出明确的风险等级（低/中/高）与规避条件。"
        ),
    },
    {
        "id": "stock_holding",
        "scope": "stock",
        "title": "🛡 持仓处置剧本",
        "default": False,
        "requires_holding": True,
        "max_tokens": 1400,
        "instruction": (
            "结合用户当前持仓成本/仓位、大盘 AMV 体制与仓位上限，以及个股趋势和排雷信息，"
            "只给出「持有条件 / 减仓触发位 / 防守止损底线」三段条件剧本，严禁直接劝买卖或下单。"
        ),
    },
    {
        "id": "sector_quick",
        "scope": "sector",
        "title": "🧭 板块主线与虚正体检",
        "default": True,
        "requires_holding": False,
        "max_tokens": 1200,
        "instruction": (
            "评估该板块当前主线成色（S/A/B/C/D）、资金流向与持续性，特别排查是否存在「下跌日 d1>0 虚正换手陷阱」，"
            "并指出板块内值得重点观察的龙头/中军特征与退潮信号。"
        ),
    },
    {
        "id": "news_impact",
        "scope": "news",
        "title": "⚡ 快讯影响分析",
        "default": True,
        "requires_holding": False,
        "max_tokens": 1400,
        "instruction": (
            "按 4 点快速拆解这条快讯：\n"
            "1) **性质与持续性**：一次性脉冲 / 短线波段 / 中期催化，并说明理由；\n"
            "2) **与我相关**：优先点评命中的用户持仓或自选标的（若未命中则一句话带过）；\n"
            "3) **受益与受损方向**：列明相关产业链环节及快照中核验过的个股；\n"
            "4) **盘面认账观测点**：接下来 30 分钟或次日竞价看什么确认资金真认账。"
        ),
    },
    {
        "id": "news_chain",
        "scope": "news",
        "title": "🔗 受益链与预期差",
        "default": False,
        "requires_holding": False,
        "max_tokens": 1500,
        "instruction": (
            "拆解这条快讯的上中下游受益/受损链条，分析市场已定价部分与潜在预期差（是新催化首日、还是既有逻辑兑现/证伪），"
            "给出后续需要跟踪的关键验证指标。"
        ),
    },
]

_PROMPT_BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in BUILTIN_PROMPTS}


# ---------------------------------------------------------------- 路径与只读工具
def _data_dir() -> Path:
    env_d = os.environ.get("PANEL_V2_DATA_DIR")
    return Path(env_d).expanduser().resolve() if env_d else paths.DATA_DIR


def _out_dir() -> Path:
    env_o = os.environ.get("PANEL_V2_OUT_DIR")
    return Path(env_o).expanduser().resolve() if env_o else paths.OUT_DIR


def _panel_dir() -> Path:
    return _data_dir() / "panel"


def _news_db_path() -> Path:
    return _data_dir() / "news" / "news.db"


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return None


def _ro_sqlite(path: Path) -> sqlite3.Connection | None:
    if not path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=4)
        conn.execute("PRAGMA query_only=ON")
        return conn
    except sqlite3.Error:
        try:
            conn = sqlite3.connect(str(path), timeout=4)
            conn.execute("PRAGMA query_only=ON")
            return conn
        except sqlite3.Error:
            return None


def is_blind_replay() -> bool:
    ctx = sim_clock.get_sim_context()
    return bool(ctx is not None and ctx.mode == "replay" and ctx.blind)


def _code6(raw: Any) -> str:
    m = re.search(r"(\d{6})", str(raw or ""))
    return m.group(1) if m else ""


def _read_watchlist() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    wl = _read_json(_panel_dir() / "watchlist.json")
    if not isinstance(wl, dict):
        return [], []
    groups = [g for g in (wl.get("groups") or []) if isinstance(g, dict)]
    items = [it for it in (wl.get("items") or []) if isinstance(it, dict)]
    return groups, items


def get_holding_code6s() -> list[str]:
    """合并自选「持仓」分组与只读真实账本中的有效持仓 6 位代码。"""
    out: set[str] = set()
    groups, items = _read_watchlist()
    hold_gids = {"stock_holdings"} | {
        str(g.get("id") or "")
        for g in groups
        if str(g.get("kind") or "stock") == "stock"
        and (str(g.get("id") or "") == "stock_holdings" or str(g.get("name") or "").strip() == "持仓")
    }
    from app.shared.watchlist_groups import item_groups as _wl_item_groups

    for it in items:
        if str(it.get("kind") or "stock") == "stock" and bool(set(_wl_item_groups(it)) & hold_gids):
            c6 = _code6(it.get("code"))
            if c6 and not stock_extract.is_repo_code(c6):
                out.add(c6)
    try:
        ledger = real_ledger.get_ledger()
        for pos in (ledger.get("positions") or []) if isinstance(ledger, dict) else []:
            if isinstance(pos, dict) and float(pos.get("qty") or 0) > 0:
                c6 = _code6(pos.get("code6") or pos.get("code"))
                if c6 and not stock_extract.is_repo_code(c6):
                    out.add(c6)
    except Exception:  # noqa: BLE001
        pass
    return sorted(out)


def _watchlist_map() -> dict[str, dict[str, str]]:
    from app.shared.watchlist_groups import item_groups as _wl_item_groups

    groups, items = _read_watchlist()
    gname = {str(g.get("id") or ""): str(g.get("name") or g.get("id") or "") for g in groups}
    res: dict[str, dict[str, str]] = {}
    for it in items:
        if str(it.get("kind") or "stock") != "stock":
            continue
        c6 = _code6(it.get("code"))
        if c6 and c6 not in res:
            gids = _wl_item_groups(it)
            is_hold = any(g == "stock_holdings" or gname.get(g, "").strip() == "持仓" for g in gids)
            names_joined = " / ".join(dict.fromkeys(gname.get(g, g) for g in gids if g))
            res[c6] = {
                "code": str(it.get("code") or c6),
                "name": str(it.get("name") or ""),
                "group": names_joined or "默认",
                "is_holding": "1" if is_hold else "",
            }
    return res


def _load_score_by_c6() -> dict[str, dict[str, Any]]:
    doc = _read_json(_out_dir() / "score" / "latest.json")
    if not isinstance(doc, dict):
        return {}
    rows = doc.get("rows")
    out: dict[str, dict[str, Any]] = {}
    if isinstance(rows, dict):
        for k, v in rows.items():
            if isinstance(v, dict):
                c6 = _code6(k)
                if c6:
                    out[c6] = v
    elif isinstance(rows, list):
        for v in rows:
            if isinstance(v, dict):
                c6 = _code6(v.get("code") or v.get("code6"))
                if c6:
                    out[c6] = v
    return out


# ---------------------------------------------------------------- 单源上下文装配器
def build_market_context() -> dict[str, Any]:
    """大盘全景只读快照（AMV 体制 / 仓位上限 / 主线 v3 / 恐慌指标）。"""
    pdir = _panel_dir()
    amv = _read_json(pdir / "amv_regime_latest.json") or {}
    cap = _read_json(pdir / "position_cap_latest.json") or {}
    v3 = _read_json(pdir / "amv_mainline_v3_latest.json") or {}
    panic = _read_json(pdir / "panic_breadth.json") or {}

    top_sectors: list[dict[str, Any]] = []
    if isinstance(v3, dict) and isinstance(v3.get("by_code"), dict):
        for code, info in v3["by_code"].items():
            if not isinstance(info, dict):
                continue
            grade = str(info.get("grade") or "")
            if grade in ("S", "A", "B"):
                top_sectors.append({
                    "code": str(code),
                    "name": str(info.get("name") or code),
                    "grade": grade,
                    "pct": info.get("pct"),
                    "d1": info.get("d1"),
                })
        order = {"S": 0, "A": 1, "B": 2}
        top_sectors.sort(key=lambda x: (order.get(x["grade"], 9), -(float(x.get("pct") or 0))))

    return {
        "ok": True,
        "trade_date": str(amv.get("date") or amv.get("trade_date") or cap.get("date") or ""),
        "amv_regime": {
            "state": amv.get("state") or amv.get("regime"),
            "amv": amv.get("amv"),
            "ma10": amv.get("ma10"),
            "pct": amv.get("pct"),
        } if isinstance(amv, dict) else {},
        "position_cap": {
            "cap_pct": cap.get("cap_pct") if isinstance(cap, dict) else None,
            "cap": cap.get("cap") if isinstance(cap, dict) else None,
            "reason": cap.get("reason") if isinstance(cap, dict) else None,
        },
        "mainline_top": top_sectors[:10],
        "panic_summary": {
            "date": panic.get("date"),
            "up": panic.get("up"),
            "down": panic.get("down"),
        } if isinstance(panic, dict) and panic else {},
    }


def _recent_news_for_code(c6: str, limit: int = 5) -> list[dict[str, Any]]:
    conn = _ro_sqlite(_news_db_path())
    if conn is None:
        return []
    try:
        rows = conn.execute(
            "SELECT r.uid, r.time_text, r.trade_date, r.title, t.usability "
            "FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid "
            "WHERE r.stock_codes LIKE ? ORDER BY r.source_ts DESC LIMIT ?",
            (f"%{c6}%", limit),
        ).fetchall()
        return [
            {
                "uid": r[0],
                "time": r[1] or r[2] or "",
                "title": str(r[3] or "")[:100],
                "usability": r[4] or "",
            }
            for r in rows
        ]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _summarize_bars(bars: list[dict[str, Any]]) -> dict[str, Any]:
    if not bars:
        return {}
    valid = [b for b in bars if isinstance(b, dict) and b.get("c") is not None]
    if not valid:
        return {}
    closes = [float(b["c"]) for b in valid]
    highs = [float(b.get("h") or b["c"]) for b in valid]
    lows = [float(b.get("l") or b["c"]) for b in valid]
    last = valid[-1]
    prev_c = closes[-2] if len(closes) >= 2 else None
    pct = round((closes[-1] / prev_c - 1) * 100, 2) if prev_c and prev_c > 0 else last.get("pct")
    ma5 = round(sum(closes[-5:]) / min(len(closes), 5), 3)
    ma20 = round(sum(closes[-20:]) / min(len(closes), 20), 3)
    chg5 = round((closes[-1] / closes[-6] - 1) * 100, 2) if len(closes) >= 6 and closes[-6] > 0 else None
    return {
        "last_date": last.get("t") or last.get("date") or "",
        "close": round(closes[-1], 3),
        "pct": pct,
        "chg_5d_pct": chg5,
        "ma5": ma5,
        "ma20": ma20,
        "high_20d": round(max(highs), 3),
        "low_20d": round(min(lows), 3),
        "bars_count": len(valid),
    }


def build_stock_context(code: str, name: str = "") -> dict[str, Any]:
    """个股全维只读事实快照（严格控制体积 ≤4K chars）。"""
    resolved = stock_extract.resolve_stock_item(code, name, require_in_catalog=False)
    ts_code = str((resolved or {}).get("code") or code or "").strip().upper()
    c6 = str((resolved or {}).get("code6") or _code6(ts_code))
    stk_name = str((resolved or {}).get("name") or name or ts_code)
    degraded: list[str] = []

    pdir = _panel_dir()
    amv = _read_json(pdir / "amv_regime_latest.json") or {}
    cap = _read_json(pdir / "position_cap_latest.json") or {}
    v3 = _read_json(pdir / "amv_mainline_v3_latest.json") or {}
    risk_doc = _read_json(pdir / "risk_badges_latest.json") or {}
    score_map = _load_score_by_c6()
    wl_map = _watchlist_map()

    # 1) K线与 DNA（复用 kline.ai_snapshot 钩子）
    kline_summary: dict[str, Any] = {}
    dna_summary: dict[str, Any] = {}
    snap_fn = get_hook("kline.ai_snapshot")
    if callable(snap_fn) and ts_code:
        try:
            snap = snap_fn(ts_code) or {}
            kline_summary = _summarize_bars(snap.get("bars") or [])
            dna_raw = snap.get("dna")
            if isinstance(dna_raw, dict):
                dna_summary = {
                    k: dna_raw.get(k)
                    for k in ("r3_tox", "grade", "level", "label", "summary", "flags")
                    if dna_raw.get(k) is not None
                }
        except Exception:  # noqa: BLE001
            degraded.append("kline.ai_snapshot")
    else:
        degraded.append("kline.ai_snapshot")

    # 2) F10 简报（复用 kline.f10_brief 钩子）
    f10_summary: dict[str, Any] = {}
    f10_fn = get_hook("kline.f10_brief")
    if callable(f10_fn) and ts_code:
        try:
            f10_raw = f10_fn(ts_code)
            if isinstance(f10_raw, dict):
                for k in ("pe_ttm", "pb", "float_mv", "total_mv", "industry", "concepts", "brief", "name"):
                    if f10_raw.get(k) not in (None, "", []):
                        f10_summary[k] = f10_raw.get(k)
        except Exception:  # noqa: BLE001
            degraded.append("kline.f10_brief")

    # 3) 评分、排雷与主线归属
    sc = score_map.get(c6) or {}
    rb = ((risk_doc.get("by_code") or {}).get(c6) or {}) if isinstance(risk_doc, dict) else {}
    v3_stk = ((v3.get("stock_summary") or {}).get(c6) or {}) if isinstance(v3, dict) else {}
    sec_name = str(v3_stk.get("role_sector_name") or f10_summary.get("industry") or "")
    v3_grade = ""
    if isinstance(v3, dict) and isinstance(v3.get("by_code"), dict) and sec_name:
        for info in v3["by_code"].values():
            if isinstance(info, dict) and str(info.get("name") or "") == sec_name:
                v3_grade = str(info.get("grade") or "")
                break

    # 4) 个人持仓/自选
    wl_info = wl_map.get(c6)
    ledger_info: dict[str, Any] = {}
    ledger_fn = get_hook("real_ledger.for_code")
    if callable(ledger_fn) and ts_code:
        try:
            ledger_info = ledger_fn(ts_code) or {}
        except Exception:  # noqa: BLE001
            ledger_info = {}
    pos = ledger_info.get("position") if isinstance(ledger_info, dict) else None
    is_holding = bool(pos and float(pos.get("qty") or 0) > 0) or bool(wl_info and wl_info.get("is_holding"))

    # 5) 近 5 条关联快讯
    news_list = _recent_news_for_code(c6, limit=5) if c6 else []

    facts = {
        "code": ts_code,
        "code6": c6,
        "name": stk_name,
        "kline": kline_summary,
        "f10": f10_summary,
        "score_risk": {
            "score": sc.get("score") or sc.get("total"),
            "grade": sc.get("grade"),
            "dna_r3_tox": sc.get("dna_r3_tox") if sc.get("dna_r3_tox") is not None else dna_summary.get("r3_tox"),
            "stealth_dist": bool(rb.get("stealth_dist")) if rb else None,
            "dna": dna_summary,
        },
        "sector_mainline": {"sector": sec_name, "v3_grade": v3_grade},
        "market": {
            "date": amv.get("date") or amv.get("trade_date") or "",
            "amv_state": amv.get("state") or amv.get("regime"),
            "position_cap": cap.get("cap_pct") or cap.get("cap"),
        },
        "user_position": {
            "is_holding": is_holding,
            "watchlist_group": wl_info.get("group") if wl_info else None,
            "qty": pos.get("qty") if isinstance(pos, dict) else None,
            "cost_price": pos.get("cost_price") if isinstance(pos, dict) else None,
        },
        "recent_news": news_list,
    }
    summary = json.dumps(facts, ensure_ascii=False)[:_MAX_STOCK_CTX_CHARS]
    entities = [{"code": ts_code, "code6": c6, "name": stk_name}] if c6 else []
    return {
        "ok": True,
        "scope": "stock",
        "target_label": f"{stk_name} · {ts_code}" if stk_name != ts_code else ts_code,
        "facts": facts,
        "summary_text": summary,
        "entities": entities,
        "degraded_sources": degraded,
    }


def build_sector_context(code: str, name: str = "") -> dict[str, Any]:
    """板块只读快照。"""
    pdir = _panel_dir()
    amv = _read_json(pdir / "amv_regime_latest.json") or {}
    v3 = _read_json(pdir / "amv_mainline_v3_latest.json") or {}
    sec_info: dict[str, Any] = {}
    if isinstance(v3, dict) and isinstance(v3.get("by_code"), dict):
        sec_info = v3["by_code"].get(code) or {}
        if not sec_info and name:
            for k, v in v3["by_code"].items():
                if isinstance(v, dict) and str(v.get("name") or "") == name:
                    sec_info = dict(v, code=k)
                    break
    sec_name = str(sec_info.get("name") or name or code)
    facts = {
        "code": code,
        "name": sec_name,
        "mainline_v3": sec_info,
        "market_amv": {
            "date": amv.get("date") or amv.get("trade_date") or "",
            "state": amv.get("state") or amv.get("regime"),
            "pct": amv.get("pct"),
        },
    }
    summary = json.dumps(facts, ensure_ascii=False)[:_MAX_STOCK_CTX_CHARS]
    return {
        "ok": True,
        "scope": "sector",
        "target_label": f"{sec_name} · {code}" if sec_name != code else code,
        "facts": facts,
        "summary_text": summary,
        "entities": [],
        "degraded_sources": [],
    }


def build_news_context(uid: str = "", fallback_title: str = "", fallback_text: str = "") -> dict[str, Any]:
    """快讯只读上下文：优先直读 `news.db`，无 `uid` 时安全降级前端摘录并穿透持仓/自选。"""
    clean_uid = str(uid or "").strip()
    item: dict[str, Any] = {}
    degraded: list[str] = []

    if clean_uid:
        conn = _ro_sqlite(_news_db_path())
        if conn is not None:
            try:
                row = conn.execute(
                    "SELECT r.uid, r.source, r.time_text, r.trade_date, r.title, r.content, "
                    "r.stock_codes, r.stock_names, t.usability, t.usability_reason "
                    "FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid WHERE r.uid = ? LIMIT 1",
                    (clean_uid,),
                ).fetchone()
                if row:
                    item = {
                        "uid": row[0],
                        "source": row[1] or "",
                        "time": row[2] or row[3] or "",
                        "title": str(row[4] or ""),
                        "content": str(row[5] or "")[:_MAX_NEWS_TEXT_CHARS],
                        "stock_codes": str(row[6] or ""),
                        "stock_names": str(row[7] or ""),
                        "usability": row[8] or "",
                        "usability_reason": row[9] or "",
                        "source_authority": "news.db",
                    }
            except sqlite3.Error:
                degraded.append("news.db")
            finally:
                conn.close()
        else:
            degraded.append("news.db")

    if not item:
        item = {
            "uid": clean_uid,
            "title": str(fallback_title or "").strip()[:300],
            "content": str(fallback_text or "").strip()[:_MAX_NEWS_TEXT_CHARS],
            "source_authority": "前端页面摘录",
        }

    # 提取关联标的并经名录校验
    cat = stock_extract.load_stock_catalog()
    entities: list[dict[str, str]] = []
    seen_c6: set[str] = set()

    def _add_ent(raw_c: Any, raw_n: Any = None) -> None:
        stk = stock_extract.resolve_stock_item(raw_c, raw_n, catalog=cat, require_in_catalog=bool(cat.get("code_to_name")))
        if not stk:
            return
        c6 = stk["code6"]
        if c6 in seen_c6 or stock_extract.is_repo_code(c6):
            return
        seen_c6.add(c6)
        entities.append({"code": stk["code"], "code6": c6, "name": stk["name"]})

    raw_codes = [x for x in re.split(r"[\s,;]+", str(item.get("stock_codes") or "")) if x]
    raw_names = [x for x in re.split(r"[\s,;]+", str(item.get("stock_names") or "")) if x]
    for i, rc in enumerate(raw_codes):
        _add_ent(rc, raw_names[i] if i < len(raw_names) else None)
    for stk in stock_extract.extract_stocks_from_text(f"{item.get('title', '')}\n{item.get('content', '')}"):
        _add_ent(stk["code"], stk["name"])

    holdings = set(get_holding_code6s())
    wl_map = _watchlist_map()
    hit_holdings = [e for e in entities if e["code6"] in holdings]
    hit_watchlist = [e for e in entities if e["code6"] in wl_map and e["code6"] not in holdings]

    facts = {
        "news": item,
        "linked_stocks": entities[:12],
        "hit_holdings": hit_holdings,
        "hit_watchlist": hit_watchlist,
        "market": build_market_context().get("amv_regime") or {},
    }
    title_lbl = str(item.get("title") or item.get("content") or "快讯分析")[:32]
    return {
        "ok": True,
        "scope": "news",
        "target_label": title_lbl,
        "facts": facts,
        "summary_text": json.dumps(facts, ensure_ascii=False)[:_MAX_STOCK_CTX_CHARS],
        "entities": entities[:12],
        "degraded_sources": degraded,
    }


def build_compare_context(codes: list[str]) -> dict[str, Any]:
    """多股对称对比事实包（限 2–8 只，供 MCP `compare_stocks` 使用）。"""
    clean = [str(c or "").strip() for c in (codes or []) if str(c or "").strip()][:8]
    rows: list[dict[str, Any]] = []
    for c in clean:
        ctx = build_stock_context(c)
        f = ctx["facts"]
        rows.append({
            "code": f["code"],
            "name": f["name"],
            "kline": f["kline"],
            "sector_mainline": f["sector_mainline"],
            "score_risk": {
                "score": f["score_risk"].get("score"),
                "grade": f["score_risk"].get("grade"),
                "dna_r3_tox": f["score_risk"].get("dna_r3_tox"),
                "stealth_dist": f["score_risk"].get("stealth_dist"),
            },
            "f10": {k: f["f10"].get(k) for k in ("pe_ttm", "pb", "float_mv", "industry") if f["f10"].get(k) is not None},
            "is_holding": f["user_position"].get("is_holding"),
        })
    return {
        "ok": True,
        "count": len(rows),
        "market": build_market_context(),
        "stocks": rows,
    }


# ---------------------------------------------------------------- 消息组装与流式转发
def _pick_prompt(scope: str, prompt_id: str) -> dict[str, Any]:
    if prompt_id and prompt_id in _PROMPT_BY_ID:
        return _PROMPT_BY_ID[prompt_id]
    for p in BUILTIN_PROMPTS:
        if p["scope"] == scope and p.get("default"):
            return p
    return BUILTIN_PROMPTS[0]


def build_ask_bundle(body: dict[str, Any]) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """根据请求体组装 OpenAI messages 与前端元数据。"""
    scope = str(body.get("scope") or "stock").strip().lower()
    if scope not in ("stock", "sector", "news"):
        scope = "stock"
    prompt_spec = _pick_prompt(scope, str(body.get("prompt_id") or "").strip())

    if scope == "news":
        ctx = build_news_context(
            uid=str(body.get("uid") or body.get("news_uid") or ""),
            fallback_title=str(body.get("fallback_title") or body.get("name") or ""),
            fallback_text=str(body.get("fallback_text") or ""),
        )
    elif scope == "sector":
        ctx = build_sector_context(str(body.get("code") or ""), str(body.get("name") or ""))
    else:
        ctx = build_stock_context(str(body.get("code") or ""), str(body.get("name") or ""))

    client_ctx = body.get("client_ctx")
    extra_ctx_str = ""
    if client_ctx is not None:
        raw_cc = json.dumps(client_ctx, ensure_ascii=False)
        if len(raw_cc) > _MAX_CLIENT_CTX_CHARS:
            raise ValueError(f"client_ctx 超过 {_MAX_CLIENT_CTX_CHARS} 字符上限")
        extra_ctx_str = f"\n\n【前端补充视图上下文】\n{raw_cc}"

    sys_prompt = f"{GLOBAL_SAFETY_PREAMBLE}\n\n【本次分析任务：{prompt_spec['title']}】\n{prompt_spec['instruction']}"
    first_user = f"【作战面板实时事实快照】\n{ctx['summary_text']}{extra_ctx_str}"

    user_query = str(body.get("user_query") or "").strip()
    history_raw = body.get("history")
    messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]

    if isinstance(history_raw, list) and history_raw:
        messages.append({"role": "user", "content": first_user})
        trimmed: list[dict[str, str]] = []
        used = 0
        for item in history_raw[-_MAX_HISTORY_MSGS:]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip()
            content = str(item.get("content") or "").strip()
            if role not in ("user", "assistant") or not content:
                continue
            remain = _MAX_HISTORY_CHARS - used
            if remain <= 0:
                break
            chunk = content[:remain]
            trimmed.append({"role": role, "content": chunk})
            used += len(chunk)
        messages.extend(trimmed)
        if user_query:
            messages.append({"role": "user", "content": user_query[:1000]})
    else:
        q_tail = f"\n\n【用户补充提问】\n{user_query[:1000]}" if user_query else "\n\n请直接按任务要求输出分析。"
        messages.append({"role": "user", "content": first_user + q_tail})

    copy_prompt = f"{sys_prompt}\n\n---\n\n{first_user}" + (f"\n\n补充问题：{user_query}" if user_query else "")
    meta = {
        "scope": scope,
        "prompt_id": prompt_spec["id"],
        "prompt_title": prompt_spec["title"],
        "max_tokens": int(prompt_spec.get("max_tokens") or 1600),
        "target_label": ctx["target_label"],
        "entities": ctx["entities"],
        "degraded_sources": ctx["degraded_sources"],
        "context_chars": len(ctx["summary_text"]),
        "copy_prompt": copy_prompt,
    }
    return messages, meta


async def stream_chat_completion(
    messages: list[dict[str, Any]],
    *,
    request: Request | None = None,
    temperature: float = 0.3,
    max_tokens: int = 1600,
    timeout_s: float = 90.0,
    reasoning_effort: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """异步 SSE 流式转发到已配置的 OpenAI 兼容模型，支持思考强度参数、自动兜底与断连即停。"""
    rt = ai_service._resolve_runtime()
    base_url = rt["base_url"]
    model = rt["model"]
    api_key = rt["api_key"]
    eff_effort = ai_service._normalize_effort(
        reasoning_effort if reasoning_effort is not None else rt.get("reasoning_effort")
    )
    if not base_url or not model or (not api_key and not rt["key_optional"]):
        raise RuntimeError("unconfigured:尚未配置 AI 模型接口或 API Key，请先在侧边栏「设置 → AI 模型接口」中完成配置。")

    url = ai_service._build_chat_url(base_url)
    eff_max_tokens = max(max_tokens, 4096) if eff_effort in ("medium", "high") else max_tokens
    base_payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": eff_max_tokens,
        "stream": True,
    }
    extra_reasoning = ai_service.build_reasoning_params(model, base_url, eff_effort)
    payloads = [dict(base_payload, **extra_reasoning), base_payload] if extra_reasoning else [base_payload]
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream, application/json",
        "User-Agent": "BattlePanel-v2/1.0",
        "Authorization": f"Bearer {api_key or 'EMPTY'}",
    }

    t0 = time.perf_counter()
    usage: dict[str, Any] = {}
    eff_model = model

    async with _STREAM_SEM:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=15.0)) as client:
            for attempt, cur_payload in enumerate(payloads):
                async with client.stream("POST", url, json=cur_payload, headers=headers) as resp:
                    if resp.status_code >= 400:
                        err_txt = (await resp.aread()).decode("utf-8", errors="replace")[:300]
                        can_retry = (
                            attempt == 0
                            and len(payloads) > 1
                            and resp.status_code in (400, 422)
                            and any(h in err_txt.lower() for h in ai_service._REASONING_ERR_HINTS)
                        )
                        if can_retry:
                            continue
                        if resp.status_code == 401:
                            raise RuntimeError(f"upstream:API Key 认证失败（HTTP 401）：{err_txt}")
                        if resp.status_code == 429:
                            raise RuntimeError(f"rate_limit:接口触发限流或余额不足（HTTP 429）：{err_txt}")
                        raise RuntimeError(f"upstream:模型接口返回 HTTP {resp.status_code}：{err_txt}")

                    ctype = (resp.headers.get("content-type") or "").lower()
                    if "application/json" in ctype and "text/event-stream" not in ctype:
                        raw = (await resp.aread()).decode("utf-8", errors="replace")
                        data = json.loads(raw)
                        choices = data.get("choices") or []
                        msg = (choices[0].get("message") or {}) if choices and isinstance(choices[0], dict) else {}
                        rc = str(msg.get("reasoning_content") or "")
                        ct = str(msg.get("content") or "")
                        if rc:
                            yield {"event": "reasoning", "data": {"delta": rc}}
                        if ct:
                            yield {"event": "delta", "data": {"delta": ct}}
                        eff_model = str(data.get("model") or eff_model)
                        usage = data.get("usage") or {}
                    else:
                        async for line in resp.aiter_lines():
                            if request is not None and await request.is_disconnected():
                                return
                            s = line.strip()
                            if not s or not s.startswith("data:"):
                                continue
                            data_str = s[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            if isinstance(chunk.get("model"), str) and chunk["model"]:
                                eff_model = chunk["model"]
                            if isinstance(chunk.get("usage"), dict):
                                usage = chunk["usage"]
                            choices = chunk.get("choices") or []
                            if not choices or not isinstance(choices[0], dict):
                                continue
                            delta = choices[0].get("delta") or {}
                            if not isinstance(delta, dict):
                                continue
                            rc = delta.get("reasoning_content")
                            if rc:
                                yield {"event": "reasoning", "data": {"delta": str(rc)}}
                            ct = delta.get("content")
                            if ct:
                                yield {"event": "delta", "data": {"delta": str(ct)}}
                    break

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    yield {"event": "done", "data": {"model": eff_model, "usage": usage, "latency_ms": elapsed_ms}}


def _sse_frame(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ---------------------------------------------------------------- FastAPI 路由
router = APIRouter(prefix="/api/ai", tags=["ai-ask"])


@router.get("/ask/prompts")
def ai_ask_prompts() -> dict[str, Any]:
    from app.core import ai_mcp  # noqa: PLC0415

    pub = ai_service.get_public_config()
    prompts = [
        {
            "id": p["id"],
            "scope": p["scope"],
            "title": p["title"],
            "default": bool(p.get("default")),
            "requires_holding": bool(p.get("requires_holding")),
        }
        for p in BUILTIN_PROMPTS
    ]
    return {
        "ok": True,
        "prompts": prompts,
        "holding_codes": get_holding_code6s(),
        "configured": bool(pub.get("configured")),
        "model": str(pub.get("model") or ""),
        "reasoning_effort": str(pub.get("reasoning_effort") or "auto"),
        "model_capabilities": pub.get("model_capabilities") or {},
        "mcp": ai_mcp.mcp_status(),
    }


@router.post("/ask/prompt")
async def ai_ask_render_prompt(request: Request) -> JSONResponse:
    if is_blind_replay():
        return JSONResponse(
            {"ok": False, "error": "sim_blind_blocked", "detail": "双盲训练模式禁止调用 AI，避免剧透历史走势"},
            status_code=409,
        )
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "detail": "需要 JSON 对象"}, status_code=400)
    try:
        _, meta = await asyncio.to_thread(build_ask_bundle, body)
    except ValueError as exc:
        return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
    return JSONResponse({
        "ok": True,
        "prompt_text": meta["copy_prompt"],
        "meta": {k: v for k, v in meta.items() if k != "copy_prompt"},
    })


@router.post("/ask/stream")
async def ai_ask_stream(request: Request):
    if is_blind_replay():
        return JSONResponse(
            {"ok": False, "error": "sim_blind_blocked", "detail": "双盲训练模式禁止调用 AI，避免剧透历史走势"},
            status_code=409,
        )
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "detail": "需要 JSON 对象"}, status_code=400)
    try:
        messages, meta = await asyncio.to_thread(build_ask_bundle, body)
    except ValueError as exc:
        return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    meta_pub = {k: v for k, v in meta.items() if k != "copy_prompt"}

    req_effort = body.get("reasoning_effort")

    async def _gen() -> AsyncIterator[str]:
        yield _sse_frame("meta", meta_pub)
        try:
            async for ev in stream_chat_completion(
                messages,
                request=request,
                max_tokens=int(meta.get("max_tokens") or 1600),
                reasoning_effort=str(req_effort) if req_effort is not None else None,
            ):
                yield _sse_frame(ev["event"], ev["data"])
        except RuntimeError as exc:
            msg = str(exc)
            code, _, detail = msg.partition(":")
            if not detail:
                code, detail = "upstream", msg
            yield _sse_frame("error", {"code": code, "detail": detail})
        except Exception as exc:  # noqa: BLE001
            yield _sse_frame("error", {"code": "upstream", "detail": str(exc)[:300]})

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
