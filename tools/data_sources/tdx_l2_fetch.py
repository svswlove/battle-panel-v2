#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""tdx_l2_fetch.py — 通达信 L2 `.cah` 拉取客户端（7709 直连）。"""
from __future__ import annotations

import argparse, os, socket, statistics, struct, sys, time, zlib

try:
    from . import _util as _u
except ImportError:
    import _util as _u

fail = _u.fail
PREFIX_RESP = b"\xb1\xcb\x74\x00"
TYPE_AUTH, TYPE_IDENTITY, TYPE_CAH = 0x000B, 0x0FDB, 0x0FCC
TAG_AUTH, TAG_IDENTITY, TAG_CAH = 0x7B18, 0x9918, 0xDB08
RSV_AUTH, RSV_IDENTITY, RSV_CAH = 0x0100, 0x0100, 0x0101
BATCH, HDR24, REC88, PER_CONN, REQ_GAP, HOST_TRY = 700, 24, 88, 8, 0.04, 10
MKT, SEED_HOSTS = {"sh": 1, "sz": 0}, []
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT, DEFAULT_CRED = os.path.join(HERE, "_out", "l2_cah"), os.path.join(HERE, "_out", "l2_cred_blob.bin")

def tdx_home() -> str | None:
    return os.environ.get("TDX_HOME", "").strip().strip('"').strip("'") or None
def default_cfg() -> str | None:
    return os.path.join(h, "zd_zyb", "Connect.cfg") if (h := tdx_home()) else None
def default_vdoc() -> str | None:
    return os.path.join(h, "zd_zyb", "vipdoc") if (h := tdx_home()) else None
def resolve_cfg(arg_cfg: str | None) -> str:
    p = arg_cfg or default_cfg()
    if not p or not os.path.isfile(p):
        fail(f"Connect.cfg 不可用：{p or '未设 TDX_HOME'}，请设 TDX_HOME 或传 --cfg / --host。")
    return p
def resolve_cred(arg_cred: str | None) -> bytes:
    p = arg_cred or DEFAULT_CRED
    if not os.path.isfile(p):
        fail(f"找不到 280B 凭据文件：{p}")
    blob = open(p, "rb").read()
    if len(blob) != 280:
        fail(f"凭据长度不对：{len(blob)}B（应为 280B）")
    return blob

def load_hqhosts(cfg_path: str) -> list[tuple[str, int]]:
    if not os.path.isfile(cfg_path):
        return []
    kv, in_sec = {}, False
    for ln in open(cfg_path, "r", encoding="gbk", errors="replace").read().splitlines():
        s = ln.strip()
        if s.startswith("["):
            if in_sec:
                break
            in_sec = s.strip("[]").upper() == "HQHOST"
        elif in_sec and "=" in s:
            k, v = s.split("=", 1)
            kv.setdefault(k.strip().upper(), v.strip())
    n = int(kv.get("HOSTNUM", "0") or 0) if str(kv.get("HOSTNUM", "0")).isdigit() else 0
    return [(ip, int(kv.get(f"PORT{i:02d}", "7709")) if str(kv.get(f"PORT{i:02d}", "")).isdigit() else 7709)
            for i in range(1, n + 1) if (ip := kv.get(f"IPADDRESS{i:02d}", ""))]

def candidate_hosts(cfg_path: str | None, force: str | None) -> list[tuple[str, int]]:
    if force:
        hp = force.rsplit(":", 1)
        return [(hp[0], int(hp[1]))] if len(hp) == 2 else [(force, 7709)]
    seen, out = set(), []
    for ip, port in [(h, 7709) for h in SEED_HOSTS] + (load_hqhosts(cfg_path) if cfg_path else []):
        if ":" not in ip and (ip, port) not in seen:
            seen.add((ip, port))
            out.append((ip, port))
    return out

class Conn:
    def __init__(self, ip: str, port: int, timeout: float = 8.0):
        self.ip, self.port, self.timeout, self.sock, self.buf, self.seq = ip, port, timeout, None, bytearray(), 0
    def connect(self):
        self.sock = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf.clear()
    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None
    def send(self, cmd: int, tag: int, body: bytes, rsv: int) -> int:
        self.seq += 1
        n = len(body) + 2
        self.sock.sendall(struct.pack("<6H", 0x0C00 | (self.seq & 0xFF), tag, rsv, n, n, cmd) + body)
        return self.seq
    def _fill(self, need: int):
        while len(self.buf) < need:
            if not (chunk := self.sock.recv(65536)):
                raise EOFError(f"连接关闭（已收 {len(self.buf)}B / 需 {need}B）")
            self.buf.extend(chunk)
    def recv_frame(self) -> tuple[int, int, int, bytes]:
        self._fill(16)
        if bytes(self.buf[:4]) != PREFIX_RESP:
            raise ValueError(f"响应魔数不对：{bytes(self.buf[:16]).hex(' ')}")
        flag, tag, _rsv, cmd, csz, usz = struct.unpack_from("<6H", self.buf, 4)
        self._fill(16 + csz)
        body = bytes(self.buf[16:16 + csz])
        del self.buf[:16 + csz]
        data = zlib.decompress(body) if csz != usz else body
        if csz != usz and len(data) != usz:
            raise ValueError(f"解压长度不符：{len(data)} != {usz}")
        return flag, tag, cmd, data
    def request(self, cmd: int, tag: int, body: bytes, rsv: int) -> tuple[int, int, bytes]:
        self.send(cmd, tag, body, rsv)
        while True:
            flag, rtag, rcmd, data = self.recv_frame()
            if rcmd == cmd:
                return flag, rtag, data

def build_identity() -> bytes:
    return "通达信".encode("gbk") + b"\x00" * 5 + struct.pack("<f", 7.73) + b"\x04T\x00zyb64" + b"\x00" * 6 + b"\x05"
def build_cah_req(market_byte: int, code: str, offset: int = 0) -> bytes:
    assert len(code) == 6 and 0 <= offset <= 0xFFFF
    return bytes([market_byte]) + code.encode("ascii") + b"\x00" + struct.pack("<HH", BATCH, offset) + b"\x00" * 8

class L2Client:
    def __init__(self, ip: str, port: int, cred: bytes, timeout: float = 8.0, verbose: bool = True, per_conn: int = PER_CONN, gap: float = REQ_GAP):
        if len(cred) != 280:
            raise ValueError(f"凭据必须是 280B，实际 {len(cred)}B")
        self.conn, self.cred, self.verbose = Conn(ip, port, timeout), cred, verbose
        self.per_conn, self.gap, self.calls, self.reconnects = max(1, per_conn), max(0.0, gap), 0, 0
        self.t_connect = self.t_auth = 0.0
    def open(self) -> "L2Client":
        t0 = time.perf_counter()
        self.conn.connect()
        t1 = time.perf_counter()
        for cmd, tag, body, rsv, lbl in ((TYPE_AUTH, TAG_AUTH, self.cred, RSV_AUTH, "0x000b"), (TYPE_IDENTITY, TAG_IDENTITY, build_identity(), RSV_IDENTITY, "0x0fdb")):
            _, _, data = self.conn.request(cmd, tag, body, rsv)
            if not data or data[0] != 0x01:
                raise PermissionError(f"{lbl} 被拒：{data[:16].hex(' ')}")
        self.t_connect, self.t_auth, self.calls = t1 - t0, time.perf_counter() - t1, 0
        return self
    def close(self):
        self.conn.close()
    def _reconnect(self):
        self.reconnects += 1
        self.close()
        self.open()
    def fetch_cah(self, code: str, market: str, offset: int = 0) -> bytes:
        if self.calls >= self.per_conn:
            self._reconnect()
        if self.calls and self.gap:
            time.sleep(self.gap)
        try:
            return self._fetch_once(code, market, offset)
        except (EOFError, OSError):
            self._reconnect()
            return self._fetch_once(code, market, offset)
    def _fetch_once(self, code: str, market: str, offset: int) -> bytes:
        self.calls += 1
        _, _, data = self.conn.request(TYPE_CAH, TAG_CAH, build_cah_req(MKT[market], code, offset), RSV_CAH)
        if len(data) < HDR24:
            raise ValueError(f"0x0fcc 响应过短：{len(data)}B")
        n, nbytes = struct.unpack_from("<HI", data, 18)
        body = data[HDR24:]
        if not body or len(body) != nbytes or len(body) % REC88 or n != len(body) // REC88:
            raise ValueError(f"0x0fcc 校验失败：len={len(body)} n={n} nbytes={nbytes} off={offset}")
        return body

def parse_cah_hint(blob: bytes) -> str:
    n = len(blob) // REC88
    return f"条数={n} 首={struct.unpack_from('<I', blob, 0)[0]} 末={struct.unpack_from('<I', blob, (n - 1) * REC88)[0]}" if n else "空"
def records_by_date(blob: bytes) -> dict[int, bytes]:
    return {struct.unpack_from("<I", blob, i * REC88)[0]: blob[i * REC88:(i + 1) * REC88] for i in range(len(blob) // REC88)}
def overlap_compare(mine: bytes, disk: bytes, tag: str) -> bool:
    if mine == disk:
        return True
    a, b = records_by_date(mine), records_by_date(disk)
    common = sorted(set(a) & set(b))
    return bool(common) and all(a[d] == b[d] for d in common)
def fetch_deep(cli: "L2Client", code: str, market: str, records: int, verbose: bool = True) -> bytes:
    if records <= 0:
        raise ValueError("records 必须为正")
    merged = b"".join(reversed([cli.fetch_cah(code, market, offset=k * BATCH) for k in range((records + BATCH - 1) // BATCH)]))
    n = len(merged) // REC88
    ds = [struct.unpack_from("<I", merged, i * REC88)[0] for i in range(n)]
    if any(ds[i] >= ds[i + 1] for i in range(n - 1)) or n < records:
        raise ValueError(f"拼接失败：n={n} records={records}")
    return merged if n == records else merged[(n - records) * REC88:]
def local_cah_path(vdoc: str, market: str, code: str) -> str:
    return os.path.join(vdoc, market, "eday", f"{market}{code}.cah")
def norm_code(raw: str) -> tuple[str, str]:
    s = raw.strip().lower()
    if s.startswith(("sh", "sz")) and len(s) == 8:
        return s[:2], s[2:]
    if len(s) != 6 or not s.isdigit():
        raise SystemExit(f"代码格式不对：{raw!r}")
    return ("sh" if s[0] in "56" else "sz"), s

def pick_host(cands, cred, timeout, verbose, per_conn=PER_CONN, gap=REQ_GAP):
    last = None
    for ip, port in cands[:HOST_TRY]:
        c = L2Client(ip, port, cred, timeout=timeout, verbose=verbose, per_conn=per_conn, gap=gap)
        try:
            return c.open()
        except Exception as e:  # noqa: BLE001
            last = f"{ip}:{port} -> {type(e).__name__}: {e}"
            c.close()
    raise SystemExit(f"所有候选主站都连不上：{last}")

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="通达信 L2 .cah 拉取客户端（7709）")
    ap.add_argument("--code", action="append", default=[], required=True)
    for opt, kw in (("--cred-file", {}), ("--offset", {"type": int, "default": 0}), ("--records", {"type": int, "default": 0}),
                    ("--host", {}), ("--cfg", {}), ("--out", {"default": DEFAULT_OUT}), ("--verify", {"action": "store_true"}),
                    ("--vdoc", {}), ("--bench", {"action": "store_true"}), ("--repeat", {"type": int, "default": 3}),
                    ("--per-conn", {"type": int, "default": PER_CONN}), ("--gap", {"type": float, "default": REQ_GAP}),
                    ("--timeout", {"type": float, "default": 8.0}), ("--no-write", {"action": "store_true"}), ("--quiet", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    a = ap.parse_args(argv)
    verbose, codes, vdoc = not a.quiet, [norm_code(x) for x in a.code], a.vdoc or default_vdoc()
    cands = candidate_hosts(None, a.host) if a.host else candidate_hosts(resolve_cfg(a.cfg), None)
    if not cands:
        fail("没有可用的主站地址。")
    cred = resolve_cred(a.cred_file)
    if not a.no_write:
        os.makedirs(a.out, exist_ok=True)
    rows, t_first, t_next, ok, t_all0 = [], [], [], True, time.perf_counter()
    for r in range(a.repeat if a.bench else 1):
        t_round = time.perf_counter()
        cli = pick_host(cands, cred, a.timeout, verbose, per_conn=a.per_conn, gap=a.gap)
        try:
            for i, (mkt, code) in enumerate(codes):
                t1 = time.perf_counter()
                try:
                    blob = fetch_deep(cli, code, mkt, a.records, verbose=verbose) if a.records else cli.fetch_cah(code, mkt, offset=a.offset)
                except Exception as e:  # noqa: BLE001
                    ok = False
                    print(f"  [FAIL] {mkt}{code} {type(e).__name__}: {e}", flush=True)
                    continue
                (t_first if i == 0 else t_next).append(time.perf_counter() - (t_round if i == 0 else t1))
                if not a.no_write:
                    tag = f"_{a.records}" if a.records else (f"_off{a.offset}" if a.offset else "")
                    p = os.path.join(a.out, f"{mkt}{code}{tag}.cah")
                    open(p, "wb").write(blob)
                    rows.append((mkt, code, len(blob), p))
                if r == 0 and verbose:
                    print(f"  {mkt}{code} {len(blob)}B {parse_cah_hint(blob)}", flush=True)
        finally:
            cli.close()
    if a.verify and vdoc and os.path.isdir(vdoc):
        for mkt, code, _n, p in rows:
            if os.path.isfile(loc := local_cah_path(vdoc, mkt, code)):
                ok &= overlap_compare(open(p, "rb").read(), open(loc, "rb").read(), f"{mkt}{code}")
    if a.bench and t_first:
        print(f"中位耗时：首票 {statistics.median(t_first):.3f}s" + (f" / 后续 {statistics.median(t_next):.3f}s" if t_next else ""))
    print(f"累计 {time.perf_counter() - t_all0:.1f}s；落盘目录 {a.out if not a.no_write else '(未写)'}")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
