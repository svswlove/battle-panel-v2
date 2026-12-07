"""复盘与概念渲染层安全加固回归测试（SVG 路径穿越 & XSS）。"""

from __future__ import annotations

from app.plugins.concept import render as concept_render
from app.plugins.review import paper as review_paper
from app.plugins.review import render as review_render


def test_review_inline_svg_blocks_path_traversal(tmp_path) -> None:
    sub = tmp_path / "md"
    charts = sub / "charts"
    charts.mkdir(parents=True)
    secret = tmp_path / "secret.svg"
    secret.write_text('<svg><text>SECRET</text></svg>', encoding="utf-8")
    legit = charts / "ok.svg"
    legit.write_text('<svg><text>OK</text><script>alert(1)</script></svg>', encoding="utf-8")

    html = (
        '<img src="../secret.svg">'
        f'<img src="{secret.as_posix()}">'
        '<img src="charts/ok.svg">'
    )
    out, count = review_render._inline_svg(html, str(sub))
    assert count == 1
    assert "SECRET" not in out
    assert "<text>OK</text>" in out
    assert "<script" not in out.lower()

    out_p = review_paper._inline_svg_paper('<img src="../secret.svg"><img src="charts/ok.svg">', str(sub))
    assert "SECRET" not in out_p
    assert "<text>OK</text>" in out_p


def test_sanitize_html_and_concept_escape() -> None:
    dirty = '<p onclick="alert(1)">hi</p><SCRIPT>bad()</SCRIPT ><a href="javascript:evil()">x</a>'
    cleaned = review_render._sanitize_html(dirty)
    assert "onclick" not in cleaned.lower()
    assert "<script" not in cleaned.lower()
    assert "javascript:" not in cleaned.lower()

    c_html = concept_render.md_to_html(
        '测试<script>evil()</SCRIPT><a href="javascript:alert(1)">x</a>'
    )
    assert "<script" not in c_html.lower()
    assert "javascript:" not in c_html.lower()
