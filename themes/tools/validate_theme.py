#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""作战面板 v2 · 开源主题包一键体检工具（纯 Python stdlib，零 import app.*）。

职责：
  1. 校验主题包目录结构、slug、体积/文件数上限、安全后缀与防符号链接逃逸；
  2. 校验 theme.json v2 Schema（含 v1 兼容归一化与拼写纠错建议）；
  3. 校验可选 tokens.css 选择器锁死（仅 [data-theme="<id>"] + --* 变量，禁外链/!important）；
  4. 按 themes/schema/derive_rules.json 做确定性 sRGB 混色派生，实算 WCAG >= 4.5:1 对比度与 A 股红涨绿跌；
  5. 扫描 SVG 资产防 XSS/外链；
  6. 扫描 L2 fx.js / kline.js（零裸色、危险 API 黑名单、导出函数与 destroy、<= 400 行、可选 node --check）。

用法：
  python themes/tools/validate_theme.py --all --strict
  python themes/tools/validate_theme.py --pack themes/packs/my-theme
  python themes/tools/validate_theme.py --zip my-theme-1.0.0.paneltheme.zip
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

THEMES_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = THEMES_ROOT / "schema"
DERIVE_RULES_PATH = SCHEMA_DIR / "derive_rules.json"
TOKENS_CATALOG_PATH = SCHEMA_DIR / "tokens.catalog.json"
SCHEMA_PATH = SCHEMA_DIR / "theme.v2.schema.json"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
HEX6_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
HEX_ANY_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
RGBA_RE = re.compile(r"\b(?:rgb|hsl)a?\([^)]*\)", re.I)
BUILTIN_IDS = frozenset({"dark", "light", "eyecare"})

MAX_PACK_BYTES = 2 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED = 20 * 1024 * 1024
MAX_ZIP_RATIO = 20.0
MAX_FILE_COUNT = 32
MAX_JS_LINES = 400

ALLOWED_ROOT_FILES = frozenset({
    "theme.json", "tokens.css", "fx.js", "kline.js",
    "preview.svg", "preview.png", "preview.webp", "preview.jpg", "README.md",
})
ALLOWED_ASSET_EXTS = frozenset({".css", ".js", ".mjs", ".svg", ".png", ".webp", ".jpg", ".woff2", ".json"})

DANGEROUS_JS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("fetch/network", re.compile(r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon)\b")),
    ("dynamic-eval", re.compile(r"\b(?:eval|Function)\s*\(")),
    ("storage/cookie", re.compile(r"\b(?:document\.cookie|localStorage|sessionStorage)\b")),
    ("dom-inject", re.compile(r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|document\.write)\b")),
    ("script-elem", re.compile(r"createElement\s*\(\s*['\"](?:script|iframe|link|object|embed)['\"]", re.I)),
    ("nav-escape", re.compile(r"\b(?:window\.open|location\.(?:href|assign|replace))\b")),
    ("ext-import", re.compile(r"import\s*\(\s*['\"]https?://", re.I)),
)

SVG_DANGER_RE = re.compile(
    r"<\s*(?:script|foreignObject)\b|\bon[a-z]+\s*=|javascript:|https?://",
    re.I,
)

CSS_FORBIDDEN_RE = re.compile(
    r"@import\b|url\(\s*['\"]?\s*(?:https?:|//|javascript:)|expression\s*\(|!important\b",
    re.I,
)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _parse_hex(val: str) -> tuple[int, int, int] | None:
    s = str(val or "").strip()
    if not s.startswith("#"):
        return None
    h = s[1:]
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        return None
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _fmt_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _fmt_rgba(rgb: tuple[int, int, int], alpha: float) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    a = f"{max(0.0, min(1.0, alpha)):.3f}".rstrip("0").rstrip(".")
    return f"rgba({r},{g},{b},{a})"


def _mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def _rel_lum(rgb: tuple[int, int, int]) -> float:
    def _c(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _c(rgb[0]) + 0.7152 * _c(rgb[1]) + 0.0722 * _c(rgb[2])


def contrast_ratio(c1: str, c2: str) -> float:
    rgb1 = _parse_hex(c1)
    rgb2 = _parse_hex(c2)
    if not rgb1 or not rgb2:
        return 0.0
    l1 = _rel_lum(rgb1)
    l2 = _rel_lum(rgb2)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def _pick_on_color(bg_hex: str) -> str:
    return "#0b111c" if contrast_ratio(bg_hex, "#0b111c") >= contrast_ratio(bg_hex, "#ffffff") else "#ffffff"


def derive_tokens_from_colors(base: str, colors: dict[str, str] | None) -> dict[str, str]:
    """按 derive_rules.json 确定性派生语义 token（与 app/web/themes/derive.js 100% 同公式）。"""
    rules = _load_json(DERIVE_RULES_PATH)
    b = "light" if str(base or "").strip().lower() == "light" else "dark"
    defs = dict(rules["baseDefaults"][b])
    w = rules["mixWeights"][b]
    src = colors if isinstance(colors, dict) else {}
    core = {k: str(src.get(k) or defs[k]).strip().lower() for k in defs}

    bg = _parse_hex(core["bg"]) or _parse_hex(defs["bg"])
    card = _parse_hex(core["card"]) or _parse_hex(defs["card"])
    fg = _parse_hex(core["fg"]) or _parse_hex(defs["fg"])
    acc = _parse_hex(core["accent"]) or _parse_hex(defs["accent"])
    up = _parse_hex(core["up"]) or _parse_hex(defs["up"])
    dn = _parse_hex(core["down"]) or _parse_hex(defs["down"])
    warn = _parse_hex(core["warn"]) or _parse_hex(defs["warn"])
    danger = _parse_hex(core["danger"]) or _parse_hex(defs["danger"])
    assert bg and card and fg and acc and up and dn and warn and danger

    white = (255, 255, 255)
    black = (15, 23, 42)

    if b == "dark":
        card2 = _mix_rgb(card, fg, w["card2ToFg"])
        card3 = _mix_rgb(card, fg, w["card3ToFg"])
        fg_strong = _mix_rgb(fg, white, w["fgStrongToWhite"])
        line_base = white
        acc_ink = _mix_rgb(acc, white, w["accentInkToWhite"])
        up_ink = _mix_rgb(up, white, w["upInkToWhite"])
        dn_ink = _mix_rgb(dn, white, w["downInkToWhite"])
    else:
        card2 = _mix_rgb(card, bg, w["card2ToBg"])
        card3 = _mix_rgb(card2, fg, w["card3ToFg"])
        fg_strong = _mix_rgb(fg, black, w["fgStrongToBlack"])
        line_base = black
        acc_ink = _mix_rgb(acc, black, w["accentInkToBlack"])
        up_ink = _mix_rgb(up, black, w["upInkToBlack"])
        dn_ink = _mix_rgb(dn, black, w["downInkToBlack"])

    dim = _mix_rgb(fg, card, w["dimToCard"])
    c_bg = _fmt_hex(bg)
    c_card = _fmt_hex(card)
    c_acc = _fmt_hex(acc)
    c_up = _fmt_hex(up)
    c_dn = _fmt_hex(dn)
    c_warn = _fmt_hex(warn)
    c_danger = _fmt_hex(danger)

    return {
        "--bg": c_bg,
        "--card": c_card,
        "--card2": _fmt_hex(card2),
        "--card3": _fmt_hex(card3),
        "--line": _fmt_rgba(line_base, w["lineAlpha"]),
        "--line-soft": _fmt_rgba(line_base, w["lineSoftAlpha"]),
        "--fg": _fmt_hex(fg),
        "--fg-strong": _fmt_hex(fg_strong),
        "--dim": _fmt_hex(dim),
        "--accent": c_acc,
        "--accent-solid": c_acc,
        "--accent-on": _pick_on_color(c_acc),
        "--accent-bg": _fmt_rgba(acc, w["accentBgAlpha"]),
        "--accent-ink": _fmt_hex(acc_ink),
        "--up": c_up,
        "--up-solid": c_up,
        "--up-on": _pick_on_color(c_up),
        "--up-bg": _fmt_rgba(up, w["upBgAlpha"]),
        "--up-ink": _fmt_hex(up_ink),
        "--down": c_dn,
        "--down-solid": c_dn,
        "--down-on": _pick_on_color(c_dn),
        "--down-bg": _fmt_rgba(dn, w["downBgAlpha"]),
        "--down-ink": _fmt_hex(dn_ink),
        "--warn": c_warn,
        "--warn-solid": c_warn,
        "--warn-on": _pick_on_color(c_warn),
        "--warn-bg": _fmt_rgba(warn, w["accentBgAlpha"]),
        "--warn-ink": c_warn,
        "--danger": c_danger,
        "--danger-solid": c_danger,
        "--danger-on": _pick_on_color(c_danger),
        "--danger-bg": _fmt_rgba(danger, w["upBgAlpha"]),
        "--danger-ink": c_danger,
        "--page-glow": (
            f"radial-gradient(ellipse 76% 42% at 50% -6%,{_fmt_rgba(acc, w['pageGlowAlpha'])},transparent 72%)"
        ),
        "--row-hover": (
            f"linear-gradient(90deg,{_fmt_rgba(acc, w['rowHoverAlpha'])},"
            f"{_fmt_rgba(acc, w['rowHoverMidAlpha'])} 48%,transparent)"
        ),
        "--row-active": _fmt_rgba(acc, w["rowActiveAlpha"]),
        "--table-head-bg": _fmt_hex(card2),
        "--surface-glass": _fmt_rgba(card, w["surfaceGlassAlpha"]),
        "--border-active": _fmt_rgba(acc, w["borderActiveAlpha"]),
        "--sb-thumb": _fmt_rgba(dim, w["sbThumbAlpha"]),
        "--sb-thumb-hover": _fmt_rgba(acc, w["sbThumbHoverAlpha"]),
        "--focus-ring": f"0 0 0 3px {_fmt_rgba(acc, w['focusRingAlpha'])}",
        "--card-blur": "none",
    }


def normalize_manifest(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """v1 -> v2 单源归一化，返回 (归一化 dict, 迁移警告列表)。"""
    out = dict(raw)
    warnings: list[str] = []
    if "schemaVersion" not in out:
        out["schemaVersion"] = 1
    if "shortName" in out:
        if not out.get("name") and out.get("shortName"):
            out["name"] = out["shortName"]
        out.pop("shortName", None)
        warnings.append('[V1_COMPAT] shortName 已在 v2 合并至 name 字段并自动兼容移除')
    if "fx" in out and "scripts" not in out:
        if out.get("fx"):
            out["scripts"] = {"fx": out["fx"]}
        out.pop("fx", None)
    if "klinePreset" in out and "kline" not in out:
        kp = out.pop("klinePreset") or {}
        if isinstance(kp, dict):
            bg_val = kp.get("canvasBg")
            if bg_val == "dot":
                bg_val = "dots"
                warnings.append('[V1_COMPAT] klinePreset.canvasBg="dot" 已自动归一化为 kline.canvas.bg="dots"（Did you mean "dots"?）')
            out["kline"] = {"canvas": {"bg": bg_val}} if bg_val else {}
    return out, warnings


def _known_tokens() -> set[str]:
    cat = _load_json(TOKENS_CATALOG_PATH)
    toks: set[str] = set()
    for sec in ("tier1_core", "tier2_semantic", "tier3_craft_fx"):
        toks.update((cat.get(sec) or {}).keys())
    return toks


def _validate_enums(manifest: dict[str, Any], schema: dict[str, Any], errors: list[str], warnings: list[str]) -> None:
    props = schema.get("properties") or {}

    def _walk(obj: Any, sch: dict[str, Any], path: str) -> None:
        if not isinstance(obj, dict) or not isinstance(sch, dict):
            return
        sprops = sch.get("properties") or {}
        for k, v in obj.items():
            if k == "$schema":
                continue
            kp = f"{path}.{k}" if path else k
            if k not in sprops:
                if sch.get("additionalProperties") is False:
                    errors.append(f"[SCHEMA_KEY] {kp} -> 未知字段（请核对 theme.v2.schema.json）")
                continue
            sub = sprops[k]
            if "enum" in sub and v not in sub["enum"]:
                hint = ""
                if v == "dot" and "dots" in sub["enum"]:
                    hint = ' Did you mean "dots"?'
                errors.append(
                    f"[SCHEMA_ENUM] {kp}={v!r} -> 不在允许列表 {sub['enum']} 内{hint}"
                )
            elif sub.get("type") == "object" and isinstance(v, dict):
                _walk(v, sub, kp)
            elif sub.get("type") == "array" and isinstance(v, list):
                item_sch = sub.get("items") or {}
                if "enum" in item_sch:
                    for it in v:
                        if it not in item_sch["enum"]:
                            errors.append(f"[SCHEMA_ENUM] {kp} 包含未知项 {it!r}（允许 {item_sch['enum']}）")

    _walk(manifest, {"properties": props, "additionalProperties": False}, "")


def _parse_tokens_css(css_text: str, pack_id: str, known: set[str], errors: list[str], warnings: list[str]) -> dict[str, str]:
    stripped = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    if CSS_FORBIDDEN_RE.search(stripped):
        errors.append("[CSS_SAFETY] tokens.css 含有禁止写法（@import / http(s)外链 / expression / !important）")

    found_tokens: dict[str, str] = {}
    blocks = re.findall(r"([^{}]+)\{([^{}]*)\}", stripped)
    if not blocks and stripped.strip():
        errors.append("[CSS_SYNTAX] tokens.css 未解析到有效规则块")
        return found_tokens

    allowed_sel = re.compile(
        rf'^\[data-theme="{re.escape(pack_id)}"\](?:\[data-(?:userfx|fs)="[a-z0-9_-]+"\])*$'
    )
    for raw_sel, body in blocks:
        sels = [s.strip() for s in raw_sel.split(",") if s.strip()]
        for sel in sels:
            if not allowed_sel.match(sel):
                errors.append(
                    f'[CSS_SCOPE] tokens.css 选择器 "{sel}" 越权 -> 只允许 [data-theme="{pack_id}"]'
                )
        for decl in body.split(";"):
            d = decl.strip()
            if not d:
                continue
            if ":" not in d:
                errors.append(f"[CSS_DECL] tokens.css 非法声明: {d[:40]}")
                continue
            prop, val = [p.strip() for p in d.split(":", 1)]
            if not prop.startswith("--"):
                errors.append(f"[CSS_PROP] tokens.css 禁止直接写普通属性 {prop} -> 仅允许声明 --* 语义变量")
                continue
            found_tokens[prop] = val
            if prop not in known:
                warnings.append(f"[CSS_TOKEN] tokens.css 包含未登记变量 {prop}（请确认拼写或查阅 tokens.catalog.json）")
    return found_tokens


def _validate_js_file(js_path: Path, expected_export: str, errors: list[str], check_node: bool) -> None:
    text = js_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) > MAX_JS_LINES:
        errors.append(f"[JS_LINES] {js_path.name} 共 {len(lines)} 行，超过上限 {MAX_JS_LINES} 行")
    if HEX_ANY_RE.search(text):
        errors.append(f"[JS_RAW_COLOR] {js_path.name} 出现裸 #hex 色值 -> 请从 palette 读取语义色")
    if RGBA_RE.search(text):
        errors.append(f"[JS_RAW_COLOR] {js_path.name} 出现裸 rgb/rgba/hsl -> 请用 ctx.globalAlpha 控制透明度")
    for label, pat in DANGEROUS_JS_PATTERNS:
        if pat.search(text):
            errors.append(f"[JS_SAFETY] {js_path.name} 命中禁用高危 API ({label})")
    if f"export function {expected_export}" not in text:
        errors.append(f"[JS_EXPORT] {js_path.name} 缺少标准导出 `export function {expected_export}`")
    if "destroy" not in text:
        errors.append(f"[JS_DESTROY] {js_path.name} 缺少 destroy() 资源清理方法")
    if check_node:
        node_bin = shutil.which("node")
        if node_bin:
            res = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True)
            if res.returncode != 0:
                errors.append(f"[JS_SYNTAX] {js_path.name} 语法检查失败: {(res.stderr or '').strip()[:240]}")


def validate_pack_dir(
    pack_dir: Path,
    *,
    allow_builtin_id: bool = True,
    is_template: bool = False,
    strict: bool = False,
    check_node: bool = True,
) -> dict[str, Any]:
    """校验单个主题包目录，返回结构化体检报告。"""
    errors: list[str] = []
    warnings: list[str] = []
    pack_root = pack_dir.resolve()

    if not pack_root.is_dir():
        return {"ok": False, "id": pack_dir.name, "errors": [f"[PACK_DIR] 目录不存在: {pack_dir}"], "warnings": []}

    meta_path = pack_root / "theme.json"
    if not meta_path.is_file():
        return {"ok": False, "id": pack_dir.name, "errors": ["[MANIFEST] 缺少必填文件 theme.json"], "warnings": []}

    # 1. 目录体积、文件数与安全后缀检查
    total_bytes = 0
    file_count = 0
    for item in pack_root.rglob("*"):
        if item.is_symlink():
            errors.append(f"[SYMLINK] 禁止包含符号链接: {item.name}")
            continue
        if not item.is_file():
            continue
        rel = item.relative_to(pack_root).as_posix()
        if rel.startswith("__MACOSX/") or item.name == ".DS_Store":
            continue
        file_count += 1
        total_bytes += item.stat().st_size
        if "/" not in rel:
            if rel not in ALLOWED_ROOT_FILES:
                errors.append(f"[FILE_ALLOW] 不允许的根目录文件: {rel}")
        else:
            if not rel.startswith("assets/") or item.suffix.lower() not in ALLOWED_ASSET_EXTS:
                errors.append(f"[FILE_ALLOW] 不允许的子目录资产: {rel}")
        if item.suffix.lower() == ".svg":
            svg_txt = item.read_text(encoding="utf-8", errors="replace")
            if SVG_DANGER_RE.search(svg_txt):
                errors.append(f"[SVG_SAFETY] {rel} 包含禁止脚本/事件或外部链接")

    if file_count > MAX_FILE_COUNT:
        errors.append(f"[FILE_COUNT] 文件数 {file_count} 超过上限 {MAX_FILE_COUNT}")
    if total_bytes > MAX_PACK_BYTES:
        errors.append(f"[PACK_SIZE] 主题包体积 {total_bytes}B 超过上限 {MAX_PACK_BYTES}B (2MB)")

    # 2. 解析并归一化 theme.json
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"ok": False, "id": pack_dir.name, "errors": [f"[JSON_PARSE] theme.json 解析失败: {exc}"], "warnings": []}
    if not isinstance(raw, dict):
        return {"ok": False, "id": pack_dir.name, "errors": ["[JSON_TYPE] theme.json 根节点必须为 JSON 对象"], "warnings": []}

    manifest, norm_warns = normalize_manifest(raw)
    warnings.extend(norm_warns)

    pid = str(manifest.get("id") or "").strip().lower()
    if not pid or not SLUG_RE.match(pid):
        errors.append(f"[SLUG] theme.json.id={pid!r} 非法 -> 仅允许小写字母/数字/-/_，1~32位")
    elif not is_template and pid != pack_dir.name:
        errors.append(f"[SLUG_MATCH] theme.json.id ({pid}) 必须与目录名 ({pack_dir.name}) 一致")
    if not allow_builtin_id and pid in BUILTIN_IDS:
        errors.append(f"[BUILTIN_PROTECT] id={pid!r} 为系统内置主题，禁止覆盖 -> 请更换自定义 id")

    if not str(manifest.get("name") or "").strip():
        errors.append("[MANIFEST] 缺少主题中文名 name")
    base = str(manifest.get("base") or "").strip().lower()
    if base not in ("dark", "light"):
        errors.append(f"[BASE] base={manifest.get('base')!r} 非法 -> 只能为 'dark' 或 'light'")
        base = "dark"

    schema = _load_json(SCHEMA_PATH)
    _validate_enums(manifest, schema, errors, warnings)

    colors = manifest.get("colors")
    tokens_rel = manifest.get("tokens")
    is_builtin = bool(manifest.get("builtin")) and pid in BUILTIN_IDS
    if not colors and not tokens_rel and not is_builtin:
        errors.append("[COLORS_OR_TOKENS] 必须提供 colors（L1 推荐）或 tokens（./tokens.css）至少其一")

    if isinstance(colors, dict):
        for req_c in ("bg", "card", "fg", "accent"):
            val = colors.get(req_c)
            if not isinstance(val, str) or not HEX6_RE.match(val):
                errors.append(f"[COLOR_HEX] colors.{req_c}={val!r} 必须为 6 位十六进制色（如 #0f1218）")
        for opt_c in ("up", "down", "warn", "danger"):
            if opt_c in colors and (not isinstance(colors[opt_c], str) or not HEX6_RE.match(colors[opt_c])):
                errors.append(f"[COLOR_HEX] colors.{opt_c}={colors[opt_c]!r} 必须为 6 位十六进制色")

    # 3. 校验可选 tokens.css
    css_tokens: dict[str, str] = {}
    tokens_path = pack_root / "tokens.css"
    if tokens_rel or tokens_path.is_file():
        if not tokens_path.is_file():
            errors.append(f"[TOKENS_MISSING] theme.json 声明了 tokens={tokens_rel!r} 但文件不存在")
        else:
            css_tokens = _parse_tokens_css(
                tokens_path.read_text(encoding="utf-8"), pid or pack_dir.name, _known_tokens(), errors, warnings
            )

    # 4. 合成最终色值，校核 A 股红涨绿跌、WCAG 对比度 >= 4.5:1 与 --card-blur: none
    effective = derive_tokens_from_colors(base, colors if isinstance(colors, dict) else None)
    effective.update(css_tokens)

    if effective.get("--card-blur", "none").strip().lower() != "none":
        errors.append(f"[PERF_BLUR] --card-blur 必须保持 none（当前 {effective.get('--card-blur')!r}），防止高密度表格掉帧")

    up_rgb = _parse_hex(effective.get("--up", ""))
    dn_rgb = _parse_hex(effective.get("--down", ""))
    if up_rgb and not (up_rgb[0] > up_rgb[1] + 35 and up_rgb[0] > up_rgb[2] + 35):
        errors.append(f"[ASHARE_UP] --up ({effective.get('--up')}) 不够偏红 -> 严守 A 股红涨绿跌铁律")
    if dn_rgb and not (dn_rgb[1] > dn_rgb[0] + 15):
        errors.append(f"[ASHARE_DOWN] --down ({effective.get('--down')}) 不够偏绿 -> 严守 A 股红涨绿跌铁律")

    fg_card = contrast_ratio(effective.get("--fg", ""), effective.get("--card", ""))
    fg_bg = contrast_ratio(effective.get("--fg", ""), effective.get("--bg", ""))
    if fg_card < 4.5:
        errors.append(
            f"[WCAG_CARD] 正文 --fg ({effective.get('--fg')}) 在 --card ({effective.get('--card')}) 对比度仅 {fg_card:.2f}:1 (< 4.5:1)"
        )
    if fg_bg < 4.5:
        errors.append(
            f"[WCAG_BG] 正文 --fg ({effective.get('--fg')}) 在 --bg ({effective.get('--bg')}) 对比度仅 {fg_bg:.2f}:1 (< 4.5:1)"
        )

    # 5. 校验 L2 脚本
    scripts = manifest.get("scripts") if isinstance(manifest.get("scripts"), dict) else {}
    has_js = False
    js_files: list[str] = []
    if scripts.get("fx"):
        fx_p = pack_root / "fx.js"
        if not fx_p.is_file():
            errors.append("[SCRIPT_MISSING] 声明了 scripts.fx 但缺少 fx.js")
        else:
            has_js = True
            js_files.append("fx.js")
            _validate_js_file(fx_p, "createThemeFx", errors, check_node)
    if scripts.get("kline"):
        kl_p = pack_root / "kline.js"
        if not kl_p.is_file():
            errors.append("[SCRIPT_MISSING] 声明了 scripts.kline 但缺少 kline.js")
        else:
            has_js = True
            js_files.append("kline.js")
            _validate_js_file(kl_p, "createKlineFx", errors, check_node)

    ok = (len(errors) == 0) and (not strict or len(warnings) == 0)
    return {
        "ok": ok,
        "id": pid or pack_dir.name,
        "manifest": manifest,
        "has_js": has_js,
        "js_files": js_files,
        "contrast": {"fg_card": round(fg_card, 2), "fg_bg": round(fg_bg, 2)},
        "errors": errors,
        "warnings": warnings,
    }


def extract_zip_safely(raw_bytes: bytes, dest_dir: Path) -> tuple[Path | None, list[str]]:
    """安全校验并解压 .zip 主题包到 dest_dir，返回 (主题包根目录, 错误列表)。"""
    errors: list[str] = []
    if not raw_bytes:
        return None, ["[ZIP_EMPTY] 上传文件为空"]
    if len(raw_bytes) > MAX_PACK_BYTES:
        return None, [f"[ZIP_SIZE] 压缩包体积 {len(raw_bytes)}B 超过上限 2MB"]

    buf = io.BytesIO(raw_bytes)
    if not zipfile.is_zipfile(buf):
        return None, ["[ZIP_FORMAT] 不是有效的 .zip 压缩包文件"]
    buf.seek(0)

    with zipfile.ZipFile(buf, "r") as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        valid_infos: list[zipfile.ZipInfo] = []
        total_uncomp = 0
        for info in infos:
            name = info.filename.replace("\\", "/")
            if name.startswith("__MACOSX/") or name.endswith("/.DS_Store") or name == ".DS_Store":
                continue
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in Path(name).parts:
                return None, [f"[ZIP_SLIP] 检测到危险路径穿越条目: {name}"]
            total_uncomp += info.file_size
            valid_infos.append(info)

        if not valid_infos:
            return None, ["[ZIP_EMPTY] 压缩包内没有有效文件"]
        if len(valid_infos) > MAX_FILE_COUNT:
            return None, [f"[ZIP_COUNT] 文件数 {len(valid_infos)} 超过上限 {MAX_FILE_COUNT}"]
        if total_uncomp > MAX_ZIP_UNCOMPRESSED:
            return None, [f"[ZIP_BOMB] 解压后总大小超过 20MB 上限"]
        if len(raw_bytes) > 0 and (total_uncomp / max(len(raw_bytes), 1)) > MAX_ZIP_RATIO and total_uncomp > 256 * 1024:
            return None, ["[ZIP_BOMB] 压缩比异常偏高，已拒绝解压"]

        dest_resolved = dest_dir.resolve()
        for info in valid_infos:
            rel = info.filename.replace("\\", "/").lstrip("/")
            target = (dest_resolved / rel).resolve()
            if dest_resolved not in target.parents and target != dest_resolved:
                return None, [f"[ZIP_SLIP] 路径越界: {rel}"]
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)

    # 识别根目录平铺 vs 单层顶层文件夹
    if (dest_dir / "theme.json").is_file():
        return dest_dir, errors
    subdirs = [p for p in dest_dir.iterdir() if p.is_dir() and not p.name.startswith((".", "__MACOSX"))]
    if len(subdirs) == 1 and (subdirs[0] / "theme.json").is_file():
        return subdirs[0], errors
    return None, ["[ZIP_LAYOUT] 压缩包根目录或唯一子目录下未找到 theme.json"]


def validate_zip_bytes(
    raw_bytes: bytes,
    *,
    allow_builtin_id: bool = False,
    strict: bool = False,
    check_node: bool = True,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="panel_theme_zip_") as tmp:
        root, zerrs = extract_zip_safely(raw_bytes, Path(tmp))
        if zerrs or root is None:
            return {"ok": False, "id": "", "errors": zerrs, "warnings": [], "has_js": False, "js_files": []}
        # 解压时根目录名可能是临时目录，因此先用 is_template=True 检查 id 格式，再用 id 校验内容
        is_flat = root == Path(tmp)
        return validate_pack_dir(
            root,
            allow_builtin_id=allow_builtin_id,
            is_template=is_flat,
            strict=strict,
            check_node=check_node,
        )


def _iter_all_targets() -> list[tuple[Path, bool]]:
    targets: list[tuple[Path, bool]] = []
    packs = THEMES_ROOT / "packs"
    if packs.is_dir():
        for p in sorted(packs.iterdir(), key=lambda x: x.name):
            if p.is_dir() and not p.name.startswith(("_", ".")):
                targets.append((p, False))
    tpls = THEMES_ROOT / "templates"
    if tpls.is_dir():
        for p in sorted(tpls.iterdir(), key=lambda x: x.name):
            if p.is_dir() and not p.name.startswith("."):
                targets.append((p, True))
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="作战面板 v2 主题包一键体检工具")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="体检 themes/packs/* 与 themes/templates/* 全部主题与模板")
    group.add_argument("--pack", type=Path, help="体检指定主题目录")
    group.add_argument("--zip", type=Path, help="体检指定 .zip / .paneltheme.zip 压缩包")
    parser.add_argument("--strict", action="store_true", help="严格模式：存在警告也返回非零退出码")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出体检结果")
    parser.add_argument("--no-node", action="store_true", help="跳过 node --check 语法检查")
    args = parser.parse_args(argv)

    reports: list[dict[str, Any]] = []
    if args.all:
        for path, is_tpl in _iter_all_targets():
            rep = validate_pack_dir(path, allow_builtin_id=True, is_template=is_tpl, strict=args.strict, check_node=not args.no_node)
            rep["path"] = str(path)
            reports.append(rep)
    elif args.pack:
        rep = validate_pack_dir(args.pack, allow_builtin_id=True, is_template=False, strict=args.strict, check_node=not args.no_node)
        rep["path"] = str(args.pack)
        reports.append(rep)
    elif args.zip:
        rep = validate_zip_bytes(args.zip.read_bytes(), allow_builtin_id=False, strict=args.strict, check_node=not args.no_node)
        rep["path"] = str(args.zip)
        reports.append(rep)

    all_ok = all(r["ok"] for r in reports)
    if args.json:
        print(json.dumps({"ok": all_ok, "reports": reports}, ensure_ascii=False, indent=2))
    else:
        for r in reports:
            status = "PASS" if r["ok"] else "FAIL"
            ctr = r.get("contrast") or {}
            print(f"[{status}] {r.get('id')} ({r.get('path')})  contrast={ctr.get('fg_card', '-')}/{ctr.get('fg_bg', '-')}")
            for w in r.get("warnings") or []:
                print(f"  WARN  {w}")
            for e in r.get("errors") or []:
                print(f"  ERROR {e}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
