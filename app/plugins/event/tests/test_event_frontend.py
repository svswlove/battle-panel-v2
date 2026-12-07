# -*- coding: utf-8 -*-
"""event 卡片前端静态检查（只读，不跑浏览器）。

守的是任务书 §3.2/§3.3/§5 与 docs/CONTRACT.md §5：
  · 原生 ES module、零 import、零裸 fetch、零写盘、零子进程、不写全局
  · 颜色一律 themes.css token，**零裸 hex**；无图表库、无动画声明
  · 左列表 + 右顺序轴：节点间隔文案必须渲染（`ev-gap-txt`），节点可展开（`ev-detail`）
  · 安静事件标灰（`.ev-item.quiet`）+ 90 天阈值文案
  · 「距今」用后端下发的 today，不写死日期
  · NAV 接线：`event::event.main` 恰好一行，位置在「盘中」之后、「板块」之前
"""
import json
import re
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
FRONTEND_JS = PLUGIN_DIR / "frontend.js"
MANIFEST = PLUGIN_DIR / "plugin.json"
PROJECT = PLUGIN_DIR.parents[2]           # projects/panel-v2
SHELL = PROJECT / "app" / "web" / "shell_nav.js"
NEWS_FE = PROJECT / "app" / "plugins" / "news" / "frontend.js"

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
    return FRONTEND_JS.read_text(encoding="utf-8")


def test_no_raw_hex_colors() -> None:
    found = re.findall(r"#[0-9a-fA-F]{3,8}\b", _src())
    assert not found, "frontend.js 出现裸 hex 色值：%s" % found[:8]


def test_uses_theme_tokens_only() -> None:
    src = _src()
    for token in ("var(--fg)", "var(--fg-strong)", "var(--dim)", "var(--line)",
                  "var(--line-soft)", "var(--card2)", "var(--radius-sm)"):
        assert token in src, "缺少主题 token %s" % token
    # 全页无彩色：不许借 --accent / --up / --down / --warn 上色
    for banned in ("var(--accent", "var(--up", "var(--down", "var(--warn", "var(--danger"):
        assert banned not in src, "事件页禁用彩色语义 token：%s" % banned


def test_no_animation_and_no_chart() -> None:
    src = _src()
    assert "animation" not in src
    assert "transition" not in src
    for lib in ("echarts", "Chart.js", "d3.", "three"):
        assert lib not in src


def test_style_injected_once() -> None:
    src = _src()
    assert "event-card-css" in src
    assert "document.getElementById(STYLE_ID)" in src, "样式注入必须做 id 判重"


def test_no_write_or_subprocess_tokens() -> None:
    src = _src()
    hits = [t for t in BANNED if t in src]
    assert not hits, "frontend.js 命中门禁禁令：%s" % hits
    assert not OPEN_WRITE_RE.search(src)
    assert not re.search(r"^\s*import\s", src, re.M), "frontend.js 不应有任何 import"
    assert "fetch(" not in src, "只走 ctx.api.get，不裸 fetch"


def test_no_refresh_every() -> None:
    assert not re.search(r"refreshEvery\s*:", _src()), "台账是人录的，不需要轮询"


def test_timeline_contract_markers() -> None:
    src = _src()
    assert "ev-gap-txt" in src, "相邻节点间隔必须显式渲染（任务书 §3.3）"
    assert "间隔 " in src
    assert "ev-detail" in src and "hidden" in src, "节点点击展开详情"
    assert "t-policy" in src and "t-industry" in src and "t-company" in src and "t-market" in src
    assert "linear-gradient(90deg,var(--fg-strong) 0 50%,transparent 50% 100%)" in src, "产业=半实心"
    assert ".ev-item.quiet" in src and "安静" in src and "90 天" in src
    assert "data-open-kline" in src, "关联标的沿用壳的 K 线占位"
    assert "S.data.today" in src, "「距今」必须用后端下发的今天"


def test_manifest_declares_card() -> None:
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert m["id"] == "event"
    assert m["data"]["text"] == ["event_ledger"]
    assert m["data"]["write"] == []
    card = m["frontend"]["cards"][0]
    assert card["id"] == "event.main" and card["title"] == "事件"


def test_nav_wired_after_intraday() -> None:
    src = SHELL.read_text(encoding="utf-8")
    assert src.count("event::event.main") == 1, "NAV 只应有一行，拆卸时删这一行"
    i_event = src.index("event::event.main")
    i_intraday = src.index("intraday::intraday.main")
    i_sector = src.index("sector::sector.board")
    assert i_intraday < i_event < i_sector, "「事件」必须排在「盘中」之后、「板块」之前"
    assert "label: '事件'" in src


def test_news_disabled_timeline_button_removed() -> None:
    """任务书 §3.1：消息页那个禁用的「时间轴」按钮必须去掉（不是同一层东西）。"""
    src = NEWS_FE.read_text(encoding="utf-8")
    assert 'data-mode="timeline"' not in src
    assert "时间轴" not in src
