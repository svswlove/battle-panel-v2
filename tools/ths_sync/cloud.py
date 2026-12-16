# -*- coding: utf-8 -*-
"""同花顺云端自选会话、真实判活、顺手 Set-Cookie 保活与双协议自适应读写。"""
from __future__ import annotations

import base64, contextlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request, uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.core import paths  # noqa: E402
from tools.ths_sync.browser_auth import browser_login_capture, find_browser_exe  # noqa: E402
from tools.ths_sync.proto import (  # noqa: E402
    cloud_entry_to_panel_code,
    encode_blockstock,
    map_cloud_entry,
    parse_blockstock,
    rsa_encrypt,
)

AUTH_BASE = "https://auth.10jqka.com.cn"
UPASS_BASE = "https://upass.10jqka.com.cn"
API_BASE = "https://ugc.10jqka.com.cn"
MULTI_STORAGE_URL = "https://cs.10jqka.com.cn/multiStorage"
LOGIN_UA = "同花顺/7.0.10 CFNetwork/1333.0.4 Darwin/21.5.0"
API_UA = (
    "Hexin_Gphone/11.28.03 (Royal Flush) hxtheme/0 innerversion/G037.09.028.1.32 "
    "followPhoneSystemTheme/0 userid/000000000 getHXAPPAccessibilityMode/0 "
    "hxNewFont/1 isVip/0 getHXAPPFontSetting/normal getHXAPPAdaptOldSetting/0 okhttp/3.14.9"
)
IMEI_B64 = "ZjI6MDY6NGE6NzI6MjQ6NTA="
SECURITIES_ENC = "%E5%90%8C%E8%8A%B1%E9%A1%BA%E8%BF%9C%E8%88%AA%E7%89%88"
HTTP_TIMEOUT_S = 12.0


class ThsSyncError(RuntimeError):
    """同花顺同步业务/网络异常。"""

    def __init__(self, message: str, *, auth_expired: bool = False) -> None:
        super().__init__(message)
        self.auth_expired = auth_expired


def sync_dir() -> Path:
    return paths.OUT_DIR / "ths_sync"


def session_path() -> Path:
    return sync_dir() / "session.json"


def browser_profile_dir() -> Path:
    return sync_dir() / "browser_profile"


def _mask_account(acc: str) -> str:
    s = str(acc or "").strip()
    if len(s) >= 7:
        return s[:3] + "****" + s[-4:]
    if len(s) >= 3:
        return s[0] + "*" * (len(s) - 2) + s[-1]
    return s or "已连接"


def _parse_cookie_str(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in str(raw or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def _parse_set_cookies(headers_list: Sequence[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for hdr in headers_list:
        first = str(hdr or "").split(";", 1)[0]
        if "=" in first:
            k, v = first.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def _extract_auth_params(cookies: dict[str, str], fallback: dict[str, str] | None = None) -> dict[str, str]:
    fb = fallback or {}
    userid = str(cookies.get("userid") or fb.get("userid") or "").strip()
    sessionid = str(fb.get("sessionid") or "").strip()
    if not sessionid and (user_raw := str(cookies.get("user") or "")):
        with contextlib.suppress(Exception):
            parts = base64.b64decode(urllib.parse.unquote(user_raw)).decode("utf-8", errors="replace").split(":")
            if len(parts) > 17 and parts[17]:
                sessionid = parts[17]
    expires = datetime.fromtimestamp(time.time() + 86400).strftime("%Y-%m-%d %H:%M:%S")
    return {"userid": userid, "sessionid": sessionid, "expires": expires, "clienttype": "hevo_pc"}


def load_session() -> dict[str, Any] | None:
    p = session_path()
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("cookies"), dict) or not doc["cookies"]:
        return None
    return doc


def save_session(cookies: dict[str, str], auth_params: dict[str, str], account: str, via: str) -> dict[str, Any]:
    now = time.time()
    doc = {
        "cookies": {str(k): str(v) for k, v in cookies.items()},
        "auth_params": {str(k): str(v) for k, v in auth_params.items()},
        "account_mask": _mask_account(account or auth_params.get("userid", "")),
        "via": via,
        "saved_at": now,
        "last_ok_at": datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S"),
    }
    p = session_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    return doc


def _refresh_session_cookies(sess: dict[str, Any], new_cookies: dict[str, str]) -> None:
    """顺手捕获服务端 Set-Cookie 续签并更新 last_ok_at。"""
    merged = dict(sess.get("cookies") or {})
    changed = False
    for k, v in new_cookies.items():
        if v and merged.get(k) != v:
            merged[k] = v
            changed = True
    sess["cookies"] = merged
    sess["last_ok_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if changed:
        sess["auth_params"] = _extract_auth_params(merged, sess.get("auth_params"))
    p = session_path()
    with contextlib.suppress(OSError):
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(sess, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)


def _http_call(
    method: str,
    url: str,
    *,
    params: dict[str, str] | None = None,
    form: dict[str, str] | None = None,
    multipart_file: tuple[str, str, bytes] | None = None,
    headers: dict[str, str] | None = None,
    cookies: dict[str, str] | None = None,
    action: str = "请求",
) -> tuple[bytes, dict[str, str]]:
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
    hdrs = dict(headers or {})
    if cookies:
        hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items() if k)
    body: bytes | None = None
    if multipart_file is not None:
        boundary = f"----ThsBoundary{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for k, v in (form or {}).items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
        fn, fname, fbytes = multipart_file
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{fn}"; filename="{fname}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8") + fbytes + b"\r\n"
        )
        chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(chunks)
        hdrs["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif form is not None:
        body = urllib.parse.urlencode(form).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")

    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            return resp.read(), _parse_set_cookies(resp.headers.get_all("Set-Cookie") or [])
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ThsSyncError(f"{action}鉴权失效（HTTP {exc.code}），请重新扫码登录", auth_expired=True) from exc
        raise ThsSyncError(f"{action} HTTP {exc.code}：{exc.reason}") from exc
    except Exception as exc:
        raise ThsSyncError(f"{action}网络失败：{exc}") from exc


def _parse_group_list_payload(data: dict[str, Any]) -> list[dict[str, Any]]:
    raw_list = data.get("group_list") if isinstance(data.get("group_list"), list) else (data.get("list") or [])
    groups: list[dict[str, Any]] = []
    for g in raw_list:
        if not isinstance(g, dict) or not g.get("name"):
            continue
        gid = str(g.get("id") or "")
        name = str(g.get("name") or "")
        gtype = str(g.get("type") or "0")
        codes: list[str] = []
        raw_entries: list[tuple[str, str]] = []
        content = str(g.get("content") or "")
        if content:
            c_seg, _, t_seg = content.partition(",")
            cl = [x.strip() for x in c_seg.split("|") if x.strip()]
            tl = [x.strip() for x in t_seg.split("|") if x.strip()]
            for i, c in enumerate(cl):
                mt = tl[i] if i < len(tl) else ""
                raw_entries.append((c, mt))
                pc = cloud_entry_to_panel_code(c, mt)
                if pc and pc not in codes:
                    codes.append(pc)
        groups.append({
            "id": gid, "name": name, "type": gtype,
            "is_dynamic": gid.startswith("1_"),
            "codes": codes, "raw_count": len(raw_entries),
        })
    return groups


def query_remote_groups(cookies: dict[str, str], *, sess_for_refresh: dict[str, Any] | None = None) -> dict[str, Any]:
    raw, set_ck = _http_call(
        "GET", f"{API_BASE}/optdata/selfgroup/open/api/group/v1/query",
        params={"from": "sjcg_gphone", "types": "0,1"},
        headers={"User-Agent": API_UA}, cookies=cookies, action="读取云端分组",
    )
    try:
        j = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise ThsSyncError(f"云端分组响应解析失败：{exc}") from exc
    if not isinstance(j, dict):
        raise ThsSyncError("云端分组响应格式异常")
    sc = j.get("status_code")
    if sc != 0:
        msg = str(j.get("status_msg") or "会话已失效")
        expired = any(k in msg for k in ("登录", "过期", "cookie", "Cookie", "未授权", "token", "失效")) or str(sc) in ("-1", "401", "1001", "1002", "1003")
        raise ThsSyncError(f"读取云端分组失败：{msg}", auth_expired=expired)
    if sess_for_refresh is not None:
        _refresh_session_cookies(sess_for_refresh, set_ck)
    data = j.get("data") if isinstance(j.get("data"), dict) else {}
    return {"version": str(data.get("version") or "0"), "groups": _parse_group_list_payload(data)}


def login_with_browser(timeout_s: float = 180.0) -> dict[str, Any]:
    def _verify(ck: dict[str, str]) -> dict[str, Any] | None:
        try:
            return query_remote_groups(ck)
        except ThsSyncError:
            return None

    cookies, verified = browser_login_capture(browser_profile_dir(), _verify, timeout_s=timeout_s, error_cls=ThsSyncError)
    ap = _extract_auth_params(cookies)
    doc = save_session(cookies, ap, cookies.get("userid", ""), via="browser")
    return {
        "ok": True, "logged_in": True, "via": "browser",
        "account_mask": doc["account_mask"], "last_ok_at": doc["last_ok_at"],
        "remote_groups": [{"id": g["id"], "name": g["name"], "count": len(g["codes"]), "is_dynamic": g["is_dynamic"]} for g in verified["groups"]],
    }


def login_with_cookie_or_password(username: str = "", password: str = "", cookie_str: str = "") -> dict[str, Any]:
    if cookie_str.strip():
        cookies = _parse_cookie_str(cookie_str)
        if not cookies:
            raise ThsSyncError("Cookie 格式无效")
        verified = query_remote_groups(cookies)
        ap = _extract_auth_params(cookies)
        doc = save_session(cookies, ap, cookies.get("userid", ""), via="cookie")
        return {
            "ok": True, "logged_in": True, "via": "cookie",
            "account_mask": doc["account_mask"], "last_ok_at": doc["last_ok_at"],
            "remote_groups": [{"id": g["id"], "name": g["name"], "count": len(g["codes"]), "is_dynamic": g["is_dynamic"]} for g in verified["groups"]],
        }
    u, p = username.strip(), password
    if not u or not p:
        raise ThsSyncError("请点「浏览器扫码登录」，或填写 Cookie / 账号密码")
    r1_raw, _ = _http_call("GET", f"{AUTH_BASE}/verify2", params={"reqtype": "do_rsa", "type": "get_pubkey"}, headers={"User-Agent": LOGIN_UA}, action="获取公钥")
    r1 = ET.fromstring(r1_raw.decode("utf-8", errors="replace"))
    it1 = r1.find("item")
    pubkey = it1.attrib.get("pubkey", "") if it1 is not None else ""
    rsa_ver = (it1.attrib.get("rsa_version") if it1 is not None else None) or "default_5"
    if not pubkey:
        raise ThsSyncError("未拿到登录公钥")

    r2_raw, _ = _http_call("GET", f"{AUTH_BASE}/verify2", params={
        "account": rsa_encrypt(pubkey, u, ThsSyncError), "passwd": rsa_encrypt(pubkey, p, ThsSyncError),
        "msg": "1", "reqtype": "unified_login", "rsa_version": rsa_ver, "ta_appid": "2022021114090152",
    }, headers={"User-Agent": LOGIN_UA}, action="账号登录")
    r2 = ET.fromstring(r2_raw.decode("utf-8", errors="replace"))
    ret2 = r2.find("ret")
    if ret2 is None or str(ret2.attrib.get("code")) != "0":
        raise ThsSyncError((ret2.attrib.get("msg") if ret2 is not None else "") or "账号密码登录失败，建议改用浏览器扫码登录")
    it2 = r2.find("item")
    uid, sid = (it2.attrib.get("userid", ""), it2.attrib.get("sessionid", "")) if it2 is not None else ("", "")
    if not uid or not sid:
        raise ThsSyncError("登录触发验证码或未返回会话，请改用「浏览器扫码登录」")

    r3_raw, _ = _http_call("GET", f"{AUTH_BASE}/verify2", params={
        "reqtype": "mainverify", "userid": uid, "sessionid": sid, "qsid": "8003", "product": "S01",
        "version": "11.4.1.3", "imei": IMEI_B64, "sdsn": "", "rsa_version": rsa_ver,
        "nohqlist": "0", "securities": SECURITIES_ENC,
    }, headers={"User-Agent": LOGIN_UA}, action="主校验")
    it3 = ET.fromstring(r3_raw.decode("utf-8", errors="replace")).find("item")
    passport = it3.attrib.get("passport", "") if it3 is not None else ""
    signvalid = dict(c.split("=", 1) for c in passport.split("|") if "=" in c).get("signvalid", "").strip()
    if not signvalid:
        raise ThsSyncError("主校验未返回 signvalid")
    _, cookies = _http_call("GET", f"{UPASS_BASE}/docookie2.php", params={"userid": uid, "sessionid": sid, "signvalid": signvalid}, headers={"User-Agent": LOGIN_UA}, action="换取 Cookie")
    if not cookies:
        raise ThsSyncError("未拿到登录 Cookie")
    cookies.setdefault("userid", uid)
    verified = query_remote_groups(cookies)
    ap = _extract_auth_params(cookies, {"userid": uid, "sessionid": sid})
    doc = save_session(cookies, ap, u, via="password")
    return {
        "ok": True, "logged_in": True, "via": "password",
        "account_mask": doc["account_mask"], "last_ok_at": doc["last_ok_at"],
        "remote_groups": [{"id": g["id"], "name": g["name"], "count": len(g["codes"]), "is_dynamic": g["is_dynamic"]} for g in verified["groups"]],
    }


def _create_remote_group(cookies: dict[str, str], name: str, version: str, sess: dict[str, Any]) -> str:
    raw, set_ck = _http_call(
        "POST", f"{API_BASE}/optdata/selfgroup/open/api/group/v1/add",
        form={"name": name, "type": "0", "version": str(version), "from": "sjcg_gphone"},
        headers={"User-Agent": API_UA}, cookies=cookies, action=f"新建分组「{name}」",
    )
    j = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(j, dict) or j.get("status_code") != 0:
        raise ThsSyncError(f"新建云端分组「{name}」失败：{j.get('status_msg', '未知错误') if isinstance(j, dict) else '异常'}")
    _refresh_session_cookies(sess, set_ck)
    data = j.get("data") or {}
    return str(data.get("version") or version)


def _item_op_selfgroup(cookies: dict[str, str], op: str, group_id: str, code: str, mtype: str, version: str, sess: dict[str, Any]) -> str:
    path = "/optdata/selfgroup/open/api/content/v1/add" if op == "add" else "/optdata/selfgroup/open/api/content/v1/delete"
    raw, set_ck = _http_call(
        "POST", f"{API_BASE}{path}",
        form={"id": group_id, "content": f"{code},{mtype}", "num": "1", "version": str(version), "from": "sjcg_gphone"},
        headers={"User-Agent": API_UA}, cookies=cookies, action=f"{'添加' if op == 'add' else '删除'}股票 {code}",
    )
    j = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(j, dict) or j.get("status_code") != 0:
        raise ThsSyncError(f"云端{'添加' if op == 'add' else '删除'} {code} 失败：{j.get('status_msg', '未知错误') if isinstance(j, dict) else '异常'}")
    _refresh_session_cookies(sess, set_ck)
    data = j.get("data") or {}
    return str(data.get("version") or version)


def _write_group_via_multistorage(ap: dict[str, str], cookies: dict[str, str], name: str, entries: Sequence[tuple[str, str]]) -> None:
    raw_dl, _ = _http_call(
        "POST", MULTI_STORAGE_URL,
        form={
            "reqtype": "download", "userid": ap["userid"], "storepath": "/",
            "sessionid": ap["sessionid"], "expires": ap["expires"],
            "appname": "blockstock", "storetype": "2", "clienttype": "hevo_pc", "version": "0",
        },
        headers={"User-Agent": API_UA}, cookies=cookies, action="拉取云端板块",
    )
    bs = parse_blockstock(raw_dl)
    gtype = next((int(g.get("group_type") or 0) for g in bs["groups"] if g["name"] == name), 0)
    payload = encode_blockstock(name, gtype, entries)
    _http_call(
        "POST", MULTI_STORAGE_URL,
        form={
            "appname": "blockstock", "reqtype": "upload", "version": str(int(bs.get("version") or 0)), "storepath": "/",
            "clienttype": "hevo_pc", "compresstype": "none", "compresstype_upload": "none",
            "compresstype_download": "none", "userid": ap["userid"], "sessionid": ap["sessionid"], "expires": ap["expires"],
        },
        multipart_file=("uploadFile", "testFileList", payload),
        headers={"User-Agent": API_UA}, cookies=cookies, action="推送云端板块",
    )


def apply_remote_group_updates(updates: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """将多个分组的最终目标代码列表写回同花顺云端（自动优先 multiStorage 批量，无 sessionid 自动退回 selfgroup 增量）。"""
    sess = load_session()
    if not sess:
        raise ThsSyncError("尚未登录同花顺，请先扫码登录", auth_expired=True)
    cookies = sess["cookies"]
    ap = _extract_auth_params(cookies, sess.get("auth_params"))
    can_ms = bool(ap.get("userid") and ap.get("sessionid"))

    snap = query_remote_groups(cookies, sess_for_refresh=sess)
    ver = snap["version"]
    rmap = {g["name"]: g for g in snap["groups"]}
    applied: list[dict[str, Any]] = []

    for upd in updates:
        name = str(upd.get("name") or "").strip()
        target_codes = [str(c) for c in (upd.get("codes") or [])]
        if not name:
            continue
        entries: list[tuple[str, str]] = []
        skipped: list[str] = []
        seen: set[str] = set()
        for pc in target_codes:
            m = map_cloud_entry(pc)
            if m is None:
                skipped.append(pc)
            elif m[0] not in seen:
                seen.add(m[0])
                entries.append(m)

        created = False
        if name not in rmap:
            ver = _create_remote_group(cookies, name, ver, sess)
            snap = query_remote_groups(cookies, sess_for_refresh=sess)
            ver = snap["version"]
            rmap = {g["name"]: g for g in snap["groups"]}
            created = True

        rg = rmap.get(name)
        if rg and rg.get("is_dynamic"):
            applied.append({"name": name, "ok": False, "detail": "动态板块为只读，跳过写入"})
            continue

        used_proto = "multistorage"
        ms_ok = False
        if can_ms:
            try:
                _write_group_via_multistorage(ap, cookies, name, entries)
                ms_ok = True
            except ThsSyncError:
                ms_ok = False

        if not ms_ok:
            used_proto = "selfgroup"
            gid = str((rg or {}).get("id") or "")
            if not gid:
                raise ThsSyncError(f"云端分组「{name}」未拿到有效 ID")
            cur_codes = list((rg or {}).get("codes") or [])
            cur_set = set(cur_codes)
            tgt_set = {c for c in target_codes if map_cloud_entry(c) is not None}
            to_add = [c for c in target_codes if c in tgt_set and c not in cur_set]
            to_del = [c for c in cur_codes if c not in tgt_set]
            for c in to_add:
                m = map_cloud_entry(c)
                if m:
                    ver = _item_op_selfgroup(cookies, "add", gid, m[0], m[1], ver, sess)
            for c in to_del:
                m = map_cloud_entry(c)
                if m:
                    ver = _item_op_selfgroup(cookies, "delete", gid, m[0], m[1], ver, sess)

        applied.append({"name": name, "ok": True, "created": created, "count": len(entries), "skipped": skipped, "protocol": used_proto})
    return {"ok": True, "applied": applied}


def _delete_remote_group(cookies: dict[str, str], group_id: str, name: str, version: str, sess: dict[str, Any]) -> str:
    raw, set_ck = _http_call(
        "POST", f"{API_BASE}/optdata/selfgroup/open/api/group/v1/delete",
        form={"ids": str(group_id), "version": str(version), "from": "sjcg_gphone"},
        headers={"User-Agent": API_UA}, cookies=cookies, action=f"删除过期选股分组「{name}」",
    )
    j = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(j, dict) or j.get("status_code") != 0:
        raise ThsSyncError(f"删除云端分组「{name}」失败：{j.get('status_msg', '未知错误') if isinstance(j, dict) else '异常'}")
    _refresh_session_cookies(sess, set_ck)
    data = j.get("data") or {}
    return str(data.get("version") or version)


def delete_expired_mmdd_groups(names_to_delete: Sequence[str]) -> dict[str, Any]:
    """安全删除云端过期的 MMDD 每日选股分组（硬校验：仅允许合法 4 位月日非动态分组）。"""
    import re as _re
    sess = load_session()
    if not sess:
        raise ThsSyncError("尚未登录同花顺，请先登录", auth_expired=True)
    mmdd_re = _re.compile(r"^(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$")
    want = [str(n).strip() for n in names_to_delete if mmdd_re.fullmatch(str(n or "").strip())]
    if not want:
        return {"ok": True, "deleted": [], "skipped": []}
    cookies = sess["cookies"]
    snap = query_remote_groups(cookies, sess_for_refresh=sess)
    ver = snap["version"]
    rmap = {g["name"]: g for g in snap["groups"]}
    deleted, skipped = [], []
    for name in want:
        rg = rmap.get(name)
        if not rg or rg.get("is_dynamic") or not rg.get("id"):
            skipped.append(name)
            continue
        ver = _delete_remote_group(cookies, str(rg["id"]), name, ver, sess)
        deleted.append(name)
    return {"ok": True, "deleted": deleted, "skipped": skipped}


def browser_available() -> bool:
    return find_browser_exe() is not None
