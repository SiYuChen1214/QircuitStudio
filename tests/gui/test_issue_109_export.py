"""圖片匯出的整批檢查、截斷註記、錯誤訊息與單欄排版（issue #109）。"""

from __future__ import annotations

import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from mpl_toolkits.mplot3d import proj3d

from qcs.app.edits import AddOperation, AddQubit
from qcs.core.viz import apply_export_style
from qcs.gui.export import (
    BUILTIN_PRESETS,
    ExportOptions,
    advanced_figure,
    bloch_for_export,
    export_figures,
    export_tokens,
)
from qcs.gui.panels.results import statevector_for

pytestmark = pytest.mark.gui

PRESET = BUILTIN_PRESETS["journal_single"]
SIZE = (PRESET.width_in, PRESET.height_in)


def wait_state(gui, qtbot) -> None:
    results = gui.ctx.results
    qtbot.waitUntil(
        lambda: results.statevector_revision == gui.ctx.document.revision, timeout=60000
    )


def widen(gui, qtbot, qubits: int) -> None:
    for _ in range(qubits - gui.ctx.document.model.num_qubits):
        gui.ctx.document.execute(AddQubit())
    wait_state(gui, qtbot)


@pytest.mark.parametrize("key", ["qsphere", "city_ideal", "hinton_ideal", "unitary"])
def test_a_figure_over_its_qubit_limit_stops_the_batch_before_writing(
    gui, qtbot, tmp_path, key
) -> None:
    widen(gui, qtbot, 8)
    with pytest.raises(ValueError, match="8"):
        export_figures(gui.ctx, ExportOptions(("circuit_own", key), dpi=60, folder=tmp_path))
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize(
    ("key", "expected"),
    [("statevector", "中途測量"), ("qsphere", "中途測量"), ("unitary", "沒有么正矩陣")],
)
def test_a_dynamic_circuit_is_explained_and_nothing_is_written(
    gui, qtbot, tmp_path, key, expected
) -> None:
    gui.ctx.document.execute(AddOperation("reset", (0,)))
    wait_state(gui, qtbot)
    with pytest.raises(ValueError, match=expected) as caught:
        export_figures(gui.ctx, ExportOptions(("circuit_own", key), dpi=60, folder=tmp_path))
    assert "保真度" not in str(caught.value) and "先執行" not in str(caught.value)
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize(("qubits", "noted"), [(6, False), (8, True)])
def test_the_bloch_figure_says_when_qubits_are_left_out(gui, qtbot, qubits, noted) -> None:
    widen(gui, qtbot, qubits)
    fig = bloch_for_export(gui.ctx, export_tokens(gui.ctx, "paper", preset=PRESET), SIZE, PRESET)
    title = fig._suptitle.get_text() if fig._suptitle is not None else ""
    assert ("前 6 個量子位元（共 8 個）" in title) is noted


def test_single_column_axis_titles_keep_the_preset_size(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    wait_state(gui, qtbot)
    tokens = export_tokens(gui.ctx, "paper", preset=PRESET)
    fig = statevector_for(gui.ctx, gui.ctx.results.statevector, tokens, size=SIZE)
    apply_export_style(fig, font_size=PRESET.font_size)
    FigureCanvasAgg(fig).draw()
    ax = fig.axes[0]
    assert ax.yaxis.label.get_fontsize() == ax.xaxis.label.get_fontsize() <= PRESET.font_size


def test_single_column_qsphere_dots_do_not_cover_the_state_names(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    wait_state(gui, qtbot)
    tokens = export_tokens(gui.ctx, "paper", preset=PRESET)
    fig = advanced_figure(gui.ctx, "qsphere", tokens, SIZE)
    apply_export_style(fig, font_size=PRESET.font_size)
    canvas = FigureCanvasAgg(fig)
    canvas.draw()
    ax = fig.axes[0]
    dots = max(ax.collections, key=lambda c: max(c.get_sizes()))  # 有機率的點
    radius = max(dots.get_sizes()) ** 0.5 / 2 * fig.dpi / 72
    labels = {t.get_text(): t for t in ax.texts}

    def on_screen(point):
        x, y, _ = proj3d.proj_transform(*point, ax.get_proj())
        return ax.transData.transform((x, y))

    for text, z in ((r"$|00\rangle$", 1.0), (r"$|11\rangle$", -1.0)):
        label = labels[text]
        half_height = label.get_fontsize() / 2 * fig.dpi / 72
        gap = abs(on_screen(label.get_position_3d())[1] - on_screen((0, 0, z))[1])
        assert gap - half_height >= radius, text
