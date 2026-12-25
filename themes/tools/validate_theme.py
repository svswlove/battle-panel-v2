#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""作战面板 v2 · 开源主题包一键体检工具（纯 Python stdlib，零 import app.*）。"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import shutil
import subprocess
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
MAX_PACK_BYTES, MAX_ZIP_UNCOMPRESSED, MAX_ZIP_RATIO, MAX_FILE_COUNT, MAX_JS_LINES = 2 * 1024 * 1024, 20 * 1024 * 1024, 20.0, 32, 400
ALLOWED_ROOT_FILES = frozenset({"theme.json", "tokens.css", "fx.js", "kline.js", "preview.svg", "preview.png", "preview.webp", "preview.jpg", "README.md"})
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
SVG_DANGER_RE = re.compile(r"<\s*(?:script|foreignObject)\b|\bon[a-z]+\s*=|javascript:|https?://", re.I)
CSS_FORBIDDEN_RE = re.compile(r"@import\b|url\(\s*['\"]?\s*(?:https?:|//|javascript:)|expression\s*\(|!important\b", re.I)

_load_json = lambda path: json.loads(path.read_text(encoding="utf-8"))
_round_half_up = lambda x: int(math.floor(x + 0.5))
_clamp_rgb = lambda rgb: tuple(max(0, min(255, _round_half_up(c))) for c in rgb)
_mix_rgb = lambda a, b, t: tuple(max(0, min(255, _round_half_up(a[i] + (b[i] - a[i]) * t))) for i in range(3))
_dist_sq = lambda a, b: (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def _pick_distinct_rgb(pool: tuple[tuple[int, int, int], ...], taken: tuple[tuple[int, int, int], ...]) -> tuple[int, int, int]:
    for c in pool:
        if all(_dist_sq(c, t) >= 8100 for t in taken):
            return c
    return max(pool, key=lambda c: min(_dist_sq(c, t) for t in taken))


def _parse_hex(val: str) -> tuple[int, int, int] | None:
    s = str(val or "").strip()
    if not s.startswith("#"):
        return None
    h = "".join(c * 2 for c in s[1:]) if len(s) == 4 else s[1:]
    if len(h) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        return None
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

def _fmt_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = _clamp_rgb(rgb)
    return f"#{r:02x}{g:02x}{b:02x}"

def _fmt_rgba(rgb: tuple[int, int, int], alpha: float) -> str:
    r, g, b = _clamp_rgb(rgb)
    a_val = _round_half_up(max(0.0, min(1.0, float(alpha))) * 1000.0) / 1000.0
    return f"rgba({r},{g},{b},{f'{a_val:.3f}'.rstrip('0').rstrip('.') or '0'})"

def _rel_lum(rgb: tuple[int, int, int]) -> float:
    lin = [v / 255.0 / 12.92 if v / 255.0 <= 0.03928 else ((v / 255.0 + 0.055) / 1.055) ** 2.4 for v in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

def contrast_ratio(c1: str, c2: str) -> float:
    rgb1, rgb2 = _parse_hex(c1), _parse_hex(c2)
    if not rgb1 or not rgb2:
        return 0.0
    l1, l2 = _rel_lum(rgb1), _rel_lum(rgb2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

def _pick_on_color(bg_hex: str) -> str:
    return "#0b111c" if contrast_ratio(bg_hex, "#0b111c") >= contrast_ratio(bg_hex, "#ffffff") else "#ffffff"


def derive_tokens_from_colors(base: str, colors: dict[str, str] | None) -> dict[str, str]:
    """按 derive_rules.json 确定性派生语义 token（与 app/web/themes/derive.js 100% 同公式）。"""
    rules = _load_json(DERIVE_RULES_PATH)
    b = "light" if str(base or "").strip().lower() == "light" else "dark"
    defs, w, src = dict(rules["baseDefaults"][b]), rules["mixWeights"][b], (colors if isinstance(colors, dict) else {})
    rgb = {k: _parse_hex(str(src.get(k) or defs[k]).strip().lower()) or _parse_hex(defs[k]) for k in defs}
    bg, card, fg, acc, up, dn, warn, danger = (rgb[k] for k in ("bg", "card", "fg", "accent", "up", "down", "warn", "danger"))
    assert bg and card and fg and acc and up and dn and warn and danger

    target, suffix = ((255, 255, 255), "White") if b == "dark" else ((15, 23, 42), "Black")
    card2_base = _mix_rgb(card, fg, w["card2ToFg"]) if b == "dark" else _mix_rgb(card, bg, w["card2ToBg"])
    card2 = _mix_rgb(card2_base, acc, w["card2Accent"])
    card3 = _mix_rgb(_mix_rgb(card if b == "dark" else card2, fg, w["card3ToFg"]), acc, w["card3Accent"])
    fg_strong, dim = _mix_rgb(fg, target, w[f"fgStrongTo{suffix}"]), _mix_rgb(fg, card, w["dimToCard"])

    tokens: dict[str, str] = {
        "--bg": _fmt_hex(bg), "--card": _fmt_hex(card), "--card2": _fmt_hex(card2), "--card3": _fmt_hex(card3),
        "--line": _fmt_rgba(target, w["lineAlpha"]), "--line-soft": _fmt_rgba(target, w["lineSoftAlpha"]),
        "--fg": _fmt_hex(fg), "--fg-strong": _fmt_hex(fg_strong), "--dim": _fmt_hex(dim),
    }
    for name, c_rgb, bg_alpha, ink_hex in (
        ("accent", acc, w["accentBgAlpha"], _fmt_hex(_mix_rgb(acc, target, w[f"accentInkTo{suffix}"]))),
        ("up", up, w["upBgAlpha"], _fmt_hex(_mix_rgb(up, target, w[f"upInkTo{suffix}"]))),
        ("down", dn, w["downBgAlpha"], _fmt_hex(_mix_rgb(dn, target, w[f"downInkTo{suffix}"]))),
        ("warn", warn, w["accentBgAlpha"], _fmt_hex(_mix_rgb(warn, target, w[f"warnInkTo{suffix}"]))),
        ("danger", danger, w["upBgAlpha"], _fmt_hex(_mix_rgb(danger, target, w[f"dangerInkTo{suffix}"]))),
    ):
        c_hex = _fmt_hex(c_rgb)
        tokens.update({f"--{name}": c_hex, f"--{name}-solid": c_hex, f"--{name}-on": _pick_on_color(c_hex), f"--{name}-bg": _fmt_rgba(c_rgb, bg_alpha), f"--{name}-ink": ink_hex})
    is_dark = b == "dark"
    c2_pool = (
        (warn, (79, 216, 200), (248, 204, 88), (232, 121, 249), (138, 180, 248))
        if is_dark
        else (warn, (217, 119, 6), (33, 90, 120), (15, 122, 117), (147, 51, 234))
    )
    c3_pool = (
        ((232, 121, 249), (79, 216, 200), (248, 204, 88), (138, 180, 248))
        if is_dark
        else ((147, 51, 234), (33, 90, 120), (15, 122, 117), (217, 119, 6))
    )
    chart2 = _pick_distinct_rgb(c2_pool, (acc,))
    chart3 = _pick_distinct_rgb(c3_pool, (acc, chart2))
    tokens.update({
        "--chart-1": _fmt_hex(acc), "--chart-2": _fmt_hex(chart2), "--chart-3": _fmt_hex(chart3), "--chart-ref": _fmt_hex(dim),
        "--page-glow": f"radial-gradient(ellipse 76% 42% at 50% -6%,{_fmt_rgba(acc, w['pageGlowAlpha'])},transparent 72%)",
        "--row-hover": f"linear-gradient(90deg,{_fmt_rgba(acc, w['rowHoverAlpha'])},{_fmt_rgba(acc, w['rowHoverMidAlpha'])} 48%,transparent)",
        "--row-active": _fmt_rgba(acc, w["rowActiveAlpha"]), "--table-head-bg": _fmt_hex(card2),
        "--surface-glass": _fmt_rgba(card, w["surfaceGlassAlpha"]), "--border-active": _fmt_rgba(acc, w["borderActiveAlpha"]),
        "--sb-thumb": _fmt_rgba(dim, w["sbThumbAlpha"]), "--sb-thumb-hover": _fmt_rgba(acc, w["sbThumbHoverAlpha"]),
        "--focus-ring": f"0 0 0 3px {_fmt_rgba(acc, w['focusRingAlpha'])}", "--card-blur": "none",
    })
    return tokens


def normalize_manifest(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """v1 -> v2 单源归一化，返回 (归一化 dict, 迁移警告列表)。"""
    out, warnings = dict(raw), []
    out.setdefault("schemaVersion", 1)
    if "shortName" in out:
        if not out.get("name") and out.get("shortName"):
            out["name"] = out["shortName"]
        out.pop("shortName", None)
        warnings.append("[V1_COMPAT] shortName 已在 v2 合并至 name 字段并自动兼容移除")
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
    return {k for sec in ("tier1_core", "tier2_semantic", "tier3_craft_fx") for k in (cat.get(sec) or ())}


def _validate_enums(manifest: dict[str, Any], schema: dict[str, Any], errors: list[str], warnings: list[str]) -> None:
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
                hint = ' Did you mean "dots"?' if v == "dot" and "dots" in sub["enum"] else ""
                errors.append(f"[SCHEMA_ENUM] {kp}={v!r} -> 不在允许列表 {sub['enum']} 内{hint}")
            elif sub.get("type") == "object" and isinstance(v, dict):
                _walk(v, sub, kp)
            elif sub.get("type") == "array" and isinstance(v, list) and "enum" in (sub.get("items") or {}):
                allowed = sub["items"]["enum"]
                errors.extend(f"[SCHEMA_ENUM] {kp} 包含未知项 {it!r}（允许 {allowed}）" for it in v if it not in allowed)

    _walk(manifest, {"properties": schema.get("properties") or {}, "additionalProperties": False}, "")


def _parse_tokens_css(css_text: str, pack_id: str, known: set[str], errors: list[str], warnings: list[str]) -> dict[str, str]:
    stripped = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    if CSS_FORBIDDEN_RE.search(stripped):
        errors.append("[CSS_SAFETY] tokens.css 含有禁止写法（@import / http(s)外链 / expression / !important）")
    found, blocks = {}, re.findall(r"([^{}]+)\{([^{}]*)\}", stripped)
    if not blocks and stripped.strip():
        errors.append("[CSS_SYNTAX] tokens.css 未解析到有效规则块")
        return found
    allowed_sel = re.compile(rf'^\[data-theme="{re.escape(pack_id)}"\](?:\[data-(?:userfx|fs)="[a-z0-9_-]+"\])*$')
    for raw_sel, body in blocks:
        for sel in (s.strip() for s in raw_sel.split(",") if s.strip()):
            if not allowed_sel.match(sel):
                errors.append(f'[CSS_SCOPE] tokens.css 选择器 "{sel}" 越权 -> 只允许 [data-theme="{pack_id}"]')
        for decl in (d.strip() for d in body.split(";") if d.strip()):
            if ":" not in decl:
                errors.append(f"[CSS_DECL] tokens.css 非法声明: {decl[:40]}")
                continue
            prop, val = (p.strip() for p in decl.split(":", 1))
            if not prop.startswith("--"):
                errors.append(f"[CSS_PROP] tokens.css 禁止直接写普通属性 {prop} -> 仅允许声明 --* 语义变量")
                continue
            found[prop] = val
            if prop not in known:
                warnings.append(f"[CSS_TOKEN] tokens.css 包含未登记变量 {prop}（请确认拼写或查阅 tokens.catalog.json）")
    return found


def _validate_js_file(js_path: Path, expected_export: str, errors: list[str], check_node: bool) -> None:
    text = js_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) > MAX_JS_LINES:
        errors.append(f"[JS_LINES] {js_path.name} 共 {len(lines)} 行，超过上限 {MAX_JS_LINES} 行")
    if HEX_ANY_RE.search(text):
        errors.append(f"[JS_RAW_COLOR] {js_path.name} 出现裸 #hex 色值 -> 请从 palette 读取语义色")
    if RGBA_RE.search(text):
        errors.append(f"[JS_RAW_COLOR] {js_path.name} 出现裸 rgb/rgba/hsl -> 请用 ctx.globalAlpha 控制透明度")
    errors.extend(f"[JS_SAFETY] {js_path.name} 命中禁用高危 API ({label})" for label, pat in DANGEROUS_JS_PATTERNS if pat.search(text))
    if f"export function {expected_export}" not in text:
        errors.append(f"[JS_EXPORT] {js_path.name} 缺少标准导出 `export function {expected_export}`")
    if "destroy" not in text:
        errors.append(f"[JS_DESTROY] {js_path.name} 缺少 destroy() 资源清理方法")
    if check_node and (node_bin := shutil.which("node")):
        res = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True)
        if res.returncode != 0:
            errors.append(f"[JS_SYNTAX] {js_path.name} 语法检查失败: {(res.stderr or '').strip()[:240]}")


def _fail_report(pack_id: str, err: str) -> dict[str, Any]:
    return {"ok": False, "id": pack_id, "errors": [err], "warnings": []}


def validate_pack_dir(
    pack_dir: Path, *, allow_builtin_id: bool = True, is_template: bool = False, strict: bool = False, check_node: bool = True,
) -> dict[str, Any]:
    """校验单个主题包目录，返回结构化体检报告。"""
    errors, warnings, pack_root = [], [], pack_dir.resolve()
    if not pack_root.is_dir():
        return _fail_report(pack_dir.name, f"[PACK_DIR] 目录不存在: {pack_dir}")
    meta_path = pack_root / "theme.json"
    if not meta_path.is_file():
        return _fail_report(pack_dir.name, "[MANIFEST] 缺少必填文件 theme.json")

    total_bytes, file_count = 0, 0
    for item in pack_root.rglob("*"):
        if item.is_symlink():
            errors.append(f"[SYMLINK] 禁止包含符号链接: {item.name}"); continue
        if not item.is_file():
            continue
        rel = item.relative_to(pack_root).as_posix()
        if rel.startswith("__MACOSX/") or item.name == ".DS_Store":
            continue
        file_count += 1; total_bytes += item.stat().st_size
        if "/" not in rel:
            if rel not in ALLOWED_ROOT_FILES:
                errors.append(f"[FILE_ALLOW] 不允许的根目录文件: {rel}")
        elif not rel.startswith("assets/") or item.suffix.lower() not in ALLOWED_ASSET_EXTS:
            errors.append(f"[FILE_ALLOW] 不允许的子目录资产: {rel}")
        if item.suffix.lower() == ".svg" and SVG_DANGER_RE.search(item.read_text(encoding="utf-8", errors="replace")):
            errors.append(f"[SVG_SAFETY] {rel} 包含禁止脚本/事件或外部链接")
    if file_count > MAX_FILE_COUNT:
        errors.append(f"[FILE_COUNT] 文件数 {file_count} 超过上限 {MAX_FILE_COUNT}")
    if total_bytes > MAX_PACK_BYTES:
        errors.append(f"[PACK_SIZE] 主题包体积 {total_bytes}B 超过上限 {MAX_PACK_BYTES}B (2MB)")

    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return _fail_report(pack_dir.name, f"[JSON_PARSE] theme.json 解析失败: {exc}")
    if not isinstance(raw, dict):
        return _fail_report(pack_dir.name, "[JSON_TYPE] theme.json 根节点必须为 JSON 对象")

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
        errors.append(f"[BASE] base={manifest.get('base')!r} 非法 -> 只能为 'dark' 或 'light'"); base = "dark"

    _validate_enums(manifest, _load_json(SCHEMA_PATH), errors, warnings)
    colors, tokens_rel = manifest.get("colors"), manifest.get("tokens")
    if not colors and not tokens_rel and not (bool(manifest.get("builtin")) and pid in BUILTIN_IDS):
        errors.append("[COLORS_OR_TOKENS] 必须提供 colors（L1 推荐）或 tokens（./tokens.css）至少其一")
    if isinstance(colors, dict):
        for k in ("bg", "card", "fg", "accent"):
            if not isinstance(colors.get(k), str) or not HEX6_RE.match(colors[k]):
                errors.append(f"[COLOR_HEX] colors.{k}={colors.get(k)!r} 必须为 6 位十六进制色（如 #0f1218）")
        for k in ("up", "down", "warn", "danger"):
            if k in colors and (not isinstance(colors[k], str) or not HEX6_RE.match(colors[k])):
                errors.append(f"[COLOR_HEX] colors.{k}={colors[k]!r} 必须为 6 位十六进制色")

    css_tokens, tokens_path = {}, pack_root / "tokens.css"
    if tokens_rel or tokens_path.is_file():
        if not tokens_path.is_file():
            errors.append(f"[TOKENS_MISSING] theme.json 声明了 tokens={tokens_rel!r} 但文件不存在")
        else:
            css_tokens = _parse_tokens_css(tokens_path.read_text(encoding="utf-8"), pid or pack_dir.name, _known_tokens(), errors, warnings)

    effective = {**derive_tokens_from_colors(base, colors if isinstance(colors, dict) else None), **css_tokens}
    if effective.get("--card-blur", "none").strip().lower() != "none":
        errors.append(f"[PERF_BLUR] --card-blur 必须保持 none（当前 {effective.get('--card-blur')!r}），防止高密度表格掉帧")
    up_rgb, dn_rgb = _parse_hex(effective.get("--up", "")), _parse_hex(effective.get("--down", ""))
    if up_rgb and not (up_rgb[0] > up_rgb[1] + 35 and up_rgb[0] > up_rgb[2] + 35):
        errors.append(f"[ASHARE_UP] --up ({effective.get('--up')}) 不够偏红 -> 严守 A 股红涨绿跌铁律")
    if dn_rgb and not (dn_rgb[1] > dn_rgb[0] + 15):
        errors.append(f"[ASHARE_DOWN] --down ({effective.get('--down')}) 不够偏绿 -> 严守 A 股红涨绿跌铁律")

    fg_card = contrast_ratio(effective.get("--fg", ""), effective.get("--card", ""))
    fg_bg = contrast_ratio(effective.get("--fg", ""), effective.get("--bg", ""))
    if fg_card < 4.5:
        errors.append(f"[WCAG_CARD] 正文 --fg ({effective.get('--fg')}) 在 --card ({effective.get('--card')}) 对比度仅 {fg_card:.2f}:1 (< 4.5:1)")
    if fg_bg < 4.5:
        errors.append(f"[WCAG_BG] 正文 --fg ({effective.get('--fg')}) 在 --bg ({effective.get('--bg')}) 对比度仅 {fg_bg:.2f}:1 (< 4.5:1)")
    acc_rgb, warn_rgb = _parse_hex(effective.get("--accent", "")), _parse_hex(effective.get("--warn", ""))
    if acc_rgb and warn_rgb and _dist_sq(acc_rgb, warn_rgb) < 4225:
        errors.append(f"[COLOR_COLLISION] --accent ({effective.get('--accent')}) 与 --warn ({effective.get('--warn')}) 色差过近 (< 65)，易致双折线撞色")
    for ka, kb in (("--chart-1", "--chart-2"), ("--chart-1", "--chart-3"), ("--chart-2", "--chart-3")):
        ra, rb = _parse_hex(effective.get(ka, "")), _parse_hex(effective.get(kb, ""))
        if ra and rb and _dist_sq(ra, rb) < 6400:
            errors.append(f"[CHART_COLLISION] {ka} ({effective.get(ka)}) 与 {kb} ({effective.get(kb)}) 色差过近 (< 80)")

    scripts, js_files = (manifest.get("scripts") if isinstance(manifest.get("scripts"), dict) else {}), []
    for key, fname, exp in (("fx", "fx.js", "createThemeFx"), ("kline", "kline.js", "createKlineFx")):
        if scripts.get(key):
            p = pack_root / fname
            if not p.is_file():
                errors.append(f"[SCRIPT_MISSING] 声明了 scripts.{key} 但缺少 {fname}")
            else:
                js_files.append(fname); _validate_js_file(p, exp, errors, check_node)

    return {
        "ok": not errors and (not strict or not warnings), "id": pid or pack_dir.name, "manifest": manifest,
        "has_js": bool(js_files), "js_files": js_files, "contrast": {"fg_card": round(fg_card, 2), "fg_bg": round(fg_bg, 2)},
        "errors": errors, "warnings": warnings,
    }


def extract_zip_safely(raw_bytes: bytes, dest_dir: Path) -> tuple[Path | None, list[str]]:
    """安全校验并解压 .zip 主题包到 dest_dir，返回 (主题包根目录, 错误列表)。"""
    if not raw_bytes:
        return None, ["[ZIP_EMPTY] 上传文件为空"]
    if len(raw_bytes) > MAX_PACK_BYTES:
        return None, [f"[ZIP_SIZE] 压缩包体积 {len(raw_bytes)}B 超过上限 2MB"]
    buf = io.BytesIO(raw_bytes)
    if not zipfile.is_zipfile(buf):
        return None, ["[ZIP_FORMAT] 不是有效的 .zip 压缩包文件"]
    buf.seek(0)

    with zipfile.ZipFile(buf, "r") as zf:
        valid_infos, total_uncomp = [], 0
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("__MACOSX/") or name.endswith("/.DS_Store") or name == ".DS_Store":
                continue
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in Path(name).parts:
                return None, [f"[ZIP_SLIP] 检测到危险路径穿越条目: {name}"]
            total_uncomp += info.file_size; valid_infos.append(info)
        for cond, msg in (
            (not valid_infos, "[ZIP_EMPTY] 压缩包内没有有效文件"),
            (len(valid_infos) > MAX_FILE_COUNT, f"[ZIP_COUNT] 文件数 {len(valid_infos)} 超过上限 {MAX_FILE_COUNT}"),
            (total_uncomp > MAX_ZIP_UNCOMPRESSED, "[ZIP_BOMB] 解压后总大小超过 20MB 上限"),
            ((total_uncomp / max(len(raw_bytes), 1)) > MAX_ZIP_RATIO and total_uncomp > 256 * 1024, "[ZIP_BOMB] 压缩比异常偏高，已拒绝解压"),
        ):
            if cond:
                return None, [msg]

        dest_resolved = dest_dir.resolve()
        for info in valid_infos:
            rel = info.filename.replace("\\", "/").lstrip("/")
            target = (dest_resolved / rel).resolve()
            if dest_resolved not in target.parents and target != dest_resolved:
                return None, [f"[ZIP_SLIP] 路径越界: {rel}"]
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)

    if (dest_dir / "theme.json").is_file():
        return dest_dir, []
    subdirs = [p for p in dest_dir.iterdir() if p.is_dir() and not p.name.startswith((".", "__MACOSX"))]
    if len(subdirs) == 1 and (subdirs[0] / "theme.json").is_file():
        return subdirs[0], []
    return None, ["[ZIP_LAYOUT] 压缩包根目录或唯一子目录下未找到 theme.json"]


def validate_zip_bytes(raw_bytes: bytes, *, allow_builtin_id: bool = False, strict: bool = False, check_node: bool = True) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="panel_theme_zip_") as tmp:
        root, zerrs = extract_zip_safely(raw_bytes, Path(tmp))
        if zerrs or root is None:
            return {"ok": False, "id": "", "errors": zerrs, "warnings": [], "has_js": False, "js_files": []}
        return validate_pack_dir(root, allow_builtin_id=allow_builtin_id, is_template=(root == Path(tmp)), strict=strict, check_node=check_node)


def _iter_all_targets() -> list[tuple[Path, bool]]:
    return [
        (p, is_tpl) for folder, is_tpl, skip in (("packs", False, ("_", ".")), ("templates", True, (".",)))
        if (THEMES_ROOT / folder).is_dir()
        for p in sorted((THEMES_ROOT / folder).iterdir(), key=lambda x: x.name)
        if p.is_dir() and not p.name.startswith(skip)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="作战面板 v2 主题包一键体检工具")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="体检 themes/packs/* 与 themes/templates/* 全部主题与模板")
    group.add_argument("--pack", type=Path, help="体检指定主题目录")
    group.add_argument("--zip", type=Path, help="体检指定 .zip / .paneltheme.zip 压缩包")
    parser.add_argument("--strict", action="store_true", help="严格模式：存在警告也返回非零退出码")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出体检结果")
    parser.add_argument("--no-node", action="store_true", help="跳过 node --check 语法检查")
    args, kw = parser.parse_args(argv), {}
    kw = dict(strict=args.strict, check_node=not args.no_node)
    if args.all:
        reports = [{**validate_pack_dir(p, allow_builtin_id=True, is_template=tpl, **kw), "path": str(p)} for p, tpl in _iter_all_targets()]
    elif args.pack:
        reports = [{**validate_pack_dir(args.pack, allow_builtin_id=True, is_template=False, **kw), "path": str(args.pack)}]
    else:
        reports = [{**validate_zip_bytes(args.zip.read_bytes(), allow_builtin_id=False, **kw), "path": str(args.zip)}]

    all_ok = all(r["ok"] for r in reports)
    if args.json:
        print(json.dumps({"ok": all_ok, "reports": reports}, ensure_ascii=False, indent=2))
    else:
        for r in reports:
            ctr = r.get("contrast") or {}
            print(f"[{'PASS' if r['ok'] else 'FAIL'}] {r.get('id')} ({r.get('path')})  contrast={ctr.get('fg_card', '-')}/{ctr.get('fg_bg', '-')}")
            for w in r.get("warnings") or ():
                print(f"  WARN  {w}")
            for e in r.get("errors") or ():
                print(f"  ERROR {e}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
