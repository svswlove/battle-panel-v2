# -*- coding: utf-8 -*-
"""Phase 0 轻量历史快照归档工具（时光机时间资产沉淀）。

只读读取生产 `data/panel/*.json`（绝不写 `data/panel/` 任何字节），校验合法 JSON 后
原子压缩写入 `data/panel_v2/panel_history/<YYYYMMDD>/<name>.json.gz` 与 `manifest.json`。

用法：
  python tools/archive_panel_snapshot.py --once
  python tools/archive_panel_snapshot.py --once --date 20261211
  python tools/archive_panel_snapshot.py --once --dry-run
  python tools/archive_panel_snapshot.py --once --json
"""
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
    "amv_mainline_v3_latest",
    "risk_badges_latest",
    "selection_latest",
    "focus_levels",
    "battle_plan",
    "amv_regime_latest",
    "position_cap_latest",
)

# 推断快照交易日时优先参考的日更产物（排除人工维护的 battle_plan，避免旧作战表拉偏日期）
_DATE_INFER_ARTIFACTS: tuple[str, ...] = (
    "amv_regime_latest",
    "amv_mainline_v3_latest",
    "position_cap_latest",
    "selection_latest",
    "risk_badges_latest",
    "focus_levels",
)

# 各产物的数据日提取路径（按优先级回退）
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
    ("trade_date",),
    ("date",),
    ("asof",),
    ("meta", "trade_date"),
    ("meta", "asof"),
    ("meta", "date"),
)

_DATE_PREFIX_RE = re.compile(r"^(\d{4})-?(\d{2})-?(\d{2})(?:$|[\sT])")
_CLI_DATE_RE = re.compile(r"^(\d{4})-?(\d{2})-?(\d{2})$")


def default_history_dir() -> Path:
    """默认历史快照根目录：<OUT_DIR>/panel_history。"""
    return paths.OUT_DIR / "panel_history"


def normalize_date8(value: Any) -> str | None:
    """从日期/时间戳字符串中提取合法的 YYYYMMDD；无效返回 None。"""
    if value is None:
        return None
    if isinstance(value, _dt.datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, _dt.date):
        return value.strftime("%Y%m%d")
    raw = str(value).strip()
    m = _DATE_PREFIX_RE.match(raw)
    if not m:
        return None
    cand = "".join(m.groups())
    try:
        _dt.datetime.strptime(cand, "%Y%m%d")
    except ValueError:
        return None
    return cand


def parse_cli_date8(raw: str) -> str:
    """严格解析 CLI --date 参数（仅允许合法 YYYYMMDD 或 YYYY-MM-DD）。"""
    s = str(raw or "").strip()
    m = _CLI_DATE_RE.match(s)
    if not m:
        raise ValueError(f"非法日期格式：{raw!r}（需要 YYYYMMDD 或 YYYY-MM-DD）")
    cand = "".join(m.groups())
    try:
        _dt.datetime.strptime(cand, "%Y%m%d")
    except ValueError as exc:
        raise ValueError(f"非法日历日期：{raw!r}") from exc
    return cand


def _get_nested(doc: Any, key_path: tuple[str, ...]) -> Any:
    cur = doc
    for key in key_path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def extract_artifact_date8(name: str, doc: Any) -> str | None:
    """按产物契约字段顺序提取该 JSON 内部声明的数据交易日（YYYYMMDD）。"""
    if not isinstance(doc, dict):
        return None
    candidates = _ARTIFACT_DATE_PATHS.get(name, ()) + _FALLBACK_DATE_PATHS
    for key_path in candidates:
        d8 = normalize_date8(_get_nested(doc, key_path))
        if d8:
            return d8
    return None


def _date_relation(data_date: str | None, snapshot_date: str) -> str:
    if not data_date:
        return "unknown"
    if data_date == snapshot_date:
        return "match"
    return "older" if data_date < snapshot_date else "newer"


def _rel_display(path: Path) -> str:
    """若路径位于工作区根下，转相对 posix 路径；否则返回绝对路径字符串。"""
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
    """硬防线：严禁向源 panel 目录或生产 data/panel 写入任何字节。"""
    panel_resolved = panel_dir.resolve()
    prod_panel_resolved = paths.PANEL_DIR.resolve()
    history_resolved = history_dir.resolve()
    dest_resolved = dest_dir.resolve()

    for forbidden in (panel_resolved, prod_panel_resolved):
        if _is_within(dest_resolved, forbidden) or _is_within(history_resolved, forbidden):
            raise ValueError(f"禁止写入源 panel 目录：{dest_resolved}（保护目录：{forbidden}）")
    if dest_resolved.parent != history_resolved:
        raise ValueError(f"目标目录越界：{dest_resolved} 不在 {history_resolved} 直接子目录下")


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    """同目录临时文件 + fsync + os.replace 原子落盘，无半写文件、无 .bak 残留。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    tmp_path = target.parent / tmp_name
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _resolve_snapshot_date(
    explicit_date: str | None,
    parsed_dates: dict[str, str | None],
    now: _dt.datetime,
) -> tuple[str, str]:
    """确定归档日期与来源标识：(YYYYMMDD, date_source)。"""
    if explicit_date is not None:
        return parse_cli_date8(explicit_date), "explicit"

    preferred = [parsed_dates[k] for k in _DATE_INFER_ARTIFACTS if parsed_dates.get(k)]
    if not preferred:
        preferred = [d for d in parsed_dates.values() if d]
    if preferred:
        counts = Counter(preferred)
        # 频次最高优先；同频次取最新日期
        chosen = max(counts.items(), key=lambda item: (item[1], item[0]))[0]
        return chosen, "inferred_from_artifacts"

    try:
        expected = trade_clock.expected_data_date8(now)
        if normalize_date8(expected):
            return expected, "trade_clock"
    except Exception:
        pass
    return now.strftime("%Y%m%d"), "system_today"


def archive_panel_snapshot(
    *,
    date8: str | None = None,
    dry_run: bool = False,
    panel_dir: Path | None = None,
    history_dir: Path | None = None,
    artifacts: Sequence[str] = DEFAULT_ARTIFACTS,
    compress_level: int = 6,
    now: _dt.datetime | None = None,
) -> dict[str, Any]:
    """执行一次只读抓取并原子归档指定 panel JSON 到 panel_history/<YYYYMMDD>/。"""
    if not (1 <= int(compress_level) <= 9):
        raise ValueError(f"compress_level 必须在 1..9 之间，收到 {compress_level!r}")

    src_dir = Path(panel_dir) if panel_dir is not None else paths.PANEL_DIR
    out_root = Path(history_dir) if history_dir is not None else default_history_dir()
    cur_now = now or _dt.datetime.now()

    # 第 1 阶段：纯只读加载、JSON 合法性校验与内存压缩（不触碰任何输出路径）
    staged: dict[str, dict[str, Any]] = {}
    parsed_dates: dict[str, str | None] = {}

    for name in artifacts:
        src_path = src_dir / f"{name}.json"
        if not src_path.is_file():
            staged[name] = {
                "status": "missing",
                "source_file": src_path.name,
                "archive_file": None,
                "data_date": None,
                "raw_bytes": 0,
                "gzip_bytes": 0,
            }
            parsed_dates[name] = None
            continue

        stat = src_path.stat()
        mtime_str = _dt.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        try:
            raw_bytes = src_path.read_bytes()
            doc = json.loads(raw_bytes.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            staged[name] = {
                "status": "invalid_json",
                "source_file": src_path.name,
                "archive_file": None,
                "data_date": None,
                "raw_bytes": stat.st_size,
                "gzip_bytes": 0,
                "source_mtime": mtime_str,
                "error": f"{type(exc).__name__}: {exc}",
            }
            parsed_dates[name] = None
            continue

        data_date = extract_artifact_date8(name, doc)
        parsed_dates[name] = data_date
        gz_bytes = gzip.compress(raw_bytes, compresslevel=int(compress_level), mtime=0)
        staged[name] = {
            "status": "archived",
            "source_file": src_path.name,
            "archive_file": f"{name}.json.gz",
            "data_date": data_date,
            "raw_bytes": len(raw_bytes),
            "gzip_bytes": len(gz_bytes),
            "sha256_raw": hashlib.sha256(raw_bytes).hexdigest(),
            "sha256_gz": hashlib.sha256(gz_bytes).hexdigest(),
            "source_mtime": mtime_str,
            "_gz_payload": gz_bytes,
        }

    snapshot_date, date_source = _resolve_snapshot_date(date8, parsed_dates, cur_now)
    dest_dir = out_root / snapshot_date
    _assert_safe_output_dir(src_dir, out_root, dest_dir)

    # 第 2 阶段：补齐相对日期关系并构造 manifest（干跑模式零写盘）
    manifest_artifacts: dict[str, dict[str, Any]] = {}
    total_raw = 0
    total_gz = 0
    n_archived = 0
    n_missing = 0
    n_invalid = 0

    for name in artifacts:
        item = dict(staged[name])
        gz_payload: bytes | None = item.pop("_gz_payload", None)
        status = item["status"]
        rel = _date_relation(item.get("data_date"), snapshot_date)
        item["date_relation"] = rel
        item["stale_vs_snapshot"] = (rel == "older")

        if status == "archived":
            n_archived += 1
            total_raw += item["raw_bytes"]
            total_gz += item["gzip_bytes"]
            if not dry_run and gz_payload is not None:
                _atomic_write_bytes(dest_dir / item["archive_file"], gz_payload)
        elif status == "missing":
            n_missing += 1
        else:
            n_invalid += 1

        manifest_artifacts[name] = item

    ratio = round(total_gz / total_raw, 4) if total_raw > 0 else 0.0
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "document_type": "panel_snapshot_manifest",
        "snapshot_date": snapshot_date,
        "date_source": date_source,
        "archived_at": cur_now.strftime("%Y-%m-%d %H:%M:%S"),
        "dry_run": bool(dry_run),
        "panel_dir": _rel_display(src_dir),
        "output_dir": _rel_display(dest_dir),
        "compress_level": int(compress_level),
        "summary": {
            "requested": len(artifacts),
            "archived": n_archived,
            "missing": n_missing,
            "invalid": n_invalid,
            "total_raw_bytes": total_raw,
            "total_gzip_bytes": total_gz,
            "compression_ratio": ratio,
        },
        "artifacts": manifest_artifacts,
    }

    # 第 3 阶段：所有 .json.gz 落盘完毕后最后原子写 manifest.json
    if not dry_run:
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        _atomic_write_bytes(dest_dir / "manifest.json", manifest_bytes)

    return manifest


def read_manifest(date8: str, history_dir: Path | None = None) -> dict[str, Any]:
    """只读读取指定日期快照的 manifest.json。"""
    clean_date = parse_cli_date8(date8)
    root = Path(history_dir) if history_dir is not None else default_history_dir()
    p = root / clean_date / "manifest.json"
    return json.loads(p.read_text(encoding="utf-8"))


def read_snapshot_artifact(date8: str, name: str, history_dir: Path | None = None) -> Any:
    """只读解压并解析指定日期、指定产物名的 gzip JSON 快照。"""
    clean_date = parse_cli_date8(date8)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
        raise ValueError(f"非法产物名：{name!r}")
    root = Path(history_dir) if history_dir is not None else default_history_dir()
    p = root / clean_date / f"{name}.json.gz"
    raw = gzip.decompress(p.read_bytes())
    return json.loads(raw.decode("utf-8"))


def _format_bytes(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n} B"


def _print_summary(manifest: dict[str, Any]) -> None:
    s = manifest["summary"]
    tag = "[DRY-RUN] " if manifest.get("dry_run") else ""
    print(
        f"{tag}panel_snapshot {manifest['snapshot_date']} "
        f"(date_source={manifest['date_source']}) -> {manifest['output_dir']}"
    )
    print(
        f"  archived={s['archived']}/{s['requested']} missing={s['missing']} invalid={s['invalid']} "
        f"raw={_format_bytes(s['total_raw_bytes'])} gz={_format_bytes(s['total_gzip_bytes'])} "
        f"(ratio={s['compression_ratio']:.2%})"
    )
    for name, info in manifest["artifacts"].items():
        st = info["status"]
        if st == "archived":
            flag = "" if info["date_relation"] == "match" else f" [{info['date_relation']}:{info['data_date']}]"
            print(
                f"  - {name}: {_format_bytes(info['raw_bytes'])} -> {_format_bytes(info['gzip_bytes'])}"
                f" (date={info['data_date']}){flag}"
            )
        elif st == "missing":
            print(f"  - {name}: MISSING")
        else:
            print(f"  - {name}: INVALID ({info.get('error', '')})")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="archive_panel_snapshot",
        description="只读归档 data/panel/*.json 到 data/panel_v2/panel_history/<YYYYMMDD>/（gzip + manifest）",
    )
    ap.add_argument("--once", action="store_true", help="单次执行并退出（默认行为）")
    ap.add_argument("--date", default=None, help="指定归档日期（YYYYMMDD 或 YYYY-MM-DD）；省略则按产物数据日推断")
    ap.add_argument("--dry-run", action="store_true", help="干跑：只校验与统计体积，不建目录、不写任何文件")
    ap.add_argument("--strict", action="store_true", help="严格模式：任意目标产物缺失或损坏均返回非零退出码")
    ap.add_argument("--panel-dir", default=None, help="只读源目录覆盖（默认 data/panel）")
    ap.add_argument("--out-dir", default=None, help="历史快照输出根目录覆盖（默认 data/panel_v2/panel_history）")
    ap.add_argument("--compress-level", type=int, default=6, help="gzip 压缩等级 1..9（默认 6）")
    ap.add_argument("--json", action="store_true", help="以 JSON 格式输出 manifest 汇总")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        manifest = archive_panel_snapshot(
            date8=args.date,
            dry_run=args.dry_run,
            panel_dir=Path(args.panel_dir) if args.panel_dir else None,
            history_dir=Path(args.out_dir) if args.out_dir else None,
            compress_level=args.compress_level,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        _print_summary(manifest)

    s = manifest["summary"]
    if s["invalid"] > 0:
        return 1
    if s["archived"] == 0:
        return 2
    if args.strict and s["missing"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
