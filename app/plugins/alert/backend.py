# -*- coding: utf-8 -*-
"""alert 插件后端 · 预警页（2026-11-07 预警页重建任务书 §二）

## 只做三个端点，读写各一条主通道

| 路径 | 方法 | 说明 |
|---|---|---|
| `/alert/list` | GET | **唯一读端点**：条件 + 状态 + 当日流水 + 统计 + 枚举表 + 今日异动（只读） |
| `/alert/write` | POST | **唯一写端点**：action = add / remove / toggle / channels |
| `/alert/health` | GET | 只读诊断（行情覆盖、QQ 通道状态），给页面底部一行小字用 |

挂载：`backend.mount = "plugin"`（即 `/api/p/alert/alert/*`）——与本插件自己的前端同一个前缀，
K 线右键设预警也打这个前缀；不再占根路径 `/api/alert/*`（那是旧版 K 线右键专用口，已废）。

写操作**不自己动 JSON**：一律走 `engine/tools/alert_store.py`（跨进程锁 + 原子写 + 流水），
条目结构一律由 `engine/tools/add_alert.py` 生成与自检。本文件只做 HTTP 参数整形。

## 边界（任务书 §二.2 硬约束 + 测试守门）

1. **只提醒不下单**：本插件不 import `cond_watch` / `app.core.paper` / broker，不写任何委托账本；
   `test_alert_page.py::test_backend_never_imports_order_chain` 守门。
2. **不碰持仓与账户**（§三）：列表里没有仓位/账户字段，也不读 `real_positions`。
3. **出口互斥**：系统级类型（L1_TYPES）只允许 `exit=L1`；个股类型只允许 `exit=L2`。
   入口就挡掉，页面选错也写不进去。

## 行情覆盖提示（不是拒绝）

预警评估的现价来自 `data/panel/watchlist_quotes.json`（tick_feed 每 60s 一轮、覆盖自选池 +
已订阅的预警票）。票不在覆盖面 → 条目照写（主人意图不丢），但返回 `quote_covered=false`
+ `warnings`，页面在该条上挂一个「无行情」角标。
"""
from __future__ import annotations

import argparse as _ap
from datetime import datetime
import importlib
import importlib.util
import json
import math
import os
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Body, Query

from app.core import paths as _paths  # noqa: E402
from app.core.contract import is_replay as _is_replay  # noqa: E402
from app.shared.live_overlay import build_quote_index, lookup_quote  # noqa: E402
from app.shared.values import is_finite as _is_finite  # noqa: E402


def _load_sibling(name: str) -> Any:
    """加载同目录插件子模块（兼容包导入与 core 按文件路径加载两种方式）。"""
    if __package__:
        return importlib.import_module(f".{name}", package=__package__)
    try:
        return importlib.import_module(f"app.plugins.alert.{name}")
    except ImportError:
        mod_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{name}.py")
        spec = importlib.util.spec_from_file_location(f"_panel_v2_alert_{name}", mod_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载 alert 插件的 {name} 模块")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


AS = _load_sibling("schema")
AA = _load_sibling("builder")
STORE = _load_sibling("store")
WAKE_SW = _load_sibling("wake_switch")
DU = _load_sibling("decisions")

PANEL_DIR = str(_paths.PANEL_DIR)
_DEFAULT_PERSISTENT = os.path.join(PANEL_DIR, "alert_plan_persistent.json")
PERSISTENT = _DEFAULT_PERSISTENT
_DEFAULT_QUOTES = os.path.join(PANEL_DIR, "watchlist_quotes.json")
QUOTES = _DEFAULT_QUOTES
FOCUS = os.path.join(PANEL_DIR, "focus_levels.json")
_DEFAULT_INTRADAY = os.path.join(PANEL_DIR, "intraday.json")
INTRADAY = _DEFAULT_INTRADAY
ALERT_TODO = os.path.join(PANEL_DIR, "alert_todo.json")

_FOCUS_CACHE = {"ts": 0.0, "map": {}}


def _is_replay_ctx(ctx: Any = None) -> bool:
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        try:
            return bool(sim.is_replay())
        except Exception:  # noqa: BLE001
            return False
    return bool(_is_replay())


def _allow_live_hub(ctx: Any, *, path_overridden: bool) -> bool:
    """判定是否优先走统一 LiveQuoteHub；测试 monkeypatch 本地 QUOTES/INTRADAY 且用真 PluginContext 时保持本地替身优先。"""
    if ctx is None:
        return False
    try:
        qf = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        return False
    if qf is None:
        return False
    if not (callable(getattr(qf, "live_quotes_map", None)) or callable(getattr(qf, "live_indices", None))):
        return False
    if path_overridden and getattr(qf, "__name__", "") == "app.core.quotes":
        return False
    return True


def _date8_of(value: Any) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return None
    digits = "".join(ch for ch in raw[:10] if ch.isdigit())
    if len(digits) != 8:
        return None
    try:
        datetime.strptime(digits, "%Y%m%d")
    except ValueError:
        return None
    return digits


def _panel_date_fresh(ctx: Any, asof_val: Any) -> bool:
    """校验 fallback panel 文件日期；无 asof 字段（兼容极简单测夹具）或无 trade_clock 时放行。"""
    if not asof_val:
        return True
    tc = getattr(ctx, "trade_clock", None) if ctx is not None else None
    phase_fn = getattr(tc, "market_phase", None) if tc is not None else None
    exp_fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
    if not (callable(phase_fn) and callable(exp_fn)):
        return True
    asof8 = _date8_of(asof_val)
    if not asof8:
        return False
    try:
        phase = str(phase_fn())
        if phase in ("intraday", "post_close"):
            today8 = ""
            st_fn = getattr(tc, "status", None)
            if callable(st_fn):
                st_doc = st_fn() or {}
                today8 = str(st_doc.get("today") or "")
            if not today8:
                today8 = datetime.now().strftime("%Y%m%d")
            return asof8 >= today8
        exp8 = str(exp_fn() or "")
        return bool(exp8) and asof8 >= exp8
    except Exception:  # noqa: BLE001
        return True


def _read_quotes_panel(ctx: Any = None) -> Dict[str, Any]:
    if QUOTES == _DEFAULT_QUOTES:
        if ctx is not None:
            getter = getattr(ctx, "panel_json", None)
            if callable(getter):
                try:
                    doc = getter("watchlist_quotes")
                    if isinstance(doc, dict):
                        return doc
                except Exception:  # noqa: BLE001
                    pass
        if _is_replay_ctx(ctx):
            return {}
    return _read_json(QUOTES)


def _read_intraday_panel(ctx: Any = None) -> Dict[str, Any]:
    if INTRADAY == _DEFAULT_INTRADAY:
        if ctx is not None:
            getter = getattr(ctx, "panel_json", None)
            if callable(getter):
                try:
                    doc = getter("intraday")
                    if isinstance(doc, dict):
                        return doc
                except Exception:  # noqa: BLE001
                    pass
        if _is_replay_ctx(ctx):
            return {}
    return _read_json(INTRADAY)


def _plan_stock_codes(plans: Sequence[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for p in plans or ():
        if not isinstance(p, dict):
            continue
        terms = (p.get("condition") or {}).get("terms") or []
        code = str((terms[0] or {}).get("code") or "").strip() if terms else ""
        if code and code not in seen:
            seen.add(code)
            out.append(code)
    return out


def _resolve_quotes(ctx: Any = None, codes: Optional[Sequence[str]] = None) -> Tuple[Dict[str, Any], str]:
    """统一行情解析：优先 LiveQuoteHub（含 ETF/未加自选票/盘后定格），缺失回落日期校验的 watchlist_quotes。"""
    req_codes = [str(c).strip() for c in (codes or ()) if c and str(c).strip()]
    out: Dict[str, Any] = {}
    trade_date8 = ""

    # 1. 优先统一 LiveQuoteHub
    if _allow_live_hub(ctx, path_overridden=(QUOTES != _DEFAULT_QUOTES)):
        qf = ctx.quotes
        fn = getattr(qf, "live_quotes_map", None)
        if callable(fn):
            live_map: Dict[str, Any] = {}
            arg_codes = req_codes if req_codes else None
            try:
                live_map = fn(arg_codes, include_etf=True, wait_s=1.0) or {}
            except TypeError:
                try:
                    live_map = fn(arg_codes, include_etf=True) or {}
                except Exception:  # noqa: BLE001
                    live_map = {}
            except Exception:  # noqa: BLE001
                live_map = {}

            # 盘前/非交易日空叠加时读上一交易日定格盘后缓存（0 RPC）
            if not live_map:
                tc = getattr(ctx, "trade_clock", None)
                exp_fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
                if callable(exp_fn):
                    try:
                        exp8 = exp_fn()
                        if exp8:
                            live_map = fn(
                                arg_codes,
                                include_etf=True,
                                allow_fetch=False,
                                for_date=str(exp8),
                            ) or {}
                    except Exception:  # noqa: BLE001
                        live_map = {}

            if isinstance(live_map, dict) and live_map:
                q_idx = build_quote_index(live_map)
                keys_to_fill = req_codes if req_codes else list(live_map.keys())
                for k in keys_to_fill:
                    rec = lookup_quote(q_idx, k)
                    if not isinstance(rec, dict) or not _is_finite(rec.get("price")):
                        continue
                    price = float(rec["price"])
                    if price <= 0:
                        continue
                    chg = rec.get("change_pct") if _is_finite(rec.get("change_pct")) else rec.get("pct")
                    item: Dict[str, Any] = {
                        "price": round(price, 4),
                        "change_pct": round(float(chg), 4) if _is_finite(chg) else None,
                        "pre_close": float(rec["pre_close"]) if _is_finite(rec.get("pre_close")) else None,
                        "open": float(rec["open"]) if _is_finite(rec.get("open")) else None,
                        "high": float(rec["high"]) if _is_finite(rec.get("high")) else None,
                        "low": float(rec["low"]) if _is_finite(rec.get("low")) else None,
                        "asof": rec.get("asof"),
                        "source": rec.get("source") or "eltdx:live_hub",
                    }
                    out[k] = item
                    ts_k = str(rec.get("code") or "").strip()
                    if ts_k and ts_k not in out:
                        out[ts_k] = item
                    if not trade_date8:
                        d8 = _date8_of(rec.get("asof"))
                        if d8:
                            trade_date8 = d8

    # 2. 回落 watchlist_quotes.json（仅填补缺失项，并校验日期防昨日陈旧价）
    qdoc = _read_quotes_panel(ctx)
    asof_raw = qdoc.get("asof") or (qdoc.get("meta") or {}).get("generated_at") or ""
    if isinstance(qdoc.get("quotes"), dict) and _panel_date_fresh(ctx, qdoc.get("asof")):
        for k, rec in qdoc["quotes"].items():
            if k not in out and isinstance(rec, dict):
                out[k] = rec
        if not trade_date8:
            d8 = _date8_of(asof_raw)
            if d8:
                trade_date8 = d8

    if not trade_date8:
        tc = getattr(ctx, "trade_clock", None) if ctx is not None else None
        exp_fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
        if callable(exp_fn):
            try:
                trade_date8 = str(exp_fn() or "")
            except Exception:  # noqa: BLE001
                trade_date8 = ""
    if not trade_date8 and asof_raw:
        trade_date8 = str(asof_raw)[:10].replace("-", "")

    return out, trade_date8


def _resolve_index_pct(ctx: Any, code: str, idx_cache: Optional[Dict[str, Any]] = None) -> Any:
    """指数涨跌幅解析：优先统一 live_indices（支持盘后定格与 880008.SH），回落日期校验的 intraday.json。"""
    target = str(code or "").strip()
    if not target:
        return None
    cache = idx_cache if idx_cache is not None else {}

    # 1. 统一 LiveQuoteHub.live_indices
    if _allow_live_hub(ctx, path_overridden=(INTRADAY != _DEFAULT_INTRADAY)):
        if "hub" not in cache:
            idx_map: Dict[str, Any] = {}
            fn = getattr(ctx.quotes, "live_indices", None)
            if callable(fn):
                try:
                    idx_map = fn(wait_s=1.0) or {}
                except TypeError:
                    try:
                        idx_map = fn() or {}
                    except Exception:  # noqa: BLE001
                        idx_map = {}
                except Exception:  # noqa: BLE001
                    idx_map = {}
                if not idx_map:
                    tc = getattr(ctx, "trade_clock", None)
                    exp_fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
                    if callable(exp_fn):
                        try:
                            exp8 = exp_fn()
                            if exp8:
                                idx_map = fn(allow_fetch=False, for_date=str(exp8)) or {}
                        except Exception:  # noqa: BLE001
                            idx_map = {}
            cache["hub"] = build_quote_index(idx_map) if isinstance(idx_map, dict) and idx_map else {}
        rec = lookup_quote(cache["hub"], target)
        if isinstance(rec, dict):
            val = rec.get("change_pct") if _is_finite(rec.get("change_pct")) else rec.get("pct")
            if _is_finite(val):
                return float(val)

    # 2. 回落 intraday.json
    if "intraday" not in cache:
        doc = _read_intraday_panel(ctx)
        meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
        date_hint = meta.get("trade_date") or meta.get("generated_at")
        cache["intraday"] = doc if _panel_date_fresh(ctx, date_hint) else {}
    doc = cache["intraday"]
    for q in doc.get("market_quotes") or []:
        if isinstance(q, dict) and str(q.get("code")) == target:
            return q.get("change_pct")
    return None


def _focus_map(ctx: Any = None) -> Dict[Any, Any]:
    """(code, level_type) → 防线价（来自关注池关键位，30s 缓存；回放态隔离实盘 focus_levels）。

    为什么要它：白线/黄线/动能K 的价格每天变，预警表里不冻结；页面要算「离防线多远」
    只能拿当日的线值——focus_levels 正是盘后算好的那张表，直接读、不重算。"""
    if _is_replay_ctx(ctx):
        return {}
    import time  # noqa: PLC0415
    now = time.time()
    if now - float(_FOCUS_CACHE["ts"]) < 30 and _FOCUS_CACHE["map"]:
        return _FOCUS_CACHE["map"]
    doc = _read_json(FOCUS)
    m: Dict[Any, Any] = {}
    for it in doc.get("items") or []:
        if not isinstance(it, dict):
            continue
        code = str(it.get("code") or "")
        for lv in it.get("key_levels") or []:
            if not isinstance(lv, dict):
                continue
            price = lv.get("price")
            if isinstance(price, (int, float)) and price > 0:
                m[(code, str(lv.get("level_type") or ""))] = float(price)
    _FOCUS_CACHE.update(ts=now, map=m)
    return m


def _index_pct(code: str, ctx: Any = None, idx_cache: Optional[Dict[str, Any]] = None) -> Any:
    return _resolve_index_pct(ctx, code, idx_cache=idx_cache)


VIEWS = _load_sibling("views")
DYNAMIC_REQUIRED = VIEWS.DYNAMIC_REQUIRED
FORM_TYPE_ORDER = VIEWS.FORM_TYPE_ORDER
_level_for = VIEWS._level_for
_plan_name = VIEWS._plan_name
_delivery_view = VIEWS._delivery_view
_review_one = VIEWS._review_one
_group_plans = VIEWS._group_plans
_build_args = VIEWS._build_args


def _badge(p: Dict[str, Any], t0: Dict[str, Any], quotes: Dict[str, Any],
           focus: Dict[Any, Any], *, ctx: Any = None,
           idx_cache: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return VIEWS._badge(p, t0, quotes, focus,
                        index_pct_fn=lambda c: _resolve_index_pct(ctx, c, idx_cache=idx_cache))


def _describe(p: Dict[str, Any], quotes: Dict[str, Any],
              focus: Dict[Any, Any] = None, *, ctx: Any = None,
              idx_cache: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return VIEWS._describe(p, quotes, focus, focus_fn=lambda: _focus_map(ctx),
                           index_pct_fn=lambda c: _resolve_index_pct(ctx, c, idx_cache=idx_cache))

_LOCK = threading.Lock()          # 同进程内串行（跨进程锁在 alert_store 里）

def _read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _quotes(ctx: Any = None, codes: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    quotes, _ = _resolve_quotes(ctx, codes=codes)
    return quotes


def _todo_block(ctx: Any = None) -> Dict[str, Any]:
    """今日异动（只读，来自 alert_todo.json；回放态隔离实盘返回安全沙盒空结构）。

    为什么**不并入**条件表：alert_todo 是 alert_todo_builder 每 5 分钟整表重写的**事件快照**
    （关注池异动 + 待办），不是主人设的条件，没有生命周期。并进去会被整表重写冲掉。
    """
    if _is_replay_ctx(ctx):
        return {
            "updated_at": STORE.now_str(ctx),
            "phase": "replay",
            "mode": "sim_replay",
            "alerts": [],
            "todos": [],
            "source": "sim:replay（回放态已隔离实盘异动）",
            "sim_sealed": True,
        }
    doc = _read_json(ALERT_TODO)
    alerts = [a for a in (doc.get("alerts") or []) if isinstance(a, dict)]
    todos = [t for t in (doc.get("todos") or []) if isinstance(t, dict)]
    return {
        "updated_at": doc.get("updated_at"),
        "phase": doc.get("phase"),
        "mode": doc.get("mode"),
        "alerts": alerts[:20],
        "todos": [t for t in todos if str(t.get("status") or "OPEN") == "OPEN"][:20],
        "source": "alert_todo.json（只读展示，不并入条件表）",
    }


def _load_review_drafts(ctx: Any, raw_plans: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """读取日复盘 v2 产出的半自动盯盘草案（data/panel_v2/review/alert_drafts_latest.json）。
    - 回放态一律返回 []（防前视穿越）；
    - 自动过滤非法类型、超过 4 个自然日的陈旧草案、以及当前未关闭计划中已存在的同类同价条目；
    - 硬截断 <= 3 条。
    """
    if _is_replay_ctx(ctx):
        return []
    reader = getattr(ctx, "output_read", None) if ctx is not None else None
    if not callable(reader):
        return []
    try:
        doc = reader("review", "alert_drafts_latest", default=None)
    except Exception:  # noqa: BLE001
        return []
    if not isinstance(doc, dict):
        return []
    asof_s = str(doc.get("asof") or "").strip()
    if asof_s:
        try:
            d_asof = datetime.strptime(asof_s[:10], "%Y-%m-%d").date()
            if (datetime.now().date() - d_asof).days > 4:
                return []
        except ValueError:
            pass
    # 构建活跃计划去重键：(code, kind/type, value_round)
    active_keys = set()
    for p in raw_plans or []:
        if not isinstance(p, dict):
            continue
        if str(p.get("state") or "") == AS.CLOSED or p.get("enabled") is False:
            continue
        terms = (p.get("condition") or {}).get("terms") or [{}]
        t0 = terms[0] if terms and isinstance(terms[0], dict) else {}
        c = str(t0.get("code") or p.get("code") or "").strip()
        k = str(AS.kind_of(p) or "").upper()
        v = t0.get("value")
        vr = round(float(v), 4) if isinstance(v, (int, float)) else None
        active_keys.add((c, k, vr))

    out: List[Dict[str, Any]] = []
    for item in (doc.get("drafts") or []):
        if not isinstance(item, dict):
            continue
        atype = str(item.get("type") or "").strip().upper()
        if atype not in AA.ALERT_TYPES:
            continue
        code = str(item.get("code") or "").strip()
        if code.upper().endswith(".TI"):
            continue
        val = item.get("value") if item.get("value") is not None else item.get("threshold")
        vr = round(float(val), 4) if isinstance(val, (int, float)) else None
        if (code, atype, vr) in active_keys:
            continue
        rec = dict(item)
        rec["type"] = atype
        rec["type_cn"] = AA.TYPE_CN.get(atype, atype)
        rec["value"] = val
        rec.setdefault("asof", asof_s)
        out.append(rec)
        if len(out) >= 3:
            break
    return out


def _notify_health(ctx: Any = None) -> Dict[str, Any]:
    """QQ 通道状态（只读）：经 ctx.notify_status() 取核心状态，失败不影响页面；回放态隔离。"""
    if _is_replay_ctx(ctx):
        return {"ok": True, "configured": False, "sim_isolated": True,
                "detail": "回放态已隔离 QQ 推送"}
    try:
        fn = getattr(ctx, "notify_status", None) if ctx is not None else None
        if not callable(fn):
            return {"ok": False, "detail": "notify_status unavailable"}
        st = fn()
        return {"ok": True, "configured": st.get("configured"),
                "last_ok_ts": st.get("last_ok_ts"), "consecutive_fails": st.get("consecutive_fails", 0),
                "last_error": st.get("last_error")}
    except Exception as e:  # noqa: BLE001 - 诊断失败不阻断页面
        return {"ok": False, "detail": f"{type(e).__name__}: {e}"[:160]}


def _add(payload: Dict[str, Any], *, ctx: Any = None) -> Dict[str, Any]:
    code = str(payload.get("code") or "").strip()
    atype = str(payload.get("type") or "").strip().upper()
    name = str(payload.get("name") or code).strip()
    source = str(payload.get("source") or AS.SOURCE_SESSION)
    # 触达来源（2026-11-11）：面板表单只能建 manual（主人手加）。review 由复盘链在写接口
    # 显式传 origin=review；页面不提供这个选项，也不允许手动填 auto（auto 是机器派生的）。
    origin = str(payload.get("origin") or AS.ORIGIN_MANUAL).strip().lower()
    if origin not in AS.ALERT_ORIGINS:
        return {"ok": False, "error": "origin 须为 %s" % "/".join(AS.ALERT_ORIGINS)}
    warnings: List[str] = []

    if atype not in AA.ALERT_TYPES:
        return {"ok": False, "error": "type 须为 %s" % "/".join(AA.ALERT_TYPES)}
    if not code and atype not in AA.L1_TYPES:
        return {"ok": False, "error": "缺 code"}
    # 出口互斥（§2.3）：系统级只能唤醒夏天，个股级只能直推主人
    if atype in AA.L1_TYPES:
        ex = AS.EXIT_L1
        if payload.get("exit") and str(payload.get("exit")).upper() != AS.EXIT_L1:
            return {"ok": False, "error": "系统级类型只能挂 L1（唤醒夏天），不能直推主人"}
    else:
        ex = AS.EXIT_L2
        if payload.get("exit") and str(payload.get("exit")).upper() != AS.EXIT_L2:
            return {"ok": False, "error": "个股级类型只能挂 L2（直推主人），不能唤醒夏天"}
    if atype in DYNAMIC_REQUIRED and not payload.get("dynamic"):
        return {"ok": False, "error": "%s 必须 dynamic=true（写 line 不写死 value）" % atype}
    if atype in DYNAMIC_REQUIRED and payload.get("dynamic"):
        payload = {**payload, "dynamic": True}

    value = payload.get("value")
    if atype == "REVERSE_T_DEVIATION":
        if value is None or str(value).strip() == "":
            value = 5.0
        else:
            try:
                value = float(value)
            except (TypeError, ValueError):
                return {"ok": False, "error": "反T偏离阈值必须为正数（默认 5.0%）"}
            if not math.isfinite(value) or value <= 0:
                return {"ok": False, "error": "反T偏离阈值必须 > 0"}
    if atype in ("PRICE_BELOW", "PRICE_ABOVE") or atype in AA.L1_TYPES:
        try:
            value = float(value)
        except (TypeError, ValueError):
            return {"ok": False, "error": "该类型必须给数值（右键价 / 阈值）"}
        if not math.isfinite(value):
            return {"ok": False, "error": "value 必须是有限数值"}
    if atype in ("PRICE_BELOW", "PRICE_ABOVE") and value <= 0:
        return {"ok": False, "error": "value 必须 > 0"}

    try:
        ttl_val, exp_val = AS.coerce_expiry(
            payload.get("ttl_days"),
            payload.get("expires_at"),
            base_date=STORE.effective_date(ctx),
        )
    except ValueError as e:
        return {"ok": False, "error": str(e)}

    try:
        entry = AA.build_entry(atype, code, name, value, _build_args(payload), ctx=ctx)
    except Exception as e:  # noqa: BLE001 - 参数不合法按 4xx 返回，不抛 500
        return {"ok": False, "error": "构建条目失败：%r" % e}
    errs = AA.structural_check(entry)
    if errs:
        return {"ok": False, "error": "结构自检不过：" + "；".join(errs)}

    first = (entry.get("condition") or {}).get("terms") or [{}]
    term0 = first[0] if first else {}
    if not _is_replay_ctx(ctx) and isinstance(term0.get("value"), (int, float)) and not term0.get("dynamic"):
        conflicts = AA.protection_conflicts(code, term0.get("value"))
        if conflicts:
            return {"ok": False, "error": "与持仓保护价冲突：" + "；".join(conflicts)}

    try:
        code_, plan = STORE.add_plan(
            entry,
            source=source,
            exit_=ex,
            origin=origin,
            note=str(payload.get("note") or ""),
            ttl_days=ttl_val,
            expires_at=exp_val,
            ctx=ctx,
        )
    except (STORE.AlertStoreLocked, PermissionError) as e:
        return {"ok": False, "error": str(e)}
    if code_ == "duplicate":
        qmap = _quotes(ctx, codes=[code] if code else None)
        return {"ok": True, "added": False, "duplicate": True, "dp_id": entry["dp_id"],
                "entry": _describe(plan, qmap, ctx=ctx),
                "warnings": ["同 dp_id 已存在，未覆盖（改阈值请先删除）"]}
    if code_ == "error":
        return {"ok": False, "error": plan.get("error")}

    qmap = _quotes(ctx, codes=[code] if code else None)
    if code and code not in qmap and atype not in AA.L1_TYPES:
        warnings.append("该票当前不在行情覆盖面（LiveQuoteHub / watchlist_quotes.json），加自选后才会触发")
    return {"ok": True, "added": True, "dp_id": entry["dp_id"], "origin": origin,
            "entry": _describe(plan, qmap, ctx=ctx), "warnings": warnings}


def register(ctx: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/alert/list")
    def alert_list() -> Dict[str, Any]:
        replay = _is_replay_ctx(ctx)
        snap = STORE.snapshot(ctx=ctx)
        raw_plans = snap.get("plans") or []
        quotes, _ = _resolve_quotes(ctx, codes=_plan_stock_codes(raw_plans))
        focus = _focus_map(ctx)          # 当日防线价表（白线/黄线/动能K），算「离防线多远」用
        idx_cache: Dict[str, Any] = {}
        plans = [_describe(p, quotes, focus, ctx=ctx, idx_cache=idx_cache) for p in raw_plans]
        plans.sort(key=lambda x: (
            0 if x["state"] in (AS.MONITORING, AS.PENDING) else 1,
            0 if x["exit"] == AS.EXIT_L1 else 1,
            x.get("theme") or ""))
        groups = _group_plans(plans, snap.get("card_order"))
        channels = dict(snap.get("channels") or {})
        if replay:
            channels["qq"] = False
        res: Dict[str, Any] = {
            "ok": True,
            "trade_date": snap.get("trade_date"),
            "updated_at": snap.get("updated_at"),
            "channels": channels,
            "stats": snap.get("stats"),
            "plans": plans,
            "groups": groups,
            "flow": snap.get("flow") or [],
            "enums": {
                **snap.get("enums", {}),
                "types": [{"code": t, "name": AA.TYPE_CN.get(t, t)} for t in FORM_TYPE_ORDER
                          if t in AA.ALERT_TYPES],
                "type_cn": AA.TYPE_CN,
                "origins": [{"code": o, "name": AS.ORIGIN_CN[o]} for o in AS.ALERT_ORIGINS],
                "notify_origins": sorted(AS.NOTIFY_ORIGINS),
            },
            "todo": _todo_block(ctx),
            "review_drafts": _load_review_drafts(ctx, raw_plans),
            "notify": _notify_health(ctx),
            "paths": {
                "store": "sim:sandbox" if replay else (
                    PERSISTENT if PERSISTENT != _DEFAULT_PERSISTENT else STORE.store_path()
                ),
            },
        }
        if replay:
            res["sim_replay"] = True
        return res

    @router.post("/alert/write")
    def alert_write(payload: Optional[dict] = Body(default=None)) -> Dict[str, Any]:
        p = payload or {}
        action = str(p.get("action") or "").strip().lower()
        with _LOCK:
            if action == "add":
                return _add(p, ctx=ctx)
            if action == "remove":
                dp_id = str(p.get("dp_id") or "").strip()
                if not dp_id:
                    return {"ok": False, "error": "缺 dp_id"}
                try:
                    ok = STORE.remove_plan(dp_id, ctx=ctx)
                except (STORE.AlertStoreLocked, PermissionError) as e:
                    return {"ok": False, "error": str(e)}
                return {"ok": bool(ok), "removed": dp_id} if ok else \
                       {"ok": False, "error": "未找到 dp_id：%s" % dp_id}
            if action == "toggle":
                dp_id = str(p.get("dp_id") or "").strip()
                if not dp_id:
                    return {"ok": False, "error": "缺 dp_id"}
                enabled = bool(p.get("enabled"))
                try:
                    plan = STORE.set_enabled(dp_id, enabled, ctx=ctx)
                except (STORE.AlertStoreLocked, PermissionError) as e:
                    return {"ok": False, "error": str(e)}
                if plan is None:
                    return {"ok": False, "error": "未找到 dp_id：%s" % dp_id}
                return {"ok": True, "dp_id": dp_id, "enabled": enabled,
                        "state": plan.get("state")}
            if action == "toggle_group":
                # 卡片级「临时冻结 / 恢复」（2026-11-07 主人要的整卡冻结）：一次改一张卡的所有防线
                code = str(p.get("code") or "").strip()
                want_exit = str(p.get("exit") or "").strip().upper()
                enabled = bool(p.get("enabled"))
                if not code and want_exit != AS.EXIT_L1:
                    return {"ok": False, "error": "缺 code（或 exit=L1 操作大盘卡）"}

                def _matches(x: Dict[str, Any]) -> bool:
                    ex = str(x.get("exit") or "").upper()
                    if want_exit == AS.EXIT_L1:
                        return ex == AS.EXIT_L1
                    terms = (x.get("condition") or {}).get("terms") or []
                    return str((terms[0] or {}).get("code") or "") == code

                def _mut(doc: Dict[str, Any], _td: Any) -> List[Dict[str, Any]]:
                    now_s = STORE.now_str(ctx)
                    for x in doc.get("plans") or []:
                        if not _matches(x):
                            continue
                        target = AS.PENDING if enabled else AS.CLOSED
                        if not AS.transition_allowed(str(x.get("state") or AS.PENDING), target):
                            continue
                        x["enabled"] = enabled
                        if str(x.get("state")) != target:
                            x["state"] = target
                            x["state_since"] = now_s
                        x["updated_at"] = now_s
                    return []

                try:
                    STORE.bulk_update(_mut, ctx=ctx)
                except (STORE.AlertStoreLocked, PermissionError) as e:
                    return {"ok": False, "error": str(e)}
                return {"ok": True, "code": code, "exit": want_exit, "enabled": enabled}
            if action == "review_close":
                # 收盘确认（主人 2026-11-07）：当天最低碰过防线、收盘没丢 → 回踩不破
                enabled_plans = [x for x in (STORE.read_doc(ctx=ctx).get("plans") or [])
                                 if isinstance(x, dict) and x.get("enabled") is not False]
                quotes, today = _resolve_quotes(ctx, codes=_plan_stock_codes(enabled_plans))
                focus = _focus_map(ctx)
                stat = {"全部": 0, "回踩不破": 0, "跌破": 0, "未触及": 0, "无数据": 0}

                def _mut(doc: Dict[str, Any], _td: Any) -> List[Dict[str, Any]]:
                    now_s = STORE.now_str(ctx)
                    for x in doc.get("plans") or []:
                        if x.get("enabled") is False:
                            continue
                        r = _review_one(x, quotes, focus)
                        if r is None:
                            continue
                        r["date"] = today
                        r["ts"] = now_s
                        x["close_review"] = r
                        stat["全部"] += 1
                        stat[r["result"]] = stat.get(r["result"], 0) + 1
                    return []

                try:
                    STORE.bulk_update(_mut, ctx=ctx)
                except (STORE.AlertStoreLocked, PermissionError) as e:
                    return {"ok": False, "error": str(e)}
                return {"ok": True, "trade_date": today, "stats": stat}
            if action == "reorder_cards":
                order = p.get("order")
                if not isinstance(order, list):
                    return {"ok": False, "error": "order 须为数组"}
                try:
                    saved = STORE.set_card_order(order, ctx=ctx)
                except (STORE.AlertStoreLocked, PermissionError) as e:
                    return {"ok": False, "error": str(e)}
                return {"ok": True, "count": len(saved)}
            if action == "update_expiry":
                dp_id = str(p.get("dp_id") or "").strip()
                if not dp_id:
                    return {"ok": False, "error": "缺 dp_id"}
                try:
                    plan = STORE.update_expiry(
                        dp_id,
                        ttl_days=p.get("ttl_days"),
                        expires_at=p.get("expires_at"),
                        ctx=ctx,
                    )
                except ValueError as e:
                    return {"ok": False, "error": str(e)}
                except (STORE.AlertStoreLocked, PermissionError) as e:
                    return {"ok": False, "error": str(e)}
                if plan is None:
                    return {"ok": False, "error": "未找到 dp_id：%s" % dp_id}
                terms = (plan.get("condition") or {}).get("terms") or []
                code = str((terms[0] or {}).get("code") or "") if terms else ""
                qmap = _quotes(ctx, codes=[code] if code else None)
                return {
                    "ok": True,
                    "dp_id": dp_id,
                    "ttl_days": plan.get("ttl_days"),
                    "expires_at": plan.get("expires_at"),
                    "entry": _describe(plan, qmap, ctx=ctx),
                }
            if action == "channels":
                ch = p.get("channels") or {}
                if not isinstance(ch, dict):
                    return {"ok": False, "error": "channels 须为对象"}
                if _is_replay_ctx(ctx):
                    ch = {**ch, "qq": False}
                try:
                    cur = STORE.set_channels(ch, ctx=ctx)
                except (STORE.AlertStoreLocked, PermissionError) as e:
                    return {"ok": False, "error": str(e)}
                return {"ok": True, "channels": cur}
            return {"ok": False, "error": "action 须为 add/remove/toggle/update_expiry/channels，收到 %r" % action}

    @router.get("/alert/decision_points")
    def alert_decision_points(date: Optional[str] = Query(
            default=None, description="YYYYMMDD，缺省=今天（自测/排障用）")) -> Dict[str, Any]:
        """决策点分区（只读）：今日计划 + 今日命中流水 + 评估器心跳 + 唤醒总开关。

        **不做二次判定**：命中次数/触发值全部取 `wake_events.jsonl` 原值，不重算条件。
        空态由 `present / count / state` 三个字段表达，前端不靠“没数据就算完”。
        """
        day = str(date or "").strip()
        if day and not DU.DAY8_RE.match(day):
            return {"ok": False, "error": "bad_date",
                    "detail": "date 须 YYYYMMDD，实际: %r" % day}
        if _is_replay_ctx(ctx):
            d8 = day or STORE.today8(ctx)
            iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:]}" if len(d8) == 8 else ""
            return {
                "ok": True,
                "sim_sealed": True,
                "now": STORE.now_str(ctx),
                "date": iso,
                "date8": d8,
                "is_today": True,
                "plan": {
                    "present": False, "reason": "not_generated", "file": "",
                    "trade_date": iso or None, "generated_at": None, "source": "sim:replay",
                    "count": 0, "items": [], "latest_plan_date": None,
                },
                "hits": {"count": 0, "timeline": [], "bad_lines": 0, "unplanned": []},
                "evaluator": {
                    "state": "UNKNOWN", "raw_status": "SIM_REPLAY", "pid": None,
                    "last_heartbeat": STORE.now_str(ctx), "heartbeat_age_s": 0, "stale": False,
                    "plan_path": None, "plan_path_matches_today": None,
                    "note": "回放态由时光机引擎按 1m 实时评估会话预警",
                },
                "switch": {
                    "enabled": True, "ok": True, "reason": "sim_replay_isolated",
                    "updated_at": STORE.now_str(ctx), "by": "sim", "path": None,
                },
                "caliber": {
                    "readonly": True,
                    "sources": {"plan": "sim:replay", "events": "sim:sandbox"},
                },
            }
        return DU.build(date8=day or None)

    @router.post("/alert/wake_switch")
    def alert_wake_switch(payload: Optional[dict] = Body(default=None)) -> Dict[str, Any]:
        """唤醒总开关（**本插件唯一的新增写操作**，2026-11-16 主人定）。

        关 = wake_eval 不再调 `wake_agent`（不叫醒夏天）；评估照常跑、事件照常落盘、
        alert 的 QQ 推送不受影响。

        **写必须走受控写通道**（2026-11-16 收口夏天提的契约缺口）：
        manifest `data.state: ["wake_switch"]` + `paths.WRITABLE_STATE` + `ctx.state_write()`，
        备份/原子替换/核心审计由 core 统一做；`common/wake_switch.py` 只管读取、口径与审计追加。
        路径写死在白名单里，不接受任何外部路径。
        """
        if _is_replay_ctx(ctx):
            return {
                "ok": False,
                "sim_sealed": True,
                "error": "回放态已隔离实盘唤醒开关，不会修改实盘配置或触发唤醒",
            }
        p = payload or {}
        if "enabled" not in p:
            return {"ok": False, "error": "缺 enabled（布尔）"}
        enabled = p.get("enabled")
        if not isinstance(enabled, bool):
            return {"ok": False, "error": "enabled 必须是布尔值，收到 %r" % (enabled,)}
        if ctx is None:
            return {"ok": False, "error": "无插件上下文（register(None) 不支持写）"}
        by = str(p.get("by") or "panel")
        prev = WAKE_SW.read_switch()
        try:
            doc = WAKE_SW.build_doc(enabled, by=by)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        try:
            ctx.state_write("wake_switch", doc)
        except PermissionError as e:
            return {"ok": False,
                    "error": "wake_switch 未登记可写（manifest.data.state / WRITABLE_STATE）：%s" % e}
        except (OSError, ValueError) as e:
            return {"ok": False, "error": "写开关失败：%s" % e}
        WAKE_SW.append_audit({"ts": doc["updated_at"], "enabled": enabled, "by": doc["by"],
                              "source": "alert_panel",
                              "prev_enabled": prev["enabled"], "prev_ok": prev["ok"],
                              "prev_reason": prev["reason"]}, ctx=ctx)
        return {"ok": True, "switch": WAKE_SW.read_switch()}

    @router.get("/alert/health")
    def alert_health() -> Dict[str, Any]:
        plans = STORE.read_doc(ctx=ctx).get("plans") or []
        enabled_codes = [str((p.get("condition") or {}).get("terms", [{}])[0].get("code") or "")
                         for p in plans if p.get("enabled") is not False]
        quotes, _ = _resolve_quotes(ctx, codes=[c for c in enabled_codes if c])
        uncovered = [c for c in enabled_codes if c and c not in quotes and c != "880008.SH"]
        return {"ok": True, "quote_count": len(quotes),
                "plans": len(plans), "uncovered": sorted(set(uncovered)),
                "notify": _notify_health(ctx)}

    return router
