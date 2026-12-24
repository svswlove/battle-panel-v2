"""盘中卡深链（ctx.card.args.tab=penetration）挂载级测试。

覆盖：b0ef1a2 复审 P1 —— frontend.js 读 ctx.args 导致 penJump 在 shell makeCtx（只提供
ctx.card.args）下恒为 null。验证深链挂载后 penJump 生效且 focusIntraday 只触发一次，
普通 tab 切换不重复触发；无参数挂载默认落 index 且不发起穿透盘中请求。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
PANEL = TESTS.parent.parent.parent.parent


def _node(script: Path, *args: str) -> dict:
    proc = subprocess.run(
        ["node", str(script), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=180, cwd=str(PANEL),
    )
    if proc.returncode != 0:
        pytest.fail("node 执行 %s 失败：\nSTDOUT:\n%s\nSTDERR:\n%s" % (
            script.name, proc.stdout[-3000:], proc.stderr[-3000:]))
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


@pytest.fixture(scope="module")
def deep_link() -> dict:
    return _node(TESTS / "mount_dom.mjs", "deepLink")


def test_deep_link_activates_penetration_and_focuses_once(deep_link: dict) -> None:
    m = deep_link["deepMount"]
    assert m["activeTab"] == "penetration"
    assert m["panelShown"] is True
    assert m["penJumpDone"] is True
    assert m["penRequests"] == 1
    assert m["idxPills"] > 0


def test_deep_link_normal_switch_does_not_refocus(deep_link: dict) -> None:
    assert deep_link["afterSwitch"] == {"refocus": 0, "penRequests": 1, "activeTab": "penetration"}
    assert deep_link["afterSameTab"] == {"refocus": 0, "penRequests": 1}


def test_plain_mount_stays_on_index(deep_link: dict) -> None:
    assert deep_link["normal"] == {"activeTab": "index", "penRequests": 0, "penJumpDone": False}
