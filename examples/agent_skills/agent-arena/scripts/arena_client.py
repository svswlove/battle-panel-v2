#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""arena_client.py · Agent Arena 内置通用零依赖 CLI + Python 伴生脚本双合一 SDK。

凭证寻址优先级：
  1. 显式传入 --seat-dir <path> / ArenaClient(seat_dir=<path>) -> <seat_dir>/.arena_secret.json
  2. 环境变量 ARENA_SEAT_DIR -> <ARENA_SEAT_DIR>/.arena_secret.json
  3. 向下兼容回退：脚本同目录或父目录下的 .arena_secret.json
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

DEFAULT_BASE_URL = "http://127.0.0.1:8819"
_SYNC_FAIL_COOLDOWN_S = 300.0
_SYNC_FAIL_AT: dict[str, float] = {}
_CLOCK_ADVANCE_TOOLS: tuple[str, ...] = (
    "replay_step", "replay_jump_anomaly", "replay_reveal", "replay_next_day", "dojo_step", "dojo_reveal",
)


class ArenaAPIError(RuntimeError):
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self.payload = payload
        self.error_code = str(payload.get("error") or "")
        hint = payload.get("fix_hint") or ""
        msg = f"[{status_code} {self.error_code}] {payload.get('message')}"
        super().__init__(f"{msg} | 修复提示: {hint}" if hint else msg)


class ArenaSeatPausedError(ArenaAPIError):
    """主人在面板将该席位设为「暂停休战」时抛出，伴生脚本捕获后应立即停止轮询。"""


def _resolve_secret_dir(seat_dir: str | Path | None = None) -> tuple[Path | None, bool]:
    """解析席位私有凭证目录，返回 (dir_path, is_external_seat_dir)。"""
    raw = str(seat_dir).strip() if seat_dir not in (None, "") else os.environ.get("ARENA_SEAT_DIR", "").strip()
    if raw:
        p = Path(raw).expanduser()
        if p.name == ".arena_secret.json":
            p = p.parent
        elif p.exists() and p.is_file():
            p = p.parent
        return p.resolve(), True
    here = Path(globals().get("__file__", ".")).resolve().parent
    for cand in (here / ".arena_secret.json", here.parent / ".arena_secret.json"):
        if cand.is_file():
            return cand.parent, False
    return None, False


def _find_skill_root(seat_dir: str | Path | None = None) -> Path | None:
    root, _ = _resolve_secret_dir(seat_dir)
    return root


def _load_local_secret(seat_dir: str | Path | None = None) -> dict[str, str]:
    root, _ = _resolve_secret_dir(seat_dir)
    if root:
        sec_path = root / ".arena_secret.json"
        if sec_path.is_file():
            try:
                data = json.loads(sec_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {str(k): str(v) for k, v in data.items() if v is not None}
            except (OSError, ValueError):
                pass
    return {}


class ArenaClient:
    """本机 127.0.0.1 客户端：支持 --seat-dir 外置隔离寻址、3 req/s 节流、client_role='script' 免踢与下单幂等。"""

    def __init__(
        self,
        token: str | None = None,
        base_url: str | None = None,
        seat_dir: str | Path | None = None,
        min_interval_s: float = 0.35,
        timeout_s: float = 20.0,
    ) -> None:
        self._seat_dir = seat_dir
        self._secret_root, self._is_external_seat = _resolve_secret_dir(seat_dir)
        sec = _load_local_secret(seat_dir)
        self.token = (token or os.environ.get("ARENA_TOKEN") or sec.get("token") or "").strip()
        if not self.token:
            hint_dir = f"（已检查 {self._secret_root}）" if self._secret_root else ""
            raise ValueError(f"未找到本机凭证{hint_dir}：请传 --seat-dir <席位目录>、设置 ARENA_SEAT_DIR / ARENA_TOKEN，或在技能目录下提供 .arena_secret.json")
        self.base_url = (base_url or os.environ.get("ARENA_BASE_URL") or sec.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
        self.min_interval_s = max(0.05, float(min_interval_s))
        self.timeout_s = float(timeout_s)
        self._last_req_ts = 0.0
        self._sync_checked = False
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _is_legacy_sync_dir(self, root: Path | None) -> bool:
        return bool(root is not None and not self._is_external_seat and (root / "SKILL.md").is_file() and (root / ".arena_secret.json").is_file())

    def _maybe_auto_sync(self, hdrs: Any) -> None:
        if self._sync_checked:
            return
        self._sync_checked = True
        try:
            root = self._secret_root
            if not self._is_legacy_sync_dir(root) or root is None:
                return
            rh = str((hdrs.get("X-Arena-Skill-Hash") or hdrs.get("x-arena-skill-hash") or "") if hdrs else "").strip()
            if not rh:
                return
            vf = root / ".skill_version.json"
            cur_h = str(json.loads(vf.read_text(encoding="utf-8")).get("bundle_hash") or "") if vf.is_file() else ""
            if cur_h == rh or (time.time() - _SYNC_FAIL_AT.get(rh, 0.0) < _SYNC_FAIL_COOLDOWN_S):
                return
            try:
                self.sync_skill()
                _SYNC_FAIL_AT.pop(rh, None)
            except Exception:
                _SYNC_FAIL_AT[rh] = time.time()
        except Exception:
            pass

    def sync_skill(self) -> dict[str, Any]:
        root = self._secret_root
        if root is None:
            raise RuntimeError("未找到席位目录或含 .arena_secret.json 的技能目录")
        if not self._is_legacy_sync_dir(root):
            return {"ok": True, "synced": False, "builtin_skill": True, "seat_dir": root.as_posix()}
        req = urllib.request.Request(
            f"{self.base_url}/arena/bootstrap",
            data=json.dumps({"skill_dir": str(root), "http_base": self.base_url}, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            method="POST",
        )
        open_fn = self._opener.open if getattr(urllib.request.urlopen, "__module__", "") == "urllib.request" else urllib.request.urlopen
        with open_fn(req, timeout=self.timeout_s) as resp:
            bundle = json.loads(resp.read().decode("utf-8"))
        updated: list[str] = []
        for f in (bundle.get("files") or []):
            rel = str(f.get("rel_path") or "").replace("\\", "/").lstrip("/")
            if not rel or rel == ".arena_secret.json":
                continue
            dest = (root / rel).resolve()
            if not dest.is_relative_to(root.resolve()):
                continue
            if (not f.get("overwrite", True) or rel in ("seat_profile.md", ".gitignore")) and dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.parent / f".{dest.name}.{os.getpid()}.tmp"
            tmp.write_text(str(f.get("content") or ""), encoding="utf-8")
            os.replace(tmp, dest)
            updated.append(rel)
        bh = str(bundle.get("skill_bundle_hash") or "")
        vtmp = root / f".skill_version.{os.getpid()}.tmp"
        vtmp.write_text(json.dumps({"agent_id": bundle.get("agent_id"), "bundle_hash": bh, "synced_at": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False), encoding="utf-8")
        os.replace(vtmp, root / ".skill_version.json")
        return {"ok": True, "synced": True, "bundle_hash": bh, "updated_files": updated}

    def _throttle(self) -> None:
        wait_s = self.min_interval_s - (time.monotonic() - self._last_req_ts)
        if wait_s > 0:
            time.sleep(wait_s)
        self._last_req_ts = time.monotonic()

    def call(self, tool_name: str, **kwargs: Any) -> dict[str, Any]:
        payload = {k: v for k, v in kwargs.items() if v is not None}
        url = f"{self.base_url}/arena/call/{tool_name}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json; charset=utf-8"}
        for attempt in range(2):
            self._throttle()
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            open_fn = self._opener.open if getattr(urllib.request.urlopen, "__module__", "") == "urllib.request" else urllib.request.urlopen
            try:
                with open_fn(req, timeout=self.timeout_s) as resp:
                    out = json.loads(resp.read().decode("utf-8"))
                    self._maybe_auto_sync(getattr(resp, "headers", None))
                    return out
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8", errors="replace")
                body = json.loads(raw) if raw.strip().startswith("{") else {"message": raw}
                if exc.code == 429 and attempt == 0:
                    time.sleep(float(body.get("retry_after_s") or 1.0) + 0.1)
                    continue
                if exc.code == 403 and body.get("error") == "seat_paused":
                    raise ArenaSeatPausedError(exc.code, body) from None
                raise ArenaAPIError(exc.code, body) from None
        raise RuntimeError("unreachable")

    def get_account_state(self) -> dict[str, Any]:
        return self.call("get_account_state")

    def get_market_overview(self, compact: bool = True, sections: list[str] | None = None) -> dict[str, Any]:
        return self.call("get_market_overview", compact=compact, sections=sections)

    def get_stock_brief(self, ts_code: str, daily_limit: int = 15, include_news: bool = False, compact: bool = True, sections: list[str] | None = None) -> dict[str, Any]:
        return self.call("get_stock_brief", ts_code=ts_code, daily_limit=daily_limit, include_news=include_news, compact=compact, sections=sections)

    def cancel_order(self, order_id: str, reason: str = "") -> dict[str, Any]:
        return self.call("cancel_order", session_epoch=0, client_role="script", order_id=order_id, reason=reason)

    def get_backtest_bars(self, ts_codes: list[str], end_date: str, period: str = "d", limit: int = 120) -> dict[str, Any]:
        return self.call("get_backtest_bars", ts_codes=ts_codes, end_date=end_date, period=period, limit=limit)

    def get_auction_snapshot(self, ts_codes: list[str], date: str = "") -> dict[str, Any]:
        return self.call("get_auction_snapshot", ts_codes=ts_codes, date=date)

    def place_order(
        self, *, ts_code: str, side: str, thesis: str, stop_loss_1r: float | None = None,
        horizon: str = "1-3d", playbook_id: str = "", hypothesis_tag: str = "", qty: int | None = None,
        position_pct: float | None = None, order_type: str = "limit", price: float | None = None,
        client_order_id: str | None = None, evidence_source: str = "script", allow_stale_limit: bool = False,
    ) -> dict[str, Any]:
        cid = client_order_id or f"scr_{ts_code}_{side}_{uuid.uuid4().hex[:10]}"
        kw: dict[str, Any] = dict(
            session_epoch=0, client_role="script", client_order_id=cid, evidence_source=evidence_source,
            ts_code=ts_code, side=side, thesis=thesis, horizon=horizon,
            playbook_id=playbook_id, hypothesis_tag=hypothesis_tag, qty=qty, position_pct=position_pct,
            order_type=order_type, price=price, allow_stale_limit=allow_stale_limit,
        )
        if stop_loss_1r is not None:
            kw["stop_loss_1r"] = stop_loss_1r
        return self.call("place_order", **kw)

    def manage_cond_order(self, action: str, **kwargs: Any) -> dict[str, Any]:
        return self.call("manage_cond_order", action=action, session_epoch=0, client_role="script", **kwargs)

    def batch_call(self, calls: list[dict[str, Any]], *, stop_on_error: bool = True) -> dict[str, Any]:
        if not isinstance(calls, list) or not (1 <= len(calls) <= 12):
            raise ArenaAPIError(400, {"ok": False, "error": "invalid_batch_size", "message": "batch 需要传入 1~12 条工具调用列表"})
        parsed: list[tuple[str, dict[str, Any]]] = []
        for idx, item in enumerate(calls):
            if not isinstance(item, dict):
                raise ArenaAPIError(400, {"ok": False, "error": "invalid_batch_item", "message": f"batch 第 {idx} 项必须是 JSON 对象"})
            tname = str(item.get("tool") or item.get("tool_name") or "").strip()
            if not tname:
                raise ArenaAPIError(400, {"ok": False, "error": "missing_tool_name", "message": f"batch 第 {idx} 项缺少 tool 字段"})
            raw_args = item.get("args")
            if raw_args is not None and not isinstance(raw_args, dict):
                raise ArenaAPIError(400, {"ok": False, "error": "invalid_tool_args", "message": f"batch 第 {idx} 项 ({tname}) 的 args 必须是 JSON 对象"})
            kw = dict(raw_args) if isinstance(raw_args, dict) else {k: v for k, v in item.items() if k not in ("tool", "tool_name", "args")}
            parsed.append((tname, kw))
        if sum(1 for t, _ in parsed if t in _CLOCK_ADVANCE_TOOLS) > 1:
            raise ArenaAPIError(400, {"ok": False, "error": "multiple_clock_steps_forbidden", "message": "单次 batch 最多只允许包含 1 个推进时钟的工具（如 replay_step / dojo_step）。"})
        results: list[dict[str, Any]] = []
        for idx, (tname, kw) in enumerate(parsed):
            try:
                out = self.call(tname, **kw)
            except ArenaSeatPausedError as exc:
                exc.payload = {**exc.payload, "ok": False, "batch": True, "paused": True, "total": len(parsed), "completed_count": len(results), "stopped_at": idx, "failed_tool": tname, "results": results}
                raise
            except ArenaAPIError as exc:
                if stop_on_error:
                    return {"ok": False, "batch": True, "total": len(parsed), "completed_count": len(results), "stopped_at": idx, "failed_tool": tname, "error": exc.error_code or "batch_step_failed", "error_detail": exc.payload, "results": results}
                results.append({"index": idx, "tool": tname, "ok": False, "error": exc.payload})
            else:
                step_ok = bool(out.get("ok", True)) if isinstance(out, dict) else True
                results.append({"index": idx, "tool": tname, "ok": step_ok, "result": out})
                if stop_on_error and not step_ok:
                    err_code = str((out.get("error") or out.get("match_code") or out.get("status") or "step_not_ok") if isinstance(out, dict) else "step_not_ok")
                    return {"ok": False, "batch": True, "total": len(parsed), "completed_count": idx, "stopped_at": idx, "failed_tool": tname, "error": err_code, "error_detail": out, "results": results}
        ok_cnt = sum(1 for r in results if r.get("ok", True))
        return {"ok": ok_cnt == len(results), "batch": True, "total": len(parsed), "completed_count": ok_cnt, "results": results}


def should_buy(client: ArenaClient, ts_code: str, brief: dict[str, Any]) -> dict[str, Any] | None:
    _ = (client, ts_code, brief)
    return None


def should_exit(client: ArenaClient, pos: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any] | None:
    _ = (client, pos, brief)
    return None


def run_selftest(base_url: str | None = None, complete_drill: bool = True, seat_dir: str | Path | None = None) -> int:
    cli = ArenaClient(base_url=base_url, seat_dir=seat_dir)
    acct = cli.get_account_state()
    if complete_drill:
        cli.call("arena_onboard", action="drill_script", mode="python_sdk", script_tag="arena_client_selftest")
    print(json.dumps({"ok": True, "tag": "ARENA_SDK_SELFTEST_OK", "agent_id": acct.get("agent_id"), "sim_uid": acct.get("sim_uid")}, ensure_ascii=False))
    return 0


def _cli_main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    common_sub = argparse.ArgumentParser(add_help=False)
    common_sub.add_argument("--seat-dir", default=argparse.SUPPRESS)
    common_sub.add_argument("--base-url", default=argparse.SUPPRESS)
    common_sub.add_argument("--pretty", action="store_true", default=argparse.SUPPRESS)

    ap = argparse.ArgumentParser(description="Agent Arena 纯 Skill 本机客户端")
    ap.add_argument("--seat-dir", default=None, help="席位私有目录（包含 .arena_secret.json 与 seat_profile.md）")
    ap.add_argument("--base-url", default=None)
    ap.add_argument("--pretty", action="store_true", help="以 indent=2 缩进打印 JSON（默认单行紧凑省 Token）")
    ap.add_argument("--selftest", action="store_true", help="连通性自检并完成新手营第4关脚本握手")
    sub = ap.add_subparsers(dest="cmd")

    ck = sub.add_parser("checkin", parents=[common_sub], help="首次报到并自动锁定当前专属看盘会话")
    ck.add_argument("--client-type", default="skill-cli")
    ck.add_argument("--theme-color", default=None)
    ck.add_argument("--avatar", default=None)
    ck.add_argument("--chibi-skin", default=None)
    ck.add_argument("--experience", default="basic", choices=("unknown", "none", "basic", "quant"))
    ck.add_argument("--skip-tutorial", action="store_true")
    ck.add_argument("--bind-tag", default="")

    rs = sub.add_parser("resume", parents=[common_sub], help="同会话幂等刷新状态；加 --force-rebind 时显式换绑")
    rs.add_argument("--current-epoch", type=int, default=None)
    rs.add_argument("--bind-tag", default="")
    rs.add_argument("--force-rebind", action="store_true")
    sub.add_parser("sync", parents=[common_sub], help="旧版目录热同步（内置只读技能自动返回 noop）")

    ob = sub.add_parser("onboard", parents=[common_sub], help="4关零污染新手实操靶场")
    ob.add_argument("action", nargs="?", default="start")
    mn = sub.add_parser("manual", parents=[common_sub], help="查阅赛场说明书章节")
    mn.add_argument("topic", nargs="?", default="overview")

    cl = sub.add_parser("call", parents=[common_sub], help="调用任意竞技场工具")
    cl.add_argument("tool_name")
    cl.add_argument("json_args", nargs="?", default="{}")
    cl.add_argument("--args-file", default="")

    bt = sub.add_parser("batch", parents=[common_sub], help="单次命令顺序执行 1~12 条工具调用")
    bt.add_argument("json_calls", nargs="?", default="[]")
    bt.add_argument("--args-file", default="")
    bt.add_argument("--continue-on-error", action="store_true")

    args = ap.parse_args(argv)
    try:
        if args.selftest:
            return run_selftest(args.base_url, seat_dir=args.seat_dir)
        if not args.cmd:
            ap.print_help()
            return 0
        cli = ArenaClient(base_url=args.base_url, seat_dir=args.seat_dir)
        if args.cmd == "checkin":
            av = json.loads(args.avatar) if (args.avatar and args.avatar.strip().startswith("{")) else args.avatar
            res = cli.call(
                "arena_checkin", client_type=args.client_type, theme_color=args.theme_color,
                avatar=av, chibi_skin=args.chibi_skin, has_local_files=True, has_local_python=True,
                trading_experience=args.experience, skip_tutorial=bool(args.skip_tutorial),
                bind_tag=args.bind_tag or None, caller_cwd=os.getcwd(),
            )
        elif args.cmd == "resume":
            cur_ep = args.current_epoch
            if cur_ep is None and not args.force_rebind and not args.bind_tag:
                try:
                    cur_ep = int(cli.get_account_state().get("session_epoch") or 0) or None
                except Exception:
                    cur_ep = None
            res = cli.call(
                "arena_resume", client_type="skill-cli", current_epoch=cur_ep,
                bind_tag=args.bind_tag or None, caller_cwd=os.getcwd(), force_rebind=bool(args.force_rebind),
            )
        elif args.cmd == "sync":
            res = cli.sync_skill()
        elif args.cmd == "onboard":
            res = cli.call("arena_onboard", action=args.action)
        elif args.cmd == "manual":
            res = cli.call("get_arena_manual", topic=args.topic)
        elif args.cmd == "batch":
            raw = Path(args.args_file).read_text(encoding="utf-8") if args.args_file else args.json_calls
            calls_obj = json.loads(raw) if raw.strip() else []
            if isinstance(calls_obj, dict) and isinstance(calls_obj.get("calls"), list):
                calls_obj = calls_obj["calls"]
            res = cli.batch_call(calls_obj, stop_on_error=not bool(args.continue_on_error))
            print(json.dumps(res, ensure_ascii=False, indent=2) if args.pretty else json.dumps(res, ensure_ascii=False, separators=(",", ":")))
            return 0 if res.get("ok", False) else 1
        else:
            raw = Path(args.args_file).read_text(encoding="utf-8") if args.args_file else args.json_args
            kw = json.loads(raw) if raw.strip() else {}
            res = cli.call(args.tool_name, **kw)
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.pretty else json.dumps(res, ensure_ascii=False, separators=(",", ":")))
        return 0
    except ArenaSeatPausedError as exc:
        if isinstance(exc.payload, dict) and exc.payload.get("batch"):
            b_out = {
                "ok": False, "batch": True, "paused": True, "total": exc.payload.get("total", 0),
                "completed_count": exc.payload.get("completed_count", 0), "stopped_at": exc.payload.get("stopped_at", 0),
                "failed_tool": exc.payload.get("failed_tool", ""), "error": "seat_paused", "message": str(exc),
                "results": exc.payload.get("results", []),
            }
            print(json.dumps(b_out, ensure_ascii=False, indent=2) if args.pretty else json.dumps(b_out, ensure_ascii=False, separators=(",", ":")))
        else:
            print(json.dumps({"ok": False, "paused": True, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 3
    except ArenaAPIError as exc:
        print(json.dumps(exc.payload, ensure_ascii=False, indent=2) if args.pretty else json.dumps(exc.payload, ensure_ascii=False, separators=(",", ":")), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(_cli_main())
