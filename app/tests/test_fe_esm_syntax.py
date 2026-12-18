# -*- coding: utf-8 -*-
"""Repo-wide ES Module link & lexical scope guards for production frontend JS.

1. `test_all_prod_js_files_parse_and_link_as_esm`: uses Node `vm.SourceTextModule`
   and `mod.link()` across every production `.js` file under `app/` so syntax errors,
   broken import paths, and missing named exports (e.g. missing `export` keywords) fail
   without running browser code.
2. `test_all_prod_js_files_have_no_undeclared_identifiers`: tokenizes each file and
   checks lexical scopes so split helpers cannot reference unpassed closure variables.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"
NODE_BIN = shutil.which("node")

_SKIP_PARTS = frozenset({"legacy", "vendor", "tests", "__pycache__"})

_NODE_CHECK_SCRIPT = """
import fs from 'fs';
import path from 'path';
import vm from 'vm';

const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
const appDir = path.resolve(payload.appDir);
const cache = new Map();

function resolveSpec(spec, referrerId) {
  const clean = spec.split('?', 1)[0];
  if (clean.startsWith('/web/')) return path.join(appDir, clean.slice(1));
  if (clean.startsWith('/static/')) return path.join(appDir, 'web', clean.slice('/static/'.length));
  if (clean.startsWith('/plugins/')) return path.join(appDir, clean.slice(1));
  if (clean.startsWith('.')) return path.resolve(path.dirname(referrerId), clean);
  throw new Error(`Unsupported module specifier "${spec}" in ${referrerId}`);
}

function getModule(filePath) {
  const key = path.resolve(filePath);
  if (cache.has(key)) return cache.get(key);
  const src = fs.readFileSync(key, 'utf8');
  const mod = new vm.SourceTextModule(src, { identifier: key });
  cache.set(key, mod);
  return mod;
}

const errors = [];
for (const file of payload.files) {
  try {
    const mod = getModule(file);
    if (mod.status === 'unlinked') {
      await mod.link((spec, refMod) => getModule(resolveSpec(spec, refMod.identifier)));
    }
  } catch (err) {
    errors.push({ file, error: err && err.message ? err.message : String(err) });
  }
}
process.stdout.write(JSON.stringify(errors));
""".strip()

_JS_KEYWORDS = frozenset({
    "break", "case", "catch", "class", "const", "continue", "debugger", "default",
    "delete", "do", "else", "export", "extends", "false", "finally", "for",
    "function", "if", "import", "in", "instanceof", "let", "new", "null", "return",
    "super", "switch", "this", "throw", "true", "try", "typeof", "var", "void",
    "while", "with", "yield", "async", "await", "of", "as", "from", "static",
    "get", "set", "target", "meta",
})
_CONTEXTUAL_METHOD_KW = frozenset({
    "async", "await", "get", "set", "static", "of", "from", "as", "target", "meta",
})
_BROWSER_GLOBALS = frozenset({
    "window", "document", "console", "Math", "Number", "String", "Boolean", "Array",
    "Object", "Map", "Set", "WeakMap", "WeakSet", "Promise", "Date", "RegExp",
    "Error", "TypeError", "RangeError", "SyntaxError", "ReferenceError", "JSON",
    "URL", "URLSearchParams", "Intl", "Symbol", "Proxy", "Reflect", "Uint8Array",
    "Int32Array", "Float64Array", "BigInt", "parseInt", "parseFloat", "isNaN",
    "isFinite", "encodeURIComponent", "decodeURIComponent", "encodeURI", "decodeURI",
    "setTimeout", "clearTimeout", "setInterval", "clearInterval",
    "requestAnimationFrame", "cancelAnimationFrame", "queueMicrotask", "fetch",
    "AbortController", "AbortSignal", "Headers", "Request", "Response", "Event",
    "CustomEvent", "MouseEvent", "KeyboardEvent", "PointerEvent", "Node", "Element",
    "HTMLElement", "SVGElement", "DOMParser", "MutationObserver", "ResizeObserver",
    "IntersectionObserver", "localStorage", "sessionStorage", "navigator", "location",
    "history", "performance", "getComputedStyle", "matchMedia", "devicePixelRatio",
    "innerWidth", "innerHeight", "scrollTo", "confirm", "prompt", "atob", "btoa",
    "structuredClone", "globalThis", "self", "top", "parent", "frames", "Blob",
    "File", "FileReader", "FormData", "WebSocket", "EventSource", "AudioContext",
    "webkitAudioContext", "Notification", "CSS", "getSelection", "DOMRect", "Image",
    "crypto", "TextEncoder", "TextDecoder", "arguments", "undefined", "NaN",
    "Infinity", "process", "global", "Buffer", "require", "module", "exports",
    "XMLHttpRequest", "HTMLCanvasElement", "CanvasRenderingContext2D",
    "SVGSVGElement", "DOMException", "alert", "Option", "Audio", "FileList",
    "DataTransfer",
})


def _prod_js_files() -> list[Path]:
    return sorted(
        p for p in APP_DIR.rglob("*.js")
        if p.is_file() and not any(part in _SKIP_PARTS for part in p.parts)
    )


def _tokenize_js(code: str) -> list[tuple[str, str, int]]:
    """Tokenize JS while stripping comments/strings/regexes and keeping `${...}` expressions."""
    tokens: list[tuple[str, str, int]] = []
    i = 0
    n = len(code)
    line = 1
    prev_sig: tuple[str, str] | None = None
    tmpl_braces: list[int] = []
    regex_kw = frozenset({
        "return", "throw", "case", "in", "of", "typeof", "void", "delete",
        "new", "else", "do", "yield", "await",
    })
    regex_punct = frozenset({
        "(", "[", "{", ",", ";", ":", "?", "=", "!", "&", "|", "^", "~",
        "+", "-", "*", "%", "<", ">", "=>", "&&", "||", "??", "==", "!=",
        "===", "!==", "<=", ">=", "+=", "-=", "*=", "/=", "%=",
    })
    multi_punct = (
        "===", "!==", ">>>", "...", "?.", "=>", "==", "!=", "<=", ">=",
        "&&", "||", "??", "++", "--", "+=", "-=", "*=", "/=", "%=", "**", "<<", ">>",
    )

    def can_regex(prev: tuple[str, str] | None) -> bool:
        if prev is None:
            return True
        return (prev[0] == "kw" and prev[1] in regex_kw) or (prev[0] == "punct" and prev[1] in regex_punct)

    def scan_template_tail(pos: int) -> int:
        nonlocal line, prev_sig
        while pos < n:
            if code[pos] == "\\":
                pos += 2
                continue
            if code[pos] == "\n":
                line += 1
                pos += 1
                continue
            if code[pos] == "`":
                return pos + 1
            if code[pos] == "$" and pos + 1 < n and code[pos + 1] == "{":
                tmpl_braces.append(0)
                tokens.append(("punct", "${", line))
                prev_sig = ("punct", "(")
                return pos + 2
            pos += 1
        return pos

    while i < n:
        ch = code[i]
        if ch == "\n":
            line += 1
            i += 1
        elif ch in " \t\r\f\v":
            i += 1
        elif ch == "/" and i + 1 < n and code[i + 1] == "/":
            j = code.find("\n", i + 2)
            i = n if j < 0 else j
        elif ch == "/" and i + 1 < n and code[i + 1] == "*":
            j = code.find("*/", i + 2)
            if j < 0:
                break
            line += code[i:j + 2].count("\n")
            i = j + 2
        elif ch in ("'", '"'):
            q = ch
            i += 1
            while i < n:
                if code[i] == "\\":
                    i += 2
                    continue
                if code[i] == "\n":
                    line += 1
                    i += 1
                    break
                if code[i] == q:
                    i += 1
                    break
                i += 1
            tokens.append(("str", '""', line))
            prev_sig = ("str", '""')
        elif ch == "`":
            tokens.append(("str", "``", line))
            prev_sig = ("str", "``")
            i = scan_template_tail(i + 1)
        elif ch == "}" and tmpl_braces and tmpl_braces[-1] == 0:
            tmpl_braces.pop()
            tokens.append(("punct", "}", line))
            prev_sig = ("str", "``")
            i = scan_template_tail(i + 1)
        else:
            if tmpl_braces:
                if ch == "{":
                    tmpl_braces[-1] += 1
                elif ch == "}":
                    tmpl_braces[-1] -= 1
            if ch == "/" and can_regex(prev_sig):
                i += 1
                in_cls = False
                while i < n:
                    if code[i] == "\\":
                        i += 2
                        continue
                    if code[i] == "[":
                        in_cls = True
                    elif code[i] == "]":
                        in_cls = False
                    elif code[i] == "\n":
                        line += 1
                        i += 1
                        break
                    elif code[i] == "/" and not in_cls:
                        i += 1
                        while i < n and code[i].isalpha():
                            i += 1
                        break
                    i += 1
                tokens.append(("regex", "//", line))
                prev_sig = ("regex", "//")
            elif ch.isdigit() or (ch == "." and i + 1 < n and code[i + 1].isdigit()):
                j = i + 1
                while j < n and (code[j].isalnum() or code[j] in "._"):
                    j += 1
                tokens.append(("num", code[i:j], line))
                prev_sig = ("num", code[i:j])
                i = j
            elif ch.isalpha() or ch in "_$":
                j = i + 1
                while j < n and (code[j].isalnum() or code[j] in "_$"):
                    j += 1
                val = code[i:j]
                kind = "kw" if val in _JS_KEYWORDS else "id"
                tokens.append((kind, val, line))
                prev_sig = (kind, val)
                i = j
            else:
                hit = next((p for p in multi_punct if code.startswith(p, i)), None)
                if hit:
                    tokens.append(("punct", hit, line))
                    prev_sig = ("punct", hit)
                    i += len(hit)
                else:
                    tokens.append(("punct", ch, line))
                    prev_sig = ("punct", ch)
                    i += 1
    return tokens


def _find_undeclared(code: str) -> list[tuple[int, str]]:
    """Return `(line, name)` pairs referencing undeclared identifiers."""
    toks = _tokenize_js(code)
    n = len(toks)

    def match_paren(open_idx: int) -> int:
        depth = 1
        j = open_idx + 1
        while j < n and depth > 0:
            if toks[j][1] == "(":
                depth += 1
            elif toks[j][1] == ")":
                depth -= 1
            j += 1
        return j - 1

    def collect_pattern(idx: int, stop: tuple[str, ...], out: set[str]) -> int:
        depth = 0
        while idx < n:
            k, v, _ = toks[idx]
            if depth == 0 and v in stop:
                break
            if v in ("(", "[", "{"):
                depth += 1
                idx += 1
                continue
            if v in (")", "]", "}"):
                depth -= 1
                if depth < 0:
                    break
                idx += 1
                continue
            if k == "id":
                nxt = toks[idx + 1][1] if idx + 1 < n else ""
                if nxt == ":":
                    idx += 2
                    continue
                out.add(v)
                idx += 1
                if idx < n and toks[idx][1] == "=":
                    d2 = 0
                    idx += 1
                    while idx < n:
                        v2 = toks[idx][1]
                        if d2 == 0 and (v2 in (",", ")", "]", "}") or v2 in stop):
                            break
                        if v2 in ("(", "[", "{", "${"):
                            d2 += 1
                        elif v2 in (")", "]", "}"):
                            d2 -= 1
                        idx += 1
                continue
            idx += 1
        return idx

    def is_method_name(idx: int) -> bool:
        return toks[idx][0] == "id" or (toks[idx][0] == "kw" and toks[idx][1] in _CONTEXTUAL_METHOD_KW)

    scope_decls: dict[int, set[str]] = {-1: set(_BROWSER_GLOBALS)}
    body_params: dict[int, set[str]] = {}
    arrow_exprs: dict[int, tuple[int, set[str]]] = {}
    brace_stack = [-1]
    i = 0

    while i < n:
        k, v, _ = toks[i]
        cur = brace_stack[-1]
        if v == "{":
            scope_decls.setdefault(i, set()).update(body_params.get(i, ()))
            brace_stack.append(i)
            i += 1
            continue
        if v == "${":
            brace_stack.append(cur)
            i += 1
            continue
        if v == "}":
            if len(brace_stack) > 1:
                brace_stack.pop()
            i += 1
            continue
        if k == "kw" and v == "import":
            j = i + 1
            while j < n and not (toks[j][0] == "kw" and toks[j][1] == "from") and toks[j][1] != ";":
                if toks[j][0] == "id":
                    if j + 2 < n and toks[j + 1][1] == "as" and toks[j + 2][0] == "id":
                        scope_decls[cur].add(toks[j + 2][1])
                        j += 3
                        continue
                    scope_decls[cur].add(toks[j][1])
                j += 1
            i = j
            continue
        if k == "kw" and v in ("const", "let", "var"):
            j = i + 1
            target = scope_decls[cur]
            while j < n:
                j = collect_pattern(j, (",", ";", "=", "in", "of", ")"), target)
                if j < n and toks[j][1] == "=":
                    j += 1
                    d2 = 0
                    while j < n:
                        v2 = toks[j][1]
                        if d2 == 0 and v2 in (",", ";", ")"):
                            break
                        if v2 in ("(", "[", "{", "${"):
                            d2 += 1
                        elif v2 in (")", "]", "}"):
                            d2 -= 1
                        j += 1
                if j < n and toks[j][1] == ",":
                    j += 1
                    continue
                break
            i += 1
            continue
        if k == "kw" and v == "function":
            j = i + 2 if i + 1 < n and toks[i + 1][1] == "*" else i + 1
            ps: set[str] = set()
            if j < n and toks[j][0] == "id":
                scope_decls[cur].add(toks[j][1])
                ps.add(toks[j][1])
                j += 1
            if j < n and toks[j][1] == "(":
                cp = match_paren(j)
                collect_pattern(j + 1, (")",), ps)
                if cp + 1 < n and toks[cp + 1][1] == "{":
                    body_params.setdefault(cp + 1, set()).update(ps)
            i += 1
            continue
        if k == "kw" and v == "class":
            if i + 1 < n and toks[i + 1][0] == "id":
                scope_decls[cur].add(toks[i + 1][1])
            i += 1
            continue
        if k == "kw" and v == "catch" and i + 1 < n and toks[i + 1][1] == "(":
            cp = match_paren(i + 1)
            ps = set()
            collect_pattern(i + 2, (")",), ps)
            if cp + 1 < n and toks[cp + 1][1] == "{":
                body_params.setdefault(cp + 1, set()).update(ps)
            i += 1
            continue
        if k == "id" and i + 1 < n and toks[i + 1][1] == "=>":
            if i + 2 < n and toks[i + 2][1] == "{":
                body_params.setdefault(i + 2, set()).add(v)
            else:
                d2 = 0
                j = i + 2
                while j < n:
                    v2 = toks[j][1]
                    if d2 == 0 and v2 in (",", ";", ")", "]", "}"):
                        break
                    if v2 in ("(", "[", "{", "${"):
                        d2 += 1
                    elif v2 in (")", "]", "}"):
                        d2 -= 1
                    j += 1
                arrow_exprs[i + 2] = (j, {v})
            i += 1
            continue
        if v == "(":
            cp = match_paren(i)
            if cp + 1 < n and toks[cp + 1][1] == "=>":
                ps = set()
                collect_pattern(i + 1, (")",), ps)
                if cp + 2 < n and toks[cp + 2][1] == "{":
                    body_params.setdefault(cp + 2, set()).update(ps)
                else:
                    d2 = 0
                    j = cp + 2
                    while j < n:
                        v2 = toks[j][1]
                        if d2 == 0 and v2 in (",", ";", ")", "]", "}"):
                            break
                        if v2 in ("(", "[", "{", "${"):
                            d2 += 1
                        elif v2 in (")", "]", "}"):
                            d2 -= 1
                        j += 1
                    arrow_exprs[cp + 2] = (j, ps)
            elif i > 0 and is_method_name(i - 1) and cp + 1 < n and toks[cp + 1][1] == "{":
                prev2 = toks[i - 2][1] if i >= 2 else ""
                if prev2 not in ("if", "while", "for", "switch", "with", "catch"):
                    ps = set()
                    collect_pattern(i + 1, (")",), ps)
                    body_params.setdefault(cp + 1, set()).update(ps)
            i += 1
            continue
        i += 1

    param_spans: list[tuple[int, int]] = []
    for idx, (_, v, _) in enumerate(toks):
        if v != "(":
            continue
        cp = match_paren(idx)
        is_fn = (
            (idx > 0 and toks[idx - 1][1] in ("function", "catch"))
            or (idx > 1 and toks[idx - 2][1] == "function")
        )
        is_arrow = cp + 1 < n and toks[cp + 1][1] == "=>"
        is_method = (
            idx > 0
            and is_method_name(idx - 1)
            and cp + 1 < n
            and toks[cp + 1][1] == "{"
            and (idx < 2 or toks[idx - 2][1] not in ("if", "while", "for", "switch", "with", "catch"))
        )
        if is_fn or is_arrow or is_method:
            param_spans.append((idx, cp))

    suspects: list[tuple[int, str]] = []
    brace_stack = [-1]
    active_arrows: list[tuple[int, set[str]]] = []
    in_import = False
    in_export_from = False
    span_idx = 0

    for idx, (k, v, ln) in enumerate(toks):
        active_arrows = [a for a in active_arrows if idx < a[0]]
        if idx in arrow_exprs:
            active_arrows.append(arrow_exprs[idx])
        while span_idx < len(param_spans) and param_spans[span_idx][1] < idx:
            span_idx += 1
        if k == "kw" and v == "import":
            in_import = True
        if in_import:
            if v == ";" or (k == "str" and idx > 0 and toks[idx - 1][1] == "from"):
                in_import = False
            continue
        if k == "kw" and v == "export" and idx + 1 < n and toks[idx + 1][1] in ("*", "{"):
            j = idx + 1
            while j < n and toks[j][1] not in (";", "=", "(", "from") and j - idx < 40:
                j += 1
            if j < n and toks[j][1] == "from" and toks[j - 1][1] not in (".", "?."):
                in_export_from = True
        if in_export_from:
            if v == ";" or (k == "str" and idx > 0 and toks[idx - 1][1] == "from"):
                in_export_from = False
            continue
        if v == "{":
            brace_stack.append(idx)
            continue
        if v == "${":
            brace_stack.append(brace_stack[-1])
            continue
        if v == "}":
            if len(brace_stack) > 1:
                brace_stack.pop()
            continue
        if k != "id":
            continue
        if span_idx < len(param_spans) and param_spans[span_idx][0] <= idx <= param_spans[span_idx][1]:
            continue
        prev = toks[idx - 1] if idx > 0 else ("", "", 0)
        nxt = toks[idx + 1] if idx + 1 < n else ("", "", 0)
        if prev[1] in (".", "?."):
            continue
        if prev[1] in ("as", "break", "continue") or nxt[1] in ("as", "=>"):
            continue
        if nxt[1] == ":" and prev[1] != "?":
            continue
        if nxt[1] == "(" and prev[1] in ("{", ",", ";", "}", "async", "static", "get", "set"):
            cp = match_paren(idx + 1)
            if cp + 1 < n and toks[cp + 1][1] == "{":
                continue
        if any(v in scope_decls.get(s, ()) for s in brace_stack) or any(v in a[1] for a in active_arrows):
            continue
        suspects.append((ln, v))
    return suspects


@pytest.mark.skipif(not NODE_BIN, reason="node unavailable")
def test_all_prod_js_files_parse_and_link_as_esm() -> None:
    """Every production .js file under app/ (excl legacy/vendor/tests) must parse and link cleanly as ESM."""
    files = [str(p) for p in _prod_js_files()]
    assert files, "expected production .js files under app/"
    proc = subprocess.run(
        [NODE_BIN, "--experimental-vm-modules", "--input-type=module", "-e", _NODE_CHECK_SCRIPT],
        input=json.dumps({"appDir": str(APP_DIR), "files": files}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert proc.returncode == 0, f"node ESM syntax/link check failed: {proc.stderr}"
    errors = json.loads(proc.stdout)
    assert errors == [], f"ESM syntax/link errors found: {errors}"


def test_all_prod_js_files_have_no_undeclared_identifiers() -> None:
    """No production .js file under app/ may reference undeclared variables."""
    files = _prod_js_files()
    assert files, "expected production .js files under app/"
    bad: dict[str, list[str]] = {}
    for p in files:
        hits = _find_undeclared(p.read_text(encoding="utf-8"))
        if hits:
            rel = p.relative_to(ROOT).as_posix()
            bad[rel] = [f"L{ln}:{name}" for ln, name in hits]
    assert bad == {}, f"Undeclared identifiers found in production JS: {bad}"


def test_fe_no_dom_collection_mutation() -> None:
    """Guard against real-browser HTMLCollection/NodeList mutations (e.g. el.children.length = 0)."""
    import re

    pats = (
        ("readonly_length_assign", re.compile(r"\b(?:children|childNodes|classList|attributes|options|rows|cells)\s*\.\s*length\s*=(?!=)")),
        ("readonly_prop_assign", re.compile(r"\.(?:children|childNodes|classList|dataset|attributes)\s*=(?!=)")),
        ("collection_array_method", re.compile(r"\.(?:children|childNodes)\s*\.\s*(?:forEach|map|filter|find|some|every|reduce|push|pop|splice|slice|indexOf)\s*\(")),
        ("classlist_array_method", re.compile(r"\.classList\s*\.\s*(?:map|filter|push|pop|splice|indexOf)\s*\(")),
    )
    bad: list[str] = []
    for base in (APP_DIR, ROOT / "themes"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.js")):
            if "vendor" in p.parts or "tests" in p.parts:
                continue
            rel = p.relative_to(ROOT).as_posix()
            for idx, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                for kind, pat in pats:
                    if pat.search(ln):
                        if kind == "readonly_length_assign" and "Array.isArray(" in ln:
                            continue
                        bad.append(f"{rel}:{idx} [{kind}]: {ln.strip()[:120]}")
    assert bad == [], "DOM collection mutations fail in real browsers:\n" + "\n".join(bad)


def _find_eager_tdz(code: str) -> list[tuple[int, str, int]]:
    """Detect `const`/`let`/`class` bindings referenced eagerly in the same function activation before initialization."""
    toks = _tokenize_js(code)
    n = len(toks)

    def match_paren(open_idx: int) -> int:
        depth, j = 1, open_idx + 1
        while j < n and depth > 0:
            depth += (toks[j][1] == "(") - (toks[j][1] == ")")
            j += 1
        return j - 1

    def match_brace(open_idx: int) -> int:
        depth, j = 1, open_idx + 1
        while j < n and depth > 0:
            depth += (toks[j][1] in ("{", "${")) - (toks[j][1] == "}")
            j += 1
        return j - 1

    def collect_pat(idx: int, stop: tuple[str, ...]) -> tuple[int, list[tuple[str, int, int]]]:
        out: list[tuple[str, int, int]] = []
        depth = 0
        while idx < n:
            k, v, ln = toks[idx]
            if depth == 0 and v in stop:
                break
            if v in ("(", "[", "{"):
                depth += 1
                idx += 1
                continue
            if v in (")", "]", "}"):
                depth -= 1
                if depth < 0:
                    break
                idx += 1
                continue
            if k == "id":
                if idx + 1 < n and toks[idx + 1][1] == ":":
                    idx += 2
                    continue
                out.append((v, idx, ln))
                idx += 1
                if idx < n and toks[idx][1] == "=":
                    d2, idx = 0, idx + 1
                    while idx < n:
                        v2 = toks[idx][1]
                        if d2 == 0 and (v2 in (",", ")", "]", "}") or v2 in stop):
                            break
                        d2 += (v2 in ("(", "[", "{", "${")) - (v2 in (")", "]", "}"))
                        idx += 1
                continue
            idx += 1
        return idx, out

    fn_spans: list[tuple[int, int]] = []
    for_spans: list[tuple[int, int, set[str]]] = []
    tdz_decls: dict[int, dict[str, tuple[int, int]]] = {}
    hoisted_decls: dict[int, set[str]] = {-1: set(_BROWSER_GLOBALS)}
    lhs_idxs: set[int] = set()
    bstack = [-1]
    i = 0

    def end_of_stmt(start_idx: int) -> int:
        k_ = start_idx
        d_s = 0
        while k_ < n:
            tv = toks[k_][1]
            if d_s == 0 and tv in (";", "}"):
                return k_
            if tv in ("(", "[", "{", "${"):
                d_s += 1
            elif tv in (")", "]", "}"):
                d_s -= 1
                if d_s == 0 and tv == "}":
                    return k_
            k_ += 1
        return n - 1

    while i < n:
        k, v, ln = toks[i]
        cur = bstack[-1]
        if v == "{":
            bstack.append(i)
            i += 1
            continue
        if v == "${":
            bstack.append(cur)
            i += 1
            continue
        if v == "}":
            if len(bstack) > 1:
                bstack.pop()
            i += 1
            continue
        if k == "kw" and v == "import" and (i + 1 >= n or toks[i + 1][1] != "("):
            j = i + 1
            while j < n and not (toks[j][0] == "kw" and toks[j][1] == "from") and toks[j][1] != ";":
                if toks[j][0] == "id":
                    if j + 2 < n and toks[j + 1][1] == "as":
                        hoisted_decls.setdefault(cur, set()).add(toks[j + 2][1])
                        j += 3
                        continue
                    hoisted_decls.setdefault(cur, set()).add(toks[j][1])
                j += 1
            i = j
            continue
        if k == "kw" and v in ("const", "let", "var"):
            is_tdz = v in ("const", "let")
            in_for_hdr = i > 0 and toks[i - 1][1] == "("
            for_scope: int | None = None
            cp_for = -1
            if in_for_hdr and is_tdz:
                cp_for = match_paren(i - 1)
                if cp_for + 1 < n and toks[cp_for + 1][1] == "{":
                    for_scope = cp_for + 1
            j = i + 1
            for_names: set[str] = set()
            while j < n:
                j, items = collect_pat(j, (",", ";", "=", "in", "of", ")"))
                end_init = j
                if j < n and toks[j][1] == "=":
                    d2, j = 0, j + 1
                    while j < n:
                        v2 = toks[j][1]
                        if d2 == 0 and v2 in (",", ";", ")"):
                            break
                        d2 += (v2 in ("(", "[", "{", "${")) - (v2 in (")", "]", "}"))
                        j += 1
                    end_init = j
                for nm, nidx, nln in items:
                    lhs_idxs.add(nidx)
                    if not is_tdz:
                        hoisted_decls.setdefault(cur, set()).add(nm)
                    elif in_for_hdr:
                        for_names.add(nm)
                        if for_scope is not None:
                            tdz_decls.setdefault(for_scope, {})[nm] = (nln, end_init)
                    else:
                        tdz_decls.setdefault(cur, {}).setdefault(nm, (nln, end_init))
                if j < n and toks[j][1] == ",":
                    j += 1
                    continue
                break
            if in_for_hdr and is_tdz and for_scope is None and cp_for >= 0 and for_names:
                for_spans.append((cp_for + 1, end_of_stmt(cp_for + 1), for_names))
            i += 1
            continue
        if k == "kw" and v == "class":
            if i + 1 < n and toks[i + 1][0] == "id":
                nm = toks[i + 1][1]
                lhs_idxs.add(i + 1)
                j = i + 2
                while j < n and toks[j][1] != "{":
                    j += 1
                end_cls = match_brace(j) if j < n else j
                tdz_decls.setdefault(cur, {}).setdefault(nm, (ln, end_cls))
            i += 1
            continue
        if k == "kw" and v == "function":
            j = i + 2 if i + 1 < n and toks[i + 1][1] == "*" else i + 1
            ps: set[str] = set()
            if j < n and toks[j][0] == "id":
                hoisted_decls.setdefault(cur, set()).add(toks[j][1])
                ps.add(toks[j][1])
                j += 1
            if j < n and toks[j][1] == "(":
                cp = match_paren(j)
                _, pi = collect_pat(j + 1, (")",))
                ps.update(x[0] for x in pi)
                if cp + 1 < n and toks[cp + 1][1] == "{":
                    cb = match_brace(cp + 1)
                    fn_spans.append((j, cb))
                    hoisted_decls.setdefault(cp + 1, set()).update(ps)
            i += 1
            continue
        if k == "id" and i + 1 < n and toks[i + 1][1] == "=>":
            if i + 2 < n and toks[i + 2][1] == "{":
                cb = match_brace(i + 2)
                fn_spans.append((i, cb))
                hoisted_decls.setdefault(i + 2, set()).add(v)
            else:
                d2, j = 0, i + 2
                while j < n:
                    v2 = toks[j][1]
                    if d2 == 0 and v2 in (",", ";", ")", "]", "}"):
                        break
                    d2 += (v2 in ("(", "[", "{", "${")) - (v2 in (")", "]", "}"))
                    j += 1
                fn_spans.append((i, j - 1))
            i += 1
            continue
        if v == "(":
            cp = match_paren(i)
            if cp + 1 < n and toks[cp + 1][1] == "=>":
                _, pi = collect_pat(i + 1, (")",))
                ps = {x[0] for x in pi}
                if cp + 2 < n and toks[cp + 2][1] == "{":
                    cb = match_brace(cp + 2)
                    fn_spans.append((i, cb))
                    hoisted_decls.setdefault(cp + 2, set()).update(ps)
                else:
                    d2, j = 0, cp + 2
                    while j < n:
                        v2 = toks[j][1]
                        if d2 == 0 and v2 in (",", ";", ")", "]", "}"):
                            break
                        d2 += (v2 in ("(", "[", "{", "${")) - (v2 in (")", "]", "}"))
                        j += 1
                    fn_spans.append((i, j - 1))
            elif (
                i > 0
                and (toks[i - 1][0] == "id" or (toks[i - 1][0] == "kw" and toks[i - 1][1] in _CONTEXTUAL_METHOD_KW))
                and cp + 1 < n
                and toks[cp + 1][1] == "{"
            ):
                prev2 = toks[i - 2][1] if i >= 2 else ""
                if prev2 not in ("if", "while", "for", "switch", "with", "catch", "=>", "="):
                    _, pi = collect_pat(i + 1, (")",))
                    cb = match_brace(cp + 1)
                    fn_spans.append((i, cb))
                    hoisted_decls.setdefault(cp + 1, set()).update(x[0] for x in pi)
        i += 1

    fn_spans.sort(key=lambda x: (x[0], -(x[1] - x[0])))

    def inner_fn(idx: int) -> tuple[int, int]:
        best = (-1, n + 1)
        for a, b in fn_spans:
            if a <= idx <= b and (b - a) < (best[1] - best[0]):
                best = (a, b)
            elif a > idx:
                break
        return best

    hits: list[tuple[int, str, int]] = []
    bstack = [-1]
    in_imp = False
    for idx, (k, v, ln) in enumerate(toks):
        if k == "kw" and v == "import" and (idx + 1 >= n or toks[idx + 1][1] != "("):
            in_imp = True
        if in_imp:
            if v == ";" or (k == "str" and idx > 0 and toks[idx - 1][1] == "from"):
                in_imp = False
            continue
        if v == "{":
            bstack.append(idx)
            continue
        if v == "${":
            bstack.append(bstack[-1])
            continue
        if v == "}":
            if len(bstack) > 1:
                bstack.pop()
            continue
        if k != "id" or idx in lhs_idxs:
            continue
        pv = toks[idx - 1][1] if idx > 0 else ""
        nx = toks[idx + 1][1] if idx + 1 < n else ""
        if pv in (".", "?.", "function", "class", "as", "break", "continue") or nx in ("as", "=>") or (nx == ":" and pv != "?"):
            continue
        if any(a <= idx <= b and v in fns for a, b, fns in for_spans):
            continue
        for s in reversed(bstack):
            if v in hoisted_decls.get(s, ()):
                break
            if v in tdz_decls.get(s, {}):
                decl_ln, ready_idx = tdz_decls[s][v]
                if idx < ready_idx and inner_fn(idx) == inner_fn(s if s >= 0 else 0):
                    hits.append((ln, v, decl_ln))
                break
    return hits


def test_all_prod_js_files_have_no_eager_tdz_references() -> None:
    """Guard against Temporal Dead Zone (`ReferenceError: Cannot access 'X' before initialization`), e.g. passing `const fn` by value before its declaration."""
    sample_bug = "export function mk() {\n  const ctl = init({ onRestore: restoreCp });\n  const restoreCp = () => 1;\n  return ctl;\n}\n"
    assert _find_eager_tdz(sample_bug) == [(2, "restoreCp", 3)]

    bad: dict[str, list[str]] = {}
    for p in _prod_js_files():
        hits = _find_eager_tdz(p.read_text(encoding="utf-8"))
        if hits:
            rel = p.relative_to(ROOT).as_posix()
            bad[rel] = [f"L{ln}:{nm}(declared@L{dln})" for ln, nm, dln in hits]
    assert bad == {}, f"Temporal Dead Zone (TDZ) references found in production JS: {bad}"
