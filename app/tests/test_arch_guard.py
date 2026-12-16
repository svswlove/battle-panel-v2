# -*- coding: utf-8 -*-
"""架构边界 AST 守门 + 棘轮清单（批 1 新增，纯 pytest 层，不挂运行期拒载）。

覆盖六条规则：
  R1_CORE_IMPORT         插件禁 import app.core 业务模块（只放行 contract / paths）
  R2_SYS_PATH            插件禁改 sys.path（insert / append / extend / += / 切片赋值）
  R3_CROSS_PLUGIN_OUTPUT 插件禁读别家插件产物目录（未在 manifest depends/outputs 声明）
  R4_TRACKED_DATA_OR_VIS 项目树禁被 git 追踪的 data/ 与 _vis/ 文件（git ls-files）
  R5_FORBIDDEN_DB        AST 禁连库（覆盖别名 connect / Connection / duckdb / pd.read_sql 等）
  R6_FORBIDDEN_QUOTE     AST 禁自连行情源与外网 HTTP（eltdx / xtquant / requests / httpx / akshare 等）

存量违规登记在 `tools/arch_guard_baseline.json`（只许删、禁增新项，不含行号）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Iterable

import pytest

from app.core import contract
from app.core.contract import (
    ALLOWED_CORE_MODULES,
    KNOWN_RULES,
    scan_all_plugins,
    scan_plugin_source,
)

ROOT = Path(__file__).resolve().parents[2]
PLUGINS_DIR = ROOT / "app" / "plugins"
BASELINE_PATH = ROOT / "tools" / "arch_guard_baseline.json"


def _find_git() -> str:
    candidates: list[str] = []
    if os.environ.get("GIT_EXE"):
        candidates.append(os.environ["GIT_EXE"])
    which_git = shutil.which("git")
    if which_git:
        candidates.append(which_git)
    candidates.extend([
        r"C:\Program Files\Git\cmd\git.exe",
        r"C:\Program Files\HanaAgent\resources\git\cmd\git.exe",
        r"C:\Program Files (x86)\Git\cmd\git.exe",
        str(Path.home() / "AppData" / "Local" / "Programs" / "Git" / "cmd" / "git.exe"),
    ])
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    raise RuntimeError(f"找不到 git 可执行文件（已尝试 {candidates}）")


def _parse_git_ls_files_z(raw: bytes) -> list[str]:
    return [p for p in raw.decode("utf-8", errors="replace").split("\0") if p]


def scan_tracked_data_or_vis(root: Path = ROOT) -> set[tuple[str, str, str]]:
    """检查 git 是否追踪了 data/ 或 _vis/（不扫磁盘）。"""
    git_exe = _find_git()
    proc = subprocess.run(
        [git_exe, "-C", str(root), "ls-files", "-z", "--", "data", "_vis"],
        capture_output=True,
        check=True,
    )
    return {
        (path_str, "R4_TRACKED_DATA_OR_VIS", "git-tracked")
        for path_str in _parse_git_ls_files_z(proc.stdout)
    }


def load_baseline(path: Path = BASELINE_PATH) -> tuple[dict, set[tuple[str, str, str]]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    entries = {
        (str(item[0]), str(item[1]), str(item[2]))
        for item in doc.get("entries", [])
    }
    return doc, entries


# ---------------------------------------------------------------- 守门测试


def test_arch_guard_baseline_schema() -> None:
    """棘轮基线格式守门：三元组、不含行号、有序且无重复。"""
    doc = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    assert doc.get("version") == 1
    raw_entries = doc.get("entries")
    assert isinstance(raw_entries, list)
    tuples: list[tuple[str, str, str]] = []
    for item in raw_entries:
        assert isinstance(item, list) and len(item) == 3, f"非法棘轮条目（须为3元列表）: {item!r}"
        rel, rule_id, sym = item
        assert all(isinstance(x, str) and x for x in (rel, rule_id, sym)), f"空字段: {item!r}"
        assert rule_id in KNOWN_RULES, f"未知规则 ID: {rule_id}"
        assert not rel.split(":")[-1].isdigit(), f"禁止在路径中使用行号: {item!r}"
        tuples.append((rel, rule_id, sym))
    assert len(tuples) == len(set(tuples)), "棘轮清单存在重复条目"
    assert tuples == sorted(tuples), "棘轮清单必须按字典序排列"


def test_arch_guard_ratchet_no_new_violations() -> None:
    """核心棘轮断言：不得新增违规；旧违规一旦修复必须从基线删除。"""
    _, baseline = load_baseline()
    actual = scan_all_plugins(ROOT) | scan_tracked_data_or_vis(ROOT)

    added = sorted(actual - baseline)
    removed = sorted(baseline - actual)
    assert not added, (
        "发现新增架构违规（禁止新增！）：\n"
        + "\n".join(f"  + {item}" for item in added)
    )
    assert not removed, (
        "以下存量违规已清理，请从 tools/arch_guard_baseline.json 中删除以收紧棘轮：\n"
        + "\n".join(f"  - {item}" for item in removed)
    )


def test_no_git_tracked_data_or_vis() -> None:
    """项目树内禁止被 git 追踪的 data/ 与 _vis/ 文件。"""
    tracked = scan_tracked_data_or_vis(ROOT)
    assert tracked == set(), f"git 追踪了禁止目录的文件: {sorted(tracked)}"
    assert _parse_git_ls_files_z(b"data/foo.json\x00_vis/a.png\x00") == [
        "data/foo.json", "_vis/a.png",
    ]


# ---------------------------------------------------------------- 扫描器自检（防漏网）


def _scan(code: str, *, plugin_id: str = "demo", declared: Iterable[str] = ()) -> set[tuple[str, str]]:
    hits = scan_plugin_source(
        code,
        f"app/plugins/{plugin_id}/backend.py",
        plugin_id,
        set(declared),
        {"demo", "thermometer", "sector", "score"},
    )
    return {(rule, sym) for _, rule, sym in hits}


def test_r1_blocks_core_business_imports_and_allows_contract_paths() -> None:
    assert _scan("from app.core import contract, paths\n") == set()
    assert _scan("from app.core.contract import PluginContext\nfrom app.core.paths import OUT_DIR\n") == set()

    assert ("R1_CORE_IMPORT", "app.core.review_chart") in _scan("from app.core import review_chart\n")
    assert ("R1_CORE_IMPORT", "app.core.quotes") in _scan("import app.core.quotes\n")
    assert ("R1_CORE_IMPORT", "app.core.paper") in _scan("from app.core.paper import service\n")
    assert ("R1_CORE_IMPORT", "app.core.paper.service") in _scan("from app.core.paper.service import build_service\n")
    assert ("R1_CORE_IMPORT", "app.core.notify") in _scan("import app.core as c\nc.notify.status()\n")
    assert ("R1_CORE_IMPORT", "app.core.panic_calc") in _scan("import importlib\nimportlib.import_module('app.core.panic_calc')\n")


def test_r2_blocks_sys_path_insert_append_and_aliases() -> None:
    assert ("R2_SYS_PATH", "sys.path.insert") in _scan("import sys\nsys.path.insert(0, '/x')\n")
    assert ("R2_SYS_PATH", "sys.path.append") in _scan("import sys\nsys.path.append('/x')\n")
    assert ("R2_SYS_PATH", "sys.path.extend") in _scan("import sys as s\ns.path.extend(['/x'])\n")
    assert ("R2_SYS_PATH", "sys.path.+=") in _scan("from sys import path as p\np += ['/x']\n")
    assert ("R2_SYS_PATH", "sys.path.append") in _scan("from sys import path as p\np.append('/x')\n")


def test_r3_blocks_cross_plugin_outputs_unless_declared() -> None:
    # 未声明读 thermometer 产物 → 拦截
    assert ("R3_CROSS_PLUGIN_OUTPUT", "output_read:thermometer") in _scan(
        "def f(ctx):\n    return ctx.output_read('thermometer', 'index_880008_series')\n"
    )
    assert ("R3_CROSS_PLUGIN_OUTPUT", "output_read:thermometer") in _scan(
        "TARGET = 'thermometer'\ndef f(ctx):\n    rd = getattr(ctx, 'output_read', None)\n    return rd(TARGET, 'x')\n"
    )
    assert ("R3_CROSS_PLUGIN_OUTPUT", "plugin_out_dir:thermometer") in _scan(
        "from app.core import paths\np = paths.plugin_out_dir('thermometer')\n"
    )
    assert ("R3_CROSS_PLUGIN_OUTPUT", "out_dir:thermometer") in _scan(
        "from app.core import paths\np = paths.OUT_DIR / 'thermometer'\n"
    )
    assert ("R3_CROSS_PLUGIN_OUTPUT", "import_plugin:sector") in _scan(
        "from app.plugins.sector import backend\n"
    )
    # 读自己目录 / 已声明依赖 → 放行
    assert _scan("from app.core import paths\np = paths.OUT_DIR / 'demo'\n") == set()
    assert _scan(
        "def f(ctx):\n    return ctx.output_read('thermometer', 'x')\n",
        declared=("thermometer",),
    ) == set()


def test_r5_catches_all_evasive_db_patterns() -> None:
    samples = [
        ("from sqlite3 import connect as c\nc('x.db')\n", "sqlite3.connect"),
        ("import sqlite3\nsqlite3.Connection('x.db')\n", "sqlite3.Connection"),
        ("import duckdb\nduckdb.connect('x.duckdb')\n", "duckdb"),
        ("import pandas as pd\npd.read_sql('SELECT 1', None)\n", "pandas.read_sql"),
        ("from pandas import read_sql as rs\nrs('SELECT 1', None)\n", "pandas.read_sql"),
        ("from sqlalchemy import create_engine\ncreate_engine('sqlite:///x.db')\n", "sqlalchemy.create_engine"),
        ("import pymysql\n", "pymysql"),
        ("import psycopg\n", "psycopg"),
        ("import mysql.connector\n", "mysql.connector"),
    ]
    for code, expected_sym in samples:
        hits = _scan(code)
        assert ("R5_FORBIDDEN_DB", expected_sym) in hits, f"漏报 DB 写法: {code!r} -> {hits}"


def test_r6_catches_all_evasive_quote_and_http_patterns() -> None:
    samples = [
        ("import requests\nrequests.get('http://qt.gtimg.cn/q=sh600519')\n", "requests"),
        ("import akshare as ak\n", "akshare"),
        ("import tushare as ts\n", "tushare"),
        ("import pytdx\n", "pytdx"),
        ("import httpx\nhttpx.get('http://example.com')\n", "httpx"),
        ("from eltdx import TdxClient\n", "eltdx.TdxClient"),
        ("import xtquant\n", "xtquant"),
        ("from urllib.request import urlopen\nurlopen('http://example.com')\n", "urllib.request.urlopen"),
    ]
    for code, expected_sym in samples:
        hits = _scan(code)
        assert ("R6_FORBIDDEN_QUOTE", expected_sym) in hits, f"漏报 Quote/HTTP 写法: {code!r} -> {hits}"


def test_leaky_pattern_tables_removed_and_wrappers_use_ast() -> None:
    """附录 A1 收敛守门：废除漏洞模式表，find_forbidden_* 薄封装直调单源 AST 扫描器。"""
    assert not hasattr(contract, "FORBIDDEN_DB_PATTERNS")
    assert not hasattr(contract, "FORBIDDEN_QUOTE_PATTERNS")

    assert contract.find_forbidden_db_usage("conn = sqlite3.connect('x.db')") == ["sqlite3.connect"]
    assert contract.find_forbidden_db_usage("from sqlite3 import connect as c\nc('x.db')") == ["sqlite3.connect"]
    assert contract.find_forbidden_db_usage("import pandas as pd\npd.read_sql('SELECT 1', None)") == ["pandas.read_sql"]
    assert contract.find_forbidden_db_usage("import pymysql") == ["pymysql"]
    assert contract.find_forbidden_db_usage("ctx.db_read('amv_board.db')") == []

    assert contract.find_forbidden_quote_usage("import requests\nrequests.get('http://x')") == ["requests", "requests.get"]
    assert contract.find_forbidden_quote_usage("from urllib.request import urlopen\nurlopen('http://x')") == ["urllib.request.urlopen"]
    assert contract.find_forbidden_quote_usage("ctx.quotes.spot('600519.SH')") == []


# ---------------------------------------------------------------- 批 5：棘轮归零 + load_plugin() 运行期拒载


def test_arch_guard_baseline_is_zero() -> None:
    """批 5 收口：存量违规棘轮必须清零。"""
    _, baseline = load_baseline()
    assert baseline == set()


def test_load_plugin_rejects_arch_violations_at_runtime(tmp_path: Path) -> None:
    """load_plugin() 必须在执行模块代码前拦截架构违规。"""
    import json
    import pytest

    cases = [
        ("bad_sys_path", "import sys\nsys.path.append('/tmp')\n"),
        ("bad_core_imp", "from app.core import quotes\n"),
        ("bad_db", "import sqlite3\nsqlite3.connect('x.db')\n"),
        ("bad_quote", "from eltdx import TdxClient\n"),
    ]
    for pid, prefix in cases:
        pdir = tmp_path / pid
        pdir.mkdir(parents=True, exist_ok=True)
        marker = pdir / "executed.flag"
        manifest = {
            "manifest_version": 1,
            "id": pid,
            "name": pid,
            "version": "0.1.0",
            "min_core_version": "0.2.0",
            "enabled": True,
            "kind": "domain",
            "frontend": {"module": "frontend.js", "cards": []},
            "backend": {"module": "backend", "entry": "register", "timeout_ms": 5000, "permissions": []},
            "data": {"read": [], "write": []},
            "config": {},
            "depends": [],
        }
        (pdir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        (pdir / "frontend.js").write_text("export default {};\n", encoding="utf-8")
        (pdir / "backend.py").write_text(
            f"{prefix}"
            f"from pathlib import Path\n"
            f"Path({repr(str(marker))}).write_text('ran', encoding='utf-8')\n"
            "from fastapi import APIRouter\n"
            "def register(ctx):\n    return APIRouter()\n",
            encoding="utf-8",
        )
        with pytest.raises(contract.ContractError, match="架构守门拒载"):
            contract.load_plugin(pdir)
        assert not marker.exists(), f"{pid} 违规插件竟已执行模块体"


def test_all_real_plugins_pass_runtime_load() -> None:
    """运行期门禁接入后，全量现役插件（含 domain / provider / extension）全部通过加载。"""
    from app.core import main as core_main

    pdir = ROOT / "app" / "plugins"
    expected = len(core_main.discover_plugin_dirs(pdir))
    recs = core_main._load_all(pdir)
    bad = [(r.id, r.error) for r in recs if not r.ok]
    assert len(recs) == expected and expected >= 21 and not bad, (len(recs), expected, bad)


# ---------------------------------------------------------------- Stage 0: Provider 契约 + AST 缓存


def _make_manifest(
    tmp_path: Path,
    pid: str,
    *,
    kind: str = "domain",
    provides: list[str] | None = None,
    depends: list[str] | None = None,
) -> contract.Manifest:
    doc = {
        "manifest_version": 1,
        "id": pid,
        "name": pid,
        "version": "0.1.0",
        "min_core_version": "0.5.0",
        "enabled": True,
        "kind": kind,
        "backend": {"module": "backend", "entry": "register", "timeout_ms": 5000, "permissions": []},
        "frontend": {"module": "frontend.js", "cards": []},
        "data": {"read": [], "write": []},
        "config": {},
        "depends": depends or [],
    }
    if provides is not None:
        doc["provides"] = provides
    return contract.validate_manifest(doc, tmp_path / pid)


def test_provider_manifest_validation_and_public(tmp_path: Path) -> None:
    assert contract.CORE_VERSION == "0.5.0"

    # 非法 kind 拒载
    with pytest.raises(contract.ContractError, match="kind 非法"):
        _make_manifest(tmp_path, "bad_kind", kind="unknown")

    # domain 声明 provides 拒载
    with pytest.raises(contract.ContractError, match="kind='provider'"):
        _make_manifest(tmp_path, "dom_prov", kind="domain", provides=["quotes"])

    # 未知 capability 拒载
    with pytest.raises(contract.ContractError, match="未知能力"):
        _make_manifest(tmp_path, "bad_cap", kind="provider", provides=["magic_cap"])

    # 合法 provider 去重保序，且 public() 包含 provides；domain 的 public() 不含 provides
    m_prov = _make_manifest(tmp_path, "prov_q", kind="provider", provides=["quotes", "quotes_ex", "quotes"])
    assert m_prov.provides == ("quotes", "quotes_ex")
    assert m_prov.public()["provides"] == ["quotes", "quotes_ex"]

    m_dom = _make_manifest(tmp_path, "dom_ok", kind="domain")
    assert m_dom.provides == ()
    assert "provides" not in m_dom.public()


def test_provider_r6_exemption_and_strict_r1_r2_r3_r5() -> None:
    # domain 插件仍严格拦截 R6
    dom_hits = scan_plugin_source(
        "from eltdx import TdxClient\nTdxClient()\n",
        "app/plugins/dom/backend.py",
        "dom",
        plugin_kind="domain",
        provides=None,
    )
    assert any(rule == "R6_FORBIDDEN_QUOTE" for _, rule, _ in dom_hits)

    # provider(provides={"quotes"}) 仅放行 eltdx / TdxClient，不放行 xtquant / urllib / requests
    ok_q = scan_plugin_source(
        "import eltdx\nfrom eltdx import TdxClient\nc = TdxClient()\n",
        "app/plugins/pq/backend.py",
        "pq",
        plugin_kind="provider",
        provides={"quotes"},
    )
    assert ok_q == set()

    bad_q = scan_plugin_source(
        "import xtquant\nfrom urllib.request import urlopen\nimport requests\n",
        "app/plugins/pq/backend.py",
        "pq",
        plugin_kind="provider",
        provides={"quotes"},
    )
    bad_syms = {sym for _, rule, sym in bad_q if rule == "R6_FORBIDDEN_QUOTE"}
    assert {"xtquant", "urllib.request.urlopen", "requests"} <= bad_syms

    # provider(provides={"quotes_f10"}) 仅放行 urllib.request / http.client / httpx / urlopen
    ok_f10 = scan_plugin_source(
        "import urllib.request\nfrom urllib.request import urlopen\nimport http.client\nimport httpx\nhttpx.get('http://x')\n",
        "app/plugins/pf10/backend.py",
        "pf10",
        plugin_kind="provider",
        provides={"quotes_f10"},
    )
    assert ok_f10 == set()

    bad_f10 = scan_plugin_source(
        "from eltdx import TdxClient\nimport requests\n",
        "app/plugins/pf10/backend.py",
        "pf10",
        plugin_kind="provider",
        provides={"quotes_f10"},
    )
    assert any(rule == "R6_FORBIDDEN_QUOTE" and "eltdx" in sym for _, rule, sym in bad_f10)
    assert any(rule == "R6_FORBIDDEN_QUOTE" and sym == "requests" for _, rule, sym in bad_f10)

    # provider(provides={"feed"}) 放行 xtquant / xtdata / eltdx / TdxClient
    ok_feed = scan_plugin_source(
        "from xtquant import xtdata\nfrom eltdx import TdxClient\nxtdata.get_full_tick(['000001.SZ'])\n",
        "app/plugins/pfeed/backend.py",
        "pfeed",
        plugin_kind="provider",
        provides={"feed"},
    )
    assert ok_feed == set()

    # provider 依然 100% 强制 R1 / R2 / R3 / R5
    prov_violations = scan_plugin_source(
        "from app.core import quotes\n"
        "import sys\nsys.path.append('/x')\n"
        "from app.plugins.sector import backend\n"
        "import sqlite3\nsqlite3.connect('a.db')\n",
        "app/plugins/pq/backend.py",
        "pq",
        set(),
        {"pq", "sector"},
        plugin_kind="provider",
        provides={"quotes", "quotes_f10", "feed"},
    )
    rules = {rule for _, rule, _ in prov_violations}
    assert {"R1_CORE_IMPORT", "R2_SYS_PATH", "R3_CROSS_PLUGIN_OUTPUT", "R5_FORBIDDEN_DB"} <= rules


def test_resolve_plugin_order_provider_first_and_duplicate_capability(tmp_path: Path) -> None:
    m_dom_a = _make_manifest(tmp_path, "aaa_dom", kind="domain")
    m_prov_z = _make_manifest(tmp_path, "zzz_prov", kind="provider", provides=["quotes"])
    m_prov_b = _make_manifest(tmp_path, "bbb_prov", kind="provider", provides=["feed"])

    ordered, errors = contract.resolve_plugin_order([m_dom_a, m_prov_z, m_prov_b])
    assert errors == {}
    assert [m.id for m in ordered] == ["bbb_prov", "zzz_prov", "aaa_dom"]

    # 能力冲突：按 id 排序后，后者报错
    m_p1 = _make_manifest(tmp_path, "prov_a", kind="provider", provides=["quotes"])
    m_p2 = _make_manifest(tmp_path, "prov_b", kind="provider", provides=["quotes", "feed"])
    m_dep = _make_manifest(tmp_path, "dom_use_b", kind="domain", depends=["prov_b"])
    ordered2, errors2 = contract.resolve_plugin_order([m_p2, m_p1, m_dep])
    assert [m.id for m in ordered2] == ["prov_a"]
    assert "能力冲突" in errors2.get("prov_b", "")
    assert "prov_b" in errors2.get("dom_use_b", "")


def test_scan_plugin_file_cache_invalidation_on_fast_rewrite(tmp_path: Path) -> None:
    py_file = tmp_path / "backend.py"
    py_file.write_text("x = 1\n", encoding="utf-8")
    hits1 = contract.scan_plugin_file(py_file, "app/plugins/demo/backend.py", "demo")
    assert hits1 == set()

    # 同秒内快速改写为同长度/不同内容的违规代码，blake2b 内容键必须立即失效命中
    py_file.write_text("import requests\n", encoding="utf-8")
    hits2 = contract.scan_plugin_file(py_file, "app/plugins/demo/backend.py", "demo")
    assert any(rule == "R6_FORBIDDEN_QUOTE" and sym == "requests" for _, rule, sym in hits2)

    # 再改回干净代码
    py_file.write_text("x = 2\n", encoding="utf-8")
    hits3 = contract.scan_plugin_file(py_file, "app/plugins/demo/backend.py", "demo")
    assert hits3 == set()


def test_import_provider_sdk_permissions_and_sys_path_restore(tmp_path: Path) -> None:
    import sys

    dom_ctx = contract.PluginContext(_make_manifest(tmp_path, "dom_a", kind="domain"))
    with pytest.raises(PermissionError, match="非 provider"):
        dom_ctx.import_provider_sdk("eltdx")

    prov_f10 = contract.PluginContext(_make_manifest(tmp_path, "prov_f10", kind="provider", provides=["quotes_f10"]))
    with pytest.raises(PermissionError, match="manifest.provides"):
        prov_f10.import_provider_sdk("eltdx")
    with pytest.raises(PermissionError, match="白名单"):
        prov_f10.import_provider_sdk("os")

    prov_q = contract.PluginContext(_make_manifest(tmp_path, "prov_q", kind="provider", provides=["quotes"]))
    path_before = list(sys.path)
    try:
        prov_q.import_provider_sdk("eltdx")
    except ModuleNotFoundError:
        pass
    assert sys.path == path_before
