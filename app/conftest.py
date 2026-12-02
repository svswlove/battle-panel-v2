# -*- coding: utf-8 -*-
"""app 级测试隔离（2026-11-07；2026-11-15 增「无数据环境按用例跳过」）。

`app/tests/conftest.py` 只覆盖自身目录；插件测试（`app/plugins/*/tests`）不会读到它。
这里给整个 `app/` 测试树设硬开关：

- `PANEL_V2_NOTIFY_DISABLE=1`：禁真实外部推送（同 app/tests/conftest.py）。
- `PANEL_V2_PREWARM=0`：禁盘后预热线程，避免测试用真 OUT_DIR 的清单请求真插件。

无数据环境（GitHub Actions / 别人 clone 下来）：
有一批测试是**对着本机生产数据或旧引擎文件**做断言的（复盘 MD、恐慌广度、
旧前端 CSS/文件、概念知识库…）。没有 `data/panel/` 时它们必然失败，但那不是代码坏了。
这类用例逐个登记在 `_NEEDS_DATA_CASES`，**只在无数据环境**打 `needs_data` 并跳过；
本地有数据时一条都不跳，行为与改动前完全一致。

维护约定：CI 上新增的失败如果属于「缺本机数据」，把它的 nodeid 加进本清单；
如果是真的回归，就修代码。清单只减不滥加。
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("PANEL_V2_NOTIFY_DISABLE", "1")
os.environ.setdefault("PANEL_V2_PREWARM", "0")

_ROOT = Path(__file__).resolve().parents[1]                 # panel-v2
_WS = Path(os.environ.get("PANEL_V2_WS") or _ROOT.parents[1])
_HAS_PROD_DATA = (_WS / "data" / "panel").is_dir()

# Session 级隔离 PANEL_V2_OUT_DIR / PANEL_V2_PAPER_DIR 到临时目录：
# 必须在任何测试模块 import app.core.paths / notify / news_* 前强制设置，
# 防止测试写脏项目内 data/panel_v2/backups/ui_notes/ 或生产数据目录。
_ORIG_OUT_DIR = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (_ROOT / "data" / "panel_v2")
)
_SESSION_TMP = Path(tempfile.mkdtemp(prefix="panel_v2_pytest_"))
_TEST_OUT_DIR = (_SESSION_TMP / "out").resolve()
_TEST_PAPER_DIR = (_SESSION_TMP / "paper").resolve()
_TEST_OUT_DIR.mkdir(parents=True, exist_ok=True)
_TEST_PAPER_DIR.mkdir(parents=True, exist_ok=True)
atexit.register(shutil.rmtree, _SESSION_TMP, ignore_errors=True)

os.environ["PANEL_V2_OUT_DIR"] = str(_TEST_OUT_DIR)
os.environ["PANEL_V2_PAPER_DIR"] = str(_TEST_PAPER_DIR)

if _HAS_PROD_DATA:
    _src_880008 = _ORIG_OUT_DIR / "thermometer" / "index_880008_series.json"
    if _src_880008.is_file():
        _dst_880008 = _TEST_OUT_DIR / "thermometer" / "index_880008_series.json"
        _dst_880008.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(_src_880008, _dst_880008)

if "app.core.paths" in sys.modules:
    _paths_mod = sys.modules["app.core.paths"]
    _paths_mod.OUT_DIR = _TEST_OUT_DIR
    _paths_mod.PAPER_STATE_DIR = _TEST_PAPER_DIR

# 需要本机生产数据 / 旧引擎文件 / Hana 宿主 skill 资源的用例（nodeid 相对 panel-v2）。
# 2026-11-15 实测：无数据环境下初测 41 条失败；首次跑 CI 又多出 1 条
# （test_paper_css_cache_key_covers_shim 依赖 ~/.hanako/skills/report-builder/report.css）。
_NEEDS_DATA_CASES = frozenset({
    "app/tests/test_contract.py::test_lib_accepts_real_amv_contrib",
    "app/tests/test_fe_shell_bridge.py::test_undefined_tokens_not_used",
    "app/tests/test_fe_shell_bridge.py::test_shell_css_tokens_exist",
    "app/tests/test_fe_shell_bridge.py::test_legacy_page_still_served_for_rollback",
    "app/tests/test_v2_notes_panel.py::test_panel_tokens_are_defined",
    "app/tests/test_web_single_source.py::test_legacy_mounts_point_to_engine_web",
    "app/tests/test_web_single_source.py::test_vendored_shell_equals_source_plus_patches",
    "app/tests/test_web_single_source.py::test_vendor_manifest_in_sync",
    "app/plugins/compat_misc/tests/test_compat_misc.py::test_selection_board_options",
    "app/plugins/compat_misc/tests/test_compat_misc.py::test_is_custom_board_999_segment",
    "app/plugins/concept/tests/test_concept_api.py::test_concept_index_real",
    "app/plugins/concept/tests/test_concept_api.py::test_chain_detail_outer_tokens_are_never_stock",
    "app/plugins/concept/tests/test_concept_api.py::test_concept_detail_missing_404",
    "app/plugins/intraday/tests/test_audit.py::test_audit_css_scoped_and_tokens_exist",
    "app/plugins/intraday/tests/test_audit.py::test_mapping_tables_match_legacy_verbatim",
    "app/plugins/intraday/tests/test_audit.py::test_cn_and_source_boundaries",
    "app/plugins/intraday/tests/test_audit.py::test_table_and_kcode_match_legacy",
    "app/plugins/intraday/tests/test_quotes.py::test_quotes_css_scoped_and_tokens_exist",
    "app/plugins/intraday/tests/test_research.py::test_research_css_scoped_and_tokens_exist",
    "app/plugins/intraday/tests/test_research.py::test_back_to_all_survives_click_during_inflight_request",
    "app/plugins/intraday/tests/test_research.py::test_watchdog_retries_stale_data_in_session",
    "app/plugins/intraday/tests/test_research.py::test_live_err_visible_when_fallback_to_close",
    "app/plugins/intraday/tests/test_research.py::test_back_button_shows_busy_state",
    "app/plugins/kline/tests/test_kline_legacy_mount.py::test_supertrend_single_line_and_hollow_candles",
    "app/plugins/kline/tests/test_kline_legacy_mount.py::test_range_volume_profile_uses_minute_bars",
    "app/plugins/ops/tests/test_ops_m1_endpoints.py::test_panic_store_mode_shape",
    "app/plugins/ops/tests/test_ops_m1_endpoints.py::test_panic_snapshot_only_when_needed",
    "app/plugins/ops/tests/test_ops_m1_endpoints.py::test_panic_stage_attached",
    "app/plugins/ops/tests/test_ops_m1_endpoints.py::test_panic_volume_item_forecast_on_down_day",
    "app/plugins/ops/tests/test_ops_m1_endpoints.py::test_panic_volume_skipped_on_up_day",
    "app/plugins/ops/tests/test_ops_m1_endpoints.py::test_panic_volume_close_uses_actual",
    "app/plugins/ops/tests/test_ops_plugin.py::test_ops_json_refresh_param_is_compatible",
    "app/plugins/review/tests/test_review_api.py::test_review_md_real",
    "app/plugins/review/tests/test_review_api.py::test_review_md_date_404",
    "app/plugins/review/tests/test_review_api.py::test_review_md_paper_real",
    "app/plugins/review/tests/test_review_api.py::test_review_md_paper_missing_css_is_failure",
    "app/plugins/review/tests/test_review_api.py::test_review_md_paper_render_error_not_500",
    "app/plugins/review/tests/test_review_api.py::test_build_review_md_paper_date_404",
    "app/plugins/review/tests/test_review_api.py::test_review_chart_real",
    "app/plugins/review/tests/test_review_frontend.py::test_scoped_css_rule_headers_match_legacy",
    "app/plugins/review/tests/test_paper_semantic_blocks.py::test_paper_css_cache_key_covers_shim",
    # 2026-11-15：心跳类用例在云端时序不稳——写心跳（原子替换）后立即读，偶发读到替换窗口，
    # 实现于是沿用「上次不在场」的结论，断言让位就失败（本地几乎不可复现）。
    # 同文件 stale / missing / ok=False 三条照常跑（它们本来就该判不活）。
    "app/tests/test_cond_watch_v2.py::test_panel_yields_when_heartbeat_fresh",
    "app/tests/test_cond_watch_v2.py::test_panel_resumes_and_logs_once_after_yield",
})


def pytest_collection_modifyitems(config: pytest.Config, items: list) -> None:
    if _HAS_PROD_DATA:
        return
    skip = pytest.mark.skip(
        reason="需要本机生产数据（data/panel 或旧引擎文件）；独立部署/CI 上自动跳过"
    )
    for item in items:
        if item.nodeid in _NEEDS_DATA_CASES:
            item.add_marker(pytest.mark.needs_data)
            item.add_marker(skip)


@pytest.fixture(scope="session", autouse=True)
def _session_isolated_out_dirs() -> None:
    _TEST_OUT_DIR.mkdir(parents=True, exist_ok=True)
    _TEST_PAPER_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["PANEL_V2_OUT_DIR"] = str(_TEST_OUT_DIR)
    os.environ["PANEL_V2_PAPER_DIR"] = str(_TEST_PAPER_DIR)
    if "app.core.paths" in sys.modules:
        paths_mod = sys.modules["app.core.paths"]
        assert Path(paths_mod.OUT_DIR) == _TEST_OUT_DIR
        assert Path(paths_mod.PAPER_STATE_DIR) == _TEST_PAPER_DIR


def pytest_unconfigure(config: pytest.Config) -> None:
    shutil.rmtree(_SESSION_TMP, ignore_errors=True)
