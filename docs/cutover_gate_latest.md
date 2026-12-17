# M4 切流门禁最新结果

- 时间：2026-12-17 19:21:39
- 结论：**FAIL**
- 耗时：98.0s
- 端点：http://127.0.0.1:8810

| 项 | 结果 | 证据 |
|---|---|---|
| 8810 /api/health | PASS | HTTP 200 ok=True |
| 全部插件健康 | PASS | HTTP 200 n=25 bad=[] |
| 8810 路由与顶层结构基线 | FAIL | exit=1 pi/p/ths_sync/auth/browser', 'post'], ['/api/p/ths_sync/auth/login', 'post'], ['/api/p/ths_sync/auth/logout', 'post'], ['/api/p/ths_sync/config', 'post'], ['/api/p/ths_sync/confirm', 'post'], ['/api/p/ths_sync/local_push', 'post'], ['/api/p/ths_sync/status', 'get'], ['/api/p/ths_sync/sync', ' |
| AMV 快照 文件↔端点 | PASS | exit=0 amv_live: equal=True
amv_regime_latest: equal=True
position_cap_latest: equal=True |
| 退役路由清理 & 只读防线 | PASS | legacy=无; kill=404 sign=404 (期望 404/405); sector/rank=405 (期望 405) |
| 插件无写代码 | PASS | clean (371 files) |
| kline 边界声明 | PASS | HTTP 200 intraday=False last=20261217 |
| pytest 全套 | FAIL | exit=1 ============ short test summary info ===========================
ERROR tools/agent_arena/tests/test_replay_campaign.py
!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 warning, 1 error in 7.10s
2322 passed, 4 failed, 2 error, 4 skipped in 88.98s (8 shards, 212 |

## 说明

任一项 FAIL 即退出码 1；WARN 只记录不参与判定。本脚本不写生产数据、不改旧端口。
