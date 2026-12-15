# -*- coding: utf-8 -*-
"""zhixing_tianyan.py — 知行「主力持仓（紫线 · L2）」与「天眼(26)（红线 · 量价）」便携公开口径库。

职责：
  为独立部署 / 便携版 `panel-v2` 提供零凭据泄露、import 期零副作用的紫线计算与取数引擎：
  1. 紫线 · 知行主力持仓（L2 资金口径）：
     - 正本（orig）：r_t = (四档主买额 - 四档主卖额) / AMOUNT_t；指标值 = SUM(r, 60)。
       在通达信 88B 记录（`.cah` 与 `0x0ffc` 同源）中化简为 `(sum(B[row*4+2]) - sum(B[row*4+3])) / 50000.0`。
     - 对照变体（baige）：r_t = Net_t / (C_t * VOL_t(手) * 100)，指标值 = SMA(SUM(r, 60), 5, 3)。
  2. 多级无侵入 `.cah` 历史来源（零内置凭据、零硬编码个人路径）：
     - 本地缓存目录（`PANEL_V2_CAH_DIR` / `<DATA_DIR>/l2_cah`）；
     - 通达信 L2 客户端离线 `.cah`（设置 `TDX_HOME` 时自动扫描 `vipdoc/{sh,sz}/eday/`）；
     - 可选用户自备 280B 凭据文件（`PANEL_V2_L2_CRED_FILE` 或 `<DATA_DIR>/l2_cred_blob.bin`）按需拉取 7709 `.cah`；
     - 盘中当日通过 `eltdx money_flow.daily()`（免凭据）无缝拼接尾柱。
     - 若本地既无 `.cah` 亦无用户自备凭据，优雅返回 `cah_source="none"`，前端自动回退 K 线红线版。
"""
from __future__ import annotations

import math
import os
import socket
import struct
import time
import zlib
from pathlib import Path
from typing import Any, Callable

# --------------------------------------------------------------------- 常量
REC88 = 88
HDR24 = 24
SCALE_50K = 50000.0
DEFAULT_PURPLE_WINDOW = 60
DEFAULT_RED_PERIOD = 26

_PREFIX_RESP = b"\xb1\xcb\x74\x00"
_TYPE_AUTH = 0x000B
_TYPE_IDENTITY = 0x0FDB
_TYPE_CAH = 0x0FCC
_TAG_AUTH = 0x7B18
_TAG_IDENTITY = 0x9918
_TAG_CAH = 0xDB08
_RSV_AUTH = 0x0100
_RSV_IDENTITY = 0x0100
_RSV_CAH = 0x0101
_BATCH = 700
_MKT_BYTE = {"sh": 1, "sz": 0}


def normalize_code(ts_code: str) -> tuple[str | None, str, str]:
    """'600309.SH'/'sh600309'/'600309' -> ('sh', '600309', '600309.SH')。"""
    s = str(ts_code or "").strip().upper()
    if s.startswith(("SH", "SZ", "BJ")) and len(s) == 8 and s[2:].isdigit():
        mkt, six = s[:2].lower(), s[2:]
        return mkt, six, f"{six}.{mkt.upper()}"
    parts = s.split(".")
    six = parts[0]
    suf = parts[1] if len(parts) > 1 else ""
    if suf in ("SH", "SZ", "BJ") and len(six) == 6 and six.isdigit():
        return suf.lower(), six, f"{six}.{suf}"
    if len(six) == 6 and six.isdigit():
        if six[0] in "56":
            return "sh", six, f"{six}.SH"
        if six[0] in "0123":
            return "sz", six, f"{six}.SZ"
        if six[0] in "489":
            return "bj", six, f"{six}.BJ"
    return None, six, s


# --------------------------------------------------------------------- 数学基础
def tdx_sma(values: list[float | None], n: int, m: int) -> list[float | None]:
    """通达信 SMA(X, N, M)：Y_t = (M * X_t + (N - M) * Y_{t-1}) / N；首个有效点初始化为自身。"""
    if n <= 0 or m <= 0 or m > n:
        raise ValueError(f"invalid SMA params: n={n}, m={m}")
    out: list[float | None] = []
    y: float | None = None
    for x in values:
        if x is None or not math.isfinite(float(x)):
            out.append(None)
            continue
        xv = float(x)
        if y is None:
            y = xv
        else:
            y = (m * xv + (n - m) * y) / float(n)
        out.append(y)
    return out


# --------------------------------------------------------------------- .cah 解析与本地/可选直连加载
def parse_cah(blob: bytes | bytearray | None) -> dict[int, dict[str, Any]]:
    """88B 原生 .cah 字节 -> {YYYYMMDD_int: {"vol": float, "amt": float, "B": tuple[16]}}。"""
    out: dict[int, dict[str, Any]] = {}
    if not blob:
        return out
    n = len(blob) // REC88
    for i in range(n):
        off = i * REC88
        d = struct.unpack_from("<I", blob, off)[0]
        if not (19900101 <= d <= 29991231):
            continue
        vol = struct.unpack_from("<f", blob, off + 4)[0]
        amt = struct.unpack_from("<f", blob, off + 8)[0]
        B = struct.unpack_from("<16H", blob, off + 0x2C)
        out[int(d)] = {"vol": float(vol), "amt": float(amt), "B": B}
    return out


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_data_dir() -> Path:
    env_d = os.environ.get("PANEL_V2_DATA_DIR", "").strip()
    if env_d:
        return Path(env_d).expanduser().resolve()
    env_ws = os.environ.get("PANEL_V2_WS", "").strip()
    base = Path(env_ws).expanduser().resolve() if env_ws else _repo_root()
    return base / "data"


def _default_cache_dir() -> Path:
    env_c = os.environ.get("PANEL_V2_CAH_DIR", "").strip()
    if env_c:
        return Path(env_c).expanduser().resolve()
    return _default_data_dir() / "l2_cah"


def _cah_cache_path(cache_dir: Path, mkt: str, code6: str, records: int = 700) -> Path:
    suf = "" if int(records) <= 700 else f".{int(records)}"
    return cache_dir / f"{mkt}{code6}{suf}.cah"


def _cah_last_date8(path: Path) -> str | None:
    try:
        sz = path.stat().st_size
        n = sz // REC88
        if n <= 0:
            return None
        with path.open("rb") as fh:
            fh.seek((n - 1) * REC88)
            d = struct.unpack("<I", fh.read(4))[0]
        if 19900101 <= d <= 29991231:
            return str(d)
    except OSError:
        return None
    return None


def _mtime_day8(path: Path) -> str | None:
    try:
        return time.strftime("%Y%m%d", time.localtime(path.stat().st_mtime))
    except OSError:
        return None


def _cah_is_fresh(path: Path, expected8: str | None, today8: str) -> bool:
    if not path.is_file() or path.stat().st_size < REC88:
        return False
    exp = "".join(ch for ch in str(expected8 or "") if ch.isdigit())[:8]
    if len(exp) == 8:
        last_d = _cah_last_date8(path)
        if last_d is not None and last_d >= exp:
            return True
        try:
            cutoff = time.mktime(time.strptime(exp + "151000", "%Y%m%d%H%M%S"))
            return path.stat().st_mtime >= cutoff
        except (OSError, ValueError, OverflowError):
            return False
    return _mtime_day8(path) == today8


def _find_tdx_local_cah(mkt: str, code6: str) -> Path | None:
    tdx_home = os.environ.get("TDX_HOME", "").strip()
    if not tdx_home:
        return None
    base = Path(tdx_home).expanduser()
    for rel in (
        Path("vipdoc") / mkt / "eday" / f"{mkt}{code6}.cah",
        Path("zd_zyb") / "vipdoc" / mkt / "eday" / f"{mkt}{code6}.cah",
    ):
        cand = base / rel
        if cand.is_file() and cand.stat().st_size >= REC88:
            return cand
    return None


def _find_cred_file() -> Path | None:
    cands: list[Path] = []
    env_p = os.environ.get("PANEL_V2_L2_CRED_FILE", "").strip()
    if env_p:
        cands.append(Path(env_p).expanduser())
    ddir = _default_data_dir()
    cands.append(ddir / "l2_cred_blob.bin")
    env_ws = os.environ.get("PANEL_V2_WS", "").strip()
    if env_ws:
        cands.append(Path(env_ws).expanduser() / "data" / "l2_cred_blob.bin")
    for p in cands:
        try:
            if p.is_file() and p.stat().st_size == 280:
                return p
        except OSError:
            continue
    return None


def _load_hqhosts_cfg(cfg_path: Path) -> list[tuple[str, int]]:
    if not cfg_path.is_file():
        return []
    try:
        lines = cfg_path.read_text(encoding="gbk", errors="replace").splitlines()
    except OSError:
        return []
    kv: dict[str, str] = {}
    in_sec = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("["):
            if in_sec:
                break
            in_sec = s.strip("[]").upper() == "HQHOST"
            continue
        if not in_sec or not s or "=" not in s:
            continue
        k, v = s.split("=", 1)
        kv.setdefault(k.strip().upper(), v.strip())
    try:
        n = int(kv.get("HOSTNUM", "0") or 0)
    except ValueError:
        return []
    out: list[tuple[str, int]] = []
    for i in range(1, n + 1):
        ip = kv.get(f"IPADDRESS{i:02d}", "").strip()
        if not ip or ":" in ip:
            continue
        try:
            port = int(kv.get(f"PORT{i:02d}", "7709") or 7709)
        except ValueError:
            port = 7709
        out.append((ip, port))
    return out


def _candidate_hosts() -> list[tuple[str, int]]:
    raw_list: list[tuple[str, int]] = []
    env_hosts = os.environ.get("PANEL_V2_TDX_HOSTS", "").strip()
    if env_hosts:
        for tok in env_hosts.split(","):
            s = tok.strip()
            if not s:
                continue
            if ":" in s:
                h, p_s = s.rsplit(":", 1)
                if ":" not in h:
                    try:
                        raw_list.append((h.strip(), int(p_s)))
                    except ValueError:
                        raw_list.append((h.strip(), 7709))
            else:
                raw_list.append((s, 7709))

    env_cfg = os.environ.get("PANEL_V2_TDX_CFG", "").strip()
    if env_cfg:
        raw_list.extend(_load_hqhosts_cfg(Path(env_cfg).expanduser()))
    tdx_home = os.environ.get("TDX_HOME", "").strip()
    if tdx_home:
        th = Path(tdx_home).expanduser()
        raw_list.extend(_load_hqhosts_cfg(th / "Connect.cfg"))
        raw_list.extend(_load_hqhosts_cfg(th / "zd_zyb" / "Connect.cfg"))

    try:
        from eltdx import hosts as el_hosts  # noqa: PLC0415

        mf_hosts = list(el_hosts.load_money_flow_hosts() or ())
        def_hosts = list(getattr(el_hosts, "DEFAULT_HOSTS", ()) or ())
        for entry in mf_hosts + def_hosts:
            s = str(entry).strip()
            if not s:
                continue
            if ":" in s:
                h, p_s = s.rsplit(":", 1)
                if ":" not in h:
                    try:
                        raw_list.append((h.strip(), int(p_s)))
                    except ValueError:
                        raw_list.append((h.strip(), 7709))
            else:
                raw_list.append((s, 7709))
    except Exception:  # noqa: BLE001
        pass

    seen: set[tuple[str, int]] = set()
    out: list[tuple[str, int]] = []
    for hp in raw_list:
        if hp not in seen:
            seen.add(hp)
            out.append(hp)
    return out


class _Tdx7709Conn:
    def __init__(self, ip: str, port: int, timeout: float = 6.0) -> None:
        self.ip, self.port, self.timeout = ip, port, timeout
        self.sock: socket.socket | None = None
        self.buf = bytearray()
        self.seq = 0

    def connect(self) -> None:
        s = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = s
        self.buf.clear()

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None

    def _fill(self, need: int) -> None:
        assert self.sock is not None
        while len(self.buf) < need:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError("connection closed")
            self.buf.extend(chunk)

    def request(self, cmd: int, tag: int, body: bytes, rsv: int) -> bytes:
        assert self.sock is not None
        self.seq += 1
        ctrl = 0x0C00 | (self.seq & 0xFF)
        n = len(body) + 2
        self.sock.sendall(struct.pack("<6H", ctrl, tag, rsv, n, n, cmd) + body)
        while True:
            self._fill(16)
            if bytes(self.buf[:4]) != _PREFIX_RESP:
                raise ValueError("bad response magic")
            _flag, _rtag, _rsv, rcmd, csz, usz = struct.unpack_from("<6H", self.buf, 4)
            self._fill(16 + csz)
            raw = bytes(self.buf[16 : 16 + csz])
            del self.buf[: 16 + csz]
            data = zlib.decompress(raw) if csz != usz else raw
            if rcmd == cmd:
                return data


def _build_identity_frame() -> bytes:
    return (
        "通达信".encode("gbk")
        + b"\x00" * 5
        + struct.pack("<f", 7.73)
        + b"\x04"
        + b"T\x00"
        + b"zyb64"
        + b"\x00" * 6
        + b"\x05"
    )


def _build_cah_req(mkt_byte: int, code6: str, offset: int = 0) -> bytes:
    return (
        bytes([mkt_byte])
        + code6.encode("ascii")
        + b"\x00"
        + struct.pack("<H", _BATCH)
        + struct.pack("<H", offset)
        + b"\x00" * 8
    )


def _fetch_cah_with_cred(mkt: str, code6: str, records: int, cred: bytes) -> bytes | None:
    if mkt not in _MKT_BYTE or len(cred) != 280:
        return None
    mb = _MKT_BYTE[mkt]
    pages = max(1, (int(records) + _BATCH - 1) // _BATCH)
    offsets = [p * _BATCH for p in range(pages - 1, -1, -1)]
    id_frame = _build_identity_frame()

    for ip, port in _candidate_hosts()[:10]:
        conn = _Tdx7709Conn(ip, port, timeout=6.0)
        try:
            conn.connect()
            r1 = conn.request(_TYPE_AUTH, _TAG_AUTH, cred, _RSV_AUTH)
            if not r1 or r1[0] != 0x01:
                continue
            r2 = conn.request(_TYPE_IDENTITY, _TAG_IDENTITY, id_frame, _RSV_IDENTITY)
            if not r2 or r2[0] != 0x01:
                continue
            by_date: dict[int, bytes] = {}
            for off in offsets:
                resp = conn.request(_TYPE_CAH, _TAG_CAH, _build_cah_req(mb, code6, offset=off), _RSV_CAH)
                if len(resp) <= HDR24:
                    continue
                payload = resp[HDR24:]
                cnt = len(payload) // REC88
                for i in range(cnt):
                    rec = payload[i * REC88 : (i + 1) * REC88]
                    d = struct.unpack_from("<I", rec, 0)[0]
                    if 19900101 <= d <= 29991231:
                        by_date[int(d)] = rec
            if by_date:
                return b"".join(by_date[d] for d in sorted(by_date.keys()))
        except Exception:  # noqa: BLE001
            continue
        finally:
            conn.close()
    return None


def load_cah(
    market: str,
    code6: str,
    *,
    cache_dir: Path | str | None = None,
    today8: str | None = None,
    fetch_fn: Callable[..., bytes] | None = None,
    records: int = 700,
    expected8: str | None = None,
) -> tuple[bytes | None, str]:
    """多级加载 .cah 历史字节：新鲜缓存 -> 通达信本地 eday -> 可选凭据直连 -> 旧缓存兜底。"""
    cdir = Path(cache_dir).expanduser().resolve() if cache_dir else _default_cache_dir()
    t8 = today8 or time.strftime("%Y%m%d")
    cah_p = _cah_cache_path(cdir, market, code6, records)

    if _cah_is_fresh(cah_p, expected8, t8):
        try:
            return cah_p.read_bytes(), "cache"
        except OSError:
            pass

    if fetch_fn is None:
        local_tdx = _find_tdx_local_cah(market, code6)
        if local_tdx is not None:
            try:
                return local_tdx.read_bytes(), "tdx_local"
            except OSError:
                pass

    blob: bytes | None = None
    if callable(fetch_fn):
        try:
            try:
                blob = fetch_fn(market, code6, records=records)
            except TypeError:
                blob = fetch_fn(market, code6)
        except Exception:  # noqa: BLE001
            blob = None
    else:
        cred_path = _find_cred_file()
        if cred_path is not None:
            try:
                cred = cred_path.read_bytes()
                blob = _fetch_cah_with_cred(market, code6, records=records, cred=cred)
            except Exception:  # noqa: BLE001
                blob = None

    if blob:
        try:
            cdir.mkdir(parents=True, exist_ok=True)
            cah_p.write_bytes(blob)
        except OSError:
            pass
        return blob, "live"

    if cah_p.is_file() and cah_p.stat().st_size >= REC88:
        try:
            return cah_p.read_bytes(), "cache_stale"
        except OSError:
            pass
    return None, "none"


# --------------------------------------------------------------------- 紫线：知行主力持仓（L2）
def _daily_ratio_from_rec(
    rec: dict[str, Any],
    *,
    variant: str = "orig",
    close: float | None = None,
) -> float | None:
    amt = float(rec.get("amt") or 0.0)
    B = rec.get("B")
    if amt <= 0.0 or not B or len(B) < 16:
        return None
    fen = sum(float(B[r * 4 + 0]) + float(B[r * 4 + 1]) for r in range(4))
    if fen <= 0.0:
        return None
    diff_buckets = sum(float(B[r * 4 + 2]) - float(B[r * 4 + 3]) for r in range(4))
    if variant == "orig":
        return diff_buckets / SCALE_50K
    if variant == "baige":
        vol_hands = float(rec.get("vol") or 0.0)
        if close is None or close <= 0.0 or vol_hands <= 0.0:
            return None
        net_yuan = diff_buckets * amt / SCALE_50K
        denom = float(close) * vol_hands * 100.0
        return net_yuan / denom if denom > 0.0 else None
    raise ValueError(f"unknown variant: {variant!r}")


def calc_main_position_from_records(
    recs_by_date: dict[int, dict[str, Any]],
    dates8: list[str | int] | None = None,
    *,
    window: int = DEFAULT_PURPLE_WINDOW,
    variant: str = "orig",
    closes: dict[int, float] | list[float | None] | None = None,
) -> dict[str, Any]:
    """由按日 88B 字典计算「知行主力持仓（紫线）」。"""
    if window <= 0:
        raise ValueError(f"window must be positive: {window}")
    if variant not in ("orig", "baige"):
        raise ValueError(f"variant must be 'orig' or 'baige', got {variant!r}")

    all_dates = sorted(int(d) for d in (recs_by_date or {}).keys())
    close_map: dict[int, float] = {}
    if isinstance(closes, dict):
        for k, v in closes.items():
            if v is not None and math.isfinite(float(v)):
                close_map[int(str(k)[:8])] = float(v)
    elif isinstance(closes, (list, tuple)):
        ref_dates = [int(str(d)[:8]) for d in dates8] if dates8 is not None else all_dates
        for d, v in zip(ref_dates, closes):
            if v is not None and math.isfinite(float(v)):
                close_map[d] = float(v)

    ratios_full: list[float | None] = []
    for d in all_dates:
        ratios_full.append(_daily_ratio_from_rec(recs_by_date[d], variant=variant, close=close_map.get(d)))

    sum_full: list[float | None] = [None] * len(all_dates)
    for i in range(len(all_dates)):
        if i < window - 1:
            continue
        win = ratios_full[i - window + 1 : i + 1]
        if any(x is None for x in win):
            continue
        sum_full[i] = float(sum(x for x in win if x is not None))

    vals_full = tdx_sma(sum_full, 5, 3) if variant == "baige" else sum_full

    ratio_map = {d: ratios_full[i] for i, d in enumerate(all_dates)}
    val_map = {d: vals_full[i] for i, d in enumerate(all_dates)}

    out_dates = [str(d)[:8] for d in (dates8 if dates8 is not None else all_dates)]
    out_ratios: list[float | None] = []
    out_vals: list[float | None] = []
    for s in out_dates:
        d_int = int(s) if s.isdigit() else -1
        out_ratios.append(ratio_map.get(d_int))
        out_vals.append(val_map.get(d_int))

    return {
        "dates": out_dates,
        "daily_ratio": out_ratios,
        "values": out_vals,
        "window": window,
        "variant": variant,
    }


def _intraday_obj_to_rec(item: Any) -> tuple[int, dict[str, Any]] | None:
    if isinstance(item, dict):
        d = int(item.get("date_raw") or item.get("date") or 0)
        amt = float(item.get("total_amount") if "total_amount" in item else (item.get("amt") or 0.0))
        B = tuple(int(x) for x in (item.get("buckets") or item.get("B") or ()))
        vol = float(item.get("vol") or 0.0)
        rhex = str(item.get("record_hex") or "")
    else:
        d = int(getattr(item, "date_raw", 0) or 0)
        amt = float(getattr(item, "total_amount", 0.0) or 0.0)
        B = tuple(int(x) for x in (getattr(item, "buckets", ()) or ()))
        vol = 0.0
        rhex = str(getattr(item, "record_hex", "") or "")
    if d <= 0 or len(B) < 16:
        return None
    if vol <= 0.0 and len(rhex) == 176:
        try:
            raw = bytes.fromhex(rhex)
            vol = float(struct.unpack_from("<f", raw, 4)[0])
        except ValueError:
            vol = 0.0
    return d, {"vol": vol, "amt": amt, "B": B[:16]}


def splice_cah_with_intraday(
    cah_recs: dict[int, dict[str, Any]],
    intraday_records: list[Any] | tuple[Any, ...] | None,
) -> tuple[dict[int, dict[str, Any]], list[int]]:
    """将 eltdx money_flow.daily() 近 5 日记录拼到 .cah 末尾（仅追加更新日，不覆盖历史）。"""
    merged = dict(cah_recs or {})
    added: list[int] = []
    if not intraday_records:
        return merged, added
    max_cah_date = max(merged.keys()) if merged else 0
    for item in intraday_records:
        parsed = _intraday_obj_to_rec(item)
        if parsed is None:
            continue
        d, rec = parsed
        if d in merged:
            continue
        if max_cah_date > 0 and d < max_cah_date:
            continue
        if float(rec.get("amt") or 0.0) <= 0.0:
            continue
        merged[d] = rec
        added.append(d)
    added.sort()
    return merged, added


def _default_fetch_intraday(mkt: str, code6: str) -> list[Any]:
    from eltdx import TdxClient  # noqa: PLC0415

    cli = TdxClient(timeout=8)
    cli.connect()
    try:
        blk = cli.money_flow.daily(f"{mkt}{code6}", include_raw=True)
        return list(getattr(blk, "records", ()) or ())
    finally:
        cli.close()


def build_main_position(
    ts_code: str,
    *,
    window: int = DEFAULT_PURPLE_WINDOW,
    variant: str = "orig",
    records: int = 700,
    include_intraday: bool = True,
    expected8: str | None = None,
    fetch_cah_fn: Callable[..., bytes] | None = None,
    fetch_intraday_fn: Callable[[str, str], list[Any]] | None = None,
    closes_fn: Callable[[str, list[str]], list[float | None] | None] | None = None,
) -> dict[str, Any]:
    """取数 + 计算「知行主力持仓（紫线）」（本地/可选直连 .cah + eltdx 盘中当日无缝拼接）。"""
    mkt, code6, norm_ts = normalize_code(ts_code)
    if mkt not in ("sh", "sz"):
        return {
            "code": norm_ts,
            "dates": [],
            "daily_ratio": [],
            "values": [],
            "window": window,
            "variant": variant,
            "cah_source": "unsupported",
            "intraday_patched": False,
            "intraday_dates": [],
            "asof_date": None,
        }

    exp8 = "".join(ch for ch in str(expected8 or "") if ch.isdigit())[:8]
    blob, cah_src = load_cah(
        mkt,
        code6,
        records=records,
        fetch_fn=fetch_cah_fn,
        expected8=exp8 if len(exp8) == 8 else None,
    )
    cah_recs = parse_cah(blob) if blob else {}

    need_intraday = bool(include_intraday) and bool(cah_recs)
    if need_intraday and len(exp8) == 8 and max(cah_recs.keys()) >= int(exp8):
        need_intraday = False

    intraday_dates: list[int] = []
    if need_intraday:
        try:
            fn = fetch_intraday_fn or _default_fetch_intraday
            intra_raw = fn(mkt, code6)
            cah_recs, intraday_dates = splice_cah_with_intraday(cah_recs, intra_raw)
        except Exception:  # noqa: BLE001
            intraday_dates = []

    all_dates_str = [str(d) for d in sorted(cah_recs.keys())]
    closes_map: dict[int, float] | None = None
    if variant == "baige" and all_dates_str and callable(closes_fn):
        raw_c = closes_fn(norm_ts, all_dates_str)
        if raw_c:
            closes_map = {
                int(d): float(v)
                for d, v in zip(all_dates_str, raw_c)
                if v is not None and math.isfinite(float(v))
            }

    calc = calc_main_position_from_records(
        cah_recs,
        all_dates_str,
        window=window,
        variant=variant,
        closes=closes_map,
    )
    calc.update(
        {
            "code": norm_ts,
            "cah_source": cah_src,
            "intraday_patched": bool(intraday_dates),
            "intraday_dates": [str(d) for d in intraday_dates],
            "asof_date": all_dates_str[-1] if all_dates_str else None,
        }
    )
    return calc


# --------------------------------------------------------------------- 红线：天眼(26)（纯量价）
def calc_tianyan26(
    closes: list[float | None],
    vol_hands: list[float | None],
    *,
    period: int = DEFAULT_RED_PERIOD,
) -> dict[str, Any]:
    """纯量价「天眼(26)」核心计算。"""
    if period <= 0:
        raise ValueError(f"period must be positive: {period}")
    n = len(closes)
    if len(vol_hands) != n:
        raise ValueError(f"length mismatch: closes={n} vs vol_hands={len(vol_hands)}")
    if n == 0:
        return {"values": [], "delta": [], "sma": [], "period": period}

    sma = tdx_sma(closes, period, 1)
    delta: list[float] = [0.0] * n
    values: list[float] = [0.0] * n
    acc = 0.0
    prev_c: float | None = None
    for i in range(n):
        c = closes[i]
        v = vol_hands[i]
        m = sma[i]
        d_i = 0.0
        if (
            c is not None
            and v is not None
            and m is not None
            and prev_c is not None
            and math.isfinite(float(c))
            and math.isfinite(float(v))
            and float(c) > 0.0
        ):
            cv, vv, mv = float(c), float(v), float(m)
            if cv > prev_c and cv > mv:
                d_i = vv / cv
            elif cv < prev_c and cv < mv:
                d_i = -vv / cv
        if c is not None and math.isfinite(float(c)):
            prev_c = float(c)
        delta[i] = d_i
        acc += d_i
        values[i] = acc
    return {"values": values, "delta": delta, "sma": sma, "period": period}
