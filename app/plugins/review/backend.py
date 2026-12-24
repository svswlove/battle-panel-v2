# -*- coding: utf-8 -*-
"""review 插件后端：/review.md（v6 + 纸面）、/review_six.json 与 /review_ledger.json。"""
from __future__ import annotations

import datetime as dt
import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from app.core import paths as core_paths
from app.core.contract import get_sim_context, is_replay, register_hook
from app.shared.plugin_kit import load_sibling_module

source, render, paper, review_six_mod, review_ledger_mod = (
    load_sibling_module(__file__, __package__ or "", "review", name)
    for name in ("source", "render", "paper", "review_six", "review_ledger")
)
PLUGIN_ID, TEXT_DIR_NAME = "review", "daily_review"
REVIEW_MD_KEYS = ("date", "file", "title", "html", "mtime_ns", "charts", "degraded", "error", "cache", "theme")
REVIEW_MD_PAPER_KEYS = ("paper", "masthead", "css", "footer")
_SEALED_TODAY = "当日复盘已封存，请推进至 15:00 并点击「破壁揭晓」解锁"
_SEALED_FUTURE = "未来复盘已封存，不可提前剧透"


class ReviewSealedError(Exception):
    def __init__(self, detail: str, *, as_of_date: str = "", reveal: bool = False) -> None:
        super().__init__(detail)
        self.detail, self.as_of_date, self.reveal = detail, as_of_date, reveal


def _norm_req_iso(raw: Optional[str]) -> str:
    s = str(raw or "").strip()
    d = "".join(ch for ch in s if ch.isdigit())
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else s


def _sim_replay_bounds(ctx: Any) -> tuple[bool, str, bool]:
    sim = getattr(ctx, "sim", None)
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        if not sim.is_replay():
            return False, "", True
        cur_fn = getattr(sim, "current", None) or getattr(sim, "get_sim_context", None)
        sc = cur_fn() if callable(cur_fn) else get_sim_context()
    elif is_replay():
        sc = get_sim_context()
    else:
        return False, "", True
    d8 = str(getattr(sc, "as_of_date", "") or "").strip()
    return True, (f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 and d8.isdigit() else ""), bool(getattr(sc, "reveal", False))


def _check_replay_date_or_raise(ctx: Any, date: Optional[str]) -> tuple[bool, Optional[str], bool]:
    in_replay, as_of_iso, reveal = _sim_replay_bounds(ctx)
    if not in_replay:
        return False, None, False
    if (req_iso := _norm_req_iso(date)) and (not as_of_iso or (not reveal and req_iso >= as_of_iso) or (reveal and req_iso > as_of_iso)):
        raise ReviewSealedError(_SEALED_TODAY if (as_of_iso and not reveal and req_iso == as_of_iso) else _SEALED_FUTURE, as_of_date=as_of_iso, reveal=reveal)
    return True, as_of_iso, (not reveal)


def _sealed_response(detail: str, *, as_of_date: str = "", reveal: bool = False) -> JSONResponse:
    return JSONResponse(status_code=423, content={"ok": False, "sealed": True, "as_of_date": as_of_date, "reveal": bool(reveal), "detail": detail})


def _review_md_guide(date: Optional[str] = None, why: Optional[str] = None) -> str:
    target = (core_paths.text_dir(TEXT_DIR_NAME) or (core_paths.SUMMER_DIR / "每日复盘")) / f"日复盘 {date or 'YYYY-MM-DD'}.md"
    return "\n".join(([f"原因：{why}"] if why else []) + [
        "缺文件：复盘 MD —— 文件名严格是「日复盘 YYYY-MM-DD.md」，日期就是复盘那天", f"放这里：{target}",
        "怎么生成：点击本卡「✨ AI 复盘 / 提示词」按钮（配置侧边栏 AI 接口可一键直出，无 API 可一键复制最新提示词与 battle-panel 契约给 Workbuddy 等 Agent 生成）；演示兜底可跑 python tools/seed_demo.py",
    ])


def _review_six_guide(date: Optional[str] = None) -> str:
    latest = review_six_mod.panel_dir() / "review_six_cells_latest.json"
    return "\n".join((f"缺产物：{latest}（面板优先读这份；按日的 review_six_cells_YYYYMMDD.json 也能读）",
                      f"怎么产：python tools/review_six_build.py --date {date or 'YYYY-MM-DD'}",
                      "没数据先看效果：python tools/seed_demo.py；只凑齐必需源的，加 --allow-degraded 降级生成"))


def list_review_dates(ctx: Any, *, force: bool = False) -> list[str]:
    in_replay, max_iso, strict_before = _check_replay_date_or_raise(ctx, None)
    try:
        review_dir = ctx.text_dir(TEXT_DIR_NAME)
    except (FileNotFoundError, PermissionError):
        return []
    return (source.list_dates(review_dir, force=force, max_date=max_iso, strict_before=strict_before)
            if in_replay else source.list_dates(review_dir, force=force))


def _pick_review_md(ctx: Any, date: Optional[str]) -> Any:
    in_replay, max_iso, strict_before = _check_replay_date_or_raise(ctx, date)
    try:
        review_dir = ctx.text_dir(TEXT_DIR_NAME)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=_review_md_guide(date, f"复盘 MD 目录不存在（{TEXT_DIR_NAME}）")) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"复盘 MD 目录未授权：{exc}") from exc
    pick = (source.pick_latest(date, review_dir, max_date=max_iso, strict_before=strict_before)
            if in_replay else source.pick_latest(date, review_dir))
    if pick is None:
        if in_replay and not date and strict_before:
            raise ReviewSealedError(_SEALED_TODAY, as_of_date=max_iso or "", reveal=False)
        raise HTTPException(status_code=404, detail=_review_md_guide(date, f"复盘 MD 缺失（{date or '最新交易日'}）"))
    return pick


def _base_md_payload(pick: Any, res: Dict[str, Any], theme: str) -> Dict[str, Any]:
    return {"date": pick.date, "file": os.path.basename(pick.path), "title": res.get("title"),
            "html": res.get("html"), "mtime_ns": pick.mtime_ns, "charts": res.get("charts") or {"swimlane": None, "track": None},
            "degraded": bool(res.get("degraded")), "error": res.get("error"), "cache": res.get("cache"), "theme": theme}


def build_review_md(ctx: Any, date: Optional[str] = None, theme: Optional[str] = None) -> Dict[str, Any]:
    pick = _pick_review_md(ctx, date)
    return _base_md_payload(pick, source.render_cached(pick, theme or "", render.render_review), theme or "")


def build_review_md_paper(ctx: Any, date: Optional[str] = None) -> Dict[str, Any]:
    pick = _pick_review_md(ctx, date)
    res = source.render_cached(pick, "paper", paper.render_paper, asset_paths=(paper._resolve_report_css_path(),))
    if res.get("css") is None and not res.get("degraded"):
        res = {**res, "html": None, "degraded": True, "error": res.get("error") or "纸面渲染结果缺 css 字段"}
    if res.get("html") is None and res.get("degraded"):
        raise HTTPException(status_code=502, detail=res.get("error") or "复盘渲染失败")
    return {**_base_md_payload(pick, res, "paper"), "paper": bool(res.get("paper")),
            "masthead": res.get("masthead"), "css": res.get("css"), "footer": res.get("footer")}


def register(ctx: Any) -> APIRouter:
    register_hook("review.invalidate_scan", source.invalidate_scan)
    router = APIRouter()

    @router.get("/review.md")
    def review_md(date: Optional[str] = Query(default=None), theme: Optional[str] = Query(default=None),
                  paper: int = Query(default=0), include_dates: int = Query(default=0),
                  refresh: int = Query(default=0)) -> Any:
        try:
            if refresh:
                source.invalidate_scan()
            out = build_review_md_paper(ctx, date) if paper else build_review_md(ctx, date, theme)
            return {**out, "dates": list_review_dates(ctx)} if include_dates else out
        except ReviewSealedError as exc:
            return _sealed_response(exc.detail, as_of_date=exc.as_of_date, reveal=exc.reveal)
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"复盘渲染失败：{e}") from e

    @router.get("/review_six.json")
    def review_six_json(date: Optional[str] = Query(default=None)) -> Any:
        try:
            return review_six_mod.load(date)
        except review_six_mod.ReviewSixSealedError as exc:
            return _sealed_response(exc.detail, as_of_date=exc.as_of_date, reveal=exc.reveal)
        except review_six_mod.ReviewSixError as exc:
            msg = str(exc)
            if ("没有" in msg and "产物" in msg) or "产物不存在" in msg:
                raise HTTPException(status_code=404, detail=f"{msg}\n{_review_six_guide(date)}") from exc
            raise HTTPException(status_code=500, detail=msg) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"date 参数不合法：{exc}") from exc

    @router.get("/review_ledger.json")
    def review_ledger_json(date: Optional[str] = Query(default=None), refresh: int = Query(default=0)) -> Any:
        if refresh:
            source.invalidate_scan()
        in_replay, max_iso, strict_before = _check_replay_date_or_raise(ctx, None)
        eff_date = date
        if in_replay:
            if not max_iso:
                eff_date = "1900-01-01"
            else:
                try:
                    max_dt = dt.date.fromisoformat(max_iso)
                    bound_iso = (max_dt - dt.timedelta(days=1)).isoformat() if strict_before else max_dt.isoformat()
                except ValueError:
                    bound_iso = "1900-01-01"
                req_iso = _norm_req_iso(date)
                eff_date = min(req_iso, bound_iso) if (req_iso and len(req_iso) == 10) else bound_iso
        return {**review_ledger_mod.load_summary(eff_date), "dates": list_review_dates(ctx, force=bool(refresh))}

    return router
