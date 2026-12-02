#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""tdx_l2_fetch.py — 通达信 L2 `.cah` 拉取客户端（7709 直连）

职责
  在 7709 行情端口上完成「鉴权 -> 取数」两件事：连接到主站、发凭据与身份帧、
  把一只票的一个或多个 700 日窗口原样取回来，落成本地字节与客户端缓存 .cah 完全一致的文件
  （24 字节帧头已剥离，余下即客户端原生格式）。不解析、不聚合、不算指标。

设计初心
  - 取回即字节级等于客户端本地文件，下游解析器不必区分「网上拉的」还是「客户端缓存的」。
  - 服务端单次固定回 700 条，深窗口只能靠「交易日回退偏移」递增的多次请求拼接；
    拼接后断言日期严格升序，切窗假设一旦不成立立刻报错，不带病返回。
  - 协议常量全部来自抓包实测，长度/条数/日期任何一项对不上直接抛错，不做「大概是这个」的猜测。
  - 仓库里不存密钥、不存凭据、不写死主站 IP：凭据由使用者用 tdx_l2_cred.py 自己生成，
    主站列表只从本机客户端的 Connect.cfg 读。能不能公开，取决于这几条守不守得住。

数据源与口径
  - 端点：<HQHOST>:7709。主站列表读 $TDX_HOME/zd_zyb/Connect.cfg 的 [HQHOST] 段。
  - 三次请求：cmd=0x000b 发 280B 凭据 -> cmd=0x0fdb 发 30B 身份帧 -> cmd=0x0fcc 取数据。
  - 响应 = 16B 传输头（B1 CB 74 00 | flag | tag | rsv | cmd | csz | usz）+ csz 字节 zlib；
    解压后 = 24B 帧头（含回显条数/字节数）+ N×88B 记录。
  - 记录 88B/条，偏移 0 是 u32 交易日序号（升序）；每窗口固定 700 条。
  - 请求体 +10 的 u16 是「交易日回退偏移」off：off=0 -> 窗口末条 = 最新交易日；
    off=N -> 窗口末条 = 最新往前 N 个交易日。深窗口按 off=0/700/1400… 逐窗取再升序拼接。
  - 连接限制：同一连接第 11 次 0x0fcc 会被服务端直接断连（计数制，与速率无关），
    本工具按每连接 8 次主动重连（留 2 次余量），相邻请求间隔约 40ms。

上下游
  上游：tdx_l2_cred.py 生成 280B 凭据（--cred-file，默认 _out/l2_cred_blob.bin）；
        $TDX_HOME/zd_zyb/Connect.cfg 提供主站列表；--host 可绕过 cfg 直连指定主站。
  下游：面板 K 线插件读取 .cah 做解析与筹码峰聚合；--verify 只读比对客户端本地 vipdoc。

用法见 --help 或同目录 README.md。
"""
from __future__ import annotations

import argparse
import os
import statistics
import struct
import socket
import sys
import time
import zlib

# ---- 协议常量（抓包实测，勿凭印象修改）----
PREFIX_RESP = b"\xb1\xcb\x74\x00"   # 响应头魔数
TYPE_AUTH = 0x000B                 # 280B 凭据
TYPE_IDENTITY = 0x0FDB             # 30B 身份帧
TYPE_CAH = 0x0FCC                  # .cah 拉取
TAG_AUTH = 0x7B18
TAG_IDENTITY = 0x9918
TAG_CAH = 0xDB08
RSV_AUTH = 0x0100
RSV_IDENTITY = 0x0100
RSV_CAH = 0x0101
BATCH = 700                        # 每窗口记录数（= 0x2bc），服务端固定值
HDR24 = 24                         # 解压后的帧头长度
REC88 = 88                         # 单条记录长度
PER_CONN = 8                       # 每连接 0x0fcc 次数上限（硬上限 10，留 2 次余量）
REQ_GAP = 0.04                     # 同连接相邻请求间隔（秒）
HOST_TRY = 10                      # 候选主站最多试几台

MKT = {"sh": 1, "sz": 0}

# 仓库版不写死任何主站 IP：候选主站全部来自本机 Connect.cfg
SEED_HOSTS: list[str] = []

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, "_out", "l2_cah")          # 落盘目录（.gitignore 已排除）
DEFAULT_CRED = os.path.join(HERE, "_out", "l2_cred_blob.bin")


# ---------------------------------------------------------------- 路径与环境
def tdx_home() -> str | None:
    """通达信安装目录：只认环境变量 TDX_HOME。"""
    p = os.environ.get("TDX_HOME", "").strip().strip('"').strip("'")
    return p or None


def default_cfg() -> str | None:
    """$TDX_HOME/zd_zyb/Connect.cfg；TDX_HOME 未设置时返回 None。"""
    h = tdx_home()
    return os.path.join(h, "zd_zyb", "Connect.cfg") if h else None


def default_vdoc() -> str | None:
    """$TDX_HOME/zd_zyb/vipdoc（客户端数据目录，只读）；TDX_HOME 未设置时返回 None。"""
    h = tdx_home()
    return os.path.join(h, "zd_zyb", "vipdoc") if h else None


def fail(title: str, *lines: str) -> None:
    """统一的「能看懂、能照做」的中文报错出口。"""
    print("[错误] " + title, file=sys.stderr)
    for ln in lines:
        print("       " + ln, file=sys.stderr)
    raise SystemExit(2)


def resolve_cfg(arg_cfg: str | None) -> str:
    """定位 Connect.cfg：--cfg 优先，其次 $TDX_HOME/zd_zyb/Connect.cfg。"""
    p = arg_cfg or default_cfg()
    if not p:
        fail("没有找到通达信主站配置文件。",
             "环境变量 TDX_HOME 未设置，因此无法推算 Connect.cfg 的路径。",
             "请先设置：set TDX_HOME=<你的通达信安装目录>",
             "           PowerShell: $env:TDX_HOME='<你的通达信安装目录>'",
             "该目录下应当有 zd_zyb\\Connect.cfg；也可以用 --cfg 直接指定文件。",
             "若暂时不想读配置，可用 --host ip[:port] 直连一台主站。")
    if not os.path.isfile(p):
        fail("Connect.cfg 不存在：%s" % p,
             "检查 TDX_HOME 是否指向通达信安装目录（其下应有 zd_zyb\\Connect.cfg），",
             "或用 --cfg 指定实际文件路径。")
    return p


def resolve_cred(arg_cred: str | None) -> bytes:
    """读 280B 凭据 blob；缺失时给出生成命令。"""
    p = arg_cred or DEFAULT_CRED
    if not os.path.isfile(p):
        fail("找不到 280 字节凭据文件：%s" % p,
             "凭据不随仓库分发，需要先用同目录的 tdx_l2_cred.py 生成一份：",
             "  python tools/data_sources/tdx_l2_cred.py --token <token> --out tools/data_sources/_out/l2_cred_blob.bin",
             "密钥与 token 的取法见同目录 README.md「先生成凭据」一节。",
             "已有凭据在别处时，用 --cred-file 指定路径。")
    blob = open(p, "rb").read()
    if len(blob) != 280:
        fail("凭据长度不对：%d 字节（应为 280）" % len(blob),
             "该文件可能不是本工具要的 blob，请用 tdx_l2_cred.py 重新生成。")
    return blob


# ---------------------------------------------------------------- 主站列表
def load_hqhosts(cfg_path: str) -> list[tuple[str, int]]:
    """读 Connect.cfg [HQHOST]，返回 (ip, port) 列表，保持 cfg 顺序。"""
    if not os.path.isfile(cfg_path):
        return []
    # Connect.cfg 有重复键，configparser 会炸 -> 手写行解析
    with open(cfg_path, "r", encoding="gbk", errors="replace") as fh:
        lines = fh.read().splitlines()
    kv: dict[str, str] = {}
    in_sec = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("["):
            if in_sec:
                break
            in_sec = s.rstrip("]").lstrip("[").upper() == "HQHOST"
            continue
        if not in_sec or not s or "=" not in s:
            continue
        k, v = s.split("=", 1)
        kv.setdefault(k.strip().upper(), v.strip())
    try:
        n = int(kv.get("HOSTNUM", "0") or 0)
    except ValueError:
        n = 0
    out = []
    for i in range(1, n + 1):
        ip = kv.get("IPADDRESS%02d" % i, "")
        if not ip:
            continue
        try:
            port = int(kv.get("PORT%02d" % i, "7709"))
        except ValueError:
            port = 7709
        out.append((ip, port))
    return out


def candidate_hosts(cfg_path: str | None, force: str | None) -> list[tuple[str, int]]:
    """候选主站：--host 直连优先，否则 SEED_HOSTS + cfg 顺序去重。"""
    if force:
        hp = force.rsplit(":", 1)
        return [(hp[0], int(hp[1]))] if len(hp) == 2 else [(force, 7709)]
    seen, out = set(), []
    for ip, port in [(h, 7709) for h in SEED_HOSTS] + (load_hqhosts(cfg_path) if cfg_path else []):
        if ":" in ip:          # 跳过 IPv6：实测链路不稳
            continue
        if (ip, port) not in seen:
            seen.add((ip, port))
            out.append((ip, port))
    return out


# ---------------------------------------------------------------- 帧编解码
class Conn:
    """一条 7709 连接：12B 请求头 + body / 16B 响应头 + csz 字节（按流重组）。"""

    def __init__(self, ip: str, port: int, timeout: float = 8.0):
        self.ip, self.port, self.timeout = ip, port, timeout
        self.sock = None
        self.buf = bytearray()
        self.seq = 0

    def connect(self):
        t = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        t.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = t
        self.buf.clear()

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None

    def send(self, cmd: int, tag: int, body: bytes, rsv: int) -> int:
        """请求头 = ctrl tag rsv len len cmd（各 u16，小端）。"""
        self.seq += 1
        ctrl = 0x0C00 | (self.seq & 0xFF)
        n = len(body) + 2
        self.sock.sendall(struct.pack("<6H", ctrl, tag, rsv, n, n, cmd) + body)
        return self.seq

    def _fill(self, need: int):
        while len(self.buf) < need:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError("服务端关闭连接（已收 %d 字节，还需 %d）" % (len(self.buf), need))
            self.buf.extend(chunk)

    def recv_frame(self) -> tuple[int, int, int, bytes]:
        self._fill(16)                                  # 16B 传输头
        if bytes(self.buf[:4]) != PREFIX_RESP:
            raise ValueError("响应魔数不对：%s" % bytes(self.buf[:16]).hex(" "))
        flag, tag, rsv, cmd, csz, usz = struct.unpack_from("<6H", self.buf, 4)
        self._fill(16 + csz)                            # 不按固定头长切，按 csz 收满
        body = bytes(self.buf[16:16 + csz])
        del self.buf[:16 + csz]
        if csz != usz:                                  # flag 高字节 0x1c = zlib
            data = zlib.decompress(body)
            if len(data) != usz:
                raise ValueError("解压后长度不符：%d != usz %d" % (len(data), usz))
        else:
            data = body
        return flag, tag, cmd, data

    def request(self, cmd: int, tag: int, body: bytes, rsv: int) -> tuple[int, int, bytes]:
        """发一帧并等到同 cmd 的响应；中间的推送帧直接丢弃。"""
        self.send(cmd, tag, body, rsv)
        while True:
            flag, rtag, rcmd, data = self.recv_frame()
            if rcmd == cmd:
                return flag, rtag, data


# ---------------------------------------------------------------- L2 客户端
def build_identity() -> bytes:
    """30B 身份帧：GBK「通达信」(6) + 5 零 + f32 7.73(4) + 0x04 + 'T\\0' + 'zyb64'(5) + 6 零 + 0x05。"""
    b = "通达信".encode("gbk")
    assert len(b) == 6
    return (b + b"\x00" * 5 + struct.pack("<f", 7.73) + b"\x04" + b"T\x00"
            + b"zyb64" + b"\x00" * 6 + b"\x05")


def build_cah_req(market_byte: int, code: str, offset: int = 0) -> bytes:
    """20B 请求体：市场(1) + 代码(6) + 00 + 条数 u16(700) + 回退偏移 u16 + 8 零。"""
    assert len(code) == 6
    assert 0 <= offset <= 0xFFFF, "offset 超出 u16: %r" % offset
    return (bytes([market_byte]) + code.encode("ascii") + b"\x00"
            + struct.pack("<H", BATCH) + struct.pack("<H", offset) + b"\x00" * 8)


class L2Client:
    """一条连接的完整状态：建连 -> 两段鉴权 -> 反复取数；触到每连接次数上限自动重连。"""

    def __init__(self, ip: str, port: int, cred: bytes, timeout: float = 8.0,
                 verbose: bool = True, per_conn: int = PER_CONN, gap: float = REQ_GAP):
        if len(cred) != 280:
            raise ValueError("凭据必须是 280 字节，实际 %d" % len(cred))
        self.conn = Conn(ip, port, timeout)
        self.cred = cred
        self.verbose = verbose
        self.per_conn = max(1, per_conn)
        self.gap = max(0.0, gap)
        self.calls = 0             # 本连接已发 0x0fcc 次数
        self.reconnects = 0
        self.t_connect = self.t_auth = 0.0

    def _log(self, *a):
        if self.verbose:
            print(*a, flush=True)

    def open(self) -> "L2Client":
        """建连 + 两段鉴权；耗时记入 t_connect / t_auth。"""
        t0 = time.perf_counter()
        self.conn.connect()
        t1 = time.perf_counter()
        _flag, _tag, data = self.conn.request(TYPE_AUTH, TAG_AUTH, self.cred, RSV_AUTH)
        if not data or data[0] != 0x01:
            raise PermissionError("0x000b 被拒：%s" % data[:16].hex(" "))
        t2 = time.perf_counter()
        _flag2, _tag2, data2 = self.conn.request(TYPE_IDENTITY, TAG_IDENTITY,
                                                 build_identity(), RSV_IDENTITY)
        if not data2 or data2[0] != 0x01:
            raise PermissionError("0x0fdb 被拒：%s" % data2[:16].hex(" "))
        t3 = time.perf_counter()
        self.t_connect = t1 - t0
        self.t_auth = t3 - t1
        self.calls = 0
        self._log("  [auth] %s:%d  tcp=%.3fs auth=%.3fs（0x000b+0x0fdb 均放行）"
                  % (self.conn.ip, self.conn.port, self.t_connect, self.t_auth))
        return self

    def close(self):
        self.conn.close()

    def _reconnect(self, why: str):
        self.reconnects += 1
        self._log("  [conn ] %s，重连（第 %d 次重连）" % (why, self.reconnects))
        self.close()
        self.open()

    def fetch_cah(self, code: str, market: str, offset: int = 0) -> bytes:
        """拉一只票的一个 700 日窗口，返回客户端原生 .cah 字节（24B 帧头已剥离）。"""
        if self.calls >= self.per_conn:
            self._reconnect("本连接已发 %d 次 0x0fcc（服务端上限 10 次）" % self.calls)
        if self.calls and self.gap:
            time.sleep(self.gap)
        try:
            return self._fetch_once(code, market, offset)
        except (EOFError, OSError) as e:
            # 连接级失败的兜底：重连一次再试；数据级不符（ValueError）不重试，那是对口径问题
            self._log("  [retry] %s%s offset=%d 失败：%s: %s，重连后重试一次"
                      % (market, code, offset, type(e).__name__, e))
            self._reconnect("上一条连接异常中断")
            return self._fetch_once(code, market, offset)

    def _fetch_once(self, code: str, market: str, offset: int) -> bytes:
        self.calls += 1
        _flag, _tag, data = self.conn.request(TYPE_CAH, TAG_CAH,
                                              build_cah_req(MKT[market], code, offset), RSV_CAH)
        if len(data) < HDR24:
            raise ValueError("0x0fcc 响应过短：%d B" % len(data))
        n = struct.unpack_from("<H", data, 18)[0]             # 24B 头回显条数
        nbytes = struct.unpack_from("<I", data, 20)[0]        # 记录区字节数
        body = data[HDR24:]
        if not body:
            raise ValueError("0x0fcc 回 0 条：offset=%d 超出该票可用历史" % offset)
        if len(body) != nbytes:
            raise ValueError("记录区长度不符：%d != 头声明 %d" % (len(body), nbytes))
        if len(body) % REC88:
            raise ValueError("记录区不是 88 的整数倍：%d" % len(body))
        if n != len(body) // REC88:
            raise ValueError("条数不符：头=%d 实际=%d" % (n, len(body) // REC88))
        return body


# ---------------------------------------------------------------- 工具
def parse_cah_hint(blob: bytes) -> str:
    """极简探读：条数 / 首末交易日序号（用于证明取回来的东西读得懂）。"""
    n = len(blob) // REC88
    if n == 0:
        return "空"
    d0 = struct.unpack_from("<I", blob, 0)[0]
    d1 = struct.unpack_from("<I", blob, (n - 1) * REC88)[0]
    return "条数=%d 首日期=%d 末日期=%d" % (n, d0, d1)


def records_by_date(blob: bytes) -> dict[int, bytes]:
    """88B 记录按日期建索引；用于跨窗口逐字节比对。"""
    return {struct.unpack_from("<I", blob, i * REC88)[0]: blob[i * REC88:(i + 1) * REC88]
            for i in range(len(blob) // REC88)}


def overlap_compare(mine: bytes, disk: bytes, tag: str) -> bool:
    """按日期取交集逐字节比对；窗口完全相同则要求整体相同。"""
    if mine == disk:
        print("  %s 逐字节相同=True（整体 %dB，窗口完全一致）" % (tag, len(mine)))
        return True
    a, b = records_by_date(mine), records_by_date(disk)
    if not a or not b:
        print("  %s 无法比对（空文件）" % tag)
        return False
    common = sorted(set(a) & set(b))
    bad = [d for d in common if a[d] != b[d]]
    print("  %s 整体不同（拉回 %d 条 %s..%s / 本地 %d 条 %s..%s）"
          % (tag, len(a), min(a), max(a), len(b), min(b), max(b)))
    if not common:
        print("     日期无交集，无法判定")
        return False
    print("     重叠 %d 天（%d..%d）逐字节相同=%s%s"
          % (len(common), common[0], common[-1], not bad,
             ("  首差异日期=%d" % bad[0]) if bad else ""))
    return not bad


def fetch_deep(cli: "L2Client", code: str, market: str, records: int,
               verbose: bool = True) -> bytes:
    """取 records 条：按 off=0/700/1400… 逐窗取更早的 700 条，再升序拼接。

    服务端单次固定回 700 条，深窗口只能靠多次请求拼：相邻窗口首尾相接，无重叠无缺口。
    拼接后断言日期严格升序、条数够用，任一不成立即报错——宁可失败也不给错的序列。
    """
    if records <= 0:
        raise ValueError("records 必须为正")
    n_win = (records + BATCH - 1) // BATCH
    wins = []
    for k in range(n_win):
        off = k * BATCH
        blob = cli.fetch_cah(code, market, offset=off)
        n = len(blob) // REC88
        d0 = struct.unpack_from("<I", blob, 0)[0]
        d1 = struct.unpack_from("<I", blob, (n - 1) * REC88)[0]
        if verbose:
            print("  [deep ] %s%s off=%-5d %dB %d 条 %d..%d"
                  % (market, code, off, len(blob), n, d0, d1), flush=True)
        wins.append(blob)
    merged = b"".join(reversed(wins))          # wins 是时间倒序取回的，拼接要反回来
    n = len(merged) // REC88
    ds = [struct.unpack_from("<I", merged, i * REC88)[0] for i in range(n)]
    if any(ds[i] >= ds[i + 1] for i in range(n - 1)):
        raise ValueError("拼接后日期非严格升序，窗口切分假设被打破")
    if n < records:
        raise ValueError("服务端可给的历史不足：需求 %d 条，仅取到 %d 条" % (records, n))
    blob = merged if n == records else merged[(n - records) * REC88:]
    if verbose:
        print("  [deep ] 拼接完成 %d 条 %d..%d (%dB)" % (records, ds[-records], ds[-1], len(blob)),
              flush=True)
    return blob


def local_cah_path(vdoc: str, market: str, code: str) -> str:
    return os.path.join(vdoc, market, "eday", "%s%s.cah" % (market, code))


def norm_code(raw: str) -> tuple[str, str]:
    """'600036' -> ('sh','600036')；也接受 'sh600036' / 'sz000001'。"""
    s = raw.strip().lower()
    if s.startswith(("sh", "sz")) and len(s) == 8:
        return s[:2], s[2:]
    if len(s) != 6 or not s.isdigit():
        raise SystemExit("代码格式不对：%r（要 6 位数字，或 sh/sz + 6 位）" % raw)
    return ("sh" if s[0] in "56" else "sz"), s


def pick_host(cands, cred, timeout, verbose, per_conn=PER_CONN, gap=REQ_GAP):
    """按候选顺序试连 + 鉴权，返回第一台可用的 L2Client。"""
    last = None
    for ip, port in cands[:HOST_TRY]:
        c = L2Client(ip, port, cred, timeout=timeout, verbose=verbose, per_conn=per_conn, gap=gap)
        try:
            c.open()
            return c
        except Exception as e:                      # noqa: BLE001
            last = "%s:%d -> %s: %s" % (ip, port, type(e).__name__, e)
            if verbose:
                print("  [try] %s 失败" % last, flush=True)
            c.close()
    raise SystemExit("所有候选主站都连不上，最后一条：%s" % last)


# ---------------------------------------------------------------- 主流程
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="通达信 L2 .cah 拉取客户端（7709）：鉴权 -> 取 700 日窗口 -> 落原生 .cah 字节",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例：\n"
               "  python tdx_l2_fetch.py --code 600036                     单票一窗（700 条）\n"
               "  python tdx_l2_fetch.py --code 600036 --code 300750       多票复用同一连接\n"
               "  python tdx_l2_fetch.py --code 600036 --records 2100      深窗口 2100 条\n"
               "  python tdx_l2_fetch.py --code 600036 --offset 700        单窗但末条回退 700 个交易日\n"
               "  python tdx_l2_fetch.py --code 600036 --verify            与客户端本地 .cah 逐字节比对\n"
               "\n环境变量：\n"
               "  TDX_HOME   通达信安装目录，用于定位 zd_zyb/Connect.cfg 与 zd_zyb/vipdoc\n")
    ap.add_argument("--code", action="append", default=[], required=True,
                    help="6 位代码，可多次；如 --code 600036 --code sz300750")
    ap.add_argument("--cred-file", default=None,
                    help="280B 凭据 blob 路径（默认 _out/l2_cred_blob.bin，由 tdx_l2_cred.py 生成）")
    ap.add_argument("--offset", type=int, default=0,
                    help="交易日回退偏移：窗口末条 = 最新往前 N 个交易日（0=最新窗口）")
    ap.add_argument("--records", type=int, default=0,
                    help="深窗口总条数（如 1400/2100），按 700 一窗多次取更早窗口后拼接；"
                         "不给 = 单窗口 700 条")
    ap.add_argument("--host", default=None, help="强制主站 ip[:port]，默认读 Connect.cfg [HQHOST]")
    ap.add_argument("--cfg", default=None,
                    help="Connect.cfg 路径（默认 $TDX_HOME/zd_zyb/Connect.cfg）")
    ap.add_argument("--out", default=DEFAULT_OUT, help="落盘目录（默认 tools/data_sources/_out/l2_cah）")
    ap.add_argument("--verify", action="store_true",
                    help="与客户端本地 .cah 逐字节比对（需要 TDX_HOME 指向客户端）")
    ap.add_argument("--vdoc", default=None,
                    help="客户端 vipdoc 根（只读，默认 $TDX_HOME/zd_zyb/vipdoc）")
    ap.add_argument("--bench", action="store_true", help="计时：首票(含建连+鉴权) / 后续票")
    ap.add_argument("--repeat", type=int, default=3, help="bench 轮数，默认 3")
    ap.add_argument("--per-conn", type=int, default=PER_CONN,
                    help="每连接最多发几次 0x0fcc 后主动重连（默认 8，服务端硬上限 10）")
    ap.add_argument("--gap", type=float, default=REQ_GAP,
                    help="同连接相邻请求间隔秒（默认 0.04）")
    ap.add_argument("--timeout", type=float, default=8.0, help="单次 socket 超时秒，默认 8")
    ap.add_argument("--no-write", action="store_true", help="只拉不落盘")
    ap.add_argument("--quiet", action="store_true", help="不打印过程日志")
    a = ap.parse_args(argv)

    verbose = not a.quiet
    codes = [norm_code(x) for x in a.code]
    vdoc = a.vdoc or default_vdoc()

    # 先定位主站（最容易漏配的一步），再读凭据，报错顺序跟着上手顺序走
    if a.host:
        cands = candidate_hosts(None, a.host)
    else:
        cands = candidate_hosts(resolve_cfg(a.cfg), None)
    if not cands:
        fail("没有可用的主站地址。",
             "Connect.cfg 的 [HQHOST] 段没有解析出 IPADDRESS*/PORT*，",
             "或用 --host ip[:port] 直接指定一台主站。")

    cred = resolve_cred(a.cred_file)

    if not a.no_write:
        os.makedirs(a.out, exist_ok=True)

    rows = []          # (market, code, nbytes, path)
    t_first = []       # 首票耗时（从建连前算起，含鉴权）
    t_next = []        # 同连接后续票耗时（单次 0x0fcc 往返 -> 落盘）
    ok = True          # 任一票拉取失败即置 False

    t_all0 = time.perf_counter()
    for r in range(a.repeat if a.bench else 1):
        if verbose:
            print("=== 第 %d/%d 轮 ===" % (r + 1, a.repeat if a.bench else 1))
        t_round = time.perf_counter()
        cli = pick_host(cands, cred, a.timeout, verbose, per_conn=a.per_conn, gap=a.gap)
        try:
            for i, (mkt, code) in enumerate(codes):
                t1 = time.perf_counter()
                try:
                    if a.records:
                        blob = fetch_deep(cli, code, mkt, a.records, verbose=verbose)
                    else:
                        blob = cli.fetch_cah(code, mkt, offset=a.offset)
                except Exception as e:                  # noqa: BLE001
                    ok = False
                    print("  [FAIL] %s%s  %s: %s" % (mkt, code, type(e).__name__, e), flush=True)
                    continue
                t2 = time.perf_counter()
                if i == 0:
                    t_first.append(t2 - t_round)
                    if verbose:
                        print("  [first] %s%s  %dB  含建连+鉴权+拉取 %.3fs (tcp %.3f / auth %.3f)"
                              % (mkt, code, len(blob), t2 - t_round, cli.t_connect, cli.t_auth),
                              flush=True)
                else:
                    t_next.append(t2 - t1)
                    if verbose:
                        print("  [next ] %s%s  %dB  %.3fs" % (mkt, code, len(blob), t2 - t1), flush=True)
                if not a.no_write:
                    tag = ("_%d" % a.records) if a.records else (("_off%d" % a.offset) if a.offset else "")
                    p = os.path.join(a.out, "%s%s%s.cah" % (mkt, code, tag))
                    with open(p, "wb") as fh:
                        fh.write(blob)
                    rows.append((mkt, code, len(blob), p))
                if r == 0 and verbose:
                    print("          %s" % parse_cah_hint(blob), flush=True)
        finally:
            cli.close()
    t_all = time.perf_counter() - t_all0

    # ---- 验收：与客户端本地 .cah 比对
    if a.verify:
        print("\n=== 与客户端本地 .cah 比对 ===")
        if not vdoc or not os.path.isdir(vdoc):
            print("  跳过：%s" % ("没有 TDX_HOME，推不出 vipdoc 路径" if not vdoc
                                 else "vipdoc 目录不存在：%s" % vdoc))
            print("  可比对的前提是同一台机装过客户端并缓存过这只票；只想要数据时不传 --verify 即可。")
        else:
            for mkt, code, _n, p in rows:
                loc = local_cah_path(vdoc, mkt, code)
                if not os.path.isfile(loc):
                    print("  %s%s  本地无此文件（客户端没缓存过），只做结构校验" % (mkt, code))
                    continue
                ok &= overlap_compare(open(p, "rb").read(), open(loc, "rb").read(), "%s%s" % (mkt, code))

    if a.bench and t_first:
        print("\n=== 计时（各 %d 次中位数）===" % len(t_first))
        print("  首票(建连+鉴权+拉取): 中位 %.3fs  全部=%s"
              % (statistics.median(t_first), ["%.3f" % x for x in t_first]))
        if t_next:
            print("  同连接后续票        : 中位 %.3fs  全部=%s"
                  % (statistics.median(t_next), ["%.3f" % x for x in t_next]))

    print("\n累计 %.1fs；落盘目录 %s" % (t_all, a.out if not a.no_write else "(未写)"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
