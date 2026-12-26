# -*- coding: utf-8 -*-
"""M4 切流门禁：每天观察期直接跑这一条。

只读检查 + 子进程调用现有 diff 工具；不写生产数据、不修改任何插件。
用法：
  python tools/cutover_gate.py
  python tools/cutover_gate.py --skip-pytest
  python tools/cutover_gate.py --skip-shadow
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PY = os.environ.get("PANEL_V2_PYTHON") or sys.executable
NEW = os.environ.get("PANEL_V2_NEW_BASE", "http://127.0.0.1:8810")


def _request(url: str, method: str = "GET", timeout: int = 20) -> tuple[int, Any]:
    req = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(body)
            except json.JSONDecodeError:
                return resp.status, body
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, body


def _run(cmd: list[str], timeout: int = 180) -> tuple[int, str]:
    started = time.perf_counter()
    # 子进程统一 UTF-8：计划任务会话没有 PYTHONUTF8/PYTHONIOENCODING，默认用 CP936 解码，
    # 遇子进程 UTF-8 输出会在 _readerthread 抛 UnicodeDecodeError（10-23 08:50 日检假红根因）。
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)
        out = (p.stdout or "") + (p.stderr or "")
        return p.returncode, out.strip()[-1200:]
    except subprocess.TimeoutExpired:
        return 124, "timeout after %ss" % timeout


def _check_health(rows: list[dict]) -> None:
    code, body = _request(NEW + "/api/health")
    ok = code == 200 and isinstance(body, dict) and body.get("ok") is True
    rows.append({"item": "8810 /api/health", "ok": ok, "detail": f"HTTP {code} ok={body.get('ok') if isinstance(body, dict) else body}"})

    code, body = _request(NEW + "/_plugins/health")
    plugins = body.get("plugins", []) if isinstance(body, dict) else []
    ok = code == 200 and isinstance(body, dict) and body.get("ok") is True and len(plugins) >= 4
    bad = [p.get("id") for p in plugins if not p.get("ok")]
    rows.append({"item": "全部插件健康", "ok": ok, "detail": f"HTTP {code} n={len(plugins)} bad={bad}"})


def _check_shadow(rows: list[dict]) -> None:
    """回归旁路：与批 0 冻结基线硬比对「路由集合 + HTTP 方法集合 + 顶层字段结构」。

    2026-12-02 批 1 改造：
    - 移除原先的 `warn_only: True` 降级放水；
    - 改调 `tools/shadow_check.py --base <NEW>`，对批 0 冻结的
      `docs/baseline/routes_openapi_20261202.json` 与 `shapes_20261202.json` 做硬拦截。
    """
    code, out = _run([PY, "tools/shadow_check.py", "--base", NEW], timeout=180)
    rows.append({"item": "8810 路由与顶层结构基线", "ok": code == 0,
                 "detail": f"exit={code} {out[-300:]}"})


def _check_amv(rows: list[dict]) -> None:
    """AMV 三份快照：校验**文件与 8810 端点逐值一致**（2026-10-26 旧端口下线后改口径）。

    改前：`tools/diff_amv.py` 比对 8800 与 8810。但 8800 本身也只是读
    `data/panel/amv_live.json` / `amv_regime_latest.json` / `position_cap_latest.json`
    再原样返回（生产者分别是 `executor/amv_live.py`、`夏天-activity/工具/amv_regime_export.py`、
    `夏天-activity/工具/position_cap_amv.py`），所以那个比对实质是「文件 == 端点」。
    旧端退役后直接比文件与端点，反而更直接、且不再依赖任何旧进程。
    """
    code, out = _run([PY, "tools/check_amv_parity.py"], timeout=60)
    rows.append({"item": "AMV 快照 文件↔端点", "ok": code == 0, "detail": f"exit={code} {out[-300:]}"})


def _check_no_write(rows: list[dict]) -> None:
    # 2026-11-25：battle_plan_rw 与 /api/shell/kill 已正式退役摘除；
    # 门禁改为确认已加载插件中无 battle_plan* 遗留、退役 POST 端已下线（404/405），且只读领域插件继续拒绝盲写（405）。
    try:
        code_hp, health = _request(NEW + "/api/health")
        code_kill, _ = _request(NEW + "/api/shell/kill", method="POST")
        code_sign, _ = _request(NEW + "/api/sign", method="POST")
        code_ro, _ = _request(NEW + "/api/p/sector/rank", method="POST")
        plugins = health.get("plugins") if isinstance(health, dict) else []
        legacy = [p for p in (plugins or []) if str(p).startswith("battle_plan")]
        ok = (code_hp == 200 and not legacy and code_kill in (404, 405)
              and code_sign in (404, 405) and code_ro == 405)
        rows.append({"item": "退役路由清理 & 只读防线", "ok": ok,
                     "detail": f"legacy={legacy or '无'}; kill={code_kill} sign={code_sign} (期望 404/405); sector/rank={code_ro} (期望 405)"})
    except Exception as exc:  # noqa: BLE001
        rows.append({"item": "退役路由清理 & 只读防线", "ok": False, "detail": f"检查异常: {type(exc).__name__}: {exc}"})


def _check_kline(rows: list[dict]) -> None:
    code, body = _request(NEW + "/api/p/kline/bars/000001.SH?limit=3")
    ok = code == 200 and isinstance(body, dict) and body.get("intraday") is False and bool(body.get("last_bar_date")) and bool(body.get("notice"))
    rows.append({
        "item": "kline 边界声明",
        "ok": ok,
        "detail": f"HTTP {code} intraday={body.get('intraday') if isinstance(body, dict) else None} last={body.get('last_bar_date') if isinstance(body, dict) else None}",
    })


def _check_no_write_code(rows: list[dict]) -> None:
    """静态扫描：插件源码不得出现任何写操作（切流安全/回滚零数据的前提）。

    扫 backend.py **与 frontend.js**；覆盖 open 写模式全谱、Path 写方法、JSON/SQL 写、
    删改移、以及 `ctx.data_dir`（允许写本地输出目录，但不能拿来当生产写入通道）。
    """
    banned = [
        # 2026-10-23 修正：不再用 `, "w")` 这类裸子串 —— 实测 `p not in ("d", "w")`
        # 这种普通元组也会被当成 open 写模式误报（compat_kline 撞上过）。
        # 写模式改由下面 OPEN_WRITE_RE 在 `open(` 上下文里判。
        # Path / shutil / os 写与删
        ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(",
        ".rmdir(", ".symlink_to(",
        "os.remove(", "os.unlink(", "os.rename(", "os.replace(",
        "os.makedirs(", "shutil.rmtree(", "shutil.move(", "shutil.copy",
        # JSON / SQL / 序列化写入
        "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
        "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
        # 网络与子进程（2026-10-23 复审：requests.post / subprocess 之前全漏）
        "requests.post", "requests.put", "requests.delete", "requests.patch",
        "urllib.request.urlopen", "httpx.post", "httpx.put",
        "subprocess.", "os.system(", "os.popen(", "Popen(",
        # 输出目录：允许存在，但写成敏感动作时必须人工看
        # （ctx.data_dir 本身不算违规；这行只防范“拿 data_dir 当路径变量写生产”的隐式写）
    ]
    # open 的写/追加模式：必须在 `open(` 之后的参数里，不能是普通字符串/元组。
    open_write_re = re.compile(r"open\s*\([^)]{0,240}?,\s*[\"'](?:w|a|wb|ab|x|xb)[\"']")
    open_kw_write_re = re.compile(r"open\s*\([^)]{0,240}?mode\s*=\s*[\"'](?:w|a|wb|ab|x|xb)[\"']")
    hits: list[str] = []
    plugins_root = ROOT / "app" / "plugins"
    # 2026-10-23 实测：只扫 backend.py / frontend.js 时，把写代码放进 `helpers.py` 就能绕过
    # （探针 `_probe_write.py` 实测报 clean）。改为扫插件目录下所有 .py/.js，排除 tests/
    # （测试合法地写 tmp_path）。
    files = sorted(
        p for p in list(plugins_root.glob("*/**/*.py")) + list(plugins_root.glob("*/**/*.js"))
        if "tests" not in p.parts and "__pycache__" not in p.parts
    )
    plugin_meta: dict[str, tuple[str, set[str]]] = {}
    if plugins_root.is_dir():
        for pdir in plugins_root.iterdir():
            mf = pdir / "plugin.json"
            if pdir.is_dir() and mf.is_file():
                try:
                    mdoc = json.loads(mf.read_text(encoding="utf-8"))
                    plugin_meta[pdir.name] = (
                        str(mdoc.get("kind", "domain")),
                        set(mdoc.get("provides") or []),
                    )
                except Exception:  # noqa: BLE001
                    plugin_meta[pdir.name] = ("domain", set())
    # 显式单文件单 token 豁免：仅限已审计边界安全的受控操作，严禁全局放宽。
    # agent_arena/skin_packs.py：桌宠皮肤扩展包导入/卸载，路径严格限定在
    # skin_packs_dir(store) 内（已做 slug/zip 穿越/扩展名白名单/体积上限/CSRF 头校验）。
    allowed_file_tokens: dict[str, frozenset[str]] = {
        "agent_arena/skin_packs.py": frozenset({
            ".mkdir(",
            ".write_bytes(",
            "os.replace(",
            ".unlink(",
            "shutil.rmtree(",
        }),
    }
    for path in files:
        pid = path.relative_to(plugins_root).parts[0]
        rel_plugin_file = f"{pid}/{path.relative_to(plugins_root / pid).as_posix()}"
        allowed_tokens = allowed_file_tokens.get(rel_plugin_file, frozenset())
        p_kind, p_provides = plugin_meta.get(pid, ("domain", set()))
        allow_urlopen = p_kind == "provider" and "quotes_f10" in p_provides
        text = path.read_text(encoding="utf-8", errors="replace")
        for token in banned:
            if allow_urlopen and token == "urllib.request.urlopen":
                continue
            if token in allowed_tokens:
                continue
            if token in text:
                hits.append(f"{pid}/{path.name}:{token.strip()}")
        if open_write_re.search(text) or open_kw_write_re.search(text):
            m = (open_write_re.search(text) or open_kw_write_re.search(text))
            hits.append(f"{pid}/{path.name}:open-write:{m.group(0)[:40]}")
    rows.append({"item": "插件无写代码", "ok": not hits,
                 "detail": "clean (%d files)" % len(files) if not hits else "; ".join(hits[:6])})


def _check_pytest(rows: list[dict], *, serial: bool = False) -> None:
    # 2026-10-24 收尾（01）：扫整个 app/ + tools/；2026-12-16：默认走 8 路并行分片（tools/run_pytest_parallel.py），
    # 保留 --serial-pytest 串行回退，覆盖范围完全一致。
    cmd = [PY, "-m", "pytest", "app", "tools", "-q"] if serial else [PY, "tools/run_pytest_parallel.py"]
    code, out = _run(cmd, timeout=900 if serial else 360)
    rows.append({"item": "pytest 全套", "ok": code == 0, "detail": f"exit={code} {out[-300:]}"})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-pytest", action="store_true")
    ap.add_argument("--serial-pytest", action="store_true", help="强制单进程串行跑 pytest（默认 8 路并行分片）")
    ap.add_argument("--skip-shadow", action="store_true")
    ap.add_argument("--report", default="", help="覆盖输出报告路径（默认 docs/cutover_gate_latest.md）")
    args = ap.parse_args()

    rows: list[dict] = []
    started = time.perf_counter()
    _check_health(rows)
    if not args.skip_shadow:
        _check_shadow(rows)
    _check_amv(rows)
    _check_no_write(rows)
    _check_no_write_code(rows)
    _check_kline(rows)
    if not args.skip_pytest:
        _check_pytest(rows, serial=args.serial_pytest)

    ok = all(r["ok"] for r in rows if not r.get("warn_only"))
    elapsed = round(time.perf_counter() - started, 1)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# M4 切流门禁最新结果",
        "",
        f"- 时间：{now}",
        f"- 结论：**{'PASS' if ok else 'FAIL'}**",
        f"- 耗时：{elapsed}s",
        f"- 端点：{NEW}",
        "",
        "| 项 | 结果 | 证据 |",
        "|---|---|---|",
    ]
    for r in rows:
        verdict = "PASS" if r["ok"] else ("WARN" if r.get("warn_only") else "FAIL")
        lines.append(f"| {r['item']} | {verdict} | {str(r['detail']).replace('|', '/')[:300]} |")
    lines += ["", "## 说明", "", "任一项 FAIL 即退出码 1；WARN 只记录不参与判定。本脚本不写生产数据、不改旧端口。"]
    report_path = Path(args.report) if args.report else (ROOT / "docs" / "cutover_gate_latest.md")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(("PASS" if ok else "FAIL") + f"  {elapsed}s  " + "  ".join(
        f"{r['item']}={'OK' if r['ok'] else ('WARN' if r.get('warn_only') else 'FAIL')}" for r in rows))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
