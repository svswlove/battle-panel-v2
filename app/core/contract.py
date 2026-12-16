"""插件总线契约门面：加载器、依赖拓扑、运行时钩子表，并转口 manifest / context / arch_guard。

唯一权威：docs/CONTRACT.md（manifest_version=1）。
"""
from __future__ import annotations

import importlib.util
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import APIRouter

from app.core._file_io import (
    FileLockTimeout,
    append_jsonl_line,
    atomic_write_json_file,
    backup_file_to_dir,
    copy_file_to_dir,
    exclusive_lock,
    lock_path_for,
    prune_backups,
)
from app.core.arch_guard import (
    ALLOWED_CORE_MODULES,
    KNOWN_RULES,
    find_forbidden_db_usage,
    find_forbidden_lib_usage,
    find_forbidden_quote_usage,
    scan_all_plugins,
    scan_plugin_file,
    scan_plugin_source,
)
from app.core.context import (
    _JSON_CACHE_LOCK,
    _JSON_READ_CACHE,
    _LIB_IMPORT_LOCK,
    PluginContext,
    _loads_json_bytes,
    _read_json_file,
    invalidate_json_cache,
)
from app.core.manifest import (
    CARD_ID_RE,
    CORE_VERSION,
    FORBIDDEN_LIB_IMPORT_PATTERNS,
    KNOWN_PLUGIN_KINDS,
    KNOWN_PROVIDER_CAPABILITIES,
    MANIFEST_FILENAME,
    MANIFEST_VERSION,
    MODULE_RE,
    PLUGIN_ID_RE,
    SENSITIVE_KEY_RE,
    BackendSpec,
    CardSpec,
    ContractError,
    FrontendSpec,
    LockTimeoutError,
    Manifest,
    NavSpec,
    _as_list,
    _as_str,
    _parse_backend,
    _parse_frontend,
    _parse_nav,
    _require,
    _ver_tuple,
    load_manifest,
    scrub,
    validate_manifest,
    version_cmp,
)
from app.core.sim_clock import SimContext, get_sim_context, is_replay

# 核心钩子注册表：供插件向 core 控制面注册可调用入口。
_HOOKS: dict[str, Any] = {}


def register_hook(name: str, fn: Any) -> None:
    """注册一个受控运行时钩子（如 news.ingest / ops.run_script）。"""
    key = _as_str(name, "hook.name")
    if not callable(fn):
        raise ValueError(f"hook {key} 必须可调用")
    _HOOKS[key] = fn


def get_hook(name: str) -> Any:
    """按名字取已注册钩子；未注册返回 None。"""
    return _HOOKS.get(name)


@dataclass
class LoadedPlugin:
    manifest: Manifest
    ctx: PluginContext
    router: APIRouter
    load_ms: float
    root_router: APIRouter | None = None


def resolve_plugin_order(
    manifests: list[Manifest],
) -> tuple[list[Manifest], dict[str, str]]:
    """校验已启用插件的 depends（缺失/未启用/循环），返回 (拓扑有序列表, {失败插件id: 原因})。"""
    by_id: dict[str, Manifest] = {m.id: m for m in manifests}
    errors: dict[str, str] = {}

    cap_owner: dict[str, str] = {}
    for m in sorted(manifests, key=lambda item: item.id):
        if not m.provides:
            continue
        for cap in m.provides:
            owner = cap_owner.get(cap)
            if owner is not None and owner != m.id:
                errors[m.id] = f"能力冲突: 能力 {cap} 已被插件 {owner} 声明"
                break
        if m.id not in errors:
            for cap in m.provides:
                cap_owner[cap] = m.id

    changed = True
    while changed:
        changed = False
        for m in manifests:
            if m.id in errors:
                continue
            for dep in m.depends:
                if dep not in by_id:
                    errors[m.id] = f"缺少前置依赖插件或未启用: {dep}"
                    changed = True
                    break
                if dep in errors:
                    errors[m.id] = f"前置依赖 {dep} 校验失败"
                    changed = True
                    break

    valid_ids = [m.id for m in manifests if m.id not in errors]
    valid_set = set(valid_ids)
    indegree: dict[str, int] = {pid: 0 for pid in valid_ids}
    dependents: dict[str, list[str]] = {pid: [] for pid in valid_ids}
    for pid in valid_ids:
        for dep in by_id[pid].depends:
            if dep in valid_set:
                indegree[pid] += 1
                dependents[dep].append(pid)

    def _order_key(pid: str) -> tuple[int, str]:
        return (0 if by_id[pid].kind == "provider" else 1, pid)

    ready = sorted((pid for pid, deg in indegree.items() if deg == 0), key=_order_key)
    ordered: list[Manifest] = []
    while ready:
        cur = ready.pop(0)
        ordered.append(by_id[cur])
        for nxt in dependents[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)
        ready.sort(key=_order_key)

    for pid in valid_ids:
        if by_id[pid] not in ordered:
            errors[pid] = f"检测到循环依赖（涉及 {pid} -> {list(by_id[pid].depends)}）"

    return ordered, errors


def check_depends_graph(manifests: dict[str, Manifest]) -> dict[str, str]:
    """检查插件依赖图并返回 {失败插件id: 错误原因}。"""
    _, errors = resolve_plugin_order(list(manifests.values()))
    return errors


def _enforce_plugin_arch_guard(plugin_dir: Path, manifest: Manifest) -> None:
    """加载期运行前静态架构守门：发现任一 AST 违规直接拒绝加载。"""
    declared = set(manifest.depends) | set(manifest.outputs_read)
    parent = plugin_dir.parent
    known_ids = (
        {d.name for d in parent.iterdir() if d.is_dir() and (d / MANIFEST_FILENAME).is_file()}
        if parent.is_dir()
        else set()
    ) | {manifest.id}
    hits: set[tuple[str, str, str]] = set()
    for py_file in sorted(plugin_dir.rglob("*.py")):
        if "tests" in py_file.parts or "__pycache__" in py_file.parts:
            continue
        rel = f"app/plugins/{manifest.id}/{py_file.relative_to(plugin_dir).as_posix()}"
        hits.update(
            scan_plugin_file(
                py_file,
                rel,
                manifest.id,
                declared,
                known_ids,
                plugin_kind=manifest.kind,
                provides=set(manifest.provides),
            )
        )
    if hits:
        detail = "; ".join(f"{r}:{s}@{f}" for f, r, s in sorted(hits)[:5])
        raise ContractError(f"架构守门拒载 ({manifest.id}): {detail}")


def load_plugin(plugin_dir: Path, core_version: str = CORE_VERSION) -> LoadedPlugin:
    """validate → arch_guard → import backend → register(ctx) → APIRouter 校验。"""
    plugin_dir = Path(plugin_dir).resolve()
    started = time.perf_counter()
    manifest = load_manifest(plugin_dir, core_version=core_version)

    backend_path = plugin_dir / f"{manifest.backend.module}.py"
    if not backend_path.is_file():
        raise ContractError(f"缺少后端模块: {backend_path.name}")

    _enforce_plugin_arch_guard(plugin_dir, manifest)

    module_name = f"_panel_v2_plugin_{manifest.id}_{manifest.backend.module}"
    spec = importlib.util.spec_from_file_location(module_name, backend_path)
    if spec is None or spec.loader is None:
        raise ContractError(f"无法为 {backend_path} 建立 import spec")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        sys.modules.pop(module_name, None)
        raise ContractError(f"backend 导入失败: {type(exc).__name__}: {exc}") from exc

    entry = getattr(module, manifest.backend.entry, None)
    if not callable(entry):
        sys.modules.pop(module_name, None)
        raise ContractError(f"backend 缺少入口函数 {manifest.backend.entry}(ctx)")

    ctx = PluginContext(manifest)
    try:
        router = entry(ctx)
    except Exception as exc:
        sys.modules.pop(module_name, None)
        raise ContractError(f"{manifest.backend.entry}(ctx) 执行失败: {type(exc).__name__}: {exc}") from exc

    if not isinstance(router, APIRouter):
        sys.modules.pop(module_name, None)
        raise ContractError(
            f"{manifest.backend.entry}(ctx) 必须返回 fastapi.APIRouter，实际 {type(router).__name__}"
        )

    root_router: APIRouter | None = None
    if manifest.backend.root_entry:
        root_fn = getattr(module, manifest.backend.root_entry, None)
        if not callable(root_fn):
            sys.modules.pop(module_name, None)
            raise ContractError(f"backend 缺少根挂载入口 {manifest.backend.root_entry}(ctx)")
        try:
            root_router = root_fn(ctx)
        except Exception as exc:
            sys.modules.pop(module_name, None)
            raise ContractError(
                f"{manifest.backend.root_entry}(ctx) 执行失败: {type(exc).__name__}: {exc}"
            ) from exc
        if not isinstance(root_router, APIRouter):
            sys.modules.pop(module_name, None)
            raise ContractError(
                f"{manifest.backend.root_entry}(ctx) 必须返回 fastapi.APIRouter，实际 {type(root_router).__name__}"
            )

    return LoadedPlugin(
        manifest=manifest,
        ctx=ctx,
        router=router,
        load_ms=round((time.perf_counter() - started) * 1000, 2),
        root_router=root_router,
    )


__all__ = [
    "ALLOWED_CORE_MODULES",
    "BackendSpec",
    "CARD_ID_RE",
    "CORE_VERSION",
    "CardSpec",
    "ContractError",
    "FORBIDDEN_LIB_IMPORT_PATTERNS",
    "FileLockTimeout",
    "FrontendSpec",
    "KNOWN_PLUGIN_KINDS",
    "KNOWN_PROVIDER_CAPABILITIES",
    "KNOWN_RULES",
    "LoadedPlugin",
    "LockTimeoutError",
    "MANIFEST_FILENAME",
    "MANIFEST_VERSION",
    "MODULE_RE",
    "Manifest",
    "NavSpec",
    "PLUGIN_ID_RE",
    "PluginContext",
    "SENSITIVE_KEY_RE",
    "SimContext",
    "append_jsonl_line",
    "atomic_write_json_file",
    "backup_file_to_dir",
    "check_depends_graph",
    "copy_file_to_dir",
    "exclusive_lock",
    "find_forbidden_db_usage",
    "find_forbidden_lib_usage",
    "find_forbidden_quote_usage",
    "get_hook",
    "get_sim_context",
    "invalidate_json_cache",
    "is_replay",
    "load_manifest",
    "load_plugin",
    "lock_path_for",
    "prune_backups",
    "register_hook",
    "resolve_plugin_order",
    "scan_all_plugins",
    "scan_plugin_file",
    "scan_plugin_source",
    "scrub",
    "validate_manifest",
    "version_cmp",
]
