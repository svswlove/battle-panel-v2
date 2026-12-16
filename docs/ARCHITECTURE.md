# panel-v2 项目架构宪法（ARCHITECTURE）

> **最高约束**：本文档是 `projects/panel-v2` 的绑定性架构宪法。所有人类开发者与 AI Agent 在新增代码、重构模块、接入数据源或扩展 UI 前，必须先遵守本文档；涉及 manifest 与上下文协议变更时，须同步修订 [CONTRACT.md](CONTRACT.md) 并升级 `CORE_VERSION`。

---

## 1. 项目北极星（Project North Star）

**「微内核 + 一切业务/数据源可插拔、可随时更换、便于维护、随意拆卸」**

- **零耦合拆卸**：禁用（`enabled: false`）或删除任意领域插件（`domain`）、行情/订阅提供者插件（`provider`）或壳级扩展插件（`extension`），均**不需要修改微内核（`app/core/`）或任何兄弟插件**。
- **数据源可热换**：行情与实时推送不是微内核的硬编码能力，而是声明 `kind: "provider"` 与 `provides: [...]` 的标准插件；切换数据源（如 `quotes_tdx` ↔ `quotes_mock` / `quotes_akshare` / `quotes_tushare`，或 `feed_qmt` ↔ 其他推送源）只涉及启用/禁用对应 provider 插件。
- **降级即安全**：任何 `provider` 缺失或不可用时，Core 自动退化至安全 `NullProvider`（返回 `None` / 空列表 / 空快照），绝不崩溃、不阻断宿主启动、不造假数据。

---

## 2. 严格四层架构（L0–L3）

```text
+-------------------------------------------------------------------+
| L1 Thin Shell (app/web/) — SLOTS ONLY                             |
| 导航 / 卡片生命周期 / 保活池 / 主题引擎 / 浮层栈 / 事件总线 / 标准插槽  |
+---------------------------------+---------------------------------+
                                  | HTTP (/api/p/<id>, /_plugins) & ESM
+---------------------------------v---------------------------------+
| L2 Replaceable Plugins (app/plugins/<id>/)                        |
|  [provider]  quotes_tdx, feed_qmt, ... (最先加载, 注册 *.provider) |
|  [domain]    sector, kline, amv, watchlist, paper, sim, ...       |
|  [extension] ai_assistant, real_ledger, ... (可选壳级插槽扩展)      |
+---------------------------------+---------------------------------+
                                  | 仅允许经 PluginContext + 钩子协议通信
+---------------------------------v---------------------------------+
| L0 Micro-Kernel (app/core/) — FROZEN                              |
| 宿主路由 / 插件发现与拓扑加载 / PluginContext 沙箱 / 钩子表 /         |
| 抽象 Provider 协议与 NullProvider / sim_clock 时间帷幕 /            |
| trade_clock / 主题注册表 / 守门引擎 (arch/theme/core_guard)         |
+-------------------------------------------------------------------+

+-------------------------------------------------------------------+
| L3 Offline Pipelines (tools/) — 完全离线解耦                       |
| 离线批计算 / 数据生成 / 性能基准 / 门禁脚本 (cutover_gate 等)        |
| 严禁被 app/ 在运行期反向 import                                     |
+-------------------------------------------------------------------+
```

### L0：微内核（`app/core/`）— FROZEN

- **职责边界**：
  - 宿主启动与路由挂载：`app/core/main.py`
  - 插件发现、manifest 校验、能力冲突检查与拓扑加载：`app/core/manifest.py`、`app/core/contract.py`
  - `PluginContext` 沙箱与受控 IO：`app/core/context.py`、`app/core/paths.py`、`app/core/_file_io.py`
  - 钩子注册表：`ctx.register_hook(...)` / `get_hook(...)`
  - 抽象 Provider 协议、回放门面与 `NullProvider`：`quotes`、`feed`、`live_quotes`、`amv_live`
  - Fail-Closed 时光机时间帷幕闸门：`app/core/sim_clock.py`
  - 统一交易日时钟：`app/core/trade_clock.py`
  - 主题包注册与校验：`app/core/themes.py`
  - 自动化守门引擎：`app/core/arch_guard.py`、`app/core/theme_guard.py`、`app/core/core_guard.py`
- **绝对禁止**：
  - 禁止在 `app/core/` 新增具体行情驱动实现（`eltdx` / `xtquant` 等应逐步下沉为 `kind: "provider"` 插件）。
  - 禁止写入具体领域 UI、AI 交互、交易/账本业务规则或一次性兼容补丁。
  - 所有核心生产文件受 `tools/core_freeze_baseline.json` 冻结行数上限保护（只缩不增）。

### L1：薄壳（`app/web/`）— SLOTS ONLY

- **职责边界**：
  - 顶部导航与路由分发：`app/web/shell_nav.js`、`app/web/shell.js`
  - 卡片挂载生命周期、保活池与自动刷新调度：`app/web/shell.js`
  - 主题引擎与共享 Token：`app/web/themes.css`、`app/web/themes/`、`app/web/shared/theme.js`
  - 浮层/弹窗栈、搜索与全局反馈：`app/web/shell_overlays.js`、`app/web/shell_search.js`、`app/web/shell_ctxmenu.js`、`app/web/shell_feedback.js`
  - 标准化插件 UI 插槽：`main | banner | drawer | overlay | modal`
- **绝对禁止**：
  - 禁止将具体业务页面的渲染、业务状态或业务表单焊死在 `app/web/shell*.js` 或 `app/web/shared/` 中。
  - `app/web/shell*.js`、`shell*.css`、`shared/*` 同属冻结面，受 `core_freeze_guard` 约束。

### L2：可替换插件（`app/plugins/<id>/`）

所有插件必须在 `plugin.json` 中显式声明 `kind`，仅允许以下三种类型：

1. **`kind: "provider"`（可替换数据源/行情/推送驱动）**
   - 典型示例：`quotes_tdx`、`feed_qmt`，或未来可无缝替换的 `quotes_akshare`、`quotes_tushare`、`quotes_mock`。
   - 必须在 `plugin.json` 中声明 `provides: [...]`（允许值：`quotes`、`quotes_ex`、`quotes_f10`、`live_quotes`、`feed`、`amv_live`）。
   - 在 `resolve_plugin_order()` 中**严格先于** `domain` / `extension` 插件加载，通过 `ctx.register_hook(...)` 注册驱动实现。
   - 导入底层第三方/环境 SDK 必须通过 `ctx.import_provider_sdk(module_name)`，严禁篡改 `sys.path`（R2 零豁免）。
   - 依然完整受 Core 的 Fail-Closed 时光机回放帷幕、禁止写生产 `data/panel/` 与 R1–R5 静态沙箱约束。
2. **`kind: "domain"`（自包含业务域模块）**
   - 典型示例：`sector`、`kline`、`amv`、`watchlist`、`paper`、`sim`、`thermometer`、`valuation`、`daxiao` 等。
   - **零豁免**遵守 R1–R6 静态沙箱约束：禁止直导 `app.core.*`（仅允许 `contract`/`paths`）、禁止跨插件 import、禁止直连 DB、禁止直导行情库、禁止私写生产路径。
3. **`kind: "extension"`（可选壳级 UI 扩展）**
   - 典型示例：`ai_assistant`、`real_ledger` 等。
   - 挂载至壳标准插槽（`banner | drawer | overlay | modal`）或受控根路由，可随时禁用或删除而不影响微内核与其他域插件。

### L3：离线管线（`tools/`）

- 职责：离线批处理计算、数据生成、性能基准、一致性校验与上线门禁（`tools/cutover_gate.py`、`tools/shadow_check.py`、`tools/ops_runner.py` 等）。
- 隔离边界：`app/` 运行期代码**严禁**反向 `import tools.*`。

---

## 3. “新代码该放哪里？”决策树

| 场景 / 需求 | 目标位置 | 约束与前置动作 |
|---|---|---|
| 新增业务页面 / 新指标看板 | `app/plugins/<id>/`（`kind: "domain"`） | 按域建目录；零豁免遵守 R1–R6 与 `themes/SPEC.md` 8 条硬约束；补齐 `tests/` 与 `docs/PLUGIN_INDEX.md` |
| 新增全局抽屉 / 横幅 / 浮层工具（如 AI 助手、实盘账本） | `app/plugins/<id>/`（`kind: "extension"`） | 挂载至壳标准插槽（`banner \| drawer \| overlay \| modal`）；严禁把业务 UI 焊死在 `app/web/shell*.js` |
| 新增或替换行情 / 实时推送 / F10 / 扩展数据源 | `app/plugins/<id>/`（`kind: "provider"`） | 在 `plugin.json` 声明 `provides: [...]`；经 `ctx.import_provider_sdk()` 导 SDK，经 `ctx.register_hook()` 注册；确保无重复启用能力冲突 |
| 跨插件复用的纯函数计算辅助（零 IO / 零行情） | `app/shared/`（或登记 `paths.READABLE_LIB` 口径库） | 必须纯函数、import 期零副作用；不连库、不发网、不写文件 |
| 离线批处理 / 盘后脚本 / 校验门禁 / 基准脚本 | `tools/` | 独立 CLI 运行，不常驻后台；严禁被 `app/` 运行期 import |
| 核心协议 / Manifest 字段 / `PluginContext` 能力变更 | 先改 `docs/CONTRACT.md` + 升 `CORE_VERSION`，再改 `app/core/` | 仅 core owner 可操作；须先审慎论证为何不能做在插件层，并同步更新契约测试与守门基线 |

---

## 4. 六大硬反模式与自动化守门映射

| # | 硬反模式（严禁行为） | 自动化守门引擎 | 基线文件与执行入口 |
|---|---|---|---|
| 1 | **核心/薄壳膨胀**：在 `app/core/` 或 `app/web/shell*` / `app/web/shared/*` 新增未登记文件或堆积业务代码 | `core_freeze_guard` | `app/core/core_guard.py` + `tools/core_freeze_baseline.json` + `app/tests/test_core_freeze_guard.py` |
| 2 | **巨无霸单文件**：`app/` 或 `tools/` 下生产 `.py`/`.js`/`.mjs` 文件超过 600 行（或既有超限文件继续增长） | `file_budget_guard` | `app/core/core_guard.py` + `tools/file_budget_baseline.json` + `app/tests/test_core_freeze_guard.py` |
| 3 | **插件测试耦合宿主**：在 `app/plugins/*/tests/*.py` 中新增 `create_app(` 拉起全量宿主导致单测变慢 | `test_isolation_guard` | `app/core/core_guard.py` + `tools/test_isolation_baseline.json` + `app/tests/test_core_freeze_guard.py` |
| 4 | **沙箱越界（R1–R6）**：插件导核心内部/兄弟插件、改 `sys.path`、直连 DB、私写 `data/panel/`、非授权直调行情/网络库 | `arch_guard` | `app/core/arch_guard.py` + `tools/arch_guard_baseline.json`（**恒为 `[]`**）+ `app/tests/test_arch_guard.py` |
| 5 | **主题与 UI 违规**：前端硬编码裸 `#hex`/`rgba()`、自定义滚动条、硬编码过渡时间、按主题名分支或越级 `z-index` | `theme_guard` | `app/core/theme_guard.py` + `tools/theme_guard_baseline.json` + `app/tests/test_theme_guard.py` + `themes/tools/validate_theme.py --all --strict` |
| 6 | **破坏基线路由或生产写闸门**：删除/破坏冻结 `/api/*` 契约、插件代码出现写盘/写库/非授权网络调用 | `cutover_gate` | `tools/cutover_gate.py` + `docs/baseline/*` + `tools/shadow_check.py` |

---

## 5. 三层测试金字塔（T0 / T1 / T2）

| 层级 | 时延目标 | 覆盖范围与命令 | 适用时机 |
|---|---|---|---|
| **T0** | **< 5s** | 单插件隔离测试（**零 `create_app()`**，仅测插件 Router 与纯函数）：<br>`python -m pytest app/plugins/<id>/tests -q` | 日常开发单插件时每次保存/修改后 |
| **T1** | **< 20s** | 宪法、架构、契约与主题全套守门：<br>`python themes/tools/validate_theme.py --all --strict`<br>`python -m pytest app/tests/test_core_freeze_guard.py app/tests/test_arch_guard.py app/tests/test_contract.py app/tests/test_contract_v2.py app/tests/test_mount_contract.py app/tests/test_theme_guard.py app/tests/test_theme_packs.py -q` | 每次提交前、跨文件改动或改核心/壳/manifest 时 |
| **T2** | **< 60s（目标）** | 全量回归 + 前端 Node 单测 + 活体门禁：<br>`python -m pytest app tools -q`<br>`node --test app/tests/js/*.test.mjs`<br>`python tools\cutover_gate.py` | 阶段验收、合入主干或切换运行实例前 |

---

## 6. 双向棘轮纪律（Ratchet Discipline）

仓库中所有 `tools/*_baseline.json` 文件均为**只缩不增（shrink-only）的历史债务天花板**，而非豁免许可证：

- `tools/core_freeze_baseline.json`：锁定 `app/core/*.py` 与 `app/web/{shell*,shared/*}` 的文件清单与最大行数。
- `tools/file_budget_baseline.json`：锁定 `app/` 与 `tools/` 中超过 600 行的存量生产文件上限。
- `tools/test_isolation_baseline.json`：锁定 `app/plugins/*/tests/*.py` 中存量 `create_app(` 出现次数上限。
- `tools/arch_guard_baseline.json`：**必须恒为 `[]`**，零容忍任何静态沙箱违规。
- `tools/theme_guard_baseline.json`：仅允许存量旧插件逐步清零，新插件与已对齐插件零豁免。

**双向棘轮铁律**：
1. **向上即失败**：任何新增违规、新增超限文件或存量指标增长（`actual > max`），守门测试立即失败并阻断提交。
2. **向下必收紧**：当某项历史债务被修复（文件删除、行数降至 ≤ 600、`create_app(` 降至 0）时，守门会反向报错提示**必须同步收紧基线**（例如运行 `python -m app.core.core_guard --write-baseline`），防止陈旧基线变成“僵尸额度”被后续改动重新填满。
