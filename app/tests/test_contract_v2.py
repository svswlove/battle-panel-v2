# -*- coding: utf-8 -*-
"""批 3a 契约扩权测试：自有输出写、受控子进程、depends 拓扑与环检测、manifest.nav。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import main as core_main  # noqa: E402
from app.core import paths  # noqa: E402
from app.core.contract import (  # noqa: E402
    CORE_VERSION,
    ContractError,
    PluginContext,
    get_hook,
    load_manifest,
    register_hook,
    resolve_plugin_order,
    validate_manifest,
)


def _base_manifest(pid: str, **extra) -> dict:
    doc = {
        "manifest_version": 1,
        "id": pid,
        "name": f"插件 {pid}",
        "version": "0.1.0",
        "min_core_version": CORE_VERSION,
        "enabled": True,
        "kind": "domain",
        "backend": {"module": "backend", "entry": "register", "timeout_ms": 5000, "permissions": []},
        "frontend": {"module": "frontend.js", "cards": [{"id": f"{pid}.main", "title": pid, "slot": "main", "order": 100}]},
        "data": {"read": [], "panel": [], "json": [], "lib": [], "write": []},
        "config": {},
        "depends": [],
    }
    for k, v in extra.items():
        if k == "data" and isinstance(v, dict):
            doc["data"].update(v)
        else:
            doc[k] = v
    return doc


def _write_plugin(base: Path, pid: str, **manifest_extra) -> Path:
    pdir = base / pid
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "plugin.json").write_text(
        json.dumps(_base_manifest(pid, **manifest_extra), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (pdir / "backend.py").write_text(
        "from fastapi import APIRouter\n"
        "def register(ctx):\n"
        "    r = APIRouter()\n"
        "    @r.get('/ping')\n"
        "    def ping():\n"
        "        return {'id': ctx.id}\n"
        "    return r\n",
        encoding="utf-8",
    )
    (pdir / "frontend.js").write_text("export function mount() {}\n", encoding="utf-8")
    return pdir


def test_output_write_and_data_write_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path / "out")
    m = validate_manifest(_base_manifest("alpha"), tmp_path / "alpha")
    ctx = PluginContext(m)

    p_json = ctx.output_write("series", {"ok": True, "rows": [1, 2]})
    assert p_json == paths.OUT_DIR / "alpha" / "series.json"
    assert json.loads(p_json.read_text(encoding="utf-8")) == {"ok": True, "rows": [1, 2]}
    assert ctx.output_read("alpha", "series") == {"ok": True, "rows": [1, 2]}
    assert not list(p_json.parent.glob("*.tmp"))

    with pytest.raises(ValueError):
        ctx.output_write("../escape", {"x": 1})
    with pytest.raises(ValueError):
        ctx.output_write("bad", "not_dict_or_list")  # type: ignore[arg-type]

    p_txt = ctx.data_write_text("sub/notes.txt", "hello\nworld")
    assert p_txt == (paths.OUT_DIR / "alpha" / "sub" / "notes.txt").resolve()
    assert p_txt.read_text(encoding="utf-8") == "hello\nworld"

    for bad in ("", "../outside.txt", "sub/../../x.txt", "/abs.txt", "a\x00b"):
        with pytest.raises(ValueError):
            ctx.data_write_text(bad, "x")


def test_output_read_enforces_depends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path / "out")
    prod = PluginContext(validate_manifest(_base_manifest("prod"), tmp_path / "prod"))
    prod.output_write("daily", {"v": 42})

    cons_ok = PluginContext(validate_manifest(_base_manifest("cons_ok", depends=["prod"]), tmp_path / "cons_ok"))
    cons_no = PluginContext(validate_manifest(_base_manifest("cons_no"), tmp_path / "cons_no"))

    assert cons_ok.output_read("prod", "daily") == {"v": 42}
    with pytest.raises(PermissionError):
        cons_no.output_read("prod", "daily")


def test_run_subprocess_whitelist_timeout_and_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path / "out")
    script = tmp_path / "echo_tool.py"
    script.write_text(
        "import sys, time\n"
        "mode = sys.argv[1] if len(sys.argv) > 1 else 'ok'\n"
        "if mode == 'slow':\n"
        "    time.sleep(2.0)\n"
        "print('OUT:' + mode)\n"
        "sys.exit(3 if mode == 'fail' else 0)\n",
        encoding="utf-8",
    )
    monkeypatch.setitem(
        paths.ALLOWED_SUBPROCESSES,
        "demo_echo",
        paths.SubprocessSpec(cmd=(sys.executable, str(script)), timeout_s=5.0),
    )

    with pytest.raises(ContractError):
        validate_manifest(_base_manifest("bad", data={"subprocesses": ["not_in_whitelist"]}), tmp_path / "bad")

    m_ok = validate_manifest(_base_manifest("runner", data={"subprocesses": ["demo_echo"]}), tmp_path / "runner")
    ctx_ok = PluginContext(m_ok)

    res = ctx_ok.run_subprocess("demo_echo", ["hello"])
    assert res["ok"] is True
    assert res["returncode"] == 0
    assert "OUT:hello" in res["stdout"]
    assert res["timed_out"] is False

    res_fail = ctx_ok.run_subprocess("demo_echo", ["fail"])
    assert res_fail["ok"] is False
    assert res_fail["returncode"] == 3

    res_to = ctx_ok.run_subprocess("demo_echo", ["slow"], timeout_s=0.2)
    assert res_to["ok"] is False
    assert res_to["timed_out"] is True

    log_file = paths.OUT_DIR / "logs" / "subprocess.log"
    assert log_file.is_file()
    assert "plugin=runner\tname=demo_echo" in log_file.read_text(encoding="utf-8")

    ctx_no = PluginContext(validate_manifest(_base_manifest("no_perm"), tmp_path / "no_perm"))
    with pytest.raises(PermissionError):
        ctx_no.run_subprocess("demo_echo")


def test_depends_validation_toposort_and_cycle_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path / "out")
    with pytest.raises(ContractError):
        validate_manifest(_base_manifest("self_dep", depends=["self_dep"]), tmp_path / "self_dep")
    with pytest.raises(ContractError):
        validate_manifest(_base_manifest("bad_dep", depends=["Invalid-ID"]), tmp_path / "bad_dep")

    plugins_root = tmp_path / "plugins"
    # 故意命名 aa 依赖 zz，测试拓扑序优先加载 zz
    _write_plugin(plugins_root, "aa", depends=["zz"])
    _write_plugin(plugins_root, "zz")
    _write_plugin(plugins_root, "cyc_a", depends=["cyc_b"])
    _write_plugin(plugins_root, "cyc_b", depends=["cyc_a"])
    _write_plugin(plugins_root, "miss_dep", depends=["no_such_plugin"])

    manifests = [load_manifest(plugins_root / name) for name in ("aa", "zz", "cyc_a", "cyc_b", "miss_dep")]
    ordered, errs = resolve_plugin_order(manifests)
    assert [m.id for m in ordered] == ["zz", "aa"]
    assert "循环依赖" in errs["cyc_a"] and "循环依赖" in errs["cyc_b"]
    assert "缺少前置依赖" in errs["miss_dep"]

    records = core_main._load_all(plugins_root)
    by_id = {r.id: r for r in records}
    assert by_id["aa"].ok is True and by_id["zz"].ok is True
    assert by_id["cyc_a"].ok is False and by_id["cyc_b"].ok is False
    assert by_id["miss_dep"].ok is False


def test_nav_manifest_parsing_and_public(tmp_path: Path) -> None:
    m = validate_manifest(
        _base_manifest("custom_tab", nav={"label": "自定义", "icon": "<circle cx='12' cy='12' r='6'/>", "order": 15}),
        tmp_path / "custom_tab",
    )
    pub = m.public()
    assert pub["nav"] == {"label": "自定义", "icon": "<circle cx='12' cy='12' r='6'/>", "order": 15}
    with pytest.raises(ContractError):
        validate_manifest(_base_manifest("bad_nav", nav={"icon": "x"}), tmp_path / "bad_nav")


def test_data_append_text_hooks_notify_and_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path / "out")
    work = tmp_path / "workdir"
    work.mkdir()
    script = tmp_path / "cwd_echo.py"
    script.write_text("import os; print(os.getcwd())\n", encoding="utf-8")
    monkeypatch.setitem(
        paths.ALLOWED_SUBPROCESSES,
        "cwd_check",
        paths.SubprocessSpec(cmd=(sys.executable, str(script)), timeout_s=5.0, cwd=work),
    )

    m = validate_manifest(_base_manifest("beta", data={"subprocesses": ["cwd_check"]}), tmp_path / "beta")
    ctx = PluginContext(m)

    p = ctx.data_append_text("logs/a.log", "line1\n")
    ctx.data_append_text("logs/a.log", "line2\n")
    assert p.read_text(encoding="utf-8") == "line1\nline2\n"
    with pytest.raises(ValueError):
        ctx.data_append_text("../bad.log", "x")

    res = ctx.run_subprocess("cwd_check")
    assert res["ok"] is True
    assert Path(res["stdout"].strip()).resolve() == work.resolve()

    ctx.register_hook("demo.batch3b", lambda x: x + 1)
    assert get_hook("demo.batch3b")(41) == 42

    st = ctx.notify_status()
    assert isinstance(st, dict) and "configured" in st
