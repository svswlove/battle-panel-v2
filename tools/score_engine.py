# -*- coding: utf-8 -*-
"""score_engine.py — 个股六维加权打分引擎（开源可用版）。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from score import compose, config as cfg_mod, demo as demo_mod, sources  # noqa: E402
from score.caliber import Ledger  # noqa: E402
from score.compare import compare as compare_payloads, format_text  # noqa: E402
from score.tdx import TdxSource  # noqa: E402

REPO = TOOLS_DIR.parent
DEFAULT_WS = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else REPO.parents[1]
DEFAULT_DATA_DIR = DEFAULT_WS / "data"
_OUT_ROOT = Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR") else (DEFAULT_DATA_DIR / "panel_v2")
DEFAULT_OUT_DIR = _OUT_ROOT / "score"


def log(msg: str) -> None:
    print("[score] %s" % msg, flush=True)


def _dash(d8: str) -> str:
    s = str(d8)
    return s if "-" in s else ("%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else s)


def run(args: argparse.Namespace) -> int:
    t_all = time.time()
    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else DEFAULT_DATA_DIR
    out_dir = Path(args.out).expanduser().resolve() if args.out else DEFAULT_OUT_DIR
    demo_info: Optional[Dict[str, Any]] = None

    if args.demo:
        root = Path(args.demo_dir).expanduser().resolve() if args.demo_dir else (Path(tempfile.gettempdir()) / "score_demo_ws")
        log("造演示数据：%s（DEMO，非真实行情）" % root)
        demo_info = demo_mod.build(root, args.date or demo_mod.default_date(), args.seed)
        data_dir, out_dir, args.date = demo_info["data_dir"], demo_info["out_dir"], demo_info["date"]
        if args.out:
            log("--demo 下产物统一落 <demo-dir>/out/score，忽略 --out（避免演示数据写进真目录）")
        log("演示数据就绪：%d 只 / %d 板块 / %d 个交易日（至 %s）" % (demo_info["n_stocks"], demo_info["n_sectors"], len(demo_info["days"]), demo_info["last_day"]))

    if not data_dir.exists():
        log("数据目录不存在：%s（用 --data-dir 指定，或 --demo 造一套）" % data_dir)
        return 2

    cfg_path = Path(args.config).expanduser() if args.config else (out_dir / "score_config.json")
    cfg = cfg_mod.load_config(cfg_path)
    asof, asof_known = compose.asof_from_sources(data_dir, args.date)
    log("打分日 %s ｜ 数据目录 %s" % (asof, data_dir))

    tdx: Optional[TdxSource] = None
    if not args.offline:
        tdx = TdxSource(log=log)
        if not tdx.open():
            log("eltdx 不可用：%s（缺源维度会按缺记录）" % tdx.reason)
    else:
        log("--offline：不连 eltdx、不拉估值快照")

    warnings: List[str] = []
    try:
        universe, uni_meta = sources.load_universe(data_dir, tdx, limit=args.limit, log=log)
        log("股票池 %d 只（二级行业 %d 个）｜源 %s" % (uni_meta["n"], uni_meta["n_sectors"], uni_meta["source"]))
        if not universe:
            log("股票池为空：检查 --data-dir 下是否有 ths_board.db，或让 eltdx 可用")
            return 2

        codes = [u["code6"] for u in universe]
        sector_of = {u["code6"]: u["sector_code"] for u in universe}
        trend, volprice, price_meta, panel = sources.price_factor(
            data_dir, asof if asof_known else "9999-12-31", universe, tdx, index_src=args.index_src, log=log
        )
        if not asof_known and price_meta.get("last_date"):
            asof = _dash(price_meta["last_date"])
            warnings.append("asof 取自 K 线最新一根（%s）：本地库没有可用的日期源" % asof)
            log("打分日改取 K 线最新日 %s" % asof)
        elif not asof_known:
            warnings.append("没有任何源能给出 asof（AMV / K 线都缺），按今天算，数据日期请自行核对")

        reuse = panel if (price_meta.get("source") or "").startswith("eltdx") else None
        fund = sources.fund_factor(data_dir, asof, codes, cfg_mod.fund_windows(cfg), cfg_mod.fund_window_weights(cfg), tdx, reuse=reuse, log=log)
        sector = sources.sector_factor(data_dir, asof, codes, sector_of, panel, log=log)
        value = sources.valuation_factor(out_dir, asof, codes, offline=args.offline, log=log)
        quality = sources.quality_factor(data_dir, asof, codes)

        val_names = (value.meta or {}).get("names") or {}
        for u in universe:
            if not u["name"]:
                u["name"] = val_names.get(u["code6"], "")

        ledger = Ledger(notes=list(warnings))
        factors = [fund, sector, trend, volprice, value, quality]
        for res in factors:
            if res.status is not None:
                ledger.add(res.status)

        payload = compose.build_payload(universe, factors, cfg, ledger, asof, {"universe": uni_meta})
        if args.calibrate or not cfg.get("grade_cutoffs"):
            _calibrate(payload, cfg, cfg_path, ledger, asof, save=not args.dry_run)
        elif not payload["meta"].get("grade_cutoffs"):
            _calibrate(payload, cfg, cfg_path, ledger, asof, save=False)
        compose.enrich_public_v5_hints(payload, panel if panel else compose.load_raw_hint_panel_from_track_db(data_dir / "track_pool.db"))
    finally:
        if tdx is not None:
            tdx.close()

    _print_summary(payload, demo_info)
    if args.compare:
        print("\n" + _compare_with(args.compare, payload))
    if args.dry_run:
        log("--dry-run：不落盘（耗时 %.1fs）" % (time.time() - t_all))
        return 0
    for path in compose.write_products(payload, out_dir):
        log("产物：%s" % path)
    log("总耗时 %.1fs" % (time.time() - t_all))
    return 0


def _calibrate(payload: Dict[str, Any], cfg: Dict[str, Any], cfg_path: Path, ledger: Ledger, asof: str, save: bool = True) -> None:
    dist = payload["meta"].get("distribution") or {}
    qs = cfg.get("grade_quantiles") or [90, 70, 30, 10]
    cut = [dist.get("p%d" % q) for q in qs]
    if any(c is None for c in cut):
        log("--calibrate：分布不足，边界未写入（%s）" % cut)
        return
    cfg["grade_cutoffs"] = [float(c) for c in cut]
    cfg["calibration"] = {"mode_signature": ledger.signature(), "asof": asof, "n": payload["meta"]["coverage"]["scored"], "generated_at": payload["meta"]["generated_at"]}
    if save:
        cfg_mod.save_config(cfg, cfg_path)
        log("评级边界已写入 %s：%s（分位 %s）" % (cfg_path, cfg["grade_cutoffs"], qs))
    else:
        log("--dry-run：边界 %s（分位 %s）只用于本次内存产物，不写配置" % (cfg["grade_cutoffs"], qs))

    labels = cfg.get("grade_labels") or list(cfg_mod.DEFAULT_CONFIG["grade_labels"])
    payload["meta"]["grade_cutoffs"] = list(cfg["grade_cutoffs"])
    counts: Dict[str, int] = {}
    for row in payload["rows"]:
        row["grade"] = cfg_mod.grade_of(row.get("score"), cfg["grade_cutoffs"], labels)
        if row["grade"]:
            counts[row["grade"]] = counts.get(row["grade"], 0) + 1
    payload["meta"]["grades"] = counts
    payload["meta"]["grade_note"] = "本次 --calibrate 反解（口径签名见配置 calibration 段）"
    payload["meta"]["warnings"] = [w for w in payload["meta"].get("warnings") or [] if "评级边界未生效" not in w]


def _print_summary(payload: Dict[str, Any], demo_info: Optional[Dict[str, Any]]) -> None:
    meta, cov = payload["meta"], payload["meta"]["coverage"]
    print("\n=== 口径 ===\n  %s\n  %s" % (meta["caliber"], meta["caliber_note"]))
    for item in meta.get("warnings") or []:
        print("  提示：%s" % item)
    print("  生效权重：%s" % ", ".join("%s %.4f" % (k, v) for k, v in meta["weights_effective"].items() if v))
    print("\n=== 分布（总分）===\n" + "\n".join("  %-5s %s" % (k, v) for k, v in (meta.get("distribution") or {}).items()))
    print("\n=== 覆盖率 ===\n  股票池 %d · 有总分 %d（%.1f%%）" % (cov["universe"], cov["scored"], 100.0 * cov["scored"] / max(1, cov["universe"])))
    for key in cfg_mod.FACTOR_KEYS:
        n = cov["dims"].get(key, 0)
        print("  维度 %-9s %5d（%.1f%%）" % (key, n, 100.0 * n / max(1, cov["universe"])))
    rw = cov["reweight"]
    print("  缺项重分：参与维度<6 的票 %d 只 · 分布 %s" % (rw["stocks_with_missing_dim"], rw["by_n_dims"]))
    if meta.get("grades"):
        print("  评级分布：%s" % meta["grades"])
    if demo_info:
        print("\n=== 演示数据 ===\n  目录 %s（DEMO，非真实行情）\n  看面板：$env:PANEL_V2_OUT_DIR = \"%s\" 后起独立端口（别用 8810）" % (demo_info["root"], demo_info["out_dir"].parent))


def _compare_with(path: str, payload: Dict[str, Any]) -> str:
    other_path = Path(path).expanduser()
    if not other_path.is_file():
        return "=== 口径对表 ===\n  对方产物不存在：%s" % other_path
    try:
        base = json.loads(other_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return "=== 口径对表 ===\n  对方产物解析失败：%s" % exc
    return format_text(compare_payloads(base, payload, base_label=other_path.name, other_label="本次"))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="个股六维加权打分引擎（开源可用版）", formatter_class=argparse.RawDescriptionHelpFormatter, epilog="默认数据目录 = <工作区>/data，默认产物目录 = <panel-v2>/data/panel_v2/score")
    for flag, kw in (
        ("--data-dir", {"default": None, "help": "数据目录（含 ths_board.db / track_pool.db / amv_board.db / ths_index.db）"}),
        ("--out", {"default": None, "help": "产物目录（写 latest.json + runs/）"}),
        ("--date", {"default": None, "help": "打分日 YYYY-MM-DD / YYYYMMDD（默认取源数据最新日）"}),
        ("--config", {"default": None, "help": "配置文件（默认 <out>/score_config.json）"}),
        ("--calibrate", {"action": "store_true", "help": "由当日分布反解评级边界并写回配置"}),
        ("--dry-run", {"action": "store_true", "help": "只算不落盘"}),
        ("--limit", {"type": int, "default": 0, "help": "只算前 N 只（联调用；0=全池）"}),
        ("--index-src", {"default": "auto", "choices": ("auto", "ths", "kline", "eltdx"), "help": "沪深300 序列来源"}),
        ("--offline", {"action": "store_true", "help": "不连 eltdx、不拉腾讯快照"}),
        ("--compare", {"default": None, "help": "与另一份 latest.json 对表"}),
        ("--demo", {"action": "store_true", "help": "造一套自洽演示数据并就地问跑（拒绝写工作区）"}),
        ("--demo-dir", {"default": None, "help": "演示数据根目录（默认 <临时目录>/score_demo_ws）"}),
        ("--seed", {"type": int, "default": 20260101, "help": "演示数据随机种子"}),
    ):
        ap.add_argument(flag, **kw)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
