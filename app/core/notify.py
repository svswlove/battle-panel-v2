"""预警推送通道（全系统唯一 QQ 推送通道，异步、去重、回执可核）。"""
from __future__ import annotations

import contextlib, json, logging, os, queue, re, sys, threading, time, urllib.error, urllib.request
from pathlib import Path
from typing import Any

from app.core import paths
from app.core._file_io import atomic_write_json_file

logger = logging.getLogger("panel_v2.notify")

IN_TEST: bool = "pytest" in sys.modules or os.environ.get("PANEL_V2_NOTIFY_ORIGIN") == "test"
ORIGIN: str = "test" if IN_TEST else "panel"
_OUT_BASE: Path = (paths.OUT_DIR / "_tests") if IN_TEST else paths.OUT_DIR

CONFIG_FILE, HEALTH_FILE, DEDUP_FILE = _OUT_BASE / "notify.json", _OUT_BASE / "notify_health.json", _OUT_BASE / "notify_dedup.json"
LOG_FILE, RECEIPT_FILE = _OUT_BASE / "logs" / "notify.jsonl", _OUT_BASE / "notify_receipts.json"
RECEIPT_KEEP, TOKEN_URL, API_BASE = 200, "https://bots.qq.com/app/getAppAccessToken", "https://api.sgroup.qq.com"
HTTP_TIMEOUT, TOKEN_TTL, TOKEN_EARLY, DEDUP_WINDOW, QUEUE_MAX, LOG_MAX_BYTES = 10.0, 7200, 300, 300.0, 200, 2 * 1024 * 1024

HANA_HOME: Path = Path(os.environ.get("HANA_HOME", Path.home() / ".hanako"))
HANA_AGENT: str = os.environ.get("PANEL_V2_QQ_AGENT", "zero-one")
HANA_CONFIG: Path = HANA_HOME / "agents" / HANA_AGENT / "config.yaml"
HANA_CONFIG_FALLBACK: Path = HANA_HOME / "agents" / "hanako" / "config.yaml"

_q: "queue.Queue[dict[str, Any]]" = queue.Queue(maxsize=QUEUE_MAX)
_sender: threading.Thread | None = None
_sender_lock, _dedup_lock, _state_lock, _cfg_lock, _receipt_lock = (threading.Lock() for _ in range(5))
_dedup: dict[str, float] = {}
_token: dict[str, Any] = {"token": None, "expires": 0.0}
_stats = {"sent": 0, "failed": 0, "dropped": 0}
_cfg_cache: tuple[tuple[Any, ...], dict[str, Any]] | None = None
_receipts: dict[str, dict[str, Any]] = {}


def _file_sig(p: Path) -> tuple[str, int, int]:
    try:
        st = p.stat()
        return (str(p), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return (str(p), -1, -1)


def _stats_inc(key: str, delta: int = 1) -> None:
    with _state_lock:
        _stats[key] = int(_stats.get(key) or 0) + delta


def _read_yaml_qq(path: Path) -> dict[str, Any]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    out: dict[str, Any] = {}
    qq_indent: int | None = None
    for raw in lines:
        if not (stripped := raw.strip()) or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        if qq_indent is None:
            if stripped == "qq:":
                qq_indent = indent
            continue
        if indent <= qq_indent:
            break
        if (m := re.match(r"^([A-Za-z_]\w*):\s*(.*?)\s*$", stripped)) and m.group(1) in ("appID", "appSecret", "owner"):
            val = m.group(2).strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("\"", "'"):
                val = val[1:-1]
            out[m.group(1)] = val.split(" #")[0].strip()
    return out


def load_config() -> dict[str, Any]:
    global _cfg_cache
    sig = (_file_sig(CONFIG_FILE), _file_sig(HANA_CONFIG), _file_sig(HANA_CONFIG_FALLBACK))
    with _cfg_lock:
        if _cfg_cache is not None and _cfg_cache[0] == sig:
            return dict(_cfg_cache[1])

    cfg: dict[str, Any] = {"enabled": False, "app_id": "", "client_secret": "", "openid": "", "source": "none"}
    with contextlib.suppress(OSError, ValueError):
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(qq := raw.get("qq"), dict):
            cfg.update({"enabled": bool(qq.get("enabled")), "app_id": str(qq.get("app_id") or ""), "client_secret": str(qq.get("client_secret") or ""), "openid": str(qq.get("openid") or ""), "source": "notify.json"})
    if not (cfg["app_id"] and cfg["client_secret"] and cfg["openid"]):
        for path in (HANA_CONFIG, HANA_CONFIG_FALLBACK):
            host = _read_yaml_qq(path)
            if host.get("appID") and host.get("appSecret") and host.get("owner"):
                cfg.update({"app_id": host["appID"], "client_secret": host["appSecret"], "openid": host["owner"], "source": "hana:" + path.parent.name, "enabled": True})
                break
    with _cfg_lock:
        _cfg_cache = (sig, dict(cfg))
    return cfg


def _configured(cfg: dict[str, Any] | None = None) -> bool:
    c = cfg or load_config()
    return bool(c.get("app_id") and c.get("client_secret") and c.get("openid"))


def _env_disabled() -> bool:
    return os.environ.get("PANEL_V2_NOTIFY_DISABLE", "0") == "1"


def _http_json(url: str, payload: dict[str, Any] | None, headers: dict[str, str]) -> tuple[int, str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def _access_token(cfg: dict[str, Any]) -> str:
    with _state_lock:
        if _token["token"] and time.time() < _token["expires"] - TOKEN_EARLY:
            return _token["token"]
    status, body = _http_json(TOKEN_URL, {"appId": cfg["app_id"], "clientSecret": cfg["client_secret"]}, {"Content-Type": "application/json"})
    if status != 200:
        raise RuntimeError("QQ token 获取失败 [%s]: %s" % (status, body[:160]))
    data = json.loads(body)
    if not (token := data.get("access_token")):
        raise RuntimeError("QQ token 响应缺 access_token")
    with _state_lock:
        _token["token"], _token["expires"] = token, time.time() + int(data.get("expires_in") or TOKEN_TTL)
    return token


def send_qq(title: str, body: str) -> dict[str, Any]:
    if _env_disabled():
        raise RuntimeError("notify disabled by PANEL_V2_NOTIFY_DISABLE")
    cfg = load_config()
    if not _configured(cfg):
        raise RuntimeError("QQ 通道未配置（notify.json 或 Hana bridge.qq 均缺）")
    md = ("**%s**\n\n%s" % (title.strip(), body.strip())).strip()
    status, resp = _http_json(
        "%s/v2/users/%s/messages" % (API_BASE, cfg["openid"]),
        {"content": " ", "msg_type": 2, "markdown": {"content": md}},
        {"Authorization": "QQBot %s" % _access_token(cfg), "Content-Type": "application/json"},
    )
    if status != 200:
        raise RuntimeError("QQ 发送失败 [%s]: %s" % (status, resp[:160]))
    try:
        data = json.loads(resp) if resp.strip() else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {"msg_id": str(data.get("id") or ""), "msg_ts": str(data.get("timestamp") or "")}


def _record_health(ok: bool, err: Any = None, info: dict[str, Any] | None = None) -> None:
    with contextlib.suppress(Exception):
        with _state_lock:
            try:
                h = json.loads(HEALTH_FILE.read_text(encoding="utf-8"))
                if not isinstance(h, dict):
                    h = {}
            except (OSError, ValueError):
                h = {}
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            h.update({"updated_at": now, "origin": ORIGIN})
            if ok:
                h.update({"last_ok_ts": now, "consecutive_fails": 0, "last_error": None})
                if info and info.get("msg_id"):
                    h["last_msg_id"], h["last_msg_ts"] = info["msg_id"], info.get("msg_ts") or now
            else:
                h.update({"last_fail_ts": now, "consecutive_fails": int(h.get("consecutive_fails") or 0) + 1, "last_error": str(err)[:200]})
            atomic_write_json_file(HEALTH_FILE, {**h, **_stats}, indent=None)


def _append_log(item: dict[str, Any], error: str | None = None, result: dict[str, Any] | None = None) -> None:
    with contextlib.suppress(OSError):
        with _state_lock:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(OSError):
                if LOG_FILE.is_file() and LOG_FILE.stat().st_size > LOG_MAX_BYTES:
                    tail = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-500:]
                    LOG_FILE.write_text("\n".join(tail) + ("\n" if tail else ""), encoding="utf-8")
            rec = {**item, "origin": ORIGIN}
            if error:
                rec.update({"status": "failed", "error": error[:200]})
            else:
                res = result or {}
                msg_id = str(res.get("msg_id") or "")
                rec.update({"status": "confirmed" if msg_id else "sent", "msg_id": msg_id or None, "msg_ts": res.get("msg_ts") or None})
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _save_receipts() -> None:
    with contextlib.suppress(OSError):
        with _receipt_lock:
            doc = dict(list(_receipts.items())[-RECEIPT_KEEP:])
        atomic_write_json_file(RECEIPT_FILE, doc, indent=None)


def _load_receipts() -> None:
    with contextlib.suppress(OSError, ValueError):
        if isinstance(doc := json.loads(RECEIPT_FILE.read_text(encoding="utf-8")), dict):
            with _receipt_lock:
                _receipts.update({str(k): v for k, v in doc.items() if isinstance(v, dict)})


def _record_receipt(key: str | None, rec: dict[str, Any]) -> None:
    if not key:
        return
    with _receipt_lock:
        _receipts[str(key)] = rec
        while len(_receipts) > RECEIPT_KEEP:
            _receipts.pop(next(iter(_receipts)))
    _save_receipts()


def receipt(key: str) -> dict[str, Any] | None:
    with _receipt_lock:
        rec = _receipts.get(str(key))
    return dict(rec) if isinstance(rec, dict) else None


def read_health() -> dict[str, Any] | None:
    try:
        return h if isinstance(h := json.loads(HEALTH_FILE.read_text(encoding="utf-8")), dict) else None
    except (OSError, ValueError):
        return None


def status() -> dict[str, Any]:
    cfg, h = load_config(), read_health() or {}
    with _state_lock:
        st = dict(_stats)
    return {
        "ok": True, "channel": "qq", "enabled": bool(cfg.get("enabled")),
        "configured": _configured(cfg), "source": cfg.get("source"), "queued": _q.qsize(), **st,
        "last_ok_ts": h.get("last_ok_ts"), "last_fail_ts": h.get("last_fail_ts"),
        "consecutive_fails": h.get("consecutive_fails", 0), "last_error": h.get("last_error"),
        "last_msg_id": h.get("last_msg_id"), "last_msg_ts": h.get("last_msg_ts"), "origin": h.get("origin"),
    }


def _prune_dedup(now: float) -> None:
    for k in [k for k, ts in _dedup.items() if now - ts >= DEDUP_WINDOW]:
        _dedup.pop(k, None)


def enqueue(event: str, title: str, body: str = "", *, dedup_key: str | None = None, level: str = "info") -> dict[str, Any]:
    cfg = load_config()
    if _env_disabled():
        return {"ok": False, "reason": "disabled_env"}
    if not cfg.get("enabled") or not _configured(cfg):
        return {"ok": False, "reason": "disabled"}
    key, now = dedup_key or ("%s:%s" % (event, title)), time.time()
    with _dedup_lock:
        if (last := _dedup.get(key)) is not None and now - last < DEDUP_WINDOW:
            return {"ok": False, "reason": "dedup"}
        _dedup[key] = now
        _prune_dedup(now)
    item = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "level": level, "event": event, "title": title, "body": body, "key": key}
    try:
        _q.put_nowait(item)
    except queue.Full:
        with contextlib.suppress(queue.Empty):
            _q.get_nowait()
        _stats_inc("dropped")
        try:
            _q.put_nowait(item)
        except queue.Full:
            return {"ok": False, "reason": "queue_full"}
    start()
    return {"ok": True, "queued": _q.qsize(), "key": key}


def _worker() -> None:
    while True:
        item = _q.get()
        now_s = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            res = send_qq(item["title"], item["body"]) or {}
            msg_id = str(res.get("msg_id") or "")
            _stats_inc("sent")
            _record_health(True, info=res)
            _record_receipt(item.get("key"), {"status": "confirmed" if msg_id else "sent", "msg_id": msg_id or None, "msg_ts": res.get("msg_ts") or None, "sent_at": now_s, "origin": ORIGIN})
            _append_log(item, result=res)
        except Exception as exc:  # noqa: BLE001
            _stats_inc("failed")
            _record_health(False, exc)
            _record_receipt(item.get("key"), {"status": "failed", "msg_id": None, "msg_ts": None, "sent_at": now_s, "error": str(exc)[:200], "origin": ORIGIN})
            _append_log(item, str(exc))
            logger.warning("notify 发送失败: %s", exc)
        finally:
            _q.task_done()


def start() -> None:
    global _sender
    with _sender_lock:
        if _sender is not None and _sender.is_alive():
            return
        _sender = threading.Thread(target=_worker, daemon=True, name="panel-notify")
        _sender.start()


def test_send() -> dict[str, Any]:
    title = "【测试】面板推送往返核验"
    body = "这是一条来自作战面板 v2 的**测试消息**，用于核验送达回执（msg_id）。收到即代表通道通，无需处理。（%s）" % time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        res = send_qq(title, body) or {}
    except Exception as exc:  # noqa: BLE001
        _stats_inc("failed")
        _record_health(False, exc)
        return {"ok": False, "detail": str(exc)[:300]}
    _stats_inc("sent")
    _record_health(True, info=res)
    _append_log({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "level": "info", "event": "NOTIFY_TEST", "title": title, "body": body, "key": "test"}, result=res)
    msg_id = str(res.get("msg_id") or "")
    return {"ok": True, "status": "confirmed" if msg_id else "sent", "msg_id": msg_id or None, "msg_ts": res.get("msg_ts") or None, "origin": ORIGIN}


def recent(n: int = 50) -> list[dict[str, Any]]:
    try:
        lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in lines[-max(1, min(500, int(n))):]:
        with contextlib.suppress(ValueError):
            out.append(json.loads(line))
    return list(reversed(out))


_load_receipts()
