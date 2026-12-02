# -*- coding: utf-8 -*-
"""amv 插件 · 口径状态端点测试（2026-11-20，从 app/core/tests 迁入）。

为什么在这：口径判断读的是 `amv_board.db::store_meta`，这张表属于 amv 插件的域。
原先放在 core 时被 `test_core_main_does_not_hardcode_business_tables` 拦下
（core 一旦出现业务词/业务表就算越界），迁到插件后两边都干净。

覆盖：
1. 真 AMV 库（engine 含 v9）→ is_amv=True、message=None；
2. 替代口径（engine 不含 v9）→ is_amv=False、message 带 caliber；
3. 有库但没写 engine → is_amv=False、message 说明「未写 engine 标记」；
4. 库不存在 / 无 store_meta 表 → ok=False、message 以「口径状态不可读」开头，绝不抛；
5. 端点 HTTP 层：读不到也回 200（提示条不能把面板拖成故障页）。

全部用 tmp_path 造迷你库，不读写生产 `data/amv_board.db`。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient

from app.core.main import app
from app.plugins.amv import backend as amv


class _Ctx:
    """假 ctx：只实现本模块用到的 `db_read`。

    db 为 None 时复刻「插件库不可读」——`_db_read` 会把它包成 HTTPException(503)，
    正好对应生产里 manifest 未声明/文件缺失的情形。
    """

    def __init__(self, db: Optional[Path]) -> None:
        self._db = db

    def db_read(self, name: str) -> Any:
        if self._db is None:
            raise FileNotFoundError("no such db: %s" % name)
        return sqlite3.connect(str(self._db))


def _mk_db(path: Path, rows: dict[str, str], table: str = "store_meta") -> Path:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE %s(key TEXT PRIMARY KEY, value TEXT)" % table)
        conn.executemany("INSERT INTO %s(key, value) VALUES(?, ?)" % table, list(rows.items()))
        conn.commit()
    finally:
        conn.close()
    return path


def test_amv_caliber(tmp_path: Path) -> None:
    db = _mk_db(tmp_path / "a.db", {
        "engine": "v9 死筹源有界递推（复用 amv_store，h/p/k 同源）",
        "caliber": "板块池：ths_board.db",
        "latest_date": "2026-11-20",
    })
    got = amv.build_caliber(_Ctx(db))
    assert got["ok"] is True
    assert got["is_amv"] is True
    assert got["message"] is None
    assert got["latest_date"] == "2026-11-20"


def test_alt_caliber_message(tmp_path: Path) -> None:
    db = _mk_db(tmp_path / "b.db", {
        "engine": "turnover_share v1（非 AMV）",
        "caliber": "成交额份额（eltdx 板块成交额）",
    })
    got = amv.build_caliber(_Ctx(db))
    assert got["ok"] is True
    assert got["is_amv"] is False
    assert "成交额份额" in got["message"]
    assert "不是 AMV" in got["message"]


def test_engine_missing_is_not_amv(tmp_path: Path) -> None:
    db = _mk_db(tmp_path / "c.db", {"caliber": "某个自造口径"})
    got = amv.build_caliber(_Ctx(db))
    assert got["is_amv"] is False
    assert "未写 engine" in got["message"]


def test_missing_db_is_readable_state(tmp_path: Path) -> None:
    got = amv.build_caliber(_Ctx(None))
    assert got["ok"] is False
    assert got["is_amv"] is False
    assert got["message"].startswith("口径状态不可读")


def test_broken_db_not_raise(tmp_path: Path) -> None:
    db = _mk_db(tmp_path / "d.db", {"x": "1"}, table="other_table")
    got = amv.build_caliber(_Ctx(db))
    assert got["ok"] is False
    assert "store_meta" in got["message"] or "口径状态不可读" in got["message"]


def test_endpoint_never_500() -> None:
    """端点读不到也必须 200（提示条只是常驻说明，不能变成故障页）。"""
    r = TestClient(app).get("/api/p/amv/caliber.json")
    assert r.status_code == 200
    body = r.json()
    assert "is_amv" in body
    assert isinstance(body["is_amv"], bool)
