"""匯出：電路與結果要對得上（過期不匯出、可以重新執行後匯出），同名檔案預設不覆寫。

實測發現：先跑 3 位元電路再復原成 2 位元，直接匯出會把「2 位元電路」配「3 位元直方圖」寫出；
再匯出一次還會把上一批的 hist_z.png 直接蓋掉。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from shiboken6 import isValid

from qcs.app.edits import AddOperation, AddQubit
from qcs.gui.dialogs.export_dialog import ExportDialog
from qcs.gui.export import (
    ExportOptions,
    StaleResultError,
    export_figures,
    needs_run_result,
    unique_batch_paths,
)
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

REPORT = ("circuit_own", "hist_z", "hist_x")


@pytest.fixture
def ran(gui, qtbot):
    gui.ctx.run_command("template.load.bell.phi_plus")
    apply_bell_noise_preset(gui.ctx)
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.result_state() == "valid", timeout=120000)
    return gui


def make_stale(gui) -> None:
    gui.ctx.document.execute(AddQubit())  # 電路改了：結果過期
    gui.ctx.document.execute(AddOperation("h", (2,)))
    assert gui.ctx.result_state() == "stale"


# ── 過期 ─────────────────────────────────────────────────
def test_which_figures_depend_on_the_run_result() -> None:
    assert needs_run_result(("hist_z",)) and needs_run_result(("hist_x",))
    assert needs_run_result(("city_noisy",)) and needs_run_result(("hinton_noisy",))
    assert not needs_run_result(("circuit_own", "circuit_qiskit", "statevector"))
    assert not needs_run_result(
        ("qsphere", "ket", "city_ideal", "unitary")
    )  # 理想態：隨電路自動更新


def test_a_stale_result_is_not_exported_with_the_current_circuit(ran, tmp_path) -> None:
    make_stale(ran)
    with pytest.raises(StaleResultError) as info:
        export_figures(ran.ctx, ExportOptions(REPORT, dpi=60, folder=tmp_path))
    assert "過期" in str(info.value)
    assert not list(tmp_path.glob("*.png"))  # 一張都沒寫（不能寫出一半新一半舊）


def test_running_does_not_hide_stale_samples_from_the_export_guard(ran, tmp_path):
    make_stale(ran)
    ctx = ran.ctx
    ctx.results.set_running(True)  # 正在重算，畫面還留有上一次的計數
    try:
        assert ctx.result_state() == "running"
        with pytest.raises(StaleResultError):
            export_figures(ctx, ExportOptions(REPORT, dpi=60, folder=tmp_path))
        assert not list(tmp_path.glob("*.png"))
    finally:
        ctx.results.set_running(False)


def test_unknown_figure_does_not_overwrite_the_first_file(gui, tmp_path):
    original = tmp_path / "circuit_own.png"
    original.write_bytes(b"previous")
    options = ExportOptions(("circuit_own", "unknown"), folder=tmp_path, overwrite=True)
    with pytest.raises(ValueError):
        export_figures(gui.ctx, options)
    assert original.read_bytes() == b"previous"


def test_pending_ideal_state_does_not_mix_revisions_or_write_partial_batch(gui, tmp_path, qtbot):
    ctx = gui.ctx
    ctx.run_command("template.load.bell.phi_plus")
    qtbot.waitUntil(
        lambda: ctx.results.statevector_revision == ctx.document.revision, timeout=30000
    )
    assert ctx.results.statevector is not None
    ctx.document.execute(AddOperation("x", (0,)))
    assert ctx.results.statevector_revision != ctx.document.revision
    for key in ("statevector", "qsphere", "ket", "city_ideal", "hinton_ideal", "paulivec_ideal"):
        with pytest.raises(ValueError, match="更新"):
            export_figures(ctx, ExportOptions(("circuit_own", key), dpi=60, folder=tmp_path))
        assert not list(tmp_path.glob("*.png"))
    qtbot.waitUntil(
        lambda: ctx.results.statevector_revision == ctx.document.revision, timeout=30000
    )
    assert len(export_figures(ctx, ExportOptions(("statevector",), dpi=60, folder=tmp_path))) == 1


def test_figures_that_do_not_use_the_result_still_export_when_it_is_stale(
    ran, tmp_path, qtbot
) -> None:
    make_stale(ran)
    ran.ctx.document.execute(AddOperation("x", (0,)))
    # 理想態的精確狀態向量隨電路自動更新（在背景算），不受「結果過期」影響；等它跟上目前的電路
    qtbot.waitUntil(
        lambda: ran.ctx.results.statevector_revision == ran.ctx.document.revision, timeout=30000
    )
    written = export_figures(
        ran.ctx, ExportOptions(("circuit_own", "qsphere"), dpi=60, folder=tmp_path)
    )
    assert [p.name for p in written] == ["circuit_own.png", "qsphere.png"]


def test_dialog_offers_rerun_when_stale_and_exports_after_the_new_run(ran, tmp_path, qtbot) -> None:
    make_stale(ran)
    dialog = ExportDialog(ran.ctx, ran.window)
    qtbot.addWidget(dialog)
    dialog.folder.setText(str(tmp_path))
    dialog.dpi.setValue(72)
    dialog.show()
    assert not dialog.rerun.isVisible()
    dialog.do_export()
    assert dialog.rerun.isVisible() and "過期" in dialog.message.text()
    assert not list(tmp_path.glob("*.png"))  # 還沒匯出
    dialog.rerun.click()  # 重新執行後匯出
    qtbot.waitUntil(lambda: bool(dialog.written), timeout=120000)
    assert ran.ctx.result_state() == "valid"  # 現在電路與結果對得上
    names = sorted(p.name for p in tmp_path.glob("*.png"))
    assert names == ["circuit_own.png", "hist_x.png", "hist_z.png"]
    assert dialog._stop_waiting is None  # 不再接收「執行結束」


def test_dialog_can_export_again_after_an_unexpected_error(gui, tmp_path, qtbot, monkeypatch):
    """沒料到的錯誤要照樣往外傳（才會記錄與提示），但按鈕不能一直停用、進度環不能一直轉。"""
    from qcs.gui.dialogs import export_dialog

    dialog = ExportDialog(gui.ctx, gui.window)
    qtbot.addWidget(dialog)
    dialog.folder.setText(str(tmp_path))
    for key, box in dialog.checks.items():
        box.setChecked(key == "circuit_own")
    dialog.show()

    def broken(*_args, **_kwargs):
        raise ModuleNotFoundError("backend")

    with monkeypatch.context() as patch:
        patch.setattr(export_dialog, "export_figures", broken)
        with pytest.raises(ModuleNotFoundError):
            dialog.do_export()
    assert dialog.go.isEnabled() and not dialog.ring.isVisible()
    dialog.do_export()
    assert [p.name for p in dialog.written] == ["circuit_own.png"]


def test_closing_the_dialog_stops_waiting_for_the_run(ran, tmp_path, qtbot) -> None:
    make_stale(ran)
    dialog = ExportDialog(ran.ctx, ran.window)
    qtbot.addWidget(dialog)
    dialog.folder.setText(str(tmp_path))
    dialog.do_export()
    dialog.rerun_and_export()
    assert dialog._stop_waiting is not None
    dialog.reject()
    assert dialog._stop_waiting is None
    qtbot.waitUntil(lambda: ran.ctx.result_state() == "valid", timeout=120000)
    assert not list(tmp_path.glob("*.png"))  # 關掉對話框後，跑完也不會自己匯出


# ── 覆寫 ─────────────────────────────────────────────────
def test_existing_files_are_not_overwritten_and_the_whole_batch_shares_one_suffix(
    ran, tmp_path
) -> None:
    first = export_figures(ran.ctx, ExportOptions(REPORT, dpi=60, folder=tmp_path))
    stamp = {p.name: p.stat().st_mtime_ns for p in first}
    second = export_figures(ran.ctx, ExportOptions(REPORT, dpi=60, folder=tmp_path))
    assert [p.name for p in second] == ["circuit_own-2.png", "hist_z-2.png", "hist_x-2.png"]
    assert {p.name: p.stat().st_mtime_ns for p in first} == stamp  # 第一批原封不動
    third = export_figures(ran.ctx, ExportOptions(REPORT, dpi=60, folder=tmp_path))
    assert next(p.name for p in third) == "circuit_own-3.png"


def test_one_existing_file_moves_the_whole_batch_to_the_next_number(tmp_path) -> None:
    (tmp_path / "hist_z.png").write_bytes(b"x")  # 只有一張同名
    paths = unique_batch_paths(tmp_path, ["circuit_own", "hist_z", "hist_x"], "png")
    assert [p.name for p in paths] == ["circuit_own-2.png", "hist_z-2.png", "hist_x-2.png"]


def test_overwrite_option_replaces_the_same_names(ran, tmp_path) -> None:
    first = export_figures(ran.ctx, ExportOptions(REPORT, dpi=60, folder=tmp_path))
    again = export_figures(ran.ctx, ExportOptions(REPORT, dpi=60, folder=tmp_path, overwrite=True))
    assert [p.name for p in again] == [p.name for p in first]
    assert len(list(tmp_path.glob("*.png"))) == 3


def test_dialog_overwrite_checkbox_is_off_by_default_and_reports_the_new_names(
    ran, tmp_path, qtbot
) -> None:
    notes: list[tuple] = []
    ran.ctx.services["notify_status"] = lambda key, **p: notes.append((key, p))
    for _ in range(2):
        dialog = ExportDialog(ran.ctx, ran.window)
        qtbot.addWidget(dialog)
        assert not dialog.overwrite.isChecked()
        dialog.folder.setText(str(tmp_path))
        dialog.dpi.setValue(72)
        dialog.do_export()
    assert [k for k, _p in notes] == ["status.figures_saved", "status.figures_saved_renamed"]
    assert len(list(tmp_path.glob("*.png"))) == 6


# ── 匯出途中的操作 ───────────────────────────────────────
def open_dialog(gui, folder, keys=("circuit_own", "circuit_qiskit")):
    dialog = ExportDialog(gui.ctx, gui.window)  # 關掉會自己釋放，不交給 qtbot 收
    dialog.folder.setText(str(folder))
    dialog.dpi.setValue(72)
    for key, box in dialog.checks.items():
        box.setChecked(key in keys)
    dialog.show()
    return dialog


@pytest.mark.parametrize("motion", ["on", "off"])
@pytest.mark.parametrize("how", ["escape", "close"])
def test_closing_during_an_export_is_ignored_until_it_finishes(
    gui, qtbot, tmp_path, monkeypatch, motion, how
) -> None:
    gui.ctx.settings.set("appearance.motion", motion)
    dialog = open_dialog(gui, tmp_path)
    notes: list = []
    gui.ctx.services["notify_status"] = lambda key, **p: notes.append(p["count"])
    progress = dialog._progress

    def interfere(done: int, total: int) -> None:
        progress(done, total)
        if how == "escape":
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
        else:
            dialog.close()
        assert dialog.isVisible()

    monkeypatch.setattr(dialog, "_progress", interfere)
    dialog.do_export()
    assert notes == [2] and len(dialog.written) == 2
    qtbot.waitUntil(lambda: not isValid(dialog) or not dialog.isVisible())


def test_the_batch_cannot_be_changed_while_it_is_written(gui, qtbot, tmp_path, monkeypatch) -> None:
    dialog = open_dialog(gui, tmp_path)
    progress = dialog._progress
    last = dialog.checks["circuit_qiskit"]
    seen: list = []

    def interfere(done: int, total: int) -> None:
        progress(done, total)
        last.click()
        seen.append((last.isChecked(), dialog.folder.isEnabled(), dialog.go.isEnabled()))
        if done == 1:
            raise ValueError("boom")  # 失敗後控制項要恢復原狀

    monkeypatch.setattr(dialog, "_progress", interfere)
    deletable = dialog.delete_preset_btn.isEnabled()
    dialog.do_export()
    assert seen == [(True, False, False)] * 2
    assert last.isEnabled() and dialog.folder.isEnabled() and dialog.go.isEnabled()
    assert dialog.delete_preset_btn.isEnabled() is deletable  # 原本停用的不會被打開
    dialog.reject()
    qtbot.waitUntil(lambda: not isValid(dialog) or not dialog.isVisible())
