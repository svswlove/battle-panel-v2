# M4 切流门禁最新结果

- 时间：2026-12-12 19:11:37
- 结论：**PASS**
- 耗时：291.9s
- 端点：http://127.0.0.1:8810

| 项 | 结果 | 证据 |
|---|---|---|
| 8810 /api/health | PASS | HTTP 200 ok=True |
| 全部插件健康 | PASS | HTTP 200 n=19 bad=[] |
| 8810 路由与顶层结构基线 | PASS | exit=0 
  declared_retired /api/watchlist/reorder — 第三阶段清理：迁入 /api/p/watchlist/reorder
  declared_retired /api/watchlist/state — 第三阶段清理：迁入 /api/p/watchlist/state
PASS  routes=174/180 methods=179/185 shapes_ok=77+2 skipped=9 retired_skipped=32 fails=0 extras=18 declared_new=35 declared_retired=41 (22 |
| AMV 快照 文件↔端点 | PASS | exit=0 amv_live: equal=True
amv_regime_latest: equal=True
position_cap_latest: equal=True |
| 退役路由清理 & 只读防线 | PASS | legacy=无; kill=404 sign=404 (期望 404/405); sector/rank=405 (期望 405) |
| 插件无写代码 | PASS | clean (264 files) |
| kline 边界声明 | PASS | HTTP 200 intraday=False last=20261211 |
| pytest 全套 | PASS | exit=0 eWarning: All-NaN slice encountered
    mkt_med_ret = np.nanmedian(np.where(valid_bar & np.isfinite(ret_1d), ret_1d.astype(np.float64), np.nan), axis=1).astype(np.float32)

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
2381 passed, 6 skipped, 2 warnings in 285.38s (0 |

## 说明

任一项 FAIL 即退出码 1；WARN 只记录不参与判定。本脚本不写生产数据、不改旧端口。
