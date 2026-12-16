#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""tdx_l2_cred.py — 生成通达信 L2 凭据 blob（cmd=0x000b 的 280B Blowfish-ECB 密文）。"""
from __future__ import annotations

import argparse, os, re, struct, sys

try:
    from . import _util as _u
except ImportError:
    import _util as _u

try:
    from Crypto.Cipher import Blowfish
except ImportError:  # pragma: no cover
    print("[错误] 缺少依赖 pycryptodome。安装：pip install pycryptodome", file=sys.stderr)
    raise SystemExit(2)

KEY_LEN, BLOB_LEN, TOKEN_LEN = 20, 280, 12
fail = _u.fail

def _parse_key(raw: bytes, src: str) -> bytes:
    if len(raw) == KEY_LEN:
        return raw
    hexish = re.sub(r"[\s:_\-]|^0[xX]", "", raw.decode("ascii", "ignore").strip())
    if re.fullmatch(r"[0-9a-fA-F]{40}", hexish):
        return bytes.fromhex(hexish)
    fail(f"密钥长度不对（{src}）：{len(raw)}B，需 20B ASCII 或 40 位十六进制。")

def load_key(key_file: str | None) -> bytes:
    if key_file:
        if not os.path.isfile(key_file):
            fail(f"密钥文件不存在：{key_file}")
        return _parse_key(open(key_file, "rb").read(), f"文件 {key_file}")
    if env := os.environ.get("TDX_L2_KEY", "").strip():
        return _parse_key(env.encode("ascii", "ignore"), "环境变量 TDX_L2_KEY")
    fail("缺少 20B Blowfish 密钥（请通过 TDX_L2_KEY 或 --key-file 提供）。")

def make_plain(token: bytes, counter: int) -> bytearray:
    p = bytearray(BLOB_LEN)
    p[0x70:0x75] = b"\x04\x01\x04\x01\x06"
    p[0x76:0x83] = struct.pack("<ff", 7.73, 6.04) + b"\x01\x01\x01\x01\x01"
    p[0xB0] = 0x02
    p[0xB1:0xB1 + TOKEN_LEN] = token.ljust(TOKEN_LEN, b"\x00")[:TOKEN_LEN]
    p[0xBE:0xC2] = b"sso\x00"
    p[0x114:0x118] = struct.pack("<I", counter & 0xFFFFFFFF)
    return p

def _sw4(b: bytes) -> bytes:
    return b[0:4][::-1] + b[4:8][::-1]
def encrypt(plain: bytes, key: bytes) -> bytes:
    c = Blowfish.new(key, Blowfish.MODE_ECB)
    return b"".join(_sw4(c.encrypt(_sw4(plain[i:i + 8]))) for i in range(0, len(plain), 8))
def decrypt(ct: bytes, key: bytes) -> bytes:
    c = Blowfish.new(key, Blowfish.MODE_ECB)
    return b"".join(_sw4(c.decrypt(_sw4(ct[i:i + 8]))) for i in range(0, len(ct), 8))
def check_blob(path: str, key: bytes) -> int:
    if not os.path.isfile(path):
        fail(f"文件不存在：{path}")
    ct = open(path, "rb").read()
    if len(ct) != BLOB_LEN:
        fail(f"blob 长度不对：{len(ct)}B（应为 {BLOB_LEN}B）")
    p = decrypt(ct, key)
    tail_zero = sum(b != 0 for b in p[0xC2:0x114])
    tok = bytes(p[0xB1:0xB1 + TOKEN_LEN]).rstrip(b"\x00").decode("ascii", "replace")
    masked = (tok[:2] + "*" * (len(tok) - 4) + tok[-2:]) if len(tok) >= 6 else "***"
    cnt = struct.unpack_from("<I", p, 0x114)[0]
    print(f"[check] {path} len={len(ct)}B ver={struct.unpack_from('<f', p, 0x76)[0]:.2f} token={masked} counter=0x{cnt:08X} tail_nz={tail_zero}")
    return 0 if tail_zero == 0 else 1

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成通达信 L2 凭据 blob（280B）")
    default_out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_out", "l2_cred_blob.bin")
    for opt, kw in (("--token", {}), ("--counter", {"default": "0x0A72"}), ("--out", {"default": default_out}), ("--key-file", {}), ("--check", {"metavar": "BLOB"})):
        ap.add_argument(opt, **kw)
    a = ap.parse_args(argv)
    key = load_key(a.key_file)
    if a.check:
        return check_blob(a.check, key)
    tok = (a.token or os.environ.get("TDX_L2_TOKEN", "")).strip().encode("ascii", "ignore")
    if not tok or len(tok) > TOKEN_LEN:
        fail(f"缺少合法 --token（1..{TOKEN_LEN}B ASCII，或 TDX_L2_TOKEN）。")
    try:
        counter = int(str(a.counter), 0)
    except ValueError:
        fail(f"--counter 非法整数：{a.counter!r}")
    plain = bytes(make_plain(tok, counter))
    blob = encrypt(plain, key)
    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    open(out, "wb").write(blob)
    print(f"[gen] {out} ({len(blob)}B, token={len(tok)}B, counter={counter}) 回转={'一致' if bytes(decrypt(blob, key)) == plain else '不一致'}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
