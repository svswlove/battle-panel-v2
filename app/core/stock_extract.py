# -*- coding: utf-8 -*-
"""股票代码/名称文本提取 + 券商交割单/持仓表格/外部 AI JSON 统一解析器。

纯标准库实现；动态读取 `<DATA_DIR>/stock_names.json`（含 `names` + `etfs`），
不写任何生产文件、不依赖第三方库。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from pathlib import Path
from typing import Any

from app.core import paths

# 允许的 A 股 / ETF / 北交所 6 位代码前缀
_VALID_PREFIXES = ("00", "30", "60", "68", "51", "56", "58", "15", "83", "43", "92")
_SH_PREFIXES = ("60", "68", "51", "56", "58")
_SZ_PREFIXES = ("00", "30", "15")
_BJ_PREFIXES = ("83", "43", "92")

# 逆回购过滤：888880 / 204* / 1318*
_REPO_PREFIXES = ("204", "1318")

# 6 位代码正则（可选 .SH/.SZ/.BJ 后缀或 SH/SZ/BJ 前缀，避免命中 8 位日期或长流水号）
_CODE_RE = re.compile(
    r"(?<![0-9A-Za-z])"
    r"(?:(?P<pre>SH|SZ|BJ))?"
    r"(?P<code6>(?:00|30|60|68|51|56|58|15|83|43|92)\d{4})"
    r"(?:\.(?P<suf>SH|SZ|BJ))?"
    r"(?![0-9A-Za-z])",
    re.IGNORECASE,
)

# 任意 6 位纯数字（用于解析表格中的证券代码列，便于识别逆回购并跳过）
_ANY_6DIGIT_RE = re.compile(r"(?<!\d)(\d{6})(?:\.(SH|SZ|BJ))?(?!\d)", re.IGNORECASE)

# 缓存 stock_names.json：key = (resolved_path, mtime_ns, size)
_CATALOG_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}

# ---------------------------------------------------------------- 券商表格表头与方向映射
_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("成交日期", "发生日期", "交割日期", "委托日期", "交易日期", "日期"),
    "time": ("成交时间", "发生时间", "委托时间", "时间"),
    "code": ("证券代码", "股票代码", "标的代码", "基金代码", "代码"),
    "name": ("证券名称", "股票名称", "标的名称", "证券简称", "股票简称", "名称"),
    "side": ("操作", "买卖标志", "业务名称", "买卖方向", "交易方向", "方向", "买卖", "摘要"),
    "price": ("成交均价", "成交价格", "成交价", "委托价格", "价格", "均价"),
    "cost_price": ("参考成本价", "持仓成本价", "摊薄成本价", "买入均价", "成本价", "保本价", "持仓成本"),
    "market_price": ("最新价", "当前价", "市价", "现价", "参考市价"),
    "qty": (
        "成交数量",
        "发生数量",
        "成交股数",
        "股票余额",
        "持仓数量",
        "证券数量",
        "当前持仓",
        "实际数量",
        "持仓股数",
        "可用余额",
        "余额",
        "数量",
    ),
    "amount": ("成交金额", "发生金额", "清算金额", "成交额", "金额"),
    "trade_id": ("合同编号", "成交编号", "委托编号", "流水号"),
}

_BUY_KEYWORDS = (
    "证券买入",
    "融资买入",
    "担保品买入",
    "买入",
    "买",
    "buy",
    "b",
    "申购",
    "网下申购",
    "新股申购",
    "etf申购",
)

_SELL_KEYWORDS = (
    "证券卖出",
    "融券卖出",
    "担保品卖出",
    "卖出",
    "卖",
    "sell",
    "s",
    "赎回",
    "etf赎回",
)

_SKIP_SIDE_KEYWORDS = (
    "银证转账",
    "银行转证券",
    "证券转银行",
    "利息归本",
    "利息",
    "红利税",
    "股息红利税",
    "红利入账",
    "股息入账",
    "红股入账",
    "托管转入",
    "托管转出",
    "质押回购",
    "逆回购",
    "融券回购",
    "国债回购",
    "撤单",
    "废单",
    "配号",
    "中签",
    "费用",
    "印花税",
    "佣金",
    "过户费",
)


def _resolve_data_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir).expanduser().resolve()
    env_d = os.environ.get("PANEL_V2_DATA_DIR")
    if env_d:
        return Path(env_d).expanduser().resolve()
    return paths.DATA_DIR


def is_repo_code(code6: str) -> bool:
    """判断是否为国债逆回购或非权益代码（888880 / 204* / 1318*）。"""
    c = str(code6 or "").strip()
    if not c:
        return False
    if "." in c:
        c = c.split(".", 1)[0]
    return c == "888880" or c.startswith(_REPO_PREFIXES)


def infer_exchange(code6: str) -> str:
    """由 6 位代码推导交易所后缀（SH / SZ / BJ）；未知前缀返回空串。"""
    c = str(code6 or "").strip()
    if len(c) != 6 or not c.isdigit():
        return ""
    if c.startswith(_SH_PREFIXES):
        return "SH"
    if c.startswith(_SZ_PREFIXES):
        return "SZ"
    if c.startswith(_BJ_PREFIXES):
        return "BJ"
    return ""


def normalize_ts_code(raw: Any) -> tuple[str, str]:
    """将任意代码输入规整为 `(ts_code, code6)`，非法或逆回购返回 `("", "")`。"""
    s = str(raw or "").strip().upper()
    if not s:
        return "", ""
    m = _ANY_6DIGIT_RE.search(s)
    if not m:
        return "", ""
    c6 = m.group(1)
    if is_repo_code(c6):
        return "", ""
    if not c6.startswith(_VALID_PREFIXES):
        return "", ""
    suf = (m.group(2) or "").upper()
    if not suf:
        # 检查前缀 SH/SZ/BJ
        m_pre = re.search(r"(SH|SZ|BJ)\s*" + re.escape(c6), s)
        if m_pre:
            suf = m_pre.group(1).upper()
    if suf not in ("SH", "SZ", "BJ"):
        suf = infer_exchange(c6)
    if not suf:
        return "", ""
    return f"{c6}.{suf}", c6


def load_stock_catalog(data_dir: Path | None = None) -> dict[str, Any]:
    """读取并缓存 `<DATA_DIR>/stock_names.json`（`names` + `etfs`）。

    返回：
      - `code_to_name`: `{code6: name}`
      - `code_to_ts`: `{code6: ts_code}`
      - `name_to_code`: `{name: code6}`（股票优先于同名 ETF）
      - `name_pattern`: 编译好的长名称优先正则（空表时为 None）
    """
    d_dir = _resolve_data_dir(data_dir)
    p = d_dir / "stock_names.json"
    if not p.is_file():
        return {
            "code_to_name": {},
            "code_to_ts": {},
            "name_to_code": {},
            "name_pattern": None,
        }
    try:
        st = p.stat()
        cache_key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return {
            "code_to_name": {},
            "code_to_ts": {},
            "name_to_code": {},
            "name_pattern": None,
        }
    cached = _CATALOG_CACHE.get(cache_key)
    if cached is not None:
        return cached

    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        doc = {}

    code_to_name: dict[str, str] = {}
    code_to_ts: dict[str, str] = {}
    name_to_code: dict[str, str] = {}

    if isinstance(doc, dict):
        # 兼容 names + etfs（以及顶层直接映射的精简测试夹具）
        sources: list[dict[str, Any]] = []
        if isinstance(doc.get("names"), dict):
            sources.append(doc["names"])
        if isinstance(doc.get("etfs"), dict):
            sources.append(doc["etfs"])
        if not sources:
            sources.append(doc)

        for src in sources:
            for raw_k, raw_v in src.items():
                if not isinstance(raw_v, str):
                    continue
                nm = raw_v.strip()
                if not nm:
                    continue
                ts_code, c6 = normalize_ts_code(raw_k)
                if not c6:
                    continue
                if c6 not in code_to_name:
                    code_to_name[c6] = nm
                    code_to_ts[c6] = ts_code
                if len(nm) >= 2 and nm not in name_to_code:
                    name_to_code[nm] = c6

    name_pattern = None
    if name_to_code:
        # 长名称优先，确保前缀重名时优先命中更长名称
        sorted_names = sorted(name_to_code.keys(), key=len, reverse=True)
        name_pattern = re.compile("|".join(re.escape(n) for n in sorted_names))

    catalog = {
        "code_to_name": code_to_name,
        "code_to_ts": code_to_ts,
        "name_to_code": name_to_code,
        "name_pattern": name_pattern,
    }
    # 防止缓存无限增长
    if len(_CATALOG_CACHE) > 16:
        _CATALOG_CACHE.clear()
    _CATALOG_CACHE[cache_key] = catalog
    return catalog


def resolve_stock_item(
    code: Any = None,
    name: Any = None,
    *,
    catalog: dict[str, Any] | None = None,
    require_in_catalog: bool = False,
) -> dict[str, str] | None:
    """将 `(code, name)` 规整为标准 `{"code": ts_code, "code6": c6, "name": nm}`。

    当 `require_in_catalog=True` 且 `catalog` 非空时，过滤未在 `stock_names.json` 登记的幻觉代码。
    """
    cat = catalog if catalog is not None else load_stock_catalog()
    c2n: dict[str, str] = cat.get("code_to_name") or {}
    c2ts: dict[str, str] = cat.get("code_to_ts") or {}
    n2c: dict[str, str] = cat.get("name_to_code") or {}
    has_cat = bool(c2n)

    raw_code = str(code or "").strip()
    raw_name = str(name or "").strip()

    ts_code, c6 = normalize_ts_code(raw_code)
    if c6:
        if has_cat and c6 in c2n:
            return {
                "code": ts_code if "." in raw_code.upper() else c2ts.get(c6, ts_code),
                "code6": c6,
                "name": c2n[c6],
            }
        # 代码不在名录时，尝试用名称反查真实代码
        if raw_name and raw_name in n2c:
            real_c6 = n2c[raw_name]
            return {
                "code": c2ts.get(real_c6, f"{real_c6}.{infer_exchange(real_c6)}"),
                "code6": real_c6,
                "name": c2n.get(real_c6, raw_name),
            }
        if require_in_catalog and has_cat:
            return None
        return {
            "code": ts_code,
            "code6": c6,
            "name": raw_name,
        }

    # 无代码或代码非法，尝试仅凭名称匹配
    if raw_name and raw_name in n2c:
        real_c6 = n2c[raw_name]
        return {
            "code": c2ts.get(real_c6, f"{real_c6}.{infer_exchange(real_c6)}"),
            "code6": real_c6,
            "name": c2n.get(real_c6, raw_name),
        }
    return None


def extract_stocks_from_text(
    text: str,
    data_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """从任意文本提取股票/ETF 列表，长名称优先匹配且保持原文出现顺序去重。

    返回：`[{"code": "603175.SH", "code6": "603175", "name": "超颖电子"}, ...]`
    """
    src = str(text or "")
    if not src.strip():
        return []

    cat = load_stock_catalog(data_dir)
    c2n: dict[str, str] = cat["code_to_name"]
    c2ts: dict[str, str] = cat["code_to_ts"]
    n2c: dict[str, str] = cat["name_to_code"]
    name_pat = cat["name_pattern"]

    # 收集 (start_pos, priority, code, code6, name)
    hits: list[tuple[int, int, str, str, str]] = []

    # 1) 6 位代码匹配
    for m in _CODE_RE.finditer(src):
        c6 = m.group("code6")
        if is_repo_code(c6):
            continue
        suf = (m.group("suf") or m.group("pre") or "").upper()
        if suf not in ("SH", "SZ", "BJ"):
            suf = infer_exchange(c6)
        if not suf:
            continue
        ts_code = f"{c6}.{suf}" if (m.group("suf") or m.group("pre")) else c2ts.get(c6, f"{c6}.{suf}")
        nm = c2n.get(c6, "")
        hits.append((m.start(), 0, ts_code, c6, nm))

    # 2) 长名称优先匹配
    if name_pat is not None:
        for m in name_pat.finditer(src):
            nm = m.group(0)
            c6 = n2c.get(nm)
            if not c6 or is_repo_code(c6):
                continue
            ts_code = c2ts.get(c6, f"{c6}.{infer_exchange(c6)}")
            hits.append((m.start(), 1, ts_code, c6, c2n.get(c6, nm)))

    hits.sort(key=lambda x: (x[0], x[1]))

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _pos, _prio, ts_code, c6, nm in hits:
        if c6 in seen:
            continue
        seen.add(c6)
        out.append({"code": ts_code, "code6": c6, "name": nm})
    return out


# ---------------------------------------------------------------- 数值与日期/方向规整辅助
def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s in ("-", "--", "—", "N/A", "null", "None"):
        return None
    s = s.replace(",", "").replace("¥", "").replace("￥", "").replace("元", "").replace("股", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _to_int_qty(val: Any) -> int:
    f = _to_float(val)
    if f is None:
        return 0
    return abs(int(round(f)))


def normalize_date8(raw: Any) -> str:
    """将 `2026-12-14` / `2026/12/14` / `20261214` 规整为 `YYYYMMDD`。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}{int(m.group(2)):02d}{int(m.group(3)):02d}"
    m8 = re.search(r"(?<!\d)(\d{8})(?!\d)", s)
    if m8:
        return m8.group(1)
    return ""


def normalize_time_hm(raw: Any) -> str:
    """将 `09:35:12` / `9:35` / `093512` 规整为 `HH:MM`。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.search(r"(\d{1,2}):(\d{2})(?::\d{2})?", s)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}:{mm:02d}"
    m6 = re.fullmatch(r"(\d{2})(\d{2})(?:\d{2})?", s)
    if m6:
        hh, mm = int(m6.group(1)), int(m6.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}:{mm:02d}"
    return ""


def normalize_side(raw: Any) -> str:
    """将券商买卖标志规整为 `BUY` / `SELL`，非成交行返回空串。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    sl = s.lower()
    for skip in _SKIP_SIDE_KEYWORDS:
        if skip in sl:
            return ""
    if sl in ("buy", "b", "买", "买入", "证券买入", "融资买入", "担保品买入"):
        return "BUY"
    if sl in ("sell", "s", "卖", "卖出", "证券卖出", "融券卖出", "担保品卖出"):
        return "SELL"
    for kw in _BUY_KEYWORDS:
        if kw in sl:
            return "BUY"
    for kw in _SELL_KEYWORDS:
        if kw in sl:
            return "SELL"
    return ""


def make_trade_id(
    date: str,
    time_hm: str,
    code6: str,
    side: str,
    price: float,
    qty: int,
    amount: float,
    contract_no: str = "",
) -> str:
    """生成确定性交割单去重 ID。"""
    cno = str(contract_no or "").strip()
    if cno:
        sig = f"cno|{date}|{code6}|{side}|{cno}|{qty}"
    else:
        sig = f"tr|{date}|{time_hm}|{code6}|{side}|{price:.4f}|{qty}|{amount:.2f}"
    return "tr_" + hashlib.sha1(sig.encode("utf-8")).hexdigest()[:16]


def _normalize_position_dict(
    raw: dict[str, Any],
    catalog: dict[str, Any],
    *,
    require_in_catalog: bool = False,
) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    stk = resolve_stock_item(
        raw.get("code") or raw.get("ts_code") or raw.get("code6") or raw.get("证券代码") or raw.get("股票代码"),
        raw.get("name") or raw.get("证券名称") or raw.get("股票名称"),
        catalog=catalog,
        require_in_catalog=require_in_catalog,
    )
    if not stk:
        return None
    qty = _to_int_qty(
        raw.get("qty")
        if raw.get("qty") is not None
        else (raw.get("shares") if raw.get("shares") is not None else raw.get("volume"))
    )
    cost = _to_float(
        raw.get("cost_price")
        if raw.get("cost_price") is not None
        else (raw.get("avg_cost") if raw.get("avg_cost") is not None else raw.get("price"))
    )
    if qty <= 0 and (cost is None or cost <= 0):
        return None
    out: dict[str, Any] = {
        "code": stk["code"],
        "code6": stk["code6"],
        "name": stk["name"],
        "qty": qty,
        "cost_price": round(cost, 4) if cost is not None and cost > 0 else None,
    }
    mp = _to_float(raw.get("market_price") if raw.get("market_price") is not None else raw.get("last_price"))
    if mp is not None and mp > 0:
        out["market_price"] = round(mp, 4)
    return out


def _normalize_trade_dict(
    raw: dict[str, Any],
    catalog: dict[str, Any],
    *,
    require_in_catalog: bool = False,
) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    stk = resolve_stock_item(
        raw.get("code") or raw.get("ts_code") or raw.get("code6") or raw.get("证券代码") or raw.get("股票代码"),
        raw.get("name") or raw.get("证券名称") or raw.get("股票名称"),
        catalog=catalog,
        require_in_catalog=require_in_catalog,
    )
    if not stk:
        return None
    side = normalize_side(raw.get("side") or raw.get("action") or raw.get("direction") or raw.get("操作") or raw.get("买卖标志"))
    if not side:
        return None
    date8 = normalize_date8(raw.get("date") or raw.get("trade_date") or raw.get("成交日期") or raw.get("发生日期"))
    time_hm = normalize_time_hm(raw.get("time") or raw.get("trade_time") or raw.get("成交时间"))
    price = _to_float(raw.get("price") if raw.get("price") is not None else raw.get("成交均价"))
    qty = _to_int_qty(raw.get("qty") if raw.get("qty") is not None else (raw.get("shares") if raw.get("shares") is not None else raw.get("volume")))
    amount = _to_float(raw.get("amount") if raw.get("amount") is not None else raw.get("成交金额"))

    if price is None or price <= 0:
        if amount is not None and amount > 0 and qty > 0:
            price = amount / qty
        else:
            price = 0.0
    if qty <= 0 and price > 0 and amount is not None and amount > 0:
        qty = int(round(abs(amount) / price))
    if qty <= 0:
        return None
    if amount is None or amount <= 0:
        amount = abs(price * qty)
    else:
        amount = abs(amount)

    price_r = round(price, 4)
    amount_r = round(amount, 2)
    contract_no = str(raw.get("contract_no") or raw.get("合同编号") or raw.get("成交编号") or "").strip()
    tid = str(raw.get("trade_id") or "").strip() or make_trade_id(
        date8, time_hm, stk["code6"], side, price_r, qty, amount_r, contract_no
    )
    return {
        "trade_id": tid,
        "date": date8,
        "time": time_hm,
        "code": stk["code"],
        "code6": stk["code6"],
        "name": stk["name"],
        "side": side,
        "price": price_r,
        "qty": qty,
        "amount": amount_r,
    }


# ---------------------------------------------------------------- JSON 块抽取
def _extract_json_objects(text: str) -> list[dict[str, Any]]:
    """从文本中抽取 Markdown ```json 围栏块或裸 JSON 对象。"""
    objs: list[dict[str, Any]] = []
    # 1) 优先匹配 fenced code blocks
    for m in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE):
        body = m.group(1).strip()
        if not body:
            continue
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                objs.append(parsed)
        except Exception:  # noqa: BLE001
            continue
    if objs:
        return objs

    # 2) 尝试整段作为 JSON 解析
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                return [parsed]
        except Exception:  # noqa: BLE001
            pass

    # 3) 扫描首个最外层 `{ ... }`
    first = stripped.find("{")
    last = stripped.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(stripped[first : last + 1])
            if isinstance(parsed, dict):
                return [parsed]
        except Exception:  # noqa: BLE001
            pass
    return objs


# ---------------------------------------------------------------- 券商表格/CSV/TSV 解析
def _match_header_field(cell: str) -> str:
    """将单个表头格映射为标准字段名。"""
    c = re.sub(r"[\s()（）\[\]【】\"'`]", "", str(cell or "")).strip()
    if not c:
        return ""
    for field, aliases in _HEADER_ALIASES.items():
        for al in aliases:
            if c == al:
                return field
    for field, aliases in _HEADER_ALIASES.items():
        for al in aliases:
            if len(al) >= 2 and al in c:
                return field
    return ""


def _split_row(line: str, delim: str) -> list[str]:
    if delim == "\t":
        return [c.strip() for c in line.split("\t")]
    if delim == ",":
        try:
            row = next(csv.reader(io.StringIO(line)))
            return [c.strip() for c in row]
        except Exception:  # noqa: BLE001
            return [c.strip() for c in line.split(",")]
    if delim == "|":
        s = line.strip().strip("|")
        return [c.strip() for c in s.split("|")]
    if delim == "  ":
        return [c.strip() for c in re.split(r"\s{2,}", line.strip()) if c.strip()]
    return [c.strip() for c in re.split(r"\s+", line.strip()) if c.strip()]


def _detect_header(line: str) -> tuple[str, dict[str, int]] | None:
    """探测某行是否为券商表头；命中返回 `(delimiter, {field: col_idx})`。"""
    raw = line.strip()
    if not raw:
        return None
    # 尝试分隔符顺序：TSV > CSV > Markdown 竖线 > 多空格 > 单空格
    candidates: list[str] = []
    if "\t" in raw:
        candidates.append("\t")
    if "," in raw:
        candidates.append(",")
    if "|" in raw:
        candidates.append("|")
    if re.search(r"\s{2,}", raw):
        candidates.append("  ")
    if " " in raw:
        candidates.append(" ")

    for delim in candidates:
        cells = _split_row(raw, delim)
        if len(cells) < 2:
            continue
        col_map: dict[str, int] = {}
        for idx, cell in enumerate(cells):
            f = _match_header_field(cell)
            if f and f not in col_map:
                col_map[f] = idx
        # 至少需要命中 code 或 name，加上至少一个业务列（side / qty / price / cost_price / date / amount）
        has_id = ("code" in col_map) or ("name" in col_map)
        has_biz = any(k in col_map for k in ("side", "qty", "price", "cost_price", "date", "amount"))
        if has_id and has_biz:
            return delim, col_map
    return None


def _is_markdown_sep_line(line: str) -> bool:
    s = line.strip().strip("|").strip()
    return bool(s) and bool(re.fullmatch(r"[\s:\-|]+", s))


def _parse_broker_tables(
    text: str,
    catalog: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """扫描文本中的券商交割单/持仓表格（支持多段混合粘贴）。"""
    positions: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []

    lines = text.splitlines()
    i = 0
    n = len(lines)
    while i < n:
        hdr = _detect_header(lines[i])
        if hdr is None:
            i += 1
            continue
        delim, col_map = hdr
        # 判断表类型：含 side 或 date 为交割单，否则为持仓表
        is_trade_table = ("side" in col_map) or ("date" in col_map)
        i += 1
        while i < n:
            line = lines[i].strip()
            if not line:
                i += 1
                break
            if delim == "|" and _is_markdown_sep_line(line):
                i += 1
                continue
            # 若遇到新表头则跳出当前表
            if _detect_header(line) is not None:
                break

            cells = _split_row(line, delim)
            if len(cells) < 2:
                i += 1
                continue

            def _get(field: str) -> str:
                idx = col_map.get(field)
                if idx is None or idx >= len(cells):
                    return ""
                return cells[idx].strip()

            raw_code = _get("code")
            raw_name = _get("name")
            if is_trade_table:
                raw_side = _get("side")
                side = normalize_side(raw_side)
                if not side:
                    # 银证转账 / 利息归本 / 红利税等非成交行跳过
                    i += 1
                    continue
                row_dict = {
                    "code": raw_code,
                    "name": raw_name,
                    "date": _get("date"),
                    "time": _get("time"),
                    "side": side,
                    "price": _get("price") or _get("cost_price"),
                    "qty": _get("qty"),
                    "amount": _get("amount"),
                    "contract_no": _get("trade_id"),
                }
                tr = _normalize_trade_dict(row_dict, catalog)
                if tr is not None:
                    trades.append(tr)
            else:
                row_dict = {
                    "code": raw_code,
                    "name": raw_name,
                    "qty": _get("qty"),
                    "cost_price": _get("cost_price") or _get("price"),
                    "market_price": _get("market_price"),
                }
                pos = _normalize_position_dict(row_dict, catalog)
                if pos is not None:
                    positions.append(pos)
            i += 1

    return positions, trades


def parse_broker_records(
    text: str,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """统一解析外部 AI JSON 块、券商交割单/持仓表格（CSV/TSV/空格/MD 表）与自由文本。

    返回：`{"stocks": [...], "positions": [...], "trades": [...]}`
    """
    src = str(text or "")
    if not src.strip():
        return {"stocks": [], "positions": [], "trades": []}

    cat = load_stock_catalog(data_dir)
    positions: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    stocks_order: list[dict[str, Any]] = []
    seen_stock_c6: set[str] = set()
    seen_trade_ids: set[str] = set()
    pos_by_c6: dict[str, dict[str, Any]] = {}

    def _add_stock(item: dict[str, Any]) -> None:
        c6 = str(item.get("code6") or "")
        if not c6 or c6 in seen_stock_c6 or is_repo_code(c6):
            return
        seen_stock_c6.add(c6)
        stocks_order.append({
            "code": str(item.get("code") or ""),
            "code6": c6,
            "name": str(item.get("name") or ""),
        })

    # 1) 解析外部 AI 输出的 JSON 块
    json_objs = _extract_json_objects(src)
    for obj in json_objs:
        if isinstance(obj.get("stocks"), list):
            for s in obj["stocks"]:
                if isinstance(s, str):
                    stk = resolve_stock_item(s, None, catalog=cat)
                elif isinstance(s, dict):
                    stk = resolve_stock_item(
                        s.get("code") or s.get("ts_code") or s.get("code6"),
                        s.get("name"),
                        catalog=cat,
                    )
                else:
                    stk = None
                if stk:
                    _add_stock(stk)
        if isinstance(obj.get("positions"), list):
            for p in obj["positions"]:
                norm_p = _normalize_position_dict(p, cat)
                if norm_p:
                    pos_by_c6[norm_p["code6"]] = norm_p
                    _add_stock(norm_p)
        if isinstance(obj.get("trades"), list):
            for t in obj["trades"]:
                norm_t = _normalize_trade_dict(t, cat)
                if norm_t and norm_t["trade_id"] not in seen_trade_ids:
                    seen_trade_ids.add(norm_t["trade_id"])
                    trades.append(norm_t)
                    _add_stock(norm_t)

    # 2) 解析券商交割单/持仓表格（CSV/TSV/空格/MD）
    tbl_positions, tbl_trades = _parse_broker_tables(src, cat)
    for p in tbl_positions:
        pos_by_c6[p["code6"]] = p
        _add_stock(p)
    for t in tbl_trades:
        if t["trade_id"] not in seen_trade_ids:
            seen_trade_ids.add(t["trade_id"])
            trades.append(t)
            _add_stock(t)

    positions = list(pos_by_c6.values())

    # 3) 未成表文本兜底提取 stocks（保持原文顺序去重）
    for stk in extract_stocks_from_text(src, data_dir=data_dir):
        _add_stock(stk)

    return {
        "stocks": stocks_order,
        "positions": positions,
        "trades": trades,
    }
