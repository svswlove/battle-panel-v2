# -*- coding: utf-8 -*-
"""cond_watch_v2.py · 独立条件单评估进程（面板关闭仍推送，5s 盘中 / 60s 盘外）。"""
from __future__ import annotations

import argparse, json, logging, os, signal, sys, threading, time, urllib.request
from datetime import datetime, time as _dtime
from pathlib import Path
from typing import Any, Callable, Dict, Optional

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.core import paths, quotes as quotes_mod  # noqa: E402
from app.core.notify import enqueue  # noqa: E402
from app.plugins.paper import service as paper_service, state  # noqa: E402
from app.plugins.paper.orders import COND_TYPES  # noqa: E402

paper_service.bind_runtime(quotes=quotes_mod)
logger = logging.getLogger("panel_v2.cond_watch")

POLL_INTERVAL_S, IDLE_INTERVAL_S, HEARTBEAT_MAX_AGE_S = 5, 60, 30.0
HEARTBEAT_FILE: Path = paths.OUT_DIR / "cond_watch_heartbeat.json"
PANEL_HEARTBEAT_FILE: Path = paths.OUT_DIR / "panel_heartbeat.json"
PANEL_HEALTH_URL, PANEL_PROBE_TIMEOUT_S = "http://127.0.0.1:8810/api/health", 1.0
_MORNING, _AFTERNOON = (_dtime(9, 30), _dtime(11, 30)), (_dtime(13, 0), _dtime(15, 0))
_STOP, _DAILY_LEVELS_LOCK = threading.Event(), threading.Lock()
_BUY_FNS: Dict[str, Any] = {}
_DAILY_LEVELS_CACHE: Dict[tuple, Dict[str, float]] = {}
_SVC: Dict[str, Any] = {"svc": None}


def write_heartbeat(ok: bool = True, round_ms: int = 0, *, rounds: int = 0,
                    skipped: Optional[str] = None, last_error: Optional[str] = None,
                    state_name: str = "running", path: Optional[Any] = None) -> bool:
    target = Path(path or HEARTBEAT_FILE)
    doc = {
        "ts": int(time.time() * 1000) / 1000.0, "pid": os.getpid(), "ok": bool(ok),
        "round_ms": int(round_ms or 0), "rounds": int(rounds or 0), "skipped": skipped,
        "last_error": str(last_error)[:300] if last_error else None,
        "state": state_name, "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    tmp = target.parent / f"{target.name}.{os.getpid()}.tmp"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        for _ in range(3):
            try:
                os.replace(tmp, target)
                return True
            except OSError:
                time.sleep(0.02)
    except OSError:
        pass
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return False


def read_heartbeat(path: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    try:
        raw = json.loads(Path(path or HEARTBEAT_FILE).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except (OSError, ValueError):
        return None


def heartbeat_fresh(hb: Optional[Dict[str, Any]], now: Optional[float] = None,
                    max_age: float = HEARTBEAT_MAX_AGE_S) -> bool:
    if not isinstance(hb, dict) or not hb.get("ok"):
        return False
    try:
        ts = float(hb.get("ts") or 0)
    except (TypeError, ValueError):
        return False
    return 0.0 <= ((time.time() if now is None else float(now)) - ts) < float(max_age)


def is_trading_day(day: Any) -> bool:
    engine_dir = str(paths.WS / "engine")
    inserted = engine_dir not in sys.path
    if inserted:
        sys.path.append(engine_dir)
    try:
        from common.trading_calendar import is_trading_day as _cal  # noqa: PLC0415
        return bool(_cal(day))
    except Exception:  # noqa: BLE001
        return getattr(day, "weekday", lambda: 7)() < 5
    finally:
        if inserted:
            sys.path[:] = [p for p in sys.path if p != engine_dir]


def in_session(now: Optional[datetime] = None) -> bool:
    n = now or datetime.now()
    if n.weekday() >= 5 or not is_trading_day(n.date()):
        return False
    t = n.time()
    return (_MORNING[0] <= t <= _MORNING[1]) or (_AFTERNOON[0] <= t <= _AFTERNOON[1])


def panel_online(timeout: float = PANEL_PROBE_TIMEOUT_S) -> bool:
    if heartbeat_fresh(read_heartbeat(PANEL_HEARTBEAT_FILE)):
        return True
    try:
        with urllib.request.urlopen(PANEL_HEALTH_URL, timeout=timeout) as resp:
            return 200 <= int(getattr(resp, "status", 0)) < 300
    except Exception:  # noqa: BLE001
        return False


def _today8() -> str:
    return time.strftime("%Y%m%d")


def _fmt_px(v: Any) -> str:
    try:
        f = float(v)
        return f"{f:.2f}" if f == f else "-"
    except (TypeError, ValueError):
        return "-"


def _pending_codes(svc) -> list[str]:
    return [
        str(code) for r in (svc.list_orders() or [])
        if isinstance(r, dict) and str(r.get("status")) in ("REPORTED", "PARTIAL")
        and str(r.get("source")) in ("manual", "conditional") and (code := r.get("ts_code") or r.get("code"))
    ]


def push_triggers(triggered: list[Dict[str, Any]]) -> int:
    sent = 0
    for c in triggered or []:
        if not isinstance(c, dict):
            continue
        cid, code, name = str(c.get("cond_id") or ""), str(c.get("code") or ""), str(c.get("name") or "").strip()
        spec = COND_TYPES.get(str(c.get("type"))) or {}
        label = str(spec.get("label") or c.get("type") or "条件单")
        trig, last, status = c.get("trigger") or {}, c.get("trigger_price"), str(c.get("status") or "")
        side_cn = "卖出" if str(c.get("side") or spec.get("side") or "").upper() == "SELL" else "买入"
        body = (f"条件单 {cid} · {label}\n触发价 {_fmt_px(trig.get('price'))} / 当时价 {_fmt_px(last)}\n"
                f"{side_cn} {int(c.get('triggered_qty') or c.get('qty') or 0)} 股 · 委托 {c.get('order_id') or '-'}")
        if status and status != "TRIGGERED":
            body += f"\n状态 {status}：{str(c.get('reason') or '')[:120]}"
        try:
            res = enqueue("COND_TRIGGERED", f"条件单触发 · {name or code} {code}", body,
                          dedup_key=f"{cid}:{_today8()}:{_fmt_px(last)}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("推送入队异常（已忽略）：%s", exc)
            continue
        if isinstance(res, dict) and res.get("ok"):
            sent += 1
        else:
            logger.info("推送未入队：%s（%s）", cid, (res or {}).get("reason"))
    return sent


def _buy_fns():
    if _BUY_FNS:
        return _BUY_FNS
    buy = str(paths.WS / "buy_module")
    if buy not in sys.path:
        sys.path.insert(0, buy)
    from signals.common import calc_momentum_ks, zg_ma_lines  # noqa: PLC0415
    _BUY_FNS.update(calc_momentum_ks=calc_momentum_ks, zg_ma_lines=zg_ma_lines)
    return _BUY_FNS


def _daily_rows(code: str, count: int = 200):
    glb = quotes_mod.normalize(code)
    out = []
    for b in (quotes_mod.daily_bars(glb, count, adjust="qfq") or []) if glb else []:
        try:
            t = getattr(b, "time", None)
            out.append({
                "date": t.strftime("%Y%m%d") if hasattr(t, "strftime") else "",
                "open": float(getattr(b, "open")), "high": float(getattr(b, "high")),
                "low": float(getattr(b, "low")), "close": float(getattr(b, "close")),
                "volume": float(getattr(b, "volume_lots", 0) or 0),
            })
        except (TypeError, ValueError):
            continue
    return out


def enrich_levels(code: str, q: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(q, dict) or not q or all(k in q for k in ("yellow", "white", "ek_open", "ek_close")):
        return q
    today8, ck = time.strftime("%Y%m%d"), (time.strftime("%Y%m%d"), str(code or "").strip().upper())
    with _DAILY_LEVELS_LOCK:
        cached = _DAILY_LEVELS_CACHE.get(ck)
    if cached is not None:
        for k, v in cached.items():
            q.setdefault(k, v)
        return q
    computed: Dict[str, float] = {}
    try:
        rows = _daily_rows(code)
        if len(rows) >= 15:
            fns = _buy_fns()
            wy = fns["zg_ma_lines"]([r["close"] for r in rows]) or {}
            computed.update({k: float(wy[k]) for k in ("yellow", "white") if wy.get(k) is not None})
            mk = next((m for m in (fns["calc_momentum_ks"](rows, 20, 3) or []) if not m.get("broke_lower")), None)
            if mk:
                computed.update(ek_open=float(mk["open"]), ek_close=float(mk["close"]))
    except Exception:  # noqa: BLE001
        pass
    if computed:
        with _DAILY_LEVELS_LOCK:
            if any(k[0] != today8 for k in list(_DAILY_LEVELS_CACHE)[:8]) or len(_DAILY_LEVELS_CACHE) > 512:
                _DAILY_LEVELS_CACHE.clear()
            _DAILY_LEVELS_CACHE[ck] = computed
        for k, v in computed.items():
            q.setdefault(k, v)
    return q


def evaluate_once(*, svc=None, now: Optional[datetime] = None,
                  quote_fn: Optional[Callable[[str], Dict[str, Any]]] = None) -> Dict[str, Any]:
    st: Dict[str, Any] = {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"), "skipped": None,
        "conditions": 0, "pending": 0, "codes": 0, "quoted": 0, "triggered": 0, "pushed": 0, "error": None,
    }
    if not in_session(now or datetime.now()):
        st["skipped"] = "closed"
        return st
    try:
        svc = svc or get_service()
        conds, pend_codes = svc.list_conditions(status="ACTIVE") or [], _pending_codes(svc)
        codes = {str(c.get("code")) for c in conds if isinstance(c, dict) and c.get("code")} | set(pend_codes)
        st.update(conditions=len(conds), pending=len(pend_codes), codes=len(codes))
        if not codes:
            return st
        get_quote, quotes = quote_fn or quotes_mod.order_quote, {}
        for code in sorted(codes):
            try:
                q = enrich_levels(code, get_quote(code))
            except Exception:  # noqa: BLE001
                continue
            if isinstance(q, dict) and q:
                quotes[code] = q
        st["quoted"] = len(quotes)
        if not quotes:
            return st
        triggered = [c for c in ((svc.evaluate(quotes) or {}).get("triggered") or []) if isinstance(c, dict)]
        st.update(triggered=len(triggered), pushed=push_triggers(triggered))
        svc.match_pending(quotes)
    except Exception as exc:  # noqa: BLE001
        st["error"] = f"{type(exc).__name__}: {exc}"
    return st


def get_service():
    if _SVC["svc"] is None:
        _SVC["svc"] = paper_service.build_service()
    return _SVC["svc"]


def reset_service() -> None:
    _SVC["svc"] = None


def _pid_alive(pid: Any) -> bool:
    try:
        pid_i = int(pid)
        if pid_i <= 0:
            return False
        import ctypes  # noqa: PLC0415
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid_i)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:  # noqa: BLE001
        return False


def single_instance_guard(path: Optional[Any] = None) -> None:
    hb = read_heartbeat(path)
    old = (hb or {}).get("pid")
    if heartbeat_fresh(hb) and int(old or 0) != os.getpid() and _pid_alive(old):
        raise SystemExit(f"[cond_watch_v2] 已有实例在跑（pid={old}，心跳 {(hb or {}).get('updated_at')}），本进程退出")


def _audit(event: str, detail: str) -> None:
    try:
        state.audit(event, detail)
    except Exception:  # noqa: BLE001
        pass


def _install_signals() -> None:
    def _handler(signum, _frame):  # noqa: ANN001
        logger.info("收到信号 %s，准备退出", signum)
        _STOP.set()

    for name in ("SIGINT", "SIGTERM"):
        if (sig := getattr(signal, name, None)) is not None:
            try:
                signal.signal(sig, _handler)
            except (OSError, ValueError):
                pass


def run_forever(interval: int = POLL_INTERVAL_S, *, svc=None,
                quote_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
                stop: Optional[threading.Event] = None, heartbeat_path: Optional[Any] = None) -> int:
    stop, rounds, last_err = stop or _STOP, 0, None
    logger.info("启动：盘中 %ss/轮、盘外 %ss/轮；交易日 09:30–11:30 / 13:00–15:00 评估", max(1, int(interval)), IDLE_INTERVAL_S)
    logger.info("面板在线：%s（不影响本进程评估权）", panel_online())
    write_heartbeat(True, 0, rounds=0, state_name="starting", path=heartbeat_path)
    while not stop.is_set():
        write_heartbeat(True, 0, rounds=rounds, state_name="round", path=heartbeat_path)
        t0 = time.monotonic()
        try:
            st = evaluate_once(svc=svc, quote_fn=quote_fn)
        except Exception as exc:  # noqa: BLE001
            st = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "error": f"{type(exc).__name__}: {exc}"}
        ms, rounds = int(round((time.monotonic() - t0) * 1000)), rounds + 1
        err = st.get("error")
        last_err = err or last_err
        if err:
            _audit("cond_watch.round_error", err)
            logger.warning("第 %d 轮异常（下轮重试）：%s", rounds, err)
        write_heartbeat(not err, ms, rounds=rounds, skipped=st.get("skipped"), last_error=err, path=heartbeat_path)
        if st.get("triggered"):
            _audit("cond_watch.triggered", f"rounds={rounds} triggered={st['triggered']} pushed={st.get('pushed', 0)}")
        stop.wait(IDLE_INTERVAL_S if st.get("skipped") else max(1, int(interval)))
    write_heartbeat(False, 0, rounds=rounds, state_name="stopped", last_error=last_err or "graceful_stop", path=heartbeat_path)
    _audit("cond_watch.exit", f"rounds={rounds} graceful_stop")
    logger.info("已停止（共 %d 轮）；心跳已置 ok=false，面板接管", rounds)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="cond_watch_v2", description="面板 v2 条件单评估独立进程（面板关了也能推；盘中 5s/轮）")
    ap.add_argument("--once", action="store_true", help="单轮评估后退出（自检用，不写心跳）")
    ap.add_argument("--interval", type=int, default=POLL_INTERVAL_S, help=f"盘中轮询间隔秒（默认 {POLL_INTERVAL_S}）")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    paper_service.bind_runtime(quotes=quotes_mod)
    if args.once:
        st = evaluate_once()
        print("[cond_watch_v2] 单轮完成：" + json.dumps(st, ensure_ascii=False))
        return 0 if not st.get("error") else 1
    single_instance_guard()
    _install_signals()
    logger.info("账本目录：%s | 心跳文件：%s", state.get_paths().root, HEARTBEAT_FILE)
    return run_forever(interval=args.interval)


if __name__ == "__main__":
    sys.exit(main())
