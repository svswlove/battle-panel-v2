# 旧版数据包自动找回、安全迁移与绑定规范

> 仅当用户要求「帮我找回之前用 AI 部署的旧版作战面板数据并绑定到新版 BattlePanel」时读取本文件。

## 1. 快速安全搜盘策略（严禁死扫系统盘根目录）

- **特征锚点文件**：`amv_board.db` 与 `track_pool.db`（通常位于同一个 `data/` 目录下，常伴随 `ths_board.db`、`ths_index.db`、`stock_names.json` 与 `panel/amv_regime_latest.json`）。
- **优先搜索顺序**（在 Windows 优先用 PowerShell 或目录遍历，按浅层优先）：
  1. 当前用户常用目录：`~`、`Desktop`、`Documents`、`Downloads`；
  2. 各本地固定磁盘（`C:`、`D:`、`E:`、`F:`）前 3 层中名称含 `panel`、`OH-WorkSpace`、`battle`、`quant`、`stock`、`a股` 的目录；
  3. 若以上未命中，再对非系统盘及用户主目录搜索文件名 `amv_board.db` 与 `track_pool.db`。
- **必须跳过的排除目录**：
  - 系统与依赖目录：`Windows`、`Program Files`、`Program Files (x86)`、`ProgramData`、`AppData`、`$Recycle.Bin`、`node_modules`、`.git`、`.venv`、`envs`、`__pycache__`；
  - **当前新版便携包自身目录 `<PortableRoot>`（尤其是 `<PortableRoot>/state/demo_ws`）**，绝不能把内置 DEMO 演示小库误当成用户的历史数据包！
- **真伪与多命中甄别**：
  - 排除所在目录含 `.panel_demo_marker.json` 或 `amv_board.db` 体积 `< 5 MB` 的合成 DEMO 库；
  - 读取候选目录 `panel/amv_regime_latest.json`（或 SQLite `amv_board.db` / `track_pool.db` 最新交易日），统计文件总大小与最新日期；
  - 若只找到**唯一**一份真实旧数据包，直接进入第 2 节；若找到**多份**真实旧数据包，列出每份的路径、总体积（MB）与最新交易日，推荐日期最新且同时包含 `amv_board.db` + `track_pool.db` 的那一份，征得用户确认后再执行迁移。

## 2. 非破坏性迁移或零拷贝绑定（严禁删除或剪切用户旧目录！）

- **默认推荐方案：完整复制进 `<PortableRoot>\data\`（保持绿色便携包自包含，旧目录原样留底）**
  1. 先检查 `<PortableRoot>` 所在磁盘可用空间，需 `>= 2 × 旧 data 目录体积`；
  2. 安全拷贝数据库与产物到 `<PortableRoot>\data\`：
     - **SQLite 热备保护**：若旧库同目录存在非空的 `.db-wal` 文件（说明旧进程可能仍在占用或未 checkpoint），优先用 Python `sqlite3` 的 `src_con.backup(dst_con)` 安全拷贝 `.db` 文件，不要直接生拷 `.db-wal`/`.db-shm` 碎片；若无 `.db-wal` 则直接复制 `*.db`；
     - 同步复制 `stock_names.json`、`panel/`、`panel_v2/`、`news/`（目标不存在或更新时覆盖）。
  3. 迁移历史复盘与概念文档（若存在）：
     - 检查旧工作区 `<OldWs>\夏天-activity\每日复盘\` 与 `<OldWs>\夏天-activity\概念追踪\`，将用户写过的 Markdown 按「目标不存在才复制」原则拷入 `<PortableRoot>\夏天-activity\`，绝不覆盖新版中用户已写的文件。
  4. 合并写入 `<PortableRoot>\state\launcher.json`（先读旧 JSON 保留偏好开关，再更新字段，UTF-8 无 BOM）：
     - `"mode": "REAL"`
     - `"data_dir": ""`（留空即默认指向 `<PortableRoot>\data`，日后整包移动仍可用）
     - `"workspace_dir": ""`
     - 若旧 `ths_board.db` 存在且 `board` 表中 `sw_level=2` 约为 90 个 `881xxx` 板块，可写入 `"board_source_lock": "ths_90"`，否则留空由管家自动识别。
- **备选方案（磁盘剩余空间不足，或用户明确要求不复制）：零拷贝原地绑定**
  - 不复制大库，直接合并更新 `<PortableRoot>\state\launcher.json`：
    - `"mode": "REAL"`
    - `"data_dir": "<OldDataDir>"`
    - `"workspace_dir": "<OldWsDir>"`（即 `<OldDataDir>` 的父目录）

## 3. 执行底座自愈、安装技能并回报用户

1. **运行底座自愈（< 1 秒，兼容老库原地升级）**：
   - 优先使用 `<PortableRoot>\runtime\python.exe`（若不存在则读取 `state/launcher.json` 中的 `python_exe`，再回退系统 `python`）运行：
     ```powershell
     "<PythonExe>" -X utf8 "<PortableRoot>\app\tools\bootstrap_standalone.py" --ws "<TargetWs>" --data-dir "<TargetData>" --offline
     ```
   - 这一步会自动为老版 `track_pool.db::sentiment` 幂等补齐 `zt_ever` 等 6 列、初始化快讯库与垫片、生成离线估值页与 `ops_status.json`，确保新版全 19 插件零报错开箱。
2. **内置权威技能免全量复制**：`battle-panel` 已随面板内置热更新，无需再将整个目录复制到全局 skills 或手写 `workspace.json`；如用户需要在外部宿主对话中快速唤起，可在面板设置中按需安装极轻门牌（`SKILL.md` <= 30 行 + 3 行 `locator.json` 指向 `state/launcher.json` 与面板端口）。
3. **向用户回报**：清晰列出找到的旧数据包路径、总体积、最新交易日与已完成的底座自愈项，提示用户：
   > ✅ 旧数据包已安全迁移并完成新版底座自愈！现在切回 BattlePanel 引导窗口，页面会自动识别并亮起绿色就绪横幅，直接点击「进入作战面板 →」即可看盘（原旧目录文件未被删除）。
