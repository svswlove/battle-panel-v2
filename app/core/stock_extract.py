# -*- coding: utf-8 -*-
"""股票代码/名称文本提取 + 券商交割单/持仓表格/外部 AI JSON 统一解析器（纯标准库）。"""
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

_VALID_PREFIXES = ("00", "30", "60", "68", "51", "56", "58", "15", "83", "43", "92")
_SH_PREFIXES, _SZ_PREFIXES, _BJ_PREFIXES = ("60", "68", "51", "56", "58"), ("00", "30", "15"), ("83", "43", "92")
_REPO_PREFIXES = ("204", "1318")
_CODE_RE = re.compile(
    r"(?<![0-9A-Za-z])(?:(?P<pre>SH|SZ|BJ))?(?P<code6>(?:00|30|60|68|51|56|58|15|83|43|92)\d{4})(?:\.(?P<suf>SH|SZ|BJ))?(?![0-9A-Za-z])",
    re.IGNORECASE,
)
_ANY_6DIGIT_RE = re.compile(r"(?<!\d)(\d{6})(?:\.(SH|SZ|BJ))?(?!\d)", re.IGNORECASE)
_CATALOG_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("成交日期", "发生日期", "交割日期", "委托日期", "交易日期", "日期"),
    "time": ("成交时间", "发生时间", "委托时间", "时间"),
    "code": ("证券代码", "股票代码", "标的代码", "基金代码", "代码"),
    "name": ("证券名称", "股票名称", "标的名称", "证券简称", "股票简称", "名称"),
    "side": ("操作", "买卖标志", "业务名称", "买卖方向", "交易方向", "方向", "买卖", "摘要"),
    "price": ("成交均价", "成交价格", "成交价", "委托价格", "价格", "均价"),
    "cost_price": ("参考成本价", "持仓成本价", "摊薄成本价", "买入均价", "成本价", "保本价", "持仓成本"),
    "market_price": ("最新价", "当前价", "市价", "现价", "参考市价"),
    "qty": ("成交数量", "发生数量", "成交股数", "股票余额", "持仓数量", "证券数量", "当前持仓", "实际数量", "持仓股数", "可用余额", "余额", "数量"),
    "amount": ("成交金额", "发生金额", "清算金额", "成交额", "金额"),
    "trade_id": ("合同编号", "成交编号", "委托编号", "流水号"),
}
_BUY_KEYWORDS = ("证券买入", "融资买入", "担保品买入", "买入", "买", "buy", "b", "申购", "网下申购", "新股申购", "etf申购")
_SELL_KEYWORDS = ("证券卖出", "融券卖出", "担保品卖出", "卖出", "卖", "sell", "s", "赎回", "etf赎回")
_SKIP_SIDE_KEYWORDS = (
    "银证转账", "银行转证券", "证券转银行", "利息归本", "利息", "红利税", "股息红利税", "红利入账", "股息入账",
    "红股入账", "托管转入", "托管转出", "质押回购", "逆回购", "融券回购", "国债回购", "撤单", "废单",
    "配号", "中签", "费用", "印花税", "佣金", "过户费",
)


def _resolve_data_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir).expanduser().resolve()
    env_d = os.environ.get("PANEL_V2_DATA_DIR")
    return Path(env_d).expanduser().resolve() if env_d else paths.DATA_DIR


def is_repo_code(code6: str) -> bool:
    c = str(code6 or "").strip().split(".", 1)[0]
    return bool(c) and (c == "888880" or c.startswith(_REPO_PREFIXES))


def infer_exchange(code6: str) -> str:
    c = str(code6 or "").strip()
    if len(c) != 6 or not c.isdigit():
        return ""
    if c.startswith(_SH_PREFIXES):
        return "SH"
    if c.startswith(_SZ_PREFIXES):
        return "SZ"
    return "BJ" if c.startswith(_BJ_PREFIXES) else ""


def normalize_ts_code(raw: Any) -> tuple[str, str]:
    s = str(raw or "").strip().upper()
    m = _ANY_6DIGIT_RE.search(s) if s else None
    if not m:
        return "", ""
    c6 = m.group(1)
    if is_repo_code(c6) or not c6.startswith(_VALID_PREFIXES):
        return "", ""
    suf = (m.group(2) or "").upper()
    if not suf:
        m_pre = re.search(r"(SH|SZ|BJ)\s*" + re.escape(c6), s)
        suf = m_pre.group(1).upper() if m_pre else ""
    if suf not in ("SH", "SZ", "BJ"):
        suf = infer_exchange(c6)
    return (f"{c6}.{suf}", c6) if suf else ("", "")


def load_stock_catalog(data_dir: Path | None = None) -> dict[str, Any]:
    empty = {"code_to_name": {}, "code_to_ts": {}, "name_to_code": {}, "name_pattern": None}
    p = _resolve_data_dir(data_dir) / "stock_names.json"
    if not p.is_file():
        return empty
    try:
        st = p.stat()
        cache_key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return empty
    if (cached := _CATALOG_CACHE.get(cache_key)) is not None:
        return cached
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        doc = {}

    code_to_name: dict[str, str] = {}
    code_to_ts: dict[str, str] = {}
    name_to_code: dict[str, str] = {}
    if isinstance(doc, dict):
        sources = [doc[k] for k in ("names", "etfs") if isinstance(doc.get(k), dict)] or [doc]
        for src in sources:
            for raw_k, raw_v in src.items():
                if not isinstance(raw_v, str) or not (nm := raw_v.strip()):
                    continue
                ts_code, c6 = normalize_ts_code(raw_k)
                if not c6:
                    continue
                if c6 not in code_to_name:
                    code_to_name[c6], code_to_ts[c6] = nm, ts_code
                if len(nm) >= 2 and nm not in name_to_code:
                    name_to_code[nm] = c6

    name_pattern = re.compile("|".join(re.escape(n) for n in sorted(name_to_code, key=len, reverse=True))) if name_to_code else None
    catalog = {"code_to_name": code_to_name, "code_to_ts": code_to_ts, "name_to_code": name_to_code, "name_pattern": name_pattern}
    if len(_CATALOG_CACHE) > 16:
        _CATALOG_CACHE.clear()
    _CATALOG_CACHE[cache_key] = catalog
    return catalog


def resolve_stock_item(
    code: Any = None, name: Any = None, *, catalog: dict[str, Any] | None = None, require_in_catalog: bool = False
) -> dict[str, str] | None:
    cat = catalog if catalog is not None else load_stock_catalog()
    c2n, c2ts, n2c = cat.get("code_to_name") or {}, cat.get("code_to_ts") or {}, cat.get("name_to_code") or {}
    raw_code, raw_name = str(code or "").strip(), str(name or "").strip()

    def _by_name() -> dict[str, str] | None:
        if raw_name and raw_name in n2c:
            rc6 = n2c[raw_name]
            return {"code": c2ts.get(rc6, f"{rc6}.{infer_exchange(rc6)}"), "code6": rc6, "name": c2n.get(rc6, raw_name)}
        return None

    ts_code, c6 = normalize_ts_code(raw_code)
    if c6:
        if c2n and c6 in c2n:
            return {"code": ts_code if "." in raw_code.upper() else c2ts.get(c6, ts_code), "code6": c6, "name": c2n[c6]}
        if hit := _by_name():
            return hit
        if require_in_catalog and c2n:
            return None
        return {"code": ts_code, "code6": c6, "name": raw_name}
    return _by_name()


def extract_stocks_from_text(text: str, data_dir: Path | None = None) -> list[dict[str, Any]]:
    src = str(text or "")
    if not src.strip():
        return []
    cat = load_stock_catalog(data_dir)
    c2n, c2ts, n2c, name_pat = cat["code_to_name"], cat["code_to_ts"], cat["name_to_code"], cat["name_pattern"]
    hits: list[tuple[int, int, str, str, str]] = []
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
        hits.append((m.start(), 0, ts_code, c6, c2n.get(c6, "")))
    if name_pat is not None:
        for m in name_pat.finditer(src):
            nm = m.group(0)
            c6 = n2c.get(nm)
            if c6 and not is_repo_code(c6):
                hits.append((m.start(), 1, c2ts.get(c6, f"{c6}.{infer_exchange(c6)}"), c6, c2n.get(c6, nm)))
    hits.sort(key=lambda x: (x[0], x[1]))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _, _, ts_code, c6, nm in hits:
        if c6 not in seen:
            seen.add(c6)
            out.append({"code": ts_code, "code6": c6, "name": nm})
    return out


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s in ("-", "--", "—", "N/A", "null", "None"):
        return None
    for ch in (",", "¥", "￥", "元", "股"):
        s = s.replace(ch, "")
    try:
        return float(s.strip())
    except ValueError:
        return None


def _to_int_qty(val: Any) -> int:
    f = _to_float(val)
    return 0 if f is None else abs(int(round(f)))


def normalize_date8(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if m := re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s):
        return f"{int(m.group(1)):04d}{int(m.group(2)):02d}{int(m.group(3)):02d}"
    m8 = re.search(r"(?<!\d)(\d{8})(?!\d)", s)
    return m8.group(1) if m8 else ""


def normalize_time_hm(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    for pat in (r"(\d{1,2}):(\d{2})(?::\d{2})?", r"^(\d{2})(\d{2})(?:\d{2})?$"):
        if m := re.search(pat, s):
            hh, mm = int(m.group(1)), int(m.group(2))
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                return f"{hh:02d}:{mm:02d}"
    return ""


def normalize_side(raw: Any) -> str:
    sl = str(raw or "").strip().lower()
    if not sl or any(skip in sl for skip in _SKIP_SIDE_KEYWORDS):
        return ""
    if sl in ("buy", "b", "买", "买入", "证券买入", "融资买入", "担保品买入") or any(k in sl for k in _BUY_KEYWORDS):
        return "BUY"
    if sl in ("sell", "s", "卖", "卖出", "证券卖出", "融券卖出", "担保品卖出") or any(k in sl for k in _SELL_KEYWORDS):
        return "SELL"
    return ""


def make_trade_id(date: str, time_hm: str, code6: str, side: str, price: float, qty: int, amount: float, contract_no: str = "") -> str:
    cno = str(contract_no or "").strip()
    sig = f"cno|{date}|{code6}|{side}|{cno}|{qty}" if cno else f"tr|{date}|{time_hm}|{code6}|{side}|{price:.4f}|{qty}|{amount:.2f}"
    return "tr_" + hashlib.sha1(sig.encode("utf-8")).hexdigest()[:16]


def _pick(raw: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if raw.get(k) is not None:
            return raw.get(k)
    return None


def _normalize_position_dict(raw: dict[str, Any], catalog: dict[str, Any], *, require_in_catalog: bool = False) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    stk = resolve_stock_item(
        raw.get("code") or raw.get("ts_code") or raw.get("code6") or raw.get("证券代码") or raw.get("股票代码"),
        raw.get("name") or raw.get("证券名称") or raw.get("股票名称"),
        catalog=catalog, require_in_catalog=require_in_catalog,
    )
    if not stk:
        return None
    qty = _to_int_qty(_pick(raw, "qty", "shares", "volume"))
    cost = _to_float(_pick(raw, "cost_price", "avg_cost", "price"))
    if qty <= 0 and (cost is None or cost <= 0):
        return None
    out: dict[str, Any] = {
        "code": stk["code"], "code6": stk["code6"], "name": stk["name"],
        "qty": qty, "cost_price": round(cost, 4) if cost is not None and cost > 0 else None,
    }
    mp = _to_float(_pick(raw, "market_price", "last_price"))
    if mp is not None and mp > 0:
        out["market_price"] = round(mp, 4)
    return out


def _normalize_trade_dict(raw: dict[str, Any], catalog: dict[str, Any], *, require_in_catalog: bool = False) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    stk = resolve_stock_item(
        raw.get("code") or raw.get("ts_code") or raw.get("code6") or raw.get("证券代码") or raw.get("股票代码"),
        raw.get("name") or raw.get("证券名称") or raw.get("股票名称"),
        catalog=catalog, require_in_catalog=require_in_catalog,
    )
    side = normalize_side(raw.get("side") or raw.get("action") or raw.get("direction") or raw.get("操作") or raw.get("买卖标志")) if stk else ""
    if not stk or not side:
        return None
    date8 = normalize_date8(raw.get("date") or raw.get("trade_date") or raw.get("成交日期") or raw.get("发生日期"))
    time_hm = normalize_time_hm(raw.get("time") or raw.get("trade_time") or raw.get("成交时间"))
    price = _to_float(_pick(raw, "price", "成交均价"))
    qty = _to_int_qty(_pick(raw, "qty", "shares", "volume"))
    amount = _to_float(_pick(raw, "amount", "成交金额"))

    if price is None or price <= 0:
        price = (amount / qty) if (amount is not None and amount > 0 and qty > 0) else 0.0
    if qty <= 0 and price > 0 and amount is not None and amount > 0:
        qty = int(round(abs(amount) / price))
    if qty <= 0:
        return None
    amount = abs(price * qty) if (amount is None or amount <= 0) else abs(amount)
    price_r, amount_r = round(price, 4), round(amount, 2)
    cno = str(raw.get("contract_no") or raw.get("合同编号") or raw.get("成交编号") or "").strip()
    tid = str(raw.get("trade_id") or "").strip() or make_trade_id(date8, time_hm, stk["code6"], side, price_r, qty, amount_r, cno)
    return {
        "trade_id": tid, "date": date8, "time": time_hm, "code": stk["code"], "code6": stk["code6"],
        "name": stk["name"], "side": side, "price": price_r, "qty": qty, "amount": amount_r,
    }


def _extract_json_objects(text: str) -> list[dict[str, Any]]:
    objs: list[dict[str, Any]] = []
    for m in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE):
        if body := m.group(1).strip():
            try:
                if isinstance(parsed := json.loads(body), dict):
                    objs.append(parsed)
            except Exception:  # noqa: BLE001
                pass
    if objs:
        return objs
    stripped = text.strip()
    first, last = stripped.find("{"), stripped.rfind("}")
    if first != -1 and last > first:
        try:
            if isinstance(parsed := json.loads(stripped[first : last + 1]), dict):
                return [parsed]
        except Exception:  # noqa: BLE001
            pass
    return []


def _match_header_field(cell: str) -> str:
    c = re.sub(r"[\s()（）\[\]【】\"'`]", "", str(cell or "")).strip()
    if not c:
        return ""
    for exact in (True, False):
        for field, aliases in _HEADER_ALIASES.items():
            if any((c == al) if exact else (len(al) >= 2 and al in c) for al in aliases):
                return field
    return ""


def _split_row(line: str, delim: str) -> list[str]:
    if delim == "\t":
        return [c.strip() for c in line.split("\t")]
    if delim == ",":
        try:
            return [c.strip() for c in next(csv.reader(io.StringIO(line)))]
        except Exception:  # noqa: BLE001
            return [c.strip() for c in line.split(",")]
    if delim == "|":
        return [c.strip() for c in line.strip().strip("|").split("|")]
    pat = r"\s{2,}" if delim == "  " else r"\s+"
    return [c.strip() for c in re.split(pat, line.strip()) if c.strip()]


def _detect_header(line: str) -> tuple[str, dict[str, int]] | None:
    raw = line.strip()
    if not raw:
        return None
    candidates = [d for d, ok in (("\t", "\t" in raw), (",", "," in raw), ("|", "|" in raw), ("  ", bool(re.search(r"\s{2,}", raw))), (" ", " " in raw)) if ok]
    for delim in candidates:
        cells = _split_row(raw, delim)
        if len(cells) < 2:
            continue
        col_map: dict[str, int] = {}
        for idx, cell in enumerate(cells):
            if (f := _match_header_field(cell)) and f not in col_map:
                col_map[f] = idx
        if ("code" in col_map or "name" in col_map) and any(k in col_map for k in ("side", "qty", "price", "cost_price", "date", "amount")):
            return delim, col_map
    return None


def _is_markdown_sep_line(line: str) -> bool:
    s = line.strip().strip("|").strip()
    return bool(s and re.fullmatch(r"[\s:\-|]+", s))


def _parse_broker_tables(text: str, catalog: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    positions, trades, lines = [], [], text.splitlines()
    i, n = 0, len(lines)
    while i < n:
        hdr = _detect_header(lines[i])
        if hdr is None:
            i += 1
            continue
        delim, col_map = hdr
        is_trade = "side" in col_map or "date" in col_map
        i += 1
        while i < n:
            line = lines[i].strip()
            if not line:
                i += 1
                break
            if delim == "|" and _is_markdown_sep_line(line):
                i += 1
                continue
            if _detect_header(line) is not None:
                break
            cells = _split_row(line, delim)
            if len(cells) >= 2:
                g = lambda f: cells[col_map[f]].strip() if f in col_map and col_map[f] < len(cells) else ""
                if is_trade:
                    if side := normalize_side(g("side")):
                        tr = _normalize_trade_dict({
                            "code": g("code"), "name": g("name"), "date": g("date"), "time": g("time"),
                            "side": side, "price": g("price") or g("cost_price"), "qty": g("qty"),
                            "amount": g("amount"), "contract_no": g("trade_id"),
                        }, catalog)
                        if tr is not None:
                            trades.append(tr)
                else:
                    pos = _normalize_position_dict({
                        "code": g("code"), "name": g("name"), "qty": g("qty"),
                        "cost_price": g("cost_price") or g("price"), "market_price": g("market_price"),
                    }, catalog)
                    if pos is not None:
                        positions.append(pos)
            i += 1
    return positions, trades


def parse_broker_records(text: str, data_dir: Path | None = None) -> dict[str, Any]:
    src = str(text or "")
    if not src.strip():
        return {"stocks": [], "positions": [], "trades": []}
    cat = load_stock_catalog(data_dir)
    trades, stocks_order, seen_c6, seen_tid, pos_by_c6 = [], [], set(), set(), {}

    def _add_stock(item: dict[str, Any]) -> None:
        c6 = str(item.get("code6") or "")
        if c6 and c6 not in seen_c6 and not is_repo_code(c6):
            seen_c6.add(c6)
            stocks_order.append({"code": str(item.get("code") or ""), "code6": c6, "name": str(item.get("name") or "")})

    def _add_pos(p: dict[str, Any] | None) -> None:
        if p:
            pos_by_c6[p["code6"]] = p
            _add_stock(p)

    def _add_trade(t: dict[str, Any] | None) -> None:
        if t and t["trade_id"] not in seen_tid:
            seen_tid.add(t["trade_id"])
            trades.append(t)
            _add_stock(t)

    for obj in _extract_json_objects(src):
        for s in obj.get("stocks") if isinstance(obj.get("stocks"), list) else ():
            stk = resolve_stock_item(s, None, catalog=cat) if isinstance(s, str) else (
                resolve_stock_item(s.get("code") or s.get("ts_code") or s.get("code6"), s.get("name"), catalog=cat) if isinstance(s, dict) else None
            )
            if stk:
                _add_stock(stk)
        for p in obj.get("positions") if isinstance(obj.get("positions"), list) else ():
            _add_pos(_normalize_position_dict(p, cat))
        for t in obj.get("trades") if isinstance(obj.get("trades"), list) else ():
            _add_trade(_normalize_trade_dict(t, cat))

    tbl_pos, tbl_tr = _parse_broker_tables(src, cat)
    for p in tbl_pos:
        _add_pos(p)
    for t in tbl_tr:
        _add_trade(t)
    for stk in extract_stocks_from_text(src, data_dir=data_dir):
        _add_stock(stk)
    return {"stocks": stocks_order, "positions": list(pos_by_c6.values()), "trades": trades}
