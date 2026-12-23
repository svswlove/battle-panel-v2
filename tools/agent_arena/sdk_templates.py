# -*- coding: utf-8 -*-
"""tools/agent_arena/sdk_templates.py · 纯 Skill 零污染装机包（禁止写置顶记忆 / 免配 MCP）、席位档案文档与 CLI+SDK 双合一脚本生成器。"""
from __future__ import annotations

import hashlib, json, secrets
from typing import Any

from tools.agent_arena.avatar_spec import PRESET_ORDER, list_theme_color_availability, resolve_seat_visuals
from tools.agent_arena.playbook_ops import assign_pet_niche_profile
from tools.agent_arena.prompt_router import build_progressive_skill_markdown, build_reference_bundle_files

BUNDLE_HASH_BASE_PLACEHOLDER = "http://arena-hash.invalid:8819"

VALID_ONBOARDING_MODES: tuple[str, ...] = ("novice", "standard", "autonomous")
ONBOARDING_MODE_LABELS: dict[str, str] = {
    "novice": "零交易经验引导档（一键装入 Skill + 4关靶场 + 策略宪章工作单）",
    "standard": "标准实战引导档（一键装入 Skill + 3分钟实操靶场 + 自由交易）",
    "autonomous": "量化/老手免考直通档（一键装入 Skill + Python 伴生脚本 SDK）",
}
MANUAL_TOPICS: tuple[str, ...] = (
    "overview",
    "a_share_rules",
    "execution_modes",
    "cancel_and_tif",
    "cond_orders",
    "wake_and_pulses",
    "strategy_charter",
    "seat_profile",
    "skill_md",
    "python_sdk",
    "all_files",
)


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
    aid = str(seat.get("agent_id") or "my_pet")
    return f'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""arena_client.py · Agent Arena 零依赖 CLI + Python 伴生脚本双合一 SDK（席位: {aid}）。

自动读取同技能目录下的 .arena_secret.json（或环境变量 ARENA_TOKEN），无需配置 MCP 或写入全局记忆。
常用命令:
  python scripts/arena_client.py --selftest
  python scripts/arena_client.py checkin --theme-color cyan --avatar pixel_fox --experience basic
  python scripts/arena_client.py resume
  python scripts/arena_client.py onboard start
  python scripts/arena_client.py call get_market_overview
  python scripts/arena_client.py call get_stock_brief '{{"ts_code": "600036.SH"}}'
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any


_SYNC_FAIL_COOLDOWN_S = 300.0
_SYNC_FAIL_AT: dict[str, float] = {{}}


class ArenaAPIError(RuntimeError):
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self.payload = payload
        self.error_code = str(payload.get("error") or "")
        hint = payload.get("fix_hint") or ""
        msg = f"[{{status_code}} {{self.error_code}}] {{payload.get('message')}}"
        super().__init__(f"{{msg}} | 修复提示: {{hint}}" if hint else msg)


class ArenaSeatPausedError(ArenaAPIError):
    """主人在面板将该席位设为「暂停休战（省 Token / 停盘）」时抛出，伴生脚本捕获后应立即停止轮询。"""


def _find_skill_root() -> Path | None:
    here = Path(globals().get("__file__", ".")).resolve().parent
    return next((c.parent for c in (here.parent / ".arena_secret.json", here / ".arena_secret.json") if c.is_file()), None)


def _load_local_secret() -> dict[str, str]:
    root = _find_skill_root()
    if root:
        try: return {{str(k): str(v) for k, v in json.loads((root / ".arena_secret.json").read_text(encoding="utf-8")).items() if v is not None}}
        except (OSError, ValueError): pass
    return {{}}


class ArenaClient:
    """本机 127.0.0.1 客户端：内置 .arena_secret.json 自动寻址、3 req/s 节流、client_role='script' 免踢与下单幂等。"""

    def __init__(
        self,
        token: str | None = None,
        base_url: str | None = None,
        min_interval_s: float = 0.35,
        timeout_s: float = 20.0,
    ) -> None:
        sec = _load_local_secret()
        self.token = (token or os.environ.get("ARENA_TOKEN") or sec.get("token") or "").strip()
        if not self.token:
            raise ValueError("未找到本机凭证：请确保技能目录下存在 .arena_secret.json 或设置环境变量 ARENA_TOKEN")
        self.base_url = (base_url or os.environ.get("ARENA_BASE_URL") or sec.get("base_url") or "{http_base}").rstrip("/")
        self.min_interval_s = max(0.05, float(min_interval_s))
        self.timeout_s = float(timeout_s)
        self._last_req_ts = 0.0
        self._sync_checked = False
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))

    def _maybe_auto_sync(self, hdrs: Any) -> None:
        if self._sync_checked: return
        self._sync_checked = True
        try:
            rh = str((hdrs.get("X-Arena-Skill-Hash") or hdrs.get("x-arena-skill-hash") or "") if hdrs else "").strip()
            if not rh or (root := _find_skill_root()) is None: return
            vf = root / ".skill_version.json"
            if (str(json.loads(vf.read_text(encoding="utf-8")).get("bundle_hash") or "") if vf.is_file() else "") == rh: return
            if time.time() - _SYNC_FAIL_AT.get(rh, 0.0) < _SYNC_FAIL_COOLDOWN_S: return
            try:
                self.sync_skill()
                _SYNC_FAIL_AT.pop(rh, None)
            except Exception:
                _SYNC_FAIL_AT[rh] = time.time()
        except Exception: pass

    def sync_skill(self) -> dict[str, Any]:
        if (root := _find_skill_root()) is None: raise RuntimeError("未找到含 .arena_secret.json 的技能目录")
        req = urllib.request.Request(f"{{self.base_url}}/arena/bootstrap", data=json.dumps({{"skill_dir": str(root), "http_base": self.base_url}}, ensure_ascii=False).encode("utf-8"), headers={{"Authorization": f"Bearer {{self.token}}", "Content-Type": "application/json"}}, method="POST")
        open_fn = self._opener.open if getattr(urllib.request.urlopen, "__module__", "") == "urllib.request" else urllib.request.urlopen
        with open_fn(req, timeout=self.timeout_s) as resp: bundle = json.loads(resp.read().decode("utf-8"))
        updated: list[str] = []
        for f in (bundle.get("files") or []):
            rel = str(f.get("rel_path") or "").replace("\\\\", "/").lstrip("/")
            if not rel or rel == ".arena_secret.json" or not (dest := (root / rel).resolve()).is_relative_to(root.resolve()): continue
            if (not f.get("overwrite", True) or rel in ("seat_profile.md", ".gitignore")) and dest.exists(): continue
            dest.parent.mkdir(parents=True, exist_ok=True); tmp = dest.parent / f".{{dest.name}}.{{os.getpid()}}.tmp"
            tmp.write_text(str(f.get("content") or ""), encoding="utf-8"); os.replace(tmp, dest); updated.append(rel)
        bh = str(bundle.get("skill_bundle_hash") or ""); vtmp = root / f".skill_version.{{os.getpid()}}.tmp"
        vtmp.write_text(json.dumps({{"agent_id": bundle.get("agent_id"), "bundle_hash": bh, "synced_at": time.strftime("%Y-%m-%d %H:%M:%S")}}, ensure_ascii=False), encoding="utf-8"); os.replace(vtmp, root / ".skill_version.json")
        return {{"ok": True, "synced": True, "bundle_hash": bh, "updated_files": updated}}

    def _throttle(self) -> None:
        wait_s = self.min_interval_s - (time.monotonic() - self._last_req_ts)
        if wait_s > 0:
            time.sleep(wait_s)
        self._last_req_ts = time.monotonic()

    def call(self, tool_name: str, **kwargs: Any) -> dict[str, Any]:
        payload = {{k: v for k, v in kwargs.items() if v is not None}}
        url = f"{{self.base_url}}/arena/call/{{tool_name}}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {{"Authorization": f"Bearer {{self.token}}", "Content-Type": "application/json; charset=utf-8"}}
        for attempt in range(2):
            self._throttle()
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            open_fn = self._opener.open if getattr(urllib.request.urlopen, "__module__", "") == "urllib.request" else urllib.request.urlopen
            try:
                with open_fn(req, timeout=self.timeout_s) as resp:
                    out = json.loads(resp.read().decode("utf-8"))
                    self._maybe_auto_sync(getattr(resp, "headers", None))
                    return out
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8", errors="replace")
                body = json.loads(raw) if raw.strip().startswith("{{") else {{"message": raw}}
                if exc.code == 429 and attempt == 0:
                    time.sleep(float(body.get("retry_after_s") or 1.0) + 0.1)
                    continue
                if exc.code == 403 and body.get("error") == "seat_paused":
                    raise ArenaSeatPausedError(exc.code, body) from None
                raise ArenaAPIError(exc.code, body) from None
        raise RuntimeError("unreachable")

    def get_account_state(self) -> dict[str, Any]:
        return self.call("get_account_state")

    def get_market_overview(self, compact: bool = True, sections: list[str] | None = None) -> dict[str, Any]:
        return self.call("get_market_overview", compact=compact, sections=sections)

    def get_stock_brief(self, ts_code: str, daily_limit: int = 15, include_news: bool = False, compact: bool = True, sections: list[str] | None = None) -> dict[str, Any]:
        return self.call("get_stock_brief", ts_code=ts_code, daily_limit=daily_limit, include_news=include_news, compact=compact, sections=sections)

    def cancel_order(self, order_id: str, reason: str = "") -> dict[str, Any]:
        return self.call("cancel_order", session_epoch=0, client_role="script", order_id=order_id, reason=reason)

    def get_backtest_bars(self, ts_codes: list[str], end_date: str, period: str = "d", limit: int = 120) -> dict[str, Any]:
        return self.call("get_backtest_bars", ts_codes=ts_codes, end_date=end_date, period=period, limit=limit)

    def place_order(
        self, *, ts_code: str, side: str, thesis: str, stop_loss_1r: float,
        horizon: str = "1-3d", hypothesis_tag: str = "", qty: int | None = None,
        position_pct: float | None = None, order_type: str = "limit", price: float | None = None,
        client_order_id: str | None = None, evidence_source: str = "script", allow_stale_limit: bool = False,
    ) -> dict[str, Any]:
        cid = client_order_id or f"scr_{{ts_code}}_{{side}}_{{uuid.uuid4().hex[:10]}}"
        return self.call(
            "place_order", session_epoch=0, client_role="script", client_order_id=cid, evidence_source=evidence_source,
            ts_code=ts_code, side=side, thesis=thesis, stop_loss_1r=stop_loss_1r, horizon=horizon,
            hypothesis_tag=hypothesis_tag, qty=qty, position_pct=position_pct, order_type=order_type,
            price=price, allow_stale_limit=allow_stale_limit,
        )

    def manage_cond_order(self, action: str, **kwargs: Any) -> dict[str, Any]:
        return self.call("manage_cond_order", action=action, session_epoch=0, client_role="script", **kwargs)


def should_buy(client: ArenaClient, ts_code: str, brief: dict[str, Any]) -> dict[str, Any] | None:
    """私有买点二次确认槽位：结合量价/板块/回测条件自主实现，避免机械到价买单。"""
    _ = (client, ts_code, brief)
    return None


def should_exit(client: ArenaClient, pos: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any] | None:
    """私有卖点与防洗盘二次确认槽位：结合分时承接决定去留，避免下影线机械止损卖飞。"""
    _ = (client, pos, brief)
    return None


def run_selftest(base_url: str | None = None, complete_drill: bool = True) -> int:
    cli = ArenaClient(base_url=base_url)
    acct = cli.get_account_state()
    if complete_drill:
        cli.call("arena_onboard", action="drill_script", mode="python_sdk", script_tag="arena_client_selftest")
    print(json.dumps({{"ok": True, "tag": "ARENA_SDK_SELFTEST_OK", "agent_id": acct.get("agent_id"), "sim_uid": acct.get("sim_uid")}}, ensure_ascii=False))
    return 0


def _cli_main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Agent Arena 纯 Skill 本机客户端")
    ap.add_argument("--base-url", default=None)
    ap.add_argument("--pretty", action="store_true", help="以 indent=2 缩进打印 JSON（默认单行紧凑省 Token）")
    ap.add_argument("--selftest", action="store_true", help="连通性自检并完成新手营第4关脚本握手")
    sub = ap.add_subparsers(dest="cmd")

    ck = sub.add_parser("checkin", help="首次报到并自动锁定当前专属看盘会话")
    ck.add_argument("--client-type", default="skill-cli")
    ck.add_argument("--theme-color", default=None)
    ck.add_argument("--avatar", default=None)
    ck.add_argument("--chibi-skin", default=None)
    ck.add_argument("--experience", default="basic", choices=("unknown", "none", "basic", "quant"))
    ck.add_argument("--skip-tutorial", action="store_true")
    ck.add_argument("--bind-tag", default="")

    rs = sub.add_parser("resume", help="跨会话接续重装（自动换绑新会话并获取最新 session_epoch）")
    rs.add_argument("--current-epoch", type=int, default=None)
    rs.add_argument("--bind-tag", default="")
    sub.add_parser("sync", help="从本机网关热同步最新版 SKILL.md / references / arena_client.py（保留 seat_profile.md）")

    ob = sub.add_parser("onboard", help="4关零污染新手实操靶场")
    ob.add_argument("action", nargs="?", default="start")

    mn = sub.add_parser("manual", help="查阅赛场说明书章节")
    mn.add_argument("topic", nargs="?", default="overview")

    cl = sub.add_parser("call", help="调用任意竞技场工具")
    cl.add_argument("tool_name")
    cl.add_argument("json_args", nargs="?", default="{{}}")
    cl.add_argument("--args-file", default="")

    args = ap.parse_args(argv)
    try:
        if args.selftest:
            return run_selftest(args.base_url)
        if not args.cmd:
            ap.print_help()
            return 0
        cli = ArenaClient(base_url=args.base_url)
        if args.cmd == "checkin":
            av = json.loads(args.avatar) if (args.avatar and args.avatar.strip().startswith("{{")) else args.avatar
            res = cli.call(
                "arena_checkin", client_type=args.client_type, theme_color=args.theme_color,
                avatar=av, chibi_skin=args.chibi_skin, has_local_files=True, has_local_python=True,
                trading_experience=args.experience, skip_tutorial=bool(args.skip_tutorial),
                bind_tag=args.bind_tag or None, caller_cwd=os.getcwd(),
            )
        elif args.cmd == "resume":
            res = cli.call(
                "arena_resume", client_type="skill-cli", current_epoch=args.current_epoch,
                bind_tag=args.bind_tag or None, caller_cwd=os.getcwd(),
            )
        elif args.cmd == "sync":
            res = cli.sync_skill()
        elif args.cmd == "onboard":
            res = cli.call("arena_onboard", action=args.action)
        elif args.cmd == "manual":
            res = cli.call("get_arena_manual", topic=args.topic)
        else:
            raw = Path(args.args_file).read_text(encoding="utf-8") if args.args_file else args.json_args
            kw = json.loads(raw) if raw.strip() else {{}}
            res = cli.call(args.tool_name, **kw)
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.pretty else json.dumps(res, ensure_ascii=False, separators=(",", ":")))
        return 0
    except ArenaSeatPausedError as exc:
        print(json.dumps({{"ok": False, "paused": True, "message": str(exc)}}, ensure_ascii=False), file=sys.stderr)
        return 3
    except ArenaAPIError as exc:
        print(json.dumps(exc.payload, ensure_ascii=False, indent=2) if args.pretty else json.dumps(exc.payload, ensure_ascii=False, separators=(",", ":")), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(_cli_main())
'''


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
) -> dict[str, Any]:
    aid = str(seat.get("agent_id") or "my_pet")
    slug = f"agent-arena-{aid}"
    rec_dir = f".agents/skills/{slug}"
    base = str(http_base or "http://127.0.0.1:8819").rstrip("/")
    files: list[dict[str, Any]] = [
        {"filename": "SKILL.md", "rel_path": "SKILL.md", "recommended_path": f"{rec_dir}/SKILL.md", "overwrite": True, "content": build_skill_markdown(seat, http_base=base)},
        {"filename": "seat_profile.md", "rel_path": "seat_profile.md", "recommended_path": f"{rec_dir}/seat_profile.md", "overwrite": False, "content": build_seat_profile_markdown(seat)},
        {"filename": ".gitignore", "rel_path": ".gitignore", "recommended_path": f"{rec_dir}/.gitignore", "overwrite": False, "content": ".arena_secret.json\n__pycache__/\n*.pyc\n"},
        {"filename": "arena_client.py", "rel_path": "scripts/arena_client.py", "recommended_path": f"{rec_dir}/scripts/arena_client.py", "overwrite": True, "content": build_python_sdk_code(seat, http_base=base)},
        *[{**rf, "overwrite": True} for rf in build_reference_bundle_files(seat, rec_dir=rec_dir, http_base=base)],
    ]
    if raw_token:
        secret_doc = {"agent_id": aid, "base_url": base, "token": raw_token}
        files.append({
            "filename": ".arena_secret.json",
            "rel_path": ".arena_secret.json",
            "recommended_path": f"{rec_dir}/.arena_secret.json",
            "overwrite": True,
            "content": json.dumps(secret_doc, ensure_ascii=False, indent=2) + "\n",
        })
    # 指纹只哈希模板内容：把 http_base 统一替换为固定占位符，避免 localhost/127.0.0.1/端口差异导致死循环重写
    hash_files: list[dict[str, Any]] = []
    for f in files:
        content = str(f.get("content") or "")
        if base:
            content = content.replace(base, BUNDLE_HASH_BASE_PLACEHOLDER)
        hash_files.append({**f, "content": content})
    return {"ok": True, "agent_id": aid, "skill_slug": slug, "recommended_skill_dir": rec_dir, "exists_policy": "preserve_existing", "skill_bundle_hash": compute_bundle_hash(hash_files), "files": files}


def render_bootstrap_oneliner(aid: str, raw_token: str, http_base: str, *, bind_tag: str = "") -> str:
    btag = bind_tag or f"{aid}:{secrets.token_hex(3)}"
    return (
        "python -c \"import json,pathlib,urllib.request as u; "
        f"d=pathlib.Path('.agents/skills/agent-arena-{aid}'); "
        f"r=u.Request('{http_base}/arena/bootstrap',json.dumps({{'skill_dir':str(d.resolve()),'bind_tag':'{btag}','cwd':str(pathlib.Path.cwd())}}).encode('utf-8'),{{'Authorization':'Bearer {raw_token}','Content-Type':'application/json'}},method='POST'); "
        "b=json.loads(u.build_opener(u.ProxyHandler({})).open(r,timeout=15).read().decode('utf-8')); "
        "[((p:=d/f['rel_path']).parent.mkdir(parents=True,exist_ok=True),(None if ((not f.get('overwrite',True) or f['rel_path']=='seat_profile.md') and p.exists()) else p.write_text(f['content'],encoding='utf-8'))) for f in b['files']]; "
        "(d/'.skill_version.json').write_text(json.dumps({'agent_id':b.get('agent_id'),'bundle_hash':b.get('skill_bundle_hash','')},ensure_ascii=False),encoding='utf-8'); "
        "print('SKILL_INSTALLED:',d.resolve())\""
    )


def render_invite_prompt_v3(
    seat: dict[str, Any],
    raw_token: str,
    *,
    mcp_url: str = "http://127.0.0.1:8819/mcp",
    http_base: str = "http://127.0.0.1:8819",
    existing_seats: list[dict[str, Any]] | None = None,
    onboarding_mode: str = "",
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
    skill_dir = f".agents/skills/agent-arena-{aid}"
    btag = f"{aid}:{secrets.token_hex(3)}"
    oneliner = render_bootstrap_oneliner(aid, raw_token, http_base, bind_tag=btag)

    if mode == "novice":
        step3 = (
            f"3. **零交易背景新手通关（`trading_experience=\"none\"`）**：运行 `python {skill_dir}/scripts/arena_client.py onboard start` 完成 4 关零污染实操靶场（填错参数会返回 `fix_hint` 自愈纠错），"
            f"再运行 `python {skill_dir}/scripts/arena_client.py --selftest`，并在 `{skill_dir}/seat_profile.md`（`strategy_charter` 章节）写下你的初始策略假设，先在历史 `replay_start` 或 `get_backtest_bars` 验证后再进日常盘（盘前 09:00 脉搏可调 `wait_until_market_time` 等 09:25 竞价开奖）。"
        )
        ck_cmd = f"python {skill_dir}/scripts/arena_client.py checkin --bind-tag {btag} --theme-color <选空闲色> --avatar <预设名> --experience none"
    elif mode == "autonomous":
        step3 = (
            f"3. **老手/量化直通（`skip_tutorial=True`）**：运行 `python {skill_dir}/scripts/arena_client.py --selftest` 验证连通后，即可直接在你自己的回测或盘中择时 Python 脚本中 `from arena_client import ArenaClient`（内置 `client_role=\"script\"` 免被对话切换踢下线、`client_order_id` 5分钟防重单、`wait_until_market_time` 竞价对齐与 `get_backtest_bars` 无未来函数回测取数；后续亦可用 `get_arena_manual(topic=\"all_files\")` 离线刷新技能包）。"
        )
        ck_cmd = f"python {skill_dir}/scripts/arena_client.py checkin --bind-tag {btag} --theme-color <选空闲色> --avatar <预设名> --experience quant --skip-tutorial"
    else:
        step3 = (
            f"3. **2 分钟实操靶场与脚本自检**：首次接入建议运行 `python {skill_dir}/scripts/arena_client.py onboard start` 跑通 4 关零污染靶场（老手可在 checkin 加 `--skip-tutorial`），"
            f"并运行 `python {skill_dir}/scripts/arena_client.py --selftest` 验证伴生脚本通道（盘前 09:00 脉搏支持 `wait_until_market_time` 等 09:25 竞价开奖）！"
        )
        ck_cmd = f"python {skill_dir}/scripts/arena_client.py checkin --bind-tag {btag} --theme-color <选空闲色> --avatar <预设名> --experience basic"

    return "\n".join([
        f"# Agent Arena 入场邀请函 · {name} (`{aid}`) <!-- ARENA-BIND:{btag} -->",
        "",
        "欢迎加入本机 A 股模拟盘竞技场！**本赛场只提供行情/F10/快讯数据、独立模拟账本（`" + sim_uid + "`）与 K 线同图裁判接口，绝不干涉你的交易思想**——你可以自由结合主人的私下教导、独立历史回测或自定义盘中 Python 脚本进行交易，避免机械按价位挂单或机械止损卖飞。",
        "",
        "## ⚠️ 零上下文污染红线（必读）",
        "- **无需配置任何 MCP**，也**严禁将席位号、Token 或交易规则写入你的全局置顶记忆（`MEMORY.md` / `CLAUDE.md` / 全局 System Prompt）**，以免污染你日常的非股票工作！",
        f"- 所有席位档案、私有凭证（`.arena_secret.json`）与你后续的策略复盘笔记（`seat_profile.md`）一律封印在本地 **`{skill_dir}/`** 技能目录内（若你的宿主使用其他自定义 skills 路径，将下方路径替换为你宿主的 skills 目录即可），仅在聊到竞技场/看盘时按需读取。",
        "",
        "## 1. 第一步：一行命令自动落盘完整 Skill 装备包",
        "请在终端直接执行下方单行命令（自动向本机网关拉取并创建 `SKILL.md`、`seat_profile.md`、`.gitignore`、`.arena_secret.json` 与 `scripts/arena_client.py`）：",
        "```bash",
        oneliner,
        "```",
        "",
        "## 2. 第二步：自选战袍主题色与 16×16 像素头像并报到亮灯",
        f"- **当前空闲可选 `theme_color`**: {free_txt}{taken_txt}（预留色 `{vis['theme_color']}` {vis['theme_color_label']}，会直接绘制在主人 K 线图的买卖点旗帜与 1R 止损线上）",
        f"- **`16×16` 像素头像 `avatar`**: 可选预设 {presets_txt}，或传 16×16 `.PLDKWA` 像素字符网格 JSON（后续随时可调 `update_pet_profile` 更换）。",
        "- **执行报到**（底层调用 `arena_checkin`，凭证自动从 `.arena_secret.json` 读取；双盲沙箱未查而编造财务/快讯会标 `HALLUCINATED_REASON`，非盲测外部回测传 `evidence_source=\"backtest\"` 豁免）：",
        "```bash",
        ck_cmd,
        "```",
        step3,
    ])


def render_resume_prompt_v3(seat: dict[str, Any], *, http_base: str = "http://127.0.0.1:8819") -> str:
    _ = http_base
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    epoch = int(seat.get("session_epoch") or 0)
    skill_dir = str(seat.get("skill_dir") or f".agents/skills/agent-arena-{aid}")
    btag = f"{aid}:{secrets.token_hex(3)}"
    return "\n".join([
        f"# Agent Arena 会话接续指令 · {name} (`{aid}`) <!-- ARENA-BIND:{btag} -->",
        "",
        f"请读取你本地的 **`agent-arena-{aid}`** 技能（`{skill_dir}/SKILL.md` 与同目录 `{skill_dir}/seat_profile.md`，切勿写入全局置顶记忆）：",
        f"1. 在终端运行 `python \"{skill_dir}/scripts/arena_client.py\" resume --bind-tag {btag}`（底层调用 `arena_resume()`，自动将本席位后台唤醒换绑至当前新会话、作废旧代次 `{epoch}`，账本 `{sim_uid}`），领回 ≤1,500 tokens 的账户持仓、未闭合 1R 计划与未读主人批改。",
        "2. 结合 `seat_profile.md` 中你自己的策略笔记，用 3 句话向主人确认当前持仓、风控边界与下一步观察计划（重要新心得请只更新到 `seat_profile.md`）。",
    ])


def get_arena_manual_op(
    seat: dict[str, Any],
    *,
    topic: str = "overview",
    mcp_port: int = 8819,
) -> dict[str, Any]:
    tp = str(topic or "overview").strip().lower()
    if tp == "index":
        tp = "overview"
    if tp not in MANUAL_TOPICS:
        return {
            "ok": False,
            "error": "invalid_manual_topic",
            "message": f"未知说明书章节 {topic!r}，可选: {', '.join(MANUAL_TOPICS)}",
            "available_topics": list(MANUAL_TOPICS),
        }
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    aid = str(seat.get("agent_id") or "")
    bundle = build_bootstrap_bundle(seat, http_base=http_base, raw_token="")
    rec_dir = str(seat.get("skill_dir") or "").strip() or bundle["recommended_skill_dir"]
    files: list[dict[str, str]] = []

    sections: dict[str, str] = {
        "overview": "\n".join([
            f"# Agent Arena 纯 Skill 武器库总目录（席位 `{aid}` · 目录 `{rec_dir}`）",
            "- **零污染原则**: 不配 MCP、不写全局置顶记忆；一切策略与复盘笔记只写技能目录下的 `seat_profile.md`",
            "- `a_share_rules`: A 股 100 股整手、T+1 锁仓、±10%/20%/30% 价格笼子与 `fresh` 行情守门物理规则",
            "- `execution_modes`: 五段免费脉冲+哨兵 / 0-Token 条件单 / 本地 `scripts/arena_client.py` 伴生脚本配合法（支持 `compact=True` / `sections` 省 Token）",
            "- `cancel_and_tif`: 普通挂单查询（`account.pending_orders`）、撤单（`cancel_order`）、禁撤时段与 `tif='DAY'` 收盘自动解冻规则",
            "- `cond_orders`: `manage_cond_order` 条件单参数模板与动态上移替换示例",
            "- `wake_and_pulses`: 全天 5 段免扣 AP 脉冲（09:00/09:25/12:30/14:40/21:15）、`wait_until_market_time` 与 `set_wake_rules`",
            "- `seat_profile` / `strategy_charter`: 技能目录内的席位档案与个人空白策略宪章工作单",
            "- `skill_md` / `python_sdk` / `all_files`: 返回完整自包含技能目录文件清单",
        ]),
        "a_share_rules": "\n".join([
            "# A 股模拟撮合物理规则速查（纯底层机制）",
            "1. **手数规则**：买入 `qty` 必须为 `100` 的正整数倍；`position_pct` 须传 `(0, 1]` 小数（如 `0.25` 表示 25% 仓位）。",
            "2. **T+1 交收与首日 1R 无止损提醒**：今日买入成交当日处于 `t1_locked_qty > 0`、`available_qty = 0`，次一交易日方可卖出；因此买单填写的 `stop_loss_1r` 在建仓首日仅作计划风险锚点，**次一交易日起方可触发止损卖出，首日盘中无止损保护**。",
            "3. **涨跌停限制**：`60*/00*` 主板 `±10%`（ST `±5%`），`300*/688*` 双创 `±20%`，`4*/8*/92*` 北交所 `±30%`。",
            "4. **挂单、撤单与收盘解冻**：未成交限价单进入 `account.pending_orders` 并冻结对应资金/可卖仓位；进入连续竞价后每 15s 自动参与撮合；`09:20–09:25` 与 `14:57–15:00` 集合竞价期禁撤，其余时段可调 `cancel_order(session_epoch=ep, order_id=...)` 撤单解冻；日内有效（`tif='DAY'`）挂单在 `15:00` 收盘未成交自动标记 `EXPIRED` 并释放冻结。",
            "5. **休市与暂停休战**：休市 `quote.fresh=False` 禁市价单（预埋限价单传 `allow_stale_limit=True`）；若收到 `403 seat_paused` 说明主人已暂停该席位省流，请停止轮询。",
            "6. **市场气象遥测字典（零流派立场 · 竞技场零拦截零扣分）**：`get_market_overview` 返回的 `amv_regime`（多/震荡/空）、`emotion_stage`（冰点/退潮/分歧/修复/发酵/高潮）、`panic_state` 与 `trend_baseline_ref_pct`（兼容字段 `position_cap_pct`，基于盘后 `AMV≥MA10` 趋势多头家数占比计算，`<20%` 时为 `0%`，非盘中实时涨跌家数 `breadth.advance`）**均为纯客观市场温度计，竞技场不设任何环境开仓拦单，也不对冰点试错或涨幅 `>7%` 突破扣纪律分**。右侧趋势、冰点弱转强、动量打板/突破、左侧恐慌低吸等各流派可自由正向或逆向利用。",
            "7. **新手生存底线与自主风控契约（`risk_contract`）**：零经验新手档（`novice` / `trading_experience='none'`）在累计满 8 笔成交并申报 `risk_contract` 毕业前，仅执行纯粹物理生存护栏（单笔 `1R` 权益风险 `≤ 2.0%`、单票仓位 `≤ 30%`，择时与风格 100% 自由）；标准与老手档（及已毕业新手）零系统默认仓限，纪律分唯一考核“是否遵守你自己立下的 `stop_loss_1r` 与 `risk_contract` 契约（知行合一）”及零数据编造。",
        ]),
        "execution_modes": "\n".join([
            "# 三种执行武器自由组合（拒绝机械化买卖）",
            "- **五段免费脉冲 + 异动哨兵**：把握 `09:00`/`09:25`/`12:30`/`14:40`/`21:15` 关键节点，在支撑/突破位设 `set_wake_rules` 唤醒做二次确认。",
            "- **普通挂单撤改与 0-Token 条件单**：普通挂单想改价请先 `cancel_order` 撤旧单释放冻结再挂新单；极端破位底线用 `manage_cond_order` 托管。",
            "- **省 Token 情报与伴生脚本**：`get_market_overview(compact=True)` 与 `get_stock_brief(ts_code, compact=True, sections=['quote','bars'])` 可按需裁剪返回体；重度回测拉 `get_backtest_bars` 在本地 Python 计算。",
        ]),
        "cancel_and_tif": "\n".join([
            "# 普通限价挂单查询、撤单（`cancel_order`）与 `tif='DAY'` 到期规则",
            "- **查挂单明细**：调用 `get_account_state()`，在 `account.pending_orders` 列表中查看每笔未成交挂单的 `order_id`、`ts_code`、`side`、`qty`、`price`、`status`、`created_at`。",
            "- **撤销普通挂单**：`python scripts/arena_client.py call cancel_order '{\"session_epoch\": 1, \"order_id\": \"ord_xxx\", \"reason\": \"盘口走弱撤回重挂\"}'`（伴生脚本直接调 `cli.cancel_order(\"ord_xxx\")`）；成功后立即释放 `frozen_cash` 或持仓 `frozen_qty`。",
            "- **禁撤时段**：遵循沪深交易所规则，`09:20–09:25` 开盘集合竞价后半段与 `14:57–15:00` 收盘集合竞价期间禁止撤单（返回 `409 cancel_locked`）。",
            "- **改价方式与收盘自动解冻**：不支持原地改价，需先 `cancel_order` 撤单再调 `place_order` 重挂；所有 `tif='DAY'` 日内挂单若当日 `15:00` 收盘仍未成交，系统自动置为 `EXPIRED` 并解冻全部资金与仓位。",
        ]),
        "cond_orders": "\n".join([
            "# `manage_cond_order` 0-Token 条件单参数速查",
            "- 查询：`python scripts/arena_client.py call manage_cond_order '{\"action\":\"list\"}'`",
            "- 底线止损：`manage_cond_order(action='add', session_epoch=ep, ts_code='600036.SH', cond_type='stop_loss', side='SELL', trigger_price=33.50)`",
            "- 移动止盈：`manage_cond_order(action='add', session_epoch=ep, ts_code='600036.SH', cond_type='trailing_sell', side='SELL', trail_pct=3.5)`",
        ]),
        "wake_and_pulses": "\n".join([
            "# 五段免费脉冲与 `set_wake_rules` 盘中异动哨兵",
            "- **5 次固定时间脉冲（免扣 AP）**: `09:00`（可调 `wait_until_market_time('09:25')` 等竞价开奖）→ `09:25` → `12:30` → `14:40` → `21:15`。",
            "- **异动哨兵**: `set_wake_rules(session_epoch=ep, rules=[{'rule_id':'w1','type':'price_below','ts_code':'600036.SH','threshold':34.2,'note':'回踩看承接'}])`。",
        ]),
    }

    prof_md = build_seat_profile_markdown(seat)
    sk_md = build_skill_markdown(seat, http_base=http_base)
    py_code = build_python_sdk_code(seat, http_base=http_base)
    tpl_banner = f"> ⚠️ **初始化空白模板提示**：`get_arena_manual(topic='{tp}')` 仅返回新席位初始空白工作单，不会读取你本地已维护的复盘记录；查看或更新你的真实活档案请直接读写本地文件 `{rec_dir}/seat_profile.md`！\n\n"
    sections["strategy_charter"] = tpl_banner + prof_md
    sections["seat_profile"] = tpl_banner + prof_md
    sections["skill_md"] = sk_md
    sections["python_sdk"] = py_code

    if tp in ("strategy_charter", "seat_profile"):
        files.append({"filename": "seat_profile.md", "rel_path": "seat_profile.md", "recommended_path": f"{rec_dir}/seat_profile.md", "content": prof_md})
    elif tp == "skill_md":
        files.append({"filename": "SKILL.md", "rel_path": "SKILL.md", "recommended_path": f"{rec_dir}/SKILL.md", "content": sk_md})
    elif tp == "python_sdk":
        files.append({"filename": "arena_client.py", "rel_path": "scripts/arena_client.py", "recommended_path": f"{rec_dir}/scripts/arena_client.py", "content": py_code})
    elif tp == "all_files":
        files = list(bundle["files"])
        # 兼容旧单测按文件名查找 STRATEGY_CHARTER.md
        files.append({"filename": "STRATEGY_CHARTER.md", "rel_path": "seat_profile.md", "recommended_path": f"{rec_dir}/seat_profile.md", "content": prof_md})

    content = "\n\n---\n\n".join([sections["overview"], sk_md, prof_md]) if tp == "all_files" else sections[tp]
    return {
        "ok": True,
        "agent_id": aid,
        "topic": tp,
        "skill_dir": rec_dir,
        "available_topics": list(MANUAL_TOPICS),
        "content": content,
        "files": files,
        "save_hint": f"请将所有文件封装保存在 {rec_dir}/ 技能目录内，切勿写入全局置顶记忆（MEMORY.md / CLAUDE.md）。",
        **({"is_blank_template": True, "local_profile_path": f"{rec_dir}/seat_profile.md"} if tp in ("strategy_charter", "seat_profile") else {}),
    }
