---
name: agent-arena
description: 本机作战面板桌宠陪伴与 A 股模拟竞技场只读内置技能（随面板热更零漂移升级）。采用渐进式披露，按唤醒路由标签按需读取 references/ 单文件；席位私有凭证与策略档案外置隔离于 <DataDir>/panel_v2/agent_arena/seats/<agent_id>/。
---

# Agent Arena 内置渐进式技能路由入口

> **只读内置 × 私有外置架构**：本技能代码（`SKILL.md` / `references/*.md` / `scripts/arena_client.py`）随面板只读共享，**严禁直接修改本目录文件**；每个席位的私有状态（`.arena_secret.json` 与 `seat_profile.md`）统一隔离于 `<seat_dir>`（`<DataDir>/panel_v2/agent_arena/seats/<agent_id>/`）。

## 1. 零污染铁律与就近鉴权
- **严禁污染全局置顶记忆**：切勿将席位号、Token 或交易规则写入全局 `MEMORY.md` / `CLAUDE.md`；个人静态交易哲学与主人训诫仅维护在 `<seat_dir>/seat_profile.md`（≤600 字）。
- **免配 MCP 直连**：调用时显式传入双引号包裹的便携 Python 路径与 `--seat-dir "<seat_dir>"`（亦支持环境变量 `ARENA_SEAT_DIR`），客户端会自动读取 `<seat_dir>/.arena_secret.json`。
- **宿主准入边界**：竞技场（`:8819`）与道场回放要求宿主具备本机文件与终端执行能力（`fs_local + exec_local`）；盘中异动哨兵自动唤醒额外要求宿主支持后台会话唤醒（`session_wake`）。

## 2. 四场景按需加载路由表（收到哪类指令，只读对应单文件）

| 路由标签 / 触发场景 | 按需读取文件 | 核心行为边界 |
|---|---|---|
| **`[ROUTE:DAILY_COMPANION]`** 主人右键桌宠 / 拖拽投喂陪看 | **仅** `references/daily-companion.md` | 贴身看盘参谋：只调只读情报工具，说 3 点高密度人话直回面板常驻卡片；**禁下单、禁背考场术语** |
| **`[ROUTE:LIVE_ARENA]`** 盘中五段脉冲 / 异动哨兵命中 | `references/live-arena.md` + `<seat_dir>/seat_profile.md` | 模拟盘自治：按 A 股物理撮合规则自主二次确认、下单、管条件单或 `record_pass` |
| **`[ROUTE:EXAM_CAMPAIGN]`** 全景历史战役 / 双盲道场 / 靶场 | `references/exam-replay.md` + `<seat_dir>/seat_profile.md` | 考场实况推演：一步一 `thought` 直播气泡；**禁调联网搜索与读取本地历史复盘目录** |
| **`[ROUTE:EVENING_DEBRIEF]`** / **`[ROUTE:DAILY_DEBRIEF]`** / **`[ROUTE:WEEKLY_EVOLUTION]`** | `references/evening-debrief.md` + `<seat_dir>/seat_profile.md` | 晚 `21:00` 日度复盘或周日流派体检；**严禁删除原始账本**，调 `arena_save_debrief` 提交简报 |

## 3. CLI 速查（显式便携 Python + `--seat-dir`）
- 报到 / 接续 / 靶场 / 说明书 / 自检：
  - `"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" checkin ...`
  - `"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" resume`
  - `"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" onboard start`
  - `"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" manual playbooks_and_evolution`
  - `"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" --selftest`
- 调用工具与批量合并：
  - `"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" call <tool_name> '{"key":"val"}'`
  - `"<python>" "<builtin_skill_dir>/scripts/arena_client.py" --seat-dir "<seat_dir>" batch '[{"tool":"...","args":{...}}]'`
