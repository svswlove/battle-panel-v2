# -*- coding: utf-8 -*-
"""score 插件后端：个股六维打分产物托管（只读）。

## 分工（与 valuation 插件同一模式，core 零改动）

| 事 | 谁做 | 位置 |
|---|---|---|
| 打分（取数 + 六维归一化 + 权重合成 + 排名 + 评级） | 外部脚本 `夏天-activity/工具/stock_score_engine.py` | 工具目录 |
| 产物托管（只读，原样返回 JSON） | **本插件** `/meta` 与 `/rows` | 这里 |
| 展示 | `frontend.js` 可排序榜单 | 本插件 |

**为什么托管放插件而不是 core**：主人要求「插件化、便于拆卸」。拆卸 = 删本目录 + 删
`shell.js` NAV 一行，core 一行不动（`app/core/main.py`、`app/core/paths.py` 里不含 score 字样）。

产物路径在插件内推导（`paths.OUT_DIR / "score"`），不往 core 的 paths.py 加常量——那是 core 的文件。

**不复制产物进插件目录**：复制一份就是双源，脚本一重跑副本就旧了。插件只按字节返回。

**不解析、不重算**：榜单的排序/筛选在前端内存里做；后端只提供原始 rows。

## `/map`（2026-10-29 补）：给别的插件用的扁平映射

sector / selection / watchlist 三个页面要在自己的列表里显示同一份打分。它们**不重算、
不各自实现匹配**，只拉一次 `/map`（`{code6: [score, grade, rank]}`）在本地按代码查表。
口径唯一源仍在这里（产物原样，只做投影，不重算）。

字段顺序用数组而不是对象，是为了控体积：5577 只实测约 138KB；改成对象（带键名）会翻到
200KB 以上。字段名在响应的 `fields` 里显式给出，前端不靠位置猜。

**拆分粒度**：本插件仍是独立插件，`/map` 只是新增一个只读投影端点；三个消费方各自
catch 404 后显示「无打分数据」，删掉本目录它们照常工作。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core import paths

#: 产物目录名（`stock_score_engine.py --out` 的默认值，相对 paths.OUT_DIR）
PRODUCT_DIRNAME = "score"
LATEST_FILE = "latest.json"
MAINLINE_PANEL_V3 = "amv_mainline_v3_latest"
MAINLINE_PANEL_V2 = "amv_mainline_latest"

#: 打分是日频（收盘后一次），一天一跑足够；留 20 小时，允许当日 22 点生成、次日下午再看仍算新鲜
STALE_AFTER_S = 20 * 3600

#: 产物缺失时的提示（唯一更新方式）
REFRESH_HINT = "先跑 夏天-activity\\工具\\stock_score_engine.py（约 15 秒，纯本地前复权+AMV口径）"


def product_dir() -> Path:
    """产物目录。**调用时求值**，不缓存模块级常量——测试可 monkeypatch `paths.OUT_DIR`。"""
    return Path(paths.OUT_DIR) / PRODUCT_DIRNAME


def latest_path() -> Path:
    return product_dir() / LATEST_FILE


def _read_latest() -> Optional[Dict[str, Any]]:
    path = latest_path()
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def build_meta() -> Dict[str, Any]:
    """产物元信息 + 覆盖率摘要。文件不在不抛错——面板显示「还没生成」，不红屏。"""
    path = latest_path()
    if not path.is_file():
        return {
            "ok": True,
            "available": False,
            "file": LATEST_FILE,
            "dir": str(product_dir()),
            "reason": REFRESH_HINT,
        }
    payload = _read_latest()
    if payload is None:
        return {
            "ok": True,
            "available": False,
            "file": LATEST_FILE,
            "dir": str(product_dir()),
            "reason": "产物存在但解析失败，重跑 stock_score_engine.py",
        }

    st = path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    meta = payload.get("meta") or {}
    return {
        "ok": True,
        "available": True,
        "file": LATEST_FILE,
        "dir": str(product_dir()),
        "mtime": int(st.st_mtime),
        "mtime_text": _fmt_ts(st.st_mtime),
        "size": int(st.st_size),
        "age_seconds": int(age),
        "stale": age > STALE_AFTER_S,
        "asof": meta.get("asof"),
        "generated_at": meta.get("generated_at"),
        "n_rows": len(payload.get("rows") or []),
        "coverage": meta.get("coverage"),
        "distribution": meta.get("distribution"),
        "grades": meta.get("grades"),
        "grade_cutoffs": meta.get("grade_cutoffs"),
        "grade_labels": meta.get("grade_labels"),
        "weights": meta.get("weights"),
        "sources": meta.get("sources"),
        "caliber": meta.get("caliber"),
        "v6": meta.get("v6"),
        "dna": meta.get("dna"),
    }


#: `/map` 字段顺序（响应里显式回传，前端不靠位置猜）
MAP_FIELDS = ("score", "grade", "rank")
STRAT_MAP_FIELDS = ("score", "wave_stage", "tags")
SECTOR_MAP_FIELDS = ("score_v5", "rank_v5", "pinch", "tags", "base_score", "grade")
HINTS_MAP_FIELDS = (
    "tier", "wave_stage", "alerts", "highlights", "detail",
    "score", "grade", "sector_score_v5", "sector_rank_v5", "sector_pinch",
)

STRAT_ALIASES: Dict[str, str] = {
    "B1": "B1",
    "B2": "B2",
    "B3": "B3",
    "BRICK": "BRICK",
    "砖形图": "BRICK",
    "砖型图": "BRICK",
    "NEEDLE": "NEEDLE",
    "单针": "NEEDLE",
    "F14_LEFT": "F14_LEFT",
    "左侧底背离": "F14_LEFT",
}

#: 扁平映射的进程内缓存：键 = (路径, mtime_ns, size)。产物一天一换，重复请求不再解析 3.6MB。
_MAP_CACHE: Dict[str, Any] = {"key": None, "payload": None}
_PAYLOAD_CACHE: Dict[str, Any] = {"key": None, "doc": None}
_HINTS_CACHE: Dict[str, Any] = {
    "key": None, "map": None, "cards": None, "clean_caps": None,
    "v7_shadow": None, "mainline_grades": None, "meta": None,
}

V6_BRICK_TYPE_BADGES: Dict[int, str] = {
    1: "砖形N型起跳",
    2: "砖形横盘起跳",
    3: "砖形波段反包",
}


def _fnum(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        fv = float(v)
        return fv if fv == fv and abs(fv) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _read_latest_cached() -> Optional[Dict[str, Any]]:
    path = latest_path()
    if not path.is_file():
        return None
    key = _map_cache_key(path)
    if _PAYLOAD_CACHE["key"] == key and _PAYLOAD_CACHE["doc"] is not None:
        return _PAYLOAD_CACHE["doc"]
    doc = _read_latest()
    if doc is not None:
        _PAYLOAD_CACHE["key"] = key
        _PAYLOAD_CACHE["doc"] = doc
    return doc


def _parse_codes_filter(codes: str) -> Optional[set]:
    if not codes:
        return None
    items = {c.strip().split(".")[0] for c in str(codes).split(",") if c.strip()}
    return items or None


def build_strategy_map(strat: str = "B1", codes: str = "") -> Dict[str, Any]:
    """v5 分策略专属分投影 `{code6: [strat_score, wave_stage, tags]}`（只读不重算）。"""
    raw_k = str(strat or "B1").strip()
    canon = STRAT_ALIASES.get(raw_k) or STRAT_ALIASES.get(raw_k.upper()) or "B1"
    path = latest_path()
    if not path.is_file():
        return {
            "ok": True, "available": False, "strat": canon, "fields": list(STRAT_MAP_FIELDS),
            "n": 0, "map": {}, "reason": REFRESH_HINT,
        }
    doc = _read_latest_cached()
    if doc is None:
        return {
            "ok": True, "available": False, "strat": canon, "fields": list(STRAT_MAP_FIELDS),
            "n": 0, "map": {}, "reason": "产物存在但解析失败，重跑 stock_score_engine.py",
        }
    code_set = _parse_codes_filter(codes)
    out_map: Dict[str, list] = {}
    has_v5 = False
    for row in doc.get("rows") or []:
        c6 = row.get("code6")
        if not c6:
            continue
        c6_s = str(c6)
        if code_set is not None and c6_s not in code_set:
            continue
        ss = row.get("strat_scores")
        if not isinstance(ss, dict) or canon not in ss:
            continue
        has_v5 = True
        sc = ss.get(canon)
        if sc is None:
            continue
        stags = row.get("strat_tags") if isinstance(row.get("strat_tags"), dict) else {}
        tags_list = stags.get(canon) if isinstance(stags.get(canon), list) else []
        out_map[c6_s] = [
            round(float(sc), 1),
            int(row.get("wave_stage") or 0),
            tags_list[:2],
        ]
    st = path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    meta = doc.get("meta") or {}
    v5_meta = meta.get("v5") or {}
    if not has_v5:
        return {
            "ok": True, "available": False, "strat": canon, "fields": list(STRAT_MAP_FIELDS),
            "asof": meta.get("asof"), "n": 0, "map": {}, "reason": "当前产物为旧版（无 v5 分策略字段），请重跑 stock_score_engine.py",
        }
    return {
        "ok": True,
        "available": True,
        "strat": canon,
        "fields": list(STRAT_MAP_FIELDS),
        "asof": meta.get("asof"),
        "generated_at": meta.get("generated_at"),
        "stale": age > STALE_AFTER_S,
        "new5_clean_use_base_only": bool(v5_meta.get("new5_clean_use_base_only", True)),
        "n": len(out_map),
        "map": out_map,
    }


def build_sector_map(sector: str = "", codes: str = "") -> Dict[str, Any]:
    """v5 板块内掐头去尾核心分投影 `{code6: [score_v5, rank_v5, pinch, tags, base_score, grade]}`（只读不重算）。"""
    path = latest_path()
    if not path.is_file():
        return {
            "ok": True, "available": False, "fields": list(SECTOR_MAP_FIELDS),
            "n": 0, "map": {}, "reason": REFRESH_HINT,
        }
    doc = _read_latest_cached()
    if doc is None:
        return {
            "ok": True, "available": False, "fields": list(SECTOR_MAP_FIELDS),
            "n": 0, "map": {}, "reason": "产物存在但解析失败，重跑 stock_score_engine.py",
        }
    sec_f = str(sector or "").strip()
    code_set = _parse_codes_filter(codes)
    out_map: Dict[str, list] = {}
    has_v5 = False
    for row in doc.get("rows") or []:
        c6 = row.get("code6")
        if not c6:
            continue
        c6_s = str(c6)
        if code_set is not None and c6_s not in code_set:
            continue
        if sec_f and str(row.get("sector_code") or "") != sec_f and str(row.get("best_ml_code") or "") != sec_f:
            continue
        sv5 = row.get("score_in_sector_v5")
        if sv5 is None:
            continue
        has_v5 = True
        base_sc = row.get("score")
        stags = row.get("sector_tags") if isinstance(row.get("sector_tags"), list) else []
        out_map[c6_s] = [
            round(float(sv5), 1),
            row.get("rank_in_sector_v5"),
            str(row.get("sector_pinch") or ""),
            stags[:2],
            None if base_sc is None else round(float(base_sc), 1),
            row.get("grade"),
        ]
    st = path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    meta = doc.get("meta") or {}
    if not has_v5 and not sec_f and code_set is None:
        return {
            "ok": True, "available": False, "fields": list(SECTOR_MAP_FIELDS),
            "asof": meta.get("asof"), "n": 0, "map": {}, "reason": "当前产物为旧版（无 v5 板块核心分），请重跑 stock_score_engine.py",
        }
    return {
        "ok": True,
        "available": True,
        "sector": sec_f or None,
        "fields": list(SECTOR_MAP_FIELDS),
        "asof": meta.get("asof"),
        "generated_at": meta.get("generated_at"),
        "stale": age > STALE_AFTER_S,
        "n": len(out_map),
        "map": out_map,
    }


def build_left_div(min_mcap_yi: float = 40.0, limit: int = 50) -> Dict[str, Any]:
    """Step 3 独立左侧底背离灰度池（只读投影，严格独立于右侧主仓位池）。"""
    path = latest_path()
    if not path.is_file():
        return {"ok": True, "available": False, "n": 0, "rows": [], "reason": REFRESH_HINT}
    doc = _read_latest_cached()
    if doc is None:
        return {"ok": True, "available": False, "n": 0, "rows": [], "reason": "产物存在但解析失败"}
    lim = max(1, min(int(limit or 50), 200))
    m_min = float(min_mcap_yi or 0.0)
    picked = []
    for row in doc.get("rows") or []:
        if not row.get("f14_left_signal"):
            continue
        mc = row.get("mcap_yi")
        if m_min > 0.0 and (mc is None or float(mc) < m_min):
            continue
        ss = row.get("strat_scores") if isinstance(row.get("strat_scores"), dict) else {}
        sc_left = ss.get("F14_LEFT")
        if sc_left is None:
            continue
        stags = row.get("strat_tags") if isinstance(row.get("strat_tags"), dict) else {}
        picked.append({
            "code6": str(row.get("code6") or ""),
            "name": str(row.get("name") or ""),
            "sector_code": str(row.get("sector_code") or ""),
            "sector_name": str(row.get("sector_name") or ""),
            "mcap_yi": None if mc is None else round(float(mc), 1),
            "score_left": round(float(sc_left), 1),
            "base_score": None if row.get("score") is None else round(float(row["score"]), 1),
            "grade": row.get("grade"),
            "wave_stage": int(row.get("wave_stage") or 0),
            "tags": (stags.get("F14_LEFT") or [])[:2],
        })
    picked.sort(key=lambda r: (-r["score_left"], -(r["base_score"] or 0.0), r["code6"]))
    st = path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    meta = doc.get("meta") or {}
    return {
        "ok": True,
        "available": True,
        "asof": meta.get("asof"),
        "generated_at": meta.get("generated_at"),
        "stale": age > STALE_AFTER_S,
        "min_mcap_yi": m_min,
        "total": len(picked),
        "n": min(len(picked), lim),
        "rows": picked[:lim],
    }


def _row_to_hint(row: Dict[str, Any]) -> tuple[list, Dict[str, Any]]:
    """将单只股票的 v5 产物字段投影为大白话要点提示（只读不重算）。"""
    risk_flags = list(row.get("risk_flags") or [])
    sec_tags = list(row.get("sector_tags") or [])
    strat_tags_map = row.get("strat_tags") if isinstance(row.get("strat_tags"), dict) else {}
    all_strat_tags = {
        t for arr in strat_tags_map.values() if isinstance(arr, list) for t in arr
    }
    atag = str(row.get("action_tag") or "")
    ptag = str(row.get("pos_tag") or "")
    pinch = str(row.get("sector_pinch") or "")
    wave = int(row.get("wave_stage") or 0)
    grade_reason = str(row.get("grade_reason") or "")
    bias_w = row.get("bias_w")
    turn_10d = row.get("turn_10d")

    alerts: list[list[str]] = []
    alert_seen: set[str] = set()
    alert_details: list[str] = []
    has_bad = False
    has_warn = False

    def _add_alert(kind: str, label: str, det: str) -> None:
        nonlocal has_bad, has_warn
        if label in alert_seen:
            return
        alert_seen.add(label)
        alerts.append([kind, label])
        if det:
            alert_details.append(det)
        if kind == "bad":
            has_bad = True
        else:
            has_warn = True

    # 1) 硬排雷红灯（v6 P02 出货红灯置顶防截断；绝不改动 /map 3 字段与 is_ox）
    if row.get("p02_s1_cool_20d"):
        rem_raw = row.get("p02_s1_cool_rem")
        rem_val: Optional[int] = None
        if rem_raw is not None:
            try:
                rem_val = max(0, int(rem_raw))
            except (TypeError, ValueError):
                rem_val = None
        if rem_val is None:
            ds1 = _fnum(row.get("p02_days_since_s1"))
            if ds1 is not None and ds1 >= 0:
                rem_val = max(0, 15 - int(ds1))
        dt_s1 = str(row.get("p02_s1_trigger_date") or "").strip()
        if dt_s1 and rem_val is not None:
            s1_det = f"加速高位天量大阴出货({dt_s1}触发，冷却期剩{rem_val}日)"
        elif rem_val is not None:
            s1_det = f"加速高位天量大阴出货冷却期(剩{rem_val}日)"
        else:
            s1_det = "加速高位天量大阴出货冷却期"
        _add_alert("bad", "出货冷却期", s1_det)
    if row.get("p02_s2_cool_10d") or row.get("p02_s2_subpeak_yin"):
        _add_alert("bad", "次高点巨阴", "加速后次高点巨量长阴派发(10日冷却)")
    if row.get("p02_s4_double_top_yin"):
        _add_alert("bad", "双头巨量阴", "近40日高位双头双巨量长阴出货")
    dna_tox = _fnum(row.get("dna_r3_tox"))
    if dna_tox is not None and dna_tox >= 0.90:
        dna_sc_tmp = _fnum(row.get("dna_r3_score"))
        dna_ak_tmp = int(row.get("dna_idio_akill_120") or 0)
        dna_det = (
            f"近250日独立恶庄毒性{dna_tox * 100:.0f}%(健康分{dna_sc_tmp:.0f},近120日独立A杀{dna_ak_tmp}次)"
            if dna_sc_tmp is not None
            else f"近250日独立恶庄毒性{dna_tox * 100:.0f}%"
        )
        _add_alert("bad", "独立恶庄", dna_det)
    if row.get("is_st") or "ST股" in risk_flags:
        _add_alert("bad", "ST股", "ST股风控封顶")
    if row.get("f17_yin34_locked_3d") or "突破口3/4阴量假突破" in risk_flags:
        _add_alert("bad", "假突破阴", "突破口3/4阴量假突破(硬封顶64.9)")
    if row.get("is_centipede") or "蜈蚣图" in risk_flags:
        _add_alert("bad", "蜈蚣图", "上影频繁/蜈蚣图(硬封顶64.9)")
    if row.get("is_dead_fish") or "低波死鱼" in risk_flags:
        _add_alert("bad", "低波死鱼", "长期低波动死鱼(资金不活跃)")
    if "高位放量长阴" in risk_flags:
        _add_alert("bad", "高位长阴", "高位放量长阴出货风险")
    if "高位放量滞涨" in risk_flags:
        _add_alert("bad", "放量滞涨", "高位放量滞涨/长上影3日未收复(硬封顶64.9)")
    if "弱板孤立暴涨" in risk_flags:
        _add_alert("bad", "弱板孤拉", "弱板块孤立暴涨诱多风险(硬封顶64.9)")
    if "面值退市红线" in risk_flags:
        _add_alert("bad", "面值退市", "股价低于1.05元面值退市红线(D封顶34.9)")
    if "低价面值风险" in risk_flags:
        _add_alert("bad", "低价风险", "股价低于1.50元低价面值风险(C封顶49.9)")
    if "流动性枯竭" in risk_flags:
        _add_alert("bad", "流动性枯竭", "近5日均额低于1000万流动性枯竭(C封顶49.9)")
    if "跌停锁死" in risk_flags or row.get("is_limit_down"):
        _add_alert("bad", "跌停锁死", "封跌停/一字跌停流动性锁死(D封顶34.9)")
    if "天量换手派发" in risk_flags:
        _add_alert("bad", "天量派发", "单日换手>=20%或10日>=150%派发风险(硬封顶64.9)")
    if "近5日炸板" in risk_flags:
        _add_alert("bad", "近5日炸板", "近5日出现涨停炸板大面风险(硬封顶64.9)")
    if "连板妖股防A杀" in risk_flags:
        _add_alert("bad", "连板防A杀", "高位连板妖股防A杀(硬封顶64.9)")
    if "短期A杀中" in risk_flags:
        _add_alert("bad", "短期A杀中", "20日回撤>=20%且5日大跌>=10%(硬封顶64.9)")
    if "次新样本不足" in risk_flags:
        _add_alert("bad", "次新不足", "上市不足119根K线黄线样本不足(硬封顶64.9)")
    if "60日翻倍高位" in risk_flags:
        _add_alert("bad", "60日翻倍", "近60日低点已翻倍，高位慎追")
    if atag == "O" or ptag == "O":
        _add_alert("bad", "过热封顶", "乖离过热/高位红线(硬封顶64.9)")
    if atag == "X" and not ({"出货冷却期", "次高点巨阴", "双头巨量阴", "假突破阴", "蜈蚣图", "高位长阴", "放量滞涨", "弱板孤拉", "跌停锁死", "面值退市"} & alert_seen):
        _add_alert("bad", "出货风控", "高位出货/弱板孤拉风控(硬封顶64.9)")
    # 主行业走坏(C级)与硬排雷红灯统一为 bad，避免红灯下照常亮绿标签
    broken_c_names = row.get("broken_c_names") if isinstance(row.get("broken_c_names"), list) else []
    if row.get("broken_primary") or ("所属行业走坏" in grade_reason):
        _add_alert("bad", "行业走坏", "所属主行业走坏(C级)，逆风降级封顶")
    elif "所属板块走坏" in grade_reason:
        _add_alert("bad", "板块走坏", "所属板块走坏(C级)，逆风降级封顶")

    # 2) 橙色警示
    if row.get("p02_s5_top_green_fat"):
        _add_alert("warn", "顶部绿肥红瘦", "高位顶部阴量大于阳量(绿肥红瘦警惕)")
    if "V1巨阴未复" in risk_flags:
        _add_alert("warn", "巨阴未复", "近60日存在未收复放量巨阴(提示，不封顶)")
    if dna_tox is not None and 0.80 <= dna_tox < 0.90:
        dna_sc_tmp = _fnum(row.get("dna_r3_score"))
        dna_det = (
            f"近250日独立恶庄毒性{dna_tox * 100:.0f}%(健康分{dna_sc_tmp:.0f},偏高警惕)"
            if dna_sc_tmp is not None
            else f"近250日独立恶庄毒性{dna_tox * 100:.0f}%(警惕)"
        )
        _add_alert("warn", "恶庄警惕", dna_det)
    if row.get("p03_has_down_keyk_20d"):
        _add_alert("warn", "向下关键K", "近20日存在未收复放量向下关键K压制")
    if pinch == "head" or "妖股/冲刺防A杀" in sec_tags or "中小盘冲刺防A杀" in all_strat_tags:
        _add_alert("warn", "冲刺防A杀", "第3波冲刺/中小盘高位防A杀")
    if "连板妖股防A杀" in all_strat_tags and "冲刺防A杀" not in alert_seen:
        _add_alert("warn", "连板防A杀", "短期连板妖股，谨防A杀")
    if "右肩顶背离警惕" in all_strat_tags:
        _add_alert("warn", "顶背离警惕", "右肩放量顶背离，防见顶回落")
    if "换手发散>=38%" in risk_flags:
        t_det = (
            f"10日换手{float(turn_10d):.0f}%偏躁(禁入S级)"
            if turn_10d is not None
            else "换手偏躁(禁入S级)"
        )
        _add_alert("warn", "换手偏躁", t_det)
    if atag == "B" or ptag == "B":
        _add_alert("warn", "突破慎追", "突破次日追高胜率偏低，等回踩")
    if bias_w is not None and float(bias_w) >= 12.0 and "过热封顶" not in alert_seen:
        _add_alert("warn", "偏离白线", f"距白线偏离+{float(bias_w):.1f}%，注意追高回撤")
    adv_flags = row.get("advisory_flags") if isinstance(row.get("advisory_flags"), list) else []
    if row.get("broken_concept_soft") or ("关联概念走坏" in grade_reason):
        c_lbl = "、".join(str(x) for x in broken_c_names[:2]) if broken_c_names else "部分概念"
        _add_alert("warn", "概念逆风", f"关联概念走坏(C级: {c_lbl})，柔和扣分")
    for _af, _at, _ad in (
        ("低价警惕", "低价警惕", "股价低于2.0元，注意低价波动风险"),
        ("低流动性提示", "低流动性", "近5日均额1000-3000万，注意冲击成本"),
        ("一字不可买", "一字涨停", "一字涨停板买不进(禁入S/A)"),
        ("涨停慎追", "涨停慎追", "封涨停次日追高回撤大，慎追"),
        ("换手过热", "换手过热", "单日换手15%-20%偏热，注意筹码松动"),
    ):
        if _af in adv_flags:
            _add_alert("warn", _at, _ad)
    if row.get("p02_s3_step_down"):
        _add_alert("warn", "阶梯放量跌", "加速新高后阶梯放量下跌(谨慎接刀，不盲目割肉)")
    if row.get("left_side_high_score") or ("左侧超跌分高" in grade_reason):
        _add_alert("warn", "左侧超跌", "趋势未入多头但超跌分高，限B级观察")
    if pinch == "tail" and not has_bad and "板块走坏" not in alert_seen and "行业走坏" not in alert_seen:
        _add_alert("warn", "板块后排", "板块内靠后跟风/弱势股")

    # 3) 正向亮点（2026-12-15 深度回测门控：无硬排雷红灯 & 非 pinch=red；右侧亮点须在黄线之上/趋势非全空；取消防线舒服<2逆向补位）
    highlights: list[str] = []
    hl_seen: set[str] = set()

    def _add_hl(label: str) -> None:
        if label not in hl_seen:
            hl_seen.add(label)
            highlights.append(label)

    sec_rank = row.get("rank_in_sector_v5")
    sv5_val = row.get("score_in_sector_v5")
    above_lt_row = row.get("above_lt")
    ywl_row = _fnum(row.get("dim_ywl_trend"))
    # 向后兼容旧测试行（若旧行未提供 above_lt/dim_ywl_trend 则默认放行，新行严格门控）
    right_bull_ok = (
        (above_lt_row is None or bool(above_lt_row))
        and (ywl_row is None or ywl_row > 0.0)
    )
    if not has_bad and pinch != "red":
        if bool(row.get("support_flip_hold")) and right_bull_ok:
            _add_hl("顶底互换")
        if pinch == "core" and "流畅拉升中军" in sec_tags:
            _add_hl("流畅中军")
        elif pinch == "core":
            _add_hl("板块核心")
        if "板块挨打抗跌" in sec_tags and right_bull_ok:
            _add_hl("板块抗跌")
        if ("上方阻力薄" in sec_tags or "上方阻力薄" in all_strat_tags) and right_bull_ok:
            _add_hl("阻力较薄")
        if bool(row.get("f14_left_signal")) and wave == 0:
            _add_hl("左侧底背离")
        # v6 6 项人眼完美图形徽章（仅在无硬排雷红灯且多头门控通过时展示）
        if right_bull_ok:
            p05_v = _fnum(row.get("p05_b1_peak_shrink_doji"))
            if p05_v is not None and p05_v >= 70.0:
                _add_hl("B1极致地量")
            p13_t = int(row.get("p13_brick_pattern_type") or 0)
            if p13_t in V6_BRICK_TYPE_BADGES:
                _add_hl(V6_BRICK_TYPE_BADGES[p13_t])
            p14_v = _fnum(row.get("p14_brick_health"))
            if p14_v is not None and p14_v >= 80.0:
                _add_hl("健康砖形图")
            p15_v = _fnum(row.get("p15_needle_slope_wash"))
            if p15_v is not None and p15_v >= 65.0:
                _add_hl("主升单针洗")
            if bool(row.get("p03_pit_rim_hold")):
                _add_hl("守住关键K")
            p04_v = _fnum(row.get("p04_smoothness"))
            if p04_v is not None and p04_v >= 65.0:
                _add_hl("走势流畅")
            if "红肥绿瘦呼吸顺" in all_strat_tags or "红肥绿瘦" in all_strat_tags:
                _add_hl("红肥绿瘦")
            if "守住点火大阳" in all_strat_tags:
                _add_hl("守住点火阳")
            if "下影暗接强" in all_strat_tags:
                _add_hl("下影承接强")
            f04_ok = bool(row.get("f04_break_qual_v61")) if ("f04_break_qual_v61" in row) else ("蓄势过前高" in all_strat_tags)
            if f04_ok:
                _add_hl("蓄势过前高")
            f07_ok = bool(row.get("f07_stop_sweet_v61")) if ("f07_stop_sweet_v61" in row) else ("止损防线舒服" in all_strat_tags)
            if f07_ok:
                _add_hl("防线舒服")
            if atag == "P" or ptag == "P":
                _add_hl("缩量回踩")
            if atag == "S" or ptag == "S":
                _add_hl("贴白线支撑")
        if (
            isinstance(sec_rank, int)
            and 1 <= sec_rank <= 5
            and sv5_val is not None
            and float(sv5_val) >= 65.0
            and not ({"流畅中军", "板块核心"} & hl_seen)
        ):
            _add_hl("板块前排")

    # 4) 排序档位（越高越清爽/优质）
    if has_bad:
        tier = 0
    elif has_warn:
        tier = 1
    elif pinch == "core" or wave == 2 or row.get("grade") == "S":
        tier = 4
    elif highlights or wave == 1:
        tier = 3
    else:
        tier = 2

    # 5) 大白话摘要（供悬停提示）
    wave_desc = {1: "第1波建仓", 2: "第2波拉升鱼身", 3: "第3波冲刺鱼尾"}.get(wave, "")
    det_parts: list[str] = []
    if alert_details:
        det_parts.extend(alert_details[:2])
        if highlights and len(det_parts) < 3:
            det_parts.append("亮点：" + "、".join(highlights[:2]))
    else:
        if wave_desc:
            det_parts.append(wave_desc)
        if highlights:
            det_parts.append("亮点：" + "、".join(highlights[:3]))
        if grade_reason and len(det_parts) < 3:
            det_parts.append(grade_reason)
    detail = "；".join(det_parts[:3])

    sc_val = row.get("score")
    entry = [
        tier,
        wave,
        alerts[:3],
        highlights[:3],
        detail,
        None if sc_val is None else round(float(sc_val), 1),
        row.get("grade"),
        None if sv5_val is None else round(float(sv5_val), 1),
        sec_rank,
        pinch,
    ]
    ss = row.get("strat_scores") if isinstance(row.get("strat_scores"), dict) else {}
    card = {
        "name": str(row.get("name") or ""),
        "sector_code": str(row.get("sector_code") or ""),
        "sector_name": str(row.get("sector_name") or ""),
        "mcap_yi": None if row.get("mcap_yi") is None else round(float(row["mcap_yi"]), 1),
        "rank": int(row["rank"]) if row.get("rank") is not None else None,
        "mainline_grade": str(row.get("mainline_grade") or ""),
        "grade_reason": grade_reason,
        "strat_scores": {k: round(float(v), 1) for k, v in ss.items() if v is not None},
        "broken_c_names": broken_c_names[:4],
        "left_side_high_score": bool(row.get("left_side_high_score")),
        "support_flip_hold": bool(row.get("support_flip_hold")),
        "flipped_support": _fnum(row.get("flipped_support")),
        "cyq_winner": _fnum(row.get("cyq_winner")),
        "cyq_poc": _fnum(row.get("cyq_poc")),
        "sr250_d_overhead": _fnum(row.get("sr250_d_overhead")),
        "sr250_overhead_src": str(row.get("sr250_overhead_src") or ""),
    }
    v6_card: Dict[str, Any] = {}
    for k_src, k_dst, nd in (
        ("score_clean_v6", "score_clean_v6", 1),
        ("p04_smoothness", "p04_smoothness", 1),
        ("p05_b1_peak_shrink_doji", "p05_b1_peak_shrink_doji", 1),
        ("p14_brick_health", "p14_brick_health", 1),
    ):
        fv = _fnum(row.get(k_src))
        if fv is not None:
            v6_card[k_dst] = round(fv, nd)
    if row.get("grade_clean_v6"):
        v6_card["grade_clean_v6"] = row.get("grade_clean_v6")
    if row.get("p02_s1_cool_20d"):
        v6_card["p02_s1_cool_rem"] = int(row.get("p02_s1_cool_rem") or 0)
        if row.get("p02_s1_trigger_date"):
            v6_card["p02_s1_trigger_date"] = str(row["p02_s1_trigger_date"])
    if v6_card:
        card["v6"] = v6_card
    v7_sc = _fnum(row.get("score_ortho_v7"))
    if v7_sc is not None:
        v7_obj: Dict[str, Any] = {
            "score": round(v7_sc, 1),
            "grade": str(row.get("grade_ortho_v7") or ""),
        }
        for k_src, k_dst in (
            ("dim_ywl_bull_gated", "d_bull"),
            ("dim_amv_cs_ols20_mcap", "d_amv"),
            ("dim_calm_v7_mcap", "d_calm"),
        ):
            fv = _fnum(row.get(k_src))
            if fv is not None:
                v7_obj[k_dst] = round(fv, 1)
        card["ortho_v7"] = v7_obj
    if dna_tox is not None:
        dna_r1 = _fnum(row.get("dna_r1_pct"))
        dna_r2 = _fnum(row.get("dna_r2_pct"))
        dna_sc = _fnum(row.get("dna_r3_score"))
        sv_pct = _fnum(row.get("sec_vol_pct"))
        card["dna"] = {
            "r3_tox": round(dna_tox, 4),
            "r3_score": round(dna_sc, 1) if dna_sc is not None else round((1.0 - dna_tox) * 100.0, 1),
            "r1_pct": round(dna_r1, 4) if dna_r1 is not None else None,
            "r2_pct": round(dna_r2, 4) if dna_r2 is not None else None,
            "badge": str(row.get("dna_badge") or ""),
            "sec_vol_pct": round(sv_pct, 4) if sv_pct is not None else None,
            "sec_vol_badge": str(row.get("sec_vol_badge") or ""),
            "idio_akill_120": int(row.get("dna_idio_akill_120") or 0),
            "victim_akill_120": int(row.get("dna_victim_akill_120") or 0),
            "idio_fbrk_250": int(row.get("dna_idio_fbrk_250") or 0),
            "drift_alarm": bool(row.get("dna_drift_alarm")),
            "ver": str(row.get("dna_ver") or "r3_v1"),
        }
    return entry, card


def _load_mainline_doc(ctx: Any) -> tuple[Dict[str, Any], str]:
    """只读加载与 sector 主线雷达同源的主线快照（v3 优先，v2 回退）；缺失时安全返回空。"""
    fn = getattr(ctx, "panel_json", None)
    if not callable(fn):
        return {}, ""
    for key, ver in ((MAINLINE_PANEL_V3, "v3"), (MAINLINE_PANEL_V2, "v2")):
        try:
            doc = fn(key)
        except Exception:  # noqa: BLE001 - 产物缺失/未声明时静默回退
            continue
        if isinstance(doc, dict) and (
            isinstance(doc.get("stock_summary"), dict) or isinstance(doc.get("by_code"), dict)
        ):
            return doc, ver
    return {}, ""


def _enrich_card_mainline(
    card: Dict[str, Any], code6: str, ml_doc: Dict[str, Any], ml_ver: str
) -> Dict[str, Any]:
    """用主线快照只读富化单票展示 card（不修改缓存对象，也不改动打分数值）。"""
    out = dict(card)
    ss_raw = (ml_doc.get("stock_summary") or {}).get(code6)
    ss = ss_raw if isinstance(ss_raw, dict) else None
    by_code = ml_doc.get("by_code") if isinstance(ml_doc.get("by_code"), dict) else {}

    p_code = str((ss.get("primary_sector_code") if ss else "") or out.get("sector_code") or "").strip()
    p_info_raw = by_code.get(p_code) if p_code else None
    p_info = p_info_raw if isinstance(p_info_raw, dict) else {}
    if ss is None and not p_info:
        return out

    p_name = str((ss.get("primary_sector_name") if ss else "") or p_info.get("name") or out.get("sector_name") or "").strip()
    p_grade = str((ss.get("primary_grade") if ss else "") or p_info.get("grade") or "").strip().upper()
    p_label = str((ss.get("primary_label") if ss else "") or p_info.get("label") or "").strip()

    b_code = str((ss.get("best_ml_code") if ss else "") or p_code or "").strip()
    b_info_raw = by_code.get(b_code) if b_code else None
    b_info = b_info_raw if isinstance(b_info_raw, dict) else {}
    b_name = str((ss.get("best_ml_name") if ss else "") or b_info.get("name") or p_name or "").strip()
    b_level = str((ss.get("best_ml_level") if ss else "") or b_info.get("level") or "").strip().upper()
    b_grade = str((ss.get("best_ml_grade") if ss else "") or b_info.get("grade") or p_grade or "").strip().upper()
    b_label = str((ss.get("best_ml_label") if ss else "") or b_info.get("label") or "").strip()

    if p_code and not out.get("sector_code"):
        out["sector_code"] = p_code
    if p_name and not out.get("sector_name"):
        out["sector_name"] = p_name
    out["mainline_grade"] = p_grade
    out["sector_mainline_grade"] = p_grade
    out["sector_mainline_label"] = p_label
    out["best_mainline_code"] = b_code
    out["best_mainline_name"] = b_name
    out["best_mainline_level"] = b_level
    out["best_mainline_grade"] = b_grade
    out["best_mainline_label"] = b_label
    out["mainline_ver"] = ml_ver
    return out


def build_hints_map(codes: str = "", ctx: Any = None) -> Dict[str, Any]:
    """v5 大白话要点提示只读投影（全量供选股页；带 codes= 时附单票 cards 供 K 线弹窗）。"""
    path = latest_path()
    if not path.is_file():
        return {
            "ok": True, "available": False, "fields": list(HINTS_MAP_FIELDS),
            "n": 0, "map": {}, "reason": REFRESH_HINT,
        }
    key = _map_cache_key(path)
    if _HINTS_CACHE["key"] == key and _HINTS_CACHE["map"] is not None:
        full_map = _HINTS_CACHE["map"]
        full_cards = _HINTS_CACHE["cards"]
        full_clean_caps = _HINTS_CACHE["clean_caps"] or {}
        full_v7_shadow = _HINTS_CACHE["v7_shadow"] or {}
        full_ml_grades = _HINTS_CACHE["mainline_grades"] or {}
        meta_info = _HINTS_CACHE["meta"]
    else:
        doc = _read_latest_cached()
        if doc is None:
            return {
                "ok": True, "available": False, "fields": list(HINTS_MAP_FIELDS),
                "n": 0, "map": {}, "reason": "产物存在但解析失败，重跑 stock_score_engine.py",
            }
        full_map = {}
        full_cards = {}
        full_clean_caps = {}
        full_v7_shadow = {}
        full_ml_grades = {}
        for row in doc.get("rows") or []:
            c6 = row.get("code6")
            if not c6:
                continue
            c6_s = str(c6)
            entry, card = _row_to_hint(row)
            full_map[c6_s] = entry
            full_cards[c6_s] = card
            sc_base = _fnum(row.get("score"))
            sc_cln = _fnum(row.get("score_clean_v6"))
            if sc_base is not None and sc_cln is not None and round(sc_cln, 1) < round(sc_base, 1):
                full_clean_caps[c6_s] = [
                    round(sc_cln, 1),
                    row.get("grade_clean_v6") or row.get("grade"),
                ]
            v7_sc = _fnum(row.get("score_ortho_v7"))
            if v7_sc is not None:
                full_v7_shadow[c6_s] = [
                    round(v7_sc, 1),
                    str(row.get("grade_ortho_v7") or ""),
                ]
            mg = str(row.get("mainline_grade") or "").strip().upper()
            if mg in {"S", "A", "B", "C"}:
                full_ml_grades[c6_s] = mg
        meta = doc.get("meta") or {}
        meta_info = {
            "asof": meta.get("asof"),
            "generated_at": meta.get("generated_at"),
        }
        _HINTS_CACHE["key"] = key
        _HINTS_CACHE["map"] = full_map
        _HINTS_CACHE["cards"] = full_cards
        _HINTS_CACHE["clean_caps"] = full_clean_caps
        _HINTS_CACHE["v7_shadow"] = full_v7_shadow
        _HINTS_CACHE["mainline_grades"] = full_ml_grades
        _HINTS_CACHE["meta"] = meta_info

    st = path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    code_set = _parse_codes_filter(codes)
    if code_set is not None:
        sub_map = {c: full_map[c] for c in code_set if c in full_map}
        ml_doc, ml_ver = _load_mainline_doc(ctx)
        if ml_doc:
            sub_cards = {c: _enrich_card_mainline(full_cards[c], c, ml_doc, ml_ver) for c in sub_map}
            # 统一 mainline_grades：优先保持与 latest.json（v3 同源）及全量 /hints_map 一致，缺失时回退 v3 cards
            sub_ml_grades = {}
            for c in sub_map:
                mg_u = str(full_ml_grades.get(c) or sub_cards[c].get("best_mainline_grade") or sub_cards[c].get("mainline_grade") or "").strip().upper()
                if mg_u in {"S", "A", "B", "C"}:
                    sub_ml_grades[c] = mg_u
        else:
            sub_cards = {c: full_cards[c] for c in sub_map}
            sub_ml_grades = {c: full_ml_grades[c] for c in sub_map if c in full_ml_grades}
        sub_clean_caps = {c: full_clean_caps[c] for c in sub_map if c in full_clean_caps}
        sub_v7_shadow = {c: full_v7_shadow[c] for c in sub_map if c in full_v7_shadow}
        return {
            "ok": True,
            "available": True,
            "fields": list(HINTS_MAP_FIELDS),
            "asof": meta_info.get("asof"),
            "generated_at": meta_info.get("generated_at"),
            "stale": age > STALE_AFTER_S,
            "n": len(sub_map),
            "map": sub_map,
            "cards": sub_cards,
            "clean_caps": sub_clean_caps,
            "v7_shadow": sub_v7_shadow,
            "mainline_grades": sub_ml_grades,
        }
    return {
        "ok": True,
        "available": True,
        "fields": list(HINTS_MAP_FIELDS),
        "asof": meta_info.get("asof"),
        "generated_at": meta_info.get("generated_at"),
        "stale": age > STALE_AFTER_S,
        "n": len(full_map),
        "map": full_map,
        "clean_caps": full_clean_caps,
        "v7_shadow": full_v7_shadow,
        "mainline_grades": full_ml_grades,
    }


def _map_cache_key(path: Path) -> tuple:
    st = path.stat()
    return (str(path), int(st.st_mtime_ns), int(st.st_size))


def build_map() -> Dict[str, Any]:
    """打分扁映射 `{code6: [score, grade, rank]}`（只投影，不重算）。

    产物不存在 / 解析失败 → `available=False` + `reason`（200，不抛、不 503）：
    消费方是别的插件的列表页，缺数据只该让那一列显示「—」，不该让整页报错。
    """
    path = latest_path()
    if not path.is_file():
        return {"ok": True, "available": False, "fields": list(MAP_FIELDS),
                "map": {}, "n": 0, "reason": REFRESH_HINT}

    key = _map_cache_key(path)
    if _MAP_CACHE["key"] == key and _MAP_CACHE["payload"] is not None:
        return _MAP_CACHE["payload"]

    payload = _read_latest()
    if payload is None:
        return {"ok": True, "available": False, "fields": list(MAP_FIELDS),
                "map": {}, "n": 0, "reason": "产物存在但解析失败，重跑 stock_score_engine.py"}

    flat: Dict[str, list] = {}
    tags: Dict[str, str] = {}
    for row in payload.get("rows") or []:
        code = row.get("code6")
        if not code:
            continue
        code_s = str(code)
        score = row.get("score")
        flat[code_s] = [
            None if score is None else round(float(score), 1),
            row.get("grade"),
            row.get("rank"),
        ]
        atag = row.get("action_tag")
        if isinstance(atag, str) and atag:
            tags[code_s] = atag

    st = path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    meta = payload.get("meta") or {}
    out = {
        "ok": True,
        "available": True,
        "fields": list(MAP_FIELDS),
        "asof": meta.get("asof"),
        "generated_at": meta.get("generated_at"),
        "caliber": meta.get("caliber"),
        "mtime": int(st.st_mtime),
        "stale": age > STALE_AFTER_S,
        "n": len(flat),
        "map": flat,
        "tags": tags,
    }
    _MAP_CACHE["key"] = key
    _MAP_CACHE["payload"] = out
    return out


def register(ctx) -> APIRouter:
    router = APIRouter()

    @router.get("/meta")
    def meta() -> Dict[str, Any]:
        """产物新鲜度 + 覆盖率摘要（纯 stat + 一次 JSON 解析，无外部依赖）。"""
        return build_meta()

    @router.get("/rows")
    def rows():
        """榜单原始行（code6/name/总分/六维/子项百分位/排名/板块/参与维度数）。

        产物不存在 → 503 + 重跑提示，不 500。
        """
        payload = _read_latest()
        if payload is None:
            return JSONResponse(
                {"error": "score product missing", "path": str(latest_path()), "hint": REFRESH_HINT},
                status_code=503,
            )
        return payload

    @router.get("/map")
    def map_():
        """扁平映射 `{code6: [score, grade, rank]}`（+ `asof` / `stale`），只投影不重算。

        供 sector / selection / watchlist 三个列表页一次拉齐、本地按代码查表。
        体积目标 < 200KB（5577 只实测约 138KB）；缺产物 → 200 + `available=false`。
        """
        return build_map()

    @router.get("/strategy_map")
    def strategy_map(strat: str = "B1", codes: str = ""):
        """v5 分策略专属分只读投影（B1/B2/BRICK/B3/NEEDLE/F14_LEFT，支持中文别名）。"""
        return build_strategy_map(strat=strat, codes=codes)

    @router.get("/sector_map")
    def sector_map(sector: str = "", codes: str = ""):
        """v5 板块内掐头去尾核心分只读投影（可选按板块或代码过滤）。"""
        return build_sector_map(sector=sector, codes=codes)

    @router.get("/left_div")
    def left_div(min_mcap_yi: float = 40.0, limit: int = 50):
        """v5 Step 3 独立左侧底背离灰度池（只读投影，不混入右侧主仓位池）。"""
        return build_left_div(min_mcap_yi=min_mcap_yi, limit=limit)

    @router.get("/hints_map")
    def hints_map(codes: str = ""):
        """v5 大白话要点提示只读投影（供选股页要点提示列与K线弹窗体检条消费）。"""
        return build_hints_map(codes=codes, ctx=ctx)

    return router
