# -*- coding: utf-8 -*-
"""tools/agent_bridge/policies.py · 只读任务准入策略表与工作区写路径安全守卫。"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from tools.agent_bridge._common import AgentBridgeError, to_posix_path

_INVALID_CONCEPT_CHARS_RE = re.compile(r'[\\/:*?"<>|]')
_SAFE_TARGET_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff._\-]+")


@dataclass(frozen=True)
class TaskPolicy:
    task_type: str
    label: str
    allowed_tiers: tuple[int, ...]
    requires_fs_local: bool
    writes_workspace: bool
    allow_workspace_dirs: tuple[str, ...]
    output_filename: str
    slot_prefix: str
    skill_refs: tuple[str, ...]
    commit_mode: str


TASK_POLICIES: Mapping[str, TaskPolicy] = MappingProxyType({
    "daily_review": TaskPolicy(
        task_type="daily_review",
        label="每日复盘",
        allowed_tiers=(1, 2, 3),
        requires_fs_local=False,
        writes_workspace=True,
        allow_workspace_dirs=("夏天-activity/每日复盘",),
        output_filename="draft.md",
        slot_prefix="daily_review",
        skill_refs=("references/daily-review.md", "references/data-sources.md"),
        commit_mode="workspace_file",
    ),
    "concept_master": TaskPolicy(
        task_type="concept_master",
        label="概念追踪全量总表",
        allowed_tiers=(1, 2),
        requires_fs_local=True,
        writes_workspace=True,
        allow_workspace_dirs=("夏天-activity/概念追踪",),
        output_filename="draft.md",
        slot_prefix="concept:master",
        skill_refs=("references/concept-tracker.md", "references/data-sources.md"),
        commit_mode="workspace_file",
    ),
    "concept_card": TaskPolicy(
        task_type="concept_card",
        label="单概念概况卡",
        allowed_tiers=(1, 2, 3),
        requires_fs_local=False,
        writes_workspace=True,
        allow_workspace_dirs=("夏天-activity/概念追踪",),
        output_filename="draft.md",
        slot_prefix="concept:card",
        skill_refs=("references/concept-tracker.md", "references/data-sources.md"),
        commit_mode="workspace_file",
    ),
    "stock_deep": TaskPolicy(
        task_type="stock_deep",
        label="个股/快讯报告",
        allowed_tiers=(1, 2, 3),
        requires_fs_local=False,
        writes_workspace=False,
        allow_workspace_dirs=(),
        output_filename="draft.md",
        slot_prefix="stock_deep",
        skill_refs=("references/data-sources.md",),
        commit_mode="ephemeral_only",
    ),
    "quick_ask": TaskPolicy(
        task_type="quick_ask",
        label="随手问快照",
        allowed_tiers=(1, 2, 3),
        requires_fs_local=False,
        writes_workspace=False,
        allow_workspace_dirs=(),
        output_filename="draft.md",
        slot_prefix="quick_ask",
        skill_refs=("references/data-sources.md",),
        commit_mode="ephemeral_only",
    ),
    "ledger_extract": TaskPolicy(
        task_type="ledger_extract",
        label="持仓/交割单结构化提取",
        allowed_tiers=(1, 2, 3),
        requires_fs_local=False,
        writes_workspace=False,
        allow_workspace_dirs=(),
        output_filename="draft.json",
        slot_prefix="ledger_extract",
        skill_refs=("references/real-ledger-import.md",),
        commit_mode="json_preview",
    ),
})


def get_task_policy(task_type: str) -> TaskPolicy:
    tt = str(task_type or "").strip().lower()
    if tt not in TASK_POLICIES:
        raise AgentBridgeError("UNKNOWN_TASK_TYPE", f"不支持的任务类型: {tt}")
    return TASK_POLICIES[tt]


def check_host_admission(task_type: str, host_info: Mapping[str, Any]) -> None:
    policy = get_task_policy(task_type)
    tier = int(host_info.get("tier") or 3)
    caps = host_info.get("capabilities") if isinstance(host_info.get("capabilities"), Mapping) else {}
    fs_local = bool(caps.get("fs_local"))
    if tier not in policy.allowed_tiers or (policy.requires_fs_local and not fs_local):
        raise AgentBridgeError(
            "TIER_NOT_SUPPORTED",
            f"任务「{policy.label}」仅支持本地文件权限宿主（Tier {policy.allowed_tiers}），当前宿主 {host_info.get('id')}（Tier {tier}）不可用",
            details={"task_type": policy.task_type, "host_id": host_info.get("id"), "host_tier": tier},
        )


def normalize_review_date(raw_date: str) -> str:
    digits = "".join(ch for ch in str(raw_date or "").strip() if ch.isdigit())
    if len(digits) == 8:
        dt.datetime.strptime(digits, "%Y%m%d")
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    raise AgentBridgeError("INVALID_DATE", f"复盘日期格式非法（需 YYYY-MM-DD）: {raw_date!r}")


def sanitize_concept_name(name: str) -> str:
    raw = str(name or "").strip()
    if not raw or raw in (".", "..") or _INVALID_CONCEPT_CHARS_RE.search(raw):
        raise AgentBridgeError("INVALID_CONCEPT_NAME", f"概念名非法（禁空、禁 . / .. 及路径分隔符）: {name!r}")
    return raw


def _slug_of(text: str) -> str:
    cleaned = _SAFE_TARGET_RE.sub("_", str(text or "").strip()).strip("._-")
    if cleaned:
        return cleaned[:48]
    return hashlib.sha1(str(text or "").encode("utf-8")).hexdigest()[:10]


def resolve_task_target(
    task_type: str,
    *,
    workspace_dir: Path,
    data_dir: Path,
    date: str = "",
    concept_name: str = "",
    target_id: str = "",
) -> dict[str, Any]:
    policy = get_task_policy(task_type)
    ws = Path(workspace_dir).expanduser().resolve()
    dd = Path(data_dir).expanduser().resolve()
    if policy.task_type == "daily_review":
        d_dash = normalize_review_date(date or dt.date.today().strftime("%Y-%m-%d"))
        target_path = (ws / "夏天-activity" / "每日复盘" / f"日复盘 {d_dash}.md").resolve()
        sidecar_path = (dd / "panel_v2" / "review" / "alert_drafts_latest.json").resolve()
        return {
            "target_id": d_dash,
            "slot_key": f"daily_review:{d_dash}",
            "target_path": target_path,
            "sidecar_path": sidecar_path,
        }
    if policy.task_type == "concept_master":
        target_path = (ws / "夏天-activity" / "概念追踪" / "概念与催化总表.md").resolve()
        return {
            "target_id": "master",
            "slot_key": "concept:master",
            "target_path": target_path,
            "sidecar_path": None,
        }
    if policy.task_type == "concept_card":
        cname = sanitize_concept_name(concept_name or target_id)
        slug = _slug_of(cname)
        target_path = (ws / "夏天-activity" / "概念追踪" / cname / "概况.md").resolve()
        return {
            "target_id": cname,
            "slot_key": f"concept:card:{slug}",
            "target_path": target_path,
            "sidecar_path": None,
        }
    tid = str(target_id or date or concept_name or "default").strip()
    slug = _slug_of(tid)
    return {
        "target_id": tid,
        "slot_key": f"{policy.slot_prefix}:{slug}",
        "target_path": None,
        "sidecar_path": None,
    }


def assert_commit_path_allowed(task_type: str, target_path: Path | None, workspace_dir: Path) -> None:
    """代码级硬拦截：防止 stock_deep / quick_ask / ledger_extract 或越界路径写入生产文档目录。"""
    policy = get_task_policy(task_type)
    if not policy.writes_workspace:
        if target_path is not None:
            raise AgentBridgeError(
                "WRITE_FORBIDDEN",
                f"任务「{policy.label}」严禁写入工作区生产目录: {to_posix_path(target_path)}",
            )
        return
    if target_path is None:
        raise AgentBridgeError("TARGET_MISSING", f"任务「{policy.label}」缺少合法落盘目标路径")
    ws = Path(workspace_dir).expanduser().resolve()
    tp = Path(target_path).expanduser().resolve()
    allowed_roots = [(ws / rel).resolve() for rel in policy.allow_workspace_dirs]
    if not any(root in tp.parents for root in allowed_roots):
        raise AgentBridgeError(
            "WRITE_FORBIDDEN",
            f"目标路径超出任务「{policy.label}」白名单目录: {to_posix_path(tp)}",
        )
