#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""8810 基线结构比对器（2026-12-02 批 1 改造）。

旧端 8800 / 8002 已退役，原有双跑 CLI 已废止；本工具默认改为读取批 0 冻结双基线
（`docs/baseline/routes_openapi_20261202.json` 与 `shapes_20261202.json`），
对运行中的 8810 做「路由集合 + HTTP 方法集合 + 顶层字段结构」硬校验（只发 GET，不写生产数据）。

保留原有 `Case` / `CASES` / `compare_*` 比较器函数，供 `tools/test_shadow_comparators.py` 复用。

用法：
    python tools/shadow_check.py
    python tools/shadow_check.py --base http://127.0.0.1:8810 --json-out <path>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

try:
    import requests  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - 批 0 基线比对纯 stdlib，不强依赖 requests
    requests = None  # type: ignore[assignment]

# ---------------------------------------------------------------- 常量

ROOT = Path(__file__).resolve().parent.parent
_OUT_ROOT = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (ROOT.parents[1] / "data" / "panel_v2")
)
OUT_DIR = _OUT_ROOT / "shadow"
DEFAULT_ROUTES_BASELINE = ROOT / "docs" / "baseline" / "routes_openapi_20261202.json"

# 基线之后**有意新增**的根路径端点（基线 README 口径：多一条要说明 → 就在这里说明）。
# 不放进基线快照本体：那份文件是「改造前只读快照」，就地改会让后续批次失去对照点。
DECLARED_NEW_ROUTES: dict[str, str] = {
    "/api/live_quotes/status": "统一实时行情中枢只读诊断状态（core 路由，2026-12-10）",
    "/api/news/schedule": "快讯后台分时段自动抓取策略查询与配置（含防限流硬下限，core 路由，2026-12-15）",
    "/api/p/news/latest": "快讯增量轮询与全站实时横幅只读端点（cursor 零开销短路 + S/A/mine 过滤，news 插件，2026-12-15）",
    "/api/review_ledger.json": "日复盘 30 日判断台账兑现摘要（review 插件 root 路由，2026-12-14，纯只读+回放防前视）",
    "/api/health/factor": "因子健康汇总（kline 插件 root 路由，2026-12-07：对账模式/自愈数/未解释清单/状态灯）",
    "/api/ops/topology": "后台动态运维拓扑聚合与因果故障传播（ops 插件 root 路由，2026-12-10）",
    "/api/ops/pulse": "后台 5 秒轻量真实心跳脉动（ops 插件 root 路由，2026-12-10）",
    "/api/ops/log": "后台白名单脱敏只读日志读取（ops 插件 root 路由，2026-12-10）",
    "/api/p/score/hints_map": "六维打分个股提示映射（score 插件，2026-12-08）",
    "/api/p/score/left_div": "六维打分左侧背离清单（score 插件，2026-12-08）",
    "/api/p/score/sector_map": "六维打分板块映射（score 插件，2026-12-08）",
    "/api/p/score/strategy_map": "六维打分策略映射（score 插件，2026-12-08）",
    # 第三阶段 root_routes 收口 + 退役：原散落 root 兼容端点迁入各插件 /api/p/<id>/...
    "/api/p/amv/research": "AMV 板块与个股研究（原 /api/amv_research{.json} 迁入 amv 插件）",
    "/api/p/thermometer/breadth_880": "880005/880006 涨跌家数（原 /api/breadth_880.json 迁入 thermometer 插件）",
    "/api/p/dashboard/dashboard": "仪表盘状态快照（原 /api/dashboard.json 迁入 dashboard 插件）",
    "/api/p/dashboard/gates": "三道门风控汇总（原 /api/gates 迁入 dashboard 插件）",
    "/api/p/sector/card": "板块迷你卡数据（原 /api/sector_card.json 迁入 sector 插件）",
    "/api/p/sector/spark": "板块/指数迷你线（原 /api/sector_spark.json 迁入 sector 插件）",
    "/api/p/sector/intraday": "板块分时轨迹（原 /api/sector_intraday.json 迁入 sector 插件）",
    "/api/p/sector/track": "板块轮动全量轨迹（原 /api/sector_track.json 迁入 sector 插件）",
    "/api/p/sector/track_backfill_status": "板块轨迹回填状态（原 /api/sector_track_backfill_status 迁入 sector 插件）",
    "/api/p/sector/mainline": "0AMV 主线池状态机 S/A/B/C 分级清单与个股角色读口（2026-12-08）",
    "/api/p/sector/mainline_v3": "0AMV 主线雷达 v3 只读接口（sector 插件，2026-12-11）",
    "/api/themes": "开源主题包自动发现只读接口（core 路由，2026-12-11）",
    "/api/themes/import": "主题压缩包（.zip / .paneltheme.zip）安全体检与导入接口（core 路由，2026-12-12）",
    "/api/themes/{pack_id}": "移除用户本地导入的主题包接口（core 路由，2026-12-12）",
    "/api/ai/config": "通用 AI 模型接口配置读写（本机 DPAPI 加密脱敏，core 路由，2026-12-14）",
    "/api/ai/test": "通用 AI 模型接口连通性探活（core 路由，2026-12-14）",
    "/api/ai/models": "检测并读取当前 API 接口可用对话模型与思考/识图能力（core 路由，2026-12-15）",
    "/api/ai/review/prompt": "每日复盘预制提示词、契约 Skill 与持仓/选股池摘要（core 路由，2026-12-14）",
    "/api/ai/review/generate": "通过已配 AI 模型一键直出当日复盘 MD 并即时刷新缓存（core 路由，2026-12-14）",
    "/api/ai/recognize": "多模态 AI 识图/文本提取股票标签、真实持仓与交割单（core 路由，2026-12-14）",
    "/api/ai/ask/prompts": "极简随手问内置提示词元数据、持仓代码集与 MCP 状态（core 路由，2026-12-14）",
    "/api/ai/ask/prompt": "无 API 降级一键渲染含面板实时数据的完整提示词（core 路由，2026-12-14）",
    "/api/ai/ask/stream": "极简随手问 SSE 流式转发接口（右键问股/快讯/K线诊断共用，core 路由，2026-12-14）",
    "/api/real_ledger": "只读真实账本查询与外部 AI 识图导入提示词（core 路由，2026-12-14）",
    "/api/real_ledger/parse": "本地零 AI 极速解析大段文本/券商表格/CSV/JSON 股票与交割单（core 路由，2026-12-14）",
    "/api/real_ledger/import": "写入只读真实账本并可选同步持仓至自选池（core 路由，2026-12-14）",
    "/api/real_ledger/delete": "删除或清空只读真实账本持仓与交割单记录（core 路由，2026-12-14）",
    "/api/real_ledger/batch_watchlist": "识股标签批量一键加入指定自选/持仓/当日选股分组（core 路由，2026-12-14）",
    "/api/p/kline/sparks": "自选池批量 K 线迷你线（原 /api/kline_sparks 迁入 kline 插件）",
    "/api/p/kline/dna/{ts_code}": "个股 Stock-DNA R3 恶庄体检与案发现场标记（kline 插件，2026-12-12）",
    "/api/p/kline/tianyan/{ts_code}": "知行主力持仓 L2 紫线时间序列（含盘中无缝拼接，kline 插件，2026-12-15）",
    "/api/p/watchlist/enriched": "自选池富列表（原 /api/watchlist.json 内部面板主读口迁入 watchlist 插件）",
    "/api/p/watchlist/state": "自选池收藏态查询（原 /api/watchlist/state 迁入 watchlist 插件）",
    "/api/p/watchlist/search": "自选池代码/拼音搜索（原 /api/watchlist/search 内部主读口迁入 watchlist 插件）",
    "/api/p/watchlist/add": "自选池加入（原 /api/watchlist/add 内部写口迁入 watchlist 插件）",
    "/api/p/watchlist/remove": "自选池移除（原 /api/watchlist/remove 内部写口迁入 watchlist 插件）",
    "/api/p/watchlist/move": "自选池分组移动（原 /api/watchlist/move 迁入 watchlist 插件）",
    "/api/p/watchlist/reorder": "自选池组内排序（原 /api/watchlist/reorder 迁入 watchlist 插件）",
    "/api/p/watchlist/group/add": "自选池新建分组（原 /api/watchlist/group/add 迁入 watchlist 插件）",
    "/api/p/watchlist/group/rename": "自选池重命名分组（原 /api/watchlist/group/rename 迁入 watchlist 插件）",
    "/api/p/watchlist/group/remove": "自选池删除分组（原 /api/watchlist/group/remove 迁入 watchlist 插件）",
    "/api/p/watchlist/group/reorder": "自选池分组排序（原 /api/watchlist/group/reorder 迁入 watchlist 插件）",
    "/api/p/intraday/global-indices": "美日韩外盘分时与隔夜归一对比只读代理（intraday 插件，2026-12-11）",
    "/api/p/intraday/penetration": "多指数龙队穿透率只读视图（支持 sim 回放与复盘日裁切，intraday 插件，2026-12-15）",
    "/api/p/intraday/penetration-intraday": "多指数龙队穿透率盘中分时追踪只读视图（7指数+19只汇金核心ETF分钟脉冲与溢价差，intraday 插件，2026-12-15）",
    "/api/p/valuation/data": "估值雷达结构化快照只读接口（valuation 插件，2026-12-14，原生四页估值面板主读口）",
    "/api/p/perfect_chart/meta": "纯量价完美图产物元信息与策略计数（perfect_chart 插件，2026-12-15）",
    "/api/p/perfect_chart/rows": "纯量价完美图按策略与阈值筛选列表（perfect_chart 插件，2026-12-15）",
    "/api/p/perfect_chart/map": "纯量价完美图全市场紧凑评分映射（perfect_chart 插件，2026-12-15）",
    "/api/p/perfect_chart/badges": "纯量价完美图高分印章映射（perfect_chart 插件，2026-12-15）",
    "/api/p/perfect_chart/detail": "纯量价完美图单股五尺子与历史金标孪生详情（perfect_chart 插件，2026-12-15）",
    "/api/selection_slots": "选股公式插槽清单查询与自定义 Python 公式保存（selection 插件，2026-12-15）",
    "/api/selection_slots/delete": "删除自定义选股公式插槽（selection 插件，2026-12-15）",
    # 模拟道场三态插件（sim 插件，2026-12-13：模式一实时模拟盘 / 模式二 K 线道场 / 模式三全盘时光机 / 统一归因与错题本）
    "/api/p/sim/bootstrap": "模拟道场引导态（活跃宇宙、环境快照、可用窗口与错题统计，sim 插件，2026-12-13）",
    "/api/p/sim/universes": "多宇宙账本列表查询与新建（sim 插件，2026-12-13）",
    "/api/p/sim/universe/{uid}": "单宇宙账本详情、持仓市值、流水与行为归因（sim 插件，2026-12-13）",
    "/api/p/sim/universe/{uid}/reset": "单宇宙重置初始资金（写前备份，sim 插件，2026-12-13）",
    "/api/p/sim/universe/{uid}/delete": "单宇宙逻辑归档删除（sim 插件，2026-12-15）",
    "/api/p/sim/universe/{uid}/order/preview": "下单前费用/仓位/1R 风险与纪律审计预演（sim 插件，2026-12-13）",
    "/api/p/sim/universe/{uid}/order": "多宇宙下单（含 3 秒纪律冷静期确认拦截与写实撮合，sim 插件，2026-12-13）",
    "/api/p/sim/universe/{uid}/order/{order_id}/cancel": "挂单撤销与冻结资金/股数释放（sim 插件，2026-12-13）",
    "/api/p/sim/universe/{uid}/cond_order": "新增模拟条件单（止损/止盈/移动止盈/突破买/破MA5，sim 插件，2026-12-13）",
    "/api/p/sim/universe/{uid}/cond_order/{cond_id}/cancel": "撤销模拟条件单（sim 插件，2026-12-13）",
    "/api/p/sim/universe/{uid}/pass": "记录空仓观望 PASS 决策以调节 Tiltmeter（sim 插件，2026-12-13）",
    "/api/p/sim/live/import_legacy": "只读导入旧 data/panel_v2/paper/paper_trades.json 历史流水（sim 插件，2026-12-13）",
    "/api/p/sim/dojo/scenarios": "K 线训练道场 7 大场景列表与可用窗口（sim 插件，2026-12-13）",
    "/api/p/sim/dojo/start": "启动 K 线训练道场双盲/主线多票卡位训练会话（sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}": "查询 K 线训练道场脱敏视图（sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/kline": "K 线道场原生 kline v2 同构日/周/分钟线适配端点（含双盲脱敏与买卖/条件单叠层，sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/intraday": "K 线道场 241 槽标准分时图适配端点（含底仓做 T 成本线与成交标记，sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/checkpoint": "K 线道场保存临时存档点（快捷键 P，sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/restore": "K 线道场一键回档至存档点重练（sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/cond_order": "K 线道场挂设条件单（供原生 K 线成本线拖拽止盈止损，sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/cond_order/{cond_id}/cancel": "K 线道场撤销条件单（sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/step": "K 线道场盘中/日级步进与主线卡位快进（sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/order": "K 线道场下单与主线卡位仓位分配（sim 插件，2026-12-13）",
    "/api/p/sim/dojo/{uid}/reveal": "K 线道场揭晓真相、四维基准对比与 S/A/B/C/D 评级（sim 插件，2026-12-13）",
    "/api/p/sim/replay/windows": "全盘时光机三大数据窗口与经典预设战役（sim 插件，2026-12-13）",
    "/api/p/sim/replay/active": "查询当前活跃全盘时光机战役会话（sim 插件，2026-12-13）",
    "/api/p/sim/replay/start": "开启全盘时光机战役（08:30 盘前晨读，sim 插件，2026-12-13）",
    "/api/p/sim/replay/step": "全盘时光机盘中步进、模拟预警评估与 Turbo 节流写盘（sim 插件，2026-12-13）",
    "/api/p/sim/replay/jump_anomaly": "全盘时光机直跳下一次盘中显著异动时刻（sim 插件，2026-12-13）",
    "/api/p/sim/replay/flush": "全盘时光机将 Turbo 内存态立即刷盘（sim 插件，2026-12-13）",
    "/api/p/sim/replay/reveal": "全盘时光机 15:00 破壁揭晓双栏复盘对比（sim 插件，2026-12-13）",
    "/api/p/sim/replay/next_day": "全盘时光机跨交易日推进（T+1 解锁与除权结算，sim 插件，2026-12-13）",
    "/api/p/sim/replay/stop": "退出全盘时光机回放恢复实盘（sim 插件，2026-12-13）",
    "/api/p/sim/replay/premarket_note": "保存全盘时光机盘前 3 行预判卡（sim 插件，2026-12-13）",
    "/api/p/sim/replay/watchlist": "维护全盘时光机战役独立自选池（sim 插件，2026-12-13）",
    "/api/p/sim/analytics/overview": "多模式统一行为归因、MAE/MFE、Tiltmeter 与毒舌复盘单（sim 插件，2026-12-13）",
    "/api/p/sim/mistakes": "个人错题本列表查询与收录新增（sim 插件，2026-12-13）",
}

# 基线之后**有意退役**的端点（不改只读 1202 快照本体，在这里逐条登记原因；未登记的缺失照旧判 fail）。
DECLARED_RETIRED_ROUTES: dict[str, str] = {
    "/api/review_chart.json": "第三阶段清理：旧复盘交互图表链已整链退役（保留六格/文档/纸面）",
    "/api/p/state_tree/days": "第三阶段清理：已撤出导航的 state_tree 插件整插件退役",
    "/api/p/state_tree/intraday": "第三阶段清理：已撤出导航的 state_tree 插件整插件退役",
    "/api/p/state_tree/tree": "第三阶段清理：已撤出导航的 state_tree 插件整插件退役",
    "/api/alert_todo.json": "第三阶段清理：零调用兼容端点退役（改走 /api/{name}.json 通配或插件自有路由）",
    "/api/alert_plan.json": "第三阶段清理：零调用旧预警兼容性端点退役（新预警页走 /api/p/alert/alert/*）",
    "/api/push_types.json": "第三阶段清理：零调用推送能力兼容性端点退役",
    "/api/alerts": "第三阶段清理：零调用旧三源告警聚合端点退役（新预警页走 /api/p/alert/alert/*）",
    "/api/stock_amv/{ts_code}": "第三阶段清理：零调用个股 AMV root_routes 兼容端点退役",
    "/api/amv_live.json": "第三阶段清理：内部改调 /api/p/amv/live，移除冗余显式 root_routes",
    "/api/amv_regime_latest.json": "第三阶段清理：零调用显式 root_routes 兼容端点退役",
    "/api/position_cap_latest.json": "第三阶段清理：零调用显式 root_routes 兼容端点退役",
    "/api/amv_research.json": "第三阶段清理：迁入 /api/p/amv/research",
    "/api/amv_research": "第三阶段清理：迁入 /api/p/amv/research",
    "/api/breadth_880.json": "第三阶段清理：迁入 /api/p/thermometer/breadth_880",
    "/api/temperature_latest.json": "第三阶段清理：退役旧空骨架兼容性端点",
    "/api/dashboard.json": "第三阶段清理：迁入 /api/p/dashboard/dashboard",
    "/api/battle_plan.json": "第三阶段清理：移除冗余显式 root_routes（零前端直连调用）",
    "/api/shell/version": "第三阶段清理：零调用旧外壳版本兼容端点退役",
    "/api/positions.json": "第三阶段清理：移除冗余显式 root_routes（零前端直连调用）",
    "/api/gates": "第三阶段清理：迁入 /api/p/dashboard/gates",
    "/api/status": "第三阶段清理：零调用旧状态兼容端点退役（外壳使用 /api/shell/status）",
    "/api/real_positions": "第三阶段清理：零调用旧持仓兼容端点退役",
    "/api/search/all": "第三阶段清理：零调用旧检索兼容端点退役（外壳使用 POST /api/shell/search）",
    "/api/sector_card.json": "第三阶段清理：迁入 /api/p/sector/card",
    "/api/sector_spark.json": "第三阶段清理：迁入 /api/p/sector/spark",
    "/api/sector_intraday.json": "第三阶段清理：迁入 /api/p/sector/intraday",
    "/api/sector_track.json": "第三阶段清理：迁入 /api/p/sector/track",
    "/api/sector_track_backfill_status": "第三阶段清理：迁入 /api/p/sector/track_backfill_status",
    "/api/sector/health": "第三阶段清理：零调用旧板块健康兼容端点退役",
    "/api/sector_amv/{code}": "第三阶段清理：零调用旧板块 AMV 兼容端点退役",
    "/api/sector_kline/{code}": "第三阶段清理：零调用旧板块 K 线兼容端点退役",
    "/api/watchlist/groups": "第三阶段清理：内部改调 /api/p/watchlist/groups",
    "/api/watchlist/state": "第三阶段清理：迁入 /api/p/watchlist/state",
    "/api/watchlist/move": "第三阶段清理：迁入 /api/p/watchlist/move",
    "/api/watchlist/reorder": "第三阶段清理：迁入 /api/p/watchlist/reorder",
    "/api/watchlist/group/add": "第三阶段清理：迁入 /api/p/watchlist/group/add",
    "/api/watchlist/group/rename": "第三阶段清理：迁入 /api/p/watchlist/group/rename",
    "/api/watchlist/group/remove": "第三阶段清理：迁入 /api/p/watchlist/group/remove",
    "/api/watchlist/group/reorder": "第三阶段清理：迁入 /api/p/watchlist/group/reorder",
    "/api/kline_sparks": "第三阶段清理：迁入 /api/p/kline/sparks",
}
DEFAULT_SHAPES_BASELINE = ROOT / "docs" / "baseline" / "shapes_20261202.json"

OLD_8800 = os.environ.get("PANEL_SHADOW_OLD_8800", "http://127.0.0.1:8800")
# 旧 sector 端点在 8002（板块工作台），不在 8800；8800 上这三个路径全部 404。
OLD_8002 = os.environ.get("PANEL_SHADOW_OLD_8002", "http://127.0.0.1:8002")
NEW_8810 = os.environ.get("PANEL_SHADOW_NEW_8810", "http://127.0.0.1:8810")

TOL = 1e-6
MAX_SAMPLES = 20
TIMEOUT = 30
RETRIES = 2
MIN_INTERVAL = 30

KLINE_FIELDS = [
    ("o", "open"),
    ("h", "high"),
    ("l", "low"),
    ("c", "close"),
    ("v", "volume"),
    ("amount", "amount"),
]
# 旧端 bar 里新版没有的列，记录为未覆盖，不判 fail。
# v0.5.0（2026-10-23）：yellow/white 已实现（口径源 engine/common/indicators.py），
# 不再算「未覆盖」，纳入逐值比较。剩下的 amv/amvMa/amvWhite/chg/amp/turnover 仍未做。
KLINE_UNCOVERED_BAR_COLS = ["amv", "amvMa", "amvWhite", "chg", "amp", "turnover"]


# ---------------------------------------------------------------- 用例定义

@dataclass
class Case:
    domain: str
    name: str
    old_base: str
    old_path: str
    new_path: str
    old_params: dict[str, Any] | None = None
    new_params: dict[str, Any] | None = None
    comparator: str = "exact"  # exact | kline
    # 数据版本键（点路径）。这些路径不参与内容比对，只用于判断是否同一份数据。
    version_fields: tuple[str, ...] = ()
    # kline 专用：价格舍入容差（元）。默认 0.0101（1 分钱）；源精度只有 2 位小数的
    # 指数要单独放一点（399001.SZ 实测最大 0.03），否则会当成内容差异误报。
    price_tol: float = 0.0101
    # 已知旧端缺陷路径（正则）：命中则不判 fail，只记入 known_old_defects。
    # 用于「新版给出真值、旧端因数据源缺口给 None」这类已定案的差异。
    # ⚠ 配合 known_old_defect_codes 使用：路径正则只限定字段，**股票/板块范围靠另一道闸**。
    known_old_defect_patterns: tuple[str, ...] = ()
    # 已知缺陷只对这些代码生效（子串/后缀匹配，如 "920087"）。为空 = 不限代码（慎用）。
    # 存在的理由：审核实测发现 `rows[\d+]\.bull` 这类正则会把 600000 这类非北交票也算进去，
    # 于是「bull 从多变空」这种真回归也会被当成已知缺陷吞掉。
    known_old_defect_codes: tuple[str, ...] = ()
    # 额外自证条件：只有当旧值满足它才算「已知缺陷」（否则当普通差异）。
    # 支持 key: "n_total_over_rows" —— 旧 n_total 必须大于旧端实际返回行数
    # （即旧端自己报的数与行数矛盾，那才是已知缺陷）。
    known_old_defect_requires: tuple[str, ...] = ()
    # 并列名次容忍：`True` 时，`rows[i].sec_rank` / `rows[i].trail` 的差异若属于
    # 「同一日期上名次集合（多重集）相同」的互换，则不计差异。
    # 存在的理由：变化量恰好相等的股票本来就无先后之分（实测 885338 有 7 只 amv 恒 0
    # 的票变化量都是 0.0，旧端用 set 迭代序、新版用代码升序，名次在 1623-1629 间互换）。
    # 只跳过并列互换，非并列的任何位移照常判 fail。
    tie_aware_rank: bool = False
    # 允许新版缺失的旧端字段（正则）。**必须显式列**，否则旧端有、新版没有 = 判 fail。
    # 用途：声明「永久不搬」的旧字段（如 positions_list 需实时行情）。
    allowed_missing_old_keys: tuple[str, ...] = ()
    # 「日线源滞后」时可解释的字段（正则）：新版日线停在 T-1、旧端已有当日，
    # 这些字段（依赖当日收盘）必然新版 null。见 detect_source_lag()。
    lag_explainable: tuple[str, ...] = ()
    # 「旧端无值→新版有值」可放行的字段（正则）：只限定这一个方向。
    # 反向（旧有值、新版 null）**不放过** —— 那是新版退化。
    old_null_ok: tuple[str, ...] = ()
    # 盘中实时字段（叶子名）：与 live_tol_pct 配合，只差跳价时降为 live_skew，不判 fail。
    live_fields: tuple[str, ...] = ()
    live_tol_pct: float = 0.5


CASES: list[Case] = []

# ---------------------------------------------------------------- 工具函数

def _brief(v: Any, limit: int = 160) -> Any:
    """把值压成可落盘的短表示。"""
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if isinstance(v, list):
        if len(v) <= 3 and all(isinstance(x, (str, int, float, bool)) or x is None for x in v):
            return v
        return f"<list[{len(v)}]>"
    if isinstance(v, dict):
        return f"<dict[{len(v)}]>"
    s = repr(v)
    return s[:limit]


def _f32(x: float) -> float:
    """模拟 float32 存储精度。"""
    try:
        return struct.unpack("f", struct.pack("f", float(x)))[0]
    except (OverflowError, struct.error):
        return float(x)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _drop_tie_permutations(
    diffs: list[dict[str, Any]], old: dict, new: dict
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """丢弃「并列组内互换」造成的 sec_rank / trail 差异。

    判定法：把两侧响应里每只股票的 trail 展平为 `(日期 -> 名次)`，再按日期聚合
    成**名次多重集**。两个多重集相等 ⇒ 同一批股票只是内部顺序不同，不存在真实位移。
    只要有一个日期对不上，就一条也不放过（宁可多报）。

    局限（故意）：只看名次集合，不看它属于哪只股票。具体到「A 与 B 互换了」无法区分
    ——但那正是并列的定义，无先后可言。
    """
    def _rank_map(payload: dict) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        rows = payload.get("rows")
        if not isinstance(rows, list):
            return out
        for r in rows:
            if not isinstance(r, dict):
                continue
            trail = r.get("trail")
            if isinstance(trail, list):
                for item in trail:
                    if isinstance(item, (list, tuple)) and len(item) >= 2:
                        d, k = item[0], item[1]
                        if d is not None and isinstance(k, int):
                            out.setdefault(str(d), []).append(k)
            sr = r.get("sec_rank")
            if isinstance(sr, int):
                # sec_rank 已包含在当前日 trail 里；无 trail 的旧端才需要单列
                pass
        return out

    o, n = _rank_map(old), _rank_map(new)
    if not o or not n:
        return diffs, []
    for d in set(o) | set(n):
        if sorted(o.get(d) or []) != sorted(n.get(d) or []):
            return diffs, []          # 有任何一天不一致 → 不启用容忍

    keep: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for d in diffs:
        path = str(d.get("path") or "")
        if re.search(r"\.(sec_rank|trail)$", path):
            skipped.append(d)
        else:
            keep.append(d)
    return keep, skipped


def _row_codes(payload: Any) -> dict[int, str]:
    """`{行索引: 股票代码}`（从旧端响应的 `rows[i].code` 取）。

    用于把 diffs 里的 `rows[16].bull` 反向映射到具体股票，
    从而让「已知旧端缺陷」只限在真正受害的那批代码上。
    """
    out: dict[int, str] = {}
    if not isinstance(payload, dict):
        return out
    rows = payload.get("rows")
    if not isinstance(rows, list):
        return out
    for i, r in enumerate(rows):
        if isinstance(r, dict):
            code = r.get("code") or r.get("stock_code")
            if code:
                out[i] = str(code)
    return out


def _num_equal(old: Any, new: Any) -> tuple[bool, bool]:
    """返回 (是否在容差内相等, 是否由 float32 精度解释)。"""
    if abs(float(old) - float(new)) <= TOL:
        return True, False
    # 整数量级的大数（成交量/成交额）在旧端可能经过 float32 落盘。
    if _is_num(old) and _is_num(new):
        if _f32(new) == float(old) or _f32(old) == float(new):
            return False, True
    return False, False


# ---------------------------------------------------------------- 比较器

def compare_exact(case: Case, old: Any, new: Any) -> dict[str, Any]:
    """递归比对两端的共同原始键。

    - **旧端有、新版没有 → 判 fail**（`missing_in_new`）；只有 `case.allowed_missing_old_keys`
      里显式声明的字段（正则）才记入 `ignored_old_keys` 不判 fail。
      （2026-10-23 审核修正：此前所有缺失都记 ignored_old_keys，漏字段永远抓不到。）
    - 新端独有的键记 `extra_new_keys`，不判 fail。
    - `version_fields` 指定的路径不参与内容比对。
    """
    skip = set(case.version_fields)
    allow_missing = [re.compile(p) for p in case.allowed_missing_old_keys]
    out: dict[str, Any] = {
        "diffs": [],
        "version_drift": [],
        "ignored_old_keys": [],
        "missing_in_new": [],
        "extra_new_keys": [],
        "uncovered_old_fields": [],
        "precision_fp32": 0,
    }

    def drift(path: str, o: Any, n: Any) -> None:
        """版本键只在两端取值不同时记 drift —— 相同值不是漂移。"""
        if o != n:
            out["version_drift"].append({"path": path, "old": _brief(o), "new": _brief(n)})

    def walk(o: Any, n: Any, path: str) -> None:
        if path in skip:
            drift(path, o, n)
            return

        if isinstance(o, dict) and isinstance(n, dict):
            for k in o:
                sub = f"{path}.{k}" if path else k
                if k not in n:
                    if sub in skip:
                        out["version_drift"].append({"path": sub, "old": _brief(o[k]), "new": "<MISSING>"})
                        continue
                    if any(p.match(sub) for p in allow_missing):
                        out["ignored_old_keys"].append(sub)
                    else:
                        # 旧端有、新版没有，且未声明允许缺失 → 真缺失，判 fail
                        out["missing_in_new"].append(sub)
                    continue
                walk(o[k], n[k], sub)
            for k in n:
                if k not in o:
                    sub = f"{path}.{k}" if path else k
                    if sub in skip:
                        continue
                    out["extra_new_keys"].append(sub)
            return

        if isinstance(o, list) and isinstance(n, list):
            if len(o) != len(n):
                out["diffs"].append({"path": path, "kind": "len", "old": len(o), "new": len(n)})
            for i in range(min(len(o), len(n))):
                walk(o[i], n[i], f"{path}[{i}]")
            return

        if o is None and n is None:
            return
        if isinstance(o, bool) or isinstance(n, bool):
            if o is not n:
                out["diffs"].append({"path": path, "kind": "value", "old": o, "new": n})
            return
        if _is_num(o) and _is_num(n):
            ok, fp32 = _num_equal(o, n)
            if not ok:
                if fp32:
                    out["precision_fp32"] += 1
                else:
                    out["diffs"].append({"path": path, "kind": "value", "old": o, "new": n})
            return
        if o != n:
            out["diffs"].append({"path": path, "kind": "value", "old": _brief(o), "new": _brief(n)})

    walk(old, new, "")
    return out


def compare_kline(case: Case, old: Any, new: Any) -> dict[str, Any]:
    """只比共同日期、OHLCV/amount；旧端多出的指标列记录为未覆盖。"""
    out: dict[str, Any] = {
        "diffs": [],
        "version_drift": [],
        "ignored_old_keys": [],
        "extra_new_keys": [],
        "uncovered_old_fields": [],
        "precision_fp32": 0,
        "precision_price": 0,
        "bars": {},
    }
    if not isinstance(old, dict) or not isinstance(new, dict):
        out["diffs"].append({"path": "", "kind": "shape", "old": type(old).__name__, "new": type(new).__name__})
        return out

    old_bars = old.get("bars") or []
    new_bars = new.get("bars") or []
    ob = {b.get("t"): b for b in old_bars if isinstance(b, dict)}
    nb = {b.get("date"): b for b in new_bars if isinstance(b, dict)}
    common = sorted(set(ob) & set(nb))

    out["bars"] = {
        "old": len(ob),
        "new": len(nb),
        "common": len(common),
        "only_old": sorted(set(ob) - set(nb)),
        "only_new": sorted(set(nb) - set(ob)),
    }
    # 归类窗口错位：旧端带当日未收盘 bar（v0.1 契约不含），新版窗口整体前移。
    # 这类不共同日期不算 diff，但必须显式记录，不能默默吞掉。
    old_dates = sorted(ob)
    new_dates = sorted(nb)
    win: dict[str, Any] = {}
    if old_dates and new_dates:
        tail = [d for d in sorted(set(ob) - set(nb)) if d > new_dates[-1]]
        head = [d for d in sorted(set(nb) - set(ob)) if d < old_dates[0]]
        if tail:
            win["old_tail_intraday"] = tail  # 旧端多出的当日/未收盘 bar
        if head:
            win["new_head_backfill"] = head  # 新端窗口前移补位
        win["old_range"] = [old_dates[0], old_dates[-1]]
        win["new_range"] = [new_dates[0], new_dates[-1]]
    if win:
        out["bars"]["window"] = win

    # 黄白线（v0.5.0）：值依赖**窗口内收盘序列**（EMA 种子=首值，黄线还需 114 根），
    # 所以窗口一定错位时前部天然不同（旧端多带一根当日 bar → 起点差一天）。
    # 口径：
    # • 窗口完全对齐 → 全窗口逐值比
    # • 有错位 → **只比尾部 5 根**（EMA 已收敛），其余差异不判 fail 但总数可见
    tail_n = 5
    yw_diffs: list[dict[str, Any]] = []
    yw_checked = 0
    if common:
        aligned = (old_dates == new_dates)
        check_dates = common if aligned else common[-tail_n:]
        for d in check_dates:
            for k in ("yellow", "white"):
                ov, nv = ob[d].get(k), nb[d].get(k)
                if ov is None and nv is None:
                    continue
                yw_checked += 1
                if ov is None or nv is None:
                    yw_diffs.append({"path": f"bars[{d}].{k}", "kind": "value",
                                     "old": _brief(ov), "new": _brief(nv)})
                    continue
                if not (_is_num(ov) and _is_num(nv)):
                    yw_diffs.append({"path": f"bars[{d}].{k}", "kind": "value",
                                     "old": _brief(ov), "new": _brief(nv)})
                    continue
                if abs(float(ov) - float(nv)) > case.price_tol:
                    yw_diffs.append({"path": f"bars[{d}].{k}", "kind": "value",
                                     "old": _brief(ov), "new": _brief(nv)})
    out["diffs"].extend(yw_diffs)
    out["bars"]["yellow_white"] = {"checked": yw_checked, "diffs": len(yw_diffs),
                                  "scope": "aligned" if (common and old_dates == new_dates) else f"tail{tail_n}"}

    for d in common:
        for ok, nk in KLINE_FIELDS:
            if ok not in ob[d] or nk not in nb[d]:
                out["diffs"].append({"path": f"bars[{d}].{nk}", "kind": "missing", "old": ok in ob[d], "new": nk in nb[d]})
                continue
            ov, nv = ob[d][ok], nb[d][nk]
            if not (_is_num(ov) and _is_num(nv)):
                if ov != nv:
                    out["diffs"].append({"path": f"bars[{d}].{nk}", "kind": "value", "old": _brief(ov), "new": _brief(nv)})
                continue
            ok_eq, fp32 = _num_equal(ov, nv)
            if not ok_eq:
                # 价格 1 分钱：旧端实时源与新库前复权各自四舍五入到分，属精度边界。
                if nk in ("open", "high", "low", "close") and abs(float(ov) - float(nv)) <= case.price_tol:
                    out["precision_price"] += 1
                elif fp32:
                    out["precision_fp32"] += 1
                else:
                    out["diffs"].append({"path": f"bars[{d}].{nk}", "kind": "value", "old": ov, "new": nv})

    # 空交集不得静默 pass：日期键格式一变（或窗口完全错开）就会 common=0，
    # 那意味着“根本没比”，不是“比过一样”。
    if not common:
        out["diffs"].append({"path": "bars", "kind": "empty_intersection",
                              "old": len(ob), "new": len(nb)})

    # 顶层契约差异只记录，不判 fail。
    out["ignored_old_keys"] = [k for k in old if k not in ("bars",) and k not in new]
    out["extra_new_keys"] = [k for k in new if k not in ("bars",) and k not in old]
    if old_bars:
        cols = [k for k in old_bars[0] if k not in ("t", "o", "h", "l", "c", "v", "amount")]
        out["uncovered_old_fields"] = [c for c in cols if c in KLINE_UNCOVERED_BAR_COLS] or cols
    return out


def compare_bg(case: Case, old: Any, new: Any) -> dict[str, Any]:
    """个股四态背景带：旧端 `items{date:state}` vs 新版 `dates[]+states[]`。

    只比**共同日期**的状态；旧端多出的历史日期不判 fail（新版只返窗口内）。
    """
    out: dict[str, Any] = {
        "diffs": [], "version_drift": [], "ignored_old_keys": [],
        "extra_new_keys": [], "uncovered_old_fields": [], "precision_fp32": 0,
    }
    if not isinstance(old, dict) or not isinstance(new, dict):
        out["diffs"].append({"path": "", "kind": "shape",
                             "old": type(old).__name__, "new": type(new).__name__})
        return out
    oi = old.get("items") or {}
    nd = new.get("dates") or []
    ns = new.get("states") or []
    if len(nd) != len(ns):
        out["diffs"].append({"path": "states", "kind": "len", "old": len(nd), "new": len(ns)})
        return out
    nm = dict(zip(nd, ns))
    common = [d for d in nd if d in oi]
    for d in common:
        if oi[d] != nm[d]:
            out["diffs"].append({"path": f"states[{d}]", "kind": "value",
                                 "old": oi[d], "new": nm[d]})
    # 空交集不得静默 pass（同 compare_kline）
    if not common:
        out["diffs"].append({"path": "states", "kind": "empty_intersection",
                              "old": len(oi), "new": len(nd)})
    out["ignored_old_keys"] = [k for k in old if k not in new]
    out["extra_new_keys"] = [k for k in new if k not in old]
    out["bars"] = {"old": len(oi), "new": len(nd), "common": len(common)}
    return out


def fetch(session: Any, base: str, path: str, params: dict | None) -> dict[str, Any]:
    if requests is None:
        raise RuntimeError("需要 requests：pip install requests")
    url = base.rstrip("/") + path
    t0 = time.perf_counter()
    last_err = None
    for attempt in range(RETRIES + 1):
        try:
            r = session.get(url, params=params, timeout=TIMEOUT)
            ms = round((time.perf_counter() - t0) * 1000, 1)
            if r.status_code >= 500:
                last_err = f"HTTP {r.status_code}"
                if attempt < RETRIES:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                return {"ok": False, "status": r.status_code, "ms": ms, "url": r.url, "error": last_err}
            if r.status_code >= 400:
                return {"ok": False, "status": r.status_code, "ms": ms, "url": r.url, "error": f"HTTP {r.status_code}", "body": r.text[:300]}
            try:
                body = r.json()
            except ValueError as e:
                return {"ok": False, "status": r.status_code, "ms": ms, "url": r.url, "error": f"JSONDecodeError: {e}", "body": r.text[:300]}
            return {"ok": True, "status": r.status_code, "ms": ms, "url": r.url, "data": body}
        except requests.RequestException as e:
            last_err = f"{type(e).__name__}: {e}"
            if attempt < RETRIES:
                time.sleep(0.5 * (attempt + 1))
                continue
            ms = round((time.perf_counter() - t0) * 1000, 1)
            return {"ok": False, "status": None, "ms": ms, "url": url, "error": last_err}
    ms = round((time.perf_counter() - t0) * 1000, 1)
    return {"ok": False, "status": None, "ms": ms, "url": url, "error": last_err}


# ---------------------------------------------------------------- 单轮执行

def _live_skew_only(diffs: list[dict[str, Any]], live_fields: tuple[str, ...],
                    tol_pct: float) -> bool:
    """所有差异是否都属于「盘中实时字段 + 相对差 ≤ tol_pct」。

    有一个不满足就 False——宁可误判 fail，也不能把真差异当跳价放过。
    存在的理由（2026-10-23 10:07 实测）：`market_value_total` 旧 78.3 / 新 78.4，
    旧 8800 取 eltdx 实时快照、新版读 `real_positions.json`，两份盘口差一个跳价。
    """
    if not diffs or not live_fields:
        return False
    for d in diffs:
        leaf = str(d.get("path", "")).rsplit(".", 1)[-1]
        if leaf not in live_fields:
            return False
        ov, nv = d.get("old"), d.get("new")
        if not (isinstance(ov, (int, float)) and isinstance(nv, (int, float))):
            return False
        base = max(abs(float(ov)), abs(float(nv)), 1e-9)
        if abs(float(ov) - float(nv)) / base * 100.0 > tol_pct:
            return False
    return True


def detect_source_lag(session: requests.Session) -> dict[str, Any]:
    """探测「新版日线比旧端晚一天」（数据源时序差）。

    背景（2026-10-23 实测）：16:10 主链 **16:40 写 vipdoc**（旧 8002 读它），
    而 `track_pool.db::kline` 要等 **18:00 灌库**。所以 16:40–18:00 这段复盘黄金时段，
    新版日线仍停在 T-1，旧端已能拿到当日收盘：
    → `real_pct` / `diverge` 这类「当日收盘参与计算」的字段，新版必然 null。

    这不是逻辑错误（null 比编造值诚实），但必须**用证据区分**，否则 shadow 会误判。
    返回 `{lag: bool, new_last, old_last}`。
    """
    out: dict[str, Any] = {"lag": False, "new_last": None, "old_last": None}
    try:
        n = fetch(session, NEW_8810, "/api/p/kline/bars/000001.SH", {"limit": "1"})
        o = fetch(session, OLD_8800, "/api/kline/000001.SH", {"period": "d", "limit": "1"})
        nb = (n.get("data") or {}).get("bars") or []
        ob = (o.get("data") or {}).get("bars") or []
        nl = str(nb[-1].get("date")) if nb else None
        ol = str(ob[-1].get("t"))[:8] if ob else None
        out["new_last"], out["old_last"] = nl, ol
        out["lag"] = bool(nl and ol and nl < ol)
    except Exception:  # noqa: BLE001 - 探测失败就当无 lag
        pass
    return out


# ---------------------------------------------------------------- 批 0 冻结基线比对器


def _extract_openapi_methods(openapi_doc: dict[str, Any]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    paths = openapi_doc.get("paths") or {}
    if not isinstance(paths, dict):
        return out
    for path, ops in paths.items():
        if not isinstance(ops, dict):
            continue
        for method in ops:
            out.add((str(path), str(method).lower()))
    return out


def compare_openapi_routes(
    base_openapi: dict[str, Any],
    cur_openapi: dict[str, Any],
) -> dict[str, Any]:
    """比对 /openapi.json 的路由路径集合与 (path, method) 集合。

    基线口径（docs/baseline/README.md）是「少一条即红；**多一条要说明**」。说明就写在这里：
    下面这张表里的路由视为**已声明的新增**（不判 fail，单独列在 declared_new 里可见）；
    表外的任何多出路由照旧判 fail——不能因为有一张表就把漂移一并放行。
    """
    base_paths = set((base_openapi.get("paths") or {}).keys())
    cur_paths = set((cur_openapi.get("paths") or {}).keys())
    raw_missing = sorted(base_paths - cur_paths)
    missing_paths = [p for p in raw_missing if p not in DECLARED_RETIRED_ROUTES]
    declared_retired = [{"path": p, "reason": DECLARED_RETIRED_ROUTES[p]}
                        for p in raw_missing if p in DECLARED_RETIRED_ROUTES]
    raw_extra = sorted(cur_paths - base_paths)
    extra_paths = [p for p in raw_extra if p not in DECLARED_NEW_ROUTES]
    declared_new = [{"path": p, "reason": DECLARED_NEW_ROUTES[p]}
                    for p in raw_extra if p in DECLARED_NEW_ROUTES]

    base_methods = _extract_openapi_methods(base_openapi)
    cur_methods = _extract_openapi_methods(cur_openapi)
    missing_methods = [list(x) for x in sorted(base_methods - cur_methods)
                       if x[0] not in DECLARED_RETIRED_ROUTES]
    extra_methods = [list(x) for x in sorted(cur_methods - base_methods)
                     if x[0] not in DECLARED_NEW_ROUTES]

    ok = not (missing_paths or extra_paths or missing_methods or extra_methods)
    return {
        "ok": ok,
        "base_paths_count": len(base_paths),
        "cur_paths_count": len(cur_paths),
        "missing_paths": missing_paths,
        "extra_paths": extra_paths,
        "declared_new": declared_new,
        "declared_retired": declared_retired,
        "base_methods_count": len(base_methods),
        "cur_methods_count": len(cur_methods),
        "missing_methods": missing_methods,
        "extra_methods": extra_methods,
    }


# 顶层字段豁免表（path → 允许缺失的键正则）。
# 存在的理由：基线里少数顶层键**只在「无数据」分支出现**，数据一到位就自然消失。
#   典型 = /api/selection_live 的 error：没有当日盘中产物时给一句说明，有产物时根本不下发
#   （前端只读 meta.generated_at，从不读 error，见 selection/frontend.js:1774）。
# 不豁免的话，同一个提交在「空数据机器」与「满数据机器」上跑这道门会给出相反结论——
# 批 5 验收实测：数据齐备（selection_live.json 已生成）时该端点必红。
# 登记纪律：只许登记“分支互斥”的键，必须写清为什么；真正的漏字段（升级后丢了键）照旧判 fail。
SHAPE_ALLOWED_MISSING: dict[str, tuple[str, ...]] = {
    "/api/selection_live": (r"^error$",),
}


def compare_endpoint_shapes(
    base_shapes: dict[str, Any],
    fetch_raw_fn: Callable[[str], tuple[int, bytes]],
) -> dict[str, Any]:
    """按批 0 shapes_20261202.json 逐端点校验状态码与顶层字段集合。

    口径（见 docs/baseline/README.md）：
    - 基线 status != 200（已知缺参/缺数据）：跳过，计入 skipped_non200；
    - 基线 status == 200 且 top[0] == "[non-json]"：断言 200 且非空响应体；
    - 基线 status == 200 其余 JSON dict：断言 200、可解析为 dict、且基线 top 字段无缺失；
      新增顶层字段记录在 extras 中，不判 fail。
    """
    endpoints = base_shapes.get("endpoints") or {}
    checked_json = 0
    checked_nonjson = 0
    skipped_non200 = 0
    skipped_retired = 0
    failures: list[dict[str, Any]] = []
    extras: list[dict[str, Any]] = []

    for path, spec in sorted(endpoints.items()):
        if path in DECLARED_RETIRED_ROUTES:
            skipped_retired += 1
            continue
        if spec.get("status") != 200:
            skipped_non200 += 1
            continue
        top = spec.get("top") or []
        status, raw = fetch_raw_fn(path)

        if top and str(top[0]) == "[non-json]":
            checked_nonjson += 1
            if status != 200 or not raw:
                failures.append({
                    "path": path,
                    "reason": "non_json_unavailable",
                    "status": status,
                    "len": len(raw),
                })
            continue

        checked_json += 1
        if status != 200:
            failures.append({"path": path, "reason": "http_status", "status": status})
            continue
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            failures.append({"path": path, "reason": "invalid_json", "detail": str(exc)})
            continue
        if not isinstance(obj, dict):
            failures.append({"path": path, "reason": "not_dict", "type": type(obj).__name__})
            continue

        cur_keys = set(obj.keys())
        base_keys = set(str(k) for k in top)
        raw_missing = sorted(base_keys - cur_keys)
        allow = [re.compile(p) for p in SHAPE_ALLOWED_MISSING.get(path, ())]
        missing = [k for k in raw_missing if not any(p.match(k) for p in allow)]
        exempt = [k for k in raw_missing if k not in missing]
        extra = sorted(cur_keys - base_keys)
        if missing:
            failures.append({"path": path, "reason": "missing_top_keys", "missing": missing})
        if exempt:
            extras.append({"path": path, "exempt_missing": exempt})
        if extra:
            extras.append({"path": path, "extra": extra})

    return {
        "ok": len(failures) == 0,
        "total": len(endpoints),
        "checked_json": checked_json,
        "checked_nonjson": checked_nonjson,
        "skipped_non200": skipped_non200,
        "skipped_retired": skipped_retired,
        "failures": failures,
        "extras": extras,
    }


def _http_get_raw(base_url: str, path: str, timeout: int = 20) -> tuple[int, bytes]:
    url = base_url.rstrip("/") + path
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "panel-v2-baseline-check/1", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()
    except Exception:  # noqa: BLE001 - 网络/超时记 0 交由调用方判失败
        return 0, b""


def check_frozen_baseline(
    base_url: str = NEW_8810,
    routes_file: Path = DEFAULT_ROUTES_BASELINE,
    shapes_file: Path = DEFAULT_SHAPES_BASELINE,
    timeout: int = 20,
) -> tuple[bool, dict[str, Any]]:
    """对比运行中 8810 与批 0 冻结基线（OpenAPI 路由 + 顶层字段结构）。"""
    t0 = time.perf_counter()
    if not routes_file.is_file():
        return False, {"ok": False, "error": f"缺少路由基线: {routes_file}"}
    if not shapes_file.is_file():
        return False, {"ok": False, "error": f"缺少结构基线: {shapes_file}"}

    base_openapi = json.loads(routes_file.read_text(encoding="utf-8"))
    base_shapes = json.loads(shapes_file.read_text(encoding="utf-8"))

    st, raw_openapi = _http_get_raw(base_url, "/openapi.json", timeout=timeout)
    if st != 200:
        return False, {
            "ok": False,
            "base_url": base_url,
            "error": f"GET /openapi.json failed: HTTP {st}",
        }
    cur_openapi = json.loads(raw_openapi.decode("utf-8"))

    routes_cmp = compare_openapi_routes(base_openapi, cur_openapi)
    shapes_cmp = compare_endpoint_shapes(
        base_shapes,
        lambda p: _http_get_raw(base_url, p, timeout=timeout),
    )

    ok = bool(routes_cmp["ok"] and shapes_cmp["ok"])
    report = {
        "tool": "shadow_check",
        "mode": "frozen_baseline",
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "base_url": base_url,
        "routes_file": str(routes_file),
        "shapes_file": str(shapes_file),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "ok": ok,
        "routes": routes_cmp,
        "shapes": shapes_cmp,
    }
    return ok, report


# ---------------------------------------------------------------- 主流程

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="8810 批 0 冻结基线比对（旧 8800/8002 双跑已废止）")
    ap.add_argument("--base", default=NEW_8810, help="目标服务根地址（默认 http://127.0.0.1:8810）")
    ap.add_argument("--routes", default=str(DEFAULT_ROUTES_BASELINE), help="OpenAPI 路由基线 JSON")
    ap.add_argument("--shapes", default=str(DEFAULT_SHAPES_BASELINE), help="端点顶层字段基线 JSON")
    ap.add_argument("--timeout", type=int, default=20, help="单请求超时秒数")
    ap.add_argument("--json-out", default="", help="将完整比对结果落盘到指定 JSON 路径")
    ap.add_argument("--loop", action="store_true", help="已废止的旧双跑循环参数")
    args = ap.parse_args(argv)

    if args.loop:
        print("shadow_check --loop 已废止：旧端 8800/8002 已退役，请改用批 0 基线比对。", file=sys.stderr)
        return 2

    ok, report = check_frozen_baseline(
        base_url=args.base,
        routes_file=Path(args.routes),
        shapes_file=Path(args.shapes),
        timeout=args.timeout,
    )
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if "error" in report:
        print(f"FAIL  {report['error']}", file=sys.stderr)
        return 1

    r = report["routes"]
    s = report["shapes"]
    for d in (r.get("declared_new") or []):
        print(f"  declared_new {d['path']} — {d['reason']}")
    for d in (r.get("declared_retired") or []):
        print(f"  declared_retired {d['path']} — {d['reason']}")
    summary = (
        f"{'PASS' if ok else 'FAIL'}  "
        f"routes={r['cur_paths_count']}/{r['base_paths_count']} "
        f"methods={r['cur_methods_count']}/{r['base_methods_count']} "
        f"shapes_ok={s['checked_json']}+{s['checked_nonjson']} "
        f"skipped={s['skipped_non200']} retired_skipped={s.get('skipped_retired', 0)} "
        f"fails={len(s['failures'])} extras={len(s['extras'])} "
        f"declared_new={len(r.get('declared_new') or [])} "
        f"declared_retired={len(r.get('declared_retired') or [])} "
        f"({report['elapsed_ms']}ms)"
    )
    print(summary)
    if not ok:
        if r["missing_paths"] or r["extra_paths"]:
            print(f"  route_diff missing={r['missing_paths']} extra={r['extra_paths']}")
        if r["missing_methods"] or r["extra_methods"]:
            print(f"  method_diff missing={r['missing_methods']} extra={r['extra_methods']}")
        for fail in s["failures"][:10]:
            print(f"  shape_fail {fail}")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    sys.exit(main())
