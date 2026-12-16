# -*- coding: utf-8 -*-
"""插件模块加载、ContextVar 绑定与线程安全 TTL 缓存。"""
from __future__ import annotations

import importlib
import importlib.util
import sys
import threading
import time
from collections import OrderedDict
from contextvars import ContextVar
from pathlib import Path
from typing import Any


def load_sibling_module(anchor_file: str | Path, pkg_name: str, plugin_id: str, mod_name: str) -> Any:
    """三层回退加载同目录兄弟模块，兼容包导入与直接文件路径加载。"""
    for mod, pkg in ((f".{mod_name}", pkg_name), (f"app.plugins.{plugin_id}.{mod_name}", None)):
        if pkg is None or pkg_name:
            try:
                return importlib.import_module(mod, package=pkg)
            except Exception:
                pass
    mod_path = Path(anchor_file).resolve().parent / f"{mod_name}.py"
    alias = f"_panel_v2_{plugin_id}_{mod_name}"
    spec = importlib.util.spec_from_file_location(alias, mod_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load sibling module: {mod_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception:
        sys.modules.pop(alias, None)
        raise
    return mod


class CtxBinder:
    """保存插件模块级默认 ctx 与当前请求 ContextVar ctx。"""

    def __init__(self, name: str) -> None:
        self._var: ContextVar[Any] = ContextVar(name, default=None)
        self.default_ctx: Any = None

    def bind(self, ctx: Any) -> None:
        self.default_ctx = ctx

    def active(self, ctx: Any = None) -> Any:
        return ctx or self._var.get() or self.default_ctx


class TTLCache:
    """进程内线程安全 LRU + TTL 缓存。"""

    def __init__(self, max_size: int = 64) -> None:
        self.max_size = max(1, int(max_size))
        self._data: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Any, ttl: float) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._data.get(key)
            if hit is None or now - hit[0] > ttl:
                if hit is not None:
                    self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return hit[1]

    def set(self, key: Any, val: Any) -> None:
        with self._lock:
            self._data[key] = (time.monotonic(), val)
            self._data.move_to_end(key)
            while len(self._data) > self.max_size:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
