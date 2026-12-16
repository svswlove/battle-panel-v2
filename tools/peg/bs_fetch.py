# -*- coding: utf-8 -*-
"""baostock 取数唯一实现 —— 带 SIGALRM 看门狗 + 断流重连自愈。"""
import signal as _signal, time
try:
    import baostock as bs
except ImportError:
    bs = None

PRICE_QUERY_TIMEOUT, LOGIN_TIMEOUT, LOGOUT_TIMEOUT = 25, 15, 8
BS_ERR = {
    "0": "成功", "10001001": "未登录", "10001005": "登录数超上限", "10001011": "黑名单用户",
    "10002001": "网络错误", "10002002": "连接失败", "10002003": "连接超时", "10002004": "接收时连接断开",
    "10002005": "发送失败", "10002006": "发送超时", "10002007": "网络接收错误（可重连自愈）", "10002008": "接收超时",
    "10004001": "解析数据错误", "10004002": "解压失败", "10004011": "无效的证券代码", "10004013": "超出日期支持范围", "10004016": "交易条数超过上限",
}

class QueryTimeout(Exception):
    """单次查询/登录超时。"""

def _with_alarm(fn, seconds: float, msg: str):
    fired, has_alarm = False, hasattr(_signal, "SIGALRM")
    def _on_alarm(_signum, _frame):
        nonlocal fired
        fired = True
        raise QueryTimeout(msg)
    old = _signal.signal(_signal.SIGALRM, _on_alarm) if has_alarm else None
    if has_alarm:
        _signal.alarm(max(1, int(seconds)))
    try:
        return fn()
    except QueryTimeout:
        raise
    except BaseException:
        if fired:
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
    logout()
    return login()

def query(sym: str, fields: str, start: str, end: str, frequency: str = "d", adjustflag: str = "1", timeout: float = PRICE_QUERY_TIMEOUT):
    if bs is None:
        return [], "NO_BAOSTOCK"
    def _q():
        rs, rows = bs.query_history_k_data_plus(sym, fields, start_date=start, end_date=end, frequency=frequency, adjustflag=adjustflag), []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        return rows, rs.error_code
    return _with_alarm(_q, timeout, f"{sym} 查询超过 {timeout}s 未返回")

def query_robust(sym: str, fields: str, start: str, end: str, frequency: str = "d", adjustflag: str = "1", attempts: int = 3, verbose: bool = True):
    n_reconnect, ec = 0, "EXC"
    for attempt in range(attempts):
        try:
            rows, ec = query(sym, fields, start, end, frequency, adjustflag)
        except Exception as e:
            rows, ec = [], ("TIMEOUT" if isinstance(e, QueryTimeout) else "EXC")
            if verbose:
                print(f"    [WARN] {e if ec == 'TIMEOUT' else f'{sym} 查询异常 {type(e).__name__}: {e}'}（第 {attempt + 1}/{attempts} 次）→ 重连")
        if rows or ec == "0":
            return rows, ec, n_reconnect
        n_reconnect += 1
        if verbose:
            print(f"    [WARN] {sym} 错误码 {ec}（{BS_ERR.get(ec, '未知')}）→ 重连（第 {attempt + 1}/{attempts} 次）")
        if (lg := relogin()) is None or getattr(lg, "error_code", None) != "0":
            return [], ec, n_reconnect
        time.sleep(0.5)
    return [], ec, n_reconnect
