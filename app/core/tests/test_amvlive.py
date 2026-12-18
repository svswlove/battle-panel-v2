# -*- coding: utf-8 -*-
"""`data.amv_live` / `ctx.amv_live` / `app/core/amvlive.py` 契约与门面测试（2026-10-24）。

三件事必须锁住：

1. manifest 字段解析：默认 False、显式 true 生效、非布尔 → ContractError、`data` 未知键 → ContractError、
   `public()` 透出；未声明调 `ctx.amv_live` → PermissionError；
2. 门面行为：超时/异常/空快照 → None + `last_error()` 如实给原因，**失败也写缓存**（防连点打穿 QMT），
   盘中 25s / 盘外 300s 两档 TTL；
3. `sys.path` 临时插 / 整体还原（旧仓模块 import 期自己插的条目也要被清掉）。

铁律：**任何用例都不真连 QMT** —— 一律 monkeypatch `_import_target` 或把 `paths.WS` 指到 tmp 的假
`executor` 包；`stocks_snapshot` 恒为假函数。
"""
from __future__ import annotations

import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import amvlive, contract, paths  # noqa: E402
from app.core.contract import (  # noqa: E402
    ContractError,
    PluginContext,
    load_manifest,
    validate_manifest,
)
from app.plugins.feed_qmt import amv_live as drv, backend as feed_backend  # noqa: E402

SNAP = {
    "date": "2026-10-26",
    "asof": "2026-10-26 10:31:00",
    "state_date": "2026-10-23",
    "all_amv": 5.0e12,
    "base_all": 4.9e12,
    "stocks": {"600000": [1.0e9, 1.0e8, 1.1e8, 1.23, 4.0e8]},
}


# ---------------------------------------------------------------- 固件


def _manifest(flag: object = "absent", extra: dict | None = None) -> dict:
    data: dict = {"read": [], "panel": [], "write": []}
    if flag != "absent":
        data["amv_live"] = flag
    if extra:
        data.update(extra)
    return {
        "manifest_version": 1,
        "id": "amvprobe",
        "name": "实时 AMV 探针",
        "version": "0.0.1",
        "min_core_version": "0.1.0",
        "enabled": True,
        "kind": "domain",
        "backend": {"module": "backend", "entry": "register", "mount": "plugin"},
        "data": data,
    }


@pytest.fixture()
def pdir(tmp_path: Path) -> Path:
    d = tmp_path / "amvprobe"
    d.mkdir()
    return d


@pytest.fixture(autouse=True)
def _clean_state():
    """每个用例前后清门面缓存并注册 feed_qmt provider。"""
    saved = dict(contract._HOOKS)
    saved_ctx = drv._CTX
    ctx = PluginContext(load_manifest(paths.PLUGINS_DIR / "feed_qmt"))
    feed_backend.register(ctx)
    amvlive.reset_cache()
    try:
        yield
    finally:
        amvlive.reset_cache()
        drv.set_context(saved_ctx)
        contract._HOOKS.clear()
        contract._HOOKS.update(saved)


class FakeModule(types.SimpleNamespace):
    """假旧仓模块：只有 `stocks_snapshot`，调用次数记在 `calls` 里。"""

    def __init__(self, doc=None, exc=None, delay=0.0):
        self.calls = 0
        self._doc = doc
        self._exc = exc
        self._delay = delay
        super().__init__()

    def stocks_snapshot(self):
        self.calls += 1
        if self._delay:
            time.sleep(self._delay)
        if self._exc is not None:
            raise self._exc
        return self._doc


def _use_module(monkeypatch: pytest.MonkeyPatch, module) -> None:
    """把驱动的懒加载换成假模块（不碰真 `engine.executor.amv_live`、不碰 QMT）。"""
    monkeypatch.setattr(drv, "_import_target", lambda: module)


# ---------------------------------------------------------------- manifest 解析


def test_amv_live_defaults_false(pdir: Path) -> None:
    m = validate_manifest(_manifest(), pdir)
    assert m.amv_live is False
    assert m.public()["data"]["amv_live"] is False


def test_amv_live_true_parsed(pdir: Path) -> None:
    m = validate_manifest(_manifest(True), pdir)
    assert m.amv_live is True
    assert m.public()["data"]["amv_live"] is True


@pytest.mark.parametrize("bad", [1, 0, "true", "1", None, [], {}])
def test_amv_live_must_be_bool(pdir: Path, bad) -> None:
    """非布尔 → ContractError（不静默当 False/True）。对齐 data.feed / data.paper / data.ops_run。"""
    with pytest.raises(ContractError) as excinfo:
        validate_manifest(_manifest(bad), pdir)
    assert "data.amv_live" in str(excinfo.value)


def test_data_unknown_key_rejected(pdir: Path) -> None:
    """`data` 出现未知字段（如把 amv_live 拼错）→ 拒绝加载，不静默忽略。"""
    with pytest.raises(ContractError) as excinfo:
        validate_manifest(_manifest(extra={"amvlive": True}), pdir)
    assert "amvlive" in str(excinfo.value)


def test_public_data_keys_unchanged_for_other_plugins(pdir: Path) -> None:
    """新增键只增不改：已有键一个都不能少（旧前端/旧测试按名字取值）。"""
    keys = set(validate_manifest(_manifest(), pdir).public()["data"])
    for name in ("read", "panel", "json", "lib", "quotes", "feed", "paper",
                 "text", "ops_run", "amv_live", "write", "state", "misc"):
        assert name in keys, name


# ---------------------------------------------------------------- 白名单闸


def test_ctx_amv_live_permission(pdir: Path) -> None:
    """未声明 `data.amv_live` → PermissionError；声明 true → 拿到 core 模块句柄。"""
    denied = PluginContext(validate_manifest(_manifest(), pdir))
    with pytest.raises(PermissionError) as excinfo:
        _ = denied.amv_live
    assert "data.amv_live" in str(excinfo.value)

    allowed = PluginContext(validate_manifest(_manifest(True), pdir))
    assert allowed.amv_live is amvlive


def test_ctx_amv_live_is_module_handle_not_snapshot(pdir: Path) -> None:
    """门面返回**模块句柄**（`snapshot()` / `last_error()`），不是一次快照结果。

    理由：调用方要能先拿快照、失败后再取原因，一次调用回两个值会把「失败」和「没数据」搅在一起。
    """
    ctx = PluginContext(validate_manifest(_manifest(True), pdir))
    handle = ctx.amv_live
    assert callable(handle.snapshot) and callable(handle.last_error)


# ---------------------------------------------------------------- 门面行为


def test_snapshot_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = FakeModule(doc=SNAP)
    _use_module(monkeypatch, mod)
    assert amvlive.snapshot() == SNAP
    assert amvlive.last_error() is None
    assert mod.calls == 1


def test_snapshot_none_records_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """旧仓返回 None（QMT 未开 / 空快照）→ None + `last_error()=="empty"`（旧端同文案）。"""
    _use_module(monkeypatch, FakeModule(doc=None))
    assert amvlive.snapshot() is None
    assert amvlive.last_error() == "empty"


def test_snapshot_exception_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    """异常 → None + `"<ExcType>: <msg>"`，**不抛**（面板不能因为 QMT 挂了整卡 500）。"""
    _use_module(monkeypatch, FakeModule(exc=RuntimeError("qmt:connect-fail")))
    assert amvlive.snapshot() is None
    err = amvlive.last_error()
    assert err and err.startswith("RuntimeError:") and "qmt:connect-fail" in err


def test_snapshot_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """超时 → None + `"timeout"`；**不 kill** 后台线程（旧端同范式）。"""
    monkeypatch.setattr(drv, "JOIN_TIMEOUT_S", 0.05)
    _use_module(monkeypatch, FakeModule(doc=SNAP, delay=0.4))
    t0 = time.time()
    assert amvlive.snapshot() is None
    assert time.time() - t0 < 0.35, "join 上限必须真的生效，不能等慢线程跑完"
    assert amvlive.last_error() == "timeout"


def test_snapshot_bad_shape_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """形状不符（缺 date / stocks / all_amv）→ 当坏数据，不用半截 doc 充实时。"""
    for bad in ({"date": "2026-10-26"}, {"stocks": {}, "all_amv": 1.0},
                {"date": "2026-10-26", "stocks": [], "all_amv": 1.0},
                {"date": "2026-10-26", "stocks": {}, "all_amv": "1.0"}):
        amvlive.reset_cache()
        _use_module(monkeypatch, FakeModule(doc=bad))
        assert amvlive.snapshot() is None, bad
        assert amvlive.last_error() == "bad_snapshot", bad


def test_failure_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    """失败也进缓存：连点两次只打一次旧仓（防 QMT 未开时被面板连点打穿）。"""
    mod = FakeModule(exc=RuntimeError("boom"))
    _use_module(monkeypatch, mod)
    assert amvlive.snapshot() is None
    assert amvlive.snapshot() is None
    assert mod.calls == 1


def test_success_cached_within_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = FakeModule(doc=SNAP)
    _use_module(monkeypatch, mod)
    amvlive.snapshot()
    amvlive.snapshot()
    assert mod.calls == 1
    drv._STATE["ts"] = time.time() - 10_000.0
    amvlive.snapshot()
    assert mod.calls == 2


def test_ttl_two_tiers(monkeypatch: pytest.MonkeyPatch) -> None:
    """盘中 60s / 盘外 300s。"""
    assert drv.TTL_IN_SESSION == 60.0
    assert drv.TTL_OFF_SESSION == 300.0
    assert drv.JOIN_TIMEOUT_S == 6.0

    mod = FakeModule(doc=SNAP)
    _use_module(monkeypatch, mod)

    monkeypatch.setattr(drv, "in_session", lambda: True)
    amvlive.snapshot()
    drv._STATE["ts"] = time.time() - 70.0
    amvlive.snapshot()
    assert mod.calls == 2

    monkeypatch.setattr(drv, "in_session", lambda: False)
    drv._STATE["ts"] = time.time() - 30.0
    amvlive.snapshot()
    assert mod.calls == 2


def test_in_session_falls_back_to_weekday_window(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom() -> bool:
        raise RuntimeError("日历炸了")

    monkeypatch.setattr(drv, "_probe_in_session", _boom)
    assert isinstance(amvlive.in_session(), bool)

    monkeypatch.setattr(drv, "_fallback_in_session", lambda: True)
    monkeypatch.setattr(drv, "SESSION_TTL_S", 0.0)
    assert amvlive.in_session() is True

    monkeypatch.setattr(drv, "_fallback_in_session", lambda: False)
    assert amvlive.in_session() is False


def test_session_probe_timeout_uses_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.core import trade_clock as TC

    def _slow(*a, **kw):
        time.sleep(0.5)
        return True

    monkeypatch.setattr(TC, "in_continuous_session", _slow)
    monkeypatch.setattr(drv, "SESSION_PROBE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(drv, "_fallback_in_session", lambda: False)

    t0 = time.time()
    assert drv._probe_in_session() is False
    assert time.time() - t0 < 0.4


def test_session_probe_uses_calendar(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.core import trade_clock as TC

    monkeypatch.setattr(TC, "in_continuous_session", lambda *a, **kw: True)
    monkeypatch.setattr(drv, "_fallback_in_session", lambda: False)
    before = list(sys.path)
    assert drv._probe_in_session() is True
    assert sys.path == before


def test_sys_path_restored_after_import(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import importlib

    engine = tmp_path / "engine"
    (engine / "executor").mkdir(parents=True)
    (engine / "__init__.py").write_text("", encoding="utf-8")
    (engine / "executor" / "__init__.py").write_text("", encoding="utf-8")
    (engine / "executor" / "amv_live.py").write_text(
        "def stocks_snapshot():\n"
        "    return {'date': '2026-10-26', 'asof': 'x', 'all_amv': 1.0, 'stocks': {}}\n",
        encoding="utf-8")
    filtered = [p for p in sys.path if not (Path(p or ".") / "engine").is_dir()]
    monkeypatch.setattr(sys, "path", filtered)
    monkeypatch.setattr(paths, "WS", tmp_path)
    for name in list(sys.modules):
        if name in ("engine", "executor") or name.startswith(("engine.", "executor.")):
            monkeypatch.delitem(sys.modules, name, raising=False)
    importlib.invalidate_caches()

    before = list(sys.path)
    doc = amvlive.snapshot()
    assert doc and doc["date"] == "2026-10-26"
    assert sys.path == before
    assert str(engine) not in sys.path


def test_namespace_ws_engine_not_shadowed_by_venv_engine_pkg(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """回归：venv 下存在常规包 `engine/__init__.py`、而 `WS/engine` 无 `__init__.py` 时不得报 No module named 'engine.executor'。"""
    import importlib

    venv_root = tmp_path / "venv"
    (venv_root / "engine").mkdir(parents=True)
    (venv_root / "engine" / "__init__.py").write_text("SHADOW = True\n", encoding="utf-8")

    ws_root = tmp_path / "ws"
    (ws_root / "engine" / "executor").mkdir(parents=True)
    # 注意：故意不建 ws_root/engine/__init__.py，贴合真实 OH-WorkSpace/engine 目录结构
    (ws_root / "engine" / "executor" / "__init__.py").write_text("", encoding="utf-8")
    (ws_root / "engine" / "executor" / "amv_live.py").write_text(
        "def stocks_snapshot():\n"
        "    return {'date': '2026-12-18', 'asof': '2026-12-18 13:25:00', 'all_amv': 1.35e13, 'stocks': {'000001': [1,2,3,4,5]}}\n",
        encoding="utf-8",
    )

    filtered = [str(venv_root), *[p for p in sys.path if not (Path(p or ".") / "engine").is_dir()]]
    monkeypatch.setattr(sys, "path", filtered)
    monkeypatch.setattr(paths, "WS", ws_root)
    for name in list(sys.modules):
        if name in ("engine", "executor") or name.startswith(("engine.", "executor.")):
            monkeypatch.delitem(sys.modules, name, raising=False)
    importlib.invalidate_caches()
    # 预先导入干扰包 engine，确认不会劫持 executor.amv_live
    shadow_mod = importlib.import_module("engine")
    assert getattr(shadow_mod, "SHADOW", False) is True

    before = list(sys.path)
    doc = amvlive.snapshot()
    assert doc is not None and doc["date"] == "2026-12-18"
    assert amvlive.last_error() is None
    assert sys.path == before


def test_import_target_reports_import_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    filtered = [p for p in sys.path if not (Path(p or ".") / "engine").is_dir()]
    monkeypatch.setattr(sys, "path", filtered)
    monkeypatch.setattr(paths, "WS", tmp_path)
    for name in list(sys.modules):
        if name in ("engine", "executor") or name.startswith(("engine.", "executor.")):
            monkeypatch.delitem(sys.modules, name, raising=False)
    assert amvlive.snapshot() is None
    err = amvlive.last_error()
    assert err and "ModuleNotFoundError" in err


def test_concurrent_callers_use_stale_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = FakeModule(doc=SNAP)
    _use_module(monkeypatch, mod)
    drv._STATE["inflight"] = True
    drv._STATE["inflight_at"] = time.time()
    try:
        assert amvlive.snapshot() is None
        assert mod.calls == 0
    finally:
        drv._STATE["inflight"] = False


def test_snapshot_timeout_keeps_stale_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_module(monkeypatch, FakeModule(doc=SNAP))
    assert amvlive.snapshot() == SNAP
    drv._STATE["ts"] = time.time() - 10_000.0

    fresh = dict(SNAP, asof="2026-10-26 10:32:00")
    slow = FakeModule(doc=fresh, delay=0.5)
    _use_module(monkeypatch, slow)
    monkeypatch.setattr(drv, "JOIN_TIMEOUT_S", 0.05)

    t0 = time.time()
    assert amvlive.snapshot() is SNAP
    assert time.time() - t0 < 0.4
    assert amvlive.last_error() == "timeout"

    deadline = time.time() + 3.0
    while drv._STATE["inflight"] and time.time() < deadline:
        time.sleep(0.02)
    assert drv._STATE["inflight"] is False
    assert slow.calls == 1
    assert amvlive.snapshot() is fresh
    assert slow.calls == 1
    assert amvlive.last_error() is None


def test_timeout_does_not_stack_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = FakeModule(doc=SNAP, delay=0.4)
    _use_module(monkeypatch, mod)
    monkeypatch.setattr(drv, "JOIN_TIMEOUT_S", 0.05)
    assert amvlive.snapshot() is None
    assert mod.calls == 1
    assert amvlive.snapshot() is None
    assert mod.calls == 1
    deadline = time.time() + 3.0
    while drv._STATE["inflight"] and time.time() < deadline:
        time.sleep(0.02)
    assert amvlive.snapshot() == SNAP
    assert mod.calls == 1


def test_inflight_stale_released(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = FakeModule(doc=SNAP)
    _use_module(monkeypatch, mod)
    drv._STATE["inflight"] = True
    drv._STATE["inflight_at"] = time.time() - (drv.INFLIGHT_MAX_S + 1.0)
    assert amvlive.snapshot() == SNAP
    assert mod.calls == 1
