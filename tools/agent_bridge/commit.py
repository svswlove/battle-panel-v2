# -*- coding: utf-8 -*-
"""tools/agent_bridge/commit.py · 乐观锁、BP-RUN 信封校验、结构熔断与原子提交闸门。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from tools.agent_bridge._common import (
    AgentBridgeError,
    atomic_write_json,
    atomic_write_text,
    now_iso,
    resolve_data_dir,
    resolve_workspace_dir,
    to_posix_path,
)
from tools.agent_bridge.policies import assert_commit_path_allowed, get_task_policy

BP_ENVELOPE_RE = re.compile(
    r"<!--\s*BP-RUN:([^|\s]+)\s*\|\s*TYPE:([^|\s]+)\s*\|\s*TARGET:([^>]+?)\s*-->"
)
_CONCEPT_SECTION_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("活跃概念", ("活跃概念",)),
    ("观察池", ("观察池",)),
    ("产业链链位映射", ("产业链链位映射", "链位映射")),
    ("已归档", ("已归档",)),
)
_HEAD_CHATTER_RE = re.compile(
    r"^(?:好的[，,。！!]?.*|当然[，,。！!]?.*|没问题[，,。！!]?.*|已(?:为您|帮你)?(?:生成|整理|完成).*|以下是.*|下面(?:是|为).*|Sure[,!.]?.*|Here(?:'s| is)\s+.*)$",
    re.I,
)
_TAIL_CHATTER_RE = re.compile(
    r"^(?:希望(?:以上|这[份篇]).*|如[果有]需(?:要)?.*|请问.*|请随时.*|以上(?:即|就)?为.*|Let me know.*|Hope this helps.*)$",
    re.I,
)


def format_bp_envelope(run_id: str, task_type: str, target_id: str) -> str:
    safe_target = str(target_id or "default").replace("-->", "").replace("|", "/").strip()
    return f"<!-- BP-RUN:{run_id} | TYPE:{task_type} | TARGET:{safe_target} -->"


def parse_bp_envelope(text: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in BP_ENVELOPE_RE.finditer(str(text or "")):
        out.append({
            "run_id": m.group(1).strip(),
            "task_type": m.group(2).strip(),
            "target_id": m.group(3).strip(),
        })
    return out


def compute_file_sha256(path: Path | str | None) -> str:
    if path is None:
        return ""
    p = Path(path)
    if not p.is_file():
        return ""
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _strip_edge_chatter(text: str) -> str:
    lines = text.splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and _HEAD_CHATTER_RE.match(lines[0].strip()):
        lines.pop(0)
        while lines and not lines[0].strip():
            lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    while lines and _TAIL_CHATTER_RE.match(lines[-1].strip()):
        lines.pop()
        while lines and not lines[-1].strip():
            lines.pop()
    return "\n".join(lines).strip()


def clean_model_output(raw: str, *, is_json: bool = False) -> str:
    """剥离 <think>...</think>、BP-RUN 信封、最外层代码围栏与首尾套话。"""
    txt = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    txt = re.sub(r"<think>[\s\S]*?</think>", "", txt, flags=re.I)
    txt = BP_ENVELOPE_RE.sub("", txt).strip()

    if m_full := re.match(r"^```(?:markdown|md|json|txt)?\s*\n([\s\S]*?)\n```\s*$", txt, flags=re.I):
        txt = m_full.group(1).strip()
    elif is_json:
        if m_j := re.search(r"```(?:json)?\s*\n([\s\S]*?)\n```", txt, flags=re.I):
            txt = m_j.group(1).strip()
    else:
        fence_pat = re.compile(r"^```(?:markdown|md)?\s*\n([\s\S]*?)\n```$", flags=re.I | re.M)
        matches = list(fence_pat.finditer(txt))
        if len(matches) == 1:
            head = txt[:matches[0].start()].strip()
            tail = txt[matches[0].end():].strip()
            head_ok = not head or (len(head.splitlines()) <= 2 and _HEAD_CHATTER_RE.match(head.splitlines()[0].strip()))
            tail_ok = not tail or (len(tail.splitlines()) <= 2 and _TAIL_CHATTER_RE.match(tail.splitlines()[-1].strip()))
            if head_ok and tail_ok:
                txt = matches[0].group(1).strip()

    if not is_json:
        txt = _strip_edge_chatter(txt)
    return (txt.rstrip() + "\n") if txt.strip() else ""


def _effective_line_count(text: str) -> int:
    return sum(1 for ln in str(text or "").splitlines() if ln.strip())


def _is_formal_existing_review(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        head = path.open("r", encoding="utf-8", errors="replace").read(1200)
    except OSError:
        return True
    if any(tok in head for tok in ("DEMO 数据", "DEMO 演示", "示例行业", "非真实行情")):
        return False
    if any(tok in head for tok in ("首日真实数据简报", "首日自动引导版", "首日根据你的本地真实数据自动生成", "中性引导档")):
        return False
    return True


def validate_task_output(
    task_type: str,
    content: str,
    *,
    target_id: str = "",
    baseline_text: str = "",
    force_overwrite: bool = False,
) -> dict[str, Any]:
    policy = get_task_policy(task_type)
    txt = str(content or "").strip()
    if not txt:
        raise AgentBridgeError("OUTPUT_EMPTY", "输出内容为空，已拒绝落盘")

    if policy.task_type == "daily_review":
        date_pat = re.escape(str(target_id or "").strip()) if target_id else r"\d{4}-\d{2}-\d{2}"
        if not re.search(rf"^#\s+日复盘\s+{date_pat}\b", txt, flags=re.M):
            raise AgentBridgeError(
                "CONTRACT_VIOLATION",
                f"每日复盘缺少标准报头 `# 日复盘 {target_id or 'YYYY-MM-DD'}`",
            )
        return {"ok": True, "line_count": _effective_line_count(txt)}

    if policy.task_type == "concept_master":
        headings = re.findall(r"^#{2,3}\s+(.+)$", txt, flags=re.M)
        missing: list[str] = []
        for label, keys in _CONCEPT_SECTION_GROUPS:
            if not any(any(k in h for k in keys) for h in headings):
                missing.append(label)
        if missing:
            raise AgentBridgeError(
                "CONTRACT_VIOLATION",
                f"概念追踪总表缺少必要分区标题: {'、'.join(missing)}",
                details={"missing_sections": missing},
            )
        orig_lines = _effective_line_count(baseline_text)
        new_lines = _effective_line_count(txt)
        if orig_lines >= 20 and not force_overwrite:
            drop_ratio = (orig_lines - new_lines) / float(orig_lines)
            if drop_ratio > 0.40:
                raise AgentBridgeError(
                    "CONTENT_SHRINK_GUARD",
                    f"概念总表有效行数从 {orig_lines} 行暴跌至 {new_lines} 行（下降 {drop_ratio * 100:.1f}% > 40%），已触发熔断保护",
                    details={
                        "orig_lines": orig_lines,
                        "new_lines": new_lines,
                        "drop_ratio": round(drop_ratio, 4),
                    },
                )
        return {"ok": True, "orig_lines": orig_lines, "new_lines": new_lines}

    if policy.task_type == "ledger_extract":
        try:
            doc = json.loads(txt)
        except ValueError as exc:
            raise AgentBridgeError("CONTRACT_VIOLATION", f"持仓提取结果不是合法 JSON: {exc}") from exc
        if not isinstance(doc, dict) or not any(isinstance(doc.get(k), list) for k in ("stocks", "positions", "trades")):
            raise AgentBridgeError(
                "CONTRACT_VIOLATION",
                "持仓提取 JSON 必须包含 stocks / positions / trades 列表字段之一",
            )
        return {"ok": True, "parsed_json": doc}

    return {"ok": True, "line_count": _effective_line_count(txt)}


def _default_runs_dir(runs_dir: Path | None, data_dir: Path | None) -> Path:
    if runs_dir is not None:
        return Path(runs_dir).expanduser().resolve()
    dd = resolve_data_dir(data_dir)
    return (dd / "panel_v2" / "agent_runs").resolve()


def _load_run(run_dir: Path) -> dict[str, Any]:
    run_file = run_dir / "run.json"
    if not run_file.is_file():
        raise AgentBridgeError("RUN_NOT_FOUND", f"未找到工单记录: {run_dir.name}")
    try:
        doc = json.loads(run_file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise AgentBridgeError("RUN_CORRUPTED", f"工单记录损坏: {exc}") from exc
    if not isinstance(doc, dict):
        raise AgentBridgeError("RUN_CORRUPTED", "工单记录格式非法")
    return doc


def _commit_sidecar_alerts(run_dir: Path, run: dict[str, Any]) -> str:
    sidecar_raw = str(run.get("sidecar_path") or "").strip()
    if run.get("task_type") != "daily_review" or not sidecar_raw:
        return ""
    src = run_dir / "output" / "alert_drafts.json"
    if not src.is_file():
        return ""
    try:
        doc = json.loads(src.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ""
    if not isinstance(doc, dict) or not isinstance(doc.get("drafts"), list):
        return ""
    trimmed = dict(doc)
    trimmed["drafts"] = doc["drafts"][:3]
    dst = Path(sidecar_raw)
    atomic_write_json(dst, trimmed)
    return to_posix_path(dst)


def commit_run_output(
    run_id: str,
    *,
    pasted_text: str | None = None,
    force_overwrite: bool = False,
    allow_formal_overwrite: bool = False,
    runs_dir: Path | None = None,
    workspace_dir: Path | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """校验、熔断并原子提交工单产物至生产目标路径（或保留预览）。"""
    r_root = _default_runs_dir(runs_dir, data_dir)
    run_dir = (r_root / str(run_id or "").strip()).resolve()
    if r_root not in run_dir.parents:
        raise AgentBridgeError("INVALID_RUN_ID", f"非法工单 ID: {run_id!r}")
    run = _load_run(run_dir)
    run_status = str(run.get("status") or "").upper()
    if run_status in ("CANCELLED", "EXPIRED", "FAILED"):
        raise AgentBridgeError("RUN_TERMINAL", f"工单已处于终态 {run_status}，已拒绝落盘", details={"status": run_status})
    task_type = str(run.get("task_type") or "")
    target_id = str(run.get("target_id") or "")
    policy = get_task_policy(task_type)

    if pasted_text is not None:
        raw_stripped = str(pasted_text).strip()
        envelopes = parse_bp_envelope(raw_stripped)
        first_line = raw_stripped.splitlines()[0].strip() if raw_stripped else ""
        last_line = raw_stripped.splitlines()[-1].strip() if raw_stripped else ""
        head_match = parse_bp_envelope(first_line)
        tail_match = parse_bp_envelope(last_line)
        expected_env = {"run_id": str(run_id).strip(), "task_type": task_type, "target_id": target_id}
        paired_ok = (
            len(envelopes) >= 2
            and len(head_match) == 1 and head_match[0] == expected_env
            and len(tail_match) == 1 and tail_match[0] == expected_env
            and all(env == expected_env for env in envelopes)
        )
        if not paired_ok:
            bad = envelopes[0] if envelopes else {"run_id": "", "task_type": "", "target_id": ""}
            raise AgentBridgeError(
                "ENVELOPE_MISMATCH",
                f"剪贴板信封必须首尾成对且完全匹配：期望 RUN={run_id}, TYPE={task_type}, TARGET={target_id}",
                details={"expected": expected_env, "actual": bad, "envelope_count": len(envelopes)},
            )
        raw_content = str(pasted_text)
    else:
        out_path = run_dir / "output" / policy.output_filename
        if not out_path.is_file():
            raise AgentBridgeError(
                "OUTPUT_MISSING",
                f"未找到物理产物文件: {to_posix_path(out_path)}",
                details={"run_id": run_id, "output_path": to_posix_path(out_path)},
            )
        raw_content = out_path.read_text(encoding="utf-8-sig", errors="replace")

    is_json = policy.commit_mode == "json_preview"
    cleaned = clean_model_output(raw_content, is_json=is_json)

    eff_ws = resolve_workspace_dir(workspace_dir or run.get("workspace_dir"))
    target_raw = str(run.get("target_path") or "").strip()
    target_path = Path(target_raw).resolve() if target_raw else None

    baseline_text = ""
    if task_type == "concept_master":
        if target_path is not None and target_path.is_file():
            baseline_text = target_path.read_text(encoding="utf-8-sig", errors="replace")
        elif (base_copy := run_dir / "input" / "baseline.md").is_file():
            baseline_text = base_copy.read_text(encoding="utf-8-sig", errors="replace")

    check = validate_task_output(
        task_type,
        cleaned,
        target_id=target_id,
        baseline_text=baseline_text,
        force_overwrite=force_overwrite,
    )

    if policy.commit_mode == "ephemeral_only":
        assert_commit_path_allowed(task_type, None, eff_ws)
        final_file = run_dir / "output" / "final.md"
        atomic_write_text(final_file, cleaned)
        run.update({"status": "DONE", "finished_at": now_iso(), "updated_at": now_iso()})
        atomic_write_json(run_dir / "run.json", run)
        return {
            "ok": True,
            "run_id": run_id,
            "status": "DONE",
            "task_type": task_type,
            "target_id": target_id,
            "committed_path": None,
            "content": cleaned,
            "preview_path": to_posix_path(final_file),
        }

    if policy.commit_mode == "json_preview":
        assert_commit_path_allowed(task_type, None, eff_ws)
        parsed = check["parsed_json"]
        preview_file = run_dir / "output" / "preview.json"
        atomic_write_json(preview_file, parsed)
        run.update({"status": "DONE", "finished_at": now_iso(), "updated_at": now_iso()})
        atomic_write_json(run_dir / "run.json", run)
        return {
            "ok": True,
            "run_id": run_id,
            "status": "DONE",
            "task_type": task_type,
            "target_id": target_id,
            "committed_path": None,
            "preview_data": parsed,
            "preview_path": to_posix_path(preview_file),
        }

    assert_commit_path_allowed(task_type, target_path, eff_ws)
    assert target_path is not None
    base_sha = str(run.get("base_sha256") or "")
    current_sha = compute_file_sha256(target_path)
    already_committed = str(run.get("status") or "").upper() == "COMMITTED"
    if current_sha != base_sha and not force_overwrite:
        cand_file = run_dir / "output" / "candidate.md"
        atomic_write_text(cand_file, cleaned)
        run.update({
            "status": "CONFLICT",
            "conflict_sha256": current_sha,
            "updated_at": now_iso(),
            "error_code": "CONFLICT",
            "error": "目标文件在任务运行期间已被修改，已暂停覆盖等待用户确认",
        })
        atomic_write_json(run_dir / "run.json", run)
        return {
            "ok": False,
            "run_id": run_id,
            "status": "CONFLICT",
            "error_code": "CONFLICT",
            "error": run["error"],
            "target_path": to_posix_path(target_path),
            "base_sha256": base_sha,
            "current_sha256": current_sha,
            "candidate_path": to_posix_path(cand_file),
        }
    if task_type == "daily_review" and not already_committed and not (force_overwrite or allow_formal_overwrite) and _is_formal_existing_review(target_path):
        cand_file = run_dir / "output" / "candidate.md"
        atomic_write_text(cand_file, cleaned)
        run.update({
            "status": "CONFLICT",
            "conflict_sha256": current_sha,
            "updated_at": now_iso(),
            "error_code": "FORMAL_REVIEW_EXISTS",
            "error": "同日已存在正式复盘稿，已暂停覆盖等待用户三选一确认（保留/备份重写/强制覆盖）",
        })
        atomic_write_json(run_dir / "run.json", run)
        return {
            "ok": False,
            "run_id": run_id,
            "status": "CONFLICT",
            "error_code": "FORMAL_REVIEW_EXISTS",
            "error": run["error"],
            "target_path": to_posix_path(target_path),
            "base_sha256": base_sha,
            "current_sha256": current_sha,
            "candidate_path": to_posix_path(cand_file),
        }

    atomic_write_text(target_path, cleaned)
    new_sha = compute_file_sha256(target_path)
    sidecar_committed = _commit_sidecar_alerts(run_dir, run)
    run.update({
        "status": "COMMITTED",
        "base_sha256": new_sha,
        "committed_path": to_posix_path(target_path),
        "committed_sha256": new_sha,
        "sidecar_committed": sidecar_committed,
        "error_code": "",
        "error": "",
        "finished_at": now_iso(),
        "updated_at": now_iso(),
    })
    atomic_write_json(run_dir / "run.json", run)
    return {
        "ok": True,
        "run_id": run_id,
        "status": "COMMITTED",
        "task_type": task_type,
        "target_id": target_id,
        "committed_path": to_posix_path(target_path),
        "committed_sha256": new_sha,
        "sidecar_committed": sidecar_committed,
    }
