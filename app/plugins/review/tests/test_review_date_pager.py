# -*- coding: utf-8 -*-
"""第 2 单测试：每日复盘去重瘦身（两栏 + 原稿切换）与历史日期翻页器（回放防剧透 + 三路同日联动）。"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.review import backend, paper as review_paper, review_ledger, source as review_source

ROOT = Path(__file__).resolve().parents[4]
JSDOM_API = ROOT.parent.parent / "node_modules" / "jsdom" / "lib" / "api.js"
REPORT_CSS = Path.home() / ".hanako" / "skills" / "report-builder" / "report.css"
EXPECTED_KEYS = set(backend.REVIEW_MD_KEYS)
EXPECTED_PAPER_KEYS = EXPECTED_KEYS | set(backend.REVIEW_MD_PAPER_KEYS)


@dataclass
class _SimSnap:
    as_of_date: str
    reveal: bool = False


class _FakeSim:
    def __init__(self, active: bool = False, as_of_date: str = "", reveal: bool = False) -> None:
        self.active = active
        self.snap = _SimSnap(as_of_date=as_of_date, reveal=reveal)

    def is_replay(self) -> bool:
        return self.active

    def current(self) -> _SimSnap:
        return self.snap


class _FakeCtx:
    id = "review"

    def __init__(self, directory: Path, sim: _FakeSim | None = None) -> None:
        self.directory = Path(directory)
        self.sim = sim or _FakeSim()

    def text_dir(self, name: str) -> Path:
        if name != "daily_review":
            raise PermissionError(f"未声明 {name}")
        return self.directory


@pytest.fixture(autouse=True)
def _clean_review_caches():
    review_source.reset_caches()
    review_paper.reset_css_cache()
    yield
    review_source.reset_caches()
    review_paper.reset_css_cache()


def _seed_md(directory: Path, iso_date: str) -> None:
    md = f"# 日复盘 {iso_date}（测试）\n\n> 数据时点：收盘\n\n## 一、板块\n\n正文 {iso_date}。\n"
    (directory / f"日复盘 {iso_date}.md").write_text(md, encoding="utf-8")


def test_dates_extension_preserves_exact_keys_and_enforces_replay_cutoff(tmp_path: Path, monkeypatch) -> None:
    md_dir = tmp_path / "daily_review"
    md_dir.mkdir()
    for d in ("2026-12-20", "2026-12-24", "2026-12-23"):
        _seed_md(md_dir, d)
    (md_dir / "非法文件.md").write_text("bad", encoding="utf-8")

    ledger_file = tmp_path / "hyp_ledger.json"
    ledger_file.write_text(json.dumps([
        {
            "id": "H20261220-1", "raised": "20261220", "due": "20261223",
            "claim": "半导体延续", "test": "pct>0",
            "status": "hit", "verified": "2026-12-23", "actual": "+2.1%", "error_type": None,
        },
        {
            "id": "H20261223-1", "raised": "20261223", "due": "20261224",
            "claim": "消费修复", "test": "pct>0",
            "status": "miss", "verified": "2026-12-24", "actual": "-1.0%", "error_type": "情绪",
        },
    ], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(review_ledger, "ledger_path", lambda: ledger_file)

    sim = _FakeSim(active=False)
    ctx = _FakeCtx(md_dir, sim=sim)
    api_app = FastAPI()
    api_app.include_router(backend.register(ctx), prefix="/api")
    client = TestClient(api_app)

    # 1) 不带 include_dates 时：严守既有 10 键 / 14 键精确契约
    r_base = client.get("/api/review.md")
    assert r_base.status_code == 200
    assert set(r_base.json()) == EXPECTED_KEYS
    assert r_base.json()["date"] == "2026-12-24"

    if REPORT_CSS.exists():
        r_paper = client.get("/api/review.md", params={"paper": 1})
        assert r_paper.status_code == 200
        assert set(r_paper.json()) == EXPECTED_PAPER_KEYS

    # 2) 带 include_dates=1 与 /api/review_ledger.json：返回严格降序可用日期列表
    r_with_dates = client.get("/api/review.md", params={"include_dates": 1})
    assert r_with_dates.status_code == 200
    assert r_with_dates.json()["dates"] == ["2026-12-24", "2026-12-23", "2026-12-20"]

    r_lg = client.get("/api/review_ledger.json", params={"date": "2026-12-23"})
    assert r_lg.status_code == 200
    lg_body = r_lg.json()
    assert lg_body["dates"] == ["2026-12-24", "2026-12-23", "2026-12-20"]
    assert lg_body["asof"] == "2026-12-23"
    assert lg_body["stats_30d"]["hit"] == 1 and lg_body["stats_30d"]["miss"] == 0

    # 3) refresh=1 穿透 30s 扫描缓存，立即发现新落盘复盘 MD
    _seed_md(md_dir, "2026-12-25")
    assert client.get("/api/review_ledger.json").json()["dates"][0] == "2026-12-24"
    assert client.get("/api/review_ledger.json", params={"refresh": 1}).json()["dates"][0] == "2026-12-25"

    # 4) 回放防剧透截断：as_of=20261223 且 reveal=False -> 只允许 < 2026-12-23 的历史日
    sim.active = True
    sim.snap = _SimSnap(as_of_date="20261223", reveal=False)
    lg_unrevealed = client.get("/api/review_ledger.json").json()
    assert lg_unrevealed["dates"] == ["2026-12-20"]
    assert lg_unrevealed["asof"] == "2026-12-22"
    assert lg_unrevealed["stats_30d"]["hit"] == 0  # 12-23 核销结果不得提前泄露
    assert client.get("/api/review.md", params={"date": "2026-12-23"}).status_code == 423
    assert client.get("/api/review.md", params={"include_dates": 1}).json()["date"] == "2026-12-20"

    # 5) 回放破壁揭晓：reveal=True -> 解锁 2026-12-23，仍严格屏蔽 2026-12-24 / 2026-12-25
    sim.snap = _SimSnap(as_of_date="20261223", reveal=True)
    lg_revealed = client.get("/api/review_ledger.json").json()
    assert lg_revealed["dates"] == ["2026-12-23", "2026-12-20"]
    assert lg_revealed["asof"] == "2026-12-23"
    assert lg_revealed["stats_30d"]["hit"] == 1 and lg_revealed["stats_30d"]["miss"] == 0
    assert client.get("/api/review.md", params={"date": "2026-12-24"}).status_code == 423

    # 6) 回放异常空日期：安全截断为空列表
    sim.snap = _SimSnap(as_of_date="", reveal=False)
    assert client.get("/api/review_ledger.json").json()["dates"] == []


def test_frontend_merged_views_raw_toggle_and_three_way_date_sync() -> None:
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    shared_base_uri = (ROOT / "app" / "web" / "shared").as_uri().rstrip("/") + "/"
    loader_code = (
        f"export async function resolve(spec, ctx, next) {{"
        f" if (spec.startsWith('/web/shared/')) return {{ shortCircuit: true, url: {json.dumps(shared_base_uri)} + spec.slice('/web/shared/'.length) }};"
        f" return next(spec, ctx);"
        f" }}"
    )
    loader_url = "data:text/javascript," + loader_code
    fe_url = (ROOT / "app" / "plugins" / "review" / "frontend.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()
    script = f"""
import {{ register }} from 'node:module';
register({json.dumps(loader_url)});
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html data-theme="dark"><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.location = dom.window.location;
globalThis.MutationObserver = dom.window.MutationObserver;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.Event = dom.window.Event;

const DATES = ['2026-12-24', '2026-12-23', '2026-12-20'];
let failPaper = false;
const calls = [];
const flush = () => new Promise((r) => setTimeout(r, 25));

const api = {{
  async get(p) {{
    calls.push(p);
    const u = new URL(p, 'http://127.0.0.1:8810');
    const dt = u.searchParams.get('date') || DATES[0];
    if (u.pathname === '/api/review.md') {{
      if (u.searchParams.get('paper') === '1') {{
        if (failPaper) throw Object.assign(new Error('paper boom'), {{ status: 502 }});
        return {{
          paper: true, degraded: false, date: dt, file: `日复盘 ${{dt}}.md`, mtime_ns: 1700000000000000000,
          html: `<div class="rvp-hero">结论 ${{dt}}</div><section class="sec"><h2 class="sec-h"><span class="s-num">01</span><span class="s-t">温度</span></h2></section><section class="sec"><h2 class="sec-h"><span class="s-num">02</span><span class="s-t">主线</span></h2></section>`,
          css: '#panel-review .rv-paper{{}}', masthead: '<header>MH</header>', footer: '<footer>FT</footer>',
          dates: DATES,
        }};
      }}
      return {{
        degraded: false, date: dt, file: `日复盘 ${{dt}}.md`, mtime_ns: 1700000000000000000,
        html: `<blockquote><p>💡 原稿正文 ${{dt}}</p></blockquote>`, charts: {{ swimlane: null, track: null }},
        dates: DATES,
      }};
    }}
    if (u.pathname === '/api/review_ledger.json') {{
      return {{
        ok: true, asof: dt, dates: DATES,
        stats_30d: {{ closed: 4, hit: 3, miss: 1, void: 0, hit_rate_pct: 75.0 }},
        pending_count: 1, pending: [{{ id: 'H1', due: dt, claim: `待验-${{dt}}`, test: 'pct>0' }}], today_verified: [], has_miss: false,
      }};
    }}
    if (u.pathname === '/api/review_six.json') {{
      if (dt === '2026-12-20') throw Object.assign(new Error('missing six'), {{ status: 404, payload: {{ detail: '没有 2026-12-20 的六格产物' }} }});
      return {{
        headline: `六格标题 ${{dt}}`, meta: {{ target_date: dt, generated_at: `${{dt}} 17:00`, sources: {{ sector_temp: {{}} }} }},
        temperature: {{ amv: {{ value: 13000 }} }},
        cells: [{{ key: 'persistent_inflow', no: '01', title: '重点配置 · 持续吸金', chips: [], rows: [], matched: [], basis: 'd1>0' }}],
      }};
    }}
    throw new Error('unexpected ' + p);
  }},
}};

const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');

// 1) 兼容旧 view='penetration' 自动归位复盘正文精排 + 章节目录 .rv-paper-toc
await card.mount(host, {{ api, card: {{ args: {{ view: 'penetration' }} }} }});
const tabs = Array.from(host.querySelectorAll('[data-rvview]')).map((b) => b.textContent.trim());
const initHasToc = !host.querySelector('.rv-paper-toc').hidden;
const initPrevDis = host.querySelector('[data-rvdate-step="prev"]').disabled;
const initNextDis = host.querySelector('[data-rvdate-step="next"]').disabled;
const initHasLatestBtn = !!host.querySelector('[data-rvdate-latest]');

// 2) 右上角 [原稿] 切换查看原始 Markdown 视图，再点切回精排
host.querySelector('[data-rv-raw]').click();
await flush();
const rawActive = host.querySelector('[data-rv-raw]').classList.contains('is-on') && !!host.querySelector('.rv-md');
host.querySelector('[data-rv-raw]').click();
await flush();
const backToPaper = !host.querySelector('[data-rv-raw]').classList.contains('is-on') && !!host.querySelector('.rv-paper');

// 3) 点左步进 ‹ 切到上一交易日 2026-12-23 -> 正文与台账同日联动，且出现 [回最新]
calls.length = 0;
host.querySelector('[data-rvdate-step="prev"]').click();
await flush();
const stepCalls = calls.slice();
const hasLatestOnHist = !!host.querySelector('[data-rvdate-latest]');
const bodyHas1223 = host.querySelector('.rv-card-body').textContent.includes('2026-12-23');

// 4) 切换到「板块六格」 -> 严格带 ?date=2026-12-23，且隐藏 [原稿] 按钮
calls.length = 0;
host.querySelector('[data-rvview="six"]').click();
await flush();
const sixCalls1223 = calls.slice();
const rawHiddenOnSix = host.querySelector('[data-rv-raw]').hidden;
const sixHas1223 = host.querySelector('.rv-card-body').textContent.includes('六格标题 2026-12-23');

// 5) 在六格视图下拉框选 2026-12-20（该日无六格） -> 严禁回退无参 latest 顶替！随后切回正文同样锁死 2026-12-20
calls.length = 0;
const sel = host.querySelector('[data-rvdate-sel]');
sel.value = '2026-12-20';
sel.dispatchEvent(new Event('change', {{ bubbles: true }}));
await flush();
const sixMissCalls = calls.slice();
const sixNoFallback = !sixMissCalls.includes('/api/review_six.json') && host.querySelector('.rv-card-body').textContent.includes('六格产物没生成');

calls.length = 0;
host.querySelector('[data-rvview="paper"]').click();
await flush();
const paper1220Calls = calls.slice();

// 6) 点 [回最新] -> 回到 2026-12-24 且收起 [回最新]
host.querySelector('[data-rvdate-latest]').click();
await flush();
const backLatestOk = !host.querySelector('[data-rvdate-latest]') && host.querySelector('.rv-card-body').textContent.includes('2026-12-24');

// 7) 纸面 502 故障时自动降级回退 doc 并显示黄条提示；且 args.view === 'six' 直接落六格
await card.unmount();
failPaper = true;
await card.mount(host, {{ api }});
const degradedToDoc = !!host.querySelector('.rv-md') && host.querySelector('.rv-note-line').textContent.includes('已自动回退到');
await card.unmount();
calls.length = 0;
await card.mount(host, {{ api, card: {{ args: {{ view: 'six' }} }} }});
const directSix = host.querySelector('[data-rvview="six"]').classList.contains('active')
  && !!host.querySelector('.rv-six')
  && calls.some((c) => c.includes('/api/review_six.json?date=2026-12-24'));
await card.unmount();

console.log(JSON.stringify({{
  tabs, initHasToc, initPrevDis, initNextDis, initHasLatestBtn,
  rawActive, backToPaper, stepCalls, hasLatestOnHist, bodyHas1223,
  sixCalls1223, rawHiddenOnSix, sixHas1223, sixMissCalls, sixNoFallback,
  paper1220Calls, backLatestOk, degradedToDoc, directSix,
}}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["tabs"] == ["复盘正文", "板块六格"]
    assert out["initHasToc"] is True
    assert out["initPrevDis"] is False and out["initNextDis"] is True and out["initHasLatestBtn"] is False
    assert out["rawActive"] is True and out["backToPaper"] is True
    assert any("review.md?paper=1&date=2026-12-23" in c for c in out["stepCalls"])
    assert any("review_ledger.json?date=2026-12-23" in c for c in out["stepCalls"])
    assert out["hasLatestOnHist"] is True and out["bodyHas1223"] is True
    assert any("review_six.json?date=2026-12-23" in c for c in out["sixCalls1223"])
    assert any("review_ledger.json?date=2026-12-23" in c for c in out["sixCalls1223"])
    assert out["rawHiddenOnSix"] is True and out["sixHas1223"] is True
    assert any("review_six.json?date=2026-12-20" in c for c in out["sixMissCalls"])
    assert any("review_ledger.json?date=2026-12-20" in c for c in out["sixMissCalls"])
    assert out["sixNoFallback"] is True
    assert any("review.md?paper=1&date=2026-12-20" in c for c in out["paper1220Calls"])
    assert out["backLatestOk"] is True
    assert out["degradedToDoc"] is True
    assert out["directSix"] is True
