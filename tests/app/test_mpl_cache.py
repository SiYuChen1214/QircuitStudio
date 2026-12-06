"""打包版的 matplotlib 快取資料夾：持久、搬家作廢、失敗不擋啟動（Qt-free）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from qcs.app.mpl_cache import MARKER, prepare_matplotlib_cache


def test_not_frozen_changes_nothing(paths) -> None:
    """開發版沿用 matplotlib 原本的位置（%LOCALAPPDATA%\\matplotlib），不要動它。"""
    env: dict[str, str] = {}
    assert prepare_matplotlib_cache(paths, frozen=False, environ=env) is None
    assert env == {} and not paths.matplotlib_cache_dir.exists()


def test_the_cache_dir_is_inside_the_portable_data_folder(paths) -> None:
    assert paths.matplotlib_cache_dir == paths.data / "cache" / "matplotlib"


def test_frozen_creates_the_folder_and_overrides_the_pyinstaller_temp_dir(paths, tmp_path) -> None:
    env = {"MPLCONFIGDIR": str(tmp_path / "pyinstaller-temp")}  # PyInstaller 的掛鉤剛設的
    folder = prepare_matplotlib_cache(paths, frozen=True, environ=env, install_dir=tmp_path)
    assert folder == paths.matplotlib_cache_dir and folder.is_dir()
    assert env["MPLCONFIGDIR"] == str(folder)
    assert (folder / MARKER).read_text(encoding="utf-8") == str(tmp_path.resolve())


def test_a_second_launch_in_the_same_place_keeps_the_cache(paths, tmp_path) -> None:
    """重點：第二次啟動要沿用快取（字型清單檔還在），不然每次啟動都重掃字型。"""
    env: dict[str, str] = {}
    folder = prepare_matplotlib_cache(paths, frozen=True, environ=env, install_dir=tmp_path)
    (folder / "fontlist-v3.11.0.json").write_text("{}", encoding="utf-8")
    again = prepare_matplotlib_cache(paths, frozen=True, environ=env, install_dir=tmp_path)
    assert again == folder
    assert (folder / "fontlist-v3.11.0.json").read_text(encoding="utf-8") == "{}"


def test_moving_the_whole_folder_discards_the_stale_cache(paths, tmp_path) -> None:
    """整個資料夾搬到別處：快取裡 matplotlib 自帶字型的絕對路徑已經失效（會丟 Could not open facefile），
    要丟掉重建；而且只丟快取，不能碰 data\\ 裡其他東西。"""
    env: dict[str, str] = {}
    old_home, new_home = tmp_path / "old", tmp_path / "new"
    folder = prepare_matplotlib_cache(paths, frozen=True, environ=env, install_dir=old_home)
    (folder / "fontlist-v3.11.0.json").write_text("stale", encoding="utf-8")
    keep = paths.data / "settings.json"
    keep.write_text("mine", encoding="utf-8")
    prepare_matplotlib_cache(paths, frozen=True, environ=env, install_dir=new_home)
    assert not (folder / "fontlist-v3.11.0.json").exists()  # 舊快取沒了
    assert (folder / MARKER).read_text(encoding="utf-8") == str(new_home.resolve())
    assert keep.read_text(encoding="utf-8") == "mine"  # 使用者的設定原封不動


def test_a_cache_without_a_marker_is_treated_as_stale(paths, tmp_path) -> None:
    folder = paths.matplotlib_cache_dir
    folder.mkdir(parents=True)
    (folder / "fontlist-v3.11.0.json").write_text("unknown origin", encoding="utf-8")
    prepare_matplotlib_cache(paths, frozen=True, environ={}, install_dir=tmp_path)
    assert not (folder / "fontlist-v3.11.0.json").exists()


def test_an_unusable_folder_falls_back_without_breaking_startup(
    paths, tmp_path, monkeypatch
) -> None:
    """沒有寫入權限之類：回傳 None、不改環境變數（退回 PyInstaller 的暫存資料夾，慢一點但能用）。"""
    original = Path.mkdir

    def deny(self, *args, **kwargs):
        if "matplotlib" in str(self):
            raise PermissionError("denied")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", deny)
    env = {"MPLCONFIGDIR": "keep-me"}
    assert prepare_matplotlib_cache(paths, frozen=True, environ=env, install_dir=tmp_path) is None
    assert env == {"MPLCONFIGDIR": "keep-me"}


@pytest.mark.parametrize("frozen", [True, False])
def test_the_real_environment_is_only_touched_when_frozen(
    paths, tmp_path, monkeypatch, frozen
) -> None:
    monkeypatch.delenv("MPLCONFIGDIR", raising=False)
    import os

    prepare_matplotlib_cache(
        paths, frozen=frozen, install_dir=tmp_path
    )  # 不傳 environ：用真的 os.environ
    assert ("MPLCONFIGDIR" in os.environ) is frozen
    monkeypatch.delenv("MPLCONFIGDIR", raising=False)
