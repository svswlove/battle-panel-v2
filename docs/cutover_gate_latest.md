# M4 切流门禁最新结果

- 时间：2026-12-14 19:27:07
- 结论：**FAIL**
- 耗时：425.6s
- 端点：http://127.0.0.1:8810

| 项 | 结果 | 证据 |
|---|---|---|
| 8810 /api/health | PASS | HTTP 200 ok=True |
| 全部插件健康 | PASS | HTTP 200 n=21 bad=[] |
| 8810 路由与顶层结构基线 | FAIL | exit=1 _new=74 declared_retired=41 (4254.5ms)
  route_diff missing=[] extra=['/api/p/perfect_chart/map', '/api/p/perfect_chart/meta', '/api/p/perfect_chart/rows']
  method_diff missing=[] extra=[['/api/p/perfect_chart/map', 'get'], ['/api/p/perfect_chart/meta', 'get'], ['/api/p/perfect_chart/rows',  |
| AMV 快照 文件↔端点 | PASS | exit=0 amv_live: equal=True
amv_regime_latest: equal=True
position_cap_latest: equal=True |
| 退役路由清理 & 只读防线 | PASS | legacy=无; kill=404 sign=404 (期望 404/405); sector/rank=405 (期望 405) |
| 插件无写代码 | PASS | clean (300 files) |
| kline 边界声明 | PASS | HTTP 200 intraday=False last=20261214 |
| pytest 全套 | FAIL | exit=124 timeout after 420s |

## 说明

任一项 FAIL 即退出码 1；WARN 只记录不参与判定。本脚本不写生产数据、不改旧端口。
