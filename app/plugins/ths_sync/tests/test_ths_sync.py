# -*- coding: utf-8 -*-
"""ths_sync 独立插件隔离单测（零 create_app）：三方对比引擎、防误删熔断、只读持仓、协议编解码与状态机。"""
from __future__ import annotations

import base64, contextlib, json
from datetime import date
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from app.core.contract import validate_manifest
from app.plugins.ths_sync import backend, state_store, sync_engine
from tools.ths_sync import local_xml, proto


def test_manifest_valid() -> None:
    pdir = Path(__file__).resolve().parents[1]
    raw = json.loads((pdir / "plugin.json").read_text(encoding="utf-8"))
    m = validate_manifest(raw, pdir)
    assert m.id == "ths_sync"
    assert m.kind == "extension"
    assert "watchlist" in m.panel_read and "watchlist" in m.panel_write
    assert "ops_runner" in m.subprocesses


def test_market_code_roundtrip() -> None:
    cases = [
        ("600519.SH", ("600519", "17")),
        ("688981.SH", ("688981", "18")),
        ("510300.SH", ("510300", "20")),
        ("000001.SZ", ("000001", "33")),
        ("300750.SZ", ("300750", "38")),
        ("159852.SZ", ("159852", "36")),
        ("920010.BJ", ("920010", "71")),
        ("01810.HK", ("HK1810", "55")),
        ("NVDA.US", ("NVDA", "61")),
    ]
    for pc, expected in cases:
        mapped = proto.map_cloud_entry(pc)
        assert mapped == expected
        assert proto.cloud_entry_to_panel_code(mapped[0], mapped[1]) == pc


def test_pure_stdlib_rsa_matches_cryptography() -> None:
    rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
    serialization = pytest.importorskip("cryptography.hazmat.primitives.serialization")
    padding = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.padding")
    priv = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    pub_pem = priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")
    ct = proto.rsa_encrypt(pub_pem, "ths_sync_test")
    assert priv.decrypt(base64.b64decode(ct), padding.PKCS1v15()).decode("utf-8") == "ths_sync_test"


def test_reconcile_first_sync_merges_without_loss() -> None:
    r = sync_engine.reconcile_group(None, ["000001.SZ", "600519.SH"], ["600519.SH", "300750.SZ"], mode="two_way")
    assert not r.needs_confirm
    assert r.final_codes == ["000001.SZ", "600519.SH", "300750.SZ"]
    assert r.panel_add == ["300750.SZ"]
    assert r.remote_add == ["000001.SZ"]


def test_reconcile_two_way_remote_delete_propagates_to_panel() -> None:
    base = ["000001.SZ", "600519.SH", "300750.SZ"]
    panel = ["000001.SZ", "600519.SH", "300750.SZ", "002439.SZ"]  # 面板新加 002439
    remote = ["000001.SZ", "300750.SZ"]  # 同花顺删了 600519
    r = sync_engine.reconcile_group(base, panel, remote, mode="two_way")
    assert not r.needs_confirm
    assert r.panel_remove == ["600519.SH"]
    assert r.remote_add == ["002439.SZ"]
    assert r.final_codes == ["000001.SZ", "300750.SZ", "002439.SZ"]


def test_reconcile_breaker_prevents_accidental_wipe() -> None:
    base = ["000001.SZ", "600519.SH", "300750.SZ"]
    r = sync_engine.reconcile_group(base, base, [], mode="two_way")
    assert r.needs_confirm is True
    assert r.pending_removals == base
    assert r.panel_changed is False

    r_force = sync_engine.reconcile_group(base, base, [], mode="two_way", force_delete=True)
    assert not r_force.needs_confirm
    assert r_force.final_codes == [] and r_force.panel_remove == base


def test_reconcile_holdings_pull_only_never_writes_remote() -> None:
    r = sync_engine.reconcile_group(["000001.SZ", "600519.SH"], ["000001.SZ", "600519.SH"], ["000001.SZ", "300750.SZ"], mode="pull_only")
    assert r.remote_changed is False
    assert r.panel_add == ["300750.SZ"]
    assert r.panel_remove == ["600519.SH"]
    assert r.final_codes == ["000001.SZ", "300750.SZ"]


def test_local_xml_create_replace_append_preserves_crlf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_xml.paths, "OUT_DIR", tmp_path / "out")
    xml = tmp_path / "blockstockV3.xml"
    xml.write_text('<hevo version="5024" sort_list="23,">\r\n  <Block name="观察" id="35" IsLock="false">\r\n    <security market="USZA" code="000559" />\r\n  </Block>\r\n</hevo>\r\n', encoding="utf-8", newline="")
    r1 = local_xml.push_local_xml("1216", ["002439.SZ", "510300.SH"], strategy="replace", xml_path=xml, running_checker=lambda: False)
    assert r1["ok"] is True and r1["created_group"] is True
    raw = xml.read_bytes()
    assert b"\r\n" in raw
    root = ET.fromstring(raw.decode("utf-8"))
    assert root.attrib["sort_list"].startswith("24,23,")


class _FakeCtx:
    def __init__(self, tmp_path: Path, wl: dict[str, Any], remote_groups: list[dict[str, Any]]) -> None:
        self.tmp_path = tmp_path
        self.wl = wl
        self.remote_groups = remote_groups
        self.outputs: dict[str, Any] = {}
        self.remote_applied: list[dict[str, Any]] = []
        self.sim = type("_Sim", (), {"is_replay": staticmethod(lambda: False)})()

    def panel_json(self, name: str) -> dict[str, Any]:
        return json.loads(json.dumps(self.wl))

    def panel_write(self, name: str, payload: dict[str, Any]) -> Path:
        self.wl = payload
        return self.tmp_path / "watchlist.json"

    @contextlib.contextmanager
    def panel_lock(self, name: str):
        yield ""

    def json_read(self, name: str) -> dict[str, Any]:
        return {"300750.SZ": "宁德时代", "002439.SZ": "启明星辰", "600519.SH": "贵州茅台"}

    def output_read(self, pid: str, name: str, default: Any = None) -> Any:
        return json.loads(json.dumps(self.outputs[name])) if name in self.outputs else default

    def output_write(self, name: str, payload: Any) -> Path:
        self.outputs[name] = json.loads(json.dumps(payload))
        return self.tmp_path / f"{name}.json"

    def data_write_text(self, rel: str, content: str) -> Path:
        p = self.tmp_path / rel
        p.write_text(content, encoding="utf-8")
        return p

    def run_subprocess(self, name: str, args: list[str], timeout_s: float = 30.0) -> dict[str, Any]:
        sub = args[1]
        if sub == "remote_groups":
            res = {"ok": True, "version": "10", "groups": self.remote_groups}
        elif sub == "apply_remote":
            body = json.loads(Path(args[2]).read_text(encoding="utf-8"))
            self.remote_applied.extend(body.get("updates") or [])
            res = {"ok": True, "applied": body.get("updates") or []}
        elif sub == "delete_mmdd":
            body = json.loads(Path(args[2]).read_text(encoding="utf-8"))
            names = list(body.get("names") or [])
            self.deleted_mmdd = getattr(self, "deleted_mmdd", []) + names
            res = {"ok": True, "deleted": names, "skipped": []}
        else:
            res = {"ok": True, "logged_in": True, "browser_available": True, "local_ths_available": False}
        return {"ok": True, "timed_out": False, "stdout": "__OPS_RUNNER_JSON__:" + json.dumps({"ok": True, "result": res}), "stderr": ""}


def test_backend_end_to_end_two_way_and_holdings(tmp_path: Path) -> None:
    wl = {
        "groups": [
            {"id": "stock_holdings", "name": "持仓", "kind": "stock"},
            {"id": "g_obs", "name": "观察", "kind": "stock"},
        ],
        "items": [
            {"kind": "stock", "code": "002439.SZ", "name": "启明星辰", "order": 0, "group": "g_obs", "groups": ["g_obs"]},
            {"kind": "stock", "code": "600519.SH", "name": "贵州茅台", "order": 1, "group": "g_obs", "groups": ["g_obs"]},
        ],
    }
    remote = [
        {"id": "0_1", "name": "观察", "type": "0", "is_dynamic": False, "codes": ["002439.SZ", "300750.SZ"]},
        {"id": "0_2", "name": "持仓", "type": "0", "is_dynamic": False, "codes": ["600519.SH"]},
    ]
    ctx = _FakeCtx(tmp_path, wl, remote)
    # 默认纯手动
    st0 = state_store.load_state(ctx)
    assert st0["auto_sync"] is False

    # 勾选 观察 + 持仓只读拉取
    backend.build_save_config(ctx, {"groups": {"g_obs": {"enabled": True}}, "holdings_pull": {"enabled": True, "remote_name": "持仓"}})
    res1 = backend.build_sync(ctx, {})
    assert res1["ok"] is True and res1["panel_changed"] is True
    # 首次同步 观察 合并为 3 只，持仓只读拉入 600519.SH
    codes_obs = [x["code"] for x in ctx.wl["items"] if "g_obs" in x["groups"]]
    assert set(codes_obs) == {"002439.SZ", "600519.SH", "300750.SZ"}
    codes_hold = [x["code"] for x in ctx.wl["items"] if "stock_holdings" in x["groups"]]
    assert codes_hold == ["600519.SH"]
    # 持仓绝不反向写同花顺
    assert [u["name"] for u in ctx.remote_applied] == ["观察"]

    # 第二轮：同花顺在 观察 删掉了 002439.SZ → 面板自动跟着删掉！
    ctx.remote_applied.clear()
    ctx.remote_groups[0]["codes"] = ["600519.SH", "300750.SZ"]
    res2 = backend.build_sync(ctx, {})
    assert res2["ok"] is True and res2["panel_changed"] is True
    codes_obs_after = [x["code"] for x in ctx.wl["items"] if "g_obs" in x["groups"]]
    assert set(codes_obs_after) == {"600519.SH", "300750.SZ"}


def test_mmdd_cross_year_selection_and_expiry() -> None:
    # 跨年场景：今天 2027-01-03，0102 必须比 1230/1231 新
    jan3 = date(2027, 1, 3)
    groups = [
        {"id": "g1", "name": "1229", "kind": "stock"},
        {"id": "g2", "name": "1231", "kind": "stock"},
        {"id": "g3", "name": "0102", "kind": "stock"},
        {"id": "g4", "name": "观察", "kind": "stock"},
    ]
    latest = sync_engine.select_latest_mmdd(groups, today=jan3)
    assert latest is not None and latest["name"] == "0102"

    # 云端保留最近 2 期：保留 0102、1231；清理 1229、1225；绝不触碰 观察/趋势/ETF
    expired = sync_engine.find_expired_mmdd(["观察", "趋势", "ETF", "1225", "1229", "1231", "0102"], "0102", keep_count=2, today=jan3)
    assert expired == ["1229", "1225"]
    assert sync_engine.find_expired_mmdd(["1225", "1229", "1231", "0102"], "0102", keep_count=0, today=jan3) == []


def test_backend_daily_selection_pushes_latest_and_prunes_old(tmp_path: Path) -> None:
    wl = {
        "groups": [
            {"id": "g_obs", "name": "观察", "kind": "stock"},
            {"id": "sel_1214", "name": "1214", "kind": "stock"},
            {"id": "sel_1215", "name": "1215", "kind": "stock"},
            {"id": "sel_1216", "name": "1216", "kind": "stock"},
        ],
        "items": [
            {"kind": "stock", "code": "002439.SZ", "name": "启明星辰", "order": 0, "group": "sel_1216", "groups": ["sel_1216"]},
            {"kind": "stock", "code": "600519.SH", "name": "贵州茅台", "order": 0, "group": "sel_1215", "groups": ["sel_1215"]},
        ],
    }
    remote = [
        {"id": "0_1", "name": "观察", "type": "0", "is_dynamic": False, "codes": ["600519.SH"]},
        {"id": "0_2", "name": "1119", "type": "0", "is_dynamic": False, "codes": ["000001.SZ"]},
        {"id": "0_3", "name": "1211", "type": "0", "is_dynamic": False, "codes": ["000001.SZ"]},
        {"id": "0_4", "name": "1215", "type": "0", "is_dynamic": False, "codes": ["600519.SH"]},
    ]
    ctx = _FakeCtx(tmp_path, wl, remote)
    backend.build_save_config(ctx, {"daily_selection": {"enabled": True, "keep_count": 2}})
    res = backend.build_sync(ctx, {})
    assert res["ok"] is True
    # 只推最新一期 1216
    assert [u["name"] for u in ctx.remote_applied] == ["1216"]
    # 保留 1216 + 1215，自动清理 1211 + 1119，绝不碰「观察」
    assert set(res["deleted_mmdd"]) == {"1211", "1119"}
    assert "观察" not in res["deleted_mmdd"]

