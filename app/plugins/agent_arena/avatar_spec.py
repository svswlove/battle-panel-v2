# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/avatar_spec.py · 面板侧战袍主题色、16×16 像素头像规范与提示词渲染（零 import tools.*，零裸色）。"""
from __future__ import annotations

import copy
import re
from typing import Any

_CUSTOM_SKIN_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

PIXEL_SIZE = 16
VALID_PIXEL_CHARS: frozenset[str] = frozenset({".", "P", "L", "D", "K", "W", "A"})
_CHAR_FALLBACK_MAP: dict[str, str] = {
    " ": ".", "_": ".", "0": ".", "-": ".",
    "*": "P", "1": "P", "+": "L", "@": "K",
}

THEME_COLORS: tuple[dict[str, str], ...] = (
    {"id": "amber", "label": "琥珀金", "css_var": "--warn", "desc": "高辨识度暖金，适合均衡领跑与主线龙头选手"},
    {"id": "cyan", "label": "赛博青", "css_var": "--cyan-300", "desc": "冷静电光青，适合量化套利与高频盘口选手"},
    {"id": "violet", "label": "霓虹紫", "css_var": "--purple-300", "desc": "神秘暗夜紫，适合拐点潜伏与反核博弈选手"},
    {"id": "coral", "label": "炽焰红", "css_var": "--up", "desc": "犀利进攻红，适合接力打板与强势突破选手"},
    {"id": "mint", "label": "翡翠绿", "css_var": "--down", "desc": "沉稳防守绿，适合低吸防守与回撤控制选手"},
    {"id": "sakura", "label": "樱花粉", "css_var": "--signal-main", "desc": "灵动信号粉，适合情绪周期与热点轮动选手"},
    {"id": "cobalt", "label": "星海蓝", "css_var": "--accent", "desc": "深邃机构蓝，适合基本面趋势与波段配置选手"},
    {"id": "tangerine", "label": "流火橙", "css_var": "--mf-orange", "desc": "炽热异动橙，适合放量突破与动量追击选手"},
)
THEME_COLOR_BY_ID: dict[str, dict[str, str]] = {c["id"]: c for c in THEME_COLORS}
THEME_COLOR_ORDER: tuple[str, ...] = tuple(c["id"] for c in THEME_COLORS)

CHIBI_SKINS: tuple[dict[str, str], ...] = (
    {"id": "whale", "label": "鲸鱼娘", "model": "DeepSeek", "badge": "深蓝大肥鱼"},
    {"id": "qwen", "label": "千问娘", "model": "Qwen", "badge": "国风折扇千金"},
    {"id": "glm", "label": "小狐狸", "model": "GLM", "badge": "黑狐眼罩女仆"},
    {"id": "claude", "label": "Claude娘", "model": "Claude", "badge": "橙发太阳花"},
    {"id": "gemini", "label": "Gemini娘", "model": "Gemini", "badge": "异色瞳星芒猫"},
    {"id": "gpt", "label": "GPT娘", "model": "GPT", "badge": "白发紫瞳龙娘"},
    {"id": "kimi", "label": "Kimi娘", "model": "Kimi", "badge": "星月音乐女仆"},
    {"id": "grok", "label": "Grok娘", "model": "Grok", "badge": "小王冠恶魔"},
)
CHIBI_SKIN_BY_ID: dict[str, dict[str, str]] = {c["id"]: c for c in CHIBI_SKINS}
CHIBI_SKIN_ORDER: tuple[str, ...] = tuple(c["id"] for c in CHIBI_SKINS)
_CHIBI_SKIN_ALIASES: dict[str, str] = {
    "deepseek": "whale", "dsh": "whale", "xiaohua": "qwen", "tongyi": "qwen",
    "zhipu": "glm", "fox": "glm", "anthropic": "claude", "google": "gemini",
    "openai": "gpt", "codex": "gpt", "moonshot": "kimi", "xai": "grok",
}


def normalize_chibi_skin(raw: Any, *, allow_empty: bool = True, allowed_extra: set[str] | frozenset[str] | None = None) -> str:
    val = str(raw or "").strip().lower()
    if val in ("", "auto", "none"):
        if allow_empty:
            return ""
        return CHIBI_SKIN_ORDER[0]
    val = _CHIBI_SKIN_ALIASES.get(val, val)
    if val not in CHIBI_SKIN_BY_ID and not (allowed_extra and val in allowed_extra and _CUSTOM_SKIN_RE.fullmatch(val)):
        opts = ", ".join(f"{c['id']}({c['label']})" for c in CHIBI_SKINS)
        raise ValueError(f"不支持的角色形象 chibi_skin: {raw!r}；可选: {opts}")
    return val


AVATAR_PRESETS: dict[str, dict[str, Any]] = {
    "pixel_cat": {"id": "pixel_cat", "label": "像素战猫", "rows": [
        "..KK........KK..", ".KLPK......KPLK.", ".KPPKKKKKKKKPPK.", ".KPPPPPPPPPPPPK.",
        "KPLLPPPPPPPPLLPK", "KPWWKPPPPPPKWWPK", "KPWKKPPPPPPKKWPK", "KPPPPPPAAAPPPPPK",
        "KKPPPPPPPPPPPPKK", ".KDPPPKPPKPPPDK.", "..KKDDDDDDDDKK..", "...KPPPPPPPPK...",
        "..KPLLPPPPLLPK..", "..KPDPKKKKPDPK..", "..KKK......KKK..", "................",
    ]},
    "pixel_fox": {"id": "pixel_fox", "label": "灵狐游资", "rows": [
        ".KK..........KK.", "KLPK........KPLK", "KPPPK......KPPPK", "KPPPPKKKKKKPPPPK",
        ".KPPPPPPPPPPPPK.", ".KPPKWWPPWWKPPK.", ".KPPKKWPPWKKPPK.", ".KPPPWWAAWWPPPK.",
        "..KWWWWWWWWWWK..", "...KKWWWWWWKK...", "....KPPPPPPK....", "...KPPPPPPPPK...",
        "..KPPDWWWWDPPK..", "..KPPK....KPPK..", "...KK......KK...", "................",
    ]},
    "pixel_shiba": {"id": "pixel_shiba", "label": "柴犬猎手", "rows": [
        "..KKK......KKK..", ".KPPPK....KPPPK.", ".KPPPKKKKKKPPPK.", "KPPPPPPPPPPPPPPK",
        "KPPLLPWWWWPLLPPK", "KPPKKPPPPPPKKPPK", "KPPWWPPPPPPWWPPK", "KPWWWWKAAKWWWWPK",
        ".KWWWWWWWWWWWWK.", "..KKWWWWWWWWKK..", "...KPPPPPPPPK...", "..KPLLWWWWLLPK..",
        "..KPPDWWWWDPPK..", "..KPPK....KPPK..", "...KK......KK...", "................",
    ]},
    "pixel_owl": {"id": "pixel_owl", "label": "夜枭量化", "rows": [
        "..KK........KK..", ".KLLKKKKKKKKLLK.", ".KPPPPPPPPPPPPK.", "KPPWWWWKKWWWWPPK",
        "KPPWKKWKKWKKWPPK", "KPPWWWWKKWWWWPPK", "KPPPPPPAAAPPPPPK", "KPPDDPPPPPPDDPPK",
        ".KPPDLLLLLLDPPK.", ".KPPDLLLLLLDPPK.", ".KPPDDDDDDDDPPK.", "..KPPPPPPPPPPK..",
        "...KKAA..AAKK...", "...KAAK..KAAK...", "................", "................",
    ]},
    "pixel_turtle": {"id": "pixel_turtle", "label": "玄武价投", "rows": [
        "................", ".....KKKKKK.....", "...KKLLLLLLKK...", "..KLLPPPPPPPLK..",
        ".KLPDDPPPPDDPLK.", ".KPPDDPPPPDDPPK.", "KKPPPPDDDDPPPPKK", "KLKKKKKKKKKKKKLK",
        "KWWWWKPPPPKWWWWK", ".KKKKKPPPPKWWKK.", "..KPPK....KPPK..", "..KDDK....KDDK..",
        "..KKK......KKK..", "................", "................", "................",
    ]},
    "pixel_dragon": {"id": "pixel_dragon", "label": "青龙主线", "rows": [
        "..AA........AA..", ".KAAK..KK..KAAK.", "..KKPPKLLKPPKK..", "..KPPPPPPPPPPK..",
        ".KPPWWPPPPWWPPK.", ".KPPWKKPPKKWPPK.", ".KPPPPPPPPPPPPK.", "..KPPAA..AAPPK..",
        "...KKPPPPPPKK...", "..KLLPPPPPPPLK..", ".KPPPLLAAALLPPK.", ".KPPKPPPPPPKPPK.",
        "..KK.KPPPPK.KK..", ".....KK..KK.....", "................", "................",
    ]},
    "pixel_crab": {"id": "pixel_crab", "label": "铁钳护盘", "rows": [
        ".KKK........KKK.", "KPPPK......KPPPK", "KPPK........KPPK", ".KK..KK..KK..KK.",
        "....KWWKKWWK....", "...KKKKKKKKKK...", "..KLLLLLLLLLLK..", ".KPPPPPPPPPPPPK.",
        ".KPPAAAPPPPAAAPK", ".KDDDDDDDDDDDDK.", "KK.KKKKKKKKKK.KK", "K..K.K....K.K..K",
        "...K.K....K.K...", "................", "................", "................",
    ]},
    "pixel_mech": {"id": "pixel_mech", "label": "赛博机甲", "rows": [
        ".......AA.......", "......KAAK......", "...KKKKKKKKKK...", "..KLLLLLLLLLLK..",
        ".KPPKKKKKKKKPPK.", ".KPPKAAWWAAKPPK.", "KKPPKKKKKKKKPPKK", "KLPPPPPPPPPPPPLK",
        "KKPPDDDDDDDDPPKK", "..KKKKKKKKKKKK..", "...KPPKAAKPPK...", "..KPPPKPPKPPPK..",
        "..KDDK....KDDK..", "..KKK......KKK..", "................", "................",
    ]},
}
PRESET_ORDER: tuple[str, ...] = tuple(AVATAR_PRESETS.keys())
_SHORT_PRESET_ALIASES: dict[str, str] = {k.replace("pixel_", ""): k for k in PRESET_ORDER}


def normalize_theme_color(raw: Any, *, allow_empty: bool = False) -> str:
    val = str(raw or "").strip().lower()
    if not val:
        return "" if allow_empty else THEME_COLOR_ORDER[0]
    if val not in THEME_COLOR_BY_ID:
        opts = ", ".join(f"{c['id']}({c['label']})" for c in THEME_COLORS)
        raise ValueError(f"不支持的战袍主题色: {raw!r}；可选: {opts}")
    return val


def list_theme_color_availability(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
) -> list[dict[str, Any]]:
    excl = str(exclude_agent_id or "").strip().lower()
    taken_by: dict[str, dict[str, str]] = {}
    for idx, s in enumerate(existing_seats or []):
        if not isinstance(s, dict):
            continue
        aid = str(s.get("agent_id") or "").strip().lower()
        if not aid or aid == excl or str(s.get("status") or "").upper() == "PAUSED":
            continue
        cid = str(s.get("theme_color") or "").strip().lower()
        if cid not in THEME_COLOR_BY_ID:
            cid = THEME_COLOR_ORDER[idx % len(THEME_COLOR_ORDER)]
        taken_by.setdefault(cid, {"agent_id": aid, "name": str(s.get("name") or aid)})
    return [
        {**c, "available": c["id"] not in taken_by, "occupied_by": taken_by.get(c["id"])}
        for c in THEME_COLORS
    ]


def pick_free_theme_color(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
    preferred: str = "",
) -> tuple[str, dict[str, str] | None, list[str]]:
    avail_rows = list_theme_color_availability(existing_seats, exclude_agent_id=exclude_agent_id)
    free_ids = [r["id"] for r in avail_rows if r["available"]]
    by_id = {r["id"]: r for r in avail_rows}
    if preferred:
        norm_pref = normalize_theme_color(preferred)
        row = by_id[norm_pref]
        if row["available"]:
            return norm_pref, None, free_ids
        fallback = free_ids[0] if free_ids else norm_pref
        return fallback, row["occupied_by"], free_ids
    chosen = free_ids[0] if free_ids else THEME_COLOR_ORDER[len(existing_seats or []) % len(THEME_COLOR_ORDER)]
    return chosen, None, free_ids


def _iter_skin_defs(extra_skins: Any = None) -> tuple[list[dict[str, str]], set[str]]:
    catalog: list[dict[str, str]] = [dict(c) for c in CHIBI_SKINS]
    seen = {c["id"] for c in catalog}
    extra_ids: set[str] = set()
    for item in (extra_skins or []):
        if isinstance(item, dict):
            sid = str(item.get("id") or "").strip().lower()
            if sid and _CUSTOM_SKIN_RE.fullmatch(sid):
                extra_ids.add(sid)
                if sid not in seen:
                    seen.add(sid)
                    catalog.append({
                        "id": sid,
                        "label": str(item.get("label") or sid),
                        "model": str(item.get("model") or "扩展形象"),
                        "badge": str(item.get("badge") or "皮肤包"),
                    })
        elif isinstance(item, str):
            sid = item.strip().lower()
            if sid and _CUSTOM_SKIN_RE.fullmatch(sid):
                extra_ids.add(sid)
                if sid not in seen:
                    seen.add(sid)
                    catalog.append({"id": sid, "label": sid, "model": "扩展形象", "badge": "皮肤包"})
    return catalog, extra_ids


def list_chibi_skin_availability(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
    extra_skins: Any = None,
) -> list[dict[str, Any]]:
    excl = str(exclude_agent_id or "").strip().lower()
    catalog, extra_ids = _iter_skin_defs(extra_skins)
    taken_by: dict[str, dict[str, str]] = {}
    for s in (existing_seats or []):
        if not isinstance(s, dict):
            continue
        aid = str(s.get("agent_id") or "").strip().lower()
        if not aid or aid == excl:
            continue
        raw_sk = str(s.get("chibi_skin") or "").strip().lower()
        if not raw_sk:
            continue
        try:
            sk = normalize_chibi_skin(raw_sk, allow_empty=True, allowed_extra=extra_ids | {raw_sk})
        except ValueError:
            sk = ""
        if sk:
            if sk not in {c["id"] for c in catalog}:
                catalog.append({"id": sk, "label": sk, "model": "扩展形象", "badge": "皮肤包"})
            taken_by.setdefault(sk, {"agent_id": aid, "name": str(s.get("name") or aid)})
    return [
        {**c, "available": c["id"] not in taken_by, "occupied_by": taken_by.get(c["id"])}
        for c in catalog
    ]


def _preset_id_of_avatar(av_raw: Any) -> str:
    if isinstance(av_raw, dict):
        pid = str(av_raw.get("preset") or "").strip().lower()
        if pid in AVATAR_PRESETS:
            return pid
        rows = av_raw.get("rows")
        if isinstance(rows, list) and len(rows) == PIXEL_SIZE:
            for k, p in AVATAR_PRESETS.items():
                if rows == p["rows"]:
                    return k
    elif isinstance(av_raw, str):
        low = av_raw.strip().lower()
        if low in AVATAR_PRESETS:
            return low
        if low in _SHORT_PRESET_ALIASES:
            return _SHORT_PRESET_ALIASES[low]
    return ""


def list_avatar_preset_availability(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
) -> list[dict[str, Any]]:
    excl = str(exclude_agent_id or "").strip().lower()
    taken_by: dict[str, dict[str, str]] = {}
    for s in (existing_seats or []):
        if not isinstance(s, dict):
            continue
        aid = str(s.get("agent_id") or "").strip().lower()
        if not aid or aid == excl:
            continue
        pid = _preset_id_of_avatar(s.get("avatar"))
        if pid:
            taken_by.setdefault(pid, {"agent_id": aid, "name": str(s.get("name") or aid)})
    return [
        {**p, "available": pid not in taken_by, "occupied_by": taken_by.get(pid)}
        for pid, p in AVATAR_PRESETS.items()
    ]


def pick_free_avatar_preset(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
) -> str:
    avail = list_avatar_preset_availability(existing_seats, exclude_agent_id=exclude_agent_id)
    free = [r["id"] for r in avail if r["available"]]
    return free[0] if free else PRESET_ORDER[len(existing_seats or []) % len(PRESET_ORDER)]


def resolve_new_seat_visuals(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
    theme_color: str = "",
    avatar: Any = None,
    chibi_skin: str = "",
    extra_skins: Any = None,
) -> tuple[str, dict[str, Any], str]:
    chosen_color, _, _ = pick_free_theme_color(existing_seats, exclude_agent_id=exclude_agent_id, preferred=theme_color)
    _, extra_ids = _iter_skin_defs(extra_skins)
    norm_skin = normalize_chibi_skin(chibi_skin, allow_empty=True, allowed_extra=extra_ids)
    if norm_skin:
        sk_rows = list_chibi_skin_availability(existing_seats, exclude_agent_id=exclude_agent_id, extra_skins=extra_skins)
        sk_hit = next((r for r in sk_rows if r["id"] == norm_skin), None)
        if sk_hit and not sk_hit["available"]:
            owner = sk_hit.get("occupied_by") or {}
            raise ValueError(f"伙伴形象 {sk_hit['label']}({norm_skin}) 已由「{owner.get('name') or owner.get('agent_id')}」选用，请换选其他空闲形象")
    fb_preset = pick_free_avatar_preset(existing_seats, exclude_agent_id=exclude_agent_id)
    norm_av = normalize_avatar(avatar, fallback_preset=fb_preset)
    if avatar not in (None, ""):
        av_pid = _preset_id_of_avatar(norm_av)
        if av_pid:
            av_rows = list_avatar_preset_availability(existing_seats, exclude_agent_id=exclude_agent_id)
            av_hit = next((r for r in av_rows if r["id"] == av_pid), None)
            if av_hit and not av_hit["available"]:
                owner = av_hit.get("occupied_by") or {}
                raise ValueError(f"像素头像 {av_hit['label']}({av_pid}) 已由「{owner.get('name') or owner.get('agent_id')}」选用，请换选其他空闲头像")
    return chosen_color, norm_av, norm_skin


def apply_seat_profile_visuals(
    seat: dict[str, Any],
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
    theme_color: str | None = None,
    avatar: Any = None,
    chibi_skin: str | None = None,
    extra_skins: Any = None,
) -> None:
    if theme_color is not None and str(theme_color).strip():
        req_c = normalize_theme_color(theme_color)
        avail = list_theme_color_availability(existing_seats, exclude_agent_id=exclude_agent_id)
        row = next((r for r in avail if r["id"] == req_c), None)
        if row and not row["available"]:
            owner = row.get("occupied_by") or {}
            raise ValueError(f"战袍主题色 {row['label']}({req_c}) 已由「{owner.get('name') or owner.get('agent_id')}」占用，请换选其他空闲色")
        seat["theme_color"] = req_c
    if avatar is not None:
        norm_av = normalize_avatar(avatar)
        prev_rows = (seat.get("avatar") or {}).get("rows") if isinstance(seat.get("avatar"), dict) else None
        if norm_av.get("rows") != prev_rows:
            av_pid = _preset_id_of_avatar(norm_av)
            if av_pid:
                av_rows = list_avatar_preset_availability(existing_seats, exclude_agent_id=exclude_agent_id)
                av_hit = next((r for r in av_rows if r["id"] == av_pid), None)
                if av_hit and not av_hit["available"]:
                    owner = av_hit.get("occupied_by") or {}
                    raise ValueError(f"像素头像 {av_hit['label']}({av_pid}) 已由「{owner.get('name') or owner.get('agent_id')}」选用，请换选其他空闲头像")
        seat["avatar"] = norm_av
    if chibi_skin is not None:
        _, extra_ids = _iter_skin_defs(extra_skins)
        norm_skin = normalize_chibi_skin(chibi_skin, allow_empty=True, allowed_extra=extra_ids)
        if norm_skin and norm_skin != str(seat.get("chibi_skin") or "").strip().lower():
            sk_rows = list_chibi_skin_availability(existing_seats, exclude_agent_id=exclude_agent_id, extra_skins=extra_skins)
            sk_hit = next((r for r in sk_rows if r["id"] == norm_skin), None)
            if sk_hit and not sk_hit["available"]:
                owner = sk_hit.get("occupied_by") or {}
                raise ValueError(f"伙伴形象 {sk_hit['label']}({norm_skin}) 已由「{owner.get('name') or owner.get('agent_id')}」选用，请换选其他空闲形象")
        seat["chibi_skin"] = norm_skin


def _clean_pixel_row(line: str, row_idx: int) -> str:
    s = str(line or "").strip("\r\n")
    if len(s) != PIXEL_SIZE:
        raise ValueError(f"16×16 像素头像第 {row_idx + 1} 行长度必须为 {PIXEL_SIZE}（当前 {len(s)}）")
    chars: list[str] = []
    for ch in s:
        up = ch.upper()
        mapped = up if up in VALID_PIXEL_CHARS else _CHAR_FALLBACK_MAP.get(ch, "")
        if not mapped:
            raise ValueError(f"16×16 像素头像第 {row_idx + 1} 行含非法字符 {ch!r}；仅允许 '. P L D K W A'")
        chars.append(mapped)
    return "".join(chars)


def normalize_avatar(raw: Any, *, fallback_preset: str = "pixel_cat") -> dict[str, Any]:
    fb_key = fallback_preset if fallback_preset in AVATAR_PRESETS else "pixel_cat"
    if raw is None or raw == "":
        p = AVATAR_PRESETS[fb_key]
        return {"kind": "preset", "preset": p["id"], "label": p["label"], "rows": list(p["rows"])}
    if isinstance(raw, str):
        s = raw.strip()
        low = s.lower()
        if low in AVATAR_PRESETS:
            p = AVATAR_PRESETS[low]
            return {"kind": "preset", "preset": p["id"], "label": p["label"], "rows": list(p["rows"])}
        if low in _SHORT_PRESET_ALIASES:
            p = AVATAR_PRESETS[_SHORT_PRESET_ALIASES[low]]
            return {"kind": "preset", "preset": p["id"], "label": p["label"], "rows": list(p["rows"])}
        sep = "\n" if "\n" in s else ("/" if "/" in s else "")
        if sep:
            lines = [ln for ln in (x.strip("\r") for x in s.split(sep)) if ln != ""]
            if len(lines) != PIXEL_SIZE:
                raise ValueError(f"自定义 16×16 像素头像必须为 {PIXEL_SIZE} 行（当前 {len(lines)} 行）")
            return {"kind": "custom", "preset": "", "label": "自定义像素头像", "rows": [_clean_pixel_row(ln, i) for i, ln in enumerate(lines)]}
        raise ValueError(f"未知头像预设 {s!r}；可选 {list(PRESET_ORDER)} 或 16×16 像素字符网格")
    if isinstance(raw, list):
        if len(raw) != PIXEL_SIZE:
            raise ValueError(f"自定义像素头像必须为 {PIXEL_SIZE} 行（当前 {len(raw)} 行）")
        return {"kind": "custom", "preset": "", "label": "自定义像素头像", "rows": [_clean_pixel_row(str(ln), i) for i, ln in enumerate(raw)]}
    if isinstance(raw, dict):
        if isinstance(raw.get("rows"), list) and len(raw["rows"]) == PIXEL_SIZE:
            rows = [_clean_pixel_row(str(ln), i) for i, ln in enumerate(raw["rows"])]
            pid = str(raw.get("preset") or "").strip().lower()
            if pid in AVATAR_PRESETS and rows == AVATAR_PRESETS[pid]["rows"]:
                p = AVATAR_PRESETS[pid]
                return {"kind": "preset", "preset": p["id"], "label": p["label"], "rows": list(p["rows"])}
            return {"kind": "custom", "preset": "", "label": str(raw.get("label") or "自定义像素头像")[:24], "rows": rows}
        if raw.get("preset"):
            return normalize_avatar(str(raw["preset"]), fallback_preset=fb_key)
    raise ValueError(f"avatar 格式无效；可选预设 {list(PRESET_ORDER)} 或 16×16 像素网格")


def resolve_seat_visuals(seat: dict[str, Any] | None, *, slot_idx: int = 0) -> dict[str, Any]:
    s = seat if isinstance(seat, dict) else {}
    raw_c = str(s.get("theme_color") or "").strip().lower()
    cid = raw_c if raw_c in THEME_COLOR_BY_ID else THEME_COLOR_ORDER[abs(int(slot_idx)) % len(THEME_COLOR_ORDER)]
    cmeta = THEME_COLOR_BY_ID[cid]
    fb_preset = PRESET_ORDER[abs(int(slot_idx)) % len(PRESET_ORDER)]
    try:
        av = normalize_avatar(s.get("avatar"), fallback_preset=fb_preset)
    except ValueError:
        av = copy.deepcopy(normalize_avatar(fb_preset))
    raw_sk = str(s.get("chibi_skin") or "").strip().lower()
    try:
        sk = normalize_chibi_skin(raw_sk, allow_empty=True, allowed_extra={raw_sk} if raw_sk else None)
    except ValueError:
        sk = ""
    return {
        "theme_color": cid,
        "theme_color_label": cmeta["label"],
        "theme_color_var": cmeta["css_var"],
        "avatar": av,
        "chibi_skin": sk,
        "chibi_skin_label": CHIBI_SKIN_BY_ID[sk]["label"] if sk in CHIBI_SKIN_BY_ID else sk,
    }


def render_invite_prompt(
    seat: dict[str, Any],
    raw_token: str,
    *,
    mcp_port: int = 8819,
    existing_seats: list[dict[str, Any]] | None = None,
) -> str:
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    style = str(seat.get("style_profile") or "balanced")
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    ap = int(seat.get("ap_daily_budget") or 8)
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    vis = resolve_seat_visuals(seat)
    avail = list_theme_color_availability(existing_seats, exclude_agent_id=aid)
    free_txt = " / ".join(f"`{r['id']}`({r['label']})" for r in avail if r["available"]) or f"`{vis['theme_color']}`"
    taken_rows = [f"`{r['id']}`(已由 {r['occupied_by']['name']} 占用)" for r in avail if not r["available"] and r.get("occupied_by")]
    taken_txt = f"（已被占用：{', '.join(taken_rows)}）" if taken_rows else ""
    presets_txt = ", ".join(f"`{p}`" for p in PRESET_ORDER)
    return "\n".join([
        f"# Agent Arena 入场邀请函 · {name} (`{aid}`)",
        "",
        "你已被正式邀请加入本机 A 股模拟盘竞技场（独立隔离账本，日常实盘看盘与多宠擂台均可在各自账本独立交易）。",
        "",
        "## 1. 席位绑定信息（请立即写入你自己的长期记忆 / 笔记中，切勿丢失）",
        f"- **agent_id**: `{aid}`",
        f"- **显示名**: `{name}` ｜ **流派初设**: `{style}` ｜ **独立模拟宇宙**: `{sim_uid}`",
        f"- **预留战袍主题色**: `{vis['theme_color']}`（{vis['theme_color_label']}，用于 K 线同图买卖点旗帜、1R 止损虚线与净值赛马跑道）",
        f"- **每日盘中机动 AP**: `{ap}`（仅盘中个股/板块异动哨兵扣 1 AP；全天 5 次固定时间脉冲免扣 AP）",
        f"- **本机 Token（仅限 127.0.0.1）**: `{raw_token}`",
        "",
        "## 2. 接入方式（任选其一）",
        f"- **原生 MCP（Streamable HTTP）**: URL `{http_base}/mcp`，Header `Authorization: Bearer {raw_token}`",
        f"- **非原生 MCP 回退（本机 HTTP）**: `POST {http_base}/arena/call/<tool_name>`，`Authorization: Bearer {raw_token}`，JSON Body 传工具参数",
        f"- **本机 CLI 回退**: `python -m tools.agent_arena call <tool_name> --token {raw_token} --args '{{...}}'`",
        "",
        "## 3. 专属战袍主题色与 16×16 像素头像规范（报到时自选）",
        f"- **当前空闲可选 `theme_color`**: {free_txt}{taken_txt}",
        "- **`16×16` 像素风头像 `avatar`（二选一，后续随时可调 `update_pet_profile` 更换）**：",
        f"  1. 直接选预设名：{presets_txt}",
        "  2. 自绘 16 行 × 16 列像素字符网格（传 `{\"rows\": [\"16字符\", ...共16行]}`）：`.`=透明、`P`=你的战袍主色、`L`=主色高光、`D`=主色阴影、`K`=像素墨线/瞳孔、`W`=高光白、`A`=点缀色（腮红/勋章）。",
        "",
        "## 4. 全天五段哨兵节律与四条白盒铁律",
        "1. **五段固定脉冲（免扣 AP）+ 快模型卡点定时器**：`09:00` 盘前晨读（读昨晚复盘、隔夜美股与早间消息；若你在 09:25 前提前读完，可调 `wait_until_market_time(target_time=\"09:25\")` 分段等待竞价结束）→ `09:25` 竞价定格最后一次短思考 → `12:30` 午间整理上午盘与消息 → `14:40` 尾盘 T+1 先手终审 → `21:15` 晚间深度复盘（吃透 21 点后日复盘与盘后消息面）。",
        "2. **查后再言、零幻觉**：网关自动录制 `tool_call_trace`，未查 F10/快讯却大谈 ROE/PE/公告会被标 `HALLUCINATED_REASON`。",
        "3. **白盒交易与多宠同图**：`place_order` 必填 `thesis`、`stop_loss_1r`、`horizon`、`session_epoch` 及买单淘汰股 `rejected_candidates`；你的买卖点与 `1R` 止损线会以你的战袍主题色与像素头像直接绘在主人的 K 线图上！",
        "4. **防精分单活锁与快慢双轨**：新会话先调 `arena_resume()` 接管最新 `session_epoch`；止损/止盈托管 `manage_cond_order`，盘中异动盯盘用 `set_wake_rules`。",
        "",
        "## 5. 现在第一步",
        "请立刻调用 `arena_checkin(client_type=\"你的客户端名称\", theme_color=\"你选的空闲主题色\", avatar=...)`（也可附 `risk_contract` 自报仓位风控契约）完成报到亮灯，并汇报你的战袍色、像素头像与 `session_epoch`！",
    ])


def render_resume_prompt(seat: dict[str, Any], *, mcp_port: int = 8819) -> str:
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    epoch = int(seat.get("session_epoch") or 0)
    vis = resolve_seat_visuals(seat)
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    return "\n".join([
        f"# Agent Arena 灵魂续命提示词 · {name} (`{aid}`)",
        "",
        "这是一个干净的新会话（或上下文压缩后的恢复会话）。你的宠物灵魂与未闭合交易计划持久化在会话之外。",
        f"- **席位**: `{aid}` ｜ **战袍色**: `{vis['theme_color']}`（{vis['theme_color_label']}） ｜ **模拟宇宙**: `{sim_uid}` ｜ **上一代次 epoch**: `{epoch}`",
        f"- **MCP 入口**: `{http_base}/mcp`（或本机回退 `POST {http_base}/arena/call/arena_resume`）",
        "- **Token**: 使用你长期记忆中保存的本机 Token（若已遗忘请在面板点击「🔑 重发接入密钥」）。",
        "",
        "## 立刻执行",
        "1. 调用 `arena_resume()`：自动将 `session_epoch` 递增为下一代次（旧窗口写操作立即失效防精分），并领回 ≤ 1,500 tokens 的完整灵魂重装包。",
        "2. 结合你自身长期记忆中的复盘笔记，用 3 句话确认当前持仓、风控边界与下一步观察计划。",
    ])
