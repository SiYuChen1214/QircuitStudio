from pathlib import Path

from qcs.app.paths import is_writable, resolve_paths


def test_portable_mode_uses_data_next_to_program(tmp_path: Path) -> None:
    p = resolve_paths(program=tmp_path)
    assert p.data == tmp_path / "data"
    assert not p.used_fallback
    assert p.settings_file == tmp_path / "data" / "settings.json"
    assert p.workspaces_dir.is_dir()
    assert p.logs_dir.is_dir()
    assert p.first_run
    assert not resolve_paths(program=tmp_path).first_run


def test_preexisting_portable_directory_with_no_settings_is_an_upgrade(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    assert not resolve_paths(program=tmp_path).first_run


def test_falls_back_to_appdata_when_data_not_writable(tmp_path: Path) -> None:
    fallback = tmp_path / "appdata" / "QCircuitStudio"
    # os.chmod 在 Windows 上做不出真正的唯讀資料夾，所以用注入的「寫入檢查」來模擬
    p = resolve_paths(program=tmp_path / "prog", fallback=fallback, writable=lambda _d: False)
    assert p.used_fallback
    assert p.data == fallback
    assert fallback.is_dir()
    assert p.first_run
    assert not resolve_paths(
        program=tmp_path / "prog", fallback=fallback, writable=lambda _d: False
    ).first_run


def test_is_writable_really_creates_and_cleans_probe(tmp_path: Path) -> None:
    d = tmp_path / "d"
    assert is_writable(d)
    assert list(d.iterdir()) == []  # 測試用的暫存檔已刪除


def test_is_writable_false_when_path_is_a_file(tmp_path: Path) -> None:
    f = tmp_path / "file.txt"
    f.write_text("x")
    assert not is_writable(f)  # 資料夾位置被檔案佔住，無法建立
