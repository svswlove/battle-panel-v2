# -*- coding: utf-8 -*-
"""Phase 0 轻量历史快照归档工具（只读 data/panel/*.json，原子 gzip 归档到 panel_history/<YYYYMMDD>/）。"""
from __future__ import annotations

import argparse
import datetime as _dt
import gzip
import hashlib
import json
import os
import re
import sys
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core import paths, trade_clock  # noqa: E402

SCHEMA_VERSION = "1.0.0"
DEFAULT_ARTIFACTS: tuple[str, ...] = (
    "amv_mainline_v3_latest", "risk_badges_latest", "selection_latest",
    "focus_levels", "battle_plan", "amv_regime_latest", "position_cap_latest",
)
_DATE_INFER_ARTIFACTS: tuple[str, ...] = (
    "amv_regime_latest", "amv_mainline_v3_latest", "position_cap_latest",
    "selection_latest", "risk_badges_latest", "focus_levels",
)
_ARTIFACT_DATE_PATHS: dict[str, tuple[tuple[str, ...], ...]] = {
    "amv_mainline_v3_latest": (("meta", "asof"), ("meta", "amv_regime", "asof")),
    "risk_badges_latest": (("meta", "m5_asof"), ("meta", "twin_asof")),
    "selection_latest": (("date",), ("meta", "trade_date"), ("meta", "signal_date")),
    "focus_levels": (("meta", "trade_date"), ("quote_asof",)),
    "battle_plan": (("plan_date",), ("meta", "trade_date")),
    "amv_regime_latest": (("date",),),
    "position_cap_latest": (("trade_date",), ("meta", "trade_date")),
}
_FALLBACK_DATE_PATHS: tuple[tuple[str, ...], ...] = (
    ("trade_date",), ("date",), ("asof",), ("meta", "trade_date"), ("meta", "asof"), ("meta", "date"),
)
_DATE_PREFIX_RE = re.compile(r"^(\d{4})-?(\d{2})-?(\d{2})(?:$|[\sT])")
_CLI_DATE_RE = re.compile(r"^(\d{4})-?(\d{2})-?(\d{2})$")


def default_history_dir() -> Path:
    return paths.OUT_DIR / "panel_history"


def _valid_date8(cand: str) -> bool:
    try:
        _dt.datetime.strptime(cand, "%Y%m%d")
        return True
    except ValueError:
        return False


def normalize_date8(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    m = _DATE_PREFIX_RE.match(str(value).strip())
    cand = "".join(m.groups()) if m else ""
    return cand if (cand and _valid_date8(cand)) else None


def parse_cli_date8(raw: str) -> str:
    m = _CLI_DATE_RE.match(str(raw or "").strip())
    if not m:
        raise ValueError(f"非法日期格式：{raw!r}（需要 YYYYMMDD 或 YYYY-MM-DD）")
    cand = "".join(m.groups())
    if not _valid_date8(cand):
        raise ValueError(f"非法日历日期：{raw!r}")
    return cand


def extract_artifact_date8(name: str, doc: Any) -> str | None:
    if not isinstance(doc, dict):
        return None
    for kp in _ARTIFACT_DATE_PATHS.get(name, ()) + _FALLBACK_DATE_PATHS:
        cur: Any = doc
        for k in kp:
            if not isinstance(cur, dict) or k not in cur:
                cur = None
                break
            cur = cur[k]
        d8 = normalize_date8(cur)
        if d8:
            return d8
    return None


def _rel_display(path: Path) -> str:
    try:
        return path.resolve().relative_to(paths.WS.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _assert_safe_output_dir(panel_dir: Path, history_dir: Path, dest_dir: Path) -> None:
    hist_r, dest_r = history_dir.resolve(), dest_dir.resolve()
    for forbidden in (panel_dir.resolve(), paths.PANEL_DIR.resolve()):
        if _is_within(dest_r, forbidden) or _is_within(hist_r, forbidden):
            raise ValueError(f"禁止写入源 panel 目录：{dest_r}（保护目录：{forbidden}）")
    if dest_r.parent != hist_r:
        raise ValueError(f"目标目录越界：{dest_r} 不在 {hist_r} 直接子目录下")


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _resolve_snapshot_date(explicit_date: str | None, parsed_dates: dict[str, str | None], now: _dt.datetime) -> tuple[str, str]:
    if explicit_date is not None:
        return parse_cli_date8(explicit_date), "explicit"
    preferred = [parsed_dates[k] for k in _DATE_INFER_ARTIFACTS if parsed_dates.get(k)] or [d for d in parsed_dates.values() if d]
    if preferred:
        return max(Counter(preferred).items(), key=lambda kv: (kv[1], kv[0]))[0], "inferred_from_artifacts"
    try:
        expected = trade_clock.expected_data_date8(now)
        if normalize_date8(expected):
            return expected, "trade_clock"
    except Exception:
        pass
    return now.strftime("%Y%m%d"), "system_today"


def archive_panel_snapshot(
    *, date8: str | None = None, dry_run: bool = False, panel_dir: Path | None = None,
    history_dir: Path | None = None, artifacts: Sequence[str] = DEFAULT_ARTIFACTS,
    compress_level: int = 6, now: _dt.datetime | None = None,
) -> dict[str, Any]:
    if not (1 <= int(compress_level) <= 9):
        raise ValueError(f"compress_level 必须在 1..9 之间，收到 {compress_level!r}")
    src_dir = Path(panel_dir) if panel_dir is not None else paths.PANEL_DIR
    out_root = Path(history_dir) if history_dir is not None else default_history_dir()
    cur_now = now or _dt.datetime.now()

    staged: dict[str, dict[str, Any]] = {}
    parsed_dates: dict[str, str | None] = {}
    for name in artifacts:
        src_path = src_dir / f"{name}.json"
        if not src_path.is_file():
            staged[name] = {"status": "missing", "source_file": src_path.name, "archive_file": None, "data_date": None, "raw_bytes": 0, "gzip_bytes": 0}
            parsed_dates[name] = None
            continue
        stat = src_path.stat()
        mtime_str = _dt.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        try:
            raw_bytes = src_path.read_bytes()
            doc = json.loads(raw_bytes.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            staged[name] = {"status": "invalid_json", "source_file": src_path.name, "archive_file": None, "data_date": None, "raw_bytes": stat.st_size, "gzip_bytes": 0, "source_mtime": mtime_str, "error": f"{type(exc).__name__}: {exc}"}
            parsed_dates[name] = None
            continue
        data_date = extract_artifact_date8(name, doc)
        parsed_dates[name] = data_date
        gz_bytes = gzip.compress(raw_bytes, compresslevel=int(compress_level), mtime=0)
        staged[name] = {
            "status": "archived", "source_file": src_path.name, "archive_file": f"{name}.json.gz",
            "data_date": data_date, "raw_bytes": len(raw_bytes), "gzip_bytes": len(gz_bytes),
            "sha256_raw": hashlib.sha256(raw_bytes).hexdigest(), "sha256_gz": hashlib.sha256(gz_bytes).hexdigest(),
            "source_mtime": mtime_str, "_gz_payload": gz_bytes,
        }

    snapshot_date, date_source = _resolve_snapshot_date(date8, parsed_dates, cur_now)
    dest_dir = out_root / snapshot_date
    _assert_safe_output_dir(src_dir, out_root, dest_dir)

    manifest_artifacts: dict[str, dict[str, Any]] = {}
    total_raw = total_gz = n_archived = n_missing = n_invalid = 0
    for name in artifacts:
        item = dict(staged[name])
        gz_payload: bytes | None = item.pop("_gz_payload", None)
        dd = item.get("data_date")
        rel = "unknown" if not dd else ("match" if dd == snapshot_date else ("older" if dd < snapshot_date else "newer"))
        item["date_relation"], item["stale_vs_snapshot"] = rel, (rel == "older")
        if item["status"] == "archived":
            n_archived += 1
            total_raw += item["raw_bytes"]
            total_gz += item["gzip_bytes"]
            if not dry_run and gz_payload is not None:
                _atomic_write_bytes(dest_dir / item["archive_file"], gz_payload)
        elif item["status"] == "missing":
            n_missing += 1
        else:
            n_invalid += 1
        manifest_artifacts[name] = item

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "document_type": "panel_snapshot_manifest",
        "snapshot_date": snapshot_date, "date_source": date_source,
        "archived_at": cur_now.strftime("%Y-%m-%d %H:%M:%S"), "dry_run": bool(dry_run),
        "panel_dir": _rel_display(src_dir), "output_dir": _rel_display(dest_dir),
        "compress_level": int(compress_level),
        "summary": {
            "requested": len(artifacts), "archived": n_archived, "missing": n_missing, "invalid": n_invalid,
            "total_raw_bytes": total_raw, "total_gzip_bytes": total_gz,
            "compression_ratio": round(total_gz / total_raw, 4) if total_raw > 0 else 0.0,
        },
        "artifacts": manifest_artifacts,
    }
    if not dry_run:
        _atomic_write_bytes(dest_dir / "manifest.json", (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return manifest


def read_manifest(date8: str, history_dir: Path | None = None) -> dict[str, Any]:
    root = Path(history_dir) if history_dir is not None else default_history_dir()
    return json.loads((root / parse_cli_date8(date8) / "manifest.json").read_text(encoding="utf-8"))


def read_snapshot_artifact(date8: str, name: str, history_dir: Path | None = None) -> Any:
    clean_date = parse_cli_date8(date8)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
        raise ValueError(f"非法产物名：{name!r}")
    root = Path(history_dir) if history_dir is not None else default_history_dir()
    return json.loads(gzip.decompress((root / clean_date / f"{name}.json.gz").read_bytes()).decode("utf-8"))


def _format_bytes(n: int) -> str:
    return f"{n / 1048576:.2f} MB" if n >= 1048576 else (f"{n / 1024:.1f} KB" if n >= 1024 else f"{n} B")


def _print_summary(manifest: dict[str, Any]) -> None:
    s = manifest["summary"]
    print(f"{'[DRY-RUN] ' if manifest.get('dry_run') else ''}panel_snapshot {manifest['snapshot_date']} (date_source={manifest['date_source']}) -> {manifest['output_dir']}")
    print(f"  archived={s['archived']}/{s['requested']} missing={s['missing']} invalid={s['invalid']} raw={_format_bytes(s['total_raw_bytes'])} gz={_format_bytes(s['total_gzip_bytes'])} (ratio={s['compression_ratio']:.2%})")
    for name, info in manifest["artifacts"].items():
        if info["status"] == "archived":
            flag = "" if info["date_relation"] == "match" else f" [{info['date_relation']}:{info['data_date']}]"
            print(f"  - {name}: {_format_bytes(info['raw_bytes'])} -> {_format_bytes(info['gzip_bytes'])} (date={info['data_date']}){flag}")
        else:
            print(f"  - {name}: {'MISSING' if info['status'] == 'missing' else 'INVALID (' + info.get('error', '') + ')'}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="archive_panel_snapshot", description="只读归档 data/panel/*.json 到 panel_history/<YYYYMMDD>/")
    for flag, kw in (
        ("--once", {"action": "store_true"}), ("--date", {"default": None}),
        ("--dry-run", {"action": "store_true"}), ("--strict", {"action": "store_true"}),
        ("--panel-dir", {"default": None}), ("--out-dir", {"default": None}),
        ("--compress-level", {"type": int, "default": 6}), ("--json", {"action": "store_true"}),
    ):
        ap.add_argument(flag, **kw)
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        manifest = archive_panel_snapshot(
            date8=args.date, dry_run=args.dry_run,
            panel_dir=Path(args.panel_dir) if args.panel_dir else None,
            history_dir=Path(args.out_dir) if args.out_dir else None,
            compress_level=args.compress_level,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(manifest, ensure_ascii=False, indent=2)) if args.json else _print_summary(manifest)
    s = manifest["summary"]
    return 1 if (s["invalid"] > 0 or (args.strict and s["missing"] > 0)) else (2 if s["archived"] == 0 else 0)


if __name__ == "__main__":
    sys.exit(main())
