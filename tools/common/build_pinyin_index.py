# -*- coding: utf-8 -*-
"""生成拼音索引：名称 → 全拼 + 首字母（一次性构建，运行时不依赖 pypinyin）。"""
from __future__ import annotations

import sqlite3
import sys
import unicodedata
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools._common import now_str, read_json, ro_connect, write_json_atomic  # noqa: E402

WS = Path(__file__).resolve().parents[4]
STOCK_NAMES = WS / "data" / "stock_names.json"
BOARD_DB = WS / "data" / "amv_board.db"
OUT = WS / "engine" / "state" / "pinyin_index.json"


def _pinyin(name: str) -> dict[str, str]:
    from pypinyin import Style, lazy_pinyin  # noqa: PLC0415
    full: list[str] = []
    ini: list[str] = []
    for ch in unicodedata.normalize("NFKC", name):
        if ch.isspace():
            continue
        if ch.isascii():
            low = ch.lower()
            full.append(low)
            ini.append(low)
            continue
        f = "".join(lazy_pinyin(ch, style=Style.NORMAL, errors="ignore"))
        i = "".join(lazy_pinyin(ch, style=Style.FIRST_LETTER, errors="ignore"))
        full.append(f)
        ini.append(i or f[:1])
    return {"f": "".join(full), "i": "".join(ini)}


def main() -> int:
    names: dict[str, str] = {}
    if isinstance(doc := read_json(STOCK_NAMES), dict):
        names.update({str(k): str(v) for k, v in (doc.get("names") or {}).items()})
    if BOARD_DB.is_file():
        try:
            conn = ro_connect(BOARD_DB)
            try:
                for _lv, _code, nm in conn.execute("SELECT level, code, name FROM sector_meta"):
                    if nm:
                        names[str(nm)] = str(nm)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            print("board db skipped:", exc)
    if not names:
        print("no names found; abort")
        return 2

    items: dict[str, dict[str, str]] = {}
    for nm in sorted(set(names.values())):
        nm = nm.strip()
        if not nm or nm in items:
            continue
        try:
            items[nm] = _pinyin(nm)
        except Exception as exc:  # noqa: BLE001
            print("skip", nm.encode("unicode_escape").decode(), exc)
    write_json_atomic(OUT, {"generated_at": now_str(), "count": len(items), "items": items}, compact=True)
    print("ok", len(items), "->", OUT)
    sample = items.get("贵州茅台") or {}
    print("sample guizhoumaotai:", sample.get("f"), sample.get("i"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
