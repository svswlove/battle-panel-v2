# review 插件契约（v0.5.0，只读 + 纸面卡片 + 台账兑现带 + AI 工坊联动）

**插件**：`app/plugins/review/`（id=`review`，v0.5.0）
**挂载**：`backend.mount = "root"` → 完整路径 `/api/review.md`、`/api/review_six.json`、`/api/review_ledger.json`（前端用绝对 `/api/` 前缀）
**安全边界**：只有 GET；不写任何文件、不连 QMT、不写 `data/panel`（`tools/cutover_gate.py` 静态扫描守着）。AI 复盘落盘由 `app/core/ai_review.py` 承担，并通过 `review.invalidate_scan` 钩子通知本插件即时清扫扫描缓存。
**数据源**：`夏天-activity/每日复盘/`（`ctx.text_dir("daily_review")`）、只读 `data/panel/review_six_cells_*.json` 与只读 `data/panel/hyp_ledger.json`（含回放态防前视掩码）。

## 1. 端点与 Core 钩子

| 端点 / 钩子 | 说明 |
|---|---|
| `GET /api/review.md?theme=&date=` | v6 正文：`{date, file, title, html, mtime_ns, charts{swimlane,track}, degraded, error, cache, theme}`（10 键） |
| `GET /api/review.md?paper=1` | 纸面保真：上述 10 键 ∪ `{paper, masthead, css, footer}`（14 键，`paper:true`、`theme:"paper"`；支持 `rvp-hero` / `rv-kpi-bar` / `rv-seesaw` / `t-etf`+`rvp-tiers` / `rvp-ledger` / 认账胶囊卡及 `_enhance_dense_paragraphs` 长段落防文字墙自动拆卡） |
| `GET /api/review_six.json?date=` | 复盘六格只读产物（旧 `/api/review_chart.json` 与 `/legacy/review_chart.js` 已于第三阶段整链退役） |
| `GET /api/review_ledger.json?date=` | 近 30 日判断台账兑现摘要（命中率、pending 与当日核销；回放态按水线掩码未来核销防前视） |
| Hook `review.invalidate_scan` | 供 `app/core/ai_review.py` 在 API 一键生成复盘落盘后立即清零目录扫描 TTL，实现 `0ms` 即时刷新 |

- 无 MD / 指定日期不存在 → `404`（返回统一引导话术，导向「✨ AI 复盘 / 提示词」工坊）；渲染降级 → `degraded:true` + 保留上一份成功内容；纸面「有文件但渲染不出」→ `502`。
- 返回键与旧端逐字一致（`docs/misc_samples/keys_expected.json`）。

## 2. 卡片（`review.main`，slot=main / order=60）

| 项 | 约定 |
|---|---|
| 三视图与降级链 | `纸面 / 文档 / 六格`（胶囊切换）；纸面自动降级链：`纸面 → 文档 v6`；文档仅走 v6；六格仅走 six。回退时卡上一行提示「已自动回退到「X」：原因」 |
| AI 工坊与自动重载 | 顶栏提供 `✨ AI 复盘 / 提示词` 按钮（空态 404 引导卡亦内嵌一键打开按钮），点击派发 `panel:open-ai-review` 唤起全局 3-Tab 工坊弹窗；监听 `panel:review-generated` 自动切回纸面视图并即时重载 |
| 台账兑现带 | 头部下方异步拉取 `/api/review_ledger.json` 渲染可折叠 30 日命中率带，附 `alert.main` / `sim.main` 跨卡跳转按钮 |
| 个股点击直连 | `wireTableKNames` 自动把表格「代码列 + 名称列」及正文/列表中的 `名称(600519)` 转为 `[data-open-kline]` 可点入口，窗口捕获阶段拦截并透传当前复盘日 `intradayDate` 派发 `panel:open-kline` 打开当日历史分时 + 日线 |
| 纸面视图与样式 | `GET /api/review.md?paper=1`，成功判据 = `paper===true && !degraded && html`；结构 `.rv-paper > .sheet > masthead + main.doc + footer`；卡内容器 `id="panel-review"` 承接服务端派生 CSS（`<style id="review-paper-css">`，卸载时移除），并叠加 `frontend/craft_css.js` 全主题语义 token 覆盖 |
| 文档视图与主题联动 | `GET /api/review.md?theme=<data-theme>`；blockquote 成对转换 `⚠→.warning`、`💡/📊→.highlight`；`MutationObserver` 监听 `data-theme`，仅在文档视图清签名重取 |
| 顶行与刷新 | 顶行显示复盘文件 / 归属交易日 / 最后更新时间 / 渲染方式 / 缓存；不声明 `refreshEvery`（日频），保留 `refresh()` 契约占位、卡头手动刷新与 `onSimClockChange` 时光机联动 |

## 3. 每日复盘 Markdown 内容契约（唯一权威源指针）

本文件仅定义 `review` 插件的 HTTP 接口与前端交互技术契约，**不重复抄写每日复盘的内容章节或提示词细则**。

- **唯一权威内容契约源**：[`examples/agent_skills/battle-panel/references/daily-review.md`](../examples/agent_skills/battle-panel/references/daily-review.md)（配合 `references/data-sources.md` 与 `SKILL.md`）
- **运行时实时组装入口**：`GET /api/ai/review/prompt`（由 `app/core/ai_review.py` 动态抽取上述唯一契约源并附带当日盘后数据与用户「持仓池 + 当日选股池」）
- 后续复盘内容骨架、报纸视觉卡片语法糖、排版防文字墙纪律或排雷口径演进，只需更新 `references/daily-review.md` 一处，API 一键直出、面板提示词工坊与外部 AI Agent 自动同步。
