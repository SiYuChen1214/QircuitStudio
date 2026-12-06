"""打包腳本的保護：重新打包不能弄丟使用者放在 dist\\QircuitStudio\\data 的設定。

背景：PyInstaller 的 --noconfirm 會把整個 dist\\QircuitStudio 刪掉重建。可攜模式的設定就在
裡面的 data\\，所以打包腳本要先搬走、之後搬回來；程式還開著時要拒絕打包。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def build_exe():
    spec = importlib.util.spec_from_file_location("build_exe", ROOT / "tools" / "build_exe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_app(app: Path, text: str = "我的設定") -> None:
    (app / "data" / "logs").mkdir(parents=True)
    (app / "data" / "settings.json").write_text(text, encoding="utf-8")
    (app / "data" / "logs" / "qcs.log").write_text("log", encoding="utf-8")
    (app / "QircuitStudio.exe").write_text("old build", encoding="utf-8")


def wipe_and_rebuild(app: Path) -> None:
    """模擬 PyInstaller --noconfirm：整個資料夾刪掉，再放進新的程式。"""
    import shutil

    shutil.rmtree(app)
    app.mkdir(parents=True)
    (app / "QircuitStudio.exe").write_text("new build", encoding="utf-8")


def test_data_survives_a_rebuild_that_wipes_the_app_folder(build_exe, tmp_path) -> None:
    app, backup = tmp_path / "dist" / "QircuitStudio", tmp_path / "dist" / "_keep_data"
    make_app(app)
    with build_exe.keep_user_data(app, backup):
        assert not (app / "data").exists()  # 打包期間 data\ 不在被清掉的資料夾裡
        wipe_and_rebuild(app)
    assert (app / "data" / "settings.json").read_text(encoding="utf-8") == "我的設定"
    assert (app / "data" / "logs" / "qcs.log").exists()
    assert (app / "QircuitStudio.exe").read_text(encoding="utf-8") == "new build"
    assert not backup.exists()


def test_data_is_restored_even_if_the_build_fails(build_exe, tmp_path) -> None:
    app, backup = tmp_path / "dist" / "QircuitStudio", tmp_path / "dist" / "_keep_data"
    make_app(app)
    with pytest.raises(RuntimeError), build_exe.keep_user_data(app, backup):
        wipe_and_rebuild(app)
        raise RuntimeError("PyInstaller 失敗")
    assert (app / "data" / "settings.json").read_text(encoding="utf-8") == "我的設定"
    assert not backup.exists()


def test_restores_even_if_the_whole_app_folder_is_gone(build_exe, tmp_path) -> None:
    import shutil

    app, backup = tmp_path / "dist" / "QircuitStudio", tmp_path / "dist" / "_keep_data"
    make_app(app)
    with pytest.raises(RuntimeError), build_exe.keep_user_data(app, backup):
        shutil.rmtree(app)  # 打包失敗到連資料夾都沒了
        raise RuntimeError("boom")
    assert (app / "data" / "settings.json").exists()


def test_no_data_folder_is_fine(build_exe, tmp_path) -> None:
    app, backup = tmp_path / "dist" / "QircuitStudio", tmp_path / "dist" / "_keep_data"
    app.mkdir(parents=True)
    with build_exe.keep_user_data(app, backup):
        pass
    assert not (app / "data").exists() and not backup.exists()


def test_leftover_backup_plus_new_data_stops_instead_of_choosing(build_exe, tmp_path) -> None:
    """上次打包半途當掉留下備份，data\\ 又有新的：兩份都是使用者的，不能擅自蓋掉其中一份。"""
    app, backup = tmp_path / "dist" / "QircuitStudio", tmp_path / "dist" / "_keep_data"
    make_app(app, "新的")
    backup.mkdir(parents=True)
    (backup / "settings.json").write_text("舊的", encoding="utf-8")
    with pytest.raises(SystemExit), build_exe.keep_user_data(app, backup):
        pytest.fail("不該進到打包")
    assert (app / "data" / "settings.json").read_text(encoding="utf-8") == "新的"
    assert (backup / "settings.json").read_text(encoding="utf-8") == "舊的"


def test_leftover_backup_without_data_is_put_back(build_exe, tmp_path) -> None:
    """上次當掉留下備份、data\\ 不見了：這次打包完把它放回去。"""
    app, backup = tmp_path / "dist" / "QircuitStudio", tmp_path / "dist" / "_keep_data"
    app.mkdir(parents=True)
    backup.mkdir(parents=True)
    (backup / "settings.json").write_text("舊的", encoding="utf-8")
    with build_exe.keep_user_data(app, backup):
        pass
    assert (app / "data" / "settings.json").read_text(encoding="utf-8") == "舊的"


def test_running_instances_is_empty_for_an_exe_that_is_not_running(build_exe, tmp_path) -> None:
    assert build_exe.running_instances(tmp_path / "QircuitStudio.exe") == []


def test_build_refuses_while_the_app_is_running(build_exe, monkeypatch) -> None:
    monkeypatch.setattr(build_exe, "running_instances", lambda _exe: [1234])
    called = []
    monkeypatch.setattr(build_exe, "_build", lambda: called.append(True))
    with pytest.raises(SystemExit, match="1234"):
        build_exe.build()
    assert called == []  # 一個檔案都沒動
