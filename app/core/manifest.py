# -*- coding: utf-8 -*-
"""插件清单校验与版本契约（docs/CONTRACT.md，manifest_version=1）。"""
from __future__ import annotations

import copy, json, os, re, threading, time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core import paths

_MANIFEST_CACHE_LOCK = threading.Lock()
_MANIFEST_CACHE: dict[tuple[str, int, int, str], Manifest] = {}
_MANIFEST_RECENT_NS = 2_000_000_000

CORE_VERSION = "0.5.0"
MANIFEST_VERSION = 1

KNOWN_PLUGIN_KINDS: frozenset[str] = frozenset({"domain", "provider", "extension"})
_LEGACY_PLUGIN_KINDS: frozenset[str] = frozenset({"compat", "panel"})
KNOWN_PROVIDER_CAPABILITIES: frozenset[str] = frozenset({
    "quotes", "quotes_ex", "quotes_f10", "live_quotes", "feed", "amv_live",
})

PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
CARD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.\-]*$")
MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SENSITIVE_KEY_RE = re.compile(r"(token|secret|passw|credential|api[_-]?key|private|auth)", re.I)

# CONTRACT §8.1：口径库必须是纯函数库（import 期无副作用）；加载时静态扫描这些模式。
FORBIDDEN_LIB_IMPORT_PATTERNS: tuple[str, ...] = (
    "sqlite3.connect",
    "pymysql",
    "psycopg",
    "create_engine",
    "urllib.request.urlopen",
    "requests.get",
    "requests.post",
    "socket.socket",
    "threading.Thread",
    "subprocess.Popen",
    "subprocess.run",
)

MANIFEST_FILENAME = "plugin.json"

_KNOWN_DATA_KEYS: frozenset[str] = frozenset({
    "read", "panel", "json", "lib", "quotes", "feed", "paper",
    "text", "parquet", "ops_run", "amv_live", "write", "state", "misc", "jsonl",
    "subprocesses", "outputs",
})


class ContractError(Exception):
    """manifest 或插件加载违反 docs/CONTRACT.md。"""


class LockTimeoutError(RuntimeError):
    """跨进程文件锁等待超时。"""


def _ver_tuple(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for seg in str(value).split("."):
        m = re.match(r"\d+", seg.strip())
        parts.append(int(m.group()) if m else 0)
    return tuple(parts)


def version_cmp(left: str, right: str) -> int:
    """比较点分版本；返回 -1/0/1。非数字段按 0 处理。"""
    a, b = _ver_tuple(left), _ver_tuple(right)
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return (a > b) - (a < b)


@dataclass(frozen=True)
class BackendSpec:
    module: str = "backend"
    entry: str = "register"
    timeout_ms: int = 5000
    permissions: tuple[str, ...] = ()
    mount: str = "plugin"
    root_entry: str = ""


@dataclass(frozen=True)
class CardSpec:
    id: str
    title: str
    slot: str = "main"
    order: int = 100


@dataclass(frozen=True)
class FrontendSpec:
    module: str = "frontend.js"
    cards: tuple[CardSpec, ...] = ()


@dataclass(frozen=True)
class NavSpec:
    """侧栏导航声明（manifest.nav -> shell.js 优先消费）。"""

    label: str
    icon: str = ""
    order: int = 100
    key: str = ""


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    min_core_version: str
    enabled: bool
    kind: str
    backend: BackendSpec
    frontend: FrontendSpec
    data_read: tuple[str, ...]
    panel_read: tuple[str, ...]
    json_read: tuple[str, ...]
    lib_read: tuple[str, ...]
    quotes_read: bool
    feed_read: bool
    paper_read: bool
    amv_live: bool
    text_read: tuple[str, ...]
    ops_run: bool
    data_write: tuple[str, ...]
    state_write: tuple[str, ...]
    misc_write: tuple[str, ...]
    config: dict[str, Any]
    depends: tuple[str, ...]
    directory: Path
    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    jsonl_write: tuple[str, ...] = ()
    subprocesses: tuple[str, ...] = ()
    outputs_read: tuple[str, ...] = ()
    nav: NavSpec | None = None
    parquet_read: tuple[str, ...] = ()
    provides: tuple[str, ...] = ()

    @property
    def panel_write(self) -> tuple[str, ...]:
        """可写的生产 JSON 名（= manifest 的 `data.write`）。"""
        return self.data_write

    def public(self) -> dict[str, Any]:
        """对外清单：不含敏感值、不含原始 manifest 全量。"""
        out = {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "min_core_version": self.min_core_version,
            "enabled": self.enabled,
            "kind": self.kind,
            "backend": {
                "module": self.backend.module,
                "entry": self.backend.entry,
                "timeout_ms": self.backend.timeout_ms,
                "permissions": list(self.backend.permissions),
            },
            "frontend": {
                "module": self.frontend.module,
                "base": f"/plugins/{self.id}/",
                "cards": [
                    {"id": c.id, "title": c.title, "slot": c.slot, "order": c.order}
                    for c in self.frontend.cards
                ],
            },
            "data": {
                "read": list(self.data_read),
                "panel": list(self.panel_read),
                "json": list(self.json_read),
                "lib": list(self.lib_read),
                "quotes": self.quotes_read,
                "feed": self.feed_read,
                "paper": self.paper_read,
                "text": list(self.text_read),
                "parquet": list(self.parquet_read),
                "ops_run": self.ops_run,
                "amv_live": self.amv_live,
                "write": list(self.data_write),
                "state": list(self.state_write),
                "misc": list(self.misc_write),
                "jsonl": list(self.jsonl_write),
                "subprocesses": list(self.subprocesses),
            },
            "config": scrub(self.config),
            "depends": list(self.depends),
        }
        if self.provides:
            out["provides"] = list(self.provides)
        if self.nav is not None:
            nav_doc: dict[str, Any] = {
                "label": self.nav.label,
                "icon": self.nav.icon,
                "order": self.nav.order,
            }
            if self.nav.key:
                nav_doc["key"] = self.nav.key
            out["nav"] = nav_doc
        return out


def scrub(value: Any) -> Any:
    """递归打码 config 中的敏感键。"""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, val in value.items():
            out[key] = "***" if SENSITIVE_KEY_RE.search(str(key)) else scrub(val)
        return out
    if isinstance(value, (list, tuple)):
        return [scrub(v) for v in value]
    return value


def _require(data: dict[str, Any], key: str) -> Any:
    if key not in data:
        raise ContractError(f"manifest 缺少字段: {key}")
    return data[key]


def _as_str(value: Any, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"manifest 字段 {key} 必须是非空字符串")
    return value.strip()


def _as_list(value: Any, key: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ContractError(f"manifest 字段 {key} 必须是数组")
    return list(value)


def _parse_backend(raw: Any) -> BackendSpec:
    if not isinstance(raw, dict):
        raise ContractError("manifest 字段 backend 必须是对象")
    module = _as_str(raw.get("module", "backend"), "backend.module")
    if not MODULE_RE.match(module):
        raise ContractError(f"backend.module 非法: {module}")
    entry = _as_str(raw.get("entry", "register"), "backend.entry")
    if not MODULE_RE.match(entry):
        raise ContractError(f"backend.entry 非法: {entry}")
    timeout_ms = raw.get("timeout_ms", 5000)
    if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or timeout_ms <= 0:
        raise ContractError("backend.timeout_ms 必须是正整数")
    perms = _as_list(raw.get("permissions", []), "backend.permissions")
    for p in perms:
        if not isinstance(p, str):
            raise ContractError("backend.permissions 只能包含字符串")
    mount = raw.get("mount", "plugin")
    if not isinstance(mount, str) or mount.lower() not in ("plugin", "root"):
        raise ContractError("backend.mount 只支持 'plugin' / 'root'，实际: %r" % (mount,))
    mount_l = str(mount).lower()
    root_entry_raw = raw.get("root_entry", "")
    if not isinstance(root_entry_raw, str):
        raise ContractError("backend.root_entry 必须是字符串")
    root_entry = root_entry_raw.strip()
    if root_entry:
        if not MODULE_RE.match(root_entry):
            raise ContractError(f"backend.root_entry 非法: {root_entry}")
        if mount_l == "root":
            raise ContractError("mount=root 插件已挂根路径，不得再声明 root_entry")
    return BackendSpec(
        module=module,
        entry=entry,
        timeout_ms=timeout_ms,
        permissions=tuple(perms),
        mount=mount_l,
        root_entry=root_entry,
    )


def _parse_frontend(raw: Any) -> FrontendSpec:
    if raw is None:
        return FrontendSpec()
    if not isinstance(raw, dict):
        raise ContractError("manifest 字段 frontend 必须是对象")
    module = _as_str(raw.get("module", "frontend.js"), "frontend.module")
    if "/" in module or "\\" in module or module.startswith("."):
        raise ContractError("frontend.module 只能是插件目录内的文件名")
    cards_raw = _as_list(raw.get("cards", []), "frontend.cards")
    cards: list[CardSpec] = []
    seen: set[str] = set()
    for item in cards_raw:
        if not isinstance(item, dict):
            raise ContractError("frontend.cards 每项必须是对象")
        cid = _as_str(_require(item, "id"), "frontend.cards[].id")
        if not CARD_ID_RE.match(cid):
            raise ContractError(f"卡片 id 非法: {cid}")
        if cid in seen:
            raise ContractError(f"卡片 id 重复: {cid}")
        seen.add(cid)
        title = _as_str(_require(item, "title"), "frontend.cards[].title")
        slot = item.get("slot", "main")
        if not isinstance(slot, str) or not slot:
            raise ContractError("frontend.cards[].slot 必须是非空字符串")
        order = item.get("order", 100)
        if not isinstance(order, int) or isinstance(order, bool):
            raise ContractError("frontend.cards[].order 必须是整数")
        cards.append(CardSpec(id=cid, title=title, slot=slot, order=order))
    return FrontendSpec(module=module, cards=tuple(cards))


def _parse_nav(raw: Any) -> NavSpec | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ContractError("manifest 字段 nav 必须是对象")
    label = _as_str(_require(raw, "label"), "nav.label")
    icon = raw.get("icon", "")
    if not isinstance(icon, str):
        raise ContractError("nav.icon 必须是字符串")
    order = raw.get("order", 100)
    if not isinstance(order, int) or isinstance(order, bool):
        raise ContractError("nav.order 必须是整数")
    key = raw.get("key", "")
    if not isinstance(key, str):
        raise ContractError("nav.key 必须是字符串")
    return NavSpec(label=label, icon=icon, order=order, key=key.strip())


def validate_manifest(
    data: Any,
    directory: Path,
    core_version: str = CORE_VERSION,
) -> Manifest:
    """校验 manifest 纯数据；不合法直接抛 ContractError。"""
    if not isinstance(data, dict):
        raise ContractError("plugin.json 顶层必须是对象")

    mv = _require(data, "manifest_version")
    if mv != MANIFEST_VERSION:
        raise ContractError(f"manifest_version 不支持: {mv!r}（核心只接受 {MANIFEST_VERSION}）")

    pid = _as_str(_require(data, "id"), "id")
    if not PLUGIN_ID_RE.match(pid):
        raise ContractError(f"插件 id 非法: {pid}（只允许 [a-z][a-z0-9_]*）")
    if pid != directory.name:
        raise ContractError(f"id 与目录名不一致: id={pid} dir={directory.name}")

    name = _as_str(_require(data, "name"), "name")
    version = _as_str(_require(data, "version"), "version")

    min_core = _as_str(_require(data, "min_core_version"), "min_core_version")
    if version_cmp(min_core, core_version) > 0:
        raise ContractError(f"min_core_version={min_core} 高于核心版本 {core_version}")

    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ContractError("manifest 字段 enabled 必须是布尔值")

    kind = data.get("kind", "domain")
    if not isinstance(kind, str) or not kind.strip():
        raise ContractError("manifest 字段 kind 必须是非空字符串")
    kind = kind.strip()
    if kind not in KNOWN_PLUGIN_KINDS and kind not in _LEGACY_PLUGIN_KINDS:
        raise ContractError(
            f"manifest 字段 kind 非法: {kind!r}（允许 {sorted(KNOWN_PLUGIN_KINDS)}）"
        )

    provides_raw = _as_list(data.get("provides", []), "provides")
    provides: list[str] = []
    for item in provides_raw:
        cap = _as_str(item, "provides[]")
        if cap not in KNOWN_PROVIDER_CAPABILITIES:
            raise ContractError(
                f"provides 含未知能力: {cap!r}（允许 {sorted(KNOWN_PROVIDER_CAPABILITIES)}）"
            )
        if cap not in provides:
            provides.append(cap)
    if provides and kind != "provider":
        raise ContractError(
            f"只有 kind='provider' 的插件可以声明 provides（当前 kind={kind!r}）"
        )

    backend = _parse_backend(_require(data, "backend"))
    frontend = _parse_frontend(data.get("frontend"))

    data_block = data.get("data", {})
    if not isinstance(data_block, dict):
        raise ContractError("manifest 字段 data 必须是对象")
    data_read = _as_list(data_block.get("read", []), "data.read")
    panel_read = _as_list(data_block.get("panel", []), "data.panel")
    json_read = _as_list(data_block.get("json", []), "data.json")
    lib_read = _as_list(data_block.get("lib", []), "data.lib")
    for bool_key in ("quotes", "feed", "paper", "amv_live", "ops_run"):
        val = data_block.get(bool_key, False)
        if not isinstance(val, bool):
            raise ContractError(f"data.{bool_key} 必须是布尔值")
    quotes_read = bool(data_block.get("quotes", False))
    feed_read = bool(data_block.get("feed", False))
    paper_read = bool(data_block.get("paper", False))
    amv_live = bool(data_block.get("amv_live", False))
    ops_run = bool(data_block.get("ops_run", False))
    text_read = _as_list(data_block.get("text", []), "data.text")
    parquet_read = _as_list(data_block.get("parquet", []), "data.parquet")

    unknown_data = sorted(set(data_block) - _KNOWN_DATA_KEYS)
    if unknown_data:
        raise ContractError(
            f"data 含未知字段: {unknown_data}（允许 {sorted(_KNOWN_DATA_KEYS)}）"
        )
    data_write = _as_list(data_block.get("write", []), "data.write")
    state_write = _as_list(data_block.get("state", []), "data.state")
    misc_write = _as_list(data_block.get("misc", []), "data.misc")
    jsonl_write = _as_list(data_block.get("jsonl", []), "data.jsonl")
    subprocesses = _as_list(data_block.get("subprocesses", []), "data.subprocesses")
    outputs_read = _as_list(data_block.get("outputs", []), "data.outputs")
    for item in (
        data_read + panel_read + json_read + lib_read + text_read + parquet_read
        + data_write + state_write + misc_write + jsonl_write + subprocesses + outputs_read
    ):
        if not isinstance(item, str):
            raise ContractError(
                "data.read / data.panel / data.json / data.lib / data.text / data.parquet / data.write / data.jsonl / data.subprocesses / data.outputs 只能包含字符串"
            )

    unknown_write = [n for n in data_write if n not in paths.WRITABLE_PANEL]
    if unknown_write:
        raise ContractError(f"data.write 含白名单外的文件: {unknown_write}（允许 {sorted(paths.WRITABLE_PANEL)}）")
    unknown_state = [n for n in state_write if n not in paths.WRITABLE_STATE and n not in paths.READABLE_STATE]
    if unknown_state:
        raise ContractError(f"data.state 含白名单外的状态文件: {unknown_state}（允许 {sorted(set(paths.WRITABLE_STATE) | set(paths.READABLE_STATE))}）")
    unknown_misc = [n for n in misc_write if n not in paths.WRITABLE_MISC]
    if unknown_misc:
        raise ContractError(f"data.misc 含白名单外的缓存文件: {unknown_misc}（允许 {sorted(paths.WRITABLE_MISC)}）")
    unknown_jsonl = [n for n in jsonl_write if n not in paths.WRITABLE_JSONL]
    if unknown_jsonl:
        raise ContractError(f"data.jsonl 含白名单外的流水文件: {unknown_jsonl}（允许 {sorted(paths.WRITABLE_JSONL)}）")
    unknown_subproc = [n for n in subprocesses if n not in paths.ALLOWED_SUBPROCESSES]
    if unknown_subproc:
        raise ContractError(f"data.subprocesses 含白名单外的命令: {unknown_subproc}（允许 {sorted(paths.ALLOWED_SUBPROCESSES)}）")
    for out_id in outputs_read:
        if not PLUGIN_ID_RE.match(out_id):
            raise ContractError(f"data.outputs 插件 id 非法: {out_id}")
    unknown = [n for n in data_read if n not in paths.READABLE_DB]
    if unknown:
        raise ContractError(f"data.read 含白名单外的库: {unknown}（允许 {sorted(paths.READABLE_DB)}）")
    unknown_panel = [n for n in panel_read if n not in paths.READABLE_PANEL]
    if unknown_panel:
        raise ContractError(f"data.panel 含白名单外的 JSON: {unknown_panel}（允许 {sorted(paths.READABLE_PANEL)}）")
    unknown_json = [n for n in json_read if n not in paths.READABLE_JSON]
    if unknown_json:
        raise ContractError(f"data.json 含白名单外的 JSON: {unknown_json}（允许 {sorted(paths.READABLE_JSON)}）")
    unknown_lib = [n for n in lib_read if n not in paths.READABLE_LIB]
    if unknown_lib:
        raise ContractError(f"data.lib 含白名单外的口径库: {unknown_lib}（允许 {sorted(paths.READABLE_LIB)}）")
    unknown_text = [n for n in text_read if n not in paths.READABLE_TEXT_DIR]
    if unknown_text:
        raise ContractError(f"data.text 含白名单外的文本目录: {unknown_text}（允许 {sorted(paths.READABLE_TEXT_DIR)}）")
    unknown_parquet = [n for n in parquet_read if n not in paths.READABLE_PARQUET_DIR]
    if unknown_parquet:
        raise ContractError(f"data.parquet 含白名单外的 Parquet 目录: {unknown_parquet}（允许 {sorted(paths.READABLE_PARQUET_DIR)}）")

    nav = _parse_nav(data.get("nav"))

    config = data.get("config", {})
    if not isinstance(config, dict):
        raise ContractError("manifest 字段 config 必须是对象")

    depends_raw = _as_list(data.get("depends", []), "depends")
    depends: list[str] = []
    for item in depends_raw:
        dep = _as_str(item, "depends[]")
        if not PLUGIN_ID_RE.match(dep):
            raise ContractError(f"depends 插件 id 非法: {dep}")
        if dep == pid:
            raise ContractError(f"插件 {pid} 不能依赖自身")
        if dep not in depends:
            depends.append(dep)

    return Manifest(
        id=pid,
        name=name,
        version=version,
        min_core_version=min_core,
        enabled=enabled,
        kind=kind,
        backend=backend,
        frontend=frontend,
        data_read=tuple(data_read),
        panel_read=tuple(panel_read),
        json_read=tuple(json_read),
        lib_read=tuple(lib_read),
        quotes_read=quotes_read,
        feed_read=feed_read,
        paper_read=paper_read,
        text_read=tuple(text_read),
        ops_run=ops_run,
        amv_live=amv_live,
        data_write=tuple(data_write),
        state_write=tuple(state_write),
        misc_write=tuple(misc_write),
        config=copy.deepcopy(config),
        depends=tuple(depends),
        directory=directory,
        raw=copy.deepcopy(data),
        jsonl_write=tuple(jsonl_write),
        subprocesses=tuple(subprocesses),
        outputs_read=tuple(outputs_read),
        nav=nav,
        parquet_read=tuple(parquet_read),
        provides=tuple(provides),
    )


def load_manifest(plugin_dir: Path, core_version: str = CORE_VERSION) -> Manifest:
    """读并校验 <plugin_dir>/plugin.json（稳定文件按 mtime/size 缓存，近 2s 改写自动绕过）。"""
    plugin_dir = Path(plugin_dir)
    manifest_path = plugin_dir / MANIFEST_FILENAME
    try:
        st = os.stat(manifest_path)
    except OSError:
        raise ContractError(f"缺少 {MANIFEST_FILENAME}: {manifest_path}")
    fresh = (time.time_ns() - st.st_mtime_ns) >= _MANIFEST_RECENT_NS
    cache_key = (os.path.abspath(str(plugin_dir)), st.st_mtime_ns, st.st_size, core_version)
    if fresh:
        with _MANIFEST_CACHE_LOCK:
            if (cached := _MANIFEST_CACHE.get(cache_key)) is not None:
                return cached
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContractError(f"plugin.json 不是合法 JSON: {exc}") from exc
    manifest = validate_manifest(raw, plugin_dir, core_version=core_version)
    if fresh:
        with _MANIFEST_CACHE_LOCK:
            if len(_MANIFEST_CACHE) >= 256:
                _MANIFEST_CACHE.clear()
            _MANIFEST_CACHE[cache_key] = manifest
    return manifest
