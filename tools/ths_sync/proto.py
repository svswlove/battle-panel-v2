# -*- coding: utf-8 -*-
"""纯标准库 RSA PKCS#1 v1.5、multiStorage Protobuf 与同花顺↔面板市场码双向映射。"""
from __future__ import annotations

import base64, os, re
from typing import Any, Sequence

_MARKET_TO_SUFFIX: dict[str, str] = {
    "17": "SH", "18": "SH", "20": "SH", "22": "SH",
    "33": "SZ", "36": "SZ", "38": "SZ",
    "71": "BJ", "151": "BJ",
    "55": "HK", "61": "US",
}


def map_cloud_entry(raw_code: str) -> tuple[str, str] | None:
    """将面板标的代码（如 600519.SH / 510300.SH / 01810.HK）转为同花顺云端 (code, market_type)。"""
    s = str(raw_code or "").strip().upper()
    if not s:
        return None
    if "." in s:
        code, sfx = s.split(".", 1)
    elif len(s) == 6 and s.isdigit():
        code = s
        sfx = "BJ" if (s.startswith("920") or s[0] in ("4", "8")) else ("SH" if s[0] in ("5", "6", "9") else "SZ")
    else:
        return None
    if sfx == "SH" and len(code) == 6 and code.isdigit():
        return (code, "18") if code.startswith(("688", "689")) else ((code, "20") if code.startswith("5") else (code, "17"))
    if sfx == "SZ" and len(code) == 6 and code.isdigit():
        return (code, "38") if code.startswith("30") else ((code, "36") if code.startswith(("15", "16")) else (code, "33"))
    if sfx == "BJ" and len(code) == 6 and code.isdigit():
        return (code, "71")
    if sfx == "HK" and code.isdigit():
        return (f"HK{code[-4:]}" if len(code) == 5 and code.startswith("0") else code, "55")
    if sfx == "US" and re.fullmatch(r"[A-Z0-9._-]{1,12}", code):
        return (code, "61")
    return None


def cloud_entry_to_panel_code(code: str, market_type: str = "") -> str | None:
    """将同花顺云端 (code, market_type) 规整回面板标准代码（如 600519.SH / 002439.SZ / 01810.HK）。"""
    c = str(code or "").strip().upper()
    mt = str(market_type or "").strip()
    if not c:
        return None
    sfx = _MARKET_TO_SUFFIX.get(mt)
    if sfx in ("SH", "SZ", "BJ"):
        return f"{c}.{sfx}" if (len(c) == 6 and c.isdigit()) else None
    if sfx == "HK":
        digits = c[2:] if c.startswith("HK") else c
        return f"{digits.zfill(5)}.HK" if digits.isdigit() and 1 <= len(digits) <= 5 else None
    if sfx == "US":
        return f"{c}.US" if re.fullmatch(r"[A-Z0-9._-]{1,12}", c) else None
    if not mt and len(c) == 6 and c.isdigit():
        if c.startswith("920") or c[0] in ("4", "8"):
            return f"{c}.BJ"
        if c[0] in ("5", "6", "9"):
            return f"{c}.SH"
        if c[0] in ("0", "1", "2", "3"):
            return f"{c}.SZ"
    return None


def _der_read_tlv(data: bytes, off: int) -> tuple[int, bytes, int]:
    tag, first = data[off], data[off + 1]
    off += 2
    if first < 0x80:
        ln = first
    else:
        nbytes = first & 0x7F
        ln = int.from_bytes(data[off : off + nbytes], "big")
        off += nbytes
    return tag, data[off : off + ln], off + ln


def parse_rsa_pubkey_pem(pubkey_pem: str, error_cls: type[Exception] = RuntimeError) -> tuple[int, int]:
    lines = [ln.strip() for ln in pubkey_pem.strip().splitlines() if ln.strip() and not ln.strip().startswith("-----")]
    der = base64.b64decode("".join(lines))
    tag, seq, _ = _der_read_tlv(der, 0)
    if tag != 0x30:
        raise error_cls("公钥 DER 格式异常")
    t1, v1, off = _der_read_tlv(seq, 0)
    if t1 == 0x30:
        t2, bitstr, _ = _der_read_tlv(seq, off)
        if t2 != 0x03 or not bitstr:
            raise error_cls("公钥缺少 BIT STRING")
        t3, rsa_seq, _ = _der_read_tlv(bitstr[1:], 0)
        if t3 != 0x30:
            raise error_cls("RSA 公钥结构异常")
        t_n, n_bytes, off_n = _der_read_tlv(rsa_seq, 0)
        t_e, e_bytes, _ = _der_read_tlv(rsa_seq, off_n)
    else:
        t_n, n_bytes = t1, v1
        t_e, e_bytes, _ = _der_read_tlv(seq, off)
    if t_n != 0x02 or t_e != 0x02:
        raise error_cls("RSA 公钥缺少模数/指数")
    return int.from_bytes(n_bytes, "big"), int.from_bytes(e_bytes, "big")


def rsa_encrypt(pubkey_pem: str, value: str, error_cls: type[Exception] = RuntimeError) -> str:
    n, e = parse_rsa_pubkey_pem(pubkey_pem, error_cls=error_cls)
    k = (n.bit_length() + 7) // 8
    msg = value.encode("utf-8")
    ps_len = k - len(msg) - 3
    if ps_len < 8:
        raise error_cls("待加密凭据超出 RSA 密钥长度")
    ps = bytearray()
    while len(ps) < ps_len:
        ps.extend(b for b in os.urandom(ps_len - len(ps) + 8) if b != 0)
    em = b"\x00\x02" + bytes(ps[:ps_len]) + b"\x00" + msg
    return base64.b64encode(pow(int.from_bytes(em, "big"), e, n).to_bytes(k, "big")).decode("ascii")


def enc_varint(val: int) -> bytes:
    buf = bytearray()
    while val > 127:
        buf.append((val & 0x7F) | 0x80)
        val >>= 7
    buf.append(val & 0x7F)
    return bytes(buf)


def dec_varint(data: bytes, off: int) -> tuple[int, int]:
    val, shift = 0, 0
    while off < len(data):
        b = data[off]
        val |= (b & 0x7F) << shift
        off += 1
        if not (b & 0x80):
            break
        shift += 7
    return val, off


def pb_varint(fnum: int, val: int) -> bytes:
    return enc_varint((fnum << 3) | 0) + enc_varint(val)


def pb_bytes(fnum: int, payload: bytes) -> bytes:
    return enc_varint((fnum << 3) | 2) + enc_varint(len(payload)) + payload


def encode_blockstock(group_name: str, group_type: int, entries: Sequence[tuple[str, str]]) -> bytes:
    gid_b64 = base64.b64encode(group_name.encode("gbk", errors="replace")).decode("ascii")
    codes = "|".join(c for c, _ in entries)
    mtypes = "|".join(m for _, m in entries)
    gdata = pb_bytes(1, gid_b64.encode("ascii")) + pb_bytes(3, f"{codes},{mtypes}".encode("ascii"))
    gpay = pb_bytes(1, pb_varint(1, group_type)) + pb_bytes(3, gdata)
    return pb_bytes(1, gpay)


def parse_bs_group(data: bytes) -> dict[str, Any]:
    off, gtype, gname, items = 0, 0, "", []
    while off < len(data):
        tag, off = dec_varint(data, off)
        fnum, wtype = tag >> 3, tag & 0x07
        if wtype == 0:
            val, off = dec_varint(data, off)
            if fnum == 1:
                gtype = val
        elif wtype == 2:
            ln, off = dec_varint(data, off)
            chunk = data[off : off + ln]
            off += ln
            if fnum == 1 and chunk:
                it, _ = dec_varint(chunk, 0)
                if (it >> 3) == 1:
                    gtype, _ = dec_varint(chunk, 1)
            elif fnum == 3:
                ioff = 0
                while ioff < len(chunk):
                    it, ioff = dec_varint(chunk, ioff)
                    ifn, iwt = it >> 3, it & 0x07
                    if iwt == 2:
                        iln, ioff = dec_varint(chunk, ioff)
                        ic = chunk[ioff : ioff + iln]
                        ioff += iln
                        if ifn == 1:
                            try:
                                gname = base64.b64decode(ic.decode("ascii")).decode("gbk")
                            except Exception:
                                gname = ic.decode("ascii", errors="replace")
                        elif ifn == 3:
                            raw = ic.decode("ascii", errors="replace")
                            if "," in raw:
                                cs, ts = raw.rsplit(",", 1)
                                cl = [x for x in cs.split("|") if x]
                                tl = [x for x in ts.split("|") if x]
                                items = [(c, tl[i] if i < len(tl) else "") for i, c in enumerate(cl)]
                    elif iwt == 0:
                        _, ioff = dec_varint(chunk, ioff)
    return {"name": gname, "group_type": gtype, "items": items}


def parse_blockstock(data: bytes) -> dict[str, Any]:
    off, count, version, groups = 0, 0, 0, []
    while off < len(data):
        tag, off = dec_varint(data, off)
        fnum, wtype = tag >> 3, tag & 0x07
        if wtype == 0:
            val, off = dec_varint(data, off)
            if fnum == 1:
                count = val
            elif fnum == 2:
                version = val
        elif wtype == 2:
            ln, off = dec_varint(data, off)
            chunk = data[off : off + ln]
            off += ln
            if fnum == 3:
                groups.append(parse_bs_group(chunk))
    return {"count": count, "version": version, "groups": groups}
