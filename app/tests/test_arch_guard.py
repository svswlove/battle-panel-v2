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
