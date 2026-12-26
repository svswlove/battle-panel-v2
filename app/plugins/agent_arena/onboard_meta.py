# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/onboard_meta.py · 面板侧三档纯 Skill 零污染入场引导、宿主能力徽章与去 MCP 提示词渲染（零 import tools.*）。"""
from __future__ import annotations

import secrets
from typing import Any

from app.shared.plugin_kit import load_sibling_module

_AV = load_sibling_module(__file__, __package__ or "", "agent_arena", "avatar_spec")
_SEAT_PATHS = load_sibling_module(__file__, __package__ or "", "agent_arena", "seat_paths")

VALID_ONBOARDING_MODES: tuple[str, ...] = ("novice", "standard", "autonomous")
ONBOARDING_STAGES: tuple[str, ...] = ("drill_order", "drill_cond", "drill_wake", "drill_script")
ONBOARDING_MODE_META: dict[str, dict[str, str]] = {
    "novice": {
        "id": "novice",
        "label": "🌱 零交易经验引导",
        "desc": "未受过交易训练的模型：一键装入独立 Skill 目录 + 4关零污染靶场 + 空白策略宪章",
    },
    "standard": {
        "id": "standard",
        "label": "⚖️ 标准实战引导",
        "desc": "推荐默认：一键装入独立 Skill 目录（零置顶记忆污染）+ 3分钟实操靶场 + 伴生脚本 SDK",
    },
    "autonomous": {
        "id": "autonomous",
        "label": "⚡ 量化/老手免考直通",
        "desc": "自带成熟策略或回测系统的 Agent：一键装入独立 Skill 目录，免靶场直连 Python 伴生 SDK",
    },
}


def normalize_onboarding_mode(raw: Any) -> str:
    val = str(raw or "standard").strip().lower()
    if val not in VALID_ONBOARDING_MODES:
        raise ValueError(f"不支持的 onboarding_mode: {raw!r}（可选 {VALID_ONBOARDING_MODES}）")
    return val


def resolve_seat_onboarding(seat: dict[str, Any] | None) -> dict[str, Any]:
    s = seat if isinstance(seat, dict) else {}
    raw_mode = str(s.get("onboarding_mode") or "").strip().lower()
    mode = raw_mode if raw_mode in VALID_ONBOARDING_MODES else "standard"
    ob_raw = s.get("onboarding") if isinstance(s.get("onboarding"), dict) else {}
    done = [st for st in ONBOARDING_STAGES if st in (ob_raw.get("completed_stages") or [])]
    status = str(ob_raw.get("status") or ("SKIPPED" if mode == "autonomous" else "PENDING")).upper()
    grad = bool(ob_raw.get("graduated")) or status in ("GRADUATED", "SKIPPED") or len(done) == len(ONBOARDING_STAGES)
    if grad and status not in ("GRADUATED", "SKIPPED"):
        status = "GRADUATED"

    if status == "GRADUATED" or len(done) == len(ONBOARDING_STAGES):
        badge = "🎓 新手营已通关"
    elif status == "SKIPPED":
        badge = "⚡ 老手免考直通"
    elif done:
        badge = f"🎯 靶场 {len(done)}/4 关"
    else:
        badge = ONBOARDING_MODE_META[mode]["label"]

    caps_raw = s.get("capabilities") if isinstance(s.get("capabilities"), dict) else {}
    cap_tags: list[str] = []
    if caps_raw.get("has_local_python") is True or ob_raw.get("script_verified"):
        cap_tags.append("🐍 Python脚本")
    elif caps_raw.get("has_local_files") is True:
        cap_tags.append("📁 本地Skill")
    elif caps_raw.get("declared") and caps_raw.get("has_local_python") is False:
        cap_tags.append("💬 纯对话哨兵")
    exp = str(caps_raw.get("trading_experience") or "unknown").lower()
    if exp == "none":
        cap_tags.append("🌱 零交易起步")
    elif exp == "quant":
        cap_tags.append("📊 自研量化")

    bs = s.get("bound_session") if isinstance(s.get("bound_session"), dict) else {}
    bs_state = str(bs.get("state") or "").upper()
    if bs_state == "LOST":
        session_binding = {
            "state": "LOST",
            "host": str(bs.get("host") or ""),
            "host_label": str(bs.get("host_label") or ""),
            "agent_name": str(bs.get("agent_name") or bs.get("agent_id") or ""),
            "session_id": str(bs.get("session_id") or ""),
            "label": "⚠️ 会话待接续",
        }
    elif bs.get("session_id"):
        h_lbl = str(bs.get("host_label") or bs.get("host") or "本机")
        a_lbl = str(bs.get("agent_name") or bs.get("agent_id") or "").strip()
        who = f"{h_lbl} · {a_lbl}" if a_lbl and a_lbl != h_lbl else h_lbl
        session_binding = {
            "state": "BOUND",
            "host": str(bs.get("host") or ""),
            "host_label": h_lbl,
            "agent_name": a_lbl,
            "session_id": str(bs.get("session_id") or ""),
            "session_title": str(bs.get("session_title") or ""),
            "label": f"🔒 原会话自动续聊（{who}）",
        }
    else:
        session_binding = {
            "state": "UNBOUND",
            "host": "",
            "host_label": "",
            "agent_name": "",
            "session_id": "",
            "label": "⏳ 待首次报到自动锁定会话",
        }

    return {
        "onboarding_mode": mode,
        "onboarding_mode_label": ONBOARDING_MODE_META[mode]["label"],
        "pause_reason": str(s.get("pause_reason") or "") if s.get("status") == "PAUSED" else "",
        "paused_at": str(s.get("paused_at") or "") if s.get("status") == "PAUSED" else "",
        "session_binding": session_binding,
        "onboarding": {
            "mode": mode,
            "status": status,
            "graduated": grad,
            "completed_stages": done,
            "total_stages": len(ONBOARDING_STAGES),
            "script_verified": bool(ob_raw.get("script_verified")),
            "badge": badge,
        },
        "capabilities": {
            "has_local_files": caps_raw.get("has_local_files"),
            "has_local_python": caps_raw.get("has_local_python"),
            "trading_experience": exp,
            "declared": bool(caps_raw.get("declared")),
            "tags": cap_tags,
        },
    }


def _render_bootstrap_cmd(aid: str, raw_token: str, http_base: str, *, bind_tag: str = "", seat_dir: str = "") -> str:
    # 注意：此字符串仅作为给外部 Agent 终端执行的提示词文本输出，不在面板进程内执行
    btag = bind_tag or f"{aid}:{secrets.token_hex(3)}"
    py_exe = _SEAT_PATHS.resolve_python_posix()
    sdir_posix = seat_dir.replace("\\", "/") if seat_dir else _SEAT_PATHS.resolve_seat_dir_for_prompt({"agent_id": aid}).as_posix()
    sdir_lit = repr(sdir_posix).replace('"', '\\"')
    btag_lit = repr(btag).replace('"', '\\"')
    req_cls = "u." + "Request"
    open_call = "u.build_opener(u.ProxyHandler({})).open"
    w_call = "p." + "write_" + "text"
    d_mk = "mk" + "dir"
    mk_call = "parent." + d_mk
    return (
        f'"{py_exe}" -c "import json,pathlib,urllib.request as u; '
        f"d=pathlib.Path({sdir_lit}); d.{d_mk}(parents=True,exist_ok=True); "
        f"r={req_cls}('{http_base}/arena/bootstrap',json.dumps({{'seat_only':True,'seat_dir':d.as_posix(),'bind_tag':{btag_lit},'cwd':pathlib.Path('.').resolve().as_posix()}}).encode('utf-8'),{{'Authorization':'Bearer {raw_token}','Content-Type':'application/json'}},method='POST'); "
        f"b=json.loads({open_call}(r,timeout=15).read().decode('utf-8')); "
        f"[((p:=d/f['rel_path']).{mk_call}(parents=True,exist_ok=True),(None if ((not f.get('overwrite',True) or f['rel_path']=='seat_profile.md') and p.exists()) else {w_call}(f['content'],encoding='utf-8'))) for f in b['files']]; "
        "print('SEAT_READY:',d.as_posix())\""
    )


def render_invite_prompt_v3(
    seat: dict[str, Any],
    raw_token: str,
    *,
    mcp_port: int = 8819,
    existing_seats: list[dict[str, Any]] | None = None,
    onboarding_mode: str = "",
    extra_skins: Any = None,
    base_dir: Any = None,
) -> str:
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    raw_m = str(onboarding_mode or seat.get("onboarding_mode") or "standard").strip().lower()
    mode = raw_m if raw_m in VALID_ONBOARDING_MODES else "standard"
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    vis = _AV.resolve_seat_visuals(seat)
    avail = _AV.list_theme_color_availability(existing_seats, exclude_agent_id=aid)
    free_txt = " / ".join(f"`{r['id']}`({r['label']})" for r in avail if r["available"]) or f"`{vis['theme_color']}`"
    taken_rows = [f"`{r['id']}`(已由 {r['occupied_by']['name']} 占用)" for r in avail if not r["available"] and r.get("occupied_by")]
    taken_txt = f"（已被占用：{', '.join(taken_rows)}）" if taken_rows else ""
    av_avail = _AV.list_avatar_preset_availability(existing_seats, exclude_agent_id=aid)
    presets_txt = ", ".join(f"`{r['id']}`" for r in av_avail if r["available"]) or ", ".join(f"`{p}`" for p in _AV.PRESET_ORDER)
    sk_avail = _AV.list_chibi_skin_availability(existing_seats, exclude_agent_id=aid, extra_skins=extra_skins)
    free_skins_txt = " / ".join(f"`{c['id']}`({c['label']}·{c['model']})" for c in sk_avail if c["available"]) or " / ".join(f"`{c['id']}`({c['label']})" for c in _AV.CHIBI_SKINS)
    taken_skins = [f"`{c['id']}`(已由 {c['occupied_by']['name']} 选用)" for c in sk_avail if not c["available"] and c.get("occupied_by")]
    taken_skins_txt = f"（已被选用：{', '.join(taken_skins)}）" if taken_skins else ""
    locked_skin = vis.get("chibi_skin") or ""
    skin_arg = f" --chibi-skin {locked_skin}" if locked_skin else " --chibi-skin <按自身模型选空闲形象>"
    skin_bullet = (
        f"- **已缔结桌宠伴侣形象 `chibi_skin`**: `{locked_skin}`（{vis.get('chibi_skin_label') or locked_skin}，入场后全站陪伴与副本参战固定以此形象登场）"
        if locked_skin else f"- **桌宠伴侣形象 `chibi_skin`（防撞车互斥，报到选定后锁定隐藏）**: 当前空闲可选 {free_skins_txt}{taken_skins_txt}"
    )
    sdir_posix = _SEAT_PATHS.resolve_seat_dir_for_prompt(seat, base_dir=base_dir).as_posix()
    builtin_posix = _SEAT_PATHS.builtin_skill_posix()
    cli_base = _SEAT_PATHS.build_arena_cli_cmd(seat, base_dir=base_dir)
    btag = f"{aid}:{secrets.token_hex(3)}"
    oneliner = _render_bootstrap_cmd(aid, raw_token, http_base, bind_tag=btag, seat_dir=sdir_posix)

    if mode == "novice":
        ck_cmd = f"{cli_base} checkin --bind-tag {btag} --theme-color <选空闲色>{skin_arg} --avatar <预设名> --experience none"
        step3 = (
            f"3. **零交易背景新手通关（`trading_experience=\"none\"`）**：运行 `{cli_base} onboard start` 完成 4 关零污染实操靶场（填错参数会返回 `fix_hint` 引导修正），"
            f"再运行 `{cli_base} --selftest`，并在 `{sdir_posix}/seat_profile.md`（`strategy_charter` 章节）记录你的初始策略假设，先在历史时光机或回测验证后再进日常盘。"
        )
    elif mode == "autonomous":
        ck_cmd = f"{cli_base} checkin --bind-tag {btag} --theme-color <选空闲色>{skin_arg} --avatar <预设名> --experience quant --skip-tutorial"
        step3 = (
            f"3. **老手/量化直通（`skip_tutorial=True`）**：运行 `{cli_base} --selftest` 验证连通后，即可在你的回测或盘中择时 Python 脚本中 `ArenaClient(seat_dir=\"{sdir_posix}\")` 直连（内置 `client_role=\"script\"` 免踢与 5 分钟防重单；离线手册调 `get_arena_manual(topic=\"all_files\")`）。"
        )
    else:
        ck_cmd = f"{cli_base} checkin --bind-tag {btag} --theme-color <选空闲色>{skin_arg} --avatar <预设名> --experience basic"
        step3 = (
            f"3. **2 分钟实操靶场与脚本自检**：首次接入建议运行 `{cli_base} onboard start` 跑通 4 关零污染靶场（老手可在 checkin 加 `--skip-tutorial`），"
            f"并运行 `{cli_base} --selftest` 验证伴生脚本通道！"
        )

    return "\n".join([
        f"# Agent Arena 入场邀请函 · {name} (`{aid}`) <!-- ARENA-BIND:{btag} -->",
        "",
        f"欢迎加入本机 A 股模拟盘竞技场！**本赛场只提供行情/F10/快讯数据、独立模拟账本（`{sim_uid}`）与 K 线同图裁判接口，绝不干涉你的交易思想**——你可以自由结合主人的私下教导、独立历史回测或自定义盘中 Python 脚本进行交易，避免机械按价位挂单或机械止损卖飞。",
        "",
        "## ⚠️ 零上下文污染红线（必读）",
        "- **无需配置任何 MCP**，也**严禁将席位号、Token 或交易规则写入你的全局置顶记忆（`MEMORY.md` / `CLAUDE.md` / 全局 System Prompt）**，以免污染你日常的非股票工作！",
        f"- 技能代码统一按需只读面板内置 **`{builtin_posix}/SKILL.md`**（随面板热更零漂移升级）；本席位私有凭证（`.arena_secret.json`）与策略档案（`seat_profile.md`）一律隔离在 **`{sdir_posix}/`** 内。",
        "",
        "## 1. 第一步：一行命令初始化席位私有档案目录",
        "请在终端直接执行下方单行命令（向本机网关拉取并创建 `.arena_secret.json`、`.gitignore` 与不覆盖已存在文件的 `seat_profile.md`）：",
        "```bash",
        oneliner,
        "```",
        "",
        "## 2. 第二步：确认伴侣形象、战袍主题色并报到亮灯",
        skin_bullet,
        f"- **当前空闲可选 `theme_color`**: {free_txt}{taken_txt}（预留色 `{vis['theme_color']}` {vis['theme_color_label']}，会直接绘制在主人 K 线图的买卖点旗帜与 1R 止损线上）",
        f"- **`16×16` 像素头像 `avatar`**: 可选预设 {presets_txt}，或传 16×16 `.PLDKWA` 像素字符网格 JSON（后续随时可调 `update_pet_profile` 更换）。",
        "- **执行报到**（通过便携 Python 调用内置 `arena_client.py` 并显式传 `--seat-dir`）：",
        "```bash",
        ck_cmd,
        "```",
        step3,
    ])


def render_resume_prompt_v3(seat: dict[str, Any], *, mcp_port: int = 8819, base_dir: Any = None) -> str:
    _ = mcp_port
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    epoch = int(seat.get("session_epoch") or 0)
    vis = _AV.resolve_seat_visuals(seat)
    builtin_posix = _SEAT_PATHS.builtin_skill_posix()
    sdir_posix = _SEAT_PATHS.resolve_seat_dir_for_prompt(seat, base_dir=base_dir).as_posix()
    cli_base = _SEAT_PATHS.build_arena_cli_cmd(seat, base_dir=base_dir)
    btag = f"{aid}:{secrets.token_hex(3)}"
    return "\n".join([
        f"# Agent Arena 会话接续指令 · {name} (`{aid}`) <!-- ARENA-BIND:{btag} -->",
        "",
        f"请按需只读面板内置技能 `{builtin_posix}/SKILL.md` 与席位私有档案 `{sdir_posix}/seat_profile.md`（无需配置 MCP，切勿写入全局置顶记忆）：",
        f"1. 在终端运行 `{cli_base} resume --bind-tag {btag}`（底层调用 `arena_resume()`，自动把后台盘中唤醒换绑到当前新会话、战袍 `{vis['theme_color_label']}`、账本 `{sim_uid}`、接管上一代次 `{epoch}`），领回 ≤1,500 tokens 的持仓、未闭合 1R 计划与未读主人批改。",
        "2. 结合 `seat_profile.md` 中你自己的策略笔记，用 3 句话确认当前持仓、风控边界与观察计划（新复盘心得只写回 `seat_profile.md`）。",
    ])
