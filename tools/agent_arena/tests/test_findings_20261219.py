# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_findings_20261219.py · 小乔实测问题清单（A1~A2, B1~B6, B8, C1~C3）回归测试。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from tools.agent_arena import blind_mask as bm
from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.service import ArenaService, RESUME_TOKEN_BUDGET
from tools.agent_arena.storage import ArenaStorage


def _build_findings_mock_panel() -> tuple[PanelClient, dict[str, Any]]:
    st: dict[str, Any] = {
        "replays": {},
        "universes": {},
        "start_bodies": [],
        "mainline_sealed": True,
        "sector_tick": 0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if path == "/api/p/sim/replay/windows":
            return httpx.Response(200, json={
                "ok": True,
                "windows": {"full_fidelity": {"available": True, "start": "20261120", "end": "20261217"}},
                "presets": [{"id": "ff_ice_rebound", "title": "近端冰点情绪修复", "start_date": "20261120", "campaign_days": 2}],
            })
        if method == "POST" and path == "/api/p/sim/replay/start":
            st["start_bodies"].append(body)
            uid = f"tm_find_{len(st['replays']) + 1}"
            cash = float(body["initial_cash"])
            sess = {
                "uid": uid, "session_id": uid, "name": body.get("name") or "盲测战役",
                "start_date": body["start_date"], "trade_date": body["start_date"], "as_of_date": body["start_date"],
                "sim_time": "08:30:00", "as_of_time": "08:30:00", "day_index": 1, "campaign_days": int(body.get("campaign_days") or 2),
                "phase": "premarket", "phase_label": "盘前晨读", "revealed": False, "can_next_day": False,
                "equity": cash, "cash": cash, "market_value": 0.0, "return_pct": 0.0, "day_pnl_pct": 0.0, "position_count": 0,
                "watchlist": [{"code": "300308.SZ", "name": "中际旭创", "last": 408.0, "pct": 0.0}],
            }
            st["replays"][uid] = sess
            st["universes"][uid] = {
                "uid": uid, "name": sess["name"], "mode": "tm_campaign",
                "trade_date": body["start_date"], "initial_cash": cash, "cash": cash,
                "frozen_cash": 0.0, "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": [],
            }
            return httpx.Response(200, json={"ok": True, "session": sess, "universe": st["universes"][uid]})

        if method == "POST" and path == "/api/p/sim/replay/step":
            uid = body["session_id"]
            sess = st["replays"][uid]
            sess["sim_time"] = sess["as_of_time"] = body.get("target_time") or "09:45:00"
            sess["phase"], sess["phase_label"] = "intraday", "盘中推演"
            st["sector_tick"] += 1
            return httpx.Response(200, json={"ok": True, "session": sess, "events": [], "triggered_alerts": [], "triggered_news": []})

        if method == "POST" and path == "/api/p/sim/replay/reveal":
            uid = body["session_id"]
            sess = st["replays"][uid]
            sess["sim_time"] = sess["as_of_time"] = "15:00:00"
            sess["revealed"] = True
            sess["can_next_day"] = sess["day_index"] < sess["campaign_days"]
            init_c = float(st["universes"][uid]["initial_cash"])
            eq = round(init_c + 1200.0 * sess["day_index"], 2)
            sess["equity"] = eq
            st["universes"][uid]["cash"] = eq
            pm_md = (
                f"# 🔪 毒舌纪律手术刀复盘单 · {sess['name']}\n\n"
                f"- **模式 / 日期**：`tm_campaign` / `{sess['trade_date']}`\n"
                f"- **总收益 / 净值**：`+0.40%`（净值 `{eq:.2f}` / 初始 `{init_c:.2f}`）\n"
                f"- **最大回撤 / 近似 Sharpe / 总费用**：`0.20%` / `1.50` / `25.50` 元\n\n"
                f"| 类别 | 回合数 | 胜率 | 累计盈亏(元) | 平均收益率 | 平均 R |\n"
                f"|---|---:|---:|---:|---:|---:|\n"
                f"| ✅ 计划合规 | 1 | 100.00% | +1200.00 | 0.40% | 1.20R |\n\n"
                f"> 🩺 **危险的“违纪赚钱”（`+1200.00` 元）**：中际旭创 11月20日 放量。\n\n"
                f"| 300308.SZ 中际旭创 | 20261120→{sess['trade_date']} | 0.40% | 1.20R |\n"
            )
            rev = {
                "trade_date": sess["trade_date"],
                "left_pane": {
                    "day_pnl": 1200.0, "day_pnl_pct": round(1200.0 / init_c * 100.0, 2),
                    "violation_count": 0, "discipline_clean": True, "tilt_score": 0.0,
                    "postmortem_markdown": pm_md,
                    "today_executions": [{"trade_date": "20261120", "ts_code": "300308.SZ", "name": "中际旭创", "price": 408.0, "amount": 40800.0}],
                },
                "right_pane": {"daily_review": "11月20日 中际旭创领涨通信板块"},
            }
            return httpx.Response(200, json={"ok": True, "session": sess, "reveal": rev})

        if method == "POST" and path == "/api/p/sim/replay/next_day":
            uid = body["session_id"]
            sess = st["replays"][uid]
            sess["day_index"] += 1
            sess["trade_date"] = sess["as_of_date"] = "20261123"
            sess["sim_time"] = sess["as_of_time"] = "08:30:00"
            sess["revealed"] = False
            sess["can_next_day"] = False
            st["universes"][uid]["trade_date"] = "20261123"
            return httpx.Response(200, json={"ok": True, "session": sess, "roll_result": {"unlocked": 1, "unlocked_codes": ["300308.SZ"]}})

        if method == "POST" and path == "/api/p/sim/replay/stop":
            sid = body.get("session_id")
            return httpx.Response(200, json={"ok": True, "stopped_uid": f"tm_20261120_{sid}", "active": False})

        if path == "/api/p/amv/summary":
            return httpx.Response(200, json={
                "trade_date": "2026-11-23", "asof": "2026-11-23 09:45:00", "phase": "MORNING",
                "amv": 1.3e13, "amv_pct": 0.85, "regime": {"state": "修复"},
                "position_cap": {"final_pct": 50}, "breadth": {"up": 3400, "down": 1500},
            })
        if path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"ok": True, "asof": "20261120", "score": 22.0, "stage": "冰点", "is_live": False, "live_phase": "CLOSE"})
        if path == "/api/panic":
            return httpx.Response(200, json={"ok": True, "asof": "2026-11-23 09:45:00", "value": 38.0, "state": "常态", "series": [{"date": "20261120", "value": 18.0}]})
        if path == "/api/p/sector/mainline":
            if st["mainline_sealed"]:
                return httpx.Response(200, json={"available": False, "sim_sealed": True, "reason": "回放态已封存", "asof": "", "amv_regime": {}, "sectors": []})
            return httpx.Response(200, json={"available": True, "asof": "2026-11-23", "amv_regime": {"state": "进攻"}, "sectors": [{"code": "881129.TI", "name": "通信设备", "grade": "S", "mainline_score": 91.0}]})
        if path == "/api/p/sector/rank":
            tick = st["sector_tick"]
            return httpx.Response(200, json={
                "date": "2026-11-20", "real_pct_live": tick > 0, "real_pct_date": "2026-11-23" if tick > 0 else None,
                "live_phase": "intraday" if tick > 0 else "",
                "rows": [{"code": "881129.TI", "name": "通信设备", "rank": 1, "amv_pct": 1.2 + tick * 0.8, "real_pct": 0.9 + tick * 0.5, "diverge": 0.3 + tick * 0.3}],
            })
        if path in ("/api/p/news/list", "/api/p/news/latest"):
            return httpx.Response(200, json={
                "ok": True,
                "rows": [
                    {
                        "uid": "em:202611200810112233", "source_ts": 1795133400,
                        "trade_date": "20261120", "time": "08:10",
                        "title_show": "财联社11月20日早间新闻精选：中际旭创获大单",
                        "codes": ["300308.SZ"], "names": ["中际旭创"],
                    },
                    {
                        "uid": "cls:202611200820998877", "source_ts": 1795134000,
                        "trade_date": "20261120", "time": "08:20",
                        "title_show": "2026年11月23日股东会预告与11月22号路演汇总",
                        "codes": [], "names": [],
                    },
                    {
                        "uid": "cls:202611231900998877", "source_ts": 1795393200,
                        "trade_date": "20261123", "time": "19:00",
                        "title_show": "未来盘后剧透：算力订单超200亿元",
                        "codes": [], "names": [],
                    },
                ],
            })
        if path.startswith("/api/p/kline/bars/"):
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "bars": [{"date": "20261119", "close": 400.0}, {"date": "20261120", "close": 408.0}]})
        if path.startswith("/api/p/kline/quote5/"):
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "ok": True, "last": 408.0, "pre_close": 400.0, "change_pct": 2.0, "limit_up": 480.0, "limit_down": 320.0, "quote_time": "09:45:00", "asks": [{"price": 408.1, "vol": 50}], "bids": [{"price": 407.9, "vol": 50}], "fresh": True})
        if path.startswith("/api/f10_brief/"):
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "pe_ttm": 28.0, "pb_mrq": 5.2})
        if path.startswith("/api/p/kline/volume_profile/"):
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "asof": "2026-11-20", "total_v": 1000, "buckets": [1]})
        if method == "POST" and path == "/api/p/sim/universes":
            uid = body["uid"]
            st["universes"][uid] = {"uid": uid, "name": body.get("name"), "mode": "live_paper", "initial_cash": 100000.0, "cash": 100000.0, "frozen_cash": 0.0, "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": []}
            return httpx.Response(200, json={"ok": True, "universe": st["universes"][uid]})
        if method == "GET" and path.startswith("/api/p/sim/universe/"):
            uid = path.split("/api/p/sim/universe/", 1)[1]
            uni = st["universes"].get(uid)
            if uni is None:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={
                "ok": True, "universe": uni, "positions_list": [],
                "executions": [
                    {"exec_id": "e1", "ts_code": "300308.SZ", "side": "BUY", "qty": 100, "price": 408.0},
                    {"exec_id": "e2", "ts_code": "300308.SZ", "side": "SELL", "qty": 100, "price": 420.0},
                ],
                "decisions": [],
                "summary": {"equity": uni["cash"], "total_return_pct": 0.8, "trade_count": 1, "roundtrip_count": 1, "fill_count": 2},
            })
        if method == "POST" and path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": body.get("ts_code"), "last": 408.0, "limit_up": 480.0, "limit_down": 320.0, "fresh": True}})
        if method == "POST" and path.startswith("/api/p/sim/universe/") and path.endswith("/order"):
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "needs_confirm": False, "execution": {"ts_code": body["ts_code"], "side": body["side"], "qty": body.get("qty") or 100, "price": body.get("price") or 408.0}, "order": {"order_id": "ord_1"}})
        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    client = PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=0.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )
    return client, st


def test_findings_a1_self_risk_contract_c1_position_pct_and_c3_idempotent_resume(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, _ = _build_findings_mock_panel()
    svc = ArenaService(storage, auth, panel)

    _, tok = auth.create_seat("cat01", "小乔出击", style_profile="balanced")
    # A1: 开局自报契约（单票 50% / 总仓 95% / 1R 10%）
    ck = svc.arena_checkin(tok, risk_contract={"max_single_pct": 50.0, "max_total_pct": 95.0, "max_1r_pct": 10.0})
    assert ck["style_rules"]["position_sizing_mode"] == "self_contract"
    assert ck["style_rules"]["max_single_position_pct"] == 50.0
    assert ck["style_rules"]["self_risk_contract"]["max_total_position_pct"] == 95.0

    # C1: 误传百分比 position_pct=20 直接 400 invalid_position_pct，绝不静默夹成满仓
    svc.get_stock_brief(tok, ts_code="300308.SZ")
    with pytest.raises(ArenaValidationError) as exc_pct:
        svc.place_order(
            tok, session_epoch=1, ts_code="300308.SZ", side="BUY", position_pct=20,
            price=408.0, stop_loss_1r=380.0, horizon="1-3d", thesis="龙头分歧转一致低吸确认",
            rejected_candidates=[{"ts_code": "000001.SZ", "reason": "弹性不足放弃"}],
        )
    assert exc_pct.value.status_code == 400 and exc_pct.value.error_code == "invalid_position_pct"

    # A1: 在自报 50% 单票契约内买 42% 仓位（高于默认 balanced 30%），零 STYLE_REF 警告、零违纪
    ord_ok = svc.place_order(
        tok, session_epoch=1, ts_code="300308.SZ", side="BUY", position_pct=0.42,
        price=408.0, stop_loss_1r=380.0, horizon="1-3d", thesis="龙头分歧转一致按自报契约重仓",
        rejected_candidates=[{"ts_code": "000001.SZ", "reason": "弹性不足放弃"}],
    )
    assert ord_ok["ok"] is True
    assert not any("SINGLE_CAP" in w for w in ord_ok["warnings"])

    # 超出自己立下的 50% 单票契约（买 60%）-> 提示 SELF_CONTRACT_SINGLE_CAP（言行一致性提醒）
    ord_over_self = svc.place_order(
        tok, session_epoch=1, ts_code="300308.SZ", side="BUY", position_pct=0.60,
        price=408.0, stop_loss_1r=380.0, horizon="1-3d", thesis="测试越过自报契约触发言行一致性标记",
        rejected_candidates=[{"ts_code": "000001.SZ", "reason": "弹性不足放弃"}],
    )
    assert any(w.startswith("SELF_CONTRACT_SINGLE_CAP:") for w in ord_over_self["warnings"])

    # C3: 同会话传 current_epoch=1 幂等重读状态，不自废当前 epoch
    same_res = svc.arena_resume(tok, current_epoch=1)
    assert same_res["session_epoch"] == 1
    assert same_res["epoch_bumped"] is False
    assert same_res["token_estimate"] <= RESUME_TOKEN_BUDGET

    # 跨新会话不传 current_epoch -> 正常 +1 并给出明确 epoch_notice
    new_res = svc.arena_resume(tok)
    assert new_res["session_epoch"] == 2
    assert new_res["epoch_bumped"] is True
    assert "session_epoch=2" in new_res["epoch_notice"]


def test_findings_a2_c2_b1_b2_b3_b4_b5_b6_b8_blind_and_replay_consistency(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _build_findings_mock_panel()
    svc = ArenaService(storage, auth, panel)

    _, tok = auth.create_seat("cat01", "小乔出击")
    svc.arena_checkin(tok)

    # S5 减法红线：战役最少 2 个交易日（自然走完 A 股 T+1 次日卖点闭环，禁止 1 日战役）
    with pytest.raises(ArenaValidationError) as exc_days:
        svc.replay_start(tok, session_epoch=1, start_date="20261120", campaign_days=1, initial_cash=100000.0, blind_mode=True)
    assert exc_days.value.status_code == 400 and exc_days.value.error_code == "invalid_campaign_days"

    # S5 减法红线：彻底删除盲测 price_scale 与本金虚增（10 万保持真实 100,000，股价保持真实 408.0 元，仅脱敏日期与标的代号）
    started = svc.replay_start(tok, session_epoch=1, preset_id="ff_ice_rebound", initial_cash=100000.0, blind_mode=True)
    eff_cash = started["effective_initial_cash"]
    assert eff_cash == pytest.approx(100000.0, abs=0.05)
    assert eff_cash == pytest.approx(started["session"]["equity"], abs=0.05)
    stk_a_px = float(started["session"]["watchlist"][0]["last"])
    assert stk_a_px == pytest.approx(408.0, abs=0.05)
    assert started["session"]["watchlist"][0]["code"].startswith("STK-")
    assert "300308" not in json.dumps(started["session"]["watchlist"], ensure_ascii=False)

    # B8: 盘前/盘中未收盘直接调 replay_next_day -> 400 trading_day_not_closed
    svc.replay_step(tok, session_epoch=1, target_time="09:45:00")
    with pytest.raises(ArenaValidationError) as exc_nd:
        svc.replay_next_day(tok, session_epoch=1)
    assert exc_nd.value.status_code == 400 and exc_nd.value.error_code == "trading_day_not_closed"

    # B5 & B6: get_market_overview 标记昨收情绪钟；get_sector_leaders 在 mainline 封存时回填 amv_regime 与 rank_top_fallback
    ov = svc.get_market_overview(tok)
    assert ov["latest"]["emotion_is_prev_close"] is True
    assert ov["latest"]["intraday_breadth_mood"] == "普涨修复"

    sec = svc.get_sector_leaders(tok)
    assert sec["latest"]["amv_regime"] == "修复"
    assert sec["latest"]["top_mainline"] is not None
    assert sec["latest"]["top_mainline"]["source"] == "rank_top_fallback"

    # B1 & B3: 中文日期（11月20日 / 2026年11月23日 / 11月22号）、新闻 uid 与 Unix source_ts 全脱敏且保持升序，同时未来日快讯被硬截断
    news_res = svc.get_news_brief(tok)
    items = news_res["news"]["items"]
    assert len(items) == 2
    raw_dump = json.dumps(news_res, ensure_ascii=False)
    for leaked in ("11月20日", "11月23日", "11月22号", "20261120", "20261123", "1795133400", "1795134000", "1795393200", "未来盘后剧透", "中际旭创"):
        assert leaked not in raw_dump
    assert all(str(it["uid"]).startswith("nws_") for it in items)
    assert items[0]["source_ts"] < items[1]["source_ts"]

    # B4: 第 1 日 reveal 的 postmortem_markdown 金额已按同比例缩放，与 session.equity 一致
    rev1 = svc.replay_reveal(tok, session_epoch=1)
    pm1 = rev1["reveal"]["left_pane"]["postmortem_markdown"]
    assert f"初始 `{eff_cash:.2f}`" in pm1
    assert f"净值 `{rev1['session']['equity']:.2f}`" in pm1
    assert "11月20日" not in pm1 and "20261120" not in pm1

    # B2 & B4: 推进到 Day-002 并终日揭晓 + 结束归档：
    # 1) Day-001 的历史成交记录保持 Day-001，绝不被覆盖成 Day-002；
    # 2) 终日 reveal 与 stop 的 session.equity / day_reports / final_summary 金额口径全部统一缩放，同时附解罩表
    nxt = svc.replay_next_day(tok, session_epoch=1)
    assert nxt["session"]["trade_date"] == "Day-002"

    rev2 = svc.replay_reveal(tok, session_epoch=1)
    assert rev2["blind_locked_until_finish"] is False
    assert "blind_reveal_map" in rev2
    hist_exec_td = rev2["reveal"]["left_pane"]["today_executions"][0]["trade_date"]
    assert hist_exec_td == "Day-001"
    assert rev2["day_reports"][0]["equity"] == pytest.approx(rev1["session"]["equity"], abs=0.05)
    assert rev2["day_reports"][1]["equity"] == pytest.approx(rev2["session"]["equity"], abs=0.05)

    stopped = svc.replay_stop(tok, session_epoch=1)
    assert stopped["stopped_uid"] == f"tm_20261120_{started['replay_uid']}"
    assert stopped["final_summary"]["final_equity"] == pytest.approx(rev2["session"]["equity"], abs=0.05)
    assert stopped["final_summary"]["roundtrip_count"] == 1
    assert stopped["final_summary"]["fill_count"] == 2
    saved_camp = storage.get_replay_campaign("cat01", started["replay_uid"])
    assert saved_camp is not None
    assert float(saved_camp["blind_spec"]["price_scale"]) == 1.0
    assert float(saved_camp["final_summary"]["final_equity"]) == pytest.approx(stopped["final_summary"]["final_equity"], abs=0.05)
