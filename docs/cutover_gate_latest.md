# M4 切流门禁最新结果

- 时间：2026-12-04 19:23:38
- 结论：**PASS**
- 耗时：217.6s
- 端点：http://127.0.0.1:8810

| 项 | 结果 | 证据 |
|---|---|---|
| 8810 /api/health | PASS | HTTP 200 ok=True |
| 全部插件健康 | PASS | HTTP 200 n=20 bad=[] |
| 8810 路由与顶层结构基线 | PASS | exit=0 PASS  routes=180/180 methods=185/185 shapes_ok=104+3 skipped=13 fails=0 extras=23 (3912.0ms) |
| AMV 快照 文件↔端点 | PASS | exit=0 amv_live: equal=True
amv_regime_latest: equal=True
position_cap_latest: equal=True |
| 退役路由清理 & 只读防线 | PASS | legacy=无; kill=404 sign=404 (期望 404/405); sector/rank=405 (期望 405) |
| 插件无写代码 | PASS | clean (118 files) |
| kline 边界声明 | PASS | HTTP 200 intraday=False last=20261204 |
| pytest 全套 | PASS | exit=0           Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("shutdown")

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
2215 passed, 6 skipped, 261 warnings in 209.94s (0 |

## 说明

任一项 FAIL 即退出码 1；WARN 只记录不参与判定。本脚本不写生产数据、不改旧端口。
