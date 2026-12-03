# -*- coding: utf-8 -*-
"""daxiao 插件后端：只读托管生成脚本的产物 + 新鲜度元信息。

分工（与 valuation 插件同一条思路）：

| 事 | 谁做 | 位置 |
|---|---|---|
| 取数 + 四分支计算 + 产物落盘 | `tools/jzz_build.py`（唯一取数口） | 项目 tools/ |
| 托管产物、报新鲜度 | **本模块**（只读 JSON，不取数、不算指标） | 这里 |
| 展示与手改单元格重算 | `frontend.js` | 这里 |

为什么后端不取数：8810 是常驻进程，插件连行情源会带来 N 套超时/重试/降级；
本插件的产物是日频快照，由脚本跑完落盘，页面只读最新一份（与 valuation 的托管方式一致）。

拆装：删 `app/plugins/daxiao/` + `tools/jzz_build.py` + `data/panel_v2/daxiao/`，
再删 `app/web/shell.js` NAV 里 `daxiao::daxiao.main` 一行。core 零改动。
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter
from fastapi.responses import JSONResponse

#: 生成脚本写的产物名（同目录另有 hist/ 日期化留档与 cache/ 缓存）
ARTIFACT = "daxiao_latest.json"
#: 产物缺失时的提示（唯一更新方式）
REFRESH_HINT = "收盘链 daxiao_obs 步骤（tools/daxiao/jzz_build.py）生成；约 15–18 分钟，含 eltdx 全量取数；当天重跑走缓存约 1 分钟"

#: 进程内缓存：产物 2MB 级，按 (mtime_ns, size) 失效
_CACHE: Dict[str, Any] = {"key": None, "doc": None}


def _path(ctx) -> Path:
    base = Path(ctx.data_dir)
    path = base / ARTIFACT
    if not path.is_file():
        legacy = base / "latest.json"  # 兼容旧产物名
        if legacy.is_file():
            return legacy
    return path


def load_artifact(ctx) -> Optional[Dict[str, Any]]:
    """读最新产物；不存在返回 None。结构不对抛 ValueError（由调用方转成提示，不 500）。"""
    path = _path(ctx)
    if not path.is_file():
        return None
    st = path.stat()
    key: Tuple[str, int, int] = (str(path), st.st_mtime_ns, st.st_size)
    if _CACHE["key"] != key:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or doc.get("schema") != 1:
            raise ValueError("latest.json 结构不符（schema != 1）")
        _CACHE["key"] = key
        _CACHE["doc"] = doc
    return _CACHE["doc"]


def _d8(s: Optional[str]) -> Optional[str]:
    """把 '2026-11-20' / '2026-11-20 16:14' 归一成 '20261120'；不合法返回 None。"""
    if not s:
        return None
    t = str(s).strip()[:10].replace("-", "")
    return t if len(t) == 8 and t.isdigit() else None


def _gap_days(a: Optional[str], b: Optional[str]) -> Optional[int]:
    da, db = _d8(a), _d8(b)
    if not da or not db:
        return None
    try:
        return (datetime.strptime(db, "%Y%m%d") - datetime.strptime(da, "%Y%m%d")).days
    except ValueError:
        return None


def _branch_meta(as_of: Optional[str], expected: Optional[str], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    a8 = _d8(as_of)
    out: Dict[str, Any] = {
        "as_of": as_of,
        "as_of8": a8,
        "expected8": expected,
        "stale": bool(a8 and expected and a8 < expected),
        "gap_days": _gap_days(as_of, expected),
    }
    if extra:
        out.update(extra)
    return out


def build_meta(ctx) -> Dict[str, Any]:
    """产物元信息 + 四个分支各自的数据日与滞后判断。

    `stale=true` 的判据：分支数据日 < 该看的交易日（`ctx.trade_clock.expected_data_date8()`）。
    分支持自己的 as_of，不用产物生成时间冒充数据时间。
    """
    path = _path(ctx)
    try:
        expected = ctx.trade_clock.expected_data_date8()
    except Exception:  # noqa: BLE001 - 时钟不可用不应让整页挂掉
        expected = None

    if not path.is_file():
        return {
            "ok": True,
            "available": False,
            "expected8": expected,
            "file": ARTIFACT,
            "dir": str(path.parent),
            "reason": REFRESH_HINT,
        }
    try:
        doc = load_artifact(ctx)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {"ok": False, "available": False, "expected8": expected, "reason": "%s: %s" % (type(exc).__name__, exc)}
    assert doc is not None
    st = path.stat()
    age = max(0, int(time.time() - st.st_mtime))
    b1 = doc.get("branch1") or {}
    b2 = doc.get("branch2") or {}
    b3 = doc.get("branch3") or {}
    b4 = doc.get("branch4") or {}
    macro = doc.get("macro") or {}
    div_as_of = b3.get("div_as_of")
    return {
        "ok": True,
        "available": True,
        "file": ARTIFACT,
        "dir": str(path.parent),
        "generated_at": doc.get("generated_at"),
        "mtime": int(st.st_mtime),
        "mtime_text": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "size": int(st.st_size),
        "age_seconds": age,
        "expected8": expected,
        "macro": {
            "as_of": macro.get("as_of"),
            "updated": macro.get("updated"),
            "count": macro.get("count", len(macro.get("indicators") or [])),
            "source": macro.get("source") or "国家统计局 (data.stats.gov.cn)",
            "stale_cache": bool(macro.get("stale_cache")),
        },
        "branches": {
            "branch1": _branch_meta(b1.get("as_of"), expected, {
                "label": "底部区间看板",
                "source": "东财沪深300日线 + 中证 PE（2012 起）",
                "pe_as_of": b1.get("pe_as_of"),
                "pe_stale": bool(b1.get("pe_stale")),
                "pe_gap_days": _gap_days(b1.get("pe_as_of"), b1.get("as_of")),
                "data_note": ("点位日 %s，PE 数据日 %s；中证当日 PE 未发布"
                              % (b1.get("as_of"), b1.get("pe_as_of")) if b1.get("pe_stale") else None),
            }),
            "branch2": _branch_meta(b2.get("as_of"), expected, {
                "label": "指数相对位置",
                "source": "中证指数 + 深市指数日线/估值序列",
                "pe_as_of": b2.get("pe_as_of"),
                "source_note": b2.get("source_note"),
                "reason": "source_not_published" if b2.get("source_note") else None,
            }),
            "branch3": _branch_meta(b3.get("as_of") or b3.get("quote_date"), expected, {
                "label": "全市场好股票",
                "source": "腾讯行情 + eltdx PE/PB 5Y + eltdx 分红 TTM",
                "div_as_of": div_as_of,
                "div_gap_days": _gap_days(div_as_of, expected),
                "div_stale": bool(div_as_of and expected and (_gap_days(div_as_of, expected) or 0) > 7),
                "value_window": b3.get("value_window"),
                "value_as_of": b3.get("value_as_of"),
                "value_errors": b3.get("value_errors"),
                "count": b3.get("count"),
            }),
            "branch4": _branch_meta(b4.get("as_of"), expected, {
                "label": "股票评分卡",
                "source": "腾讯行情 + eltdx（PE/PB 5Y / 财报 / 分红 / 银行专项）+ 本地库",
                "report_latest": b4.get("report_latest"),
                "report_max": b4.get("report_max"),
                "count": b4.get("count"),
            }),
        },
    }


def register(ctx) -> APIRouter:
    router = APIRouter()

    @router.get("/latest")
    def latest():
        """四分支产物原样返回。没产物 → 200 + 可读提示（页面显示"还没生成"，不红屏）。"""
        try:
            doc = load_artifact(ctx)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            return JSONResponse({"ok": False, "available": False,
                                 "reason": "产物不可读：%s: %s" % (type(exc).__name__, exc),
                                 "hint": REFRESH_HINT})
        if doc is None:
            return JSONResponse({"ok": False, "available": False, "reason": "还没有产物", "hint": REFRESH_HINT})
        return JSONResponse(doc, headers={"Cache-Control": "no-cache, must-revalidate"})

    @router.get("/meta")
    def meta() -> Dict[str, Any]:
        """新鲜度：产物时间 + 四个分支各自的数据日 / 是否落后于应看交易日。"""
        return build_meta(ctx)

    return router
