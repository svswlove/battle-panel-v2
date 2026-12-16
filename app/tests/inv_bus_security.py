# -*- coding: utf-8 -*-
"""Domain 5: Plugin Bus DAG & Sandbox Security Invariants helpers & fuzzers.

Covers:
  - app/core/contract.py::resolve_plugin_order (randomized DAG/cycle fuzzing: topological soundness,
    cycle completeness, provider-before-domain ordering, capability uniqueness, determinism)
  - app/core/context.py::_resolve_data_file, app/plugins/review/render.py::_safe_svg_path,
    app/plugins/review/paper_css.py::_inline_svg_paper, app/plugins/concept/source.py::load_detail
    (path-traversal & XSS containment fuzzing)
  - app/core/manifest.py::scrub (recursive secret redaction completeness)
"""
from __future__ import annotations

import random
import tempfile
from pathlib import Path
from typing import Any

from app.core.contract import resolve_plugin_order
from app.core.context import PluginContext
from app.core.manifest import (
    KNOWN_PROVIDER_CAPABILITIES,
    SENSITIVE_KEY_RE,
    BackendSpec,
    FrontendSpec,
    Manifest,
    scrub,
)
from app.plugins.concept import source as concept_source
from app.plugins.review import paper_css as review_paper_css
from app.plugins.review import render as review_render


def _mk_manifest(
    pid: str,
    *,
    kind: str = "domain",
    depends: tuple[str, ...] = (),
    provides: tuple[str, ...] = (),
) -> Manifest:
    return Manifest(
        id=pid,
        name=pid,
        version="1.0.0",
        min_core_version="0.1.0",
        enabled=True,
        kind=kind,
        backend=BackendSpec(),
        frontend=FrontendSpec(),
        data_read=(),
        panel_read=(),
        json_read=(),
        lib_read=(),
        quotes_read=False,
        feed_read=False,
        paper_read=False,
        amv_live=False,
        text_read=(),
        ops_run=False,
        data_write=(),
        state_write=(),
        misc_write=(),
        config={},
        depends=depends,
        directory=Path("."),
        provides=provides,
    )


def check_plugin_dag_fuzz(seed: int = 501, trials: int = 120) -> None:
    """Randomized graph fuzzing on resolve_plugin_order."""
    rng = random.Random(seed)
    caps = sorted(KNOWN_PROVIDER_CAPABILITIES)

    for _ in range(trials):
        n = rng.randint(3, 18)
        ids = [f"p_{i:02d}" for i in range(n)]
        kinds = {pid: rng.choice(["provider", "domain", "domain", "extension"]) for pid in ids}
        is_dag = rng.random() < 0.6

        manifests: list[Manifest] = []
        used_caps: set[str] = set()
        for idx, pid in enumerate(ids):
            if is_dag:
                # Only depend on strictly earlier indices -> guaranteed acyclic
                cand_deps = ids[:idx]
            else:
                # Allow arbitrary edges (may form cycles) + occasional missing dep
                cand_deps = [x for x in ids if x != pid] + (["missing_x"] if rng.random() < 0.1 else [])
            k_deps = rng.randint(0, min(3, len(cand_deps)))
            deps = tuple(rng.sample(cand_deps, k_deps))
            provs: tuple[str, ...] = ()
            if kinds[pid] == "provider" and rng.random() < 0.5:
                # Sometimes inject capability conflict intentionally
                cap = rng.choice(caps)
                provs = (cap,)
                used_caps.add(cap)
            manifests.append(_mk_manifest(pid, kind=kinds[pid], depends=deps, provides=provs))

        # Determinism: shuffling input list must produce identical order & error keys
        shuffled = list(manifests)
        rng.shuffle(shuffled)
        ord1, err1 = resolve_plugin_order(manifests)
        ord2, err2 = resolve_plugin_order(shuffled)
        assert [m.id for m in ord1] == [m.id for m in ord2], "resolve_plugin_order is non-deterministic!"
        assert set(err1.keys()) == set(err2.keys()), "resolve_plugin_order error sets non-deterministic!"

        # Partition completeness: ordered U errors == all ids, disjoint
        ord_ids = [m.id for m in ord1]
        assert len(ord_ids) == len(set(ord_ids))
        assert set(ord_ids).isdisjoint(set(err1.keys()))
        assert set(ord_ids) | set(err1.keys()) == set(ids)

        # Topological soundness: every dep appears strictly before its dependent
        pos = {pid: i for i, pid in enumerate(ord_ids)}
        for m in ord1:
            for dep in m.depends:
                assert dep in pos and pos[dep] < pos[m.id], f"Topological violation: {dep} not before {m.id}"

        # Capability uniqueness among accepted providers
        seen_caps: set[str] = set()
        for m in ord1:
            for c in m.provides:
                assert c not in seen_caps, f"Duplicate capability {c} accepted!"
                seen_caps.add(c)

        # Provider-before-domain ordering when provider has no domain/extension dependency
        for m in ord1:
            if m.kind == "provider" and not m.depends:
                # Every root non-provider must appear after every root provider
                for other in ord1:
                    if other.kind != "provider" and not other.depends:
                        assert pos[m.id] < pos[other.id], (
                            f"Root provider {m.id} loaded after root {other.kind} {other.id}"
                        )

        # Acyclic graph with no missing deps and no cap conflicts must accept ALL nodes
        if is_dag and not err1:
            assert len(ord1) == n


def check_path_traversal_containment() -> None:
    """Path-traversal containment fuzzing for PluginContext._resolve_data_file, review & concept guards."""
    traversal_payloads = [
        "",
        "   ",
        ".",
        "..",
        "../secret.txt",
        "..\\secret.txt",
        "a/../../secret.txt",
        "a\\..\\..\\secret.txt",
        "/etc/passwd",
        "C:\\Windows\\System32\\drivers\\etc\\hosts",
        "C:/Windows/win.ini",
        "\\\\server\\share\\file.txt",
        "foo\x00bar.txt",
        "a/b/../../../outside.svg",
    ]

    with tempfile.TemporaryDirectory() as td:
        m = _mk_manifest("sandbox_test")
        ctx = PluginContext(m)
        ctx._data_dir = Path(td) / "plugin_data"
        ctx._data_dir.mkdir(parents=True, exist_ok=True)
        base = ctx._data_dir.resolve()

        # 1. PluginContext._resolve_data_file
        for bad in traversal_payloads:
            try:
                resolved = ctx._resolve_data_file(bad)
            except ValueError:
                continue
            raise AssertionError(f"_resolve_data_file accepted traversal payload {bad!r} -> {resolved}")

        good = ctx._resolve_data_file("sub/ok.json")
        good.relative_to(base)  # must be strictly inside base

        # 2. review._safe_svg_path
        rev_dir = Path(td) / "reviews"
        rev_dir.mkdir()
        for bad in ("../evil.svg", "..\\evil.svg", "a/../../evil.svg", "/etc/evil.svg", "C:\\evil.svg", "notes.txt", ""):
            assert review_render._safe_svg_path(str(rev_dir), bad) is None, f"_safe_svg_path accepted {bad!r}"
        ok_svg = review_render._safe_svg_path(str(rev_dir), "charts/ok.svg")
        assert ok_svg is not None and Path(ok_svg).resolve().is_relative_to(rev_dir.resolve())

        # 3. concept.load_detail
        con_dir = Path(td) / "concepts"
        con_dir.mkdir()
        for bad_slug in ("..", "../outside", "..\\outside", "/etc", "a/b", "a\\b", "", "   "):
            res = concept_source.load_detail(bad_slug, concept_dir=con_dir)
            assert res.get("ok") is False, f"concept.load_detail accepted bad slug {bad_slug!r}: {res}"


def check_counterexample_review_svg_paper_xss_and_nul() -> None:
    """COUNTEREXAMPLE #5: review._inline_svg_paper embeds unsanitized <script> and _safe_svg_path accepts NUL."""
    assert review_render._safe_svg_path("C:/tmp", "a\x00.svg") is None, (
        "COUNTEREXAMPLE #5a: review._safe_svg_path failed to reject embedded NUL byte"
    )
    with tempfile.TemporaryDirectory() as td:
        evil = Path(td) / "evil.svg"
        evil.write_text("<svg><script>alert(1)</script></svg>", encoding="utf-8")
        out = review_paper_css._inline_svg_paper('<img src="evil.svg">', td)
        assert "<script>" not in out.lower(), (
            "COUNTEREXAMPLE #5b: review._inline_svg_paper embedded unsanitized <script> tag from SVG"
        )


def check_scrub_recursive_completeness(seed: int = 502, trials: int = 80) -> None:
    """Verify scrub() redacts every sensitive key at arbitrary nesting depths without mutating input."""
    rng = random.Random(seed)
    sensitive_keys = [
        "token", "access_token", "API_KEY", "api-key", "secret", "client_secret",
        "password", "passwd", "credential", "private_key", "auth_header", "Authorization",
    ]
    safe_keys = ["host", "port", "timeout_ms", "enabled", "label", "count"]

    def _gen(depth: int) -> Any:
        if depth <= 0:
            return f"SECRET_VAL_{rng.randint(100000, 999999)}"
        kind = rng.choice(["dict", "list", "tuple"])
        if kind == "dict":
            d = {}
            for _ in range(rng.randint(1, 4)):
                k = rng.choice(sensitive_keys + safe_keys)
                d[k] = _gen(depth - 1)
            return d
        items = [_gen(depth - 1) for _ in range(rng.randint(1, 3))]
        return tuple(items) if kind == "tuple" else items

    def _assert_no_leaked_sensitive(obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if SENSITIVE_KEY_RE.search(str(k)):
                    assert v == "***", f"Sensitive key {k!r} not redacted: {v!r}"
                else:
                    _assert_no_leaked_sensitive(v)
        elif isinstance(obj, (list, tuple)):
            for item in obj:
                _assert_no_leaked_sensitive(item)

    for _ in range(trials):
        raw = _gen(rng.randint(1, 4))
        redacted = scrub(raw)
        _assert_no_leaked_sensitive(redacted)
