# -*- coding: utf-8 -*-
"""watchlist 卡片前端静态检查（只读，不跑浏览器）。

守的是 docs/task_fe_batch1a.md §契约 与 tools/cutover_gate.py 的静态禁令：
  · 无裸 hex（颜色一律 themes.css token）
  · 零 import（不跨插件、不引依赖）
  · 无写盘 / 无子进程（门禁 banned tokens）
  · 只吃 ctx.api.get/post；写端点走 /api/watchlist/* 绝对路径（compat 层既定消费方式）
  · 刷新纪律：refreshEvery 5000 + 三种跳过条件
  · 卡片 id 与 manifest 一致
"""
import json
import re
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
FRONTEND_JS = PLUGIN_DIR / "frontend.js"
MANIFEST = PLUGIN_DIR / "plugin.json"

# 与 tools/cutover_gate.py::_check_no_write_code 同一份禁令（此处只守本插件前端）
BANNED = (
    ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(", ".rmdir(", ".symlink_to(",
    "os.remove(", "os.unlink(", "os.rename(", "os.replace(", "os.makedirs(", "shutil.rmtree(",
    "shutil.move(", "shutil.copy", "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
    "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
    "requests.post", "requests.put", "requests.delete", "requests.patch",
    "urllib.request.urlopen", "httpx.post", "httpx.put", "subprocess.", "os.system(", "os.popen(",
    "Popen(",
)

OPEN_WRITE_RE = re.compile(r"""open\s*\([^)]{0,240}?,\s*["'](?:w|a|wb|ab|x|xb)["']""")


def _src() -> str:
    files = [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js"))
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


# ---------------------------------------------------------------- 主题 / 颜色


def test_no_raw_hex_colors() -> None:
    """任务书 §契约 2：颜色一律走 token，禁裸 hex（#d33 / #178a4c 那批必须换掉）。"""
    found = re.findall(r"#[0-9a-fA-F]{3,8}\b", _src())
    assert not found, "frontend.js 出现裸 hex 色值：%s" % found[:8]


def test_uses_theme_tokens() -> None:
    src = _src()
    for token in ("var(--up)", "var(--down)", "var(--dim)", "var(--accent)"):
        assert token in src, "缺少主题 token %s" % token


# ---------------------------------------------------------------- 写盘 / 依赖


def test_no_write_or_subprocess_tokens() -> None:
    src = _src()
    hits = [t for t in BANNED if t in src]
    assert not hits, "frontend.js 命中门禁禁令：%s" % hits
    assert not OPEN_WRITE_RE.search(src), "frontend.js 出现 open(...,'w') 写模式"


def test_only_local_or_shared_imports() -> None:
    """无框架无构建：只允许本插件 ./frontend/*.js 或 /web/shared/*.js 导入。"""
    for path in [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js")):
        src = path.read_text(encoding="utf-8")
        for spec in re.findall(r"^\s*import\s[^'\"]*['\"]([^'\"]+)['\"]", src, re.M):
            assert spec.startswith("./") or spec.startswith("/web/shared/"), f"{path.name}: 非法导入 {spec}"
            assert "http://" not in spec and "https://" not in spec


def test_no_global_writes() -> None:
    """卡片只操作自己的 el，不写全局变量（任务书 §契约 4）。"""
    assert not re.search(r"(^|\s)(?:window|globalThis)\.[A-Za-z_$]+\s*=", _src())


# ---------------------------------------------------------------- 端点


def test_only_allowed_endpoints() -> None:
    """只吃 ctx.api（不裸 fetch），写端点全部走 /api/watchlist/* 绝对路径。"""
    src = _src()
    assert "fetch(" not in src, "应统一走 ctx.api.get/post，不直接 fetch"
    assert "api.get(" in src and "api.post(" in src
    for path in ("/api/p/watchlist/add", "/api/p/watchlist/remove", "/api/p/watchlist/move",
                 "/api/p/watchlist/reorder", "/api/p/watchlist/group/add",
                 "/api/p/watchlist/group/rename", "/api/p/watchlist/group/remove",
                 "/api/p/watchlist/search", "/api/p/watchlist/enriched"):
        assert "'" + path in src or '"' + path in src, "缺少端点 %s" % path


def test_write_endpoints_all_absolute_api_path() -> None:
    """写操作必须带 /api/ 前缀 —— shell 的 makeCtx 对 /api/ 开头不拼插件前缀。"""
    src = _src()
    calls = re.findall(r"""api\.post\(\s*['"]([^'"]+)['"]""", src)
    assert calls, "找不到任何 api.post 调用"
    for path in calls:
        assert path.startswith("/api/"), "写端点必须用绝对 /api/ 路径：%s" % path


# ---------------------------------------------------------------- 刷新纪律


def test_refresh_every_is_5000() -> None:
    assert re.search(r"refreshEvery:\s*5000", _src()), "任务书 §功能 10：refreshEvery 必须是 5000"


def test_level_type_rendered_in_chinese() -> None:
    """2026-11-06 主人：自选池卡的关键位不许显英文类型（YELLOW/EK_OPEN…）。

    数据源 focus_levels.json 的 level_type 是枚举英文；页面必须走 LV_CN 映射。
    新增类型时回退原值（不吞信息），但存量四类必须中文。
    """
    src = _src()
    assert "const LV_CN" in src, "缺关键位中文映射表"
    for k, v in (("YELLOW", "黄线"), ("WHITE", "白线"),
                 ("EK_OPEN", "动能K下沿"), ("EK_CLOSE", "动能K上沿"),
                 ("N_LOW", "N型低点")):
        assert ("%s: '%s'" % (k, v)) in src, "LV_CN 缺 %s→%s" % (k, v)
    assert "esc(LV_CN[lv.level_type]" in src, "关键位渲染必须走 LV_CN 映射"
    assert "esc(lv.level_type || " not in src, "不许直接渲染英文 level_type"


def test_refresh_skips_three_cases() -> None:
    """任务书 §契约 6：搜索框聚焦/非空、拖拽中、分组名编辑中 三种情况跳过刷新。"""
    src = _src()
    m = re.search(r"async refresh\(\)\s*\{(.+?)\n    \},", src, re.S)
    assert m, "找不到 refresh() 实现"
    body = m.group(1)
    assert "S.drag" in body, "拖拽中必须跳过刷新"
    assert "S.editing" in body, "分组名编辑中必须跳过刷新"
    assert "activeElement" in body and ".trim()" in body, "搜索框聚焦/非空必须跳过刷新"
    assert "S.reload()" in body, "通过时应走同一份 loadAll"


# ---------------------------------------------------------------- 卡片声明


def test_manifest_card_matches_frontend() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    cards = data["frontend"]["cards"]
    ids = [c["id"] for c in cards]
    assert ids == ["watchlist.main"]
    assert len(ids) == len(set(ids)), "卡片 id 必须唯一"
    src = _src()
    assert "export default" in src
    assert re.search(r"id:\s*['\"]watchlist\.main['\"]", src), "frontend.js 卡片 id 与 manifest 不一致"
    assert "mount(" in src and "unmount(" in src and "refresh(" in src


def test_cross_card_events_declared() -> None:
    """任务书 §不做：K 线/板块详情本批只派发 CustomEvent，无监听方时 console.debug。"""
    src = _src()
    assert "panel:open-kline" in src, "个股名称/代码需派发 panel:open-kline"
    assert "panel:open-sector" in src, "板块 chip 需派发 panel:open-sector"
    assert "console.debug" in src, "无监听方时应降级为 console.debug"


def test_mode_state_in_localstorage() -> None:
    """任务书 §功能 2：盘后/实时档状态存 localStorage 键 wl_mode_v1。"""
    src = _src()
    assert "wl_mode_v1" in src
    assert "localStorage.getItem" in src and "localStorage.setItem" in src


def test_meta_uses_relative_time() -> None:
    """主人标注 44：刷新时间不标到秒，用「刚刚 / N分钟前 / N小时前 / N天前」。"""
    src = _src()
    assert "const relTime = (s) =>" in src, "缺相对时间格式化"
    for word in ("刚刚", "分钟前", "小时前", "天前", "今天", "昨天"):
        assert word in src, "相对时间缺 %s 档" % word
    assert "relTime(d.quote_asof)" in src, "卡头行情时间未走 relTime"


# ---------------------------------------------------------------- 主人标注回归


def test_stock_card_kline_candles_and_volume() -> None:
    """自选卡主图 = 真实日 K 蜡烛图 + 黄白均线，副图 = 成交量柱（移除个股 AMV 副图）。"""
    src = _src()
    spark_src = (PLUGIN_DIR / "frontend" / "spark.js").read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    assert "ohlcv=1" in spark_src, "批量 spark 请求未开启 ohlcv=1"
    for cls in ("wl-wick", "wl-body", "wl-yl", "wl-wh", "wl-vol"):
        assert cls in spark_src and cls in css_src, "缺 K 线/成交量样式类：%s" % cls
    assert "stroke:var(--warn)" in css_src, "黄线未使用 var(--warn)"
    assert "stroke:var(--fg-strong)" in css_src, "白线未使用 var(--fg-strong)"
    assert "wl-amv-ma" not in src and "wl-amv-wh" not in src, "个股旧 AMV 副图应已移除"
    assert 'class="wl-amv"' not in src, "个股旧 AMV 副图线应已移除"
    # 板块卡片仍保留 AMV 副图
    assert "wl-amv2" in src and "sectorCardHtml" in src, "板块卡片 AMV 副图应保持正常"


def test_open_speed_module_cache() -> None:
    """主人标注 47：切 Tab 回来不再整页重拉。

    shell 切 Tab 会 unmount 并删宿主节点，插件内的 S 全部销毁；
    缓存必须放模块作用域（MOD）才活得过 unmount，重开时先画缓存再后台刷新。
    """
    src = _src()
    assert "const MOD = {" in src, "缺模块级缓存"
    for key in ("eod: MOD.eod", "live: MOD.live", "secEod: MOD.secEod", "secLive: MOD.secLive"):
        assert key in src, "缓存表未指向模块作用域：%s" % key
    assert "PAYLOAD_CACHE_MS" in src and "applyData(pc.data)" in src, "重开未走缓存首帧"
    # 缓存不能把旧价当现价：超过窗口就等新数据
    assert "(Date.now() - pc.at) < PAYLOAD_CACHE_MS" in src, "缓存窗口未做新鲜度判断"
    # 并行取数：条目与关键位一起发，不再串行等两个 RTT
    assert "Promise.all([" in src and "levelsP" in src, "条目/关键位未并行取"
    # 盘后档数据没变就不重建 DOM；但日线缓存过期必须重建（否则图停在旧数据上）
    assert "eodStale()" in src and "lastSig" in src, "缺「无变化不重绘」或日线过期重绘"



def test_yellow_line_has_enough_history() -> None:
    """主人标注 52：黄线 = (MA14+MA28+MA57+MA114)/4，前 113 根必然为空。

    原来只拉 limit=60 根，画出来的 45 个点里只有末尾 7 个有黄线（实测）；
    改 160 根后 45 个点全部有值，与收盘线同长。
    """
    src = _src()
    assert "limit=160" in src, "日线请求根数不足（黄线算不出全区间）"
    assert "bars.slice(-45)" in src, "显示窗口应保持最近 45 根"


def test_open_uses_batch_sparks() -> None:
    """2026-11-04：盘后档一次批量取整组 spark，不再逐票拉 /api/kline。

    取证：37 票逐票拉时服务端票均 112.8 ms（mf 43.8 / AMV 31.9 / 行业 4.9 / 流通股 3.9，
    副图一个都不用），合计 4.2 s 串行、1.5 MB 载荷；批量后 64 KB、冷取 ~0.9 s、20 s 内热取 ~5 ms。
    """
    src = _src()
    assert "/api/p/kline/sparks" in src, "关键：盘后档未走批量 spark 端点"
    assert "loadStockSparks" in src and "buildEodRec" in src
    assert "tail=45" in src and "limit=160" in src, "批量端点窗口应与单票口径一致"
    # 批量端点挂了不能整卡空图：必须保留逐票兜底
    assert "hydrateEodOneByOne" in src, "缺逐票兜底（批量端点故障时整组卡会空图）"
    m = re.search(r"const hydrateEodStocks = \(stocks\) => \{(.+?)\n      \};", src, re.S)
    assert m, "找不到 hydrateEodStocks 实现"
    body = m.group(1)
    assert "loadStockSparks" in body, "盘后档主路径必须是批量"
    assert "hydrateEodOneByOne" in body, "批量失败时要退逐票"


def test_dual_view_list_and_card_toggle() -> None:
    """自选页支持列表（默认、零火花图冷启动）与 M3 卡片双视图切换。"""
    src = _src()
    assert "wl_view_v1" in src
    assert "wl-list-tbl" in src and "wl-view-btn" in src
    assert "if (S.view === 'card') hydrate();" in src
    assert "await loadAll();" not in src or "loadAll();\n    }," in src


# ---------------------------------------------------------------- 0.4.0 重构回归


def test_no_raw_rgba_colors() -> None:
    """深色/浅色/护眼三主题一律走 semantic token 或 color-mix，禁止裸 rgb()/rgba()。"""
    found = re.findall(r"rgba?\([^)]*\)", _src())
    assert not found, "watchlist 前端出现裸 rgb/rgba 色值：%s" % found[:8]


def test_summary_bar_and_focus_filters() -> None:
    """分组体检摘要条 + 四类一键聚焦筛选 + 空筛选重置。"""
    src = _src()
    for token in ("wl-summary", "summaryBarHtml", "filterGroupItems",
                  "data-filter", "reset-filter", "查看全组",
                  "红灯", "买点", "近防线", "S/A核心"):
        assert token in src, "缺分组摘要/筛选要素：%s" % token
    # 筛选或非手动序时禁止覆盖全组顺序
    assert "canReorder" in src, "拖拽改序缺筛选/排序状态守卫"


def test_six_column_high_signal_stock_table() -> None:
    """列表视图精简为 6 列高信号排布，去噪移除主力净额/5日背离/个股旧四态。"""
    render_src = (PLUGIN_DIR / "frontend" / "render.js").read_text(encoding="utf-8")
    for col in ("标的", "现价 / 涨跌%", "v6打分 & 板块位", "体检与要点提示", "关键防线"):
        assert col in render_src, "6 列列表缺表头：%s" % col
    for sort_key in ("data-sort=\"chg\"" , "data-sort=\"score\"", "data-sort=\"hint_tier\"", "data-sort=\"lv\""):
        # 表头由 th() 动态拼接，校验 sort key 字面量在 listTableHtml 存在
        key = sort_key.split('"')[1]
        assert f"'{key}'" in render_src, "缺少排序键：%s" % key
    # 去噪验证：个股表头不再包含主力/5日背离
    m = re.search(r"export function listTableHtml\b(.+?)\n\}", render_src, re.S)
    assert m, "找不到 listTableHtml"
    tbl_body = m.group(1)
    assert "5日背离" not in tbl_body and "'flow'" not in tbl_body and "'div'" not in tbl_body


def test_v6_hints_single_source_integration() -> None:
    """只读消费 /api/p/score/hints_map（5 分钟 TTL + 404 静默降级 + 选股同源胶囊）。"""
    src = _src()
    assert "/api/p/score/hints_map?codes=" in src, "未对接 /api/p/score/hints_map"
    assert "HINTS_CACHE_MS" in src and "MOD.hints" in src, "缺 v6 hints 模块缓存与 TTL"
    assert "e.status === 404" in src and "disabled = true" in src, "缺 404 静默降级"
    for pill in ("1波建仓", "2波鱼身", "3波鱼尾", "平稳观察", "is-risk"):
        assert pill in src, "缺同源体检胶囊或风险行高亮：%s" % pill


def test_compact_overlay_card_view_and_no_card_levels() -> None:
    """个股卡片：名称/代码左上角与价格/涨幅右上角压图毛玻璃底托、去掉独立价格头行、去掉卡片防线行。"""
    src = _src()
    fe_src = FRONTEND_JS.read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    for cls in ("wl-ov-tl", "wl-ov-tr", "wl-ov-act", "wl-wc-ft", "wl-card-sc", "wl-wc-hints", "is-risk", "is-core"):
        assert cls in fe_src, "个股卡片缺样式类：%s" % cls
    assert "color-mix(in srgb,var(--card) 74%,transparent)" in css_src, "角标毛玻璃底托未按三主题 color-mix 实现"
    assert "wl-lvrow" not in src, "个股卡片应彻底移除 .wl-lvrow 防线行"
    assert 'class="wl-px"' not in src, "应删除独立价格头行 .wl-px"
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["version"] == "0.4.0", "plugin.json 版本号应为 0.4.0"


def test_card_font_size_control_and_tokens() -> None:
    """自选池顶栏提供 字号: 小 | 中 | 大 分段控件，持久化 wl_font_v1，通过 CSS 变量驱动卡片字号。"""
    src = _src()
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    assert "wl_font_v1" in src, "字号偏好未持久化到 localStorage['wl_font_v1']"
    assert "wl-font-seg" in src and "wl-font-btn" in src, "缺字号分段控件"
    for attr in ('data-wl-font="sm"', 'data-wl-font="md"', 'data-wl-font="lg"'):
        assert attr in css_src, "缺字号档位选择器：%s" % attr
    for var_name in ("--wl-fs-name", "--wl-fs-px", "--wl-fs-sub", "--wl-fs-chip"):
        assert var_name in css_src, "缺卡片字号 CSS 变量：%s" % var_name


def test_single_file_line_budget() -> None:
    """前端单文件须 <= 600 行。"""
    for path in [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js")):
        lines = path.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 600, f"{path.name} 行数超限：{len(lines)} > 600"


def test_hydrate_live_stocks_has_freshness_guard() -> None:
    """live 卡片模式每 5s 刷新不得绕过 LIVE_TTL 重复拉取 /api/intraday/<code>。"""
    spark_src = (PLUGIN_DIR / "frontend" / "spark.js").read_text(encoding="utf-8")
    m = re.search(r"const hydrateLiveStocks = \(stocks\) => \{(.+?)\n  \};", spark_src, re.S)
    assert m, "找不到 hydrateLiveStocks 实现"
    body = m.group(1)
    assert "fresh(S.live.get(" in body and "LIVE_TTL" in body, "hydrateLiveStocks 缺 LIVE_TTL 新鲜度守卫"


def test_kline_extent_excludes_ma_and_clips_overflow() -> None:
    """K 线主图 Y 轴仅由蜡烛 OHLC 决定（不含 YL/WH），顶部余量 0.18，且 .wl-main 有裁切保护。"""
    spark_src = (PLUGIN_DIR / "frontend" / "spark.js").read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    m = re.search(r"const buildEodRec = \(s\) => \{(.+?)\n  \};", spark_src, re.S)
    assert m, "找不到 buildEodRec 实现"
    body = m.group(1)
    pg_m = re.search(r"const priceGroups\s*=\s*([^\n;]+);", body)
    assert pg_m, "buildEodRec 缺少 priceGroups 定义"
    pg_expr = pg_m.group(1)
    assert "YL" not in pg_expr and "WH" not in pg_expr, f"priceGroups 不得纳入 YL/WH：{pg_expr}"
    assert "[O, H, L, C]" in pg_expr and "[C]" in pg_expr, f"priceGroups 应仅取 OHLC/C：{pg_expr}"
    assert "* 0.18" in body and "* 0.24" not in body, "顶部角标预留余量应收紧至 0.18"
    main_css = re.search(r"\.wl-main\{([^}]+)\}", css_src)
    assert main_css and "overflow:hidden" in main_css.group(1), ".wl-main 必须设置 overflow:hidden 裁切溢出均线"
