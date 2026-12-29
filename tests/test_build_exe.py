"""打包腳本的保護：重新打包不能弄丟使用者放在 dist\\QircuitStudio\\data 的設定。

背景：PyInstaller 的 --noconfirm 會把整個 dist\\QircuitStudio 刪掉重建。可攜模式的設定就在
裡面的 data\\，所以打包腳本要先搬走、之後搬回來；程式還開著時要拒絕打包。
"""

from __future__ import annotations

import ast
import importlib.util
import re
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


def test_portable_docs_keep_local_guides_and_pin_source_links(build_exe, tmp_path) -> None:
    (tmp_path / "docs").mkdir()
    readme = tmp_path / "README.md"
    roadmap = tmp_path / "docs" / "ROADMAP.md"
    readme.write_text("[Guide](docs/使用說明.md) [Dev](.github/CONTRIBUTING.md#english)", "utf-8")
    roadmap.write_text(
        "[Test](../tests/gui/a.py) [Dev](../.github/b.md) [Home](../README.md)", "utf-8"
    )
    build_exe.link_source_files(tmp_path, "abc123")
    base = "https://github.com/SiYuChen1214/QircuitStudio/blob/abc123/"
    assert (
        readme.read_text("utf-8")
        == f"[Guide](docs/使用說明.md) [Dev]({base}.github/CONTRIBUTING.md#english)"
    )
    assert (
        roadmap.read_text("utf-8")
        == f"[Test]({base}tests/gui/a.py) [Dev]({base}.github/b.md) [Home](../README.md)"
    )


def test_every_link_in_the_portable_docs_leads_somewhere(build_exe, tmp_path) -> None:
    """安裝檔只附文件和外掛。連到程式碼、測試的連結要改連到 GitHub，不然點了找不到檔案。"""
    build_exe.copy_side_files(tmp_path)
    build_exe.link_source_files(tmp_path, "abc123")
    broken = [
        f"{page.name}: {link}"
        for page in [*tmp_path.glob("*.md"), *(tmp_path / "docs").rglob("*.md")]
        for link in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", page.read_text("utf-8"))
        if "://" not in link and not (page.parent / link).exists()
    ]
    assert broken == []


def test_nested_guide_keeps_local_assets_and_links_to_the_matching_source(
    build_exe, tmp_path
) -> None:
    page = tmp_path / "docs" / "research" / "guide.md"
    page.parent.mkdir(parents=True)
    local = "[Image](../screenshots/a.png) [Other](../tests/a.md) [Web](https://example.org/)"
    page.write_text(
        f"{local} [Code](../../tools/stress_gui.py#L1) [Settings](../../pyproject.toml#L8)",
        encoding="utf-8",
    )
    build_exe.link_source_files(tmp_path, "abc123")
    base = "https://github.com/SiYuChen1214/QircuitStudio/blob/abc123"
    assert page.read_text("utf-8") == (
        f"{local} [Code]({base}/tools/stress_gui.py#L1) [Settings]({base}/pyproject.toml#L8)"
    )


def test_source_archive_does_not_need_git(build_exe, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(build_exe, "ROOT", tmp_path)
    assert build_exe.source_ref() == "main"


def test_hand_listed_modules_exist() -> None:
    """spec 裡手寫的模組名稱要真的存在。PyInstaller 找不到時只印警告，打包仍會成功。"""
    spec = (ROOT / "tools" / "qircuit.spec").read_text(encoding="utf-8")
    listed = [
        node.value
        for statement in ast.walk(ast.parse(spec))
        if isinstance(statement, ast.AugAssign)
        and getattr(statement.target, "id", "") == "hiddenimports"
        and isinstance(statement.value, ast.List)
        for node in statement.value.elts
    ]
    assert "psutil" in listed  # 外掛要用；也確認上面真的有讀到清單
    assert [name for name in listed if importlib.util.find_spec(name) is None] == []


def test_build_refuses_while_the_app_is_running(build_exe, monkeypatch) -> None:
    monkeypatch.setattr(build_exe, "running_instances", lambda _exe: [1234])
    called = []
    monkeypatch.setattr(build_exe, "_build", lambda: called.append(True))
    with pytest.raises(SystemExit, match="1234"):
        build_exe.build()
    assert called == []  # 一個檔案都沒動
