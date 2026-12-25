# -*- coding: utf-8 -*-
"""selection 卡片前端静态契约检查（只读，不跑真浏览器）。"""
from __future__ import annotations

import json, os, re, shutil, subprocess
from pathlib import Path
import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[1]
FRONTEND_JS, MANIFEST = PLUGIN_DIR / "frontend.js", PLUGIN_DIR / "plugin.json"

BANNED = (
    ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(", ".rmdir(", ".symlink_to(",
    "os.remove(", "os.unlink(", "os.rename(", "os.replace(", "os.makedirs(", "shutil.rmtree(",
    "shutil.move(", "shutil.copy", "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
    "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
    "requests.post", "requests.put", "requests.delete", "requests.patch",
    "urllib.request.urlopen", "httpx.post", "httpx.put", "subprocess.", "os.system(", "os.popen(", "Popen(",
)
OPEN_WRITE_RE = re.compile(r"""open\s*\([^)]{0,240}?,\s*["'](?:w|a|wb|ab|x|xb)["']""")

READ_ENDPOINTS = [
    "/api/selection", "/api/selection?date=", "/api/selection?slot=", "/api/selection_slots",
    "/api/selection_live", "/api/selection_prefs", "/api/selection_pool", "/api/selection_pool?date=",
    "/api/selection_etf", "/api/selection_quotes?codes=",
    "/api/p/score/map", "/api/p/score/strategy_map?strat=", "/api/p/score/hints_map",
    "/api/p/perfect_chart/map", "/api/p/perfect_chart/meta", "/api/p/perfect_chart/rows?",
    "/api/panic", "/api/p/amv/regime", "/api/p/amv/breadth",
]
WRITE_ENDPOINTS = [
    "/api/selection_prefs", "/api/selection_slots", "/api/selection_slots/delete",
    "/api/p/watchlist/add", "/api/p/watchlist/remove", "/api/shell/run-script",
]
OLD_POOLS = [
    ("mainboard", "主板", "主"), ("chinext", "创业板", "创"), ("star", "科创板", "科"),
    ("bse", "北交所", "北"), ("st", "含ST", "ST"),
]

def _src() -> str:
    files = [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js"))
    return "\n".join(p.read_text(encoding="utf-8") for p in files)

def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))

def test_no_raw_hex_colors() -> None:
    found = re.findall(r"#[0-9a-fA-F]{3,8}\b", _src())
    assert not found, "frontend.js 出现裸 hex 色值：%s" % found[:8]

def test_no_raw_rgba_colors() -> None:
    bad = {}
    for path in [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js")):
        if hits := re.findall(r"rgba?\([^)]*\)", path.read_text(encoding="utf-8")):
            bad[path.name] = hits[:6]
    assert not bad, "selection 前端出现裸 rgb/rgba 色值：%s" % bad

def test_selection_js_files_within_line_budget() -> None:
    over = {p.name: len(p.read_text(encoding="utf-8").splitlines()) for p in [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js"))}
    over = {k: v for k, v in over.items() if v > 600}
    assert not over, "selection 前端存在超 600 行文件：%s" % over

def test_no_hidden_contextmenu_or_blocking_confirm() -> None:
    src = _src()
    assert "contextmenu" not in src and not re.search(r"(?:window\.)?\bconfirm\s*\(", src)
    assert ("'data-act': 'live-menu'" in src or 'data-act="live-menu"' in src) and "a === 'live-menu'" in src
    assert "armAction(" in (PLUGIN_DIR / "frontend" / "live.js").read_text(encoding="utf-8")

def test_reduced_motion_and_userfx_guards() -> None:
    for rel in ("css.js", "cards_css.js", "slots.js", "grade_slider.js", "history.js"):
        s = (PLUGIN_DIR / "frontend" / rel).read_text(encoding="utf-8")
        assert 'html[data-userfx="off"]' in s and "@media (prefers-reduced-motion: reduce)" in s

def test_uses_theme_tokens() -> None:
    src = _src()
    for token in ("var(--up)", "var(--down)", "var(--warn)", "var(--danger)", "var(--dim)",
                  "var(--accent)", "var(--card2)", "var(--fg-strong)", "var(--radius-pill)", "var(--border-color)"):
        assert token in src, "缺少主题 token %s" % token

def test_style_injected_once() -> None:
    src = _src()
    assert "selection-card-css" in src and "document.getElementById(STYLE_ID)" in src and not re.search(r"\.card\s*\{", src)

def test_no_write_or_subprocess_tokens() -> None:
    src = _src()
    assert not [t for t in BANNED if t in src] and not OPEN_WRITE_RE.search(src)

def test_only_local_or_shared_imports() -> None:
    for path in [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js")):
        for spec in re.findall(r"^\s*import\s[^'\"]*['\"]([^'\"]+)['\"]", path.read_text(encoding="utf-8"), re.M):
            assert (spec.startswith("./") or spec.startswith("/web/shared/")) and "http://" not in spec and "https://" not in spec

def test_no_global_writes() -> None:
    assert not re.search(r"(^|\s)(?:window|globalThis)\.[A-Za-z_$]+\s*=", _src()) and "window._selCache" not in _src()

def test_no_bare_fetch() -> None:
    assert "fetch(" not in _src()

def test_no_cross_plugin_dependency() -> None:
    src = _src()
    for bad in ("KLineApp", "watchBadges", "watchRegimeBadge", "kNameRaw", "kNameClick",
                "/api/p/kline", "/api/p/watchlist/enriched", "/api/p/watchlist/state"):
        assert bad not in src
    allowed = {
        "/api/p/score/map", "/api/p/score/strategy_map", "/api/p/score/hints_map",
        "/api/p/perfect_chart/map", "/api/p/perfect_chart/meta", "/api/p/perfect_chart/rows",
        "/api/p/amv/regime", "/api/p/amv/breadth", "/api/p/watchlist/add", "/api/p/watchlist/remove",
    }
    assert not [p for p in re.findall(r"/api/p/[\w.\-]+/?[\w.\-]*", src) if p not in allowed]

def test_read_endpoints_are_absolute_root_api() -> None:
    calls = re.findall(r"""api\.get\(\s*['"]([^'"]+)['"]""", _src())
    assert calls and all(p.startswith("/api/") and not p.startswith("http") and "/api/p/selection" not in p for p in calls)
    assert sorted(set(calls)) == sorted(READ_ENDPOINTS), sorted(set(calls))

def test_write_endpoints_are_the_three_declared() -> None:
    calls = re.findall(r"""api\.post\(\s*['"]([^'"]+)['"]""", _src())
    assert calls and all(p.startswith("/api/") for p in calls)
    assert sorted(set(calls)) == sorted(WRITE_ENDPOINTS), sorted(set(calls))

def test_pool_date_param_is_encoded() -> None:
    src = _src()
    assert "/api/selection_pool?date=' + encodeURIComponent(" in src and "/api/selection?date=' + encodeURIComponent(" in src

def test_virtual_scroll_constants() -> None:
    src = _src()
    assert re.search(r"const ROW_H = 42;", src) and "height:42px" in src and re.search(r"const BUFFER = 6;", src)

def test_rows_are_absolutely_positioned_by_index() -> None:
    src = _src()
    assert "i * ROW_H" in src and "total * ROW_H" in src and "position:absolute" in src

def test_visible_window_is_sliced_not_全部渲染() -> None:
    m = re.search(r"const paintRows = \(\) => \{([\s\S]*?)\n      \};", _src())
    assert m and "Math.floor(vpEl.scrollTop / ROW_H)" in m.group(1) and "for (let i = first; i < last; i++)" in m.group(1)
    assert "S.view.map" not in m.group(1) and "if (S.html.range === range) return;" in m.group(1)

def test_scroll_handler_is_throttled() -> None:
    src = _src()
    assert "requestAnimationFrame" in src and "addEventListener('scroll', onScroll, { passive: true })" in src

def test_sparkline_only_for_visible_rows() -> None:
    src = _src()
    m = re.search(r"const rowHtmlStock = \(r, top\) => \{([\s\S]*?)\n      \};", src)
    disp = re.search(r"const rowHtml = \(r, top\) => \{([\s\S]*?)\n      \};", src)
    assert m and "sparkSvg(r)" in m.group(1) and disp and "rowHtmlStock(r, top)" in disp.group(1)
    assert "sparkSvg(" not in disp.group(1) and src.count("sparkSvg(") == 2

def test_paint_time_recorded_for_perf() -> None:
    src = _src()
    assert "root.setAttribute('data-paint-ms'" in src and "root.setAttribute('data-rows'" in src

def test_sort_comparator_handles_nulls() -> None:
    src = _src()
    assert "if (na && nb) return 0;" in src and "if (na) return 1;" in src and "if (nb) return -1;" in src

def test_board_prefix_rules_match_old() -> None:
    m = re.search(r"function boardOf\(code6\) \{([\s\S]*?)\n\}", _src())
    assert m and all(pat in m.group(1) for pat in (r"/^(60\d{4}|00\d{4})$/", r"/^30\d{4}$/", r"/^688\d{3}$/", r"/^92\d{4}$/"))

def test_st_rule_matches_old() -> None:
    assert r"/^\*?ST/i" in _src()

def test_pools_match_old() -> None:
    m = re.search(r"const POOLS = \[([\s\S]*?)\n\];", _src())
    assert m and re.findall(r"key: '([a-z]+)', label: '([^']+)', short: '([^']+)'", m.group(1)) == OLD_POOLS

def test_kdj_ma_filter_all_groups_split_switches() -> None:
    src = _src()
    assert "if (m.kdjOn && (r.j == null || !(Number(r.j) < m.jMax))) return false;" in src and "if (m.maOn) {" in src
    assert "if (w == null || y == null || !(Number(w) >= Number(y) * m.shortOverLong)) return false;" in src
    assert "if (c == null || y == null || !(Number(c) >= Number(y) * m.closeOverLong)) return false;" in src
    assert "const MA_DEFAULTS = { kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 };" in src
    assert "if (g === '单针' && P.pin.on) {" in src

def test_kdj_ma_switches_render_for_every_group() -> None:
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    assert 'data-panel="more"' not in toolbar_src and "更多筛选" not in toolbar_src
    assert "'kdj', 'KDJ'" in toolbar_src and "'ma', '均线'" in toolbar_src and "'pin', '长短期'" in toolbar_src
    assert 'data-kdj-on' not in panels_src and 'data-ma-on' not in panels_src and 'data-pin-on' not in panels_src
    assert "data-kdj-preset=" in panels_src and "data-ma-preset=" in panels_src and "data-pin-preset=" in panels_src
    assert "const writeMa = (patch) => {" in _src() and "if (kind === 'kdj') {" in panels_src and "if (kind === 'ma') {" in panels_src

def test_hot_sector_retired_and_board_filter_standalone() -> None:
    src = _src()
    prefs_src = (PLUGIN_DIR / "frontend" / "prefs.js").read_text(encoding="utf-8")
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    frontend_src = FRONTEND_JS.read_text(encoding="utf-8")
    assert 'data-chip="hot"' not in src and "热门板块" not in toolbar_src
    assert 'data-panel="board"' not in src and "自选板块" not in toolbar_src and "data-board-sugs" not in panels_src
    assert "P.hot = { on: false };" in prefs_src and "P.boardOn = false;" in prefs_src
    m = re.search(r"const passFilterCore = \(r, skipKind\) => \{([\s\S]*?)\n  \};", prefs_src)
    assert m and all(r not in m.group(1) for r in ("P.hot", "hotOn", "boardOn", "selBoards"))
    assert "hot: { on: false }" in frontend_src and "boardOn: false" in frontend_src

def test_mcap_missing_is_filtered_out() -> None:
    assert "if (v == null || isNaN(v)) return false;" in _src()

def test_unified_escape_and_active_filter_clear_hooks() -> None:
    frontend_src = FRONTEND_JS.read_text(encoding="utf-8")
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    etf_src = (PLUGIN_DIR / "frontend" / "etf.js").read_text(encoding="utf-8")
    src = _src()
    assert "ev.key !== 'Escape'" in frontend_src and "removeEventListener('keydown'" in frontend_src
    assert "if (S.periodMenu) histCtl.closeMenu();" in frontend_src
    assert "data-clear-filter=" in toolbar_src and "data-clear-etf=" in etf_src
    assert "data-search" not in src and "data-etf-search" not in src and "search-clear" not in src

def test_columns_match_old_nine_columns() -> None:
    src = _src()
    m = re.search(r"const COLS = \[([\s\S]*?)\n\];", src)
    me = re.search(r"const COLS_ETF = \[([\s\S]*?)\n\];", src)
    assert m and me and "mav_pct" not in src
    assert re.findall(r"label: '([^']*)'", m.group(1)) == [
        "标的", "板块", "涨幅", "5分涨速", "入选期/价", "入选至今", "量比", "J", "打分", "流通市值", "主力净额", "走势", "要点提示", "",
    ]
    assert re.findall(r"label: '([^']*)'", me.group(1)) == [
        "标的", "分类", "涨幅", "5分涨速", "5日", "20日", "距MA20", "成交额(亿)", "量比", "尾盘占比", "",
    ]

def test_grid_tracks_match_cols() -> None:
    src = _src()
    m, mcols = re.search(r"\.sel-grid\{display:grid;grid-template-columns:([^;]+);", src), re.search(r"const COLS = \[([\s\S]*?)\n\];", src)
    me, me_cols = re.search(r"\.sel-grid\.is-etf\{grid-template-columns:([^;]+);", src), re.search(r"const COLS_ETF = \[([\s\S]*?)\n\];", src)
    assert m and mcols and len(m.group(1).split()) == len(re.findall(r"label: '[^']*'", mcols.group(1)))
    assert me and me_cols and len(me.group(1).split()) == len(re.findall(r"label: '[^']*'", me_cols.group(1)))

def test_score_column_is_readonly_projection() -> None:
    src = _src()
    assert "'/api/p/score/map'" in src and "readScore(" in src and "attachScoreRows(" in src
    assert "state: 'none'" in src and "日频收盘口径，盘中不更新" in src
    assert all(dim not in src for dim in ("dim_fund", "dim_trend", "dim_value", "dim_quality"))

def test_hint_cell_replaces_defense_column() -> None:
    src, css_src = _src(), (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    assert all(t in src for t in ("export function readHints(", "export function hintCell(", "export function hintTip(", "止损参考："))
    assert ".sel-hints" in css_src and ".sel-htag" in css_src

def test_sparkline_three_lines_shared_scale() -> None:
    m = re.search(r"function sparkSvg\(r\) \{([\s\S]*?)\n\}", _src())
    assert m and "const lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);" in m.group(1)
    assert "poly(ws, 'spw') + poly(ys, 'spy') + segHtml" in m.group(1)
    assert "(ws[i] > ys[i] && cs[i] > ys[i]) ? 'up' : 'down'" in m.group(1)

def test_veto_rows_greyed() -> None:
    src = _src()
    assert "veto_reason" in src and re.search(r"/\^\(V1\|V2\)/", src)

def test_prefs_save_debounced_and_readback_verified() -> None:
    src = _src()
    m = re.search(r"const savePrefs = \(\) => \{([\s\S]*?)\n      \};", src)
    assert re.search(r"const SAVE_DEBOUNCE_MS = 300;", src) and m
    assert "clearTimeout(S.saveTimer)" in m.group(1) and "api.post('/api/selection_prefs', sent)" in m.group(1)
    assert "api.get('/api/selection_prefs')" in m.group(1) and "回读一致" in m.group(1) and "回读与提交不一致" in m.group(1)

def test_prefs_payload_carries_all_nine_fields() -> None:
    m = re.search(r"const prefsPayload = \(\) => \(\{([\s\S]*?)\}\);", _src())
    assert m and all(k + ":" in m.group(1) for k in ("pools", "ma", "pin", "boards", "boardOn", "sigs", "inds", "cons", "hot"))

def test_pool_toggle_uses_inline_second_click() -> None:
    src = _src()
    assert re.search(r"const ARM_MS = 4000;", src) and "const armAction = (btnEl, idle, armText, idleCls, run) => {" in src
    assert "btnEl.getAttribute('data-arm') === '1'" in src and "'确认移出？' : '确认入池？'" in src

def test_pool_write_uses_server_receipt_not_optimistic_update() -> None:
    m = re.search(r"const poolToggle = async \(code, btnEl\) => \{([\s\S]*?)\n      \};", _src())
    assert m and "await api.post('/api/p/watchlist/remove'" in m.group(1) and "await api.post('/api/p/watchlist/add'" in m.group(1)
    assert "await loadPool();" in m.group(1) and "S.poolSet = new Set(" not in m.group(1)

def test_failure_receipt_rendered_verbatim() -> None:
    src = _src()
    assert all(p in src for p in ("'保存筛选偏好失败：'", "'移出选股池失败：'", "'加入选股池失败：'"))
    assert not re.search(r"setTimeout\([^)]*api\.post", src)

def test_submitting_guard_prevents_double_post() -> None:
    m = re.search(r"const poolToggle = async \(code, btnEl\) => \{([\s\S]*?)\n      \};", _src())
    assert m and "if (S.submitting) return;" in m.group(1) and "S.submitting = true;" in m.group(1)

def test_pool_snapshot_switch_is_read_only() -> None:
    src = _src()
    assert "const cur = pool.is_current !== false;" in src and "(cur ? '<button type=\"button\" class=\"sel-star on\" data-pool=" in src

def test_live_quote_overlay_covers_after_close() -> None:
    src, live_src = _src(), (PLUGIN_DIR / "frontend" / "live.js").read_text(encoding="utf-8")
    assert "quoteWindow" not in src and "LIVE_IDLE_MS" in live_src
    assert all(t in live_src for t in ("frozen_close", "post_close_solidified", "post_close_transition", "盘中实时", "收盘实时(待固化)", "盘后固化"))
    assert 'data-k="pct_5m"' in src and '[data-k="pct_5m"]' in live_src and '[data-k="since_pct"]' in live_src

def test_no_refresh_every_declared() -> None:
    assert not re.search(r"^\s*refreshEvery\s*:", _src(), re.M) and "async refresh()" in _src()

def test_refresh_guarded() -> None:
    m = re.search(r"async refresh\(\) \{([\s\S]*?)\n    \},", _src())
    assert m and all(t in m.group(1) for t in ("S.alive", "S.loading", "S.saving", "S.submitting"))

def test_event_delegation_not_inline_onclick() -> None:
    src = _src()
    assert "wrap.addEventListener('click'" in src and "onclick=" not in src and "innerHTML = html" in src

def test_unmount_releases_state() -> None:
    m = re.search(r"async unmount\(\) \{([\s\S]*?)\n    \},", _src())
    assert m and all(t in m.group(1) for t in ("S.alive = false", "clearTimeout(S.toastTimer)", "clearTimeout(S.armTimer)", "clearTimeout(S.saveTimer)", "removeEventListener('resize'", "this._sel = null"))

def test_load_guarded_against_reentry() -> None:
    m = re.search(r"const load = async \(\) => \{([\s\S]*?)\n      \};", _src())
    assert m and "if (!S.alive || S.loading) return;" in m.group(1) and m.group(1).count("api.get(") == 9 and "api.post" not in m.group(1)

def test_manifest_card_matches_frontend() -> None:
    data, src = _manifest(), _src()
    assert data["frontend"]["module"] == "frontend.js" and [c["id"] for c in data["frontend"]["cards"]] == ["selection.main"]
    assert re.search(r"id: 'selection\.main'", src) and re.search(r"order: 55", src)

def test_manifest_has_no_write_permission() -> None:
    data = _manifest()
    assert set(data["data"]["write"]) == {"selection_filter", "selection_pool"} and data["backend"]["mount"] == "root"

def test_mainline_and_regime_controls_present() -> None:
    src = _src()
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    slider_src = (PLUGIN_DIR / "frontend" / "grade_slider.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    prefs_src = (PLUGIN_DIR / "frontend" / "prefs.js").read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    backend_src = (PLUGIN_DIR / "backend.py").read_text(encoding="utf-8")
    assert "mainline: Optional[str] = None" in backend_src
    assert 'data-panel="grade"' in toolbar_src and "主线/板块等级" in slider_src and "个股等级" in slider_src
    assert 'data-panel="mlgrade"' not in toolbar_src and 'data-panel="stkgrade"' not in toolbar_src
    assert "sel-grade-pop" in slider_src and "position:absolute" in slider_src
    assert 'data-panel="mainline"' not in toolbar_src and 'data-grade="' not in toolbar_src
    assert 'data-toggle="mlrole"' in toolbar_src and "data-grade-slider=" in slider_src
    assert "ML_SLIDER_STEPS" in slider_src and "STK_SLIDER_STEPS" in slider_src and "ArrowLeft" in slider_src and "ArrowRight" in slider_src
    assert "passMlGrade(" in prefs_src and "passStkGrade(" in prefs_src and "S.showLpWatch" in prefs_src
    assert "export function roleBadge(" in cells_src and "export function conceptTip(" in cells_src
    assert 'data-act="toggle-lp-watch"' in toolbar_src and "大盘空头防御中" in toolbar_src
    assert "roleBadge(r)" in src and "sectorCell(r.sector, r.mainline, r.concept, r.true_cluster)" in src
    assert ".sel-ml." in css_src and ".sel-role." in css_src and ".sel-regime-bar" in css_src

def test_ge40_mcap_shortcut_and_2pct_defense_hint() -> None:
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    assert 'data-act="mcap-ge40"' in panels_src and "≥40亿" in panels_src and "a === 'mcap-ge40'" in _src() and "止损参考：" in cells_src

def test_zg_clean_top30_and_gap4_controls() -> None:
    src, toolbar_src = _src(), (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    prefs_src = (PLUGIN_DIR / "frontend" / "prefs.js").read_text(encoding="utf-8")
    backend_src = (PLUGIN_DIR / "backend.py").read_text(encoding="utf-8")
    assert "zgClean: Optional[bool] = None" in backend_src and "'zgClean'" in prefs_src
    assert 'data-toggle="zgclean"' in toolbar_src and "精选Top30" in toolbar_src and 'data-toggle="pconly"' in toolbar_src
    assert "export function zgTags(" in cells_src and "export function gapWarnBadge(" in cells_src and "zgTags(r)" in src

def test_v5_strategy_score_and_zgclean_guard() -> None:
    src = _src()
    assert all(t in src for t in ("STRAT_GROUP_MAP", "'砖形图': 'BRICK'", "'单针': 'NEEDLE'", "effectiveDscore", "S.zgClean === false", "sel-htag"))

def test_v7_pin_presets_and_rs_u40_ui_contract() -> None:
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    assert "'80,30'" in panels_src and "'70,35'" not in panels_src and "rs_u40_20d" in cells_src and ".sel-htag.rs" in css_src

def test_import_has_zero_dom_side_effects() -> None:
    frontend_src = FRONTEND_JS.read_text(encoding="utf-8")
    assert "ensureStyle(" not in frontend_src.split("export default", 1)[0] and "ensureStyle();" in frontend_src.split("async mount(root, ctx)", 1)[1]
    assert (PLUGIN_DIR / "frontend" / "grade_slider.js").is_file() and (PLUGIN_DIR / "frontend" / "history.js").is_file()

def test_card_first_default_and_kline_pool_contract() -> None:
    src = _src()
    cards_src, cards_css = (PLUGIN_DIR / "frontend" / "cards.js").read_text(encoding="utf-8"), (PLUGIN_DIR / "frontend" / "cards_css.js").read_text(encoding="utf-8")
    toolbar_src, hist_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8"), (PLUGIN_DIR / "frontend" / "history.js").read_text(encoding="utf-8")
    assert "LS_VIEW = 'sel_view_v1'" in src and "localStorage.getItem(LS_VIEW) === 'list' ? 'list' : 'card'" in src
    assert "'data-viewmode': 'card'" in toolbar_src and "'data-viewmode': 'list'" in toolbar_src
    assert "sel-bcard pv-card" in cards_src and "cardTrackBarHtml" in cards_src and ".sel-bc-track" in cards_css
    assert 'html[data-userfx="off"]' in cards_css and "@media (prefers-reduced-motion: reduce)" in cards_css
    assert "buildKlinePool" in cards_src and "syncKlinePools(S);" in FRONTEND_JS.read_text(encoding="utf-8")
    assert "period-menu" in hist_src and "since_pct" in hist_src

def _find_jsdom_dir() -> Path | None:
    for env_dir in os.environ.get("NODE_PATH", "").split(os.pathsep):
        if env_dir and (Path(env_dir) / "jsdom").exists(): return Path(env_dir)
    cur = Path(__file__).resolve().parent
    while True:
        if (cur / "node_modules" / "jsdom").exists(): return cur / "node_modules"
        if cur.parent == cur: return None
        cur = cur.parent

def test_selection_ui_offline_jsdom_suite() -> None:
    node_bin, jsdom_root = shutil.which("node"), _find_jsdom_dir()
    if not node_bin or jsdom_root is None: pytest.skip("node or jsdom unavailable")
    script = Path(__file__).resolve().parent / "test_selection_ui.mjs"
    proc = subprocess.run([node_bin, str(script)], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "NODE_PATH": str(jsdom_root)}, timeout=30)
    assert proc.returncode == 0, f"test_selection_ui.mjs failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    m = re.search(r"PASS (\d+)/(\d+)", proc.stdout)
    assert m and int(m.group(1)) == int(m.group(2)) >= 15, proc.stdout

def test_selection_cards_no_duplicate_why_and_suppress_hover() -> None:
    cards_src, css_src = (PLUGIN_DIR / "frontend" / "cards.js").read_text(encoding="utf-8"), (PLUGIN_DIR / "frontend" / "cards_css.js").read_text(encoding="utf-8")
    assert "sel-bc-why" not in cards_src and "sel-bc-why" not in css_src and 'data-no-hover-card="1"' in cards_src
    m = re.search(r"export const STOCK_CARD_H\s*=\s*(\d+);", cards_src)
    assert m and int(m.group(1)) == 236 and "height:236px" in css_src

def test_norm_mcap_sanitizes_zero_yi_defaults() -> None:
    if not (node_bin := shutil.which("node")): pytest.skip("node unavailable")
    prefs_url, app_dir = (PLUGIN_DIR / "frontend" / "prefs.js").resolve().as_uri(), PLUGIN_DIR.parents[1].resolve().as_posix()
    script = (
        "import assert from 'node:assert/strict';\nimport { registerHooks } from 'node:module';\nimport { join } from 'node:path';\nimport { pathToFileURL } from 'node:url';\n"
        f"const APP_DIR = {json.dumps(app_dir)};\n"
        "registerHooks({ resolve(spec, ctx, next) { const c = spec.split('?', 1)[0]; return c.startsWith('/web/') ? { url: pathToFileURL(join(APP_DIR, c.slice(1))).href, shortCircuit: true } : next(spec, ctx); } });\n"
        f"const {{ normMcap, mcapLabel }} = await import({json.dumps(prefs_url)});\n"
        "assert.deepEqual(normMcap({ min: 0, max: 0 }), { min: '', max: '' });\nassert.deepEqual(normMcap({ min: 40, max: 300 }), { min: 40, max: 300 });\nassert.equal(mcapLabel(normMcap({ min: 0, max: 0 })), '不限');\n"
    )
    proc = subprocess.run([node_bin, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert proc.returncode == 0, f"normMcap check failed:\n{proc.stdout}\n{proc.stderr}"

def test_perfect_chart_stamp_and_v7_shadow_tip_contract() -> None:
    if not (node_bin := shutil.which("node")): pytest.skip("node unavailable")
    pc_url, cells_url, app_dir = (PLUGIN_DIR / "frontend" / "perfect_chart.js").resolve().as_uri(), (PLUGIN_DIR / "frontend" / "cells.js").resolve().as_uri(), PLUGIN_DIR.parents[1].resolve().as_posix()
    script = (
        "import assert from 'node:assert/strict';\nimport { registerHooks } from 'node:module';\nimport { join } from 'node:path';\nimport { pathToFileURL } from 'node:url';\n"
        f"const APP_DIR = {json.dumps(app_dir)};\n"
        "registerHooks({ resolve(spec, ctx, next) { const c = spec.split('?', 1)[0]; return c.startsWith('/web/') ? { url: pathToFileURL(join(APP_DIR, c.slice(1))).href, shortCircuit: true } : next(spec, ctx); } });\n"
        f"const {{ readPerfectChart, pcStampHtml }} = await import({json.dumps(pc_url)});\nconst {{ readHints, dsTip }} = await import({json.dumps(cells_url)});\n"
        "const pc = readPerfectChart({ ok: true, asof: '2026-12-14', map: { '600366': ['B1', 88.2, 'S', 88.2, 21.0, 0, 85.4, 18.0, 1, 0.62], '688799': ['B2', 81.5, 'A', 20.0, 81.5, 0, 30.0, 15.0, 0, 1.85] }, protos: { '600366': { B1: '白线缩量回踩B1' } }, res: { '600366': ['B1×砖型图共振'] } });\n"
        "const S = { group: 'B1', pc, score: { state: 'ok', asof: '2026-12-14', map: { '600366': [74.5, 'A', 120] } }, hints: readHints({ available: true, map: {}, v7_shadow: { '600366': [81.2, 'S'] } }) };\n"
        "assert.ok(pcStampHtml({ code6: '600366' }, S).includes('✦ 完美图'));\nassert.equal(pcStampHtml({ code6: '688799' }, S), '');\nassert.ok(dsTip(S, '600366').includes('v7分市值影子 81.2 (S)'));\n"
    )
    proc = subprocess.run([node_bin, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert proc.returncode == 0, f"perfect_chart selection contract failed:\n{proc.stdout}\n{proc.stderr}"

def test_no_ai_review_button_on_selection_page() -> None:
    assert all(f not in _src() for f in ("open-ai-review", "sel-ai-btn", "panel:open-ai-review"))

def test_perfect_chart_fusion_three_modes_and_trap_contract() -> None:
    src, toolbar_src, pc_src = _src(), (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8"), (PLUGIN_DIR / "frontend" / "perfect_chart.js").read_text(encoding="utf-8")
    pc_manifest = json.loads((PLUGIN_DIR.parent / "perfect_chart" / "plugin.json").read_text(encoding="utf-8"))
    assert "nav" not in pc_manifest and pc_manifest.get("frontend", {}).get("cards") == []
    assert all(m in toolbar_src for m in ("'data-mode': 'stock'", "'data-mode': 'pc'", "'data-mode': 'etf'", "完美图海选", "规则选股"))
    assert "⚠ 好看的陷阱" in src and "perfect_chart_refresh" in pc_src and "__v2SimShell" in pc_src


def test_t2a_pop_blur_denoising_and_typography_floor() -> None:
    src = _src()
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    cards_css = (PLUGIN_DIR / "frontend" / "cards_css.js").read_text(encoding="utf-8")
    assert "blur(10px)" not in src
    assert "backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur)" in css_src
    assert "backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur)" in cards_css
    assert ".sel-ml.accel" in css_src and "var(--up-bg)" in css_src
    assert ".sel-htag.bad{" in css_src and ".sel-htag.warn{" in css_src
    assert ".sel-line{" in css_src and "border:1px solid var(--line-soft)" in css_src
    assert ".sel-preset{" in css_src and "border-color:var(--line-soft);color:var(--dim)" in css_src
    assert ".sel-etf-cat{" in cards_css and "border:1px solid var(--line-soft)" in cards_css
    sizes = re.findall(r"font-size\s*:\s*([0-9.]+)(rem|px)", src)
    assert sizes and all(unit == "rem" and float(val) >= 0.65 for val, unit in sizes), sizes


def test_t2a_compositor_motion_and_live_dot_contract() -> None:
    src = _src()
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    cards_css = (PLUGIN_DIR / "frontend" / "cards_css.js").read_text(encoding="utf-8")
    cards_src = (PLUGIN_DIR / "frontend" / "cards.js").read_text(encoding="utf-8")
    assert "width:100%" in cards_css and "transform-origin:left center" in cards_css
    assert "transition:transform var(--fx-base) var(--ease-out)" in cards_css
    assert "transform:scaleX(" in cards_src and 'style="width:' not in cards_src
    for tr in re.findall(r"transition\s*:\s*([^;}\"'`]+)", src):
        assert not re.search(r"\b(?:all|width|height|left|top|margin)\b", tr), tr
    assert ".sel-btn.is-live::before{" in css_src and "sel-btn.is-live::before" in css_src
    assert not re.search(r"\.sel-btn\.is-live\{[^}]*animation:", css_src)


def test_t2a_container_queries_and_progressive_anchor_positioning() -> None:
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    cards_css = (PLUGIN_DIR / "frontend" / "cards_css.js").read_text(encoding="utf-8")
    slider_src = (PLUGIN_DIR / "frontend" / "grade_slider.js").read_text(encoding="utf-8")
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    assert ".sel-tablewrap.is-card-view{container-type:inline-size" in cards_css
    assert not re.search(r"\.sel-card\{[^}]*container-type", css_src)
    assert "@container (max-width: 960px)" in cards_css and "@container (max-width: 600px)" in cards_css
    for mod_css in (css_src, cards_css, slider_src):
        assert "@supports (position-area: block-end)" in mod_css
        stripped = re.sub(r"@supports\s*\(position-area:\s*block-end\)\s*\{(?:[^{}]|\{[^{}]*\})*\}", "", mod_css)
        assert "inset:auto" not in stripped and "inset: auto" not in stripped
    assert "placeGradePop" in panels_src and "getBoundingClientRect" in panels_src
    assert "mountAnchoredMenu" in cells_src and "getBoundingClientRect" in cells_src
