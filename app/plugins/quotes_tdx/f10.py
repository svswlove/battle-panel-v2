# -*- coding: utf-8 -*-
"""F10 HTTP 传输原语（7615 TQLEX）、B1 资金流/股东户数缓存与 THS 指数原生周线（quotes_tdx）。"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from app.core.paths import WS, plugin_cache_path
from app.plugins.quotes_tdx import client as _cli

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.f10")

F10_HTTP_TIMEOUT, F10_PROBE_TTL, F10_PROBE_TIMEOUT, F10_PROBE_PREFER_MS, F10_B1_TTL = 2.5, 900.0, 2.0, 200.0, 300.0
F10_ENDPOINTS = [
    ("http://49.232.135.168:7615/TQLEX", "static.tdx.com.cn", "static.tdx IPv4 直连"),
    ("http://static.tdx.com.cn:7615/TQLEX", "static.tdx.com.cn", "static.tdx 域名（兜底）"),
]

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
    with _F10_LOCK:
        saved = {k: os.environ.get(k) for k in ("no_proxy", "NO_PROXY")}
        parts = [p.strip() for p in (saved.get("no_proxy") or saved.get("NO_PROXY") or "").split(",") if p.strip()]
        low = {p.lower() for p in parts}
        if added := [h for h in hosts if str(h).lower() not in low]:
            os.environ["no_proxy"] = os.environ["NO_PROXY"] = ",".join(parts + added)
        try:
            yield
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


@contextlib.contextmanager
def f10_no_proxy():
    with _no_proxy_hosts(_F10_HOSTS):
        yield


_f10_no_proxy = f10_no_proxy


def _f10_build_client(base_url: str, host: str) -> Any:
    try:
        kw: dict[str, Any] = {"timeout": F10_HTTP_TIMEOUT, **({"headers": {"Host": host}} if host else {})}
        return _cli.import_eltdx().F10Client(base_url=base_url, **kw)
    except Exception:  # noqa: BLE001
        return None


def _f10_endpoint_load() -> dict[str, Any] | None:
    try:
        path = plugin_cache_path("quotes_tdx", "f10_endpoint")
        raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(raw, dict) or not raw.get("base_url"):
        return None
    age = time.time() - float(raw.get("probed_at_epoch") or 0)
    if not (0 <= age < F10_PROBE_TTL):
        return None
    raw["probed_at"] = time.monotonic() - age
    return raw


def _f10_endpoint_save(ep: dict[str, Any]) -> None:
    if (ctx := _cli.get_context()) is None:
        return
    try:
        ctx.cache_write("f10_endpoint", {**{k: v for k, v in ep.items() if k != "probed_at"}, "probed_at_epoch": time.time()})
    except Exception:  # noqa: BLE001
        logger.debug("F10 endpoint 落盘失败", exc_info=True)


def _f10_probe_endpoints() -> dict[str, Any]:
    results, tried = [], []
    for idx, (base_url, host, label) in enumerate(F10_ENDPOINTS):
        if (cli := _f10_build_client(base_url, host)) is None:
            tried.append(f"{label}: client_unavailable")
            continue
        t0 = time.monotonic()
        try:
            rows = list(getattr(cli.valuation("sh600519", req_id="200191"), "rows", None) or ())
            ms = (time.monotonic() - t0) * 1000
            if not rows:
                tried.append(f"{label}: empty")
                continue
            tried.append(f"{label}: {ms:.0f}ms")
            results.append((idx, base_url, host, ms, label))
        except Exception as exc:  # noqa: BLE001
            tried.append(f"{label}: {type(exc).__name__}")

    if not results:
        base_url, host, label = F10_ENDPOINTS[-1]
        best: dict[str, Any] = {"base_url": base_url, "host": host, "label": label, "probe_ms": None, "probed_at": time.monotonic(), "tried": tried, "degraded": True}
    else:
        fastest = min(results, key=lambda r: r[3])
        pick = next((r for r in results if r[3] <= fastest[3] + F10_PROBE_PREFER_MS), fastest)
        best = {
            "base_url": pick[1], "host": pick[2], "label": pick[4], "probe_ms": round(pick[3]),
            "probed_at": time.monotonic(), "tried": tried, "fastest": fastest[4], "fastest_ms": round(fastest[3]),
        }
    _F10_ENDPOINT.clear()
    _F10_ENDPOINT.update(best)
    _f10_endpoint_save(best)
    logger.warning("F10 endpoint 选优 → %s（%sms）；候选：%s", best["label"], best.get("probe_ms"), " | ".join(tried))
    return best


def _f10_ep_fresh(ep: dict[str, Any]) -> bool:
    return bool(ep) and (time.monotonic() - float(ep.get("probed_at") or 0)) < F10_PROBE_TTL


def _f10_endpoint() -> dict[str, Any]:
    if _f10_ep_fresh(_F10_ENDPOINT):
        return _F10_ENDPOINT
    with _F10_LOCK:
        if _f10_ep_fresh(_F10_ENDPOINT):
            return _F10_ENDPOINT
        if (disk := _f10_endpoint_load()) is not None:
            _F10_ENDPOINT.clear()
            _F10_ENDPOINT.update(disk)
            return disk
        return _f10_probe_endpoints()


def _f10_client() -> Any:
    ep = _f10_endpoint()
    if (cli := _F10_CLIENT.get("cli")) is not None and _F10_CLIENT.get("base_url") == ep.get("base_url"):
        return cli
    with _F10_LOCK:
        ep = _F10_ENDPOINT if _f10_ep_fresh(_F10_ENDPOINT) else _f10_probe_endpoints()
        if (cli := _F10_CLIENT.get("cli")) is not None and _F10_CLIENT.get("base_url") == ep.get("base_url"):
            return cli
        cli = _f10_build_client(ep.get("base_url") or "", ep.get("host") or "")
        _F10_CLIENT["cli"], _F10_CLIENT["base_url"] = cli, ep.get("base_url")
        return cli


def f10_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    if (cli := _f10_client()) is None:
        raise RuntimeError("F10Client 不可用")
    last: Exception | None = None
    for _ in (0, 1):
        try:
            return _cli._resolve_callable(cli, fn_name)(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise last if last is not None else RuntimeError("f10 call failed")


_f10_call = f10_call


def f10_b1_flow(glb: str) -> dict[str, Any]:
    if not (key := str(glb or "")):
        return {}
    if (hit := _cli._B1_FLOW_CACHE.get(key, F10_B1_TTL)) is not None:
        return dict(hit)
    if not (recs := list(getattr(_cli.call("money_flow.daily", key), "records", None) or ())):
        return {}
    out: dict[str, Any] = {}
    if (mn := getattr(recs[0], "main_net", None)) is not None:
        out["main_net_today"] = round(float(mn), 2)
    if (mr := getattr(recs[0], "main_ratio", None)) is not None:
        out["main_ratio_today"] = round(float(mr), 4)
    if five := [float(getattr(r, "main_net")) for r in recs[:5] if getattr(r, "main_net", None) is not None]:
        out["main_net_5d"] = round(sum(five), 2)
    if out:
        _cli._B1_FLOW_CACHE.put(key, dict(out))
    return out


def money_flow_daily(code: str) -> list[dict[str, Any]]:
    if not (key := str(code or "").strip()):
        return []
    return [
        {
            "date": d.strftime("%Y%m%d") if hasattr(d := getattr(r, "date", None), "strftime") else str(d),
            "main_ratio": getattr(r, "main_ratio", None),
            "main_net": getattr(r, "main_net", None),
            "amount": getattr(r, "total_amount", None),
        }
        for r in (getattr(_cli.call("money_flow.daily", key), "records", ()) or ())
    ]


def _today_str() -> str:
    now = datetime.now()
    return (now - timedelta(days=1) if now.hour < 8 else now).strftime("%Y%m%d")


def f10_b1_finance(glb: str) -> dict[str, Any]:
    if not (key := str(glb or "")):
        return {}
    day_key = f"{key}@{_today_str()}"
    if (hit := _cli._B1_FIN_CACHE.get(day_key, 86400.0)) is not None:
        return dict(hit)
    if not (recs := list(getattr(_cli.call("corporate.finance_batch", [key]), "records", None) or ())):
        return {}
    r0, out = recs[0], {}
    if (hd := getattr(r0, "gu_dong_ren_shu_raw_float", None)) is not None:
        out["holders"] = int(round(float(hd)))
    if (upd := getattr(r0, "updated_date", None)) is not None:
        out["holder_report"] = str(upd)[:10]
    if (ipo := getattr(r0, "ipo_date", None)) is not None:
        out["ipo_date"] = str(ipo)[:10]
    if out:
        _cli._B1_FIN_CACHE.put(day_key, dict(out))
    return out


def _ths_api_key() -> str | None:
    try:
        c = json.loads(THS_CFG_FILE.read_text(encoding="utf-8"))
        k = (c.get("headers") or {}).get("X-api-key") or c.get("api_key")
        return str(k) if k else None
    except Exception:  # noqa: BLE001
        return None


def _ths_parse_body(raw: str) -> dict[str, Any] | None:
    if not (txt := (raw or "").strip()):
        return None
    try:
        return got if isinstance(got := json.loads(txt), dict) else None
    except ValueError:
        pass
    for line in txt.splitlines():
        if (s := line.strip()).startswith("data:"):
            try:
                if isinstance(got := json.loads(s[5:].strip()), dict):
                    return got
            except ValueError:
                continue
    return None


def ths_index_weekly(code: str, start8: Any, end8: Any = None) -> list[dict[str, Any]] | None:
    import urllib.request  # noqa: PLC0415

    if not (key := _ths_api_key()):
        return None
    try:
        start_ms = int(datetime.strptime(str(start8), "%Y%m%d").timestamp() * 1000)
        end_ms = int(datetime.strptime(str(end8) if end8 else datetime.now().strftime("%Y%m%d"), "%Y%m%d").timestamp() * 1000) + 86400_000
        body = {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "get_a_share_index_prices_historical", "arguments": {"thscode": str(code).strip().upper(), "interval": "1w", "start": start_ms, "end": end_ms}},
        }
        req = urllib.request.Request(
            THS_INDEX_MCP_URL, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "X-api-key": key},
        )
        with _no_proxy_hosts((THS_INDEX_MCP_HOST,)):
            with urllib.request.urlopen(req, timeout=THS_HTTP_TIMEOUT) as resp:
                raw = resp.read().decode()
        content = ((_ths_parse_body(raw) or {}).get("result") or {}).get("content") or []
        d = json.loads(txt) if (txt := (content[0].get("text") if content else None)) else None
        if not isinstance(d, dict) or d.get("code") != 0:
            return None
        out: list[dict[str, Any]] = []
        for it in ((d.get("data") or {}).get("item") or ()):
            if not isinstance(it, dict) or it.get("date_ms") is None:
                continue
            try:
                t = datetime.fromtimestamp(float(it["date_ms"]) / 1000).strftime("%Y%m%d")
            except (TypeError, ValueError, OSError):
                continue
            out.append({"t": t, "o": it.get("open_price"), "h": it.get("high_price"), "l": it.get("low_price"), "c": it.get("close_price"), "v": it.get("volume"), "amount": it.get("turnover")})
        out.sort(key=lambda b: b["t"])
        return out or None
    except Exception:  # noqa: BLE001
        return None


def http_get_text(
    url: str, *, headers: dict[str, str] | None = None,
    timeout: float = 6.0, use_proxy: bool = True, encoding: str = "utf-8",
) -> tuple[int, str]:
    import urllib.error  # noqa: PLC0415
    import urllib.parse  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"仅支持 http/https URL: {url!r}")
    req = urllib.request.Request(str(url), headers={"User-Agent": "Mozilla/5.0", **{str(k): str(v) for k, v in (headers or {}).items()}}, method="GET")
    opener = urllib.request.build_opener() if use_proxy else urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=float(timeout)) as resp:
            return int(getattr(resp, "status", 200) or 200), resp.read().decode(encoding, "replace")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode(encoding, "replace")


def reset_f10() -> None:
    with _F10_LOCK:
        _F10_CLIENT["cli"] = _F10_CLIENT["base_url"] = None
        _F10_ENDPOINT.clear()
