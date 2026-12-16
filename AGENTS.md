# panel-v2 协作规则（给人类与子 Agent）

> **最高架构约束**：先读 **`docs/ARCHITECTURE.md`**（项目架构宪法：微内核冻结、4 层边界、决策树、6 大反模式与双向棘轮纪律）。

本文件只写“不会变”的边界；具体任务、接口细节看 `docs/CONTRACT.md` 和对应插件 README/测试。
AI-Agent 快速定位与拆装导航：宪法看 `docs/ARCHITECTURE.md`，总览看 `docs/PROJECT_MAP.md`，全量插件表看 `docs/PLUGIN_INDEX.md`，插件启用/拆卸/新增与 Provider 替换清单看 `docs/DISASSEMBLY_GUIDE.md`。
团队通用协作规则、禁自建 `.bak` 副本及改动登记（`OH-Works/文件修改日志/{YYYY-MM-DD}.md`）见上层 `OH-WorkSpace/AGENTS.md`。

## 1. 目录所有权

- `app/core/`：**FROZEN（微内核冻结）**，只由 core owner 改，受 `tools/core_freeze_baseline.json` 双向棘轮守门。任何 manifest 契约变更必须先改 `docs/CONTRACT.md` 并升 `CORE_VERSION`。
- `app/plugins/<id>/`：一个插件一个 owner（`domain` / `provider` / `extension`）；owner 只改自己的目录与自己的 `docs/<id>_contract.md`。
- `themes/`：独立主题子项目（规范 `themes/SPEC.md`、JSON Schema、内置/社区主题包、校验与打包 CLI），严禁 `import app.*`，保持未来可独立拆仓。
- `docs/`：任务相关文档可改；不要覆盖别人的报告，新增文件用清晰前缀。
- `data/panel_v2/`：插件输出，随项目走；不得写生产 `data/panel/`。
- `projects/panel-v2/` 外部：旧 8800 / 8002 / 8801 一行不动。

## 2. 数据规则

- 插件只通过 `ctx.db_read()` / `ctx.panel_json()` / `ctx.json_read()` / `ctx.lib()` 访问数据与口径；禁止 `sqlite3.connect`、`open(...,'w')`、`json.dump` 写生产。口径库必须登记 `paths.READABLE_LIB` 且 import 期无副作用。
- 一个指标一个 owner：AMV / regime / position_cap 归 `amv`；K 线归 `kline`；作战表归 `battle_plan`。别的插件只读，不重算。
- 生产 JSON 只读白名单在 `app/core/paths.py::READABLE_PANEL`；新增名字要同时改 manifest 的 `data.panel`。

## 3. 改动面

- 先写“改动面”：要改哪些文件、为什么、怎么验收。
- 超过 3 个模块或跨插件，拆子任务，不混在一个提交里。
- 旧代码不推倒重写；用“新插件 + 旧路径保留 + shadow”的方式迁移。
- 不新建常驻服务/计划任务；需要定时就用前台 `--loop` 或外部调度器。

## 4. 主题规范与新页面合规契约（新建即合规）

- 所有新页面与已对齐插件（`daxiao`、`valuation`、`news` 及任何新增插件）**零豁免**，必须遵守 `themes/SPEC.md` 8 条硬约束（由 `app/tests/test_theme_guard.py` 强制守门）：
  1. 零裸 `#hex` / `rgb()` / `rgba()` / `hsl()`（半透明混色一律用 `color-mix(in srgb, var(--token) N%, transparent)`）；
  2. 严守 A 股红涨绿跌（`--up` / `--down`）与正文 WCAG AA >= 4.5:1 对比度；
  3. 不私自覆写 `::-webkit-scrollbar`（统一继承壳的 `--sb-*` 滚动条 token）；
  4. 交互过渡时长使用 `var(--fx-fast)` / `var(--fx-base)` 与 `var(--ease-*)`，不硬编码非零 `ms/s`；
  5. 不按具体主题名分支（`dark`/`light`/`eyecare`），只读 `data-theme-base` 或计算后的 CSS token；
  6. 仅引用 `app/web/themes.css` / `themes/schema/tokens.catalog.json` 或本插件内定义的 CSS 变量；
  7. 含 Canvas / 图表绘制的插件必须订阅主题切换（`subscribeTheme()` / `panel:theme-change`）并在 `unmount()` 清理；
  8. 卡片内部 `z-index <= 200`（高层浮层使用 `var(--z-*)`），所有按钮/操作需有 `:focus-visible`、`:active` 按压反馈与 `panel:toast` 状态提示。

## 5. 测试与提交（T0 / T1 / T2 三层金字塔）

```powershell
cd <panel-v2>

# T0 (<5s): 单插件快速闭环（零 create_app()）
python -m pytest app/plugins/<id>/tests -q

# T1 (<20s): 宪法 / 架构 / 契约 / 主题全套守门
python themes/tools/validate_theme.py --all --strict
python -m pytest app/tests/test_core_freeze_guard.py app/tests/test_arch_guard.py app/tests/test_contract.py app/tests/test_contract_v2.py app/tests/test_mount_contract.py app/tests/test_theme_guard.py app/tests/test_theme_packs.py -q

# T2 (<60s 目标): 全量回归 + 前端 Node 单测 + 活体门禁
python -m pytest app tools -q
node --test app/tests/js/*.test.mjs
python tools\shadow_check.py --once
python tools\cutover_gate.py
```

- 改单插件必跑 **T0 + T1**；改 `app/core/` 或壳层必跑 **T1 + T2**。
- `tools/*_baseline.json`（含 `core_freeze_baseline.json`、`file_budget_baseline.json`、`test_isolation_baseline.json`）遵循双向棘轮：只缩不增，清零债务后须同步运行 `python -m app.core.core_guard --write-baseline` 收紧。
- 每个提交只包含一个域；提交信息用 `feat(panel-v2): ...` / `fix(panel-v2): ...`。
- 不提交 `data/`、`__pycache__`、`.pytest_cache`、密钥。
