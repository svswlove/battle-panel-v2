# 实盘持仓 / 交割单 / 股票列表 AI 识图导入契约

> 仅在用户要求识别券商持仓截图、交割单截图/文本或任意股票列表，并导入 BattlePanel 真实账本与自选池时读取本文件。
> **安全边界**：本流程写入的真实账本固定标记 `"read_only_for_trading": true`，仅供面板展示、K 线 `B/S` 买卖点叠加、实盘成本线与每日复盘持仓体检使用，**严禁修改 `<DataDir>/panel_v2/paper/` 下的纸面模拟账本，严禁触发任何实盘下单操作**。

## 1. 两种交付模式（按 Agent 能力自动选择）

1. **本地工单模式（Tier 1/2：HANA / Claude Code / Codex / Gemini CLI / Workbuddy / Cursor）**：
   - 将符合 §5 结构的标准 JSON 写入工单沙箱 `<run_dir>/output/draft.json`（UTF-8 无 BOM），**不要直接覆写** `<DataDir>/panel_v2/real_ledger/ledger.json`；
   - 由面板前端预览确认后再合并入库并同步锁定「持仓」分组 `stock_holdings`。
2. **网页 AI 模式（Tier 3：豆包 / ChatGPT / Claude.ai / DeepSeek 网页版等无本地写权限）**：
   - 直接输出符合 §5 结构的**标准 JSON 代码块**（如在工单剪贴板模式下请保留首尾 `<!-- BP-RUN:... -->` 信封）；
   - 提示用户复制到 BattlePanel 自选池顶栏 **「📥 识股 / 交割单」** 弹窗中一键粘贴解析入库。

## 2. 股票代码校验与防幻觉规则

- 读取 `<DataDir>/stock_names.json`（`names` 与 `etfs` 字段）交叉核验每一只识别出的股票名称与 6 位代码；
- 统一补全交易所后缀：`60/68/51/56/58` → `.SH`，`00/30/15` → `.SZ`，`83/43/92` → `.BJ`；
- **自动过滤非个股/非成交条目**：跳过国债逆回购（`888880`、`204*`、`1318*`）、银证转账、利息归本、红利入账、股息红利税、申购配号等行；
- 截图模糊无法确认代码或价格的条目，标注待人工核对，绝不猜测编造。

## 3. 真实账本落盘规范（`<DataDir>/panel_v2/real_ledger/ledger.json`）

- 编码必须 **UTF-8 无 BOM**，采用写临时文件再 `os.replace` 原子替换；
- 合并写入时须保留原有未冲突的 `positions` 与 `trades`（除非用户明确要求全量替换持仓）：

```json
{
  "schema_version": "1.0.0",
  "read_only_for_trading": true,
  "updated_at": "2026-12-14 15:30:00",
  "positions": [
    {
      "code": "603175.SH",
      "code6": "603175",
      "name": "超颖电子",
      "qty": 1000,
      "cost_price": 28.45,
      "updated_at": "2026-12-14",
      "source": "ai_import"
    }
  ],
  "trades": [
    {
      "trade_id": "20261214_1015_603175_BUY_28.4500_1000",
      "date": "20261214",
      "time": "10:15",
      "code": "603175.SH",
      "code6": "603175",
      "name": "超颖电子",
      "side": "BUY",
      "price": 28.45,
      "qty": 1000,
      "amount": 28450.0,
      "fee": 8.54,
      "order_no": "12345678",
      "source": "ai_import"
    }
  ]
}
```

### 字段精确口径

- `positions[]`：
  - `code`（必填）：标准 `ts_code`（如 `603175.SH`）；`code6`（必填）：6 位纯数字代码；
  - `name`（必填）：中文简称；
  - `qty`（必填）：当前持仓股数（数值，`> 0` 视为在持；清仓为 `0` 时可移除或保留 `0`）；
  - `cost_price`（可选，数值或 `null`）：持仓参考成本价（`> 0` 时自动绘制在 K 线实盘成本线并注入每日复盘持仓体检）。
- `trades[]`：
  - `trade_id`（必填，幂等去重键）：确定性拼接或哈希，推荐格式 `{date}_{HHMM}_{code6}_{side}_{price:.4f}_{qty}`（若有唯一券商 `order_no` 可作为辅助），同一笔交割单重复导入必须保持相同 `trade_id` 并去重；
  - `date`（必填）：8 位成交日期 `YYYYMMDD`；`time`（可选，默认 `"15:00"`）：`HH:MM`；
  - `side`（必填）：仅允许 `"BUY"` 或 `"SELL"`（买入/证券买入/买/B → `BUY`；卖出/证券卖出/卖/S → `SELL`）；
  - `price`、`qty`、`amount`：均为正数（若原图无 `amount`，按 `round(price * qty, 2)` 计算）。

## 4. 同步自选池锁定「持仓」分组（`<DataDir>/panel/watchlist.json`）

写入 `ledger.json` 后，将所有 `qty > 0` 的持仓同步到 `<DataDir>/panel/watchlist.json`：
1. **写前备份**：先将原 `watchlist.json` 备份一份到 `<DataDir>/panel_v2/backups/watchlist/watchlist_YYYYMMDD_HHMMSS.json`；
2. **确保锁定分组存在**：检查 `groups` 数组中存在 `{"id": "stock_holdings", "name": "持仓", "kind": "stock", "order": -1}`（**严格只保留 `id`/`name`/`kind`/`order` 4 个键**，不要添加额外键）；若存在旧的自定义 `name == "持仓"` 分组，将其条目归并至 `stock_holdings`；
3. **同步持仓条目**：对每个 `qty > 0` 的持仓标的，在 `items` 中确保存在 `{"code": "603175.SH", "name": "超颖电子", "kind": "stock", "group": "stock_holdings"}`（若已在其他个股分组中，更新其 `group` 为 `"stock_holdings"` 或避免重复 code）；
4. **原子写入**：以 UTF-8 无 BOM 写 `.tmp` 后 `os.replace` 覆盖 `watchlist.json`。

## 5. 网页 AI 一键粘贴标准 JSON 模板

无本地文件权限时，请仅输出如下结构的单个 `json` 代码块（三组按需填写，空组留 `[]`）：

```json
{
  "stocks": [
    { "code": "603175.SH", "name": "超颖电子" }
  ],
  "positions": [
    { "code": "603175.SH", "name": "超颖电子", "qty": 1000, "cost_price": 28.45 }
  ],
  "trades": [
    { "date": "20261214", "time": "10:15", "code": "603175.SH", "name": "超颖电子", "side": "BUY", "price": 28.45, "qty": 1000, "amount": 28450.0 }
  ]
}
```
