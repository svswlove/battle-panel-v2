# -*- coding: utf-8 -*-
"""baostock 取数唯一实现 —— 带 SIGALRM 看门狗 + 断流重连自愈。"""

import signal as _signal
import time

try:
    import baostock as bs
except ImportError:
    bs = None

PRICE_QUERY_TIMEOUT, LOGIN_TIMEOUT, LOGOUT_TIMEOUT = 25, 15, 8
BS_ERR = {
    "0": "成功", "10001001": "未登录", "10001005": "登录数超上限", "10001011": "黑名单用户",
    "10002001": "网络错误", "10002002": "连接失败", "10002003": "连接超时", "10002004": "接收时连接断开",
    "10002005": "发送失败", "10002006": "发送超时", "10002007": "网络接收错误（可重连自愈）", "10002008": "接收超时",
    "10004001": "解析数据错误", "10004002": "解压失败", "10004011": "无效的证券代码",
    "10004013": "超出日期支持范围", "10004016": "交易条数超过上限",
}


class QueryTimeout(Exception):
    """单次查询/登录超时。"""


def _with_alarm(fn, seconds: float, msg: str):
    state = {"fired": False}

    def _on_alarm(_signum, _frame):
        state["fired"] = True
        raise QueryTimeout(msg)

    has_alarm = hasattr(_signal, "SIGALRM")
    old = _signal.signal(_signal.SIGALRM, _on_alarm) if has_alarm else None
    if has_alarm:
        _signal.alarm(max(1, int(seconds)))
    try:
        try:
            return fn()
        except QueryTimeout:
            raise
        except BaseException:
            if state["fired"]:
                raise QueryTimeout(msg)
            raise
    finally:
        if has_alarm:
            _signal.alarm(0)
            _signal.signal(_signal.SIGALRM, old)


def login(timeout: float = LOGIN_TIMEOUT):
    if bs is None:
        return None
    try:
        return _with_alarm(bs.login, timeout, f"bs.login 超过 {timeout}s 未返回")
    except QueryTimeout as e:
        print(f"    [WARN] {e}")
        return None


def logout(timeout: float = LOGOUT_TIMEOUT):
    if bs is None:
        return None
    try:
        return _with_alarm(bs.logout, timeout, f"bs.logout 超过 {timeout}s 未返回")
    except Exception:
        return None


def relogin():
    try:
        logout()
    except Exception:
        pass
    return login()


def query(sym: str, fields: str, start: str, end: str, frequency: str = "d",
          adjustflag: str = "1", timeout: float = PRICE_QUERY_TIMEOUT):
    if bs is None:
        return [], "NO_BAOSTOCK"

    def _q():
        rs = bs.query_history_k_data_plus(sym, fields, start_date=start, end_date=end, frequency=frequency, adjustflag=adjustflag)
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        return rows, rs.error_code

    return _with_alarm(_q, timeout, f"{sym} 查询超过 {timeout}s 未返回")


def query_robust(sym: str, fields: str, start: str, end: str, frequency: str = "d",
                 adjustflag: str = "1", attempts: int = 3, verbose: bool = True):
    n_reconnect, ec = 0, "EXC"
    for attempt in range(attempts):
        try:
            rows, ec = query(sym, fields, start, end, frequency, adjustflag)
        except QueryTimeout as e:
            if verbose:
                print(f"    [WARN] {e}（第 {attempt + 1}/{attempts} 次）→ 重连")
            rows, ec = [], "TIMEOUT"
        except Exception as e:
            if verbose:
                print(f"    [WARN] {sym} 查询异常 {type(e).__name__}: {e} → 重连")
            rows, ec = [], "EXC"
        if rows or ec == "0":
            return rows, ec, n_reconnect
        n_reconnect += 1
        if verbose:
            print(f"    [WARN] {sym} 错误码 {ec}（{BS_ERR.get(ec, '未知')}）→ 重连（第 {attempt + 1}/{attempts} 次）")
        lg = relogin()
        if lg is None or getattr(lg, "error_code", None) != "0":
            return [], ec, n_reconnect
        time.sleep(0.5)
    return [], ec, n_reconnect


if __name__ == "__main__":
    for k, v in BS_ERR.items():
        print(f"  {k:<10} {v}")
    if bs is not None and (lg := login()) is not None and lg.error_code == "0":
        rows, ec, n = query_robust("sh.600000", "date,close,pctChg,peTTM,isST", "2026-08-01", "2026-09-10")
        print(f"  行数={len(rows)} ec={ec} 重连={n}")
        logout()
