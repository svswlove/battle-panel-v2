# -*- coding: utf-8 -*-
"""T2C-Intraday 回归单测：.it-sec 实心去毛玻璃、动效 Token 清零与降级、@container 分屏自适应。"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from app.core.theme_guard import load_official_tokens, scan_plugin_dir

TESTS_DIR = Path(__file__).resolve().parent
PLUGIN_DIR = TESTS_DIR.parent
FE_DIR = PLUGIN_DIR / "frontend"
PANEL_ROOT = PLUGIN_DIR.parents[2]


def _read_fe(name: str) -> str:
    return (FE_DIR / name).read_text(encoding="utf-8")


def test_it_sec_solid_card_and_no_nested_blur() -> None:
    """修复 .it-sec 非法 blur(var(--pop-blur)) 嵌套模糊与 78% 漏底背景。"""
    css_src = _read_fe("css.js")
    for js_file in sorted(FE_DIR.glob("*.js")):
        txt = js_file.read_text(encoding="utf-8")
        assert "blur(var(--pop-blur" not in txt, f"{js_file.name} 残留非法嵌套 blur(var(--pop-blur))"

    m = re.search(r"\.it-sec\{([^}]+)\}", css_src)
    assert m, "css.js 缺少 .it-sec 主规则"
    body = m.group(1)
    assert "background:var(--card)" in body
    assert "backdrop-filter:var(--card-blur)" in body
    assert "box-shadow:var(--shadow-card),var(--card-hairline)" in body
    assert "78%" not in body


def test_intraday_zero_non_palette_theme_guard_and_line_budget() -> None:
    """T4 硬编码动效旧债清零、evo.js 16 色调色板原样保留、单文件 <= 600 行。"""
    official = load_official_tokens(PANEL_ROOT)
    hits = scan_plugin_dir(PLUGIN_DIR, PANEL_ROOT, official)
    non_hex = [h for h in sorted(hits) if h[1] != "T1_RAW_HEX"]
    assert not non_hex, f"intraday 存在非调色板主题/动效违规: {non_hex}"

    hex_files = {h[0] for h in hits if h[1] == "T1_RAW_HEX"}
    assert hex_files == {"app/plugins/intraday/frontend/evo.js"}
    assert len([h for h in hits if h[1] == "T1_RAW_HEX"]) == 16

    for js_file in sorted(FE_DIR.glob("*.js")):
        line_count = len(js_file.read_text(encoding="utf-8").splitlines())
        assert line_count <= 600, f"{js_file.name} 超出 600 行预算 ({line_count})"


def test_no_layout_width_or_left_transitions_in_evo() -> None:
    """消除 .evo-breadth-up/.evo-breadth-dn 与 .evo-bar-fill 宽度/位移重排过渡。"""
    evo_css = _read_fe("evo.css.js")
    for sel in (r"\.evo-breadth-up,\s*\.it-card\s*\.evo-breadth-dn\s*\{([^}]+)\}", r"\.evo-bar-fill\s*\{([^}]+)\}"):
        m = re.search(sel, evo_css)
        assert m, f"evo.css.js 未匹配选择器: {sel}"
        assert "transition" not in m.group(1), f"重排过渡未移除: {m.group(0)}"


def test_container_queries_brace_balance_and_motion_degradation_runtime() -> None:
    """Node 运行时校验全部 CSS 模块大括号闭合（防 scopeCss 拆坏）、@container 断点与 userfx=off 降级。"""
    script = r"""
import assert from 'node:assert/strict';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const ROOT = process.cwd();
const JSDOM_API = path.resolve(ROOT, '..', '..', 'node_modules', 'jsdom', 'lib', 'api.js');
const jsdomMod = await import(pathToFileURL(JSDOM_API).href);
const JSDOM = jsdomMod.JSDOM || jsdomMod.default.JSDOM;
const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>', { url: 'http://127.0.0.1:8810/' });
globalThis.window = dom.window;
globalThis.document = dom.window.document;

const imp = (rel) => import(pathToFileURL(path.join(ROOT, 'app/plugins/intraday/frontend', rel)).href);
const [cssMod, cardMod, wbMod, heroMod, dpsMod, evoMod, iamvMod, igMod, toMod, rsMod, secMod] = await Promise.all([
  imp('css.js'), imp('card.css.js'), imp('workbench.css.js'), imp('hero.css.js'), imp('dp_strip.css.js'),
  imp('evo.css.js'), imp('index_amv.css.js'), imp('indexgrid.css.js'), imp('turnover.css.js'),
  imp('research.css.js'), imp('sector.js'),
]);

cssMod.injectMainCss(document);
const mainCss = document.getElementById('intraday-card-css')?.textContent || '';
const sheets = {
  'css.js': mainCss,
  'card.css.js': cardMod.CARD_CSS,
  'workbench.css.js': wbMod.WORKBENCH_CSS,
  'hero.css.js': heroMod.HERO_CSS,
  'dp_strip.css.js': dpsMod.DP_STRIP_CSS,
  'evo.css.js': evoMod.EVO_CSS,
  'index_amv.css.js': iamvMod.INDEX_AMV_CSS,
  'indexgrid.css.js': igMod.INDEXGRID_CSS,
  'turnover.css.js': toMod.TURNOVER_CSS,
  'research.css.js': rsMod.RESEARCH_CSS,
};

for (const [name, raw] of Object.entries(sheets)) {
  assert.ok(raw && raw.length > 20, `${name} empty`);
  let depth = 0;
  for (const ch of raw) {
    if (ch === '{') depth += 1;
    else if (ch === '}') depth -= 1;
    assert.ok(depth >= 0, `${name} has unmatched closing brace`);
  }
  assert.equal(depth, 0, `${name} has unbalanced braces (depth=${depth})`);
  assert.equal(raw.includes('.it-card html['), false, `${name} has broken scopeCss html selector`);
}

const allCss = Object.values(sheets).join('\n');
assert.match(wbMod.WORKBENCH_CSS, /\.it-card\s+\.it-wb-stage\s*\{[^}]*container-type\s*:\s*inline-size/);
assert.match(wbMod.WORKBENCH_CSS, /\.it-card\s+\.it-wb-stage:has\(\.dp-modal-backdrop\)\s*\{[^}]*container-type\s*:\s*normal/);
assert.match(mainCss, /\.it-card:not\(:has\(\.it-wb-stage,\.dp-modal-backdrop\)\)\s*\{[^}]*container-type\s*:\s*inline-size/);

for (const splitSel of ['.it-hero', '.dps-grid', '.it-macro-top', '.it-sector-top-split', '.iamv-split', '.evo-split', '.it-sector-split']) {
  const esc = splitSel.replace('.', '\\.');
  const re = new RegExp(`@container\\s*\\(max-width:\\s*(?:1040|920)px\\)\\s*\\{[^@]*\\.it-card\\s+${esc}\\b`);
  assert.match(allCss, re, `missing @container (max-width: 1040px/920px) rule for ${splitSel}`);
}

assert.match(allCss, /html\[data-userfx="off"\]/);
assert.match(allCss, /prefers-reduced-motion:\s*reduce/);

// 验证 sector.applyHl 在 userfx="off" 下不会写入 stFlow 内联无限动画
const cardEl = document.createElement('div');
cardEl.className = 'it-card';
const bodyEl = document.createElement('div');
bodyEl.className = 'st-body';
cardEl.appendChild(bodyEl);
document.body.appendChild(cardEl);
const st = secMod.createState(cardEl, bodyEl, {});
st.track = {
  date: '2026-12-25',
  weights: { '881101.TI': 3.2, '881102.TI': 2.1 },
  snapshots: [
    { ts: '2026-12-25 09:35:00', all: 0.2, boards: { '881101.TI': { name: '半导体', amv_pct: 1.5, chg_e: 1.1 }, '881102.TI': { name: '煤炭', amv_pct: -0.8, chg_e: -0.5 } } },
    { ts: '2026-12-25 10:05:00', all: 0.4, boards: { '881101.TI': { name: '半导体', amv_pct: 2.4, chg_e: 1.9 }, '881102.TI': { name: '煤炭', amv_pct: -1.1, chg_e: -0.7 } } },
  ],
};
st.pins = ['881101.TI'];
secMod.paint(st);
document.documentElement.setAttribute('data-userfx', 'off');
secMod.applyHl(st);
const tf = bodyEl.querySelector('.st-tf[data-code="881101.TI"]');
assert.ok(tf, 'trail flow path should render');
assert.equal(tf.style.animation, 'none', 'userfx=off must suppress inline stFlow animation');

console.log(JSON.stringify({ ok: true, sheetCount: Object.keys(sheets).length }));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        cwd=str(PANEL_ROOT),
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["ok"] is True
