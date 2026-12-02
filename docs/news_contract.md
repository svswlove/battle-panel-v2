# news 插件数据契约（消息页，2026-11-21）

> 任务书：`OH-Works/任务书/2026-11-21_消息页面设计.md`｜总线契约：`docs/CONTRACT.md`
> 本文件只写「这个插件读什么、给前端什么、边界在哪」，不写交互设计（那份在任务书里）。

## 1. 数据来源（只读）

| 来源 | 怎么读 | 用途 | 谁生产 |
|---|---|---|---|
| `data/news/news.db` | `ctx.db_read("news.db")`（manifest `data.read`） | 快讯条目、可用性、精确去重组 | `projects/news-events`（S0 抓取 + S1 打标） |
| `data/panel/focus_levels.json` | `ctx.panel_json("focus_levels")`（manifest `data.panel`） | 「我的票」代码集合 | `focus_levels_builder`（盘后链） |

**不重算、不改写**：`usability` 原样取自 `news_tag`；本插件不产生第二套判定，
也不写任何文件（`data.write` 为空）。抓取写库归采集侧，入口是 core 的 `/api/news/ingest`。

## 2. 端点

### `GET /api/p/news/meta?date=YYYYMMDD`

```json
{
  "ok": true, "date": "20261121", "dates": ["20261121","20261120"], "latest_date": "20261121",
  "counts": {"tradeable": 96, "mine": 14, "all": 313, "unclassified": 76},
  "health": {"as_of_ts": 1795232333, "as_of": "11-21 11:38", "as_of_hm": "11:38",
             "last_success_at": "2026-11-21 11:42", "lag_collect_min": 4, "lag_data_min": 4,
             "warn": "", "sources": [{"source": "cls", "status": "ok"}]},
  "focus": {"ok": true, "count": 54, "reason": ""},
  "cooldown": 0
}
```

- `counts` 与 `/list` **同源同算**（同一次 `_load_day` + 同样切片），避免「chip 说 14 条、列表只有 3 条」。
- `health.as_of_ts` = `MAX(news_raw.source_ts)`，**不是当前时间**（任务书 §4.4）。
- `health.warn` 两种：`采集掉队`（最后成功抓取 > 90 分钟前）／`源站 N 分钟无新条目（采集正常）`。
  两者都标黄，但文案分开写——把「采集停了」和「源站确实没消息」混成一句是假信息。
- `focus.ok=false` → `mine` 恒为 0，页面把 chip 置灰并显示「关注池不可用」；
  **不退化成空集合**（空集合会被读成「今天没有我的票」）。

### `GET /api/p/news/list?view=&date=&q=&limit=50&offset=0`

`view ∈ mine | tradeable | all | unclassified`（另保留 `must` / `important` 两个星级视图供排障）；
**默认 `mine`（命中关注池）**：命中 0 条就真返回空，页面显示「今天没有与你相关的消息」——
空白是正确状态，不拿全量流填首屏（2026-11-21 主人修正，见任务书 §0）。
`q` 匹配标题/正文/代码/名称。

**四个视图都按精确去重组折叠**：同一组只出一行，代表条取组内 `MIN(source_ts)`（最早发布=首发）。
**排序**：只有 `all` 按星级倒序（星级只做全量流的排序依据），其余视图按时间倒序。
返回 `{ok, view, date, total, offset, limit, rows[], focus_ok, focus_reason}`，`total` 是折叠后的行数。

每行：`uid / source / source_ts / time / title / title_show / content / url / codes[≤2] /
codes_more / codes_dropped / names[≤2] / usability / group_id / group_n / group_sources / mine / parse_warn`。

- `title_show`：标题为空时取正文首句（库里 cls 夜间大量无标题快讯，正文是全文），
  **只做展示截断，不改原文**。
- **代码标签必须自证**：代码对应名称（`data/stock_names.json` 的 `names`）或代码本身
  出现在标题/正文里，否则该代码既不显示、也不参与「我的票」。原因：源站 stockList 大半是
  ETF 代码与跳市场同码（2026-11-21 实测当日 90 个代码只有 34 个能在正文里对上），
  最坑的是 `恒生科技指数增加20只成份股` 挂 300308 而 300308 在关注池——不校验就会误命中「我的票」。
- `group_sources`：组内**不同源**的数量。>1 时行尾显示 `N 源`（极简标记，不做第二列文字）；
  单条则显示来源名。
- `mine`：命中所属 `focus_levels` 代码（6 位对 6 位，忽略 `.SH/.SZ` 后缀）且代码已自证。任何视图都算，
  行上靠左侧竖条 + 代码标签高亮表达，不单独分组。

### `GET /api/p/news/item?uid=`

详情 + `members[]`（同组**所有**来源，含当前条，按时间升序），各带 `uid/source/time/url/is_current`。
单条不成组时 `members` 为空。抽屉把这份列表放在标题下方（时间 + 来源 + 原文链接）。

## 3. 「立即抓取」为什么在 core

`POST /api/news/ingest`（`app/core/news_ingest.py`）。插件侧有静态禁令
（`tools/cutover_gate.py` 扫 `app/plugins/**` 的 `subprocess.`），与 `/api/shell/restart` 同理，
进程生命周期归 core。

- 只调采集侧已有命令 `python -m news_events ingest`，**不另写抓取**；
- 60 秒冷却记在服务端，刷新页面绕不过；前端倒计时只是显示；
- 90 秒硬上限，到点如实返回失败，不杀已在跑的那次调用；
- 页面判定「数据有没有更新」只看重新读库的结果，不看子进程自报——
  「按钮成功」和「数据真的变了」不能混为一谈。

### 3.1 兜底触发（`trigger=page`，2026-11-21 夏天批准）

页面 mount 后判一次：`health.lag_collect_min > 75`（采集器最后一次成功抓取落后 75 分钟）
→ 静默 POST 一次 `{trigger:"page"}`，成功后默默刷新计数与列表。

四条约束（写死，不要放宽）：

1. **判据用 `last_success_at` 落后**，不用 `MAX(source_ts)`：周末/深夜源站本来就没消息，
   拿数据时间判会每次都白跑一次抓取。
2. **本页只试一次**（前端内存标记）+ 服务端 60 秒冷却双保险。
3. **静默**：不转圈、不弹错、不打断阅读；失败就失败，顶部黄色的掉队提示已经说明问题。
4. **日志标来源**：`projects/panel-v2/data/panel_v2/logs/news_ingest.log` 每行带 `trigger=page|manual`，便于算账。

**它不是轮询**：只在页面打开时判一次，不设定时器；与「不做自动轮询」的接口口径不冲突。
它补的是「计划任务没按时触发」这一个洞，不替代修调度。

## 4. 星级 importance（1–3，2026-11-21 新增）

与 `usability` **完全独立**的两个维度：usability 回答「这条属于什么类型」，importance 回答「这条有多重要」。
它**只用于排序**（在「全部」视图里 ★ 倒序），不承担主筛职责，不做存储过滤。

判据在 `rules/importance_rules_v1.json`（带版本号），分档封顶、不调模型：

| 星 | 条件（满足任一） |
|---|---|
| ★★★ | 命中 `focus_levels` 代码（已过自证）/ 财联社 `level=A` / 重大事件词且同组 ≥2 源 |
| ★★ | usability ∈ U1/U2 且带有效代码 / 重大事件词但单源 / 财联社 `level=B` |
| ★ | 其余全部 |

- **重大事件词只认一个源**：地缘部分从采集侧 `usability_rules_v1.json` 的 `u2_geo_military` 现取
  （规则文件里的 `event_words_ref`），不复制词表；宏观/公告词在 `event_words_extra`。
- 折叠时一组取**最高星**（一行代表 N 家，其中一家必看，这一行就该是必看）。
- API 每行带 `importance`（1–3）与 `importance_why`（如 `focus_hit` / `event_multi:胡塞`），抽屉里展示，便于人工复核。
- 为什么在面板侧算而不落库：落库就要让采集侧去读 `focus_levels`（面板的产物），那是采集反向依赖面板；
  而两套标注又必须互不覆盖。现在 usability 从库里读、importance 在请求时算，天然互不影响。



## 5. 视图切换位（时间流 / 时间轴）

顶部有视图切换：`时间流`（已实现，就是本页列表）｜`时间轴`（**占位禁用**，鼠标悬停提示「待事件归并上线」）。

为什么现在不做时间轴：库里只有「跨源重复组」（同一条消息被两家转发），**没有多条目事件**。
硬做就是把 300 条消息串成一条线——那不是时间轴，是流水账，比列表还难读。
等 S2 事件归并上线后再做，口径见任务书 §6（一条竖轨 + 圆点，不用左右交替、不配图标、不做缩放拖拽）。

按钮存在但禁用，是**诚实的占位**：让人知道这个读法在规划里，而不是让页面看起来已经做完了。

## 6. 边界（明确不做）

- 不做图表、不做自动结论、不做多空判断、不打分。
- 不做无限滚动（分页 50）、不做自动轮询（`refreshEvery` 不声明）。
- 不用红绿表达涨跌；全页只有主色 + 灰两档。
- 不动别的插件、不改采集侧逻辑、不写 `data/panel`。
