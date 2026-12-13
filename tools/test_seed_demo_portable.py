"""tools/seed_demo.py::_guard_target() 开发态与便携包模式边界单测（仅使用 tmp_path，零残留）。"""

from __future__ import annotations

from pathlib import Path
import pytest

from tools import seed_demo


def test_dev_workspace_mode_blocks_prod_ws_and_allows_external(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prod_ws = tmp_path / "OH-WorkSpace"
    repo = prod_ws / "projects" / "panel-v2"
    repo.mkdir(parents=True)
    monkeypatch.setattr(seed_demo, "REPO", repo)
    monkeypatch.delenv("PANEL_V2_DATA_DIR", raising=False)

    # 禁写仓库、生产工作区与生产 data
    for bad in (
        repo,
        repo / "sub",
        prod_ws,
        prod_ws / "data",
        prod_ws / "state" / "demo_ws",
    ):
        with pytest.raises(SystemExit):
            seed_demo._guard_target(bad)

    # 允许工作区外独立目录
    ok_dir = tmp_path / "external_demo_ws"
    assert seed_demo._guard_target(ok_dir) == ok_dir.resolve()


def test_portable_mode_allows_state_demo_ws_and_blocks_protected_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 含中文、空格、括号路径，覆盖典型 Windows 小白解压路径
    portable_root = tmp_path / "新建文件夹 (1)" / "作战面板"
    repo = portable_root / "app"
    repo.mkdir(parents=True)
    ext_data = tmp_path / "my_real_data"
    ext_data.mkdir()

    monkeypatch.setattr(seed_demo, "REPO", repo)
    monkeypatch.setenv("PANEL_V2_DATA_DIR", str(ext_data))

    # 显式放行 <PortableRoot>/state/demo_ws 及外部目录
    demo_ws = portable_root / "state" / "demo_ws"
    assert seed_demo._guard_target(demo_ws) == demo_ws.resolve()
    assert seed_demo._guard_target(demo_ws / "nested") == (demo_ws / "nested").resolve()

    other_out = tmp_path / "other_demo"
    assert seed_demo._guard_target(other_out) == other_out.resolve()

    # 严格拦截便携根目录、app/、runtime/、data/ 与 PANEL_V2_DATA_DIR
    for bad in (
        portable_root,
        repo,
        repo / "tools",
        portable_root / "runtime",
        portable_root / "runtime" / "Lib",
        portable_root / "data",
        portable_root / "data" / "panel",
        ext_data,
        ext_data / "sub",
    ):
        with pytest.raises(SystemExit):
            seed_demo._guard_target(bad)


def test_guard_rejects_drive_root_and_home_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    portable_root = tmp_path / "BattlePanel"
    repo = portable_root / "app"
    repo.mkdir(parents=True)
    monkeypatch.setattr(seed_demo, "REPO", repo)
    monkeypatch.delenv("PANEL_V2_DATA_DIR", raising=False)

    drive_root = Path(tmp_path.anchor)
    with pytest.raises(SystemExit):
        seed_demo._guard_target(drive_root)

    with pytest.raises(SystemExit):
        seed_demo._guard_target(Path.home())
