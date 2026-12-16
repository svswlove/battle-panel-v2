# -*- coding: utf-8 -*-
"""独立持久化 Edge/Chrome 浏览器扫码登录 + 纯标准库 CDP Cookie 捕获。

安全与隐私边界：
- 绝不触碰用户日常浏览器的配置目录或加密 Cookie 库；
- 使用作战面板专属目录 `data/panel_v2/ths_sync/browser_profile` 启动可见浏览器窗口；
- 用户在同花顺官方登录页亲手扫码（或输入账密/过验证码），密码不经本工具；
- 检测到 `10jqka.com.cn` 登录态经官方自选接口真实验证通过后，发 `Browser.close` 温和关闭以持久化登录态。
"""
from __future__ import annotations

import base64, contextlib, json, os, socket, struct, subprocess, time, urllib.parse, urllib.request
from pathlib import Path
from typing import Any, Callable

_BROWSER_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
LOGIN_URL = "https://upass.10jqka.com.cn/login"


def find_browser_exe() -> Path | None:
    env_exe = os.environ.get("PANEL_V2_THS_BROWSER", "").strip()
    if env_exe and Path(env_exe).is_file():
        return Path(env_exe)
    for raw in _BROWSER_CANDIDATES:
        p = Path(raw)
        if p.is_file():
            return p
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _MiniCdpClient:
    """极简纯标准库 RFC6455 WebSocket 客户端（仅连本机 127.0.0.1 CDP）。"""

    def __init__(self, ws_url: str, timeout: float = 5.0) -> None:
        u = urllib.parse.urlparse(ws_url)
        host = u.hostname or "127.0.0.1"
        port = u.port or 80
        path = u.path + (f"?{u.query}" if u.query else "")
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP WebSocket 握手中断")
            buf += chunk
        if b" 101 " not in buf.split(b"\r\n", 1)[0]:
            raise RuntimeError("CDP WebSocket 握手被拒")
        self._extra = buf.split(b"\r\n\r\n", 1)[1]
        self._seq = 0

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._sock.close()

    def _read_exact(self, n: int) -> bytes:
        out = bytearray()
        if self._extra:
            take = min(n, len(self._extra))
            out.extend(self._extra[:take])
            self._extra = self._extra[take:]
        while len(out) < n:
            chunk = self._sock.recv(n - len(out))
            if not chunk:
                raise RuntimeError("CDP 连接已关闭")
            out.extend(chunk)
        return bytes(out)

    def _send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        ln = len(payload)
        header = bytearray([0x81])
        if ln < 126:
            header.append(0x80 | ln)
        elif ln < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", ln))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", ln))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def _recv_frame(self) -> tuple[int, bytes]:
        b0, b1 = self._read_exact(2)
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        ln = b1 & 0x7F
        if ln == 126:
            ln = struct.unpack("!H", self._read_exact(2))[0]
        elif ln == 127:
            ln = struct.unpack("!Q", self._read_exact(8))[0]
        mask = self._read_exact(4) if masked else b""
        data = self._read_exact(ln)
        if masked:
            data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        return opcode, data

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._seq += 1
        cid = self._seq
        self._send_text(json.dumps({"id": cid, "method": method, "params": params or {}}))
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            op, data = self._recv_frame()
            if op == 8:
                raise RuntimeError("CDP 关闭帧")
            if op == 9:
                continue
            if op == 1:
                msg = json.loads(data.decode("utf-8", errors="replace"))
                if msg.get("id") == cid:
                    if "error" in msg:
                        raise RuntimeError(str(msg["error"]))
                    return msg.get("result") or {}
        raise TimeoutError(f"CDP {method} 超时")


def _cdp_get_ws_url(port: int) -> str | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as resp:
            info = json.loads(resp.read().decode("utf-8", errors="replace"))
            return str(info.get("webSocketDebuggerUrl") or "") or None
    except Exception:
        return None


def _extract_10jqka_cookies(raw_cookies: list[dict[str, Any]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in raw_cookies:
        dom = str(c.get("domain") or "").lower()
        name = str(c.get("name") or "").strip()
        if name and ("10jqka.com.cn" in dom):
            out[name] = str(c.get("value") or "")
    return out


def browser_login_capture(
    profile_dir: Path,
    verifier: Callable[[dict[str, str]], dict[str, Any] | None],
    *,
    timeout_s: float = 180.0,
    error_cls: type[Exception] = RuntimeError,
) -> tuple[dict[str, str], dict[str, Any]]:
    """拉起独立浏览器窗口打开同花顺登录页，轮询捕获有效登录态 Cookie 后温和关闭。"""
    exe = find_browser_exe()
    if exe is None:
        raise error_cls("未在本机找到 Edge 或 Chrome 浏览器，请改用 Cookie 登录或本地远航版模式")
    profile_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    cmd = [
        str(exe),
        f"--user-data-dir={profile_dir}",
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=980,740",
        "--new-window",
        LOGIN_URL,
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cdp: _MiniCdpClient | None = None
    deadline = time.monotonic() + max(15.0, float(timeout_s))
    last_sig = ""
    try:
        ws_url = None
        boot_deadline = min(deadline, time.monotonic() + 18.0)
        while time.monotonic() < boot_deadline:
            if proc.poll() is not None:
                break
            ws_url = _cdp_get_ws_url(port)
            if ws_url:
                break
            time.sleep(0.4)
        if not ws_url:
            raise error_cls("浏览器登录窗口启动失败（若已有未关闭的同花顺登录窗，请先关掉它再重试）")

        cdp = _MiniCdpClient(ws_url, timeout=5.0)
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise error_cls("浏览器窗口已关闭，登录已取消")
            try:
                res = cdp.call("Storage.getCookies")
                cookies = _extract_10jqka_cookies(res.get("cookies") or [])
            except Exception:
                if proc.poll() is not None:
                    raise error_cls("浏览器窗口已关闭，登录已取消")
                time.sleep(0.8)
                continue
            uid = str(cookies.get("userid") or "").strip()
            has_auth = bool(uid and uid != "0" and any(cookies.get(k) for k in ("user", "u_ukey", "ticket", "sessionid")))
            if has_auth:
                sig = f"{uid}|{cookies.get('user', '')[:24]}|{cookies.get('u_ukey', '')[:24]}"
                if sig != last_sig:
                    last_sig = sig
                    verified = verifier(cookies)
                    if verified is not None:
                        with contextlib.suppress(Exception):
                            cdp.call("Browser.close")
                        with contextlib.suppress(Exception):
                            proc.wait(timeout=4.0)
                        return cookies, verified
            time.sleep(1.1)
        raise error_cls(f"等待同花顺扫码登录超时（{int(timeout_s)}s），请重试")
    finally:
        if cdp is not None:
            with contextlib.suppress(Exception):
                cdp.call("Browser.close")
            cdp.close()
        if proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.terminate()
                proc.wait(timeout=3.0)
