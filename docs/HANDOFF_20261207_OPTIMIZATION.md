# panel-v2 2026-12-07 全轮重构优化与清理交接单

> **交接对象**：后续接入 `projects/panel-v2` 的任何人类开发者或 Agent。  
> **当前分支与基线**：`main`（截至 `d8b1744`，紧随本交接单提交），`:8810` 在线服务已重启并全绿通过 `cutover_gate.py`。

---

## 1. 交接概览（今晚三阶段成果）

2026-12-07 16:07–21:20 共完成三阶段优化、清理、模块拆分与运行期修补，总计 **40 个提交**（`36ef3dd~1..d8b1744`），变更 **293 个文件**（`+35,369 / -52,367` 行，净精简约 1.7 万行）：

| 阶段 | 提交范围 | 数量 | 核心内容 |
|---|---|---|---|
| **第一阶段（性能 / 安全 / 并发）** | `36ef3dd..13a0ced` | 11 | core `orjson` stat 缓存、SQLite PRAGMA/索引下推与线程锁、纸盘撮合边界修复、SVG/HTML/XSS/CSRF 加固、清理 8 个退役旧脚本 |
| **第二阶段（共享层 / 大文件拆分 / 导航）** | `3588bc9..c312562` | 14 | 新增 `app/shared/`（后端公共包）与 `/web/shared/*`（前端共享模块），拆解超 700 行后端/壳/前端单文件，建齐 `PROJECT_MAP` / `PLUGIN_INDEX` / `DISASSEMBLY_GUIDE` |
| **第三阶段（退场 / 兼容收口 / 前端全拆 <=600L）** | `d8f8317..f2bd8be` | 10 | 退役 `state_tree` / `kline overlay` 兜底 / 旧 `review_chart` 链 / `intraday` 死函数，`score`/`emotion` 转纯后端，`root_routes` 清理 41 条冗余根路由，剩余 11 个 `>700L` 前端 JS 全拆至 `<=600L`（152 文件 `+7,129 / -19,454`） |
| **强刷缺陷排查 + 永久回归守卫** | `7d42969..d8b1744` | 5 | 全 13 页签浏览器巡检 + 修复 4 处拆分遗留 `export`/闭包引用缺陷（`review`、`alert`、`thermometer`、`intraday`），在 `app/tests/test_fe_esm_syntax.py` 落地全仓 V8 ESM `link()` 与词法作用域扫描 |

---

## 2. 代码结构与接口变化（接手必看）

### 2.1 插件清单与状态变化（`20 -> 19`）
- **退役移除**：`app/plugins/state_tree/` 与 `amv_state_tree.py` 已整建制移除。
- **转为纯后端接口插件**：`score` 与 `emotion` 已剥离隐藏独立前端卡片，`frontend.js` 移除，保留后端路由（`emotion` 供 `thermometer` 消费 `/api/p/emotion/payload`；`score` 供 `sector` 消费 `/api/p/score/map`）。
- **100% 原封保留**：`app/plugins/news/` 未作任何修改，留待主人后续开展新闻分类与星级重做。

### 2.2 已退役链条与兼容路由收口
- **K 线（`kline`）**：退役闲置自绘兜底 `frontend/overlay.js` 及 5 个独占子模块；**保留** `frontend/legacy/`、`frontend/vendor/`、`frontend/legacy_modal.js`（生产主弹窗，已同步 `?v=0.9.68`）。
- **复盘（`review`）**：退役旧交互图表链（`vendor/review_chart.js`、`review_chart.py`、`chart_{assemble,books,md}.py`、`/api/review_chart.json`）；前端仅留 **纸面 / 文档 / 六格** 3 视图。
- **`root_routes.py` 兼容层**：仅 `dashboard`、`kline`、`sector`、`watchlist` 4 个插件保留必要旧根路由兼容；其余 `alert`、`amv`、`thermometer` 等 41 条退役/内迁根路由已统一登记在 `tools/shadow_check.py::DECLARED_RETIRED_ROUTES` 及 `docs/baseline/README.md`（内部前端调用同步迁至 `/api/p/<id>/...`）。`docs/baseline/*_20261202.*` 原档只读未动。

### 2.3 代码规模与模块分布基线
- **Python（`app/` 活跃源码，不含 `tests/`）**：**0 个文件 `> 700L`**（全库最大为 `app/core/main.py` 677L、`app/core/feed.py` 640L、`app/plugins/news/backend.py` 635L）。
- **JavaScript（`app/` 生产源码，不含 `legacy/`、`vendor/`、`tests/`）**：共 **102** 个文件，**0 个文件 `> 700L`**（全库最大为 `kline/frontend/marks.js` 661L）。第三阶段新拆分模块（`shell`、`v2_note`、`v2_notes_panel`、`kline`、`intraday`、`sector`、`valuation`）全部 **`<= 600L`**：
  - `app/web/`：`shell.js` + `shell_{caliber,ctxmenu,feedback,nav,overlays,search,status,theme}.js`；`v2_note.js` + `v2_note_dom.js`；`v2_notes_panel.js` + `v2_notes_panel_view.js`
  - `kline/frontend/`：新增 `canvas.js`、`compare_{model,render,bind}.js`、`legacy_panels.js`
  - `intraday/frontend/`：新增 `evo_{calc,render}.js`、`indexgrid_calc.js`
  - `sector/frontend/`：新增 `board_ui.js`、`detail_render.js`
  - `valuation/frontend/`：新增 `skin.js`

### 2.4 新增永久回归防线（`app/tests/test_fe_esm_syntax.py`）
- `test_all_prod_js_files_parse_and_link_as_esm`：使用 Node `--experimental-vm-modules` 的 `vm.SourceTextModule.link()` 验证全仓 102 个生产 `.js` 模块的实际路径解析与具名导入/导出链接（拦截如 `review/frontend/views.js` 漏写 `export` 导致的 `SyntaxError`）。
- `test_all_prod_js_files_have_no_undeclared_identifiers`：对全仓 102 个生产 `.js` 执行词法作用域检查（拦截拆文件时漏传 `div`、`wrap`、`hint`、`SESS_LOADING` 等外部闭包变量造成的运行期 `ReferenceError`）。

---

## 3. 红线与勿碰边界

1. **`app/plugins/news/`**：未完成重做立项前**严禁顺手重构**。
2. **`app/plugins/kline/frontend/legacy/*` 与 `vendor/*`**：生产 K 线弹窗正在使用，LCv5 正式替换前不得改动/删改。
3. **`app/plugins/review/frontend/vendor/`**：保留空目录占位约定，不随意改动。
4. **`docs/baseline/*_20261202.*`**：冻结基准，永远只读。新增或退役根路由必须先确认边界并登记在 `tools/shadow_check.py` 与 `docs/baseline/README.md`。
5. **`tools/arch_guard_baseline.json`**：`"entries"` 必须保持为 `[]`，禁止把新违规加进白名单。
6. **前端风格与测试约束**：
   - 卡片 CSS/JS 禁止硬编码 `#hex` 色值（`sector`/`amv`/`kline`/`ops` 亦禁自拼 `rgba()`），一律走 `app/web/themes.css` token；
   - `kline/frontend/` 内部相对导入须保持统一 `?v=0.9.68` 查询串防缓存错位；
   - 被 Node 单测直接导入的模块（如 `daxiao`、`intraday`、`thermometer`）须使用相对 ESM 路径，不可使用 `/web/shared/...` 根路径前缀。

---

## 4. 最终验收记录（收工基线）

- **全量 Cutover Gate（2026-12-07 22:02:12）**：`python tools\cutover_gate.py` → **`PASS`（215.7s）**，详情见 [cutover_gate_latest.md](cutover_gate_latest.md)：
  - `8810 /api/health`：`HTTP 200 ok=True`
  - `全部插件健康`：`HTTP 200 n=19 bad=[]`
  - `8810 路由与顶层结构基线`：`PASS`（`routes=161/180 methods=166/185 shapes_ok=77+2 skipped=9 retired_skipped=32 fails=0 extras=16 declared_new=22 declared_retired=41`）
  - `AMV 快照 文件↔端点` / `退役路由清理 & 只读防线` / `插件无写代码 (191 files)` / `kline 边界声明 (last=20261207)`：全 `PASS`
  - `pytest 全套`：**`2187 passed, 6 skipped in 209.28s`**
- **Node 单测**：`node --test app/tests/js/*.test.mjs` 全过（`shared_utils.test.mjs OK`、`v2_notes_panel.test.mjs PASS 19/19`）；`node app/plugins/kline/tests/js/kcmp.test.mjs` **24 项全过**。
- **实机浏览器强刷验证（`http://127.0.0.1:8810/`）**：全 13 个导航页签（含修后强刷复测 `预警`、`复盘` 纸面/文档/六格 3 视图、`情绪温度计`、`盘中`）及 K 线弹窗均渲染正常，控制台 0 报错、HTTP >=400 为 0。

---

## 5. 后续可选优化项（按需立项，当前无需再做）

1. **`news` 模块重做**（既定后续任务）：按主人后续规划进行新闻分类与星级重做。
2. **LCv5 替换 K 线旧弹窗**：待 `OH-Works/方案-LCv5替换生产K线弹窗-v1.md` 推进时，再统一替换并下线 `kline/frontend/{legacy,vendor}` 及保留根路由兼容。
3. **离线工具脚本拆分（低优先级）**：`app/` 下已无大文件；若未来需要重改 `tools/` 离线构建器（如 `tools/shadow_check.py` 1781L、`tools/daxiao/jzz_build.py` 1556L、`tools/review/review_six_build.py` 1046L），可按“改动即顺手拆”原则推进，无需专门停工重拆。
4. **文档微调（可选，零功能影响）**：`app/core/{main,paths}.py`、`review/{mdchart,render,review_six}.py` 等少量历史注释里仍出现 `review_chart` / `state_tree` 字样用于说明背景/边界，已核实无运行期引用，按需随改即清即可。

---

## 6. 快速入口与必跑验收命令

- **架构总览**：[PROJECT_MAP.md](PROJECT_MAP.md)
- **插件全表（19 个）**：[PLUGIN_INDEX.md](PLUGIN_INDEX.md)
- **增删/拆装清单**：[DISASSEMBLY_GUIDE.md](DISASSEMBLY_GUIDE.md)
- **接口与基线说明**：[baseline/README.md](baseline/README.md)

修改代码后提交前必跑：
```powershell
cd c:\Users\65442\Desktop\OH-WorkSpace\projects\panel-v2
node --test app/tests/js/*.test.mjs
node app/plugins/kline/tests/js/kcmp.test.mjs
python -m pytest app tools -q
# 若改了后端/manifest/route，重启 :8810 后跑：
python tools\cutover_gate.py
```

---

## 7. 独立复核注记（2026-12-08 00:0x，01）

本章由接入方 01 在接手时独立复跑，不是执行方自报。结论：**交接单正文数据属实，全量验收可在本机复现**。

### 7.1 复跑结果（逐项对齐第 4 节）

| 项 | 命令 | 实测 |
|---|---|---|
| pytest 全套 | `python -m pytest app tools -q` | **2187 passed, 6 skipped**（225.5s） |
| 全量门禁 | `python tools\cutover_gate.py` | **PASS** 227.0s，7 项全 OK |
| Node 单测 | `node --test app/tests/js/*.test.mjs` | 2 文件全过（shared_utils / v2_notes_panel 19/19） |
| K 线对照单测 | `node app/plugins/kline/tests/js/kcmp.test.mjs` | 24 项全过 |
| 页面巡检 | 浏览器逐点 13 个页签 | 0 控制台错误、0 失败请求；复盘 3 视图均渲染出内容 |
| 前端接口连通 | 静态扫 61 条 `/api/...` 字面量逐个 GET | 全部有主（200 或 405），无 404 断链 |
| 代码规模 | `app/` 排除 tests | Python 最大 677L、JS 最大 661L（102 个），0 个 >700L |
| 架构守门 | `tools/arch_guard_baseline.json` | `"entries": []` |

耗时差异（227.0s vs 215.7s）与 2187 条一致，差异来自机器负载，不影响结论。

### 7.2 口径澄清：`DECLARED_RETIRED_ROUTES` 不等于地址失效

`DECLARED_RETIRED_ROUTES`（`tools/shadow_check.py`）登记的是**显式路由表注销**，不是"该 URL 访问不到"。`/api/{name}.json` 通配路由（白名单 = `core.paths.READABLE_PANEL`）仍会为同名文件提供服务：

- **仍返回 200**（通配兜底）：`dashboard.json`、`alert_todo.json`、`battle_plan.json`、`positions.json`、`real_positions.json`、`watchlist.json`、`watchlist_quotes.json`、`amv_live.json`、`all_a_latest.json`
- **实测 404**（不在白名单或已整链退役）：`alert_plan.json`、`amv_research.json`、`breadth_880.json`、`sector_track.json`、`kline_sparks`、`review_chart.json`

对 200 的那一批，是"不再由显式路由注册、改由通配统一提供"，向后兼容仍在；不要按"已下线"理解并据此删改通配白名单。

### 7.3 外部消费者断链核验（无活体依赖断裂）

`panel-v2` 之外、实际会调 8810 的活体消费者逐条核对，均未被本次退役打断：

- `engine/executor/watchdog.py` → `/api/health`（未退役）
- `engine/executor/alert_exits.py` → `/api/notify/enqueue`（未退役）
- `engine/executor/alert_kernel.py` → `/api/p/alert/alert/write`（未退役）
- `engine/tools/export_concept_page.py` → `/api/concept.json`（实测 200）

`OH-Works/01-activity/` 下若干历史证据脚本仍写旧根路径（如 `/api/amv_research.json`），属一次性历史件，重跑会 404，不影响生产。

### 7.4 需要知会主人的行为变化

`25ebdd0` **不是纯搬移**，含 6 处纸盘行为修复（附 `app/plugins/paper/tests/test_paper_hardening.py` 111 行测试）：小额单部分成交不再超量、买入手续费写入成交流水、补尾成交成本价改为 VWAP、跨实例单号不再撞车、涨跌停封死不假成交、OCO 只在下单成功时撤同组腿。

影响范围：**新成交**的手续费与成本价口径；历史成交不重算。胜率/盈亏统计源由此可能与旧数据在口径上存在差异。
