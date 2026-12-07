#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""tdx_l2_cred.py — 生成通达信 L2 凭据 blob（cmd=0x000b 的 280 字节）

职责
  把「280B 明文布局 + Blowfish-ECB 加密」两步做成一条命令：给定 token 与 counter，
  输出 280 字节密文 blob，喂给 tdx_l2_fetch.py 的 --cred-file。

设计初心
  仓库里绝不出现密钥字面量。密钥是客户端二进制里的硬编码常量（TdxW.exe .rdata，
  RVA 0x90B0E0，20 字节），属于使用者本机客户端的一部分，只该由使用者自己取、自己用。
  所以这里保留算法与明文布局（可公开、可复核），把密钥和 token 全部外置到
  环境变量 / 参数：缺了就报错并说清去哪儿取，绝不内置默认值。

数据源与口径
  - 算法：标准 Blowfish-ECB；唯一变体是每个 8 字节块内两个 32 位半块按小端解释
    （等价于：每个 4 字节半块先反转，再进标准 Blowfish）。
  - 明文 280B，除下列字段外全 0（偏移均为请求体内的 buf 偏移）：
      0x70..0x73  = 04 01 04 01        两个 word 0x0104
      0x74        = 06                  TdxZDVersion = 6（对应 Connect.cfg [Version]）
      0x76..0x79  = f32 7.73            客户端版本号
      0x7A..0x7D  = f32 6.04            atof("6.04")
      0x7E        = 01
      0x7F..0x80  = 01 01               word 0x0101
      0x81        = 01
      0x82        = 01
      0xB0        = 02
      0xB1..0xBC  = SSO token（12 字节 ASCII，不足补零）
      0xBE..0xC1  = "sso\\0"
      0x114..0x117= counter（u32；服务端不校验，填 0 也能过）
  - 口径说明：算法与布局是对本机客户端离线复刻、逐字节对齐抓包的结果；
    token 在同机多次重启后保持不变，换机是否变未知（未验证）。

上下游
  上游：--token（客户端 SSO token）、TDX_L2_KEY 或 --key-file（20 字节密钥）。
  下游：tdx_l2_fetch.py --cred-file。

用法：
  set TDX_L2_KEY=<20 字节密钥>
  python tdx_l2_cred.py --token <12 字节 token> --out tools/data_sources/_out/l2_cred_blob.bin
  python tdx_l2_cred.py --check tools/data_sources/_out/l2_cred_blob.bin    # 回转校验
"""
from __future__ import annotations

import argparse
import os
import re
import struct
import sys

try:
    from Crypto.Cipher import Blowfish
except ImportError:                                     # pragma: no cover
    print("[错误] 缺少依赖 pycryptodome。", file=sys.stderr)
    print("       安装：pip install pycryptodome", file=sys.stderr)
    raise SystemExit(2)

KEY_LEN = 20
BLOB_LEN = 280
TOKEN_LEN = 12


def fail(title: str, *lines: str) -> None:
    """统一的「能看懂、能照做」的中文报错出口。"""
    print("[错误] " + title, file=sys.stderr)
    for ln in lines:
        print("       " + ln, file=sys.stderr)
    raise SystemExit(2)


# ---------------------------------------------------------------- 密钥
def _parse_key(raw: bytes, src: str) -> bytes:
    """20 字节密钥：既接受直接 20 字节 ASCII，也接受 40 位十六进制文本。"""
    if len(raw) == KEY_LEN:
        return raw
    txt = raw.decode("ascii", "ignore").strip()
    hexish = re.sub(r"[\s:_\-]|^0[xX]", "", txt)
    if re.fullmatch(r"[0-9a-fA-F]{40}", hexish):
        return bytes.fromhex(hexish)
    fail("密钥长度不对（来自 %s）：%d 字节 / %d 字符" % (src, len(raw), len(txt)),
         "密钥是 20 字节常量，写成十六进制则是 40 个字符。",
         "直接给 20 字节 ASCII 原文，或给 40 位十六进制文本都可以。")


def load_key(key_file: str | None) -> bytes:
    """密钥来源：--key-file 优先，其次环境变量 TDX_L2_KEY；都没有就教用户自己取。"""
    if key_file:
        if not os.path.isfile(key_file):
            fail("密钥文件不存在：%s" % key_file)
        return _parse_key(open(key_file, "rb").read(), "文件 %s" % key_file)

    env = os.environ.get("TDX_L2_KEY", "").strip()
    if env:
        return _parse_key(env.encode("ascii", "ignore"), "环境变量 TDX_L2_KEY")

    fail("没有拿到 Blowfish 密钥（20 字节）。",
         "本仓库不保存这个密钥：它是通达信客户端二进制里的硬编码常量，需要你自己从本机客户端取一次。",
         "位置：TdxW.exe 的 .rdata 段，RVA 0x90B0E0，20 字节 ASCII。",
         "取法举例：用十六进制编辑器 / 调试器跳到该 RVA 读 20 字节，或按文件偏移换算后读。",
         "到手后二选一：",
         "  1) 环境变量：set TDX_L2_KEY=<20 字节密钥>",
         "               PowerShell: $env:TDX_L2_KEY='<20 字节密钥>'",
         "  2) 存成文件：--key-file <路径>（文件内容为 20 字节原文或 40 位十六进制）",
         "密钥只在本机用：不要提交、不要贴进 issue、不要发给别人。")


# ---------------------------------------------------------------- 明文布局
def make_plain(token: bytes, counter: int) -> bytearray:
    """按实测布局拼 280 字节明文；未列出的字节保持 0。"""
    p = bytearray(BLOB_LEN)
    p[0x70:0x74] = b"\x04\x01\x04\x01"                     # buf+0x72 / buf+0x74 两个 word 0x0104
    p[0x74] = 0x06                                         # buf+0x76 TdxZDVersion = 6
    p[0x76:0x7A] = struct.pack("<f", 7.73)                 # buf+0x78 版本号
    p[0x7A:0x7E] = struct.pack("<f", 6.04)                 # buf+0x7C atof("6.04")
    p[0x7E] = 1                                            # buf+0x80
    p[0x7F:0x81] = b"\x01\x01"                             # buf+0x81 word 0x0101
    p[0x81] = 1                                            # buf+0x83
    p[0x82] = 1                                            # buf+0x84
    p[0xB0] = 0x02                                         # buf+0xB2
    p[0xB1:0xB1 + TOKEN_LEN] = token.ljust(TOKEN_LEN, b"\x00")[:TOKEN_LEN]   # buf+0xB3 SSO token
    p[0xBE:0xC2] = b"sso\x00"                              # buf+0xC0
    p[0x114:0x118] = struct.pack("<I", counter & 0xFFFFFFFF)   # buf+0x116 counter
    return p


def _sw4(b: bytes) -> bytes:
    """8 字节块内两个 32 位半块各按小端解释（= 每个 4 字节半块反转）。"""
    return b[0:4][::-1] + b[4:8][::-1]


def encrypt(plain: bytes, key: bytes) -> bytes:
    c = Blowfish.new(key, Blowfish.MODE_ECB)
    return b"".join(_sw4(c.encrypt(_sw4(plain[i:i + 8]))) for i in range(0, len(plain), 8))


def decrypt(ct: bytes, key: bytes) -> bytes:
    c = Blowfish.new(key, Blowfish.MODE_ECB)
    return b"".join(_sw4(c.decrypt(_sw4(ct[i:i + 8]))) for i in range(0, len(ct), 8))


# ---------------------------------------------------------------- 校验
def check_blob(path: str, key: bytes) -> int:
    """把 blob 解回来，打印关键字段，用于确认「生成-加密」这一路没跑歪。"""
    if not os.path.isfile(path):
        fail("文件不存在：%s" % path)
    ct = open(path, "rb").read()
    if len(ct) != BLOB_LEN:
        fail("blob 长度不对：%d 字节（应为 %d）" % (len(ct), BLOB_LEN))
    p = decrypt(ct, key)
    tail_zero = 0
    for b in p[0xC2:0x114]:
        tail_zero += (b != 0)
    print("[check] %s" % path)
    print("  长度            = %d 字节" % len(ct))
    print("  word(0x70)      = %s" % p[0x70:0x74].hex(" "))
    print("  TdxZDVersion    = %d" % p[0x74])
    print("  版本 f32(0x76)  = %.2f" % struct.unpack_from("<f", p, 0x76)[0])
    print("  f32(0x7A)       = %.2f" % struct.unpack_from("<f", p, 0x7A)[0])
    tok = bytes(p[0xB1:0xB1 + TOKEN_LEN]).rstrip(b"\x00")
    raw_tok = tok.decode("ascii", "replace")
    masked_tok = (raw_tok[:2] + "*" * (len(raw_tok) - 4) + raw_tok[-2:]) if len(raw_tok) >= 6 else "***"
    print("  token(0xB1)     = %s（%d 字节）" % (masked_tok, len(tok)))
    print("  sso(0xBE)       = %s" % bytes(p[0xBE:0xC2]))
    print("  counter(0x114)  = %d (0x%08X)"
          % (struct.unpack_from("<I", p, 0x114)[0], struct.unpack_from("<I", p, 0x114)[0]))
    print("  0xC2..0x114 非零字节数 = %d（应为 0）" % tail_zero)
    return 0 if tail_zero == 0 else 1


# ---------------------------------------------------------------- 入口
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="生成通达信 L2 凭据 blob（cmd=0x000b 的 280B）；密钥不内置，靠 TDX_L2_KEY / --key-file 提供",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例：\n"
               "  set TDX_L2_KEY=<20 字节密钥>\n"
               "  python tdx_l2_cred.py --token <12 字节 token> --out tools/data_sources/_out/l2_cred_blob.bin\n"
               "  python tdx_l2_cred.py --check tools/data_sources/_out/l2_cred_blob.bin\n")
    ap.add_argument("--token", default=None,
                    help="客户端 SSO token，12 字节 ASCII（也可用环境变量 TDX_L2_TOKEN）")
    ap.add_argument("--counter", default="0x0A72",
                    help="明文 0x114 的 u32 计数，默认 0x0A72；服务端不校验，填 0 也能过")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                  "_out", "l2_cred_blob.bin"),
                    help="输出路径（默认 _out/l2_cred_blob.bin）")
    ap.add_argument("--key-file", default=None,
                    help="密钥文件（20 字节原文或 40 位十六进制）；不给则读环境变量 TDX_L2_KEY")
    ap.add_argument("--check", default=None, metavar="BLOB",
                    help="只校验：把已有 blob 解回明文并打印关键字段")
    a = ap.parse_args(argv)

    key = load_key(a.key_file)

    if a.check:
        return check_blob(a.check, key)

    token = (a.token or os.environ.get("TDX_L2_TOKEN", "")).strip()
    if not token:
        fail("缺少 --token（客户端 SSO token，12 字节 ASCII）。",
             "取法：客户端登录后从内存或一次抓包里读一次即可；同一台机上多次重启后保持一致。",
             "也可以先写进环境变量 TDX_L2_TOKEN 再跑本脚本。",
             "token 属于账号凭据，只在本机用，不要提交或外发。")
    tok = token.encode("ascii", "ignore")
    if not tok:
        fail("token 不是 ASCII：%r" % a.token)
    if len(tok) > TOKEN_LEN:
        fail("token 超过 %d 字节：%d 字节" % (TOKEN_LEN, len(tok)),
             "明文里 token 字段只有 12 字节，多出来的会被截断，请确认取到的是正确的那个。")

    try:
        counter = int(str(a.counter), 0)
    except ValueError:
        fail("--counter 不是合法整数：%r" % a.counter)

    blob = encrypt(bytes(make_plain(tok, counter)), key)
    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(blob)
    print("[gen] %s  (%d 字节, token=%d 字节, counter=%d)"
          % (out, len(blob), len(tok), counter))
    rt = decrypt(blob, key)
    print("[gen] 回转校验 = %s" % ("一致" if bytes(rt) == bytes(make_plain(tok, counter)) else "不一致（算法有偏差）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
