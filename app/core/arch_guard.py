# -*- coding: utf-8 -*-
"""AST 架构边界静态守门（R1–R6）与口径库 import 副作用扫描。"""
from __future__ import annotations

import ast, hashlib, json, os, threading, time
from pathlib import Path

from app.core.manifest import FORBIDDEN_LIB_IMPORT_PATTERNS

ALLOWED_CORE_MODULES = frozenset({"contract", "paths"})
KNOWN_RULES = frozenset({
    "R1_CORE_IMPORT", "R2_SYS_PATH", "R3_CROSS_PLUGIN_OUTPUT",
    "R4_TRACKED_DATA_OR_VIS", "R5_FORBIDDEN_DB", "R6_FORBIDDEN_QUOTE",
})
_OUT_INFRA_DIRS = frozenset({"_cache", "_tests", "backups", "baseline", "logs", "paper", "shadow"})
_SYS_PATH_MUTATION_METHODS = frozenset({"insert", "append", "extend", "clear", "pop", "remove", "reverse", "sort"})
_DB_ROOT_MODULES = frozenset({
    "sqlite3", "duckdb", "pymysql", "psycopg", "psycopg2", "psycopg3",
    "sqlalchemy", "pyodbc", "cx_Oracle", "oracledb", "aiosqlite", "asyncpg",
})
_DB_DOTTED_MODULES = frozenset({"mysql.connector"})
_DB_CALL_ATTRS = frozenset({"connect", "Connection", "create_engine"})
_DB_BARE_CALLS = frozenset({"create_engine"})
_PANDAS_SQL_FUNCS = frozenset({"read_sql", "read_sql_query", "read_sql_table"})
_QUOTE_ROOT_MODULES = frozenset({
    "eltdx", "xtquant", "pytdx", "akshare", "tushare", "baostock",
    "efinance", "adata", "jqdatasdk", "requests", "httpx", "aiohttp", "curl_cffi",
})
_QUOTE_DOTTED_MODULES = frozenset({"urllib.request", "http.client"})
_QUOTE_SYMBOL_NAMES = frozenset({"TdxClient", "xtdata", "urlopen"})
_PROVIDER_R6_ALLOW: dict[str, frozenset[str]] = {
    "quotes": frozenset({"eltdx", "TdxClient"}),
    "quotes_ex": frozenset({"eltdx", "TdxClient"}),
    "live_quotes": frozenset({"eltdx", "TdxClient"}),
    "quotes_f10": frozenset({"urllib.request", "http.client", "httpx", "urlopen"}),
    "feed": frozenset({"xtquant", "xtdata", "eltdx", "TdxClient"}),
    "amv_live": frozenset({"xtquant", "xtdata", "eltdx", "TdxClient"}),
}

_AST_SCAN_LOCK = threading.Lock()
_AST_SCAN_CACHE: dict[tuple, frozenset[tuple[str, str, str]]] = {}
_MANIFEST_META_CACHE: dict[tuple[str, int, int], tuple[frozenset[str], str, frozenset[str]]] = {}
_AST_SCAN_CACHE_MAX = 4096
_RECENT_MTIME_WINDOW_NS = 2_000_000_000
_SKIP_SCAN_DIRS = frozenset({"tests", "__pycache__"})


def _provider_r6_allowed_symbols(plugin_kind: str, provides: set[str] | None) -> frozenset[str]:
    if plugin_kind != "provider" or not provides:
        return frozenset()
    allowed: set[str] = set()
    for cap in provides:
        allowed.update(_PROVIDER_R6_ALLOW.get(cap, ()))
    return frozenset(allowed)


def _is_provider_r6_exempt(sym: str, allowed: frozenset[str]) -> bool:
    if not allowed:
        return False
    if sym in allowed:
        return True
    for prefix in allowed:
        if sym.startswith(prefix + "."):
            return True
    return False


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
    return _dotted_name(expr) in {"ctx.id", "self.id", "self.manifest.id", "manifest.id"}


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
    *,
    plugin_kind: str = "domain",
    provides: set[str] | None = None,
) -> set[tuple[str, str, str]]:
    """对单个插件 Python 源码做 AST 架构边界扫描，返回 (rel_path, rule_id, symbol) 集合。"""
    declared = declared_targets or set()
    known_plugins = all_plugin_ids or set()
    r6_allowed = _provider_r6_allowed_symbols(plugin_kind, provides)
    hits: set[tuple[str, str, str]] = set()

    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        hits.add((rel_path, "R1_CORE_IMPORT", f"SyntaxError:{exc.msg}"))
        return hits

    str_consts = _collect_str_constants(tree)
    core_root_aliases: set[str] = set()
    bare_app_core = False
    paths_aliases: set[str] = {"paths", "core_paths", "_paths", "_core_paths"}
    paths_func_aliases: dict[str, str] = {}
    sys_aliases: set[str] = set()
    sys_path_aliases: set[str] = set()
    importlib_aliases: set[str] = set()
    import_module_aliases: set[str] = set()
    output_read_aliases: set[str] = set()
    db_mod_aliases: dict[str, str] = {}
    db_symbol_aliases: dict[str, str] = {}
    pandas_aliases: set[str] = set()
    pandas_sql_aliases: dict[str, str] = {}
    quote_mod_aliases: dict[str, str] = {}
    quote_symbol_aliases: dict[str, str] = {}

    def add(rule: str, sym: str) -> None:
        if rule == "R6_FORBIDDEN_QUOTE" and _is_provider_r6_exempt(sym, r6_allowed):
            return
        hits.add((rel_path, rule, sym))

    def check_module_name(mod_name: str, check_plugin_id: bool = True) -> None:
        if mod_name.startswith("app.core."):
            sub = mod_name.split(".")[2]
            if sub not in ALLOWED_CORE_MODULES:
                add("R1_CORE_IMPORT", mod_name)
        elif check_plugin_id and mod_name.startswith("app.plugins."):
            other = mod_name.split(".")[2]
            if other != plugin_id and other not in declared:
                add("R3_CROSS_PLUGIN_OUTPUT", f"import_plugin:{other}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                asname = alias.asname or name.split(".")[0]
                if name == "app.core":
                    if alias.asname:
                        core_root_aliases.add(alias.asname)
                    else:
                        bare_app_core = True
                elif name == "app.core.paths":
                    paths_aliases.add(alias.asname or "paths")
                else:
                    check_module_name(name)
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
                    if alias.name in {"plugin_out_dir", "plugin_output_file", "plugin_cache_path"}:
                        paths_func_aliases[alias.asname or alias.name] = alias.name
            elif mod == "app.plugins":
                for alias in node.names:
                    if alias.name != plugin_id and alias.name not in declared:
                        add("R3_CROSS_PLUGIN_OUTPUT", f"import_plugin:{alias.name}")
            else:
                check_module_name(mod)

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
                    if _resolve_str_expr(node.value.args[1], str_consts) == "output_read":
                        for t in node.targets:
                            if isinstance(t, ast.Name):
                                output_read_aliases.add(t.id)

    sys_path_dotted = {f"{s}.path" for s in sys_aliases | {"sys"}}

    def is_sys_path(expr: ast.AST) -> bool:
        return (_dotted_name(expr) in sys_path_dotted) or (isinstance(expr, ast.Name) and expr.id in sys_path_aliases)

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name):
                if node.value.id in core_root_aliases and node.attr not in ALLOWED_CORE_MODULES:
                    add("R1_CORE_IMPORT", f"app.core.{node.attr}")
                if node.value.id in pandas_aliases and node.attr in _PANDAS_SQL_FUNCS:
                    add("R5_FORBIDDEN_DB", f"pandas.{node.attr}")
            elif bare_app_core and _dotted_name(node.value) == "app.core" and node.attr not in ALLOWED_CORE_MODULES:
                add("R1_CORE_IMPORT", f"app.core.{node.attr}")

        if isinstance(node, ast.AugAssign) and is_sys_path(node.target):
            add("R2_SYS_PATH", "sys.path.+=")
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if is_sys_path(t.value if isinstance(t, ast.Subscript) else t):
                    add("R2_SYS_PATH", "sys.path.assign")
        elif isinstance(node, ast.Delete):
            for t in node.targets:
                if isinstance(t, ast.Subscript) and is_sys_path(t.value):
                    add("R2_SYS_PATH", "sys.path.assign")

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

        if isinstance(node, ast.Name) and node.id in _QUOTE_SYMBOL_NAMES and node.id not in quote_symbol_aliases:
            add("R6_FORBIDDEN_QUOTE", node.id)

        if isinstance(node, ast.Call):
            fn_dotted = _dotted_name(node.func)
            if isinstance(node.func, ast.Attribute) and node.func.attr in _SYS_PATH_MUTATION_METHODS:
                if is_sys_path(node.func.value):
                    add("R2_SYS_PATH", f"sys.path.{node.func.attr}")

            is_import_mod = (
                (isinstance(node.func, ast.Name) and node.func.id in import_module_aliases)
                or (fn_dotted in {f"{imp}.import_module" for imp in importlib_aliases | {"importlib"}})
            )
            if is_import_mod and node.args:
                mod_arg = _resolve_str_expr(node.args[0], str_consts)
                if mod_arg:
                    check_module_name(mod_arg)
                    top = mod_arg.split(".")[0]
                    if top in _DB_ROOT_MODULES or _match_prefix(mod_arg, _DB_DOTTED_MODULES):
                        add("R5_FORBIDDEN_DB", mod_arg)
                    if top in _QUOTE_ROOT_MODULES or _match_prefix(mod_arg, _QUOTE_DOTTED_MODULES):
                        add("R6_FORBIDDEN_QUOTE", mod_arg)

            or_arg = node.args[0] if node.args else next(
                (kw.value for kw in node.keywords if kw.arg == "plugin_id"), None
            )
            if (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "output_read")
                or (isinstance(node.func, ast.Name) and node.func.id in output_read_aliases)
            ) and or_arg is not None and not _is_own_plugin_id_expr(or_arg):
                target = _resolve_str_expr(or_arg, str_consts) or "<dynamic>"
                if target != plugin_id and target not in declared:
                    add("R3_CROSS_PLUGIN_OUTPUT", f"output_read:{target}")

            paths_fn: str | None = None
            if isinstance(node.func, ast.Name) and node.func.id in paths_func_aliases:
                paths_fn = paths_func_aliases[node.func.id]
            elif isinstance(node.func, ast.Attribute) and node.func.attr in {
                "plugin_out_dir", "plugin_output_file", "plugin_cache_path",
            } and isinstance(node.func.value, ast.Name) and node.func.value.id in paths_aliases:
                paths_fn = node.func.attr
            pf_arg = node.args[0] if node.args else next(
                (kw.value for kw in node.keywords if kw.arg == "plugin_id"), None
            )
            if paths_fn and pf_arg is not None and not _is_own_plugin_id_expr(pf_arg):
                target = _resolve_str_expr(pf_arg, str_consts) or "<dynamic>"
                if target != plugin_id and target not in declared:
                    add("R3_CROSS_PLUGIN_OUTPUT", f"{paths_fn}:{target}")

            if isinstance(node.func, ast.Name):
                if node.func.id in db_symbol_aliases:
                    add("R5_FORBIDDEN_DB", db_symbol_aliases[node.func.id])
                elif node.func.id in _DB_BARE_CALLS:
                    add("R5_FORBIDDEN_DB", node.func.id)
                if node.func.id in pandas_sql_aliases:
                    add("R5_FORBIDDEN_DB", pandas_sql_aliases[node.func.id])
                if node.func.id in quote_symbol_aliases:
                    add("R6_FORBIDDEN_QUOTE", quote_symbol_aliases[node.func.id])
            elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                owner = node.func.value.id
                if (owner in db_mod_aliases or owner in _DB_ROOT_MODULES) and node.func.attr in _DB_CALL_ATTRS:
                    canon_owner = db_mod_aliases.get(owner, owner)
                    add("R5_FORBIDDEN_DB", f"{canon_owner}.{node.func.attr}")
                if owner in quote_mod_aliases:
                    add("R6_FORBIDDEN_QUOTE", f"{quote_mod_aliases[owner]}.{node.func.attr}")
            elif fn_dotted:
                dotted_db = _match_prefix(fn_dotted, _DB_DOTTED_MODULES)
                if dotted_db and fn_dotted.rsplit(".", 1)[-1] in _DB_CALL_ATTRS:
                    add("R5_FORBIDDEN_DB", fn_dotted)

    return hits


def _scan_py_entry(
    path_str: str, rel_path: str, mtime_ns: int, size: int, now_ns: int,
    plugin_id: str, declared_key: frozenset[str], known_key: frozenset[str],
    plugin_kind: str, provides_key: frozenset[str],
) -> frozenset[tuple[str, str, str]]:
    if now_ns - mtime_ns < _RECENT_MTIME_WINDOW_NS:
        with open(path_str, "rb") as fp:
            raw = fp.read()
        cache_key: tuple = ("hash", path_str, rel_path, hashlib.blake2b(raw, digest_size=16).digest(), plugin_id, declared_key, known_key, plugin_kind, provides_key)
        with _AST_SCAN_LOCK:
            if (cached := _AST_SCAN_CACHE.get(cache_key)) is not None:
                return cached
        src = raw.decode("utf-8", errors="replace")
    else:
        cache_key = ("stat", path_str, rel_path, mtime_ns, size, plugin_id, declared_key, known_key, plugin_kind, provides_key)
        with _AST_SCAN_LOCK:
            if (cached := _AST_SCAN_CACHE.get(cache_key)) is not None:
                return cached
        with open(path_str, "r", encoding="utf-8", errors="replace") as fp:
            src = fp.read()
    hits = frozenset(scan_plugin_source(src, rel_path, plugin_id, set(declared_key), set(known_key), plugin_kind=plugin_kind, provides=set(provides_key)))
    with _AST_SCAN_LOCK:
        if len(_AST_SCAN_CACHE) >= _AST_SCAN_CACHE_MAX:
            _AST_SCAN_CACHE.clear()
        _AST_SCAN_CACHE[cache_key] = hits
    return hits


def scan_plugin_file(
    py_path: Path, rel_path: str, plugin_id: str,
    declared_targets: set[str] | None = None, all_plugin_ids: set[str] | None = None,
    *, plugin_kind: str = "domain", provides: set[str] | None = None,
) -> set[tuple[str, str, str]]:
    """线程安全带缓存的插件文件 AST 扫描；近 2s 修改文件改用 blake2b 内容摘要作键防粗粒度时钟命中旧值。"""
    path_str = os.path.abspath(str(py_path))
    st = os.stat(path_str)
    return set(_scan_py_entry(
        path_str, rel_path, st.st_mtime_ns, st.st_size, time.time_ns(),
        plugin_id, frozenset(declared_targets or ()), frozenset(all_plugin_ids or ()),
        plugin_kind, frozenset(provides or ()),
    ))


def _iter_plugin_py(pdir_str: str, rel_prefix: str) -> list[tuple[str, str, int, int]]:
    out: list[tuple[str, str, int, int]] = []
    stack: list[tuple[str, str]] = [(pdir_str, rel_prefix)]
    while stack:
        cur_dir, cur_rel = stack.pop()
        with os.scandir(cur_dir) as it:
            for e in it:
                name = e.name
                if e.is_dir(follow_symlinks=False):
                    if name not in _SKIP_SCAN_DIRS:
                        stack.append((e.path, f"{cur_rel}/{name}"))
                elif name.endswith(".py"):
                    st = e.stat(follow_symlinks=False)
                    out.append((e.path, f"{cur_rel}/{name}", st.st_mtime_ns, st.st_size))
    return out


def _read_manifest_meta(pjson_str: str, now_ns: int) -> tuple[frozenset[str], str, frozenset[str]] | None:
    try:
        st = os.stat(pjson_str)
    except OSError:
        return None
    fresh = (now_ns - st.st_mtime_ns) >= _RECENT_MTIME_WINDOW_NS
    mkey = (pjson_str, st.st_mtime_ns, st.st_size)
    if fresh:
        with _AST_SCAN_LOCK:
            if (cached := _MANIFEST_META_CACHE.get(mkey)) is not None:
                return cached
    with open(pjson_str, "r", encoding="utf-8") as fp:
        data = json.load(fp)
    meta = (frozenset(_extract_declared_targets(data)), str(data.get("kind", "domain")), frozenset(data.get("provides") or ()))
    if fresh:
        with _AST_SCAN_LOCK:
            if len(_MANIFEST_META_CACHE) >= 256:
                _MANIFEST_META_CACHE.clear()
            _MANIFEST_META_CACHE[mkey] = meta
    return meta


def scan_plugin_dir(
    plugin_dir: Path | str, plugin_id: str, declared_key: frozenset[str],
    known_key: frozenset[str], plugin_kind: str = "domain", provides_key: frozenset[str] = frozenset(),
) -> set[tuple[str, str, str]]:
    """快速扫描单个插件目录下所有非测试 .py 文件（使用 os.scandir 零额外 stat）。"""
    pdir_str, now_ns = os.path.abspath(str(plugin_dir)), time.time_ns()
    hits: set[tuple[str, str, str]] = set()
    for path_str, rel, mtime_ns, size in _iter_plugin_py(pdir_str, f"app/plugins/{plugin_id}"):
        hits.update(_scan_py_entry(path_str, rel, mtime_ns, size, now_ns, plugin_id, declared_key, known_key, plugin_kind, provides_key))
    return hits


def scan_all_plugins(root: Path | None = None) -> set[tuple[str, str, str]]:
    """扫描 app/plugins/<id>/**/*.py（排除 tests/ 与 __pycache__/）。"""
    base = os.path.abspath(str(root)) if root is not None else str(Path(__file__).resolve().parents[2])
    plugins_dir = os.path.join(base, "app", "plugins")
    if not os.path.isdir(plugins_dir):
        return set()
    now_ns = time.time_ns()
    entries: list[tuple[str, str, tuple[frozenset[str], str, frozenset[str]]]] = []
    with os.scandir(plugins_dir) as it:
        for d in it:
            if d.is_dir(follow_symlinks=False) and (meta := _read_manifest_meta(os.path.join(d.path, "plugin.json"), now_ns)) is not None:
                entries.append((d.name, d.path, meta))
    known_key = frozenset(name for name, _, _ in entries)
    all_hits: set[tuple[str, str, str]] = set()
    for pid, pdir_str, (declared_key, p_kind, provides_key) in entries:
        for path_str, rel, mtime_ns, size in _iter_plugin_py(pdir_str, f"app/plugins/{pid}"):
            all_hits.update(_scan_py_entry(path_str, rel, mtime_ns, size, now_ns, pid, declared_key, known_key, p_kind, provides_key))
    return all_hits


def find_forbidden_db_usage(source: str) -> list[str]:
    """静态扫描插件源码里的直连数据库写法（单源 AST 扫描器薄封装）。"""
    return sorted({sym for _, rule, sym in scan_plugin_source(source, "<snippet>", "__snippet__") if rule == "R5_FORBIDDEN_DB"})


def find_forbidden_quote_usage(source: str) -> list[str]:
    """静态扫描插件源码里自己连行情源/外网 HTTP 的写法（单源 AST 扫描器薄封装）。"""
    return sorted({sym for _, rule, sym in scan_plugin_source(source, "<snippet>", "__snippet__") if rule == "R6_FORBIDDEN_QUOTE"})


def find_forbidden_lib_usage(source: str) -> list[str]:
    """静态扫描口径库的 import 期副作用（CONTRACT §8.1）。"""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [pat for pat in FORBIDDEN_LIB_IMPORT_PATTERNS if pat in source]
    hits: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Compare) and isinstance(stmt.test.left, ast.Name) and stmt.test.left.id == "__name__":
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call):
                name = _dotted_name(node.func) or ""
                if name in FORBIDDEN_LIB_IMPORT_PATTERNS and name not in hits:
                    hits.append(name)
    return hits
