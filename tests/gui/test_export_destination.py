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


@pytest.mark.parametrize("spelling", ["home", "relative", "absolute"])
def test_preview_write_notification_and_next_dialog_use_the_same_folder(
    gui, tmp_path, monkeypatch, spelling
) -> None:
    home, work = tmp_path / "home", tmp_path / "work"
    home.mkdir()
    work.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(work)
    folder_text, target = {
        "home": ("~/reports", home / "reports"),
        "relative": ("my figures", work / "my figures"),
        "absolute": (str(tmp_path / "absolute"), tmp_path / "absolute"),
    }[spelling]
    notifications = []
    monkeypatch.setitem(
        gui.ctx.services, "notify_status", lambda key, **data: notifications.append((key, data))
    )
    gui.ctx.run_command("template.load.bell.phi_plus")
    dialog = ExportDialog(gui.ctx, gui.window)
    for key, box in dialog.checks.items():
        box.setChecked(key == "circuit_own")
    dialog.dpi.setValue(72)
    dialog.folder.setText(folder_text)
    assert dialog.folder.toolTip() == str(target)
    assert str(target) in dialog.destination.text()
    dialog.go.click()
    output = target / "circuit_own.png"
    assert dialog.written == [output]
    assert output.read_bytes().startswith(b"\x89PNG")
    assert not (work / "~").exists()
    assert notifications[-1] == ("status.figures_saved", {"count": 1, "folder": str(target)})
    assert ExportDialog(gui.ctx, gui.window).folder.text() == str(target)


@pytest.mark.parametrize("text", ["", "  "])
def test_blank_destination_cannot_write_or_replace_the_remembered_folder(
    gui, tmp_path, monkeypatch, text
) -> None:
    previous, work = tmp_path / "previous", tmp_path / "work"
    previous.mkdir()
    work.mkdir()
    monkeypatch.chdir(work)
    gui.ctx.remember_export_folder(previous)
    dialog = ExportDialog(gui.ctx, gui.window)
    for key, box in dialog.checks.items():
        box.setChecked(key == "circuit_own")
    dialog.folder.setText(text)
    assert not dialog.go.isEnabled()
    assert dialog.destination.text() == gui.ctx.tr("export.folder_required")
    dialog.do_export()  # Toolbar/automatic rerun can also enter the handler directly.
    assert dialog.written == [] and list(work.iterdir()) == []
    assert gui.ctx.export_start_dir() == previous
    dialog.folder.setText(str(previous))
    assert dialog.go.isEnabled()


def test_unresolvable_home_does_not_reuse_previous_preview(gui, tmp_path, monkeypatch) -> None:
    from pathlib import Path

    dialog = ExportDialog(gui.ctx, gui.window)
    dialog.folder.setText(str(tmp_path))
    assert dialog.go.isEnabled()
    with monkeypatch.context() as m:

        def no_home(path):
            raise RuntimeError("home directory unavailable")

        m.setattr(Path, "expanduser", no_home)
        dialog.folder.setText("~/plots")
        assert not dialog.go.isEnabled()
        assert dialog.folder.toolTip() == ""
        assert dialog.destination.text() == gui.ctx.tr("export.folder_required")
        with pytest.raises(ValueError, match=gui.ctx.tr("export.folder_required")):
            dialog.options()
    dialog.folder.setText(str(tmp_path / "out"))
    assert dialog.go.isEnabled()


def test_editing_folder_during_export_keeps_current_batch_destination(
    gui, tmp_path, monkeypatch
) -> None:
    from qcs.gui.dialogs import export_dialog

    dialog = ExportDialog(gui.ctx, gui.window)
    original = tmp_path / "original"
    dialog.folder.setText(str(original))
    for key, box in dialog.checks.items():
        box.setChecked(key == "circuit_own")
    dialog.dpi.setValue(72)
    real_export = export_dialog.export_figures

    def change_folder_after_start(ctx, options, progress):
        dialog.folder.setText(str(tmp_path / "changed"))
        assert not dialog.go.isEnabled()
        dialog.folder.clear()
        return real_export(ctx, options, progress)

    monkeypatch.setattr(export_dialog, "export_figures", change_folder_after_start)
    dialog.go.click()
    assert dialog.written == [original / "circuit_own.png"]
    assert gui.ctx.export_start_dir() == original
    assert not (tmp_path / "changed").exists()
