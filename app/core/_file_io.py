# -*- coding: utf-8 -*-
"""app/core/_file_io.py · 纯标准库文件互斥锁、备份与原子写原语。

不含任何业务逻辑；由 `app/core/contract.py` 统一转口给声明权限的域层（如 `paper`）使用。
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Optional

try:
    import msvcrt  # noqa: F401 - Windows 生产路径
except ImportError:
    msvcrt = None

try:
    import fcntl  # noqa: F401 - POSIX 开发路径
except ImportError:
    fcntl = None


class FileLockTimeout(Exception):
    """锁等待超时（调用方捕获后静默降级/告警，不得无限重试）。"""


def lock_path_for(target_path) -> str:
    """<any>.json → <any>.json.lock（与目标文件同目录，权限随父目录）。"""
    return str(target_path) + ".lock"


@contextlib.contextmanager
def exclusive_lock(target, timeout_s: float = 10.0, poll_s: float = 0.05):
    """跨进程排他锁上下文管理器。"""
    sentinel = lock_path_for(target)
    os.makedirs(os.path.dirname(sentinel) or ".", exist_ok=True)
    fd = os.open(sentinel, os.O_CREAT | os.O_RDWR)
    acquired = False
    deadline = time.monotonic() + max(timeout_s, 0.0)
    try:
        while True:
            try:
                if msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    break
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise FileLockTimeout(
                        f"file lock 超时（>{timeout_s:.1f}s）：{sentinel}"
                    ) from None
                time.sleep(poll_s)
        yield sentinel
    finally:
        if acquired:
            try:
                if msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def prune_backups(folder: Path, prefix: str, keep: int = 200) -> None:
    """保留最近 keep 份同前缀备份（从旧到新删）。失败静默。"""
    try:
        cand = sorted(folder.glob(prefix + "*"), key=lambda p: p.name)
        if len(cand) > keep:
            for old in cand[:-keep]:
                try:
                    os.remove(old)
                except OSError:
                    pass
    except OSError:
        pass


def backup_file_to_dir(
    src: Path,
    backup_dir: Path,
    tag: str,
    stamp: str,
    keep: int = 200,
) -> Optional[Path]:
    """把 src 复制一份到 backup_dir/<stem>.<tag>.<stamp><suffix>，失败返回 None。"""
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        dst = backup_dir / f"{src.stem}.{tag}.{stamp}{src.suffix}"
        shutil.copy2(src, dst)
        prune_backups(backup_dir, f"{src.stem}.{tag}.", keep=keep)
        return dst
    except OSError:
        return None


def copy_file_to_dir(src: Path, dst_dir: Path) -> bool:
    """复制单个文件到 dst_dir（按需创建目录）。"""
    try:
        dst_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    try:
        if src.is_file():
            shutil.copy2(src, dst_dir / src.name)
            return True
    except OSError:
        pass
    return False


def _replace_retry(src: Path, dst: Path, retries: int = 6, poll_s: float = 0.05) -> None:
    """Windows 原子替换 + 短重试，仍失败则抛出。"""
    last = None
    for _ in range(max(1, retries)):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:  # noqa: BLE001
            last = exc
            time.sleep(poll_s)
    if last is not None:
        raise last


def atomic_write_json_file(
    path: Path,
    payload: str | dict[str, Any] | list[Any],
    *,
    indent: Optional[int] = None,
    retries: int = 6,
    poll_s: float = 0.05,
) -> None:
    """原子写文本或 JSON 对象：tmp(pid+thread) → fsync → os.replace 重试；失败抛异常。"""
    text = (
        payload
        if isinstance(payload, str)
        else json.dumps(payload, ensure_ascii=False, indent=indent)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        _replace_retry(tmp, path, retries=retries, poll_s=poll_s)
    finally:
        if tmp.exists():
            try:
                os.remove(tmp)
            except OSError:
                pass


def append_jsonl_line(path: Path, line: str) -> None:
    """按行追加 UTF-8 JSONL 到 path。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
