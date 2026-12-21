# -*- coding: utf-8 -*-
"""tools/agent_arena/avatar_spec.py · 选手战袍主题色（8 款官方跨主题 Token）与 16×16 像素头像规范。"""
from __future__ import annotations

import copy
import re
from typing import Any

_CUSTOM_SKIN_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

PIXEL_SIZE = 16
VALID_PIXEL_CHARS: frozenset[str] = frozenset({".", "P", "L", "D", "K", "W", "A"})
_CHAR_FALLBACK_MAP: dict[str, str] = {
    " ": ".", "_": ".", "0": ".", "-": ".",
    "#": "K", "@": "K",
    "*": "P", "1": "P", "+": "L",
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
    "pixel_cat": {
        "id": "pixel_cat",
        "label": "像素战猫",
        "rows": [
            "..KK........KK..",
            ".KLPK......KPLK.",
            ".KPPKKKKKKKKPPK.",
            ".KPPPPPPPPPPPPK.",
            "KPLLPPPPPPPPLLPK",
            "KPWWKPPPPPPKWWPK",
            "KPWKKPPPPPPKKWPK",
            "KPPPPPPAAAPPPPPK",
            "KKPPPPPPPPPPPPKK",
            ".KDPPPKPPKPPPDK.",
            "..KKDDDDDDDDKK..",
            "...KPPPPPPPPK...",
            "..KPLLPPPPLLPK..",
            "..KPDPKKKKPDPK..",
            "..KKK......KKK..",
            "................",
        ],
    },
    "pixel_fox": {
        "id": "pixel_fox",
        "label": "灵狐游资",
        "rows": [
            ".KK..........KK.",
            "KLPK........KPLK",
            "KPPPK......KPPPK",
            "KPPPPKKKKKKPPPPK",
            ".KPPPPPPPPPPPPK.",
            ".KPPKWWPPWWKPPK.",
            ".KPPKKWPPWKKPPK.",
            ".KPPPWWAAWWPPPK.",
            "..KWWWWWWWWWWK..",
            "...KKWWWWWWKK...",
            "....KPPPPPPK....",
            "...KPPPPPPPPK...",
            "..KPPDWWWWDPPK..",
            "..KPPK....KPPK..",
            "...KK......KK...",
            "................",
        ],
    },
    "pixel_shiba": {
        "id": "pixel_shiba",
        "label": "柴犬猎手",
        "rows": [
            "..KKK......KKK..",
            ".KPPPK....KPPPK.",
            ".KPPPKKKKKKPPPK.",
            "KPPPPPPPPPPPPPPK",
            "KPPLLPWWWWPLLPPK",
            "KPPKKPPPPPPKKPPK",
            "KPPWWPPPPPPWWPPK",
            "KPWWWWKAAKWWWWPK",
            ".KWWWWWWWWWWWWK.",
            "..KKWWWWWWWWKK..",
            "...KPPPPPPPPK...",
            "..KPLLWWWWLLPK..",
            "..KPPDWWWWDPPK..",
            "..KPPK....KPPK..",
            "...KK......KK...",
            "................",
        ],
    },
    "pixel_owl": {
        "id": "pixel_owl",
        "label": "夜枭量化",
        "rows": [
            "..KK........KK..",
            ".KLLKKKKKKKKLLK.",
            ".KPPPPPPPPPPPPK.",
            "KPPWWWWKKWWWWPPK",
            "KPPWKKWKKWKKWPPK",
            "KPPWWWWKKWWWWPPK",
            "KPPPPPPAAAPPPPPK",
            "KPPDDPPPPPPDDPPK",
            ".KPPDLLLLLLDPPK.",
            ".KPPDLLLLLLDPPK.",
            ".KPPDDDDDDDDPPK.",
            "..KPPPPPPPPPPK..",
            "...KKAA..AAKK...",
            "...KAAK..KAAK...",
            "................",
            "................",
        ],
    },
    "pixel_turtle": {
        "id": "pixel_turtle",
        "label": "玄武价投",
        "rows": [
            "................",
            ".....KKKKKK.....",
            "...KKLLLLLLKK...",
            "..KLLPPPPPPPLK..",
            ".KLPDDPPPPDDPLK.",
            ".KPPDDPPPPDDPPK.",
            "KKPPPPDDDDPPPPKK",
            "KLKKKKKKKKKKKKLK",
            "KWWWWKPPPPKWWWWK",
            ".KKKKKPPPPKWWKK.",
            "..KPPK....KPPK..",
            "..KDDK....KDDK..",
            "..KKK......KKK..",
            "................",
            "................",
            "................",
        ],
    },
    "pixel_dragon": {
        "id": "pixel_dragon",
        "label": "青龙主线",
        "rows": [
            "..AA........AA..",
            ".KAAK..KK..KAAK.",
            "..KKPPKLLKPPKK..",
            "..KPPPPPPPPPPK..",
            ".KPPWWPPPPWWPPK.",
            ".KPPWKKPPKKWPPK.",
            ".KPPPPPPPPPPPPK.",
            "..KPPAA..AAPPK..",
            "...KKPPPPPPKK...",
            "..KLLPPPPPPPLK..",
            ".KPPPLLAAALLPPK.",
            ".KPPKPPPPPPKPPK.",
            "..KK.KPPPPK.KK..",
            ".....KK..KK.....",
            "................",
            "................",
        ],
    },
    "pixel_crab": {
        "id": "pixel_crab",
        "label": "铁钳护盘",
        "rows": [
            ".KKK........KKK.",
            "KPPPK......KPPPK",
            "KPPK........KPPK",
            ".KK..KK..KK..KK.",
            "....KWWKKWWK....",
            "...KKKKKKKKKK...",
            "..KLLLLLLLLLLK..",
            ".KPPPPPPPPPPPPK.",
            ".KPPAAAPPPPAAAPK",
            ".KDDDDDDDDDDDDK.",
            "KK.KKKKKKKKKK.KK",
            "K..K.K....K.K..K",
            "...K.K....K.K...",
            "................",
            "................",
            "................",
        ],
    },
    "pixel_mech": {
        "id": "pixel_mech",
        "label": "赛博机甲",
        "rows": [
            ".......AA.......",
            "......KAAK......",
            "...KKKKKKKKKK...",
            "..KLLLLLLLLLLK..",
            ".KPPKKKKKKKKPPK.",
            ".KPPKAAWWAAKPPK.",
            "KKPPKKKKKKKKPPKK",
            "KLPPPPPPPPPPPPLK",
            "KKPPDDDDDDDDPPKK",
            "..KKKKKKKKKKKK..",
            "...KPPKAAKPPK...",
            "..KPPPKPPKPPPK..",
            "..KDDK....KDDK..",
            "..KKK......KKK..",
            "................",
            "................",
        ],
    },
}
PRESET_ORDER: tuple[str, ...] = tuple(AVATAR_PRESETS.keys())
_SHORT_PRESET_ALIASES: dict[str, str] = {k.replace("pixel_", ""): k for k in PRESET_ORDER}


def normalize_theme_color(raw: Any, *, allow_empty: bool = False) -> str:
    val = str(raw or "").strip().lower()
    if not val:
        return "" if allow_empty else THEME_COLOR_ORDER[0]
    if val not in THEME_COLOR_BY_ID:
        opts = ", ".join(f"{c['id']}({c['label']})" for c in THEME_COLORS)
        raise ValueError(f"不支持的 theme_color: {raw!r}；可选主题色: {opts}")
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


def list_chibi_skin_availability(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
) -> list[dict[str, Any]]:
    excl = str(exclude_agent_id or "").strip().lower()
    catalog: list[dict[str, str]] = [dict(c) for c in CHIBI_SKINS]
    seen = {c["id"] for c in catalog}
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
            sk = normalize_chibi_skin(raw_sk, allow_empty=True, allowed_extra={raw_sk})
        except ValueError:
            sk = ""
        if sk:
            if sk not in seen:
                seen.add(sk)
                catalog.append({"id": sk, "label": sk, "model": "扩展形象", "badge": "皮肤包"})
            taken_by.setdefault(sk, {"agent_id": aid, "name": str(s.get("name") or aid)})
    return [
        {**c, "available": c["id"] not in taken_by, "occupied_by": taken_by.get(c["id"])}
        for c in catalog
    ]


def pick_free_chibi_skin(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
    preferred: str = "",
    allowed_extra: set[str] | frozenset[str] | None = None,
) -> tuple[str, dict[str, str] | None, list[str]]:
    avail_rows = list_chibi_skin_availability(existing_seats, exclude_agent_id=exclude_agent_id)
    free_ids = [r["id"] for r in avail_rows if r["available"]]
    norm_pref = normalize_chibi_skin(preferred, allow_empty=True, allowed_extra=allowed_extra)
    if not norm_pref:
        return "", None, free_ids
    hit = next((r for r in avail_rows if r["id"] == norm_pref), None)
    if hit and not hit["available"]:
        fallback = free_ids[0] if free_ids else ""
        return fallback, hit.get("occupied_by"), free_ids
    return norm_pref, None, free_ids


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


def pick_free_avatar(
    existing_seats: list[dict[str, Any]] | None,
    *,
    exclude_agent_id: str = "",
    requested_avatar: Any = None,
    current_avatar: Any = None,
) -> tuple[dict[str, Any], dict[str, str] | None]:
    avail = list_avatar_preset_availability(existing_seats, exclude_agent_id=exclude_agent_id)
    free_ids = [r["id"] for r in avail if r["available"]]
    fb = free_ids[0] if free_ids else PRESET_ORDER[len(existing_seats or []) % len(PRESET_ORDER)]
    norm_av = normalize_avatar(requested_avatar if requested_avatar is not None else current_avatar, fallback_preset=fb)
    if requested_avatar is not None:
        pid = _preset_id_of_avatar(norm_av)
        hit = next((r for r in avail if r["id"] == pid), None) if pid else None
        if hit and not hit["available"]:
            return normalize_avatar(fb), hit.get("occupied_by")
    return norm_av, None


def resolve_checkin_visuals(
    all_seats: list[dict[str, Any]],
    seat: dict[str, Any],
    *,
    theme_color: str | None = None,
    avatar: Any = None,
    chibi_skin: str | None = None,
) -> tuple[str, dict[str, Any], str, list[str], str]:
    pref_color = str(theme_color or seat.get("theme_color") or "").strip().lower()
    cur_skin = str(seat.get("chibi_skin") or "").strip().lower()
    req_skin = chibi_skin if chibi_skin is not None else cur_skin
    chosen_color, conflict_owner, free_colors = pick_free_theme_color(
        all_seats, exclude_agent_id=seat["agent_id"], preferred=pref_color,
    )
    norm_av, av_conflict_owner = pick_free_avatar(
        all_seats, exclude_agent_id=seat["agent_id"],
        requested_avatar=avatar, current_avatar=seat.get("avatar"),
    )
    norm_skin, skin_conflict_owner, _ = pick_free_chibi_skin(
        all_seats, exclude_agent_id=seat["agent_id"], preferred=req_skin,
        allowed_extra={cur_skin} if cur_skin else None,
    )
    notices: list[str] = []
    if conflict_owner and theme_color:
        notices.append(f"所选主题色 {pref_color} 已由「{conflict_owner['name']}」占用，已自动分配空闲色 {chosen_color}。")
    if skin_conflict_owner and chibi_skin:
        notices.append(f"所选伙伴形象 {chibi_skin} 已由「{skin_conflict_owner['name']}」选用，已自动分配空闲形象 {norm_skin or '默认'}。")
    if av_conflict_owner and avatar is not None:
        notices.append(f"所选像素头像已由「{av_conflict_owner['name']}」选用，已自动分配空闲头像 {norm_av.get('preset') or '默认'}。")
    return chosen_color, norm_av, norm_skin, free_colors, " ".join(notices)


def _clean_pixel_row(line: str, row_idx: int) -> str:
    s = str(line or "").strip("\r\n")
    if len(s) != PIXEL_SIZE:
        raise ValueError(f"16×16 像素头像第 {row_idx + 1} 行长度必须为 {PIXEL_SIZE}（当前为 {len(s)}）")
    chars: list[str] = []
    for ch in s:
        up = ch.upper()
        mapped = up if up in VALID_PIXEL_CHARS else _CHAR_FALLBACK_MAP.get(ch, "")
        if not mapped:
            raise ValueError(
                f"16×16 像素头像第 {row_idx + 1} 行含非法字符 {ch!r}；仅允许 '. P L D K W A'（透明/主色/亮色/暗色/墨线/高光白/点缀色）"
            )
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
                raise ValueError(f"自定义 16×16 像素头像必须包含 {PIXEL_SIZE} 行（当前 {len(lines)} 行），或直接传预设名 {list(PRESET_ORDER)}")
            rows = [_clean_pixel_row(ln, i) for i, ln in enumerate(lines)]
            return {"kind": "custom", "preset": "", "label": "自定义像素头像", "rows": rows}
        raise ValueError(f"未知头像预设 {s!r}；可选预设 {list(PRESET_ORDER)} 或传入 16 行 × 16 列像素字符网格")

    if isinstance(raw, list):
        if len(raw) != PIXEL_SIZE:
            raise ValueError(f"自定义像素头像 rows 列表必须为 {PIXEL_SIZE} 行（当前 {len(raw)} 行）")
        rows = [_clean_pixel_row(str(ln), i) for i, ln in enumerate(raw)]
        return {"kind": "custom", "preset": "", "label": "自定义像素头像", "rows": rows}

    if isinstance(raw, dict):
        if isinstance(raw.get("rows"), list) and len(raw["rows"]) == PIXEL_SIZE:
            rows = [_clean_pixel_row(str(ln), i) for i, ln in enumerate(raw["rows"])]
            preset_id = str(raw.get("preset") or "").strip().lower()
            if preset_id in AVATAR_PRESETS and rows == AVATAR_PRESETS[preset_id]["rows"]:
                p = AVATAR_PRESETS[preset_id]
                return {"kind": "preset", "preset": p["id"], "label": p["label"], "rows": list(p["rows"])}
            return {"kind": "custom", "preset": "", "label": str(raw.get("label") or "自定义像素头像")[:24], "rows": rows}
        if raw.get("preset"):
            return normalize_avatar(str(raw["preset"]), fallback_preset=fb_key)
    raise ValueError(f"avatar 格式无效；请传预设 ID {list(PRESET_ORDER)} 或 {{'rows': [16 行 16 列 '.PLDKWA' 字符串]}}")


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
    return {
        "theme_color": cid,
        "theme_color_label": cmeta["label"],
        "theme_color_var": cmeta["css_var"],
        "avatar": av,
        "chibi_skin": (sk := normalize_chibi_skin(s.get("chibi_skin"), allow_empty=True)),
        "chibi_skin_label": CHIBI_SKIN_BY_ID[sk]["label"] if sk in CHIBI_SKIN_BY_ID else "",
    }
