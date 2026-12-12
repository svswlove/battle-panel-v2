# -*- coding: utf-8 -*-
"""panic_breadth.py · 恐慌广度序列生产者（作战面板「冰点监控」，2026-10-23 任务书）

口径唯一源：`夏天-activity/研究/2026-10-23_恐慌广度口径拆解.md`
    恐慌广度 = 100 − mean(有效项)，有效项都先统一成「越高越恐慌」
    价三维（2026-10-23 起）= 跌停占比（880006）/ 上涨占比（880005）/ 全A涨跌中位数（kline 自算）
    量一维（2026-10-29 主人加）= 当日全天成交额 ÷ 昨日全天成交额，见「量能因子」一节
    分位 = 250 个交易日滚动分位，只用**当日之前**的历史（最少 30 日样本）→ 低值 = 恐慌

    展示项（2026-10-31 主人标注 63 加，**不进合成分数**）：
        涨停家数 limit_up（880006 .day close / 快照 last）+ 其 250 日滚动分位 q_limit_up。
        方向与跌停相反（涨停多=不恐慌），消费端取 100− 对齐「越高越恐慌」。
        只加展示线，不动 panic 读数——改分数就是改口径，禁加清单第 2 条。

    为什么要量：缩量阴跌和放量杀跌恐慌程度不同，量没放出来说明还没人割肉。
    盘中必须用预估全天额（`forecast_full_day_amount`，口径「累计÷量能进度 w(t)」），
    不能拿当前累计量比昨日全天——早盘放量到收盘可能收红，会把早盘恐慌当全天恐慌。
    量能只在**下跌日**（全A中位 < 0）计入；上涨日的放量不是恐慌，缺项由分母自动让位。
    历史量能（2026-10-31 主人「把历史补一下」）：全天额一律取 880005 .day 的 amount，
      全序列重算 amount_ratio（= 当日 ÷ 上一交易日）；两天任一缺额 → None（不补 0、不插值）。
      之前「2026-10-29 前的行该字段为空」的限制作废——当时是历史无数据，现在同源可取。

数据源（唯一源，禁止各消费端自建映射）：
    历史  880006.day open=跌停×100；880005.day close=涨×100、open=跌×100；中位=kline 自算
    实时  880005/880006/880009 eltdx 快照（`quotes.get_snapshots`，与面板同款调用）
    880009 只有 205 条日线（2025-12-10 起），故历史中位一律用 kline 自算；
    .day 存在缺日（880009 缺 20261016；880005/880006 缺 20261016、20261020）→
    **一律按交易日历对齐后再算日涨跌幅，禁止相邻两条直接相减**。

边界（任务书三条硬边界）：
    ① 不做 0–100「情绪指数」合成：本模块只产「恐慌广度」这一项展示读数，
       不写 sentiment、不碰 judge_stage、不接仓位闸门/买入信号/battle_plan；
    ② 不含任何仓位/抄底建议、回撤统计；
    ③ 面板只做展示，读数不构成交易依据。

【禁加清单 2026-10-23 主人定，后人勿违反（与上面三条同权重）】
    · 不加均线/平滑（EMA/SMA/中位滤波…一律不加）——曲线就是原始分位，加了就看不见拐点；
    · 不加温度、不加任何新情绪指数（已有温度四维 + 六阶段，再合一套就是口径分叉）；
    · 不加仓位/抄底建议（含“冰点可买”“逢低分批”之类提示语）。

CLI：
    python collectors/panic_breadth.py --backfill    # 一次性历史回补（盘后跑，约 30s）
    python collectors/panic_breadth.py --append      # 每日追加（盘后跑，读快照 + 当日 kline）
    python collectors/panic_breadth.py --status      # 打印当前库状态
"""
import argparse
import datetime
import json
import os
import statistics
import struct
import sys

# 2026-12-12 公开化：随包副本不依赖 engine/common/paths，亦不修改 sys.path；
# 路径按 PANEL_V2_DATA_DIR / PANEL_V2_WS 推导（生产环境仍优先加载 engine/collectors/panic_breadth.py 正本）。
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_WS = os.environ.get("PANEL_V2_WS") or _REPO_ROOT
_DATA_DIR = os.environ.get("PANEL_V2_DATA_DIR") or os.path.join(_WS, "data")
DB_PATH = os.path.join(_DATA_DIR, "track_pool.db")
PANEL_DIR = os.path.join(_DATA_DIR, "panel")
QMT312_DIR = os.path.join(_WS, "envs", "qmt312")

# ---------------------------------------------------------------- 常量（口径参数）
WINDOW = 250                     # 滚动分位窗口（交易日）
MIN_SAMPLE = 30                  # 分位最少样本（不足则不出分位，不猜）
RAW_START = "20210801"           # 原始序列起点（kline 全A覆盖自 2021-08-02 起）
STORE_NAME = "panic_breadth.json"
DIFF_WARN_PP = 0.3               # 880009 实时 vs kline 自算 中位差告警阈值（pp）
DIFF_KEEP = None                 # meta.median_diff 保留条数（None=全留；880009 起点 2025-12 起约 200 条，体积可忽）
LOG_NAME = "panic_breadth.log"


def _log(msg):
    """生产者留痕（engine/state/logs/panic_breadth.log）——后台线程无 stdout，靠文件可审计。"""
    line = f"[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(f"[panic_breadth] {msg}")
    try:
        from common.paths import STATE_DIR  # noqa: PLC0415
        p = os.path.join(STATE_DIR, "logs", LOG_NAME)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001 - 日志失败不得影响主流程
        pass

# 2026-12-12 公开化：不写死本机通达信安装路径；未配置 DSH_TDX_SH_LDAY / TDX_HOME 时自动走 eltdx 远程补齐。
_TDX_HOME = os.environ.get("TDX_HOME", "")
TDX_SH_LDAY = os.path.join(_TDX_HOME, "zd_zyb", "vipdoc", "sh", "lday") if _TDX_HOME else ""
# 全A 口径（研究文档 §七 复现脚本）：剔指数/ETF/北交所其它板，920=北交所
A_PREFIXES = ("000", "001", "002", "003", "300", "301", "600", "601", "603", "605",
              "688", "689", "920")

STATE_EDGES = ((10, "极冰"), (25, "冰点"), (75, "正常"), (90, "乐观"))
STATE_OVER = "过热"


def store_path():
    """序列落库位置（测试可用 DSH_PANIC_STORE 覆盖，零生产 IO）。"""
    return os.environ.get("DSH_PANIC_STORE") or os.path.join(PANEL_DIR, STORE_NAME)


def day_dir():
    """通达信 sh lday 目录（测试可覆盖）。"""
    return os.environ.get("DSH_TDX_SH_LDAY") or TDX_SH_LDAY


# ---------------------------------------------------------------- 纯函数（单测口径）
def percentile_rank(window, value):
    """value 在 window 中的分位（0–100，平均秩口径：小于记 1、相等记 0.5）。
    window 为空 → None（调用方不得编造）。"""
    if not window:
        return None
    less = sum(1 for x in window if x < value)
    equal = sum(1 for x in window if x == value)
    return (less + 0.5 * equal) / len(window) * 100.0


def rolling_percentile(values, i, window=WINDOW, min_sample=MIN_SAMPLE):
    """第 i 项相对**此前** window 项的分位（严格不含当日 → 无未来函数）。
    样本不足 min_sample → None。"""
    start = max(0, i - window)
    win = values[start:i]
    if len(win) < min_sample:
        return None
    return percentile_rank(win, values[i])


def panic_score(q_limit_down, q_up, q_median, q_amount=None):
    """有效项分位 → 恐慌广度（0–100，低值 = 恐慌）。

    方向统一为「越高越恐慌」：跌停分位直接用；上涨分位、中位分位取 100−分位。
    分母 = 有效项数（2026-10-29 加第四项时主人定）：缺项不压低分数，只缩小分母。
    一项都没有 → None（不猜）。

    2026-11-19（夏天论证 + 1252 日回测，主人托“你们决定”）：**量能退出等权打分**。
      四项等权等于价格项只占 75%，三维 5 分时量能分位要 >75 才够 <10；实测极冰 90→34 天，
      被降档的 58 天里 62.1% 次日反弹（只有三维判极冰那组）——量能不是“更准”，是“稀释”。
      量能改为**标签**：只在恐慌 <25 时标「放量确认 / 缩量未出清」（看 items 的 confirm 字段），
      不改分数。参数 q_amount 保留只为向后兼容（调用方签名不动），不再参与计算。
    """
    parts = []
    if q_limit_down is not None:
        parts.append(float(q_limit_down))
    if q_up is not None:
        parts.append(100.0 - float(q_up))
    if q_median is not None:
        parts.append(100.0 - float(q_median))
    if not parts:
        return None
    return round(100.0 - sum(parts) / len(parts), 2)


def state_of(value):
    """恐慌广度 → 状态标签（任务书 §三-1：极冰<10 / 冰点10–25 / 正常25–75 / 乐观75–90 / 过热>90）。"""
    if value is None:
        return None
    for edge, label in STATE_EDGES:
        if value < edge:
            return label
    return STATE_OVER


def score_row(history_rows, raw, window=WINDOW, min_sample=MIN_SAMPLE, amount_window=None):
    """用历史行（每行含 limit_down/limit_down_pct/up_pct/median_pct）给一组原始值打分。

    只取 history_rows 末尾 window 项（严格早于当日）→
      {q_limit_down, q_limit_down_count, q_up, q_median, q_amount, panic, state}

    amount_window（2026-10-29 加）：量能因子的历史窗口（「日额/前日额」序列，严格早于当日）。
      不给则用 history_rows 行内已积累的 amount_ratio（新因子从 2026-10-29 起随行积累；
      历史行该字段为空 → 窗口为空 → 不出分位，绝不补 0 / 不插值）。

    q_limit_down_count（2026-10-23 主人加）：**跌停家数绝对值**的 250 日滚动分位，
      与 q_limit_down（跌停占比分位）用同一个 percentile_rank、同一窗口、同一最小样本，
      但输入是 limit_down 家数而非占比——两份分开算、分开下发（实测两者相关 +0.999，
      接近同一条线，但口径不同，禁拿 q_limit_down 冒充）。
      方向：0–100 原值直接用，越高=今天跌停家数在历史上越高=越恐慌，**不做 100− 反转**。
    """
    win = history_rows[-window:] if window else []
    enough = len(win) >= min_sample
    q_ld = percentile_rank([r["limit_down_pct"] for r in win], raw["limit_down_pct"]) if enough else None
    q_up = percentile_rank([r["up_pct"] for r in win], raw["up_pct"]) if enough else None
    q_med = percentile_rank([r["median_pct"] for r in win], raw["median_pct"]) if enough else None
    # 跌停家数分位：只用带 limit_down 的历史行（旧库行/缺值行不进窗口，不补 0）
    cnts = [r["limit_down"] for r in win if r.get("limit_down") is not None]
    q_ldc = None
    if len(cnts) >= min_sample and raw.get("limit_down") is not None:
        q_ldc = percentile_rank(cnts, raw["limit_down"])
    q_amt = _q_amount(raw, win, min_sample, amount_window)
    # 涨停家数分位（2026-10-31 主人标注 63「没有涨停数据」）：
    #   与跌停家数分位同窗/同 percentile_rank/同 MIN_SAMPLE，方向相反——
    #   涨停越多越不恐慌，**本函数只给原值分位**，取 100− 由消费端做（与 q_limit_down_count 对称）。
    #   **不进 panic_score 合成分数**（禁加清单：不改恐慌广度口径，只加展示项）。
    lups = [r["limit_up"] for r in win if r.get("limit_up") is not None]
    q_lup = None
    if len(lups) >= min_sample and raw.get("limit_up") is not None:
        q_lup = percentile_rank(lups, raw["limit_up"])
    val = panic_score(q_ld, q_up, q_med, q_amt)
    return {"q_limit_down": _r2(q_ld), "q_limit_down_count": _r2(q_ldc),
            "q_limit_up": _r2(q_lup),
            "q_up": _r2(q_up), "q_median": _r2(q_med), "q_amount": _r2(q_amt),
            "panic": val, "state": state_of(val)}


def _r2(x):
    return None if x is None else round(float(x), 2)


# ---------------------------------------------------------------- 量能因子（第四项，2026-10-29）
# 口径（主人 2026-10-29 定，改之前先想清楚三层）：
#   ① 原始值 = 当日全天成交额 ÷ 昨日全天成交额；
#   ② 分位 = 与价三维同窗口 / 同 percentile_rank / 同 MIN_SAMPLE，只用当日之前历史；
#   ③ 方向 = 放量下跌更恐慌（分位越高越恐慌，不取 100−），且**只在全A中位 < 0 时计入**。
# 全天成交额：盘中用预估（`forecast_full_day_amount`，口径「累计÷w(t)」，
#   w(t)=近 20 日同刻累计占全天的中位数，由 intraday_collector / tick_feed 在产）；
#   收盘后用实际全天额。昨日额取 880005 .day 上一交易日（与家数同源），
#   .day 未跟上时退 intraday 的 prev_same_time_amount（进度≈1 时它即昨日全天）。
AMOUNT_CODE = "880005"          # 与家数同源：.day amount 字段 = 全市场全天成交额（元）
INTRADAY_NAME = "intraday.json"


def amount_by_day():
    """880005 .day → {YYYYMMDD: 全天成交额(元)}；无 amount 的行跳过（不补 0）。"""
    return {str(r["date"]): float(r["amount"])
            for r in read_tdx_day(AMOUNT_CODE) if r.get("amount")}


def _pos(x):
    """正数才认（0 / None / 非数 → None）：成交额 0 是缺数据，不是「缩量到 0」。"""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def volume_ratio(cur_amount, prev_amount):
    """当日全天成交额 ÷ 昨日全天成交额（4 位小数）；任一缺失/非正 → None。"""
    cur, prev = _pos(cur_amount), _pos(prev_amount)
    if cur is None or prev is None:
        return None
    return round(cur / prev, 4)


def amount_ratio_window(calendar, amounts=None, end8=None, window=WINDOW):
    """按交易日历对齐的「日额/前日额」历史（严格早于 end8），返回末尾 window 项。

    calendar 是升序 YYYYMMDD 列表（调用方给序列库的日期列）；只收日历相邻且两天都有额度的对——
    .day 缺日时整对丢弃（禁拿两日额度当一日）。样本不足由 score_row 如实不出分位。
    """
    amt = amount_by_day() if amounts is None else amounts
    out = []
    for i in range(1, len(calendar)):
        d, p = str(calendar[i]), str(calendar[i - 1])
        if end8 is not None and d >= str(end8):
            break
        if d not in amt or p not in amt:
            continue
        r = volume_ratio(amt[d], amt[p])
        if r is not None:
            out.append(r)
    return out[-window:] if window else out


def _q_amount(raw, win, min_sample, amount_window=None):
    """量能因子的滚动分位（第四项）。

    · 只在当日全A中位 < 0（下跌日）时计入：上涨日放量不算恐慌，返回 None 让分母让位；
    · 窗口优先用调用方给的 amount_window（.day 口径），否则用行内已积累的 amount_ratio；
    · 样本 < min_sample → None（与价三维同阀值，不出分位）。
    """
    ratio = raw.get("amount_ratio")
    med = raw.get("median_pct")
    if ratio is None or med is None or med >= 0:
        return None
    if amount_window is None:
        window_vals = [r["amount_ratio"] for r in win if r.get("amount_ratio") is not None]
    else:
        window_vals = list(amount_window)
    if len(window_vals) < min_sample:
        return None
    return percentile_rank(window_vals, ratio)


def intraday_path():
    """盘中成交额落点（data/panel/intraday.json；测试用 DSH_PANIC_INTRADAY 覆盖）。"""
    return os.environ.get("DSH_PANIC_INTRADAY") or os.path.join(PANEL_DIR, INTRADAY_NAME)


def intraday_turnover():
    """读 intraday.json 的 market_turnover 段（缺失/损坏/形状不对 → {}）。只读。"""
    try:
        with open(intraday_path(), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    mt = doc.get("market_turnover") if isinstance(doc, dict) else None
    return mt if isinstance(mt, dict) else {}


def prev_trading_day(day8, fallback=None):
    """day8 的上一交易日（YYYYMMDD）：交易日历优先，不可用 → fallback（不猜）。"""
    try:
        from common.trading_calendar import get_trading_dates  # noqa: PLC0415
        d = datetime.datetime.strptime(str(day8), "%Y%m%d").date()
        days = [str(x).replace("-", "") for x in
                get_trading_dates((d - datetime.timedelta(days=30)).strftime("%Y%m%d"), str(day8))]
        earlier = [x for x in days if x < str(day8)]
        if earlier:
            return earlier[-1]
    except Exception:  # noqa: BLE001 - 日历不可用 → 兜底
        pass
    return fallback


def turnover_context(day8, prev8=None, kind="live", intraday=None, amounts=None):
    """量能因子的当日输入（盘中用预估值、收盘后用实际值）。

    返回 {amount, amount_kind, amount_prev, amount_ratio, amount_ratio_same_time, amount_source}：
      · live  → amount = forecast_full_day_amount（预估全天），amount_kind = "forecast"；
      · close → amount = 实际全天额（880005 .day 当日 > intraday.total_amount），kind = "actual"；
      · 其余时段 / intraday.json 不是当日 / 预估缺失 → 全 None（不拿隔日数据冒充，不自己拉 5m K 线重算）；
      · amount_ratio_same_time = 当前累计 ÷ 昨日同时刻（**校验用**：与 amount_ratio 背离说明是
        盘中节奏差异而非真放量；只供人工判读，**不参与打分、不自动调分**）。
    """
    out = {"amount": None, "amount_kind": None, "amount_prev": None,
           "amount_ratio": None, "amount_ratio_same_time": None, "amount_source": None}
    if kind not in ("live", "close"):
        return out
    day8 = str(day8)
    amt = amount_by_day() if amounts is None else amounts
    mt = intraday_turnover() if intraday is None else (intraday if isinstance(intraday, dict) else {})
    fresh = str(mt.get("asof") or "")[:10].replace("-", "") == day8
    total = _pos(mt.get("total_amount")) if fresh else None
    prev_same = _pos(mt.get("prev_same_time_amount")) if fresh else None
    prog = mt.get("progress")
    prog_ok = isinstance(prog, (int, float)) and float(prog) >= 0.99

    if kind == "close":
        day_amt, src = _pos(amt.get(day8)), "tdx:%s.day" % AMOUNT_CODE
        out["amount_kind"] = "actual"
        if day_amt is None and total is not None and prog_ok:
            day_amt, src = total, "intraday:total_amount"
    else:
        day_amt = _pos(mt.get("forecast_full_day_amount")) if fresh else None
        src = "intraday:forecast_full_day_amount"
        out["amount_kind"] = "forecast"

    prev_key = str(prev8) if prev8 else ""
    prev_amt, psrc = (_pos(amt.get(prev_key)) if prev_key else None), "tdx:%s.day" % AMOUNT_CODE
    if prev_amt is None and prev_same is not None and prog_ok:
        prev_amt, psrc = prev_same, "intraday:prev_same_time_amount"

    out.update({
        "amount": None if day_amt is None else round(day_amt, 2),
        "amount_prev": None if prev_amt is None else round(prev_amt, 2),
        "amount_ratio": volume_ratio(day_amt, prev_amt),
        "amount_ratio_same_time": volume_ratio(total, prev_same),
        "amount_source": None if day_amt is None else "%s|prev=%s" % (src, psrc),
    })
    return out


# ---------------------------------------------------------------- 历史源读取
def read_tdx_day(code):
    """读通达信 sh{code}.day → [{date:int, open, high, low, close, amount}]（缺失/损坏 → []）。
    32B/条：date, open, high, low, close, amount(f), vol, reserved。"""
    path = os.path.join(day_dir(), f"sh{code}.day")
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return []
    out = []
    for i in range(len(raw) // 32):
        try:
            d, o, h, l, c, amt, _v, _r = struct.unpack("<IIIIIfII", raw[i * 32:(i + 1) * 32])
        except struct.error:
            break
        out.append({"date": int(d), "open": o, "high": h, "low": l, "close": c, "amount": amt})
    return out


def fetch_breadth_bars_eltdx(count=800):
    """eltdx 日线取 880005/880006 → {YYYYMMDD: {up, down, total, limit_down, limit_up}}。

    **仅用于补 .day 缺日**（2026-10-23 实证：.day 缺 20261016/20261019/20261020，
    eltdx 同日有数据，且字段同源同语义：880005 open=跌/close=涨/high=总数，
    880006 open=跌停/close=涨停；与 .day ÷100 逐值相等）。
    可用性已用 sentiment 表对账：20261016 涨3301/跌2128、20261020 涨3778/跌1668，两边一致。
    失败/不可达 → {}（调用方按缺口如实留空，不插值）。"""
    try:
        if QMT312_DIR not in sys.path:
            sys.path.insert(0, QMT312_DIR)
        from eltdx import TdxClient  # noqa: PLC0415
        out = {}
        with TdxClient(timeout=10, probe_hosts=False) as cli:
            for code in ("sh880005", "sh880006"):
                ks = cli.bars.get(code, period="day", count=count)
                bars = getattr(ks, "bars", None) or []
                for b in bars:
                    d = b.time.strftime("%Y%m%d") if getattr(b, "time", None) else None
                    if not d:
                        continue
                    slot = out.setdefault(d, {})
                    if code.endswith("880005"):
                        slot.update({"up": int(round(b.close)), "down": int(round(b.open)),
                                     "total": int(round(b.high)),
                                     "amount": float(getattr(b, "amount", 0) or 0) or None})
                    else:
                        slot.update({"limit_down": int(round(b.open)),
                                     "limit_up": int(round(b.close))})
    except Exception:  # noqa: BLE001 - 单次失败即降级，不重试
        return {}
    return {d: v for d, v in out.items()
            if all(k in v for k in ("up", "down", "total", "limit_down", "limit_up"))}


def build_breadth_by_day(calendar=None, fill_gaps=True):
    """880005/880006 .day → {YYYYMMDD: {up, down, limit_down, limit_up, total, src}}。

    口径（研究文档 §八）：880005 close=涨×100、open=跌×100、high=总数×100；
    880006 open=跌停×100、close=涨停×100。两文件各自缺日 → 该日不产行（不插值、不猜）。

    fill_gaps=True（2026-10-23 补）：.day 有缺日时，用 eltdx 同源日线补该日（src='eltdx'），
    只补缺的、不改 .day 已有的任何值（src='tdx'）。eltdx 也不可达 → 该日仍缺。
    """
    d5 = {r["date"]: r for r in read_tdx_day("880005")}
    d6 = {r["date"]: r for r in read_tdx_day("880006")}
    out = {}
    for date in d5.keys() & d6.keys():
        r5, r6 = d5[date], d6[date]
        up, down, total = r5["close"] // 100, r5["open"] // 100, r5["high"] // 100
        if up + down <= 0:
            continue
        out[str(date)] = {"up": int(up), "down": int(down), "total": int(total),
                          "limit_down": int(r6["open"] // 100),
                          "limit_up": int(r6["close"] // 100), "src": "tdx"}
    if not fill_gaps:
        return out
    # 要补的日：给了交易日历 → 日历上缺的全补；未给 → 只能看出两文件交集外的日
    if calendar:
        missing = [d for d in calendar if d not in out]
    else:
        missing = sorted((set(d5) | set(d6)) - (set(d5) & set(d6)))
    if not missing:
        return out
    fill = fetch_breadth_bars_eltdx()
    for date in missing:
        v = fill.get(str(date))
        if not v or v["up"] + v["down"] <= 0:
            continue
        out[str(date)] = {**v, "src": "eltdx"}
    return out


def build_calendar(conn, start8=RAW_START, end8=None, min_count=2000):
    """交易日历 = kline 中当日 A 股样本数 ≥ min_count 的日期（升序 YYYYMMDD）。
    唯一源是库里真实存在行情条的交易日；**不建第二套周末/节假日表**。"""
    cond = " OR ".join(["substr(ts_code,1,3)=?"] * len(A_PREFIXES))
    sql = (f"select trade_date, count(*) n from kline where trade_date>=? and ({cond})")
    args = [start8] + list(A_PREFIXES)
    if end8:
        sql += " and trade_date<=?"
        args.append(end8)
    sql += " group by trade_date having n>=? order by trade_date"
    args.append(min_count)
    return [r[0] for r in conn.execute(sql, args)]


def build_median_by_day(conn, calendar, start8=RAW_START, end8=None):
    """全A日涨跌幅中位数（按交易日历对齐）→ {YYYYMMDD: {median, n}}。

    口径（研究文档 §七）：
      · 只取 A 股前缀（剔指数/ETF/北交所其它板），停牌（vol=0）剔除；
      · **前收 = 交易日历上的上一交易日 close**：个股该日或上一交易日无 bar（停牌/缺日）→ 当日不计；
      · 单日样本 <2000 只 → 该日不产中位（不猜）。
    """
    cond = " OR ".join(["substr(ts_code,1,3)=?"] * len(A_PREFIXES))
    sql = (f"select ts_code, trade_date, close, vol from kline where trade_date>=? and ({cond})")
    args = [start8] + list(A_PREFIXES)
    if end8:
        sql += " and trade_date<=?"
        args.append(end8)
    sql += " order by ts_code, trade_date"

    idx_of = {d: i for i, d in enumerate(calendar)}
    per_day = {d: [] for d in calendar}

    def flush(bars):
        for i in range(1, len(bars)):
            d, cl, vol = bars[i]
            pd, pcl, pvol = bars[i - 1]
            j = idx_of.get(d)
            if j is None or j == 0 or calendar[j - 1] != pd:
                continue          # 上一根不是日历上的上一交易日 → 跨缺日，禁相减
            if not vol or not pvol or not pcl:
                continue          # 停牌剔除
            chg = (cl / pcl - 1.0) * 100.0
            if -50.0 < chg < 50.0:   # 异常值（老股本/退市回填）不参与中位
                per_day[d].append(chg)

    cur, bars = None, []
    for ts, d, cl, vol in conn.execute(sql, args):
        if ts != cur:
            if cur:
                flush(bars)
            cur, bars = ts, []
        bars.append((d, cl, vol))
    if cur:
        flush(bars)

    out = {}
    for d in calendar:
        arr = per_day[d]
        if len(arr) >= 2000:
            out[d] = {"median": round(float(statistics.median(arr)), 4), "n": len(arr)}
    return out


def fetch_880009_daily(count=800):
    """eltdx 880009 日线 → {YYYYMMDD: close}（仅用作 .day 缺日时的差校验兑底）。失败 → {}。"""
    try:
        if QMT312_DIR not in sys.path:
            sys.path.insert(0, QMT312_DIR)
        from eltdx import TdxClient  # noqa: PLC0415
        with TdxClient(timeout=10, probe_hosts=False) as cli:
            ks = cli.bars.get("sh880009", period="day", count=count)
            bars = getattr(ks, "bars", None) or []
        return {b.time.strftime("%Y%m%d"): float(b.close) for b in bars if getattr(b, "time", None)}
    except Exception:  # noqa: BLE001
        return {}


def build_history(start8=RAW_START, end8=None, db_path=None, fill_gaps=True):
    """一次性回补：kline 中位 + 880005/880006 家数 → 原始三项 + 滚动分位 + 恐慌广度。

    返回 series（升序）；只有三项齐全的交易日才成行（缺日跳过，不插值）。
    fill_gaps=True 时 .day 缺日先由 eltdx 同源日线补齐（见 build_breadth_by_day）。
    """
    import sqlite3  # noqa: PLC0415 - 仅回补/追加用，import 卫生
    db = db_path or DB_PATH
    conn = sqlite3.connect(f"file:{db}?mode=ro".replace("\\", "/"), uri=True)
    try:
        calendar = build_calendar(conn, start8, end8)
        medians = build_median_by_day(conn, calendar, start8, end8)
    finally:
        conn.close()
    breadth = build_breadth_by_day(calendar=calendar, fill_gaps=fill_gaps)
    # 量能因子（2026-10-31 主人「把历史补一下」）：全天额取 880005 .day 的 amount（与家数同源），
    #   比值 = 当日 ÷ 上一交易日；两天任一缺额 → None（不补 0、不插值，禁拿两日额度当一日）。
    #   历史全量补：行内带 amount_ratio 后，_attach_percentiles 会自动算 q_amount（仍只在下跌日计入）。
    amounts = amount_by_day()
    # vipdoc .day 未跟上（实测 2026-10-22 后停更）→ 用 eltdx 同源日线补当日成交额（元，同单位）。
    #   只补 .day 缺的日，不改 .day 已有的任何值；eltdx 也不可达 → 该日无额（ratio 为 None）。
    miss_amt = [d for d in calendar if d not in amounts]
    elt_amt_days = set()
    if miss_amt:
        fill_amt = fetch_breadth_bars_eltdx()
        for d in miss_amt:
            v = fill_amt.get(str(d))
            if v and v.get("amount"):
                amounts[str(d)] = float(v["amount"])
                elt_amt_days.add(str(d))

    series = []
    for i, d in enumerate(calendar):
        b, m = breadth.get(d), medians.get(d)
        if not b or not m:
            continue
        denom = b["up"] + b["down"]
        if denom <= 0:
            continue
        amt_cur = amounts.get(d)
        amt_prev = amounts.get(calendar[i - 1]) if i > 0 else None
        series.append({
            "date": d,
            "prev_cal": calendar[i - 1] if i > 0 else None,
            "up": b["up"], "down": b["down"], "total": b["total"],
            "limit_down": b["limit_down"],
            "limit_up": b.get("limit_up"),
            "up_pct": round(b["up"] / denom * 100.0, 4),
            "limit_down_pct": round(b["limit_down"] / denom * 100.0, 4),
            "median_pct": m["median"],
            "n": m["n"],
            "breadth_src": b.get("src"),
            "amount": amt_cur,
            "amount_kind": "actual" if amt_cur else None,
            "amount_prev": amt_prev,
            "amount_ratio": volume_ratio(amt_cur, amt_prev),
            "amount_source": (("eltdx:880005" if d in elt_amt_days else "tdx:880005 .day")
                              if amt_cur else None),
        })

    _attach_percentiles(series)
    if fill_gaps:
        # .day 缺日（如 880009 缺 20261016）导致差记录少一条 → 用 eltdx 同源日线兑底
        _attach_tdx_medians(series, fetch_880009_daily())
    return series


def _attach_tdx_medians(series, closes):
    """给 series 每行补 tdx_median_pct（880009 涨跌幅，按日历上一行算）；不足数据则 None。"""
    for i, r in enumerate(series):
        if i == 0 or not closes:
            continue
        cur, prev = closes.get(r["date"]), closes.get(series[i - 1]["date"])
        if cur and prev:
            r["tdx_median_pct"] = round((cur / prev - 1.0) * 100.0, 4)


def _attach_percentiles(series):
    """就地给 series 每行补 q_limit_down / q_up / q_median / panic / state（只用当日之前历史）。"""
    for i, row in enumerate(series):
        scored = score_row(series[:i], row)
        row.update(scored)


def median_diff_entries(series, end8=None, keep=DIFF_KEEP):
    """880009 日涨跌幅 vs kline 自算中位的逐日差（研究文档 §八 校验项）。

    两边并存才记录；**880009 的涨跌幅也按序列（=交易日历）的上一行算**——
    880009 自身缺 20261016，若直接拿相邻两条 .day 相减会把两日行情当一日（任务书明令禁止）。
    优先用行上已算好的 tdx_median_pct（eltdx 兑底），否则回退读 .day。
    返回 [{date, self_median, tdx_median, diff_pp}]（保留最近 keep 条）。
    """
    by_day = {str(r["date"]): r for r in read_tdx_day("880009")}
    out = []
    for i in range(1, len(series)):
        ds, dprev = series[i]["date"], series[i - 1]["date"]
        if end8 and ds > end8:
            continue
        if series[i].get("prev_cal") and series[i]["prev_cal"] != dprev:
            continue  # 上一行不是日历上的上一交易日（.day 缺日）→ 不比（禁拿多日当一日）
        tdx_chg = series[i].get("tdx_median_pct")
        if tdx_chg is None:
            cur, prev = by_day.get(ds), by_day.get(dprev)
            if not cur or not prev or not prev["close"]:
                continue
            tdx_chg = (cur["close"] / prev["close"] - 1.0) * 100.0
        out.append({"date": ds, "self_median": series[i]["median_pct"],
                    "tdx_median": round(float(tdx_chg), 4),
                    "diff_pp": round(float(tdx_chg) - series[i]["median_pct"], 4)})
    return out[-keep:] if keep else out


def diff_summary(entries):
    """差记录汇总（审计用）：n / 均值 / 中位 / 最大绝对偏差。"""
    if not entries:
        return {"n": 0}
    diffs = [e["diff_pp"] for e in entries]
    return {"n": len(diffs),
            "mean_pp": round(sum(diffs) / len(diffs), 4),
            "median_pp": round(float(statistics.median(diffs)), 4),
            "max_abs_pp": round(max(abs(x) for x in diffs), 4)}


# ---------------------------------------------------------------- 落库
def load_store():
    path = store_path()
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {"meta": {}, "series": []}
    if not isinstance(doc, dict) or not isinstance(doc.get("series"), list):
        return {"meta": {}, "series": []}
    return doc


def save_store(doc):
    path = store_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    doc.setdefault("meta", {})
    doc["meta"].update({
        "schema_version": "1.0.0",
        "document_type": "panic_breadth",
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "window": WINDOW,
        "min_sample": MIN_SAMPLE,
        "count": len(doc.get("series") or []),
        "last": (doc.get("series") or [{}])[-1].get("date"),
        "source": "tdx:880005+880006 .day | kline:全A涨跌中位数（自算）| 成交额:880005 .day（历史全量）/ intraday 预估（盘中）",
        "note": ("恐慌广度=有效项250日滚动分位均值反向（低值=恐慌）；价三维=跌停占比/上涨占比/中位，"
                 "量一维=当日全天额÷昨日全天额（盘中用预估，只在下跌日计入）；"
                 "limit_up/q_limit_up=涨停家数及其分位（展示项，不进合成分数）；"
                 "历史中位=kline自算，实时中位=880009 快照；仅面板展示，不接闸位/信号"),
    })
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------- 快照（实时）
def fetch_880_snapshot(codes=("880005", "880006", "880009")):
    """eltdx 一次快照取 880005/880006/880009 → {code: {last, open, high, pre_close}}。
    面板同款调用（`eltdx.TdxClient().quotes.get_snapshots`）；失败返回 {}（一次尝试，不重试）。"""
    try:
        if QMT312_DIR not in sys.path:
            sys.path.insert(0, QMT312_DIR)
        from eltdx import TdxClient  # noqa: PLC0415
        with TdxClient(timeout=8, probe_hosts=False) as cli:
            snaps = cli.quotes.get_snapshots([f"sh{c}" for c in codes])
    except Exception:  # noqa: BLE001 - 单次失败即降级，不重试
        return {}
    out = {}
    for s in snaps or []:
        code = str(getattr(s, "code", "") or "")
        if not code:
            continue
        out[code] = {
            "last": getattr(s, "last_price", None),
            "open": getattr(s, "open_price", None),
            "high": getattr(s, "high_price", None),
            "pre_close": getattr(s, "pre_close_price", None),
        }
    return out


def raw_from_snapshot(snap):
    """快照 → 当日原始值 {up, down, limit_down, limit_up, up_pct, limit_down_pct, median_pct}。
    缺任一必要字段 → None（不编造）；limit_up 是展示项（不进合成分数），取不到只置 None。"""
    s5, s6, s9 = snap.get("880005"), snap.get("880006"), snap.get("880009")
    if not s5 or not s6 or not s9:
        return None
    try:
        up, down = int(round(float(s5["last"]))), int(round(float(s5["open"])))
        limit_down = int(round(float(s6["open"])))
        limit_up = int(round(float(s6["last"]))) if s6.get("last") is not None else None
        last, pre = float(s9["last"]), float(s9["pre_close"])
    except (TypeError, ValueError, KeyError):
        return None
    if up + down <= 0 or pre == 0:
        return None
    denom = up + down
    return {"up": up, "down": down, "limit_down": limit_down, "limit_up": limit_up,
            "up_pct": round(up / denom * 100.0, 4),
            "limit_down_pct": round(limit_down / denom * 100.0, 4),
            "median_pct": round((last / pre - 1.0) * 100.0, 4)}


# ---------------------------------------------------------------- 追加
def _prev_trading_day(day8, conn, series_last=None):
    """day8 的上一交易日（YYYYMMDD）；优先交易日历，退化为 kline 里最后一个 <day8 的密集日。"""
    got = prev_trading_day(day8)
    if got:
        return got
    try:
        cond = " OR ".join(["substr(ts_code,1,3)=?"] * len(A_PREFIXES))
        rows = conn.execute(
            f"select trade_date from kline where trade_date<? and ({cond}) "
            f"group by trade_date having count(*)>=2000 order by trade_date desc limit 1",
            [day8] + list(A_PREFIXES)).fetchone()
        if rows:
            return rows[0]
    except Exception:  # noqa: BLE001
        pass
    return series_last


def _median_for_day(conn, day8, prev8):
    """单日全A中位（只取 day8/prev8 两天，按日历对齐）→ (median, n) 或 (None, 0)。"""
    cond = " OR ".join(["substr(ts_code,1,3)=?"] * len(A_PREFIXES))
    rows = conn.execute(
        f"select ts_code, trade_date, close, vol from kline where trade_date in (?,?) and ({cond})",
        [prev8, day8] + list(A_PREFIXES)).fetchall()
    cur, prev = {}, {}
    for ts, d, cl, vol in rows:
        (cur if d == day8 else prev)[ts] = (cl, vol)
    chgs = []
    for ts, (cl, vol) in cur.items():
        p = prev.get(ts)
        if not p or not vol or not p[1] or not p[0]:
            continue
        chg = (cl / p[0] - 1.0) * 100.0
        if -50.0 < chg < 50.0:
            chgs.append(chg)
    if len(chgs) < 2000:
        return None, len(chgs)
    return round(float(statistics.median(chgs)), 4), len(chgs)


def append_day(day8=None, db_path=None):
    """每日追加（盘后跑）：把 day8 一行补进序列。

    · 家数（涨/跌/跌停）优先取 880005/880006 .day；.day 未更新时用 eltdx 收盘快照（不编造）；
    · 中位优先 kline 自算（与历史口径一致）；kline 当日未灌库时退 880009（并记差）；
    · 只在「上一行就是上一交易日」时追加，否则整段重算（缺口自愈）；同日重复运行幂等。
    返回 {ok, date, appended|reason, panic}。
    """
    import sqlite3  # noqa: PLC0415
    day8 = day8 or datetime.datetime.now().strftime("%Y%m%d")
    doc = load_store()
    series = doc.get("series") or []

    db = db_path or DB_PATH
    conn = sqlite3.connect(f"file:{db}?mode=ro".replace("\\", "/"), uri=True)
    try:
        if series and series[-1]["date"] == day8:
            # 同日重跑：kline 中位后到（当日 18:00 才灌库）→ 用自算值把该行补正（分位只用此前行，不用重算全链）
            up = _upgrade_row_median(conn, doc, series, day8)
            if up:
                return {"ok": True, "date": day8, "reason": "upgraded",
                        "panic": series[-1].get("panic")}
            return {"ok": True, "date": day8, "reason": "already", "panic": series[-1].get("panic")}
        prev8 = _prev_trading_day(day8, conn, series[-1]["date"] if series else None)
        gap = bool(series) and prev8 != series[-1]["date"]
        if not series or gap:
            # 缺口/首次 → 整段重算（自愈，仍只用历史分位）
            fresh = build_history(RAW_START, day8, db_path=db)
            if not fresh:
                return {"ok": False, "date": day8, "reason": "no_data"}
            doc["series"] = fresh
            series = fresh
            if series[-1]["date"] == day8:
                _save_with_diffs(doc, series)
                return {"ok": True, "date": day8, "reason": "rebuilt", "panic": series[-1].get("panic")}
            prev8 = series[-1]["date"]

        bias = build_breadth_by_day(calendar=[day8]).get(day8)
        snap = fetch_880_snapshot()
        raw_snap = raw_from_snapshot(snap) if snap else None
        if not bias and raw_snap:
            bias = {"up": raw_snap["up"], "down": raw_snap["down"],
                    "limit_down": raw_snap["limit_down"],
                    "total": raw_snap["up"] + raw_snap["down"],
                    "limit_up": raw_snap.get("limit_up")}
        if not bias:
            return {"ok": False, "date": day8, "reason": "breadth_missing"}

        med, n = _median_for_day(conn, day8, prev8)
        median_src = "kline"
        tdx_med = None
        if med is None:
            if raw_snap:
                med, n, median_src = raw_snap["median_pct"], 0, "eltdx:880009"
            else:
                return {"ok": False, "date": day8, "reason": "median_missing"}
        else:
            # 有 kline 中位时，顺带取 880009 当日涨跌幅记差（.day 优先，缺则用快照）
            d9 = {r["date"]: r for r in read_tdx_day("880009")}
            if int(day8) in d9 and int(prev8) in d9 and d9[int(prev8)]["close"]:
                tdx_med = round((d9[int(day8)]["close"] / d9[int(prev8)]["close"] - 1.0) * 100.0, 4)
            elif raw_snap:
                tdx_med = raw_snap["median_pct"]

        denom = bias["up"] + bias["down"]
        row = {
            "date": day8,
            "prev_cal": prev8,
            "up": int(bias["up"]), "down": int(bias["down"]),
            "total": int(bias.get("total") or denom),
            "limit_down": int(bias["limit_down"]),
            "limit_up": (int(bias["limit_up"]) if bias.get("limit_up") is not None else None),
            "up_pct": round(bias["up"] / denom * 100.0, 4),
            "limit_down_pct": round(bias["limit_down"] / denom * 100.0, 4),
            "median_pct": med, "n": n,
            "median_src": median_src,
        }
        # 量能因子（2026-10-29 第四项）：盘后追加取实际全天额；取不到就留空（不分位、不补 0）
        vol = turnover_context(day8, prev8, "close")
        for k in ("amount", "amount_kind", "amount_prev", "amount_ratio",
                  "amount_ratio_same_time", "amount_source"):
            row[k] = vol.get(k)
        row.update(score_row(series, row,
                             amount_window=amount_ratio_window([str(r["date"]) for r in series],
                                                               end8=day8)))
        series.append(row)
        doc["series"] = series
        _save_with_diffs(doc, series, tdx_median=tdx_med)
        if tdx_med is not None and abs(tdx_med - med) > DIFF_WARN_PP:
            _log(f"WARN {day8} 880009 {tdx_med}% vs kline 自算 {med}% "
                 f"差 {round(tdx_med - med, 4)}pp > {DIFF_WARN_PP}pp")
        return {"ok": True, "date": day8, "reason": "appended", "panic": row.get("panic")}
    finally:
        conn.close()


def _upgrade_row_median(conn, doc, series, day8):
    """末行中位当初用 880009 快照兑底（kline 当时未灌库）→ 现在能自算就换成自算值并重打分。
    返回 True=已补正。只动末行，不碰历史（分位只用当日之前历史，换当日值不影响前序）。"""
    last = series[-1]
    if last.get("median_src", "kline") == "kline":
        return False
    prev8 = last.get("prev_cal") or _prev_trading_day(day8, conn)
    if not prev8:
        return False
    med, n = _median_for_day(conn, day8, prev8)
    if med is None:
        return False
    tdx_med = last.get("median_pct")
    last.update({"median_pct": med, "n": n, "median_src": "kline"})
    last.update(score_row(series[:-1], last,
                          amount_window=amount_ratio_window([str(r["date"]) for r in series],
                                                            end8=day8)))
    doc["series"] = series
    _save_with_diffs(doc, series, tdx_median=tdx_med)
    return True


def _save_with_diffs(doc, series, tdx_median=None):
    """写库前刷新 meta.median_diff（880009 vs kline 自算逐日差）。"""
    entries = median_diff_entries(series)
    if tdx_median is not None and series:
        last = series[-1]
        entries = [e for e in entries if e["date"] != last["date"]]
        entries.append({"date": last["date"], "self_median": last["median_pct"],
                        "tdx_median": tdx_median,
                        "diff_pp": round(tdx_median - last["median_pct"], 4)})
        entries = entries[-DIFF_KEEP:] if DIFF_KEEP else entries
    doc.setdefault("meta", {})["median_diff"] = entries
    doc["meta"]["median_diff_summary"] = diff_summary(entries)
    return save_store(doc)


# ---------------------------------------------------------------- CLI
def cmd_backfill():
    series = build_history(RAW_START)
    if not series:
        print("[panic_breadth] FAIL 无可用历史（检查 kline / 880005 880006 .day）")
        return 1
    doc = {"series": series}
    path = _save_with_diffs(doc, series)
    s = doc["meta"].get("median_diff_summary") or {}
    print(f"[panic_breadth] backfill OK → {path}")
    print(f"    行数 {len(series)}  {series[0]['date']} ~ {series[-1]['date']}  "
          f"最新 恐慌广度={series[-1].get('panic')} ({series[-1].get('state')})")
    if s.get("n"):
        print(f"    880009 vs 自算 中位差：n={s['n']} 均值={s['mean_pp']}pp "
              f"中位={s['median_pp']}pp 最大绝对={s['max_abs_pp']}pp")
    return 0


def cmd_append(date8=None):
    res = append_day(date8)
    print(f"[panic_breadth] append {res.get('date')}: {res.get('reason')} "
          f"panic={res.get('panic')} ok={res.get('ok')}")
    return 0 if res.get("ok") else 1


def cmd_status():
    doc = load_store()
    series = doc.get("series") or []
    if not series:
        print("[panic_breadth] 空库（先 --backfill）")
        return 1
    last = series[-1]
    print(f"[panic_breadth] {store_path()}")
    print(f"    行数 {len(series)}  {series[0]['date']} ~ {last['date']}")
    print(f"    最新 {last['date']} 恐慌广度={last.get('panic')} ({last.get('state')}) "
          f"跌停占比={last['limit_down_pct']}% 上涨占比={last['up_pct']}% 中位={last['median_pct']}%")
    print(f"    分位 跌停={last.get('q_limit_down')} 上涨={last.get('q_up')} 中位={last.get('q_median')}"
          f" 量能={last.get('q_amount')}")
    if last.get("amount_ratio") is not None:
        print(f"    量能 成交额比={last.get('amount_ratio')}（同日刻比={last.get('amount_ratio_same_time')}，"
              f"{last.get('amount_kind')}）来源={last.get('amount_source')}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="恐慌广度序列生产者（冰点监控）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--backfill", action="store_true", help="一次性历史回补（盘后跑）")
    g.add_argument("--append", action="store_true", help="每日追加（盘后跑）")
    g.add_argument("--status", action="store_true", help="打印库状态")
    ap.add_argument("--date", default=None, help="追加指定交易日 YYYYMMDD（缺省今天）")
    args = ap.parse_args()
    if args.backfill:
        return cmd_backfill()
    if args.append:
        return cmd_append(args.date)
    return cmd_status()


if __name__ == "__main__":
    sys.exit(main())
