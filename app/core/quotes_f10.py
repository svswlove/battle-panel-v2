# -*- coding: utf-8 -*-
"""F10 HTTP 传输原语（7615 TQLEX）、B1 资金流/股东户数缓存与 THS 指数原生周线。"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from .paths import WS

logger = logging.getLogger(__name__)

F10_HTTP_TIMEOUT = 2.5
F10_ENDPOINTS = [
    ("http://49.232.135.168:7615/TQLEX", "static.tdx.com.cn", "static.tdx IPv4 直连"),
    ("http://static.tdx.com.cn:7615/TQLEX", "static.tdx.com.cn", "static.tdx 域名（兜底）"),
]
F10_PROBE_TTL = 900.0
F10_ENDPOINT_STATE = WS / "data" / "cache" / "f10_endpoint.json"
F10_PROBE_TIMEOUT = 2.0
F10_PROBE_PREFER_MS = 200.0
F10_B1_TTL = 300.0

_F10_LOCK = threading.RLock()
_F10_CLIENT: dict[str, Any] = {"cli": None}
_F10_HOSTS = ("static.tdx.com.cn", "hot.icfqs.com")
_F10_ENDPOINT: dict[str, Any] = {}

THS_INDEX_MCP_URL = "https://fuyao.aicubes.cn/mcp/a-share-index"
THS_INDEX_MCP_HOST = "fuyao.aicubes.cn"
THS_CFG_FILE = WS / "夏天-activity" / "工具" / "hithink_config.json"
THS_HTTP_TIMEOUT = 20.0


@contextlib.contextmanager
def _no_proxy_hosts(hosts: Any):
    """调用期间让 `hosts` 里的主机不走系统代理（F10 与 THS 共用）。"""
    with _F10_LOCK:
        saved = {k: os.environ.get(k) for k in ("no_proxy", "NO_PROXY")}
        cur = saved.get("no_proxy") or saved.get("NO_PROXY") or ""
        parts = [p.strip() for p in cur.split(",") if p.strip()]
        low = {p.lower() for p in parts}
        added = [h for h in hosts if str(h).lower() not in low]
        if added:
            merged = ",".join(parts + added)
            os.environ["no_proxy"] = merged
            os.environ["NO_PROXY"] = merged
        try:
            yield
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


@contextlib.contextmanager
def f10_no_proxy():
    """F10 调用期间让 7615 网关不走系统代理。"""
    with _no_proxy_hosts(_F10_HOSTS):
        yield


_f10_no_proxy = f10_no_proxy


def _f10_build_client(base_url: str, host: str) -> Any:
    """按 endpoint 建一个 F10Client；失败 → None。"""
    import app.core.quotes as _q  # noqa: PLC0415

    try:
        eltdx_dir = str(_q.ELTDX_DIR)
        if eltdx_dir not in sys.path:
            sys.path.insert(0, eltdx_dir)
        from eltdx import F10Client  # noqa: PLC0415

        kwargs: dict[str, Any] = {"timeout": F10_HTTP_TIMEOUT}
        if host:
            kwargs["headers"] = {"Host": host}
        return F10Client(base_url=base_url, **kwargs)
    except Exception:  # noqa: BLE001
        return None


def _f10_endpoint_load() -> dict[str, Any] | None:
    """从磁盘读上次的探测结果；TTL 内有效才返回。"""
    try:
        raw = json.loads(F10_ENDPOINT_STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(raw, dict) or not raw.get("base_url"):
        return None
    age = time.time() - float(raw.get("probed_at_epoch") or 0)
    if age < 0 or age >= F10_PROBE_TTL:
        return None
    raw["probed_at"] = time.monotonic() - age
    return raw


def _f10_endpoint_save(ep: dict[str, Any]) -> None:
    """探测结果落盘（失败不影响功能）。"""
    try:
        F10_ENDPOINT_STATE.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: v for k, v in ep.items() if k != "probed_at"}
        payload["probed_at_epoch"] = time.time()
        F10_ENDPOINT_STATE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        logger.debug("F10 endpoint 落盘失败", exc_info=True)


def _f10_probe_endpoints() -> dict[str, Any]:
    """逐个候选发一次轻量 valuation，按能取到值选最优 endpoint。"""
    import app.core.quotes as _q  # noqa: PLC0415

    results: list[tuple[int, str, str, float, str]] = []
    tried: list[str] = []
    for idx, (base_url, host, label) in enumerate(F10_ENDPOINTS):
        cli = _q._f10_build_client(base_url, host)
        if cli is None:
            tried.append("%s: client_unavailable" % label)
            continue
        t0 = time.monotonic()
        try:
            resp = cli.valuation("sh600519", req_id="200191")
            rows = list(getattr(resp, "rows", None) or ())
            ms = (time.monotonic() - t0) * 1000
            if not rows:
                tried.append("%s: empty" % label)
                continue
            tried.append("%s: %.0fms" % (label, ms))
            results.append((idx, base_url, host, ms, label))
        except Exception as exc:  # noqa: BLE001
            tried.append("%s: %s" % (label, type(exc).__name__))
            continue

    if not results:
        base_url, host, label = F10_ENDPOINTS[-1]
        best: dict[str, Any] = {
            "base_url": base_url, "host": host, "label": label,
            "probe_ms": None, "probed_at": time.monotonic(),
            "tried": tried, "degraded": True,
        }
    else:
        fastest = min(results, key=lambda r: r[3])
        pick = fastest
        for row in results:
            if row[3] <= fastest[3] + F10_PROBE_PREFER_MS:
                pick = row
                break
        best = {
            "base_url": pick[1], "host": pick[2], "label": pick[4],
            "probe_ms": round(pick[3]), "probed_at": time.monotonic(),
            "tried": tried, "fastest": fastest[4], "fastest_ms": round(fastest[3]),
        }
    _F10_ENDPOINT.clear()
    _F10_ENDPOINT.update(best)
    _f10_endpoint_save(best)
    logger.warning(
        "F10 endpoint 选优 → %s（%sms）；候选：%s",
        best["label"], best.get("probe_ms"), " | ".join(tried),
    )
    return best


def _f10_endpoint() -> dict[str, Any]:
    """取当前 endpoint；过期或从未探测 → 先探一次。"""
    import app.core.quotes as _q  # noqa: PLC0415

    cur = _F10_ENDPOINT
    if cur and (time.monotonic() - float(cur.get("probed_at") or 0)) < F10_PROBE_TTL:
        return cur
    with _F10_LOCK:
        cur = _F10_ENDPOINT
        if cur and (time.monotonic() - float(cur.get("probed_at") or 0)) < F10_PROBE_TTL:
            return cur
        disk = _f10_endpoint_load()
        if disk is not None:
            _F10_ENDPOINT.clear()
            _F10_ENDPOINT.update(disk)
            return disk
        return _q._f10_probe_endpoints()


def _f10_client() -> Any:
    """懒建单例 F10 HTTP 客户端（不可用 → None，调用方降级）。"""
    import app.core.quotes as _q  # noqa: PLC0415

    ep = _q._f10_endpoint()
    cli = _F10_CLIENT.get("cli")
    if cli is not None and _F10_CLIENT.get("base_url") == ep.get("base_url"):
        return cli
    with _F10_LOCK:
        ep = _F10_ENDPOINT
        if not ep or (time.monotonic() - float(ep.get("probed_at") or 0)) >= F10_PROBE_TTL:
            ep = _q._f10_probe_endpoints()
        cli = _F10_CLIENT.get("cli")
        if cli is not None and _F10_CLIENT.get("base_url") == ep.get("base_url"):
            return cli
        cli = _q._f10_build_client(ep.get("base_url") or "", ep.get("host") or "")
        _F10_CLIENT["cli"] = cli
        _F10_CLIENT["base_url"] = ep.get("base_url")
        return cli


def f10_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    """调 F10Client 方法/Entry，失败重试 1 次；仍失败抛异常。"""
    import app.core.quotes as _q  # noqa: PLC0415

    cli = _q._f10_client()
    if cli is None:
        raise RuntimeError("F10Client 不可用")
    last: Exception | None = None
    for _ in (0, 1):
        try:
            target = cli
            for part in fn_name.split("."):
                target = getattr(target, part)
            return target(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise last if last is not None else RuntimeError("f10 call failed")


_f10_call = f10_call


def f10_b1_flow(glb: str) -> dict[str, Any]:
    """资金流三件（5min TTL）。不可用 → 空 dict。"""
    import app.core.quotes as _q  # noqa: PLC0415

    key = str(glb or "")
    if not key:
        return {}
    hit = _q._B1_FLOW_CACHE.get(key, F10_B1_TTL)
    if hit is not None:
        return dict(hit)
    res = _q.call("money_flow.daily", key)
    recs = list(getattr(res, "records", None) or ())
    if not recs:
        return {}
    out: dict[str, Any] = {}
    r0 = recs[0]
    mn = getattr(r0, "main_net", None)
    mr = getattr(r0, "main_ratio", None)
    if mn is not None:
        out["main_net_today"] = round(float(mn), 2)
    if mr is not None:
        out["main_ratio_today"] = round(float(mr), 4)
    five = [float(getattr(r, "main_net")) for r in recs[:5] if getattr(r, "main_net", None) is not None]
    if five:
        out["main_net_5d"] = round(sum(five), 2)
    if out:
        _q._B1_FLOW_CACHE.put(key, dict(out))
    return out


def money_flow_daily(code: str) -> list[dict[str, Any]]:
    """取单只标的/指数最近 5 日资金流记录（eltdx `money_flow.daily`）。"""
    import app.core.quotes as _q  # noqa: PLC0415

    key = str(code or "").strip()
    if not key:
        return []
    blk = _q.call("money_flow.daily", key)
    out: list[dict[str, Any]] = []
    for r in getattr(blk, "records", ()) or ():
        d = getattr(r, "date", None)
        out.append({
            "date": d.strftime("%Y%m%d") if hasattr(d, "strftime") else str(d),
            "main_ratio": getattr(r, "main_ratio", None),
            "main_net": getattr(r, "main_net", None),
            "amount": getattr(r, "total_amount", None),
        })
    return out


def _today_str() -> str:
    """缓存归属交易日（凌晨 8 点前算前一天）。"""
    now = datetime.now()
    if now.hour < 8:
        now = now - timedelta(days=1)
    return now.strftime("%Y%m%d")


def f10_b1_finance(glb: str) -> dict[str, Any]:
    """股东户数 / 户数报告期 / 上市日（交易日 TTL，进程内）。"""
    import app.core.quotes as _q  # noqa: PLC0415

    key = str(glb or "")
    if not key:
        return {}
    day_key = "%s@%s" % (key, _q._today_str())
    hit = _q._B1_FIN_CACHE.get(day_key, 86400.0)
    if hit is not None:
        return dict(hit)
    res = _q.call("corporate.finance_batch", [key])
    recs = list(getattr(res, "records", None) or ())
    if not recs:
        return {}
    r0 = recs[0]
    out: dict[str, Any] = {}
    hd = getattr(r0, "gu_dong_ren_shu_raw_float", None)
    if hd is not None:
        out["holders"] = int(round(float(hd)))
    upd = getattr(r0, "updated_date", None)
    if upd is not None:
        out["holder_report"] = str(upd)[:10]
    ipo = getattr(r0, "ipo_date", None)
    if ipo is not None:
        out["ipo_date"] = str(ipo)[:10]
    if out:
        _q._B1_FIN_CACHE.put(day_key, dict(out))
    return out


def _ths_api_key() -> str | None:
    """THS API Key（读用户配置文件）→ str | None。"""
    import app.core.quotes as _q  # noqa: PLC0415

    try:
        with open(_q.THS_CFG_FILE, encoding="utf-8") as f:
            c = json.load(f)
        k = (c.get("headers") or {}).get("X-api-key") or c.get("api_key")
        return str(k) if k else None
    except Exception:  # noqa: BLE001
        return None


def _ths_parse_body(raw: str) -> dict[str, Any] | None:
    """MCP 响应体 → dict（支持纯 JSON 与 SSE data: 行）。"""
    txt = (raw or "").strip()
    if not txt:
        return None
    try:
        got = json.loads(txt)
        return got if isinstance(got, dict) else None
    except ValueError:
        pass
    for line in txt.splitlines():
        s = line.strip()
        if not s.startswith("data:"):
            continue
        try:
            got = json.loads(s[5:].strip())
        except ValueError:
            continue
        if isinstance(got, dict):
            return got
    return None


def ths_index_weekly(code: str, start8: Any, end8: Any = None) -> list[dict[str, Any]] | None:
    """THS 指数原生周线（interval=1w）；升序 bars 或 None。"""
    import app.core.quotes as _q  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    key = _q._ths_api_key()
    if not key:
        return None
    try:
        start_ms = int(datetime.strptime(str(start8), "%Y%m%d").timestamp() * 1000)
        end_s = str(end8) if end8 else datetime.now().strftime("%Y%m%d")
        end_ms = int(datetime.strptime(end_s, "%Y%m%d").timestamp() * 1000) + 86400_000
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "get_a_share_index_prices_historical",
                "arguments": {
                    "thscode": str(code).strip().upper(),
                    "interval": "1w",
                    "start": start_ms,
                    "end": end_ms,
                },
            },
        }
        req = urllib.request.Request(
            THS_INDEX_MCP_URL,
            data=json.dumps(body).encode(),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "X-api-key": key,
            },
        )
        with _no_proxy_hosts((THS_INDEX_MCP_HOST,)):
            with urllib.request.urlopen(req, timeout=THS_HTTP_TIMEOUT) as resp:
                raw = resp.read().decode()
        payload = _ths_parse_body(raw)
        content = ((payload or {}).get("result") or {}).get("content") or []
        txt = content[0].get("text") if content else None
        if not txt:
            return None
        d = json.loads(txt)
        if not isinstance(d, dict) or d.get("code") != 0:
            return None
        items = (d.get("data") or {}).get("item") or []
        out: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            ms = it.get("date_ms")
            if ms is None:
                continue
            try:
                t = datetime.fromtimestamp(float(ms) / 1000).strftime("%Y%m%d")
            except (TypeError, ValueError, OSError):
                continue
            out.append({
                "t": t,
                "o": it.get("open_price"),
                "h": it.get("high_price"),
                "l": it.get("low_price"),
                "c": it.get("close_price"),
                "v": it.get("volume"),
                "amount": it.get("turnover"),
            })
        out.sort(key=lambda b: b["t"])
        return out or None
    except Exception:  # noqa: BLE001
        return None


def http_get_text(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 6.0,
    use_proxy: bool = True,
    encoding: str = "utf-8",
) -> tuple[int, str]:
    """受控只读 HTTP GET 文本原语（供已声明 quotes:true 的插件经 ctx.quotes 使用）。"""
    import urllib.error  # noqa: PLC0415
    import urllib.parse  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"仅支持 http/https URL: {url!r}")
    req_headers = {"User-Agent": "Mozilla/5.0"}
    if headers:
        req_headers.update({str(k): str(v) for k, v in headers.items()})
    req = urllib.request.Request(str(url), headers=req_headers, method="GET")
    opener = (
        urllib.request.build_opener()
        if use_proxy
        else urllib.request.build_opener(urllib.request.ProxyHandler({}))
    )
    try:
        with opener.open(req, timeout=float(timeout)) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            raw = resp.read()
            return status, raw.decode(encoding, "replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        return int(exc.code), raw.decode(encoding, "replace")
