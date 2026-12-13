# -*- coding: utf-8 -*-
"""test_gz_read.py · sim 时光机历史快照 .json.gz 透明解压只读单测"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

from app.plugins.sim import market_data as md_mod
from app.plugins.sim import replay as replay_mod


def test_read_json_ro_supports_plain_and_gz(tmp_path: Path) -> None:
    plain = tmp_path / "snap.json"
    plain.write_text(json.dumps({"k": "plain"}), encoding="utf-8")
    assert replay_mod._read_json_ro(plain) == {"k": "plain"}
    assert md_mod._read_json_ro(plain) == {"k": "plain"}

    # 仅存在 .json.gz 时，传入 .json 路径应自动透明读取 .json.gz
    gz_only_logical = tmp_path / "arch.json"
    gz_real = tmp_path / "arch.json.gz"
    with gzip.open(gz_real, "wt", encoding="utf-8") as fh:
        json.dump({"k": "gz_ok", "n": 42}, fh)

    assert replay_mod._read_json_ro(gz_only_logical) == {"k": "gz_ok", "n": 42}
    assert md_mod._read_json_ro(gz_only_logical) == {"k": "gz_ok", "n": 42}
    assert replay_mod._read_json_ro(gz_real) == {"k": "gz_ok", "n": 42}

    # 损坏文件安全返回 None
    bad = tmp_path / "bad.json.gz"
    bad.write_bytes(b"not-a-gzip-stream")
    assert replay_mod._read_json_ro(tmp_path / "bad.json") is None
    assert md_mod._read_json_ro(tmp_path / "bad.json") is None
