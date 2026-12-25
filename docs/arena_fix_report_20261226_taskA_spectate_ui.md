# Task A 回执：全景观战 HUD 与桌宠交互升级（2026-12-26）

- **目标代码库**：`C:\Users\65442\Desktop\OH-WorkSpace\projects\panel-v2`
- **提交信息**：`feat(panel-v2): upgrade spectate per-pet cards, bubbles, holdings pill and stable hud`（仅本地提交，未 `git push`、未打 tag）
- **生效方式**：纯前端 ES Module 静态资源（`:8810` 直读磁盘下发，`cache-control: no-cache`），刷新前端页面即刻生效，无需重启 `:8810` / `:8819`。

---

## 1. 契约落地对照（A-1 ～ A-4）

### A-1｜右上角播报卡：按宠固定一席 + 同宠动态合并 + 增量 DOM 防闪烁
- **新建 `app/plugins/agent_arena/frontend/spectate_slot_cards.js`（437 行）** 并接入 `spectate_overlay.js`：
  1. **每宠固定一席**：「📡 全场播报」按活跃参战 `agent_id` 分配独立席位槽（每宠最多 1 张聚合卡，按该宠最新事件时间新→旧排序；无 `agent_id` / `system` 系统级播报以 `__sys__:` 独立槽位并存）；「仅当前」模式仅展示当前跟随席位卡与系统播报。
  2. **同单合并与关键交易防顶**：
     - 同宠同单（同 `order_id`，或无 `order_id` 时同交易日、同标的、同买卖方向、股数不冲突且 `0 <= fillMins - subMins <= 60m` 的 `ORDER_SUBMIT` → `ORDER_FILL`）原地升级合成为 1 条：标题展示最新成交状态与成交均价（如 `买入成交 @ ¥115.50`），正文完整保留拍板时的 `thought` / `thesis` 理由与 `1R止损`，并通过 `mergedFillMemory` 保证委托气泡先到期时成交卡仍保持拍板理由与 `1R止损` 不丢失。
     - 同宠短时间多条动态并存时，主区优先保留最新关键交易不被后续普通「盘中侦查」秒顶，底部渲染 `▾ 另有 N 条近期动态` 按钮，点击就地展开/收起紧凑近期动态列表。
  3. **零闪烁增量 DOM 更新**：以 `data-sp-pet-slot="${slotKey}"` 键值就地复用 DOM 节点；入场动画 `aaSpPopIn` 仅绑定于首次挂载的 `.aa-sp-bub.is-enter` 并在动画结束/后续更新时剥离，内容刷新仅触发 `.is-updated` 轻量边框与左侧色条过渡反馈，彻底消除整块重写 `innerHTML` 导致的重播闪烁。

### A-2｜桌宠头顶双层气泡：横向加宽 + 提升上一条气泡可读性
- **`spectate_overlay_view.js` + `spectate_multi_bubbles.js`**：
  1. `.aa-sp-overhead-slot` 与 `.aa-sp-overhead` 横向放宽至 `min-width: 168px; max-width: clamp(220px, 20vw, 268px)`，最新气泡字号提升至 `0.72rem`（同行 `0.7rem`），实心混色底板 `color-mix(in srgb, var(--card) 96%, var(--bg))` 配 `1.5px` 主色/涨跌语义高亮边框。
  2. 上一条气泡 `.aa-sp-overhead.is-prev` 去除 `scale(.9)` 与 `saturate(.7)`，改用高不透明次级实心底板 `color-mix(in srgb, var(--card2) 94%, var(--bg))`、`opacity: 0.9`（`>= 0.85`）、字号 `0.67rem`（`>= 0.66rem`）、柔和 `1px` 次级边框，并将文本截断从 18 字放宽至 **32 字**（`PREV_OVERHEAD_MAX_CHARS = 32`）。

### A-3｜桌宠脚底持仓与当前盈亏：无代码渐进式折叠微胶囊
- **新建 `app/plugins/agent_arena/frontend/spectate_holdings_pill.js`（139 行）** 并接入 `spectate_fighters.js`：
  1. 在 `.aa-sp-f-meta` 下方挂载 `.aa-sp-hold-slot`（保留 `children[1]` `.aa-sp-body-slot` 作为右键详情卡锚点不变）；`stripStockCodeFromName()` 彻底剔除括号代码、`600519.SH`/`300308.SZ`/`920493.BJ` 等 6 位代码及交易所后缀（胶囊与展开列表可见文本零代码泄漏）。
  2. 空仓时 `hidden = true` 不渲染；持仓 1 只显示 `股票简称 +2.4%`；持仓 ≥2 只按市值挑出头号重仓股显示 `股票简称 +2.4% · 等N只 ▾`（近底边自动向上弹出 `.is-upward` 防视口裁切）。
  3. 在 `pointerdown` 与 `click` 拦截事件冒泡，点击胶囊不误触拖拽或切换观战视角；展开列表每行展示 `股票简称 + 仓位占比% + 盈亏%`，点击任意行触发 `onOpenKline` 联动回放 K 线，点击外部、按 `Escape` 或再次点击胶囊自动收起；右键原详情卡能力完整保留。

### A-4｜顶栏推进定高修复 + 左上角徽章防穿模 + 盯盘避让与时钟统一
- **`spectate_overlay_view.js` + `spectate_overlay.js` + `spectate_fighters.js`**：
  1. `html[data-aa-spectate="1"] .sim-hud:not([hidden])` 锁定 `height: 44px; min-height: 44px; max-height: 44px; flex-wrap: nowrap`，`.aa-sp-hud-mid` 同步 `flex-wrap: nowrap`；演进目标时间融入定宽时间槽 `.aa-sp-hm-slot`（`width: calc(12.6ch + 16px)`，`tabular-nums`），静止与补帧推进期零宽度/高度跳变、零数字裁切。
  2. 左上角 `.sim-hud-badge` 精简为 `🎥 实况观战`（当前跟随席位名移入 `title` 悬浮提示），配合 `.sim-hud-meta` / `.sim-hud-tier` 单行省略保护，彻底消除文字重叠穿模。
  3. 多宠脚底时钟统一由 `formatSpectateFighterClock()` 格式化：全场同日且进度差 `< 30m` 时统一简洁显示 `HH:MM`；出现跨日或进度滞后/领先 `>= 30m` 时全场统一显示 `D{day} HH:MM`（消除一只带 `D1` 一只裸时间的不一致）。
  4. 按住 `Alt` 键时 `.aa-sp-fighters-layer.is-alt-peek` 半透明（`opacity: 0.24`）且 `pointer-events: none` 穿透查看底层分时/K 线读数，并在窗口 `blur`、`visibilitychange` 及无 `Alt` 的 `pointermove` 时自动自愈复原；顶栏 `⋯` 菜单新增「🐾 桌宠贴底归位」按钮一键将全场参战桌宠重排回底部安全区。

---

## 2. 改动/新建文件与行数红线核查（全部 ≤ 600 行，主题守门 0 违规）

| 文件路径 | 操作 | 行数 | 备注 |
|---|---|---:|---|
| `app/plugins/agent_arena/frontend/spectate_overlay.js` | 修改 | 585 | 接入分席卡片控制器、精简顶栏徽章、贴底归位动作 |
| `app/plugins/agent_arena/frontend/spectate_overlay_view.js` | 修改 | 367 | 单行定高 HUD、定宽时间槽、加宽气泡、持仓微胶囊与穿透样式 |
| `app/plugins/agent_arena/frontend/spectate_fighters.js` | 修改 | 529 | 脚底持仓槽与防冒泡隔离、多宠统一时钟、Alt 穿透与一键贴底 |
| `app/plugins/agent_arena/frontend/spectate_multi_bubbles.js` | 修改 | 174 | 上一条头顶气泡放宽至 32 字截断，当前气泡放宽至 56/36 字 |
| `app/plugins/agent_arena/frontend/spectate_slot_cards.js` | 新建 | 437 | 按宠分席槽位、同单委托→成交合成与到期记忆、增量 DOM 更新 |
| `app/plugins/agent_arena/frontend/spectate_holdings_pill.js` | 新建 | 139 | 无代码股票简称清洗、重仓排序、渐进式持仓胶囊与统一时钟计算 |
| `app/tests/js/agent_arena_spectate.test.mjs` | 修改 | 981 | 对齐分席聚合卡与精简徽章断言，补充增量 DOM 复用校验 |
| `app/tests/js/agent_arena_multi_bubbles.test.mjs` | 修改 | 228 | 新增 A-2 32 字截断与宽度/次级实心底板 CSS 契约断言 |
| `app/tests/js/agent_arena_spectate_slots.test.mjs` | 新建 | 491 | A-1～A-4 全契约专项单测（同单合并、防闪烁、零代码胶囊、定高与避让） |
| `docs/arena_fix_report_20261226_taskA_spectate_ui.md` | 新建 | — | 本回执文档 |

---

## 3. 验证与盲审记录

- **前端 Node 单测**：`node --test app/tests/js/*.test.mjs` → **128 pass, 0 fail**。
- **主题与前端静态门禁**：
  - `python themes/tools/validate_theme.py --all --strict` → **6/6 PASS**；
  - `pytest app/tests/test_theme_guard.py app/tests/test_fe_esm_syntax.py app/tests/test_arch_guard.py app/tests/test_fe_motion_shield.py` → **全部 PASS**（零裸色、零非法硬编码过渡、`z-index <= 200`、零未声明标识符）；
  - `pytest app/plugins/agent_arena/tests` → **60 passed**。
- **独立盲审（HANA 嗅嗅 `sess_0my3abypy_c25f0e9e5f456c76c17e`）**：首轮检出 3 项边界细节（无 `order_id` 时跨分钟同单合并、空 `thought` 仅传 `thesis` 的理由保留、`.aa-sp-hm-slot` 在 `border-box` 下的内边距余量），均已在白名单内闭环修复并通过二轮终审 **PASS**。
- **在线静态下发探活**：`GET http://127.0.0.1:8810/plugins/agent_arena/frontend/spectate_slot_cards.js` → **HTTP 200**。
