# -*- coding: utf-8 -*-
"""baostock 取数的**唯一**实现 —— 带看门狗 + 断流自愈。

为什么必须有这个模块（2026-09-10 血泪教训）：
    之前 `peg_backtest.py` 和 `peg_dashboard.py` 各自写了一份 baostock 取数代码。
    回测那份修好了「超时后必须重连」，仪表盘那份没同步 → 仪表盘静默丢股票
    （PE 历史分位覆盖率长期只有 52%，当时还误判成服务端限流）。
    **同一套逻辑写两遍，迟早只修一遍。** 所以收敛到这里，两边都 import 它。

三件事必须做对，缺一不可：
    1. **看门狗**：baostock 的 socket 没有设超时，服务端不响应时会无限阻塞
       （`recv` 恒返回 b"" 且结束条件永假 → CPU 100% 空转）。SIGALRM 是唯一逃生口。
    2. **超时后必须换连接**：SIGALRM 打断的是「读取中的 socket」，响应字节残留在
       缓冲区，下一次查询会先读到残留 → `10002007` / utf-8 解码失败。
       实测：打断后不重连，下 1~2 次查询必挂；`logout+login` 后立刻恢复。
    3. **用 error_code 分流，不能依赖异常**：baostock 的 `socketutil.send_msg`
       用 `except Exception` 把看门狗的异常**吞掉**了，只打印一行裸消息然后返回 None，
       上层再翻译成 `error_code=10002007`。所以调用方拿不到异常，只能看 error_code。

独立可跑的自证：`python bs_fetch.py`（不联网也能看错误码字典；联网则做 1 次真实查询）。
"""

import signal as _signal
import time

try:
    import baostock as bs
except ImportError:      # 仪表盘允许没装 baostock（PE 历史分位降级为「—」）
    bs = None

# 看门狗超时（秒）
PRICE_QUERY_TIMEOUT = 25
LOGIN_TIMEOUT = 15
LOGOUT_TIMEOUT = 8

# baostock 错误码 → 人话。用途：把「可自愈」与「重试也没用」分开。
# ⚠️ 10002007 常被误读成「服务端限流」，它的定义其实是 BSERR_RECVSOCK_FAIL
#    「网络接收错误」——正是断流把响应读坏时的产物，属于可自愈。
BS_ERR = {
    "0": "成功",
    "10001001": "未登录",
    "10001005": "登录数超上限",
    "10001011": "黑名单用户",
    "10002001": "网络错误",
    "10002002": "连接失败",
    "10002003": "连接超时",
    "10002004": "接收时连接断开",
    "10002005": "发送失败",
    "10002006": "发送超时",
    "10002007": "网络接收错误（可重连自愈）",
    "10002008": "接收超时",
    "10004001": "解析数据错误",
    "10004002": "解压失败",
    "10004011": "无效的证券代码",
    "10004013": "超出日期支持范围",
    "10004016": "交易条数超过上限",
}


class QueryTimeout(Exception):
    """单次查询/登录超时。"""


def _with_alarm(fn, seconds: float, msg: str):
    """给任意阻塞调用装 SIGALRM 看门狗。超时抛 QueryTimeout。

    ⚠️ Python 3.13 实测坑：handler 在 `socket.recv` 中途触发时，它抛出的异常
    **偶尔不会沿调用栈原路返回**，会从外层某个 `except` 看不到的 frame 直接冒出。
    所以这里加 `fired` 标志兜底：只要看门狗触发过，任何异常都翻译回 QueryTimeout，
    避免信号异常穿透到最外层把整个程序打挂。
    """
    state = {"fired": False}

    def _on_alarm(signum, frame):
        state["fired"] = True
        raise QueryTimeout(msg)

    has_alarm = hasattr(_signal, "SIGALRM")
    old = None
    if has_alarm:
        old = _signal.signal(_signal.SIGALRM, _on_alarm)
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
    """带看门狗登录。超时/异常返回 None。"""
    if bs is None:
        return None
    try:
        return _with_alarm(bs.login, timeout, f"bs.login 超过 {timeout}s 未返回")
    except QueryTimeout as e:
        print(f"    [WARN] {e}")
        return None


def logout(timeout: float = LOGOUT_TIMEOUT):
    """带看门狗登出（裸阻塞是恢复路径上的隐患，必须限时）。"""
    if bs is None:
        return None
    try:
        return _with_alarm(bs.logout, timeout, f"bs.logout 超过 {timeout}s 未返回")
    except Exception:
        return None


def relogin():
    """丢掉被污染的连接并重新登录 —— 断流自愈的核心动作。"""
    try:
        logout()
    except Exception:
        pass
    return login()


def query(sym: str, fields: str, start: str, end: str,
          frequency: str = "d", adjustflag: str = "1",
          timeout: float = PRICE_QUERY_TIMEOUT):
    """单次查询 → (rows, error_code)。超时抛 QueryTimeout。

    返回 error_code 是必须的，因为两种「0 行」含义完全相反：
      · ec == "0" 且 0 行 → 服务端正常应答但该标的确实无数据（退市/停牌）→ 不该重试
      · ec != "0"         → 流被污染（多为上次超时的残留字节）→ 必须重连后重试
    """
    if bs is None:
        return [], "NO_BAOSTOCK"

    def _q():
        rs = bs.query_history_k_data_plus(
            sym, fields, start_date=start, end_date=end,
            frequency=frequency, adjustflag=adjustflag)
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        return rows, rs.error_code

    return _with_alarm(_q, timeout, f"{sym} 查询超过 {timeout}s 未返回")


def query_robust(sym: str, fields: str, start: str, end: str,
                 frequency: str = "d", adjustflag: str = "1",
                 attempts: int = 3, verbose: bool = True):
    """带自愈的查询：ec != 0 就换连接重试。→ (rows, error_code, n_reconnect)

    绝大多数调用方都应该用这个函数而不是 `query()`——只有它保证断流后能自愈。
    """
    n_reconnect = 0
    for attempt in range(attempts):
        try:
            rows, ec = query(sym, fields, start, end, frequency, adjustflag)
        except QueryTimeout as e:
            if verbose:
                print(f"    [WARN] {e}（第 {attempt+1}/{attempts} 次）→ 重连")
            rows, ec = [], "TIMEOUT"
        except Exception as e:
            if verbose:
                print(f"    [WARN] {sym} 查询异常 {type(e).__name__}: {e} → 重连")
            rows, ec = [], "EXC"

        if rows:
            return rows, ec, n_reconnect
        if ec == "0":
            # 服务端正常应答但确实无数据 → 重试无意义
            return [], ec, n_reconnect

        n_reconnect += 1
        if verbose:
            print(f"    [WARN] {sym} 返回错误码 {ec}（{BS_ERR.get(ec, '未知')}）"
                  f" → 重连重试（第 {attempt+1}/{attempts} 次）")
        lg = relogin()
        if lg is None or getattr(lg, "error_code", None) != "0":
            if verbose:
                print(f"    [ERROR] 重连失败（{'timeout' if lg is None else lg.error_code}），链路不可用。")
            return [], ec, n_reconnect
        time.sleep(0.5)
    return [], ec, n_reconnect


if __name__ == "__main__":
    print("baostock 错误码字典（可自愈 vs 重试无用）：")
    for k, v in BS_ERR.items():
        print(f"  {k:<10} {v}")
    if bs is None:
        print("\n[!] 未安装 baostock，跳过真实查询自证。")
    else:
        print("\n真实查询自证（sh.600000，近 1 个月）：")
        lg = login()
        print("  login:", getattr(lg, "error_code", None))
        if lg is not None and lg.error_code == "0":
            rows, ec, n = query_robust(
                "sh.600000", "date,close,pctChg,peTTM,isST",
                "2026-08-01", "2026-09-10")
            print(f"  行数={len(rows)} ec={ec} 重连={n}")
            if rows:
                print("  首行:", rows[0])
        logout()
