"""产物契约守门（2026-12-05 Batch 0）。

契约 `config/panel_artifacts.json` 是读白名单 / 体检清单 / 归属台账的唯一真源。
这里只锁四件事，不碰生产数据、不写 data/panel：

1. 契约本身合规（键自洽、路径在工作区内、分组与路径匹配）；
2. `paths.READABLE_PANEL` / `READABLE_JSON` 与契约对应分组**逐个相等**（多一个或少一个都算回归）；
3. 23 个插件 manifest 声明的 `data.panel` / `data.json` 100% 被契约覆盖 → 验收①；
4. 回退开关 `PANEL_ARTIFACTS_CONTRACT=0` 拿回旧硬编码字典，坏契约一律硬失败（不静默降级）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core import paths  # noqa: E402

CONTRACT = PROJECT_ROOT / "config" / "panel_artifacts.json"
PLUGINS = PROJECT_ROOT / "app" / "plugins"


def _contract() -> dict:
    with open(CONTRACT, encoding="utf-8") as f:
        return json.load(f)


def _arts() -> dict:
    return _contract()["artifacts"]


def test_contract_default_mode_is_contract():
    """生产默认走契约，不是回退分支。"""
    assert paths.ARTIFACTS_MODE == "contract", "默认模式必须从契约派生白名单"


def test_contract_groups_match_core_whitelists():
    """panel / json 两个分组必须与 core 派生的白名单逐个相等（少一个=插件读不了，多一个=白放了权限）。"""
    arts = _arts()
    panel = {k for k, v in arts.items() if v["whitelist_group"] == "panel"}
    js = {k for k, v in arts.items() if v["whitelist_group"] == "json"}
    assert panel == set(paths.READABLE_PANEL)
    assert js == set(paths.READABLE_JSON)
    # 旧硬编码副本也必须是同一集合（回退时行为一字不差）
    assert set(paths._LEGACY_READABLE_PANEL) == panel
    assert set(paths._LEGACY_READABLE_JSON) == js


#: 历史名字与文件名不同源的少数例外（白名单名字是客户端约定，不能改；文件名由生产者定）。
#: ops -> ops_status.json（旧 8800 `/api/ops.json` 的约定，见 CONTRACT §4）。
STEM_ALIASES = {"ops": "ops_status"}


def test_panel_group_paths_land_in_panel_dir():
    """panel 组解析后必须落在 PANEL_DIR 下，文件名与 key 一致（防有人把路径写真/复制串行）。"""
    arts = _arts()
    for key, ent in arts.items():
        if ent["whitelist_group"] != "panel":
            continue
        p = paths.READABLE_PANEL[key]
        assert isinstance(p, Path)
        assert p.parent == paths.PANEL_DIR, f"{key} 不在 data/panel 下：{p}"
        assert p.stem == STEM_ALIASES.get(key, key), f"{key} 与文件名 {p.name} 对不上"


def test_all_contract_paths_are_inside_workspace():
    """全部 38 条路径解析后都在工作区内，且不逃出目录（防 `..` / 绝对路径）。"""
    for key, ent in _arts().items():
        rel = ent["path"]
        assert not rel.startswith("/") and "\\" not in rel and ".." not in rel.split("/")
        if ent["whitelist_group"] == "panel":
            resolved = paths.READABLE_PANEL[key]
        elif ent["whitelist_group"] == "json":
            resolved = paths.READABLE_JSON[key]
        else:
            resolved = paths._artifact_path(rel)
        assert str(resolved).startswith(str(paths.WS)), f"{key} 解析到工作区外：{resolved}"


def test_plugin_manifests_are_fully_covered():
    """验收①：在线插件实际读的盘后 json 100% 在契约里（manifest 声明的名字一个都不能漏登记）。"""
    arts = _arts()
    panel = {k for k, v in arts.items() if v["whitelist_group"] == "panel"}
    js = {k for k, v in arts.items() if v["whitelist_group"] == "json"}
    missing_panel, missing_json = [], []
    for mf in sorted(PLUGINS.glob("*/plugin.json")):
        data = json.loads(mf.read_text(encoding="utf-8")).get("data") or {}
        for name in data.get("panel") or []:
            if name not in panel:
                missing_panel.append(f"{mf.parent.name}:{name}")
        for name in data.get("json") or []:
            if name not in js:
                missing_json.append(f"{mf.parent.name}:{name}")
    assert not missing_panel, f"data.panel 声明了契约外的名字：{missing_panel}"
    assert not missing_json, f"data.json 声明了契约外的名字：{missing_json}"


def test_contract_entries_have_required_fields():
    arts = _arts()
    assert arts
    for key, ent in arts.items():
        assert ent["key"] == key
        assert ent["whitelist_group"] in {"panel", "json", "direct", "db"}
        assert ent["tier"] in {"critical", "normal"}
        assert isinstance(ent["owner"], str) and ent["owner"]
        assert isinstance(ent["producer"], dict) and "chain_step" in ent["producer"]
        rule = ent.get("freshness_rule")
        assert isinstance(rule, dict), f"{key} 缺 freshness_rule"
        assert rule["mode"] in {"field", "mtime", "sql", "exists_only"}, key
        if rule["mode"] == "field":
            assert rule.get("date_field"), f"{key} mode=field 缺 date_field"
        if rule["mode"] == "sql":
            assert (ent.get("source") or {}).get("sql"), f"{key} mode=sql 缺 source.sql"


def test_legacy_switch_returns_old_dicts(monkeypatch):
    """回退开关：`PANEL_ARTIFACTS_CONTRACT=0` → 旧硬编码字典，行为一字不差。"""
    monkeypatch.setattr(paths, "ARTIFACTS_CONTRACT_ON", False)
    panel, js, mode = paths._derive_whitelists()
    assert mode == "legacy:switch"
    assert panel == paths._LEGACY_READABLE_PANEL
    assert js == paths._LEGACY_READABLE_JSON


def _write(tmp: Path, doc: dict) -> Path:
    p = tmp / "panel_artifacts.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return p


def _minimal() -> dict:
    return {
        "artifacts": {
            "battle_plan": {
                "key": "battle_plan", "label": "作战表", "path": "data/panel/battle_plan.json",
                "whitelist_group": "panel", "tier": "normal", "owner": "manual",
                "producer": {"chain_step": None}, "freshness_rule": {"mode": "exists_only"},
            }
        }
    }


@pytest.mark.parametrize("mutate,expect", [
    (lambda d: d, "ok"),
    (lambda d: {"artifacts": {}}, "结构不对"),
    (lambda d: {**d, "artifacts": {"battle_plan": {**_minimal()["artifacts"]["battle_plan"], "key": "x"}}}, "key 不自洽"),
    (lambda d: {**d, "artifacts": {"battle_plan": {**_minimal()["artifacts"]["battle_plan"], "path": "data/panel/../x.json"}}}, "路径非法"),
    (lambda d: {**d, "artifacts": {"battle_plan": {**_minimal()["artifacts"]["battle_plan"], "whitelist_group": "panel", "path": "data/x.json"}}}, "必须在 data/panel/ 下"),
    (lambda d: {**d, "artifacts": {"battle_plan": {**_minimal()["artifacts"]["battle_plan"], "tier": None}}}, "缺 tier/owner"),
])
def test_bad_contract_fails_loud(tmp_path, mutate, expect):
    """坏契约必须当场抛错，不允许静默降级（漏登记被藏在插件健康页是最坏的形态）。"""
    p = _write(tmp_path, mutate(_minimal()))
    if expect == "ok":
        assert paths.load_artifacts_contract(p)["battle_plan"]["key"] == "battle_plan"
        return
    with pytest.raises(RuntimeError) as ei:
        paths.load_artifacts_contract(p)
    assert expect in str(ei.value)


def test_missing_contract_fails_loud(tmp_path):
    with pytest.raises(RuntimeError) as ei:
        paths.load_artifacts_contract(tmp_path / "nope.json")
    assert "契约缺失" in str(ei.value)
