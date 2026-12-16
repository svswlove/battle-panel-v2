"""核心路径常量（均从本文件推导，支持 PANEL_V2_* 环境变量覆盖）。"""
from __future__ import annotations

import json, os, re, sys
from dataclasses import dataclass
from pathlib import Path

PANEL_V2_DIR: Path = Path(__file__).resolve().parents[2]
APP_DIR: Path = PANEL_V2_DIR / "app"
WEB_DIR: Path = APP_DIR / "web"
DOCS_DIR: Path = PANEL_V2_DIR / "docs"
THEMES_DIR: Path = PANEL_V2_DIR / "themes"


def _env_path(name: str, default: Path) -> Path:
    return Path(raw).expanduser().resolve() if (raw := os.environ.get(name)) else default


_default_ws = PANEL_V2_DIR.parents[1] if len(PANEL_V2_DIR.parents) >= 2 else PANEL_V2_DIR.parent
WS: Path = _env_path("PANEL_V2_WS", _default_ws)
DATA_DIR: Path = _env_path("PANEL_V2_DATA_DIR", WS / "data")
SUMMER_DIR: Path = WS / "夏天-activity"
SUMMER_TOOLS_DIR: Path = SUMMER_DIR / "工具"
PLUGINS_DIR: Path = _env_path("PANEL_V2_PLUGINS", APP_DIR / "plugins")
OUT_DIR: Path = _env_path("PANEL_V2_OUT_DIR", DATA_DIR / "panel_v2")
PAPER_STATE_DIR: Path = _env_path("PANEL_V2_PAPER_DIR", OUT_DIR / "paper")
PANEL_HISTORY_DIR: Path = OUT_DIR / "panel_history"
PANEL_DIR: Path = DATA_DIR / "panel"
STATE_DIR: Path = WS / "engine" / "state"
_TOOLS = SUMMER_TOOLS_DIR

READABLE_DB: dict[str, Path] = {
    **{k: DATA_DIR / k for k in ("amv_board.db", "ths_board.db", "ths_index.db", "track_pool.db", "buy_signal.db", "amv_minute.db")},
    "news.db": DATA_DIR / "news" / "news.db",
}
_LEGACY_READABLE_PANEL: dict[str, Path] = {
    **{k: PANEL_DIR / f"{k}.json" for k in (
        "amv_live", "amv_regime_latest", "amv_mainline_latest", "amv_mainline_v3_latest",
        "risk_badges_latest", "position_cap_latest", "amv_breadth_latest", "battle_plan",
        "real_positions", "alert_todo", "watchlist", "watchlist_quotes", "focus_levels",
        "all_a_latest", "dashboard", "amv_live_sector_track", "etf_sector_map",
        "etf_snapshot_latest", "positions", "intraday", "alert_plan_persistent",
        "selection_latest", "selection_live", "selection_pool", "selection_filter",
        "panic_breadth", "index_flow_series_880008",
    )},
    "ops": PANEL_DIR / "ops_status.json",
}
_LEGACY_READABLE_JSON: dict[str, Path] = {
    "stock_names": WS / "data" / "stock_names.json",
    "pinyin_index": WS / "engine" / "state" / "pinyin_index.json",
    "hcl_latest": WS / "data" / "hcl_latest.json",
    "kline_indicator_settings": SUMMER_TOOLS_DIR / "xiaoshi_cache" / "kline_indicator_settings.json",
    "watchlist_enrich_cache": SUMMER_TOOLS_DIR / "xiaoshi_cache" / "watchlist_enrich_cache.json",
}

ARTIFACTS_CONTRACT_PATH: Path = _env_path("PANEL_ARTIFACTS_PATH", PANEL_V2_DIR / "config" / "panel_artifacts.json")
ARTIFACTS_CONTRACT_ON: bool = os.environ.get("PANEL_ARTIFACTS_CONTRACT", "1").strip() != "0"
_WHITELIST_GROUPS = {"panel", "json", "direct", "db"}


def _artifact_path(rel: str) -> Path:
    return (DATA_DIR / rel[5:]) if rel.startswith("data/") else (WS / rel)


def load_artifacts_contract(path: Path | None = None) -> dict[str, dict]:
    p = Path(path) if path is not None else ARTIFACTS_CONTRACT_PATH
    if not p.is_file():
        raise RuntimeError(f"产物契约缺失：{p}（回退旧白名单请设 PANEL_ARTIFACTS_CONTRACT=0）")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RuntimeError(f"产物契约读不了：{p}：{type(e).__name__}: {e}") from e
    arts = doc.get("artifacts") if isinstance(doc, dict) else None
    if not isinstance(arts, dict) or not arts:
        raise RuntimeError(f"产物契约结构不对（需要 {{'artifacts': {{...}}}}）：{p}")
    seen_paths: dict[str, str] = {}
    for key, ent in arts.items():
        if not isinstance(ent, dict):
            raise RuntimeError(f"契约条目不是对象：{key}")
        if ent.get("key") != key:
            raise RuntimeError(f"契约条目 key 不自洽：{key} != {ent.get('key')}")
        rel = ent.get("path")
        if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or ".." in rel.split("/"):
            raise RuntimeError(f"契约路径非法：{key} -> {rel!r}（要工作区相对 posix 路径）")
        grp = ent.get("whitelist_group")
        if grp not in _WHITELIST_GROUPS:
            raise RuntimeError(f"契约 whitelist_group 非法：{key} -> {grp!r}")
        if grp == "panel" and not rel.startswith("data/panel/"):
            raise RuntimeError(f"panel 组路径必须在 data/panel/ 下：{key} -> {rel}")
        if grp == "json" and rel.startswith("data/panel/"):
            raise RuntimeError(f"json 组不能指向 data/panel/：{key} -> {rel}")
        if grp == "db" and not rel.endswith(".db"):
            raise RuntimeError(f"db 组必须是 .db：{key} -> {rel}")
        if grp in ("panel", "json"):
            if rel in seen_paths:
                raise RuntimeError(f"契约里同一文件登记了两次：{rel}（{seen_paths[rel]} / {key}）")
            seen_paths[rel] = key
        if not isinstance(ent.get("tier"), str) or not isinstance(ent.get("owner"), str):
            raise RuntimeError(f"契约缺 tier/owner：{key}")
    return arts


def _derive_whitelists() -> tuple[dict[str, Path], dict[str, Path], str]:
    if not ARTIFACTS_CONTRACT_ON:
        return dict(_LEGACY_READABLE_PANEL), dict(_LEGACY_READABLE_JSON), "legacy:switch"
    arts = load_artifacts_contract()
    return (
        {k: _artifact_path(v["path"]) for k, v in arts.items() if v["whitelist_group"] == "panel"},
        {k: _artifact_path(v["path"]) for k, v in arts.items() if v["whitelist_group"] == "json"},
        "contract",
    )


READABLE_PANEL: dict[str, Path]
READABLE_JSON: dict[str, Path]
READABLE_PANEL, READABLE_JSON, ARTIFACTS_MODE = _derive_whitelists()

READABLE_TEXT_DIR: dict[str, Path] = {
    "concept_tracking": SUMMER_DIR / "概念追踪",
    "daily_review": SUMMER_DIR / "每日复盘",
    "event_ledger": SUMMER_DIR / "事件台账",
}
READABLE_PARQUET_DIR: dict[str, Path] = {"tdx_5m": DATA_DIR / "cache" / "tdx_5m", "tdx_1m": DATA_DIR / "cache" / "tdx_1m"}
WRITABLE_PANEL: dict[str, Path] = {
    "watchlist": PANEL_DIR / "watchlist.json",
    "selection_filter": PANEL_DIR / "selection_filter.json",
    "selection_pool": PANEL_DIR / "selection_pool.json",
    "alert_plan": PANEL_DIR / "alert_plan_persistent.json",
}
READABLE_STATE: dict[str, Path] = {"kill_switch": STATE_DIR / "kill_switch.json"}
WRITABLE_STATE: dict[str, Path] = {
    "engine_state": STATE_DIR / "engine_state.json",
    "ui_notes": STATE_DIR / "ui_notes.json",
    "wake_switch": STATE_DIR / "wake_switch.json",
}
WRITABLE_MISC: dict[str, Path] = {
    "kline_indicator_settings": SUMMER_TOOLS_DIR / "xiaoshi_cache" / "kline_indicator_settings.json",
    "watchlist_enrich_cache": SUMMER_TOOLS_DIR / "xiaoshi_cache" / "watchlist_enrich_cache.json",
}
WRITABLE_JSONL: dict[str, Path] = {
    "alert_flow": PANEL_DIR / "alert_flow.jsonl",
    "wake_switch_audit": STATE_DIR / "wake_switch_audit.jsonl",
}


def db_path(name: str) -> Path | None: return READABLE_DB.get(name)
def text_dir(name: str) -> Path | None: return READABLE_TEXT_DIR.get(name)
def parquet_dir(name: str) -> Path | None: return READABLE_PARQUET_DIR.get(name)
def panel_path(name: str) -> Path | None: return READABLE_PANEL.get(name)
def json_path(name: str) -> Path | None: return READABLE_JSON.get(name)
def jsonl_writable(name: str) -> Path | None: return WRITABLE_JSONL.get(name)
def misc_writable(name: str) -> Path | None: return WRITABLE_MISC.get(name)
def panel_writable(name: str) -> Path | None: return WRITABLE_PANEL.get(name)
def state_writable(name: str) -> Path | None: return WRITABLE_STATE.get(name)
def state_readable(name: str) -> Path | None: return READABLE_STATE.get(name) or WRITABLE_STATE.get(name)


@dataclass(frozen=True)
class LibSpec:
    path: Path
    exports: tuple[str, ...]


READABLE_LIB: dict[str, LibSpec] = {
    "amv_contrib": LibSpec(_TOOLS / "amv_contrib.py", ("parts", "board_parts", "PART_KEYS", "PART_NAMES")),
    "amv_regime": LibSpec(_TOOLS / "amv_regime.py", ("compute_regime", "compute_regime_single", "stock_state", "stock_state_series", "latest_state", "sma")),
    "amv_struct_tag": LibSpec(_TOOLS / "amv_struct_tag.py", ("classify", "display", "compute_row", "ALL_TAGS", "FILTER_GROUPS")),
    "panel_scores": LibSpec(_TOOLS / "panel_scores.py", ("SCORE_W", "MIN_SAMPLES", "score_map", "score_trail", "rank_trail")),
    "indicators": LibSpec(WS / "engine" / "common" / "indicators.py", ("ema", "ma_series", "yellow_white_lines", "YELLOW_PERIODS", "WHITE_PERIOD")),
    "l2_mf": LibSpec(WS / "Hubagent" / "01" / "_tools" / "l2_mf.py", ("build_mf", "DEFAULT_LOOKBACK", "LOOKBACK_MIN", "LOOKBACK_MAX")),
    "zhixing_tianyan": LibSpec(_TOOLS / "zhixing_tianyan.py", ("build_main_position", "calc_main_position_from_records", "splice_cah_with_intraday", "DEFAULT_PURPLE_WINDOW")),
    "panic_breadth": LibSpec(WS / "engine" / "collectors" / "panic_breadth.py", (
        "WINDOW", "MIN_SAMPLE", "raw_from_snapshot", "score_row", "state_of", "panic_score",
        "prev_trading_day", "turnover_context", "amount_ratio_window", "amount_by_day",
    )),
}


def _vendored_lib(name: str) -> Path:
    return APP_DIR / "lib" / (name + ".py")


def lib_spec(name: str) -> LibSpec | None:
    if (spec := READABLE_LIB.get(name)) is None:
        return None
    if spec.path.is_file():
        return spec
    return LibSpec(path=local, exports=spec.exports) if (local := _vendored_lib(name)).is_file() else spec


def lib_path(name: str) -> Path | None:
    return spec.path if (spec := lib_spec(name)) else None


def plugin_out_dir(plugin_id: str) -> Path:
    p = OUT_DIR / plugin_id
    p.mkdir(parents=True, exist_ok=True)
    return p


_SAFE_NAME_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def _validate_safe_names(plugin_id: str, name: str, label: str) -> tuple[str, str]:
    pid, nm = str(plugin_id or ""), str(name or "")
    if not _SAFE_NAME_RE.fullmatch(pid) or not _SAFE_NAME_RE.fullmatch(nm) or not pid.strip(".") or not nm.strip("."):
        raise ValueError(f"plugin_id / {label} name 只允许字母数字与 ._-（≤64，不能是纯点）")
    return pid, nm


def plugin_cache_path(plugin_id: str, name: str) -> Path:
    pid, nm = _validate_safe_names(plugin_id, name, "cache")
    p = OUT_DIR / "_cache" / pid
    p.mkdir(parents=True, exist_ok=True)
    return p / (nm + ".json")


def plugin_output_file(plugin_id: str, name: str) -> Path:
    pid, nm = _validate_safe_names(plugin_id, name, "output")
    return OUT_DIR / pid / (nm + ".json")


def ensure_out_dir() -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    return OUT_DIR


@dataclass(frozen=True)
class SubprocessSpec:
    cmd: tuple[str, ...]
    timeout_s: float = 120.0
    cwd: Path | None = None


def _tool_spec(rel: str, timeout_s: float = 120.0) -> SubprocessSpec:
    return SubprocessSpec(cmd=(sys.executable, str(PANEL_V2_DIR / "tools" / rel)), timeout_s=timeout_s)


ALLOWED_SUBPROCESSES: dict[str, SubprocessSpec] = {
    "jzz_build": _tool_spec("daxiao/jzz_build.py"),
    "review_six_build": _tool_spec("review/review_six_build.py"),
    "diff_sector": _tool_spec("sector/diff_sector.py"),
    "index_880008_daily": _tool_spec("market_temp/index_880008_daily.py"),
    "build_stock_names": _tool_spec("common/build_stock_names.py"),
    "check_panel_consistency": _tool_spec("check_panel_consistency.py", timeout_s=60.0),
    "news_ingest": SubprocessSpec(cmd=(sys.executable, "-X", "utf8", "-m", "news_events", "ingest"), timeout_s=90.0, cwd=WS / "projects" / "news-events"),
    "ops_runner": _tool_spec("ops_runner.py", timeout_s=310.0),
}


def subprocess_spec(name: str) -> SubprocessSpec | None:
    return ALLOWED_SUBPROCESSES.get(name)
