# -*- coding: utf-8 -*-
"""纯标准库文件互斥锁、备份与原子写原语。"""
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
    import msvcrt  # noqa: F401
except ImportError:
    msvcrt = None

try:
    import fcntl  # noqa: F401
except ImportError:
    fcntl = None


class FileLockTimeout(Exception):
    """锁等待超时。"""


def lock_path_for(target_path) -> str:
    return str(target_path) + ".lock"


@contextlib.contextmanager
def exclusive_lock(target, timeout_s: float = 10.0, poll_s: float = 0.05):
    sentinel = lock_path_for(target)
    os.makedirs(os.path.dirname(sentinel) or ".", exist_ok=True)
    fd = os.open(sentinel, os.O_CREAT | os.O_RDWR)
    acquired, deadline = False, time.monotonic() + max(timeout_s, 0.0)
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
                    raise FileLockTimeout(f"file lock 超时（>{timeout_s:.1f}s）：{sentinel}") from None
                time.sleep(poll_s)
        yield sentinel
    finally:
        if acquired:
            with contextlib.suppress(OSError):
                if msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def prune_backups(folder: Path, prefix: str, keep: int = 200) -> None:
    with contextlib.suppress(OSError):
        cand = sorted(folder.glob(prefix + "*"), key=lambda p: p.name)
        for old in cand[:-keep] if len(cand) > keep else ():
            with contextlib.suppress(OSError):
                os.remove(old)


def backup_file_to_dir(src: Path, backup_dir: Path, tag: str, stamp: str, keep: int = 200) -> Optional[Path]:
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        dst = backup_dir / f"{src.stem}.{tag}.{stamp}{src.suffix}"
        shutil.copy2(src, dst)
        prune_backups(backup_dir, f"{src.stem}.{tag}.", keep=keep)
        return dst
    except OSError:
        return None


def copy_file_to_dir(src: Path, dst_dir: Path) -> bool:
    with contextlib.suppress(OSError):
        dst_dir.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        if src.is_file():
            shutil.copy2(src, dst_dir / src.name)
            return True
    return False


def _replace_retry(src: Path, dst: Path, retries: int = 6, poll_s: float = 0.05) -> None:
    last = None
    for _ in range(max(1, retries)):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            last = exc
            time.sleep(poll_s)
    if last is not None:
        raise last


def atomic_write_json_file(
    path: Path, payload: str | dict[str, Any] | list[Any], *,
    indent: Optional[int] = None, retries: int = 6, poll_s: float = 0.05,
) -> None:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=indent)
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
            with contextlib.suppress(OSError):
                os.remove(tmp)


def append_jsonl_line(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
