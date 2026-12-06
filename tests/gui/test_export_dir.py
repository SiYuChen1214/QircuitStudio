"""所有「匯出」的預設資料夾是桌面（存專案不是匯出，仍從專案所在的資料夾開始）。

測試不可以碰真正的桌面：`resolve_paths(program=…)`（測試用）不會設桌面，這裡另外用一個暫存資料夾
假裝成桌面（`AppPaths.export_base`）。
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from PySide6.QtWidgets import QFileDialog

from qcs.app.edits import AddOperation
from qcs.app.paths import AppPaths, desktop_dir, free_path, resolve_paths
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

BELL = [("h", (0,)), ("cx", (0, 1))]


def bell(gui) -> None:
    for gate, qubits in BELL:
        gui.ctx.document.execute(AddOperation(gate, qubits))


@pytest.fixture
def desk(gui, tmp_path):
    """把這次測試的「桌面」換成暫存資料夾，並記下每次存檔視窗被問到的起始位置。"""
    folder = tmp_path / "desk"
    folder.mkdir()
    gui.ctx.paths = dataclasses.replace(gui.ctx.paths, export_base=folder)
    asked: list[tuple[str, str]] = []  # （標題, 起始路徑）

    def fake_save(parent, title, start, *args):
        asked.append((title, str(start)))
        return "", ""  # 使用者按取消

    monkey = pytest.MonkeyPatch()
    monkey.setattr(QFileDialog, "getSaveFileName", staticmethod(fake_save))
    yield folder, asked
    monkey.undo()


def test_export_dir_is_the_desktop_when_known_else_the_output_folder(tmp_path) -> None:
    plain = AppPaths(tmp_path, tmp_path / "data", False)
    assert plain.export_dir == tmp_path / "output"
    with_desktop = AppPaths(tmp_path, tmp_path / "data", False, export_base=tmp_path / "desk")
    assert with_desktop.export_dir == tmp_path / "desk"


def test_test_paths_never_point_at_the_real_desktop(tmp_path) -> None:
    (tmp_path / "plugins").mkdir()
    paths = resolve_paths(program=tmp_path)
    assert paths.export_base is None and paths.export_dir == tmp_path / "output"


def test_desktop_dir_is_an_existing_folder_or_none(monkeypatch, tmp_path) -> None:
    found = desktop_dir()
    assert found is None or found.is_dir()
    # 找不到桌面（沒有 Desktop 資料夾）：回傳 None，呼叫端退回 output\
    monkeypatch.setattr("qcs.app.paths.sys.platform", "linux")
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    assert desktop_dir() is None
    (tmp_path / "Desktop").mkdir()
    assert desktop_dir() == tmp_path / "Desktop"


def test_free_path_never_overwrites(tmp_path) -> None:
    target = tmp_path / "numbers.csv"
    assert free_path(target) == target
    target.write_text("a", encoding="utf-8")
    assert free_path(target) == tmp_path / "numbers-2.csv"
    (tmp_path / "numbers-2.csv").write_text("b", encoding="utf-8")
    assert free_path(target) == tmp_path / "numbers-3.csv"


def test_qasm_and_latex_exports_start_at_the_desktop(gui, desk) -> None:
    folder, asked = desk
    bell(gui)
    gui.window.files.export_qasm(3)
    gui.window.files.export_qasm(2)
    gui.window.files.export_latex()
    assert len(asked) == 3
    for _title, start in asked:
        assert Path(start).parent == folder


def test_saving_a_project_does_not_start_at_the_desktop(gui, desk, tmp_path) -> None:
    _folder, asked = desk
    project_dir = tmp_path / "projects"
    project_dir.mkdir()
    gui.ctx.project_path = project_dir / "a.qcs"
    bell(gui)
    gui.window.files.save_as()
    assert asked and Path(asked[0][1]).parent == project_dir


def test_the_export_format_of_a_plugin_starts_at_the_desktop(gui, desk) -> None:
    from qcs.core.exporters import EXPORTERS, ExportFormat

    folder, asked = desk
    EXPORTERS.register(ExportFormat("t-fmt", "k", ".txt", lambda model: "x", title_literal="T"))
    try:
        bell(gui)
        gui.window.files.export_format("t-fmt")
    finally:
        EXPORTERS.unregister("t-fmt")
    assert Path(asked[0][1]).parent == folder


def test_the_figure_export_dialog_defaults_to_the_desktop(gui, desk) -> None:
    folder, _asked = desk
    gui.ctx.run_command("export.figures")
    dialog = gui.ctx.services["export_dialog"]
    try:
        assert Path(dialog.folder.text()) == folder
    finally:
        dialog.reject()


def test_csv_exports_start_at_the_desktop_and_numbers_csv_never_overwrites(
    gui, desk, qtbot
) -> None:
    folder, asked = desk
    bell(gui)
    apply_bell_noise_preset(gui.ctx)
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.results.result is not None, timeout=120000)
    (folder / "numbers.csv").write_text("我的檔案", encoding="utf-8")  # 桌面上已經有同名檔案
    gui.ctx.run_command("export.csv")
    assert (folder / "numbers.csv").read_text(encoding="utf-8") == "我的檔案"  # 沒被蓋掉
    assert (folder / "numbers-2.csv").exists()
    for panel_id in ("results.scan", "results.transpile"):
        gui.window.docking.docks[panel_id].toggleView(True)
    scan = gui.window.docking.docks["results.scan"].widget()
    transpile = gui.window.docking.docks["results.transpile"].widget()
    qtbot.waitUntil(lambda: transpile._result is not None and not transpile.running, timeout=30000)
    scan._result = object()  # 只為了讓「匯出」開存檔視窗；視窗被取消，不會用到內容
    scan.export_csv()
    transpile.export_csv()
    starts = [Path(start) for _title, start in asked]
    assert starts and all(s.parent == folder for s in starts)
    assert {s.name for s in starts} == {"scan.csv", "transpile.csv"}


def test_profile_and_noise_profile_exports_start_at_the_desktop(gui, desk) -> None:
    from qcs.gui.dialogs.profile_dialog import export_profile
    from qcs.gui.panels import noise_panel

    folder, asked = desk
    export_profile(gui.ctx, gui.window)
    noise_panel.export_profile_file(gui.ctx, gui.window)
    assert len(asked) == 2 and all(Path(start).parent == folder for _t, start in asked)
