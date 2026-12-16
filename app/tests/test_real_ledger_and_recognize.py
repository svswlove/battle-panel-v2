# -*- coding: utf-8 -*-
"""端到端集成测试：识股贴标签、只读真实账本、K 线实盘买卖点合并、AI 识图防幻觉与 review report.css 本地回退。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.core import ai_service, paths, real_ledger, sim_clock, stock_extract
from app.core.main import create_app


_STRICT_TRADE_KEYS = {"mode", "side", "date", "t", "price", "qty", "amount", "name", "id"}


def _seed_isolated_ws(tmp_path: Path, monkeypatch) -> tuple[Path, Path, Path]:
    ws = tmp_path / "ws"
    data = ws / "data"
    panel = data / "panel"
    out = data / "panel_v2"
    panel.mkdir(parents=True)
    out.mkdir(parents=True)

    monkeypatch.setenv("PANEL_V2_WS", str(ws))
    monkeypatch.setenv("PANEL_V2_DATA_DIR", str(data))
    monkeypatch.setenv("PANEL_V2_OUT_DIR", str(out))

    # 写入受控名录（含 A 股与 ETF，绝不含幻觉代码）
    (data / "stock_names.json").write_text(
        json.dumps(
            {
                "names": {
                    "603175": "超颖电子",
                    "300750": "宁德时代",
                    "600519": "贵州茅台",
                    "000001": "平安银行",
                },
                "etfs": {
                    "510300": "沪深300ETF",
                    "588000": "科创50ETF",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (panel / "watchlist.json").write_text(
        json.dumps(
            {
                "groups": [
                    {"id": "stock_holdings", "name": "持仓", "kind": "stock", "order": -1},
                    {"id": "stock_default", "name": "自选", "kind": "stock", "order": 1},
                ],
                "items": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return ws, data, out


def _make_fake_paper_ctx():
    class _FakeBroker:
        def load_trades(self):
            return []

    class _FakePaper:
        broker = _FakeBroker()

        def account(self):
            return {"positions": {}}

        def wanted_codes(self):
            return []

    class _FakeFeed:
        def set_interest_provider(self, _fn):
            pass

        def ensure(self, _codes):
            pass

        def add_listener(self, _fn):
            pass

    class _FakeSim:
        def is_replay(self):
            return sim_clock.is_replay()

        def today(self):
            return sim_clock.get_sim_context().as_of_date or "20261214"

    class _FakeQuotes:
        def normalize(self, code):
            norm_ts, _c6 = stock_extract.normalize_ts_code(str(code or ""))
            return norm_ts or None

        def to_ts_code(self, code):
            return self.normalize(code)

    return SimpleNamespace(
        paper=_FakePaper(),
        feed=_FakeFeed(),
        quotes=_FakeQuotes(),
        sim=_FakeSim(),
        panel_json=lambda _name: None,
        json_read=lambda _name: None,
    )


def test_real_ledger_parse_text_tsv_and_ai_json(tmp_path: Path, monkeypatch) -> None:
    _seed_isolated_ws(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)

    with TestClient(app) as client:
        # 1) 大段含噪声文字：按顺序去重、识别 A 股与 ETF、剔除国债逆回购（888880 / 204001 / 131810）
        noisy_text = (
            "今日复盘关注：先看宁德时代，还有超颖电子(603175.SH)，"
            "顺便做了笔逆回购 204001 和 131810 以及 888880 不算股票；"
            "尾盘加了 510300 沪深300ETF，再次提醒 300750 宁德时代和 603175 别追高！"
        )
        r_txt = client.post("/api/real_ledger/parse", json={"text": noisy_text, "mode": "stocks"})
        assert r_txt.status_code == 200
        d_txt = r_txt.json()
        assert d_txt["ok"] is True
        code6s = [s["code6"] for s in d_txt["stocks"]]
        assert code6s == ["300750", "603175", "510300"]
        assert not any(stock_extract.is_repo_code(c) for c in code6s)

        # 2) 券商交割单 TSV：识别 BUY/SELL，自动跳过银证转账与利息归本
        tsv = (
            "成交日期\t成交时间\t证券代码\t证券名称\t买卖标志\t成交价格\t成交数量\t成交金额\n"
            "2026-12-10\t09:35:12\t603175\t超颖电子\t证券买入\t42.50\t1000\t42500.00\n"
            "2026-12-11\t10:00:00\t\t\t银证转账\t0\t0\t50000.00\n"
            "2026-12-11\t15:00:00\t\t\t利息归本\t0\t0\t12.34\n"
            "2026-12-14\t14:22:05\t603175\t超颖电子\t证券卖出\t45.00\t300\t13500.00\n"
        )
        r_tsv = client.post("/api/real_ledger/parse", json={"text": tsv, "mode": "auto"})
        assert r_tsv.status_code == 200
        d_tsv = r_tsv.json()
        assert d_tsv["ok"] is True
        assert len(d_tsv["trades"]) == 2
        assert [(t["date"], t["side"], t["code6"], t["qty"]) for t in d_tsv["trades"]] == [
            ("20261210", "BUY", "603175", 1000),
            ("20261214", "SELL", "603175", 300),
        ]

        # 3) 外部 AI JSON 块解析
        ai_json_block = (
            "已识别截图，结构化结果如下：\n"
            "```json\n"
            + json.dumps(
                {
                    "positions": [
                        {"code": "300750.SZ", "name": "宁德时代", "qty": 200, "cost_price": 248.6}
                    ],
                    "trades": [
                        {
                            "date": "20261212",
                            "time": "10:15",
                            "code": "300750.SZ",
                            "name": "宁德时代",
                            "side": "BUY",
                            "price": 248.6,
                            "qty": 200,
                            "amount": 49720.0,
                        }
                    ],
                },
                ensure_ascii=False,
            )
            + "\n```"
        )
        r_js = client.post("/api/real_ledger/parse", json={"text": ai_json_block, "mode": "auto"})
        assert r_js.status_code == 200
        d_js = r_js.json()
        assert d_js["ok"] is True
        assert len(d_js["positions"]) == 1
        assert d_js["positions"][0]["code"] == "300750.SZ"
        assert len(d_js["trades"]) == 1
        assert d_js["trades"][0]["side"] == "BUY"


def test_real_ledger_import_idempotent_isolated_and_syncs_holdings(tmp_path: Path, monkeypatch) -> None:
    _ws, data, out = _seed_isolated_ws(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)

    payload = {
        "positions": [
            {"code": "603175.SH", "name": "超颖电子", "qty": 700, "cost_price": 42.50},
        ],
        "trades": [
            {
                "date": "20261210",
                "time": "09:35",
                "code": "603175.SH",
                "name": "超颖电子",
                "side": "BUY",
                "price": 42.50,
                "qty": 1000,
                "amount": 42500.0,
            },
            {
                "date": "20261214",
                "time": "14:22",
                "code": "603175.SH",
                "name": "超颖电子",
                "side": "SELL",
                "price": 45.00,
                "qty": 300,
                "amount": 13500.0,
            },
        ],
        "sync_holdings": True,
    }

    with TestClient(app) as client:
        r1 = client.post("/api/real_ledger/import", json=payload)
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["ok"] is True
        assert d1["read_only_for_trading"] is True
        assert d1["added_trades"] == 2
        assert d1["skipped_trades"] == 0
        assert d1["synced_holdings"] >= 1

        # 确认写入 <OUT_DIR>/real_ledger/ledger.json 且绝不触碰 paper/
        ledger_file = out / "real_ledger" / "ledger.json"
        assert ledger_file.is_file()
        disk = json.loads(ledger_file.read_text(encoding="utf-8"))
        assert disk["read_only_for_trading"] is True
        assert not (out / "paper").exists()

        # 幂等去重：重复导入同一批交割单
        r2 = client.post("/api/real_ledger/import", json=payload)
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["added_trades"] == 0
        assert d2["skipped_trades"] == 2
        assert d2["counts"]["trades"] == 2

        # 自动同步持仓到 watchlist.json 的 stock_holdings（「持仓」）分组
        wl = json.loads((data / "panel" / "watchlist.json").read_text(encoding="utf-8"))
        g_ids = {g["id"]: g["name"] for g in wl["groups"]}
        assert g_ids.get("stock_holdings") == "持仓"
        hold_codes = [it["code"] for it in wl["items"] if it.get("group") == "stock_holdings"]
        assert "603175.SH" in hold_codes

        # GET /api/real_ledger 只读返回
        rg = client.get("/api/real_ledger")
        assert rg.status_code == 200
        dg = rg.json()
        assert dg["read_only_for_trading"] is True
        assert dg["counts"]["positions"] == 1
        assert dg["counts"]["trades"] == 2
        assert "real-ledger-import.md" in dg["agent_import_prompt"]


def test_trades_endpoint_merges_real_ledger_and_blocks_replay_future_leak(tmp_path: Path, monkeypatch) -> None:
    _seed_isolated_ws(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)

    # 挂载 paper 插件路由（使用完全隔离的 fake ctx，零触碰生产 paper 账本）
    from app.plugins.paper import backend as paper_backend

    app.include_router(paper_backend.register(_make_fake_paper_ctx()), prefix="/api")

    # 写入两条不同日期的真实账本交割单（20261210 与 20261214）+ 持仓成本
    real_ledger.import_ledger(
        {
            "positions": [{"code": "603175.SH", "name": "超颖电子", "qty": 700, "cost_price": 42.5}],
            "trades": [
                {
                    "date": "20261210",
                    "time": "09:35",
                    "code": "603175.SH",
                    "name": "超颖电子",
                    "side": "BUY",
                    "price": 42.5,
                    "qty": 1000,
                    "amount": 42500.0,
                },
                {
                    "date": "20261214",
                    "time": "14:22",
                    "code": "603175.SH",
                    "name": "超颖电子",
                    "side": "SELL",
                    "price": 45.0,
                    "qty": 300,
                    "amount": 13500.0,
                },
            ],
            "sync_holdings": False,
        }
    )

    with TestClient(app) as client:
        # 正常态（today=20261214）：合并返回两条 mode="real" 交割单 + cost.live
        r_live = client.get("/api/trades/603175.SH?days=365")
        assert r_live.status_code == 200
        d_live = r_live.json()
        assert d_live["cost"]["live"] == 42.5
        real_pts = [p for p in d_live["points"] if p.get("mode") == "real"]
        assert len(real_pts) == 2
        for pt in real_pts:
            assert set(pt.keys()) == _STRICT_TRADE_KEYS
        assert [p["date"] for p in real_pts] == ["20261210", "20261214"]

        # 时光机回放态（as_of_date=20261212）：严禁泄漏未来日期 20261214 的交割单
        tok = sim_clock.set_sim_context(
            sim_clock.SimContext(mode="replay", as_of_date="20261212", as_of_time="14:00:00")
        )
        try:
            r_rep = client.get("/api/trades/603175.SH?days=365")
            assert r_rep.status_code == 200
            d_rep = r_rep.json()
            dates = [p["date"] for p in d_rep["points"] if p.get("mode") == "real"]
            assert dates == ["20261210"]
            assert "20261214" not in dates
        finally:
            sim_clock.reset_sim_context(tok)


def test_real_ledger_batch_watchlist(tmp_path: Path, monkeypatch) -> None:
    _ws, data, _out = _seed_isolated_ws(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)

    with TestClient(app) as client:
        r1 = client.post(
            "/api/real_ledger/batch_watchlist",
            json={
                "group": "stock_holdings",
                "items": [
                    {"code": "603175.SH", "name": "超颖电子"},
                    {"code": "300750.SZ", "name": "宁德时代"},
                ],
            },
        )
        assert r1.status_code == 200
        assert r1.json()["ok"] is True
        assert r1.json()["added"] == 2
        assert r1.json()["group"] == "stock_holdings"

        r2 = client.post(
            "/api/real_ledger/batch_watchlist",
            json={
                "group": "stock_default",
                "items": [{"code": "510300.SH", "name": "沪深300ETF"}],
            },
        )
        assert r2.status_code == 200
        assert r2.json()["added"] == 1
        assert r2.json()["group"] == "stock_default"

    wl = json.loads((data / "panel" / "watchlist.json").read_text(encoding="utf-8"))
    by_code = {it["code"]: it["group"] for it in wl["items"]}
    assert by_code["603175.SH"] == "stock_holdings"
    assert by_code["300750.SZ"] == "stock_holdings"
    assert by_code["510300.SH"] == "stock_default"


def test_ai_recognize_cleans_hallucinated_codes(tmp_path: Path, monkeypatch) -> None:
    _seed_isolated_ws(tmp_path, monkeypatch)
    ai_service.save_config(
        {
            "provider": "openai",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "api_key": "sk-test-vision-key",
        }
    )

    fake_ai_reply = json.dumps(
        {
            "stocks": [
                {"code": "603175.SH", "name": "超颖电子"},
                {"code": "699999.SH", "name": "幻觉科技"},
                {"code": "204001.SH", "name": "GC001"},
            ],
            "positions": [
                {"code": "300750.SZ", "name": "宁德时代", "qty": 100, "cost_price": 250.0},
                {"code": "688999.SH", "name": "不存在股票", "qty": 500, "cost_price": 10.0},
            ],
            "trades": [
                {
                    "date": "20261214",
                    "time": "09:40",
                    "code": "603175.SH",
                    "name": "超颖电子",
                    "side": "BUY",
                    "price": 42.5,
                    "qty": 1000,
                    "amount": 42500.0,
                },
                {
                    "date": "20261214",
                    "time": "09:41",
                    "code": "699999.SH",
                    "name": "幻觉科技",
                    "side": "BUY",
                    "price": 12.0,
                    "qty": 100,
                    "amount": 1200.0,
                },
            ],
        },
        ensure_ascii=False,
    )

    captured = {}

    def _fake_chat(messages, **kw):
        captured["messages"] = messages
        return {"ok": True, "model": "gpt-4o-mini", "content": fake_ai_reply, "latency_ms": 88}

    monkeypatch.setattr(ai_service, "chat_completion", _fake_chat)

    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    tiny_png_data_url = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    with TestClient(app) as client:
        r = client.post(
            "/api/ai/recognize",
            json={"text": "识别这张持仓截图", "image_data_url": tiny_png_data_url, "mode": "auto"},
        )
        assert r.status_code == 200
        d = r.json()
        assert d["ok"] is True
        stock_codes = {s["code6"] for s in d["stocks"]}
        assert stock_codes == {"603175", "300750"}
        assert "699999" not in stock_codes
        assert "204001" not in stock_codes
        assert [p["code6"] for p in d["positions"]] == ["300750"]
        assert [t["code6"] for t in d["trades"]] == ["603175"]
        # 确认多模态 image_url 块正确传递给 chat_completion
        user_content = captured["messages"][1]["content"]
        assert isinstance(user_content, list)
        assert any(part.get("type") == "image_url" for part in user_content)


def test_review_paper_fallback_report_css_without_hanako(tmp_path: Path, monkeypatch) -> None:
    from app.plugins.review import paper as review_paper

    missing_hanako_css = str(tmp_path / "no_hanako" / ".hanako" / "skills" / "report-builder" / "report.css")
    monkeypatch.setattr(review_paper, "REPORT_CSS_PATH", missing_hanako_css)
    monkeypatch.setattr(review_paper, "_DEFAULT_REPORT_CSS_PATH", missing_hanako_css)
    review_paper.reset_css_cache()
    try:
        resolved = review_paper._resolve_report_css_path()
        assert os.path.normcase(os.path.abspath(resolved)) == os.path.normcase(
            os.path.abspath(review_paper._LOCAL_REPORT_CSS_PATH)
        )
        assert os.path.isfile(resolved)
        scoped_css = review_paper._paper_scope_css()
        assert isinstance(scoped_css, str) and len(scoped_css.strip()) > 100
        assert review_paper._PAPER_SCOPE in scoped_css
    finally:
        review_paper.reset_css_cache()


def test_trade_clock_selection_mmdd_0900_rule() -> None:
    import datetime as dt
    from app.core import trade_clock

    # 周一 08:00（交易日 09:00 前）→ 上周五 20261211 / 1211
    assert trade_clock.selection_date8(dt.datetime(2026, 12, 14, 8, 0)) == "20261211"
    assert trade_clock.selection_mmdd(dt.datetime(2026, 12, 14, 8, 0)) == "1211"
    # 周一 09:00（交易日 09:00 起）→ 当日 20261214 / 1214
    assert trade_clock.selection_date8(dt.datetime(2026, 12, 14, 9, 0)) == "20261214"
    assert trade_clock.selection_mmdd(dt.datetime(2026, 12, 14, 9, 0)) == "1214"
    # 周六 14:00（非交易日）→ 最近交易日周五 20261211 / 1211
    assert trade_clock.selection_date8(dt.datetime(2026, 12, 12, 14, 0)) == "20261211"


def test_real_ledger_local_ocr_and_non_exclusive_groups(tmp_path: Path, monkeypatch) -> None:
    import base64
    import io
    from app.core import local_ocr

    _ws, data, _out = _seed_isolated_ws(tmp_path, monkeypatch)
    # 预置两个自建分组用于测试三类非互斥 + 自建组唯一互斥
    wl_path = data / "panel" / "watchlist.json"
    wl_doc = json.loads(wl_path.read_text(encoding="utf-8"))
    wl_doc["groups"].extend([
        {"id": "g_alpha", "name": "趋势", "kind": "stock", "order": 2},
        {"id": "g_beta", "name": "追踪", "kind": "stock", "order": 3},
    ])
    wl_path.write_text(json.dumps(wl_doc, ensure_ascii=False), encoding="utf-8")

    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    with TestClient(app) as client:
        if local_ocr.is_available():
            from PIL import Image, ImageDraw, ImageFont

            # 构造一张清晰白底黑字的股票代码测试图（零 AI Key 场景验证本地离线 OCR）
            img = Image.new("RGB", (320, 120), color=(255, 255, 255))
            draw = ImageDraw.Draw(img)
            font = None
            for fp in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\arial.ttf"):
                if os.path.isfile(fp):
                    font = ImageFont.truetype(fp, 28)
                    break
            draw.text((20, 20), "603175  300750", fill=(0, 0, 0), font=font)
            draw.text((20, 68), "600519", fill=(0, 0, 0), font=font)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

            r_ocr = client.post(
                "/api/real_ledger/parse",
                json={"text": "", "image_data_url": data_url, "mode": "stocks"},
            )
            assert r_ocr.status_code == 200
            d_ocr = r_ocr.json()
            assert d_ocr["ok"] is True
            assert d_ocr["ocr_used"] is True
            assert len(d_ocr["today_mmdd"]) == 4 and d_ocr["today_mmdd"].isdigit()
            got_c6s = {s["code6"] for s in d_ocr["stocks"]}
            assert {"603175", "300750", "600519"} <= got_c6s

        # 三类非互斥：先入「趋势」，再入「持仓」，再入「选股」→ 三类全保留
        client.post("/api/real_ledger/batch_watchlist", json={"group": "g_alpha", "items": [{"code": "603175.SH", "name": "超颖电子"}]})
        client.post("/api/real_ledger/batch_watchlist", json={"group": "stock_holdings", "items": [{"code": "603175.SH", "name": "超颖电子"}]})
        r_mm = client.post("/api/real_ledger/batch_watchlist", json={"auto_mmdd": True, "items": [{"code": "603175.SH", "name": "超颖电子"}]}).json()
        mm_gid = r_mm["group"]

        # 再入「追踪」→ 仅替换「趋势」，持仓与选股不受影响
        client.post("/api/real_ledger/batch_watchlist", json={"group": "g_beta", "items": [{"code": "603175.SH", "name": "超颖电子"}]})
        saved = json.loads(wl_path.read_text(encoding="utf-8"))
        hit = next(x for x in saved["items"] if x["code"] == "603175.SH")
        assert set(hit["groups"]) == {"stock_holdings", "g_beta", mm_gid}
        assert "g_alpha" not in hit["groups"]
