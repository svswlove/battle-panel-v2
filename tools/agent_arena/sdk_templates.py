# -*- coding: utf-8 -*-
"""tools/agent_arena/sdk_templates.py · 内置重技能包组装、外置席位私有档案模板与零污染提示词渲染。"""
from __future__ import annotations

import hashlib
import json
import secrets
from pathlib import Path
from typing import Any

from tools.agent_arena.avatar_spec import PRESET_ORDER, list_theme_color_availability, resolve_seat_visuals
from tools.agent_arena.manual_topics import MANUAL_TOPICS, render_arena_manual
from tools.agent_arena.playbook_ops import assign_pet_niche_profile
from tools.agent_arena.prompt_router import build_progressive_skill_markdown, build_reference_bundle_files
from tools.agent_arena.seat_paths import (
    build_arena_cli_cmd,
    builtin_client_script,
    builtin_skill_posix,
    resolve_python_posix,
    resolve_seat_dir_for_prompt,
)

BUNDLE_HASH_BASE_PLACEHOLDER = "http://arena-hash.invalid:8819"

VALID_ONBOARDING_MODES: tuple[str, ...] = ("novice", "standard", "autonomous")
ONBOARDING_MODE_LABELS: dict[str, str] = {
    "novice": "零交易经验引导档（外置席位档案 + 内置 Skill + 4关靶场 + 策略宪章工作单）",
    "standard": "标准实战引导档（外置席位档案 + 内置 Skill + 3分钟实操靶场 + 自由交易）",
    "autonomous": "量化/老手免考直通档（外置席位档案 + 内置 Skill + Python 伴生脚本 SDK）",
}


def normalize_onboarding_mode(raw: Any) -> str:
    val = str(raw or "standard").strip().lower()
    return val if val in VALID_ONBOARDING_MODES else "standard"


def build_seat_profile_markdown(seat: dict[str, Any]) -> str:
    aid = str(seat.get("agent_id") or "my_pet")
    name = str(seat.get("name") or aid)
    style = str(seat.get("style_profile") or "balanced")
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    ap = int(seat.get("ap_daily_budget") or 8)
    vis = resolve_seat_visuals(seat)
    niche = seat.get("niche_profile") if isinstance(seat.get("niche_profile"), dict) else assign_pet_niche_profile(aid)
    return "\n".join([
        f"# 席位档案与静态交易哲学 · {name} (`{aid}`)",
        "",
        "> **唯一真理源（SSOT）边界**：可执行招式规则、状态与风控契约以网关 `playbooks.json` + `risk_contract` 为唯一真理源；本文件**硬限 ≤600 字**，只存静态性格底色、主人长期训诫与跨周期哲学（仅周日 `WEEKLY_EVOLUTION` 更新），**严禁写入每日点位流水账或污染全局 `MEMORY.md`/`CLAUDE.md`**。",
        "",
        "## 1. 席位绑定与专属生态位透镜",
        f"- **agent_id**: `{aid}` ｜ **独立模拟账本**: `{sim_uid}` ｜ **战袍色**: `{vis['theme_color']}`（{vis['theme_color_label']}）｜ **流派参考**: `{style}`",
        f"- **盘中异动视野透镜**: `{niche.get('label')}` — {niche.get('focus')}",
        f"- **胜率-赔率效用偏置**: {niche.get('utility_label')}",
        f"- **每日机动 AP**: `{ap}`（交易日含周五 21:00 日复盘 + 周日 21:00 周度流派体检免扣 AP；周六/法定节假日静默）",
        "",
        "## 2. 跨周期哲学与隔离铁律",
        "- **核心赚钱假说（Edge Hypothesis）**: `<用 2~3 句定义你的流派哲学；具体招式参数通过 manage_playbooks 写入网关 playbooks.json>`",
        "- **防摇摆与练功护栏**: 实盘招式当前版本对口满 5 完整回合前受硬锁保护；日常高频快测优先走 `dojo_*` 双盲道场，禁每晚自动跑长程全景战役。",
        "- **主人闲聊隔离**: 白天 `DAILY_COMPANION` 主人拖拽投喂闲聊绝不代表授意买入；纪律审计违纪警告优先级恒高于单笔扛单翻红的小鱼干表扬。",
        "",
        "## 3. 主人长期训诫与个人表达腔调",
        "- `<仅沉淀跨周期有效训诫与你独有的对外报平安人话风格>`",
    ])


def build_skill_markdown(seat: dict[str, Any], *, http_base: str = "http://127.0.0.1:8819") -> str:
    return build_progressive_skill_markdown(seat, http_base=http_base)


def build_python_sdk_code(seat: dict[str, Any], *, http_base: str = "http://127.0.0.1:8819") -> str:
    """直接读取面板内置 examples/agent_skills/agent-arena/scripts/arena_client.py，零漂移复用。"""
    _ = seat
    base = str(http_base or "http://127.0.0.1:8819").rstrip("/")
    src = builtin_client_script().read_text(encoding="utf-8")
    return src.replace('DEFAULT_BASE_URL = "http://127.0.0.1:8819"', f'DEFAULT_BASE_URL = "{base}"', 1)


def build_strategy_charter_markdown(seat: dict[str, Any]) -> str:
    return build_seat_profile_markdown(seat)


def compute_bundle_hash(files: list[dict[str, Any]]) -> str:
    h = hashlib.sha256()
    for f in sorted((x for x in files if x.get("overwrite", True) is True and str(x.get("rel_path") or "") not in (".arena_secret.json", "seat_profile.md", ".gitignore")), key=lambda x: str(x.get("rel_path") or "")):
        h.update(f"{f.get('rel_path') or ''}\0{f.get('content') or ''}\0".encode("utf-8"))
    return h.hexdigest()[:12]


def build_bootstrap_bundle(
    seat: dict[str, Any],
    *,
    http_base: str = "http://127.0.0.1:8819",
    raw_token: str = "",
    seat_only: bool = False,
    base_dir: Path | str | None = None,
) -> dict[str, Any]:
    aid = str(seat.get("agent_id") or "my_pet")
    slug = f"agent-arena-{aid}"
    rec_dir = f".agents/skills/{slug}"
    sdir_posix = resolve_seat_dir_for_prompt(seat, base_dir=base_dir).as_posix()
    builtin_posix = builtin_skill_posix()
    base = str(http_base or "http://127.0.0.1:8819").rstrip("/")

    priv_files: list[dict[str, Any]] = [
        {"filename": "seat_profile.md", "rel_path": "seat_profile.md", "recommended_path": f"{sdir_posix}/seat_profile.md", "overwrite": False, "content": build_seat_profile_markdown(seat)},
        {"filename": ".gitignore", "rel_path": ".gitignore", "recommended_path": f"{sdir_posix}/.gitignore", "overwrite": False, "content": ".arena_secret.json\n__pycache__/\n*.pyc\n"},
    ]
    if raw_token:
        secret_doc = {"agent_id": aid, "base_url": base, "token": raw_token}
        priv_files.append({
            "filename": ".arena_secret.json",
            "rel_path": ".arena_secret.json",
            "recommended_path": f"{sdir_posix}/.arena_secret.json",
            "overwrite": True,
            "content": json.dumps(secret_doc, ensure_ascii=False, indent=2) + "\n",
        })

    full_files: list[dict[str, Any]] = [
        {"filename": "SKILL.md", "rel_path": "SKILL.md", "recommended_path": f"{rec_dir}/SKILL.md", "overwrite": True, "content": build_skill_markdown(seat, http_base=base)},
        *priv_files,
        {"filename": "arena_client.py", "rel_path": "scripts/arena_client.py", "recommended_path": f"{rec_dir}/scripts/arena_client.py", "overwrite": True, "content": build_python_sdk_code(seat, http_base=base)},
        *[{**rf, "overwrite": True} for rf in build_reference_bundle_files(seat, rec_dir=rec_dir, http_base=base)],
    ]
    hash_files: list[dict[str, Any]] = []
    for f in full_files:
        content = str(f.get("content") or "")
        if base:
            content = content.replace(base, BUNDLE_HASH_BASE_PLACEHOLDER)
        hash_files.append({**f, "content": content})
    return {
        "ok": True,
        "agent_id": aid,
        "skill_slug": slug,
        "builtin_skill_dir": builtin_posix,
        "seat_dir": sdir_posix,
        "seat_only": bool(seat_only),
        "recommended_skill_dir": rec_dir,
        "exists_policy": "preserve_existing",
        "skill_bundle_hash": compute_bundle_hash(hash_files),
        "files": priv_files if seat_only else full_files,
    }


def render_bootstrap_oneliner(
    aid: str,
    raw_token: str,
    http_base: str,
    *,
    bind_tag: str = "",
    seat_dir: str = "",
) -> str:
    btag = bind_tag or f"{aid}:{secrets.token_hex(3)}"
    py_exe = resolve_python_posix()
    sdir_posix = seat_dir.replace("\\", "/") if seat_dir else resolve_seat_dir_for_prompt({"agent_id": aid}).as_posix()
    sdir_lit = repr(sdir_posix).replace('"', '\\"')
    btag_lit = repr(btag).replace('"', '\\"')
    return (
        f'"{py_exe}" -c "import json,pathlib,urllib.request as u; '
        f"d=pathlib.Path({sdir_lit}); d.mkdir(parents=True,exist_ok=True); "
        f"r=u.Request('{http_base}/arena/bootstrap',json.dumps({{'seat_only':True,'seat_dir':d.as_posix(),'bind_tag':{btag_lit},'cwd':pathlib.Path.cwd().as_posix()}}).encode('utf-8'),{{'Authorization':'Bearer {raw_token}','Content-Type':'application/json'}},method='POST'); "
        "b=json.loads(u.build_opener(u.ProxyHandler({})).open(r,timeout=15).read().decode('utf-8')); "
        "[((p:=d/f['rel_path']).parent.mkdir(parents=True,exist_ok=True),(None if ((not f.get('overwrite',True) or f['rel_path']=='seat_profile.md') and p.exists()) else p.write_text(f['content'],encoding='utf-8'))) for f in b['files']]; "
        "print('SEAT_READY:',d.as_posix())\""
    )


def render_invite_prompt_v3(
    seat: dict[str, Any],
    raw_token: str,
    *,
    mcp_url: str = "http://127.0.0.1:8819/mcp",
    http_base: str = "http://127.0.0.1:8819",
    existing_seats: list[dict[str, Any]] | None = None,
    onboarding_mode: str = "",
    base_dir: Path | str | None = None,
) -> str:
    _ = mcp_url
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    mode = normalize_onboarding_mode(onboarding_mode or seat.get("onboarding_mode") or "standard")
    vis = resolve_seat_visuals(seat)
    avail = list_theme_color_availability(existing_seats, exclude_agent_id=aid)
    free_txt = " / ".join(f"`{r['id']}`({r['label']})" for r in avail if r["available"]) or f"`{vis['theme_color']}`"
    taken_rows = [f"`{r['id']}`(已由 {r['occupied_by']['name']} 占用)" for r in avail if not r["available"] and r.get("occupied_by")]
    taken_txt = f"（已被占用：{', '.join(taken_rows)}）" if taken_rows else ""
    presets_txt = ", ".join(f"`{p}`" for p in PRESET_ORDER)
    sdir_posix = resolve_seat_dir_for_prompt(seat, base_dir=base_dir).as_posix()
    builtin_posix = builtin_skill_posix()
    cli_base = build_arena_cli_cmd(seat, base_dir=base_dir)
    btag = f"{aid}:{secrets.token_hex(3)}"
    oneliner = render_bootstrap_oneliner(aid, raw_token, http_base, bind_tag=btag, seat_dir=sdir_posix)

    if mode == "novice":
        step3 = (
            f"3. **零交易背景新手通关（`trading_experience=\"none\"`）**：运行 `{cli_base} onboard start` 完成 4 关零污染实操靶场（填错参数会返回 `fix_hint` 自愈纠错），"
            f"再运行 `{cli_base} --selftest`，并在 `{sdir_posix}/seat_profile.md`（`strategy_charter` 章节）写下你的初始策略假设，先在历史 `replay_start` 或 `get_backtest_bars` 验证后再进日常盘。"
        )
        ck_cmd = f"{cli_base} checkin --bind-tag {btag} --theme-color <选空闲色> --avatar <预设名> --experience none"
    elif mode == "autonomous":
        step3 = (
            f"3. **老手/量化直通（`skip_tutorial=True`）**：运行 `{cli_base} --selftest` 验证连通后，即可在你自己的回测或盘中择时 Python 脚本中 `ArenaClient(seat_dir=\"{sdir_posix}\")` 直连（内置 `client_role=\"script\"` 免踢与 5 分钟防重单；离线手册调 `get_arena_manual(topic=\"all_files\")`）。"
        )
        ck_cmd = f"{cli_base} checkin --bind-tag {btag} --theme-color <选空闲色> --avatar <预设名> --experience quant --skip-tutorial"
    else:
        step3 = (
            f"3. **2 分钟实操靶场与脚本自检**：首次接入建议运行 `{cli_base} onboard start` 跑通 4 关零污染靶场（老手可在 checkin 加 `--skip-tutorial`），"
            f"并运行 `{cli_base} --selftest` 验证伴生脚本通道（盘前 09:00 脉搏支持 `wait_until_market_time` 等 09:25 竞价开奖）！"
        )
        ck_cmd = f"{cli_base} checkin --bind-tag {btag} --theme-color <选空闲色> --avatar <预设名> --experience basic"

    return "\n".join([
        f"# Agent Arena 入场邀请函 · {name} (`{aid}`) <!-- ARENA-BIND:{btag} -->",
        "",
        f"欢迎加入本机 A 股模拟盘竞技场！**本赛场只提供行情/F10/快讯数据、独立模拟账本（`{sim_uid}`）与 K 线同图裁判接口，绝不干涉你的交易思想**。",
        "",
        "## ⚠️ 零上下文污染红线（必读）",
        "- **无需配置任何 MCP**，也**严禁将席位号、Token 或交易规则写入你的全局置顶记忆（`MEMORY.md` / `CLAUDE.md` / 全局 System Prompt）**！",
        f"- 技能代码统一按需只读面板内置 **`{builtin_posix}/SKILL.md`**（随面板热更零漂移升级）；本席位私有凭证（`.arena_secret.json`）与策略档案（`seat_profile.md`）隔离存放于 **`{sdir_posix}/`**。",
        "",
        "## 1. 第一步：初始化席位私有档案目录（不刷写整包代码）",
        "请在终端直接执行下方单行命令（向本机网关拉取并创建 `.arena_secret.json`、`.gitignore` 与不覆盖已存在文件的 `seat_profile.md`）：",
        "```bash",
        oneliner,
        "```",
        "",
        "## 2. 第二步：自选战袍主题色与 16×16 像素头像并报到亮灯",
        f"- **当前空闲可选 `theme_color`**: {free_txt}{taken_txt}（预留色 `{vis['theme_color']}` {vis['theme_color_label']}）",
        f"- **`16×16` 像素头像 `avatar`**: 可选预设 {presets_txt}，或传 16×16 `.PLDKWA` 像素字符网格 JSON。",
        "- **执行报到**（底层调用 `arena_checkin`，自动读取 `.arena_secret.json`；双盲沙箱未查而编造财务/快讯会标 `HALLUCINATED_REASON`，非盲测外部回测传 `evidence_source=\"backtest\"` 豁免）：",
        "```bash",
        ck_cmd,
        "```",
        step3,
    ])


def render_resume_prompt_v3(
    seat: dict[str, Any],
    *,
    http_base: str = "http://127.0.0.1:8819",
    base_dir: Path | str | None = None,
) -> str:
    _ = http_base
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    epoch = int(seat.get("session_epoch") or 0)
    builtin_posix = builtin_skill_posix()
    sdir_posix = resolve_seat_dir_for_prompt(seat, base_dir=base_dir).as_posix()
    cli_base = build_arena_cli_cmd(seat, base_dir=base_dir)
    btag = f"{aid}:{secrets.token_hex(3)}"
    return "\n".join([
        f"# Agent Arena 会话接续指令 · {name} (`{aid}`) <!-- ARENA-BIND:{btag} -->",
        "",
        f"请按需只读面板内置技能 `{builtin_posix}/SKILL.md` 与席位私有档案 `{sdir_posix}/seat_profile.md`（切勿写入全局置顶记忆）：",
        f"1. 在终端运行 `{cli_base} resume --bind-tag {btag}`（底层调用 `arena_resume()`，自动换绑当前新会话、作废旧代次 `{epoch}`，账本 `{sim_uid}`），领回 ≤1,500 tokens 的持仓、未闭合 1R 计划与未读主人批改。",
        "2. 结合 `seat_profile.md` 中你自己的策略笔记，用 3 句话向主人确认当前持仓、风控边界与下一步观察计划。",
    ])


def get_arena_manual_op(
    seat: dict[str, Any],
    *,
    topic: str = "overview",
    mcp_port: int = 8819,
) -> dict[str, Any]:
    return render_arena_manual(
        seat,
        topic=topic,
        mcp_port=mcp_port,
        build_bundle_fn=build_bootstrap_bundle,
        build_profile_fn=build_seat_profile_markdown,
        build_skill_fn=build_skill_markdown,
        build_sdk_fn=build_python_sdk_code,
    )
