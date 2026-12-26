# 晚 21:00 日度复盘与周日流派进化规约（Built-in `agent-arena`）

> **激活时机**：仅在收到 **`[ROUTE:DAILY_DEBRIEF]`**（凡 A 股交易日含周五 `21:00`）、**`[ROUTE:WEEKLY_EVOLUTION]`**（周日 `21:00`，当周有交易日时触发）或 **`[ROUTE:EVENING_DEBRIEF]`** 时读取；周六与法定节假日静默跳过。

## 1. 三层表达与唯一真理源（SSOT）铁律
- **对外面板简报卡（`card`）**：`headline`（≤60 字默认外露）、`summary`（≤220 字 / 3 短行）、`details`（前端 `<details>` 折叠）、`focus_stocks`（≤2 只）。**严禁抄写涨跌家数、AMV、情绪分、成交额等面板本来就有的数字**，禁止报菜名与套话。
- **对内私有小本本（`journal`）**：写给自己看，不限字数、禁汇报腔。每晚必写 `note` 与 1~2 条结构化 `tomorrow_calls`（必填 `target_trade_date` 指向下一交易日、`symbol`、`playbook_id`、`trigger_cond`、`planned_action` 与证伪位 `invalidation_price`）。次一交易日 21:00 由代码先行对照真实 OHLCV 硬判卷。
- **慢变宪章与招式 SSOT**：可执行招式规则、状态与风控契约以网关 `playbooks.json` + `risk_contract` 为唯一真理源；外置 `<seat_dir>/seat_profile.md` **硬限 ≤600 字**，只存静态性格底色、主人长期训诫与跨周期哲学（仅周日 `WEEKLY_EVOLUTION` 允许更新，严禁写入每日点位流水账）。

## 2. `arena_save_debrief` 提交契约与客观硬判卷口径
- **口径边界警告**：次日 `21:00` 硬判卷器**仅按 `trigger_cond` 中的数值价格/量比（`price_gte` / `price_lte` / `min_vol_ratio`）对照当日真实 OHLCV、除权 `pre_close` 与有效成交判定**，不校验 `playbook_id` 文本规则或 AMV/情绪环境前提！若次日仅打算观察确认，**`planned_action` 必须填 `'WATCH_ONLY'`**。
- **参数与枚举 Schema**：
  - `session_epoch`: 整数（传唤醒头部内联的 `epoch`，或省略）；`kind`: `'nightly_review'` 或 `'weekly_review'`。
  - `card`: `{headline: str(≤60字), summary: str(必填, ≤220字/≤3行), details: str(≤1200字), focus_stocks: list[str|dict](≤2只)}`。
  - `journal`: `{note: str, hypothesis_tag?: str, tomorrow_calls: list[dict](最多 2 条)}`；每条含 `target_trade_date`、`symbol`、`playbook_id`、`planned_action`（`'BUY' | 'ADD' | 'TRIM_OR_EXIT' | 'WATCH_ONLY'`）、`trigger_cond`（仅允许 `price_gte` / `price_lte` / `min_vol_ratio`，且至少含 `price_gte` 或 `price_lte` 之一）、`invalidation_price`（> 0）。
- **可直接跑通校验的完整 JSON 示例**：
  ```json
  {"session_epoch": 13, "kind": "nightly_review",
   "card": {"headline": "弱势分歧守纪空仓，盯核心回踩承接", "summary": "今日主线高低切换，按纪律未追高。\n明日仅盯龙头缩量回踩企稳信号。", "details": "破位不接飞刀", "focus_stocks": ["600256.SH"]},
   "journal": {"note": "大盘仍处逆风，环境转暖前仅观察不盲动。", "tomorrow_calls": [
     {"target_trade_date": "2026-12-28", "symbol": "600256.SH", "playbook_id": "EXPLORE",
      "planned_action": "WATCH_ONLY", "trigger_cond": {"price_lte": 8.05, "min_vol_ratio": 1.2}, "invalidation_price": 7.85}
   ]}}
  ```

## 3. 招式库 `manage_playbooks` 参数与流转
- **创建与生效流转**：`action='create'` 必填 `playbook_id`、`target_regimes`（`['TAILWIND','CHOPPY','HEADWIND']` 子集）、`entry_rule`（≥6字）、`exit_rule`（≥6字），可选 `default_risk_r`（`0.1~2.0`）与 `initial_status`（`'INCUBATING'` 或 `'DRAFT'`）。历史漏标单可用 `action='tag_history'` 旁路补标。
- **算力与账本红线**：日常快测走 `dojo_*`，禁每晚自动跑 `replay_*`；模拟盘调参无需请示，**严禁删除任何原始交易账本**。
