"""階段 4 的圖也能用匯出預設組匯出，並跟隨匯出主題（紙本／跟隨介面）。"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QImage

from qcs.app.edits import AddOperation, AddQubit
from qcs.gui.export import ADVANCED_KEYS, FIGURE_KEYS, ExportOptions, export_figures
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

NOISY_KEYS = tuple(k for k in ADVANCED_KEYS if k.endswith("_noisy"))
IDEAL_KEYS = tuple(k for k in ADVANCED_KEYS if k not in NOISY_KEYS)


@pytest.fixture
def ran(gui, qtbot):
    gui.ctx.run_command("template.load.bell.phi_plus")
    apply_bell_noise_preset(gui.ctx)
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.results.result is not None, timeout=120000)
    qtbot.waitUntil(  # 理想態是另外算的：等它跟上目前的電路
        lambda: (
            gui.ctx.results.statevector is not None
            and gui.ctx.results.statevector_revision == gui.ctx.document.revision
        ),
        timeout=30000,
    )
    return gui


def test_the_new_figures_are_in_the_export_list_with_translated_labels(gui) -> None:
    for key in ADVANCED_KEYS:
        assert key in FIGURE_KEYS
        assert gui.ctx.tr(f"export.{key}") != f"export.{key}", key


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_every_new_figure_exports_in_every_format(ran, tmp_path, fmt) -> None:
    written = export_figures(
        ran.ctx, ExportOptions(ADVANCED_KEYS, fmt=fmt, folder=tmp_path, dpi=80)
    )
    assert [p.name for p in written] == [f"{k}.{fmt}" for k in ADVANCED_KEYS]
    for p in written:
        assert p.stat().st_size > 1000, p


@pytest.mark.parametrize("preset", ["a4", "slides"])
def test_the_presets_change_the_size_of_the_new_figures(ran, tmp_path, preset) -> None:
    other = "slides" if preset == "a4" else "a4"
    a = export_figures(
        ran.ctx, ExportOptions(("city_ideal",), preset=preset, dpi=80, folder=tmp_path / "a")
    )[0]
    b = export_figures(
        ran.ctx, ExportOptions(("city_ideal",), preset=other, dpi=80, folder=tmp_path / "b")
    )[0]
    assert (QImage(str(a)).width() > QImage(str(b)).width()) == (preset == "slides")


def test_the_new_figures_follow_the_export_theme(ran, tmp_path) -> None:
    ran.ctx.settings.set("appearance.theme", "dark")
    paper = export_figures(
        ran.ctx, ExportOptions(("hinton_ideal",), dpi=80, folder=tmp_path / "p", theme="paper")
    )[0]
    assert QImage(str(paper)).pixelColor(2, 2).lightness() > 200  # 紙本：白底


def test_the_figures_need_a_state_and_say_so_in_plain_words(gui, tmp_path) -> None:
    gui.ctx.results.statevector = None
    with pytest.raises(ValueError, match="先執行模擬"):
        export_figures(gui.ctx, ExportOptions(("qsphere",), folder=tmp_path))
    with pytest.raises(ValueError, match="雜訊"):
        export_figures(gui.ctx, ExportOptions(("city_noisy",), folder=tmp_path))


def test_the_noisy_figures_use_the_noisy_density_matrix(ran, tmp_path) -> None:
    assert ran.ctx.results.result.density_matrix is not None
    written = export_figures(ran.ctx, ExportOptions(NOISY_KEYS, dpi=80, folder=tmp_path))
    assert len(written) == len(NOISY_KEYS)


def test_a_circuit_too_big_for_a_figure_gets_the_limit_in_the_message(gui, tmp_path, qtbot) -> None:
    for _ in range(4):  # 6 位元：超過城市圖／么正矩陣的上限
        gui.ctx.document.execute(AddQubit())
    gui.ctx.document.execute(AddOperation("h", (0,)))
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=30000
    )
    for key in ("city_ideal", "unitary"):
        with pytest.raises(ValueError, match="最多畫"):
            export_figures(gui.ctx, ExportOptions((key,), folder=tmp_path))
    export_figures(gui.ctx, ExportOptions(("qsphere",), dpi=60, folder=tmp_path))  # 6 位元剛好可以


def test_the_dialog_lists_the_new_figures(gui) -> None:
    from qcs.gui.dialogs.export_dialog import ExportDialog

    dialog = ExportDialog(gui.ctx, gui.window)
    assert all(k in dialog.checks for k in ADVANCED_KEYS)
    assert [k for k, box in dialog.checks.items() if box.isChecked()] == [
        "circuit_own",
        "hist_z",
        "hist_x",
    ]
