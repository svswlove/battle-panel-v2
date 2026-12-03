# 面板产物一致性审计报告

**结论：PASS**（PASS 4 / FAIL 0 / UNPARSED 0）

- 运行时间：2026-12-03 13:16:27
- 数据目录（只读）：`C:\Users\65442\Desktop\OH-WorkSpace\data\panel`
- 原始结果：`C:\Users\65442\Desktop\OH-WorkSpace\data\panel_v2\consistency_result.json`
- 退出码：0

## 逐项结果

| ID | 检查项 | 结果 | 左值 | 右值 | 说明 |
|---|---|---|---|---|---|
| B1 | position_cap.regime ↔ regime.state | **PASS** | position_cap_latest.regime = 多 | amv_regime_latest.state = 多 |  |
| C1 | amv_live ↔ regime.date | **PASS** | amv_live.state_date = 2026-12-02 | amv_regime_latest.date = 2026-12-02 | 盘中：live.state_date 与上一收盘 regime.date 一致 |
| C2 | position_cap.trade_date ↔ amv_live.trade_date | **PASS** | position_cap_latest.trade_date = 2026-12-02 | amv_live.state_date = 2026-12-02 | 盘中：position_cap 仍为上一收盘日，与 live.state_date/regime.date 一致（live.trade_date=2026-12-03 待 16:10 盘后推进） |
| C3 | position_cap.trade_date ↔ regime.date | **PASS** | position_cap_latest.trade_date = 2026-12-02 | amv_regime_latest.date = 2026-12-02 | 盘中：cap.trade_date 不早于上一收盘 regime.date |

## 证据：源字段原值

```json
{
  "amv_regime_latest": {
    "date": "2026-12-02",
    "state": "多",
    "ma10": 135463.57,
    "pct": 1.57,
    "amv": 150646.8,
    "resonance": false,
    "last_switch": {
      "i": 8253,
      "date": "2026-11-27",
      "dir": "多",
      "mark": "共振",
      "trigger": "P+M",
      "delay_any": 0,
      "delay_track": 0
    },
    "generated_at": "2026-12-02 16:27:16"
  },
  "position_cap_latest": {
    "trade_date": "2026-12-02",
    "regime": "多",
    "final_pct": 70,
    "cap_amount": 331517.69,
    "degraded_mode": null,
    "computed_at": "2026-12-02 16:27:35"
  },
  "amv_live": {
    "trade_date": "2026-12-03",
    "state_date": "2026-12-02",
    "asof": "2026-12-03 13:10:02"
  },
  "derived": {
    "amv_div_ma10": 1.112083,
    "gap_pct": 11.21
  }
}
```

## 边界

- 只读 `data/panel/*.json`；不连库、不发 HTTP、不写生产文件、不碰旧 8800/8002。
- `battle_plan.json` 已于 2026-11-06 退役，原 A1–A6 / B2 / D1 / D2 判据作废。
- C1 同时覆盖盘中（`live.state_date == regime.date`）与盘后（`live.trade_date == regime.date` 且 `state_date < trade_date`）两种状态。
