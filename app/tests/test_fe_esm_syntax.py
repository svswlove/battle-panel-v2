# -*- coding: utf-8 -*-
"""Repo-wide ES Module syntax guard using Node vm.SourceTextModule.

Catches ES module parse errors (e.g. duplicate top-level identifier declarations
between `import` and `const`) that `node --check` as CommonJS/script misses.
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
import vm from 'vm';

const files = JSON.parse(fs.readFileSync(0, 'utf8'));
const errors = [];
for (const file of files) {
  const src = fs.readFileSync(file, 'utf8');
  try {
    new vm.SourceTextModule(src, { identifier: file });
  } catch (err) {
    errors.push({ file, error: err && err.message ? err.message : String(err) });
  }
}
process.stdout.write(JSON.stringify(errors));
""".strip()


@pytest.mark.skipif(not NODE_BIN, reason="node unavailable")
def test_all_prod_js_files_parse_as_esm() -> None:
    """Every production .js file under app/ (excl legacy/vendor/tests) must parse cleanly as ESM."""
    files = sorted(
        str(p)
        for p in APP_DIR.rglob("*.js")
        if p.is_file() and not any(part in _SKIP_PARTS for part in p.parts)
    )
    assert files, "expected production .js files under app/"
    proc = subprocess.run(
        [NODE_BIN, "--experimental-vm-modules", "--input-type=module", "-e", _NODE_CHECK_SCRIPT],
        input=json.dumps(files),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert proc.returncode == 0, f"node ESM syntax check failed: {proc.stderr}"
    errors = json.loads(proc.stdout)
    assert errors == [], f"ESM syntax errors found: {errors}"
