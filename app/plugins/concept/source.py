# -*- coding: utf-8 -*-
"""concept/source.py · 概念催化追踪按需数据源（纯函数，零 sqlite / 零 common 依赖）

职责
    把 `夏天-activity/概念追踪/` 的 Markdown 知识库解析成作战面板「概念 Tab」
    可直接渲染的结构化数据：
      · 总表 `概念与催化总表.md` → 活跃概念 / 观察池(AMV口径) / 产业链链位映射 / 已归档
      · 单概念 `{slug}/概况.md`  → 原文（由调用方转 HTML，见同目录 render.py）

迁移说明（2026-10-23，任务书 docs/task_concept_4_2.md §3.2）
    本文件从旧仓同口径实现（2026-11-07 已退役删除）**逐段移植**，
    解析逻辑一字不改，只把三处**取数依赖改成注入**——因为插件契约禁止
    `sqlite3.connect` 与 `from common import ...`：

      1. 概念目录：不再写死 `common.paths.SUMMER_DIR/概念追踪`，
         改为 `concept_dir` 参数；生产必须传 `ctx.text_dir("concept_tracking")`。
         `CONCEPT_DIR` 只是**缺省常量**（测试可 monkeypatch），不是生产取数通道。
      2. THS 板块名表：不再自己连 `ths_board.db`（旧 `_ths_sector_names()` 已删），
         改为 `sector_names` 参数（`{板块名: 代码}`），由插件用 `ctx.db_read("ths_board.db")`
         查 `concept`/`board` 两表构建后传入。
      3. 名→码：不再 `from common import names`，改为 `name_to_code` callable，
         由插件从 `ctx.json_read("stock_names")` 反查表构建；缺省按「解析不到」处理
         （code 置空，**不猜**）。

设计初心
    · 「MD 是唯一事实源」——概念追踪只维护 Markdown（总表 + 概况/阶段），
      面板按需解析渲染，不新增第二份结构化副本（违 AGENTS.md §2 口径唯一源）。
    · **按表头取值**：总表列结构会演进（2026-10-01 观察池换 AMV 口径 + 新增链位映射），
      解析以表头关键字定位字段，不写死列序号，换列不炸。
    · 解析失败/文件缺失 → 返回 ok:False + error，端点层据此 404/降级，**不抛穿**。
    · 只读：本模块绝不写任何文件；文本目录只读。

数据源与口径
    · 概念目录：`<WS>/夏天-activity/概念追踪/`（由调用方传入，见上）
    · 总表：概念与催化总表.md（二级标题：活跃概念 / 观察池 / 产业链链位映射 / 已归档）
    · 概况：{概念目录}/{{slug}}/概况.md（slug 即目录名，禁路径穿越）

上下游
    上游：`app/plugins/concept/backend.py` 的 `/api/concept.json` 路由（薄壳）。
    下游：`app/plugins/concept/render.py`（md → HTML）；旧前端概念 Tab
          （消费 index / html / sector_map 字段，字段名与旧端**逐字一致**）。
    单测：`app/plugins/concept/tests/test_concept_source.py`。

观察池结构化字段（2026-10-02，主人「观察池做得潦草不直观」）
    背景：观察池原先只有 ``sectors``（「第三代半导体 885908.TI / 半导体材料 884091.TI」）与
    ``amv``（「空（−0.00103 / +0.00058）」）两串**混排文本**，前端只能整行照抄 → 密密麻麻一堆字。
    口径：解析责任留在服务端（守 §3「HTML 纯展示零逻辑」），新增两个**结构化**字段供卡片渲染——
      · ``sectors_list``: [{"name", "code"}]（板块名与 THS 代码拆开）
      · ``deltas``: [float]（权重变化，可多个；含 U+2212 负号归一）
    旧字段 ``sectors``/``codes``/``amv``/``kind`` **一律保留**（契约只加不改名）。

核心标的 名→码（2026-10-02）
    背景：活跃概念卡的「核心标的」原只有名（``targets``），前端无法点开 K 线；主人定「从源头解决」
    ——但源头=**解析层**（本模块），不是让夏天在 MD 里手写代码。
    口径：新增 ``targets_detail: [{"name", "code"}]``（旧 ``targets`` 名字数组保留），
    code 由注入的 ``name_to_code`` 反查；
    **解析不到/同名多码 → code 置空（不猜）**，并由 ``unresolved_targets`` 汇总上报。

链位单元 名→码与括号分组（2026-11-14）
    背景：主人报「带括号的链位单元被 `/` 直接切碎 → 灰 chip 点不动」。
    口径：链位三格原文（形如 `类别A/类别B（标的1/标的2）`）新增 ``up_detail``/``mid_detail``/
    ``down_detail``：有序 items ``[{name, code, kind, in_group}]``，``kind ∈ {label, stock}``
    且**只由 ``name_to_code`` 解析结果判定**（不认关键词表、不猜「未上市」「待补」）；
    括号内的 token 带 ``in_group=True``。旧 ``up``/``mid``/``down`` 原文一律保留不改义。
"""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Tuple, Union

# ---------------------------------------------------------------- 常量

# 缺省概念目录：模块常量，**只作缺省**（生产必须传 ctx.text_dir("concept_tracking")）。
#
# 为什么不 import `app.core.paths`：插件契约禁止 `from core import ...`（静态扫描会拦），
# 所以这里按「本文件位置 → 项目根 → 工作区根」自行推导，规则与 core/paths.py 一致
# （panel-v2/app/plugins/concept/source.py → parents[3]=panel-v2，再上两级=OH-WorkSpace）。
_THIS = Path(__file__).resolve()
_PANEL_V2_DIR = _THIS.parents[3] if len(_THIS.parents) >= 4 else _THIS.parent
_WS = _PANEL_V2_DIR.parents[1] if len(_PANEL_V2_DIR.parents) >= 2 else _PANEL_V2_DIR.parent

CONCEPT_DIR: Path = _WS / "夏天-activity" / "概念追踪"

MASTER_NAME = "概念与催化总表.md"
DETAIL_NAME = "概况.md"

SCAN_TTL_S = 30.0        # 总表解析节流（前端 60s 轮询 → 每 30s 至多解析一次）

# ---- 解析缓存（锁保护多线程 ASGI worker）----
# sig = (概念目录, 总表 mtime_ns, 总表字节数)：目录或文件一变就必然重算（任务书 §3.2 要求）。
_lock = threading.Lock()
_cache: Dict[str, object] = {"at": 0.0, "sig": None, "data": None}

# 阶段 → 温度带（hot/warm/cool）关键词，按优先级自上而下判定（口径唯一源）

from app.shared.plugin_kit import load_sibling_module as _load_sibling_module
_mp = _load_sibling_module(__file__, __package__ or "", "concept", "md_parse")
_COOL_KEYS = _mp._COOL_KEYS
_HOT_HEAD_KEYS = _mp._HOT_HEAD_KEYS
_HOT_KEYS = _mp._HOT_KEYS
_WARM_KEYS = _mp._WARM_KEYS
_TAIL_DOWN_KEYS = _mp._TAIL_DOWN_KEYS
_THS_CODE_RE = _mp._THS_CODE_RE
_clean = _mp._clean
_stage_short = _mp._stage_short
_heat = _mp._heat
_split_targets = _mp._split_targets
_resolve_code = _mp._resolve_code
_targets_detail = _mp._targets_detail
_name_slug = _mp._name_slug
_safe_slug = _mp._safe_slug
_sections = _mp._sections
_table = _mp._table
_table_dicts = _mp._table_dicts
_field = _mp._field
_pick_section = _mp._pick_section
_extract_updated = _mp._extract_updated
_watch_kind = _mp._watch_kind
_NUM_RE = _mp._NUM_RE
_watch_sectors = _mp._watch_sectors
_watch_deltas = _mp._watch_deltas
_chain_segments = _mp._chain_segments
_chain_detail = _mp._chain_detail
_sector_resolve = _mp._sector_resolve
_active_sectors = _mp._active_sectors
_build_sector_map = _mp._build_sector_map
_SLUG_SECTOR_MAP = _mp._SLUG_SECTOR_MAP

NameResolver = Callable[[str], Optional[str]]


def reset_cache() -> None:
    """清空总表解析缓存（测试与热更新用；生产靠 30s TTL + 指纹自动失效）。"""
    with _lock:
        _cache.update({"at": 0.0, "sig": None, "data": None})


def _resolve_dir(concept_dir: Union[str, Path, None]) -> Path:
    """概念目录：显式传入优先，缺省回落模块常量（每次调用时读，便于测试 monkeypatch）。"""
    if concept_dir is None:
        return Path(CONCEPT_DIR)
    return Path(concept_dir)


def _read(path) -> Optional[str]:
    """读文本（utf-8）；不存在/读取失败 → None。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeError):
        return None



def _parse_active(sec, name_to_code: Optional[NameResolver] = None) -> List[dict]:
    out = []
    for d in _table_dicts(sec["lines"]) if sec else []:
        raw_name = _field(d, "概念")
        if not raw_name:
            continue
        name, slug = _name_slug(raw_name)
        stage = _field(d, "当前阶段")
        out.append({
            "name": name,
            "slug": slug,
            "stage": _clean(stage),
            "stage_short": _stage_short(stage),
            "heat": _heat(stage),
            "logic": _clean(_field(d, "逻辑")),
            "duration": _clean(_field(d, "持续性")),
            "updated": _clean(_field(d, "最近更新", "更新")),
            "next_node": _clean(_field(d, "验证节点", "下一个验证")),
            "targets": _split_targets(_field(d, "核心标的", "标的")),
            # 2026-10-02：结构化标的（名+码），供前端 chips 点开 K 线；旧 targets 保留（只加不改名）
            "targets_detail": _targets_detail(_field(d, "核心标的", "标的"), name_to_code),
        })
    return out


def _parse_watch(sec) -> List[dict]:
    out = []
    for d in _table_dicts(sec["lines"]) if sec else []:
        name = _clean(_field(d, "方向", "概念"))
        if not name:
            continue
        sectors = _clean(_field(d, "参照板块", "板块"))
        # 注意：先按「多空」取值——表头「AMV 参照板块（THS）」也含 AMV，用 AMV 会撞车取成板块列
        amv = _clean(_field(d, "多空", "AMV"))
        out.append({
            "name": name,
            "sectors": sectors,
            "codes": _THS_CODE_RE.findall(sectors),
            "amv": amv,
            "kind": _watch_kind(amv),
            # 结构化字段（2026-10-02）：供前端卡片渲染，避免整行文本堆叠
            "sectors_list": _watch_sectors(sectors),
            "deltas": _watch_deltas(amv),
            "question": _clean(_field(d, "待验证", "问题")),
        })
    return out


def _parse_chain(sec, name_to_code: Optional[NameResolver] = None) -> List[dict]:
    out = []
    for d in _table_dicts(sec["lines"]) if sec else []:
        name = _clean(_field(d, "概念"))
        if not name:
            continue
        up = _clean(_field(d, "上游"))
        mid = _clean(_field(d, "本环节", "中游"))
        down = _clean(_field(d, "下游"))
        out.append({
            "name": name,
            "up": up,                    # 原文，不改名不改义
            "mid": mid,
            "down": down,
            # 2026-11-14：拆好的有序 items [{name, code, kind, in_group}]
            "up_detail": _chain_detail(up, name_to_code),
            "mid_detail": _chain_detail(mid, name_to_code),
            "down_detail": _chain_detail(down, name_to_code),
        })
    return out


def _parse_archived(sec) -> List[dict]:
    out = []
    for d in _table_dicts(sec["lines"]) if sec else []:
        raw_name = _field(d, "概念", "名称")
        if not raw_name:
            continue
        name, slug = _name_slug(raw_name)
        out.append({"name": name, "slug": slug, "note": _clean(_field(d, "说明", "备注"))})
    return out


def _master_sig(path) -> Optional[tuple]:
    try:
        st = os.stat(path)
        return (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def load_index(concept_dir: Union[str, Path, None] = None,
               sector_names: Optional[Mapping[str, str]] = None,
               name_to_code: Optional[NameResolver] = None) -> dict:
    """解析总表 → {ok, updated, active[], watch[], chain[], archived[], counts{}, sector_map{}}。

    参数（全部注入，模块内零 IO 依赖）：
      · concept_dir  概念追踪目录（生产传 `ctx.text_dir("concept_tracking")`；缺省用 CONCEPT_DIR）
      · sector_names `{THS板块名: 代码}`（生产由插件查 `ctx.db_read("ths_board.db")` 构建）；
                     缺省/空 → 活跃概念的 sectors_list 全空 + 全部进 sector_unresolved（不编造）
      · name_to_code 名→码解析器（生产由插件从 `stock_names` 反查表构建）；缺省 → code 全空

    文件缺失 → ok:False + error（端点层转 404）；解析异常 → 保留上次成功结果并标 degraded。
    缓存：按 (概念目录, 总表 mtime_ns, 总表字节数) 指纹 + 30s TTL。
    """
    root = _resolve_dir(concept_dir)
    path = root / MASTER_NAME
    md = _read(path)
    if md is None:
        return {"ok": False, "error": f"{MASTER_NAME} 缺失（{root}）"}

    sig = (str(root), _master_sig(path))
    now = time.monotonic()
    with _lock:
        if (_cache["data"] is not None and _cache["sig"] == sig
                and now - float(_cache["at"] or 0.0) < SCAN_TTL_S):
            return _cache["data"]  # type: ignore[return-value]
    try:
        secs = _sections(md)
        active = _parse_active(_pick_section(secs, "活跃概念"), name_to_code)
        watch = _parse_watch(_pick_section(secs, "观察池"))
        # 活跃概念 → THS 板块码（纯名字规则，名字表由调用方注入；命中不了留空，不编造）
        _secnames = dict(sector_names or {})
        _sector_unresolved = []
        for _a in active:
            _a["sectors_list"] = _active_sectors(_a["name"], _secnames, slug=_a.get("slug")) if _secnames else []
            if not _a["sectors_list"]:
                _sector_unresolved.append(_a["name"])
        chain = _parse_chain(_pick_section(secs, "产业链链位映射", "链位映射"), name_to_code)
        archived = _parse_archived(_pick_section(secs, "已归档"))
        data = {
            "ok": True,
            "updated": _extract_updated(md),
            "active": active,
            "watch": watch,
            "chain": chain,
            "archived": archived,
            "counts": {
                "active": len(active),
                "watch": len(watch),
                "chain": len(chain),
                "archived": len(archived),
                "hot": sum(1 for c in active if c["heat"] == "hot"),
                "warm": sum(1 for c in active if c["heat"] == "warm"),
                "cool": sum(1 for c in active if c["heat"] == "cool"),
            },
            "sector_map": _build_sector_map(active, watch),
            # 2026-10-02：名→码解析不到的标的名（去重排序）——让「点了没反应」可见，供人工核
            "unresolved_targets": sorted({
                t["name"] for a in active for t in (a.get("targets_detail") or [])
                if not t.get("code")}),
            # 2026-10-02：反查不到对应板块的活跃概念名——供夏天/主人补口径（不编造）
            "sector_unresolved": _sector_unresolved,
        }
    except Exception as e:  # noqa: BLE001 - 解析异常不拖垮面板：保留上次成功
        with _lock:
            prev = _cache["data"]
        if prev is not None:
            return dict(prev, degraded=True, error=str(e))  # type: ignore[arg-type]
        return {"ok": False, "error": f"总表解析失败：{e}"}

    with _lock:
        _cache.update({"at": now, "sig": sig, "data": data})
    return data


def load_detail(slug, concept_dir: Union[str, Path, None] = None) -> dict:
    """读单概念概况 → {ok, slug, md}；slug 非法/越界/缺失 → ok:False + error。

    `concept_dir` 同 load_index（生产传 `ctx.text_dir("concept_tracking")`）。
    防路径穿越沿用旧口径：realpath 归一后必须仍在概念目录之下。
    """
    s = _safe_slug(slug)
    if not s:
        return {"ok": False, "error": "非法概念标识"}
    root = os.path.realpath(str(_resolve_dir(concept_dir)))
    path = os.path.realpath(os.path.join(root, s, DETAIL_NAME))
    if not path.startswith(root + os.sep):     # 防路径穿越
        return {"ok": False, "error": "路径越界"}
    md = _read(path)
    if md is None:
        return {"ok": False, "error": f"{s}/{DETAIL_NAME} 缺失"}
    return {"ok": True, "slug": s, "md": md}
