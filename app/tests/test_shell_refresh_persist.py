# -*- coding: utf-8 -*-
"""面板 F5 刷新停留当前页（URL #card= + sessionStorage 持久化）静态契约与 Node 实跑测试。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "app" / "web"
SHELL_JS = WEB / "shell.js"
SHELL_NAV_JS = WEB / "shell_nav.js"
NODE_BIN = shutil.which("node")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _run_node_esm(code: str) -> dict:
    assert NODE_BIN, "需要 node 来实跑 shell_nav.js 导出函数"
    nav_uri = SHELL_NAV_JS.as_uri()
    script = f"import * as nav from {json.dumps(nav_uri)};\n{code}\n"
    proc = subprocess.run(
        [NODE_BIN, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(proc.stdout)


def test_shell_js_line_budget_and_wiring() -> None:
    """shell.js 必须 <= 600 行，正确接入持久化函数，且 selectCard 不写 ?card=。"""
    src = _read(SHELL_JS)
    lines = src.splitlines()
    assert len(lines) <= 600, f"shell.js 行数超 600: {len(lines)}"

    for sym in (
        "readPersistedCard",
        "persistActiveCard",
        "resolveInitialCardKey",
        "singleCard: false",
        "state.singleCard = !!wantCard",
    ):
        assert sym in src, f"shell.js 缺少接线: {sym}"

    # selectCard 内部不得写 ?card=（?card= 为单卡嵌入模式，会隐藏侧栏）
    m_sel = re.search(r"async function selectCard\(key,\s*args\)\s*\{[\s\S]*?\n\}", src)
    assert m_sel, "shell.js 找不到 selectCard"
    sel_body = m_sel.group(0)
    assert "persistActiveCard(" in sel_body, "selectCard 必须调用 persistActiveCard"
    assert "!state.singleCard" in sel_body, "单卡模式不得覆盖持久化"
    assert "?card=" not in sel_body, "selectCard 严禁往 URL 写 ?card="


def test_shell_nav_exports_and_hashchange_wiring() -> None:
    """shell_nav.js 必须导出 4 个纯函数与 CARD_SS_KEY，并在 bindNavKeys 注册 hashchange。"""
    src = _read(SHELL_NAV_JS)
    for marker in (
        "export const CARD_SS_KEY = 'v2.shell.activeCard'",
        "export function readHashCard(",
        "export function readPersistedCard(",
        "export function persistActiveCard(",
        "export function resolveInitialCardKey(",
        "addEventListener('hashchange'",
    ):
        assert marker in src, f"shell_nav.js 缺少: {marker}"
    assert "?card=" not in src, "shell_nav.js 严禁拼写 ?card="

    if NODE_BIN:
        for path in (SHELL_NAV_JS, SHELL_JS):
            res = subprocess.run([NODE_BIN, "--check", str(path)], capture_output=True, text=True)
            assert res.returncode == 0, f"{path.name} 语法检查失败:\n{res.stderr}"


@pytest.mark.skipif(not NODE_BIN, reason="node unavailable")
def test_node_hash_and_session_storage_recovery() -> None:
    """实跑：#card= 恢复优先、无 hash 时回落 sessionStorage、非法编码安全容错。"""
    out = _run_node_esm(
        """
        const store = new Map();
        const ss = {
          getItem: (k) => (store.has(k) ? store.get(k) : null),
          setItem: (k, v) => store.set(k, String(v)),
        };
        ss.setItem(nav.CARD_SS_KEY, 'review::review.main');

        const fromHash = nav.readPersistedCard({ hash: '#card=sector%3A%3Asector.board' }, ss);
        const fromSs = nav.readPersistedCard({ hash: '' }, ss);
        const fromBadHashFallbackSs = nav.readPersistedCard({ hash: '#card=%E0%A4%A' }, ss);
        const badHashOnly = nav.readHashCard('#card=%E0%A4%A');
        const emptyHash = nav.readHashCard('#other=1');
        const throwingSs = nav.readPersistedCard({ hash: '' }, {
          getItem: () => { throw new Error('denied'); },
        });

        process.stdout.write(JSON.stringify({
          keyConst: nav.CARD_SS_KEY,
          fromHash,
          fromSs,
          fromBadHashFallbackSs,
          badHashOnly,
          emptyHash,
          throwingSs,
        }));
        """
    )
    assert out["keyConst"] == "v2.shell.activeCard"
    assert out["fromHash"] == "sector::sector.board"
    assert out["fromSs"] == "review::review.main"
    assert out["fromBadHashFallbackSs"] == "review::review.main"
    assert out["badHashOnly"] == ""
    assert out["emptyHash"] == ""
    assert out["throwingSs"] == ""


@pytest.mark.skipif(not NODE_BIN, reason="node unavailable")
def test_node_persist_roundtrip_and_query_preservation() -> None:
    """实跑：含 :: 与 . 的 key 编解码无损，且保留 pathname/search、绝不写 ?card=。"""
    out = _run_node_esm(
        """
        const keys = [
          'sector::sector.board',
          'thermometer::thermometer.main',
          'watchlist::watchlist.main',
          'daxiao::daxiao.main',
        ];
        const results = [];
        for (const k of keys) {
          const store = new Map();
          const replaced = [];
          const loc = { pathname: '/', search: '?theme=dark' };
          nav.persistActiveCard(k, {
            historyObj: { replaceState: (_s, _t, url) => replaced.push(url) },
            locationObj: loc,
            storageObj: { setItem: (sk, sv) => store.set(sk, sv) },
          });
          const url = replaced[0] || '';
          const hash = url.includes('#') ? url.slice(url.indexOf('#')) : '';
          results.push({
            key: k,
            url,
            stored: store.get(nav.CARD_SS_KEY),
            decoded: nav.readHashCard(hash),
          });
        }
        process.stdout.write(JSON.stringify({ results }));
        """
    )
    for row in out["results"]:
        assert row["stored"] == row["key"]
        assert row["decoded"] == row["key"]
        assert row["url"].startswith("/?theme=dark#card=")
        assert "?card=" not in row["url"]
        assert "&card=" not in row["url"]


@pytest.mark.skipif(not NODE_BIN, reason="node unavailable")
def test_node_resolve_initial_card_key_precedence_and_fallback() -> None:
    """实跑：?card= 单卡优先 > 有效 persistedKey（支持 key 与 id）> 失效 key 回落首页。"""
    out = _run_node_esm(
        """
        const allCards = [
          { key: 'dashboard::dashboard.main', id: 'dashboard.main', pluginId: 'dashboard', slot: 'main' },
          { key: 'sector::sector.board', id: 'sector.board', pluginId: 'sector', slot: 'main' },
          { key: 'ops::ops.main', id: 'ops.main', pluginId: 'ops', slot: 'main' },
        ];
        const singleCards = [allCards[2]];

        const resSingle = nav.resolveInitialCardKey({
          wantCard: 'ops.main',
          cards: singleCards,
          allCards,
          persistedKey: 'sector::sector.board',
        });
        const resPersistedByKey = nav.resolveInitialCardKey({
          wantCard: '',
          cards: allCards,
          allCards,
          persistedKey: 'sector::sector.board',
        });
        const resPersistedById = nav.resolveInitialCardKey({
          wantCard: '',
          cards: allCards,
          allCards,
          persistedKey: 'ops.main',
        });
        const resStaleFallback = nav.resolveInitialCardKey({
          wantCard: '',
          cards: allCards,
          allCards,
          persistedKey: 'removed::removed.main',
        });
        const resEmptyFallback = nav.resolveInitialCardKey({
          wantCard: '',
          cards: allCards,
          allCards,
          persistedKey: '',
        });

        const mergedCards = [
          { key: 'intraday::intraday.main', id: 'intraday.main', pluginId: 'intraday', slot: 'main' },
          { key: 'event::event.main', id: 'event.main', pluginId: 'event', slot: 'main' },
          { key: 'dashboard::dashboard.main', id: 'dashboard.main', pluginId: 'dashboard', slot: 'main' },
          { key: 'sim::sim.main', id: 'sim.main', pluginId: 'sim', slot: 'main' },
        ];
        const store = new Map([[nav.CARD_SS_KEY, 'sim::sim.main']]);
        const ss = { getItem: (k) => (store.has(k) ? store.get(k) : null) };
        const resMergedFromHash = nav.resolveInitialCardKey({
          wantCard: '',
          cards: mergedCards,
          allCards: mergedCards,
          persistedKey: nav.readPersistedCard({ hash: '#card=event%3A%3Aevent.main' }, ss),
        });
        const resMergedFromSs = nav.resolveInitialCardKey({
          wantCard: '',
          cards: mergedCards,
          allCards: mergedCards,
          persistedKey: nav.readPersistedCard({ hash: '' }, ss),
        });

        process.stdout.write(JSON.stringify({
          resSingle,
          resPersistedByKey,
          resPersistedById,
          resStaleFallback,
          resEmptyFallback,
          resMergedFromHash,
          resMergedFromSs,
        }));
        """
    )
    assert out["resSingle"] == "ops::ops.main"
    assert out["resPersistedByKey"] == "sector::sector.board"
    assert out["resPersistedById"] == "ops::ops.main"
    assert out["resStaleFallback"] == "sector::sector.board"
    assert out["resEmptyFallback"] == "sector::sector.board"
    assert out["resMergedFromHash"] == "event::event.main"
    assert out["resMergedFromSs"] == "sim::sim.main"
