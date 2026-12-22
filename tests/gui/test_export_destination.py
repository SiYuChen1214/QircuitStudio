"""匯出目的地：記住上次的資料夾、畫面上看得到完整路徑、不會被帶進匯出的設定檔。

實測：每次匯出都從桌面開始，要重新找資料夾；欄位太窄時看不到存到哪裡。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QFileDialog

from qcs.gui.dialogs.export_dialog import ExportDialog

pytestmark = pytest.mark.gui


def test_first_export_starts_at_the_default_folder(gui) -> None:
    assert gui.ctx.settings.get("export.last_folder") == ""
    assert gui.ctx.export_start_dir() == gui.ctx.paths.export_dir


def test_the_dialog_remembers_the_last_export_folder(gui, tmp_path) -> None:
    target = tmp_path / "reports"
    target.mkdir()
    dialog = ExportDialog(gui.ctx, gui.window)
    gui.ctx.run_command("template.load.bell.phi_plus")
    dialog.folder.setText(str(target))
    for box in dialog.checks.values():
        box.setChecked(False)
    dialog.checks["circuit_own"].setChecked(True)
    dialog.dpi.setValue(72)
    dialog.do_export()
    assert gui.ctx.settings.get("export.last_folder") == str(target)
    assert ExportDialog(gui.ctx, gui.window).folder.text() == str(target)


def test_a_remembered_folder_that_no_longer_exists_falls_back(gui, tmp_path) -> None:
    gone = tmp_path / "gone"
    gone.mkdir()
    gui.ctx.remember_export_folder(gone)
    gone.rmdir()
    assert gui.ctx.export_start_dir() == gui.ctx.paths.export_dir


def test_the_full_destination_is_visible_and_selectable(gui, tmp_path) -> None:
    dialog = ExportDialog(gui.ctx, gui.window)
    deep = tmp_path / "a" / "very" / "long" / "folder"
    dialog.folder.setText(str(deep))
    assert str(deep.resolve()) in dialog.destination.text()
    assert dialog.folder.toolTip() == str(deep.resolve())


def test_save_dialogs_for_exports_remember_the_folder(gui, tmp_path, monkeypatch) -> None:
    target = tmp_path / "out"
    target.mkdir()
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *a, **k: (str(target / "x.qasm"), "")
    )
    from qcs.gui.file_actions import FileController

    actions = FileController(gui.window, gui.ctx)
    assert actions.pick_save_path("file.dialog.export_qasm", "file.filter.qasm", "x", export=True)
    assert gui.ctx.settings.get("export.last_folder") == str(target)


def test_the_last_folder_is_not_written_into_exported_profiles(gui, tmp_path) -> None:
    folder = tmp_path / "private_name"
    folder.mkdir()
    gui.ctx.remember_export_folder(folder)
    assert "export.last_folder" not in gui.ctx.settings.export_values()
    assert gui.ctx.settings.get("export.last_folder") == str(folder)


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_an_unwritable_circuit_file_is_reported(gui, tmp_path, fmt) -> None:
    """檔案寫不進去（例如 PDF 正被別的程式開著）要說出來，不能沒寫成還說「已匯出」。"""
    from qcs.gui.export import ExportOptions, export_figures

    (tmp_path / f"circuit_own.{fmt}").mkdir()  # 同名的資料夾：一定打不開
    options = ExportOptions(("circuit_own",), fmt=fmt, dpi=72, folder=tmp_path, overwrite=True)
    with pytest.raises(OSError, match="circuit_own"):
        export_figures(gui.ctx, options)
