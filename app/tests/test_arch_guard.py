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

import ast
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Iterable

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGINS_DIR = ROOT / "app" / "plugins"
BASELINE_PATH = ROOT / "tools" / "arch_guard_baseline.json"

ALLOWED_CORE_MODULES = frozenset({"contract", "paths"})
KNOWN_RULES = frozenset({
    "R1_CORE_IMPORT",
    "R2_SYS_PATH",
    "R3_CROSS_PLUGIN_OUTPUT",
    "R4_TRACKED_DATA_OR_VIS",
    "R5_FORBIDDEN_DB",
    "R6_FORBIDDEN_QUOTE",
})

# OUT_DIR 下属于核心基础设施而非其它插件的保留子目录
_OUT_INFRA_DIRS = frozenset({
    "_cache", "_tests", "backups", "baseline", "logs", "paper", "shadow",
})

_SYS_PATH_MUTATION_METHODS = frozenset({
    "insert", "append", "extend", "clear", "pop", "remove", "reverse", "sort",
})

_DB_ROOT_MODULES = frozenset({
    "sqlite3", "duckdb", "pymysql", "psycopg", "psycopg2", "psycopg3",
    "sqlalchemy", "pyodbc", "cx_Oracle", "oracledb", "aiosqlite", "asyncpg",
})
_DB_DOTTED_MODULES = frozenset({"mysql.connector"})
_DB_CALL_ATTRS = frozenset({"connect", "Connection", "create_engine"})
_PANDAS_SQL_FUNCS = frozenset({"read_sql", "read_sql_query", "read_sql_table"})

_QUOTE_ROOT_MODULES = frozenset({
    "eltdx", "xtquant", "pytdx", "akshare", "tushare", "baostock",
    "efinance", "adata", "jqdatasdk", "requests", "httpx", "aiohttp", "curl_cffi",
})
_QUOTE_DOTTED_MODULES = frozenset({"urllib.request", "http.client"})
_QUOTE_SYMBOL_NAMES = frozenset({"TdxClient", "xtdata", "urlopen"})


def _dotted_name(node: ast.AST) -> str | None:
    parts: list[str] = []
    cur: ast.AST | None = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def _match_prefix(mod: str, dotted_set: frozenset[str]) -> str | None:
    for prefix in dotted_set:
        if mod == prefix or mod.startswith(prefix + "."):
            return prefix
    return None


def _extract_declared_targets(manifest_data: dict) -> set[str]:
    targets: set[str] = set()
    depends = manifest_data.get("depends") or []
    if isinstance(depends, list):
        for item in depends:
            if isinstance(item, str) and item.strip():
                targets.add(item.strip())
    data = manifest_data.get("data") or {}
    if isinstance(data, dict):
        outputs = data.get("outputs") or []
        if isinstance(outputs, list):
            for item in outputs:
                if isinstance(item, str) and item.strip():
                    targets.add(item.strip())
    return targets


def _collect_str_constants(tree: ast.Module) -> dict[str, str]:
    consts: dict[str, str] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            tgt = stmt.targets[0]
            if isinstance(tgt, ast.Name) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                consts[tgt.id] = stmt.value.value
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                consts[stmt.target.id] = stmt.value.value
    return consts


def _resolve_str_expr(expr: ast.AST, str_consts: dict[str, str]) -> str | None:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name):
        return str_consts.get(expr.id)
    return None


def _is_own_plugin_id_expr(expr: ast.AST) -> bool:
    dotted = _dotted_name(expr)
    return dotted in {"ctx.id", "self.id", "self.manifest.id", "manifest.id"}


def _is_out_dir_expr(expr: ast.AST, paths_aliases: set[str]) -> bool:
    dotted = _dotted_name(expr)
    if dotted == "OUT_DIR":
        return True
    if dotted and "." in dotted:
        root, attr = dotted.split(".", 1)
        if root in paths_aliases and attr == "OUT_DIR":
            return True
    if isinstance(expr, ast.Call):
        fn = _dotted_name(expr.func)
        if fn in {"Path", "pathlib.Path"} and len(expr.args) == 1:
            return _is_out_dir_expr(expr.args[0], paths_aliases)
    return False


def _is_data_dir_parent_expr(expr: ast.AST) -> bool:
    dotted = _dotted_name(expr)
    return bool(dotted and dotted.endswith("data_dir.parent"))


def scan_plugin_source(
    source: str,
    rel_path: str,
    plugin_id: str,
    declared_targets: set[str] | None = None,
    all_plugin_ids: set[str] | None = None,
) -> set[tuple[str, str, str]]:
    """对单个插件 Python 源码做 AST 架构边界扫描，返回 (rel_path, rule_id, symbol) 集合。"""
    declared = declared_targets or set()
    known_plugins = all_plugin_ids or set()
    hits: set[tuple[str, str, str]] = set()

    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        hits.add((rel_path, "R1_CORE_IMPORT", f"SyntaxError:{exc.msg}"))
        return hits

    str_consts = _collect_str_constants(tree)

    # 追踪局部别名，防 import X as Y / from X import f as g 漏网
    core_root_aliases: set[str] = set()
    paths_aliases: set[str] = {"paths", "core_paths", "_paths", "_core_paths"}
    paths_func_aliases: dict[str, str] = {}
    sys_aliases: set[str] = set()
    sys_path_aliases: set[str] = set()
    importlib_aliases: set[str] = set()
    import_module_aliases: set[str] = set()
    output_read_aliases: set[str] = set()

    db_mod_aliases: dict[str, str] = {}       # local_name -> canonical module
    db_symbol_aliases: dict[str, str] = {}    # local_name -> canonical symbol
    pandas_aliases: set[str] = set()
    pandas_sql_aliases: dict[str, str] = {}

    quote_mod_aliases: dict[str, str] = {}    # local_name -> canonical module
    quote_symbol_aliases: dict[str, str] = {} # local_name -> canonical symbol

    def add(rule: str, sym: str) -> None:
        hits.add((rel_path, rule, sym))

    # 第一遍：收集导入与简单别名赋値
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                asname = alias.asname or name.split(".")[0]
                if name == "app.core" and alias.asname:
                    core_root_aliases.add(alias.asname)
                elif name == "app.core.paths":
                    paths_aliases.add(alias.asname or "paths")
                elif name.startswith("app.core."):
                    sub = name.split(".")[2]
                    if sub not in ALLOWED_CORE_MODULES:
                        add("R1_CORE_IMPORT", name)
                elif name.startswith("app.plugins."):
                    other = name.split(".")[2]
                    if other != plugin_id and other not in declared:
                        add("R3_CROSS_PLUGIN_OUTPUT", f"import_plugin:{other}")

                if name == "sys":
                    sys_aliases.add(asname)
                elif name == "importlib":
                    importlib_aliases.add(asname)

                top = name.split(".")[0]
                dotted_db = _match_prefix(name, _DB_DOTTED_MODULES)
                if dotted_db:
                    add("R5_FORBIDDEN_DB", dotted_db)
                    if alias.asname:
                        db_mod_aliases[alias.asname] = dotted_db
                elif top in _DB_ROOT_MODULES:
                    add("R5_FORBIDDEN_DB", top)
                    db_mod_aliases[asname] = top
                elif top == "pandas":
                    pandas_aliases.add(asname)

                dotted_q = _match_prefix(name, _QUOTE_DOTTED_MODULES)
                if dotted_q:
                    add("R6_FORBIDDEN_QUOTE", dotted_q)
                    if alias.asname:
                        quote_mod_aliases[alias.asname] = dotted_q
                elif top in _QUOTE_ROOT_MODULES:
                    add("R6_FORBIDDEN_QUOTE", top)
                    quote_mod_aliases[asname] = top

        elif isinstance(node, ast.ImportFrom) and node.module:
            mod = node.module
            if mod == "app.core":
                for alias in node.names:
                    if alias.name == "paths":
                        paths_aliases.add(alias.asname or "paths")
                    elif alias.name not in ALLOWED_CORE_MODULES:
                        add("R1_CORE_IMPORT", f"app.core.{alias.name}")
            elif mod == "app.core.paths":
                for alias in node.names:
                    local = alias.asname or alias.name
                    if alias.name in {"plugin_out_dir", "plugin_output_file", "plugin_cache_path"}:
                        paths_func_aliases[local] = alias.name
            elif mod.startswith("app.core."):
                sub = mod.split(".")[2]
                if sub not in ALLOWED_CORE_MODULES:
                    add("R1_CORE_IMPORT", mod)
            elif mod == "app.plugins":
                for alias in node.names:
                    if alias.name != plugin_id and alias.name not in declared:
                        add("R3_CROSS_PLUGIN_OUTPUT", f"import_plugin:{alias.name}")
            elif mod.startswith("app.plugins."):
                other = mod.split(".")[2]
                if other != plugin_id and other not in declared:
                    add("R3_CROSS_PLUGIN_OUTPUT", f"import_plugin:{other}")

            if mod == "sys":
                for alias in node.names:
                    if alias.name == "path":
                        sys_path_aliases.add(alias.asname or "path")
            elif mod == "importlib":
                for alias in node.names:
                    if alias.name == "import_module":
                        import_module_aliases.add(alias.asname or "import_module")

            top = mod.split(".")[0]
            dotted_db = _match_prefix(mod, _DB_DOTTED_MODULES)
            if dotted_db:
                add("R5_FORBIDDEN_DB", dotted_db)
                for alias in node.names:
                    db_symbol_aliases[alias.asname or alias.name] = f"{dotted_db}.{alias.name}"
            elif top in _DB_ROOT_MODULES:
                for alias in node.names:
                    canon = f"{mod}.{alias.name}" if mod != top else f"{top}.{alias.name}"
                    add("R5_FORBIDDEN_DB", canon)
                    db_symbol_aliases[alias.asname or alias.name] = canon
            elif top == "pandas":
                for alias in node.names:
                    if alias.name in _PANDAS_SQL_FUNCS:
                        local = alias.asname or alias.name
                        canon = f"pandas.{alias.name}"
                        add("R5_FORBIDDEN_DB", canon)
                        pandas_sql_aliases[local] = canon

            dotted_q = _match_prefix(mod, _QUOTE_DOTTED_MODULES)
            if dotted_q:
                for alias in node.names:
                    canon = f"{dotted_q}.{alias.name}"
                    add("R6_FORBIDDEN_QUOTE", canon)
                    quote_symbol_aliases[alias.asname or alias.name] = canon
            elif top in _QUOTE_ROOT_MODULES:
                for alias in node.names:
                    canon = f"{mod}.{alias.name}" if mod != top else f"{top}.{alias.name}"
                    add("R6_FORBIDDEN_QUOTE", canon)
                    quote_symbol_aliases[alias.asname or alias.name] = canon

        elif isinstance(node, ast.Assign):
            # 捕获 p = sys.path / read = ctx.output_read / read = getattr(ctx, "output_read", None)
            if isinstance(node.value, ast.Attribute):
                d = _dotted_name(node.value)
                if d and d.endswith(".path") and d.split(".")[0] in (sys_aliases | {"sys"}):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            sys_path_aliases.add(t.id)
                elif node.value.attr == "output_read":
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            output_read_aliases.add(t.id)
            elif isinstance(node.value, ast.Call):
                fn = _dotted_name(node.value.func)
                if fn == "getattr" and len(node.value.args) >= 2:
                    attr_name = _resolve_str_expr(node.value.args[1], str_consts)
                    if attr_name == "output_read":
                        for t in node.targets:
                            if isinstance(t, ast.Name):
                                output_read_aliases.add(t.id)

    # 第二遍：检查属性访问、调用、sys.path 变更、跨插件路径拼接
    for node in ast.walk(tree):
        # R1: import app.core as c; c.<biz>
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in core_root_aliases and node.attr not in ALLOWED_CORE_MODULES:
                add("R1_CORE_IMPORT", f"app.core.{node.attr}")
            if node.value.id in pandas_aliases and node.attr in _PANDAS_SQL_FUNCS:
                add("R5_FORBIDDEN_DB", f"pandas.{node.attr}")

        # R2: sys.path 修改
        if isinstance(node, ast.AugAssign):
            tgt_name = _dotted_name(node.target)
            if tgt_name in {f"{s}.path" for s in sys_aliases | {"sys"}} or (
                isinstance(node.target, ast.Name) and node.target.id in sys_path_aliases
            ):
                add("R2_SYS_PATH", "sys.path.+=")
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                base = t.value if isinstance(t, ast.Subscript) else t
                bname = _dotted_name(base)
                if bname in {f"{s}.path" for s in sys_aliases | {"sys"}} or (
                    isinstance(base, ast.Name) and base.id in sys_path_aliases
                ):
                    add("R2_SYS_PATH", "sys.path.assign")
        elif isinstance(node, ast.Delete):
            for t in node.targets:
                if isinstance(t, ast.Subscript):
                    bname = _dotted_name(t.value)
                    if bname in {f"{s}.path" for s in sys_aliases | {"sys"}} or (
                        isinstance(t.value, ast.Name) and t.value.id in sys_path_aliases
                    ):
                        add("R2_SYS_PATH", "sys.path.assign")

        # R3: OUT_DIR / <other_plugin> 或 data_dir.parent / <other_plugin>
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            is_out = _is_out_dir_expr(node.left, paths_aliases)
            is_parent = _is_data_dir_parent_expr(node.left)
            if is_out or is_parent:
                right_val = _resolve_str_expr(node.right, str_consts)
                if right_val is not None:
                    if (
                        right_val != plugin_id
                        and right_val not in _OUT_INFRA_DIRS
                        and right_val not in declared
                        and (is_parent or not known_plugins or right_val in known_plugins)
                    ):
                        prefix = "data_dir.parent" if is_parent else "out_dir"
                        add("R3_CROSS_PLUGIN_OUTPUT", f"{prefix}:{right_val}")
                elif is_parent:
                    add("R3_CROSS_PLUGIN_OUTPUT", "data_dir.parent:<dynamic>")

        # R6: 未导入仅引用特殊符号名
        if isinstance(node, ast.Name) and node.id in _QUOTE_SYMBOL_NAMES:
            if node.id not in quote_symbol_aliases:
                add("R6_FORBIDDEN_QUOTE", node.id)

        # Call 节点统一审查
        if isinstance(node, ast.Call):
            fn_dotted = _dotted_name(node.func)

            # R2: sys.path.insert / append / ...
            if isinstance(node.func, ast.Attribute) and node.func.attr in _SYS_PATH_MUTATION_METHODS:
                owner = node.func.value
                owner_name = _dotted_name(owner)
                if owner_name in {f"{s}.path" for s in sys_aliases | {"sys"}} or (
                    isinstance(owner, ast.Name) and owner.id in sys_path_aliases
                ):
                    add("R2_SYS_PATH", f"sys.path.{node.func.attr}")

            # R1/R3/R5/R6 via importlib.import_module("...")
            is_import_mod = (
                (isinstance(node.func, ast.Name) and node.func.id in import_module_aliases)
                or (fn_dotted in {f"{imp}.import_module" for imp in importlib_aliases | {"importlib"}})
            )
            if is_import_mod and node.args:
                mod_arg = _resolve_str_expr(node.args[0], str_consts)
                if mod_arg:
                    if mod_arg.startswith("app.core."):
                        sub = mod_arg.split(".")[2]
                        if sub not in ALLOWED_CORE_MODULES:
                            add("R1_CORE_IMPORT", mod_arg)
                    elif mod_arg.startswith("app.plugins."):
                        other = mod_arg.split(".")[2]
                        if other != plugin_id and other not in declared:
                            add("R3_CROSS_PLUGIN_OUTPUT", f"import_plugin:{other}")
                    top = mod_arg.split(".")[0]
                    if top in _DB_ROOT_MODULES or _match_prefix(mod_arg, _DB_DOTTED_MODULES):
                        add("R5_FORBIDDEN_DB", mod_arg)
                    if top in _QUOTE_ROOT_MODULES or _match_prefix(mod_arg, _QUOTE_DOTTED_MODULES):
                        add("R6_FORBIDDEN_QUOTE", mod_arg)

            # R3: ctx.output_read(target, ...) / read(target, ...)
            if (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "output_read")
                or (isinstance(node.func, ast.Name) and node.func.id in output_read_aliases)
            ) and node.args:
                if not _is_own_plugin_id_expr(node.args[0]):
                    target = _resolve_str_expr(node.args[0], str_consts) or "<dynamic>"
                    if target != plugin_id and target not in declared:
                        add("R3_CROSS_PLUGIN_OUTPUT", f"output_read:{target}")

            # R3: paths.plugin_out_dir / plugin_output_file / plugin_cache_path
            paths_fn: str | None = None
            if isinstance(node.func, ast.Name) and node.func.id in paths_func_aliases:
                paths_fn = paths_func_aliases[node.func.id]
            elif isinstance(node.func, ast.Attribute) and node.func.attr in {
                "plugin_out_dir", "plugin_output_file", "plugin_cache_path",
            }:
                if isinstance(node.func.value, ast.Name) and node.func.value.id in paths_aliases:
                    paths_fn = node.func.attr
            if paths_fn and node.args and not _is_own_plugin_id_expr(node.args[0]):
                target = _resolve_str_expr(node.args[0], str_consts) or "<dynamic>"
                if target != plugin_id and target not in declared:
                    add("R3_CROSS_PLUGIN_OUTPUT", f"{paths_fn}:{target}")

            # R5: DB 别名调用
            if isinstance(node.func, ast.Name):
                if node.func.id in db_symbol_aliases:
                    add("R5_FORBIDDEN_DB", db_symbol_aliases[node.func.id])
                if node.func.id in pandas_sql_aliases:
                    add("R5_FORBIDDEN_DB", pandas_sql_aliases[node.func.id])
                if node.func.id in quote_symbol_aliases:
                    add("R6_FORBIDDEN_QUOTE", quote_symbol_aliases[node.func.id])
            elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                owner = node.func.value.id
                if owner in db_mod_aliases and node.func.attr in _DB_CALL_ATTRS:
                    add("R5_FORBIDDEN_DB", f"{db_mod_aliases[owner]}.{node.func.attr}")
                if owner in quote_mod_aliases:
                    add("R6_FORBIDDEN_QUOTE", f"{quote_mod_aliases[owner]}.{node.func.attr}")

    return hits


def scan_all_plugins(root: Path = ROOT) -> set[tuple[str, str, str]]:
    """扫描 app/plugins/<id>/**/*.py（排除 tests/ 与 __pycache__/）。"""
    plugins_dir = root / "app" / "plugins"
    if not plugins_dir.is_dir():
        return set()
    plugin_dirs = [
        d for d in sorted(plugins_dir.iterdir())
        if d.is_dir() and (d / "plugin.json").is_file()
    ]
    all_ids = {d.name for d in plugin_dirs}
    all_hits: set[tuple[str, str, str]] = set()
    for pdir in plugin_dirs:
        manifest_data = json.loads((pdir / "plugin.json").read_text(encoding="utf-8"))
        declared = _extract_declared_targets(manifest_data)
        for py in sorted(pdir.rglob("*.py")):
            if "tests" in py.parts or "__pycache__" in py.parts:
                continue
            rel = py.relative_to(root).as_posix()
            src = py.read_text(encoding="utf-8", errors="replace")
            all_hits.update(scan_plugin_source(src, rel, pdir.name, declared, all_ids))
    return all_hits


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
