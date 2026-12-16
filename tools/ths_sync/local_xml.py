# -*- coding: utf-8 -*-
"""本地同花顺远航版 blockstockV3.xml 兜底同步工具。"""
from __future__ import annotations

import contextlib, os, re, subprocess, sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.core import paths  # noqa: E402

_IGNORE_USERS = frozenset({"config", "internal", "modules", "public", "default"})


def map_local_xml_entry(raw_code: str) -> tuple[str, str] | None:
    s = str(raw_code or "").strip().upper()
    if not s:
        return None
    if "." in s:
        code, sfx = s.split(".", 1)
    elif len(s) == 6 and s.isdigit():
        code, sfx = s, ("SH" if s[0] in ("5", "6") else ("SZ" if s[0] in ("0", "1", "2", "3") else ""))
    else:
        return None
    if sfx == "SH" and len(code) == 6 and code.isdigit():
        return ("USHJ" if code.startswith("5") else "USHA", code)
    if sfx == "SZ" and len(code) == 6 and code.isdigit():
        return ("USZJ" if code.startswith(("15", "16")) else "USZA", code)
    if sfx == "HK" and code.isdigit():
        return ("UHKM", f"HK{code[-4:]}" if len(code) == 5 and code.startswith("0") else f"HK{code}")
    return None


def detect_local_ths_xml() -> Path | None:
    env_p = os.environ.get("PANEL_V2_THS_XML", "").strip()
    if env_p:
        p = Path(env_p)
        return p if p.is_file() else None
    for drive in ("C:", "D:", "E:"):
        base = Path(f"{drive}/同花顺远航版/bin/users")
        if not base.is_dir():
            continue
        cands = [d / "blockstockV3.xml" for d in base.iterdir() if d.is_dir() and d.name.lower() not in _IGNORE_USERS and (d / "blockstockV3.xml").is_file()]
        if cands:
            cands.sort(key=lambda x: x.stat().st_mtime, reverse=True)
            return cands[0]
    return None


def is_happ_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        out = subprocess.check_output(["tasklist", "/FI", "IMAGENAME eq happ.exe", "/NH"], text=True, encoding="gbk", errors="replace", timeout=3, creationflags=0x08000000)
        return "happ.exe" in out.lower()
    except Exception:
        return False


def push_local_xml(
    target_name: str,
    raw_codes: Sequence[str],
    strategy: str = "replace",
    xml_path: Path | None = None,
    *,
    error_cls: type[Exception] = RuntimeError,
    running_checker: Any = None,
) -> dict[str, Any]:
    path = xml_path or detect_local_ths_xml()
    if path is None or not path.is_file():
        raise error_cls("未找到本机同花顺远航版 blockstockV3.xml 文件")
    name = str(target_name or "").strip()
    if not name:
        raise error_cls("目标板块名不能为空")
    entries, skipped, seen = [], [], set()
    for rc in raw_codes:
        m = map_local_xml_entry(rc)
        if m is None:
            skipped.append(str(rc))
        elif m not in seen:
            seen.add(m)
            entries.append(m)
    if not entries:
        raise error_cls("当前分组没有可写入远航版的标的（支持沪深 A 股/ETF/港股）")

    with open(path, "r", encoding="utf-8", newline="") as f:
        orig = f.read()
    nl = "\r\n" if "\r\n" in orig else "\n"
    root = ET.fromstring(orig)
    existing_block = next((b for b in root.findall("Block") if b.get("name") == name), None)
    if existing_block is not None and strategy == "append":
        cur = [(s.get("market") or "", s.get("code") or "") for s in existing_block.findall("security")]
        for m in entries:
            if m not in cur:
                cur.append(m)
        final_entries = cur
    else:
        final_entries = entries

    bak_dir = paths.OUT_DIR / "backups" / "ths_blockstock"
    bak_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (bak_dir / f"blockstockV3_{stamp}.xml").write_text(orig, encoding="utf-8")
    for old in sorted(bak_dir.glob("blockstockV3_*.xml"), key=lambda x: x.name)[:-30]:
        with contextlib.suppress(OSError):
            old.unlink()

    created = existing_block is None
    if existing_block is not None:
        bid = int(existing_block.get("id") or 0)
        lines = [f'  <Block name="{name}" id="{bid}" IsLock="false" IsNameChanged="false" IsSecuritiesChanged="false">']
        lines.extend(f'    <security market="{mk}" code="{cd}" />' for mk, cd in final_entries)
        lines.append("  </Block>")
        pat = re.compile(rf'[ \t]*<Block\b[^>]*\bname="{re.escape(name)}"[^>]*>.*?</Block>', re.S)
        new_text, nsub = pat.subn(nl.join(lines), orig, count=1)
        if nsub != 1:
            raise error_cls(f"替换既有板块「{name}」失败")
    else:
        ids = [int(b.get("id") or 0) for b in root.findall("Block") if str(b.get("id") or "").isdigit()]
        bid = (max(ids) if ids else 100) + 1
        lines = [f'  <Block name="{name}" id="{bid}" IsLock="false" IsNameChanged="false" IsSecuritiesChanged="false">']
        lines.extend(f'    <security market="{mk}" code="{cd}" />' for mk, cd in final_entries)
        lines.append("  </Block>")
        m = re.search(r'(<hevo\b[^>]*\bsort_list=")([^"]*)(")', orig)
        if not m:
            raise error_cls("blockstockV3.xml 缺少 sort_list 属性")
        new_text = orig[: m.start(2)] + f"{bid:X}," + m.group(2) + orig[m.end(2) :]
        idx = new_text.rindex("</hevo>")
        new_text = new_text[:idx] + nl.join(lines) + nl + new_text[idx:]

    check = ET.fromstring(new_text)
    got = [b for b in check.findall("Block") if b.get("name") == name]
    if len(got) != 1 or len(got[0].findall("security")) != len(final_entries):
        raise error_cls("生成 XML 校验失败，已中止写入")
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)
    os.replace(tmp, path)
    running = bool(running_checker()) if callable(running_checker) else is_happ_running()
    tip = "⚠️ 检测到远航版正在运行：请直接重启远航版查看（重启前勿在远航版内改自选）" if running else "已写入远航版并置顶：下次打开远航版即可在最顶部看到"
    return {
        "ok": True, "mode": "local", "group_name": name, "strategy": strategy, "created_group": created,
        "pushed": len(entries), "total": len(final_entries), "skipped": skipped, "happ_running": running, "tip": tip,
    }
