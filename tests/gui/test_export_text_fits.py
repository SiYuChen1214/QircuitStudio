"""每個內建預設組匯出的圖：文字要完整留在圖內、刻度不互相重疊，直方圖要標明位元順序。

直接讀匯出當下那張圖的文字位置，所以量到的就是檔案裡的樣子。"""

from __future__ import annotations

import itertools

import numpy as np
import pytest
from PySide6.QtGui import QImage

from qcs.app.edits import AddOperation, AddQubit
from qcs.core.viz import ket_figure, paulivec_figure, statevector_figure
from qcs.gui import export
from qcs.gui.export import BUILTIN_PRESETS, FIGURE_KEYS, ExportOptions, export_figures
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

FITTED = tuple(k for k in FIGURE_KEYS if not k.startswith("circuit"))


@pytest.fixture
def ran(gui, qtbot):
    """三個位元、兩種長短的長條：矮長條的文字旁邊有高長條。"""
    ctx = gui.ctx
    ctx.catalog.load("zh_TW")
    ctx.run_command("template.load.bell.phi_plus")
    apply_bell_noise_preset(ctx)
    ctx.document.execute(AddQubit())
    ctx.document.execute(AddOperation("ry", (2,), params=("0.7",)))
    assert ctx.document.model.num_qubits == 3
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.result_state() == "valid", timeout=120000)
    qtbot.waitUntil(
        lambda: ctx.results.statevector_revision == ctx.document.revision, timeout=30000
    )
    return gui


@pytest.fixture
def saved(monkeypatch) -> dict:
    """匯出時存檔的每一張 Figure（檔名 → Figure）。"""
    figures = {}
    original = export._save_with_tokens

    def keep(fig, path, dpi, tokens):
        original(fig, path, dpi, tokens)
        figures[path.stem] = fig

    monkeypatch.setattr(export, "_save_with_tokens", keep)
    return figures


def tick_labels(axis) -> list:
    """真的會畫出來的刻度文字；範圍外的刻度物件存在，但不會畫。"""
    low, high = sorted(axis.get_view_interval())
    ticks = [t for t in axis.get_major_ticks() if low <= t.get_loc() <= high]
    return [t.label1 for t in ticks if t.label1.get_visible() and t.label1.get_text()]


def visible_texts(fig) -> list:
    from matplotlib.text import Text

    def shown(artist) -> bool:
        return artist.get_visible() and bool(artist.get_text().strip())

    found = [t for t in fig.texts if shown(t)]
    for ax in fig.axes:
        if not ax.axison:  # 沒有座標軸（算式）：只有文字
            found += [t for t in ax.texts if shown(t) and ax.name != "3d"]
            continue
        ticks = [tick_labels(axis) for axis in ax._axis_map.values()]
        names = [axis.label for axis in ax._axis_map.values()]
        legend = ax.get_legend().get_texts() if ax.get_legend() else []
        # 3D 圖裡的文字只有繪製當下才換算成平面位置，事後量不到
        titles = [t for t in ax.get_children() if isinstance(t, Text) and ax.name != "3d"]
        found += [t for t in [*itertools.chain(*ticks), *names, *legend, *titles] if shown(t)]
    return found


def outside(fig) -> list[str]:
    renderer = fig._get_renderer()
    page = fig.bbox.padded(1)
    boxes = ((t.get_text(), t.get_window_extent(renderer)) for t in visible_texts(fig))
    return [
        text for text, box in boxes if not (page.contains(*box.min) and page.contains(*box.max))
    ]


def crowded_ticks(fig) -> list[tuple[str, str]]:
    renderer = fig._get_renderer()
    pairs = []
    for ax in fig.axes:
        for axis in ax._axis_map.values():
            for a, b in itertools.pairwise(tick_labels(axis)):
                if a.get_window_extent(renderer).overlaps(b.get_window_extent(renderer)):
                    pairs.append((a.get_text(), b.get_text()))
    return pairs


def assert_order_note_is_clear(fig) -> None:
    """有「最左邊是 q0」，而且不壓到算式、刻度或任何畫出來的東西。"""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    note = fig._qcs_order_note
    assert note.get_text() == "基底態（最左邊是 q0）" and note in visible_texts(fig)
    canvas = FigureCanvasAgg(fig)
    note.set_visible(False)  # 拿掉說明後，那個位置應該是空白（3D 文字只能這樣檢查）
    canvas.draw()
    note.set_visible(True)
    box = note.get_window_extent(canvas.get_renderer())
    pixels = np.asarray(canvas.buffer_rgba())[..., :3].astype(int)
    height = pixels.shape[0]
    area = pixels[int(height - box.y1) : int(height - box.y0) + 1, int(box.x0) : int(box.x1) + 1]
    assert area.size and np.abs(area - pixels[0, 0]).max() <= 2


@pytest.mark.parametrize("font", ["sans", "serif"])
@pytest.mark.parametrize("preset", sorted(BUILTIN_PRESETS))
def test_text_is_complete_and_ticks_do_not_overlap(ran, saved, tmp_path, preset, font) -> None:
    export_figures(
        ran.ctx,
        ExportOptions(FITTED, preset=preset, font_family=font, dpi=100, folder=tmp_path),
    )
    assert set(saved) == set(FITTED)
    assert {name: bad for name, fig in saved.items() if (bad := outside(fig))} == {}
    assert {name: bad for name, fig in saved.items() if (bad := crowded_ticks(fig))} == {}
    # 四項全部寫出來
    formula = "".join(t.get_text() for t in saved["ket"].axes[0].texts)
    assert all(state in formula for state in ("|000", "|001", "|110", "|111"))
    # 相位文字不蓋住旁邊的長條
    ax = saved["statevector"].axes[0]
    renderer = saved["statevector"]._get_renderer()
    bars = [bar.get_window_extent(renderer) for bar in ax.patches if bar.get_height() > 0]
    for text in (t for t in ax.texts if t.get_visible()):
        assert not any(text.get_window_extent(renderer).overlaps(bar) for bar in bars)
    for name in ("ket", "qsphere", "city_ideal", "city_noisy"):
        assert_order_note_is_clear(saved[name])
    for name in ("hist_z", "hist_x"):
        assert saved[name].axes[0].get_xlabel() == "測量結果（最左邊是 q0）"


@pytest.mark.parametrize("preset", sorted(BUILTIN_PRESETS))
def test_qiskit_circuit_stays_inside_the_preset_size(ran, tmp_path, preset) -> None:
    path = export_figures(
        ran.ctx, ExportOptions(("circuit_qiskit",), preset=preset, dpi=100, folder=tmp_path)
    )[0]
    size, image = BUILTIN_PRESETS[preset], QImage(str(path))
    width, height = image.width() / 100, image.height() / 100
    assert width <= size.width_in + 0.011 and height <= size.height_in + 0.011
    # 等比例縮放：至少有一邊剛好貼齊
    assert width == pytest.approx(size.width_in, abs=0.02) or height == pytest.approx(
        size.height_in, abs=0.02
    )


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
@pytest.mark.parametrize("qubits", [1, 10])
def test_own_circuit_stays_inside_the_preset_size(gui, tmp_path, qubits, fmt) -> None:
    """十個位元、只有一欄閘的電路很高；一個位元的電路很扁，寬度仍然貼齊。"""
    from qcs.core.model import CircuitModel
    from tests.gui.test_export_presets_and_bloch import _pdf_width_in, _svg_width_in

    gui.ctx.document.load(CircuitModel(qubits).snapshot())
    gui.ctx.document.execute(AddOperation("h", (0,)))
    for key, size in BUILTIN_PRESETS.items():
        path = export_figures(
            gui.ctx,
            ExportOptions(("circuit_own",), fmt=fmt, preset=key, dpi=100, folder=tmp_path / key),
        )[0]
        scene_ratio = own_circuit_ratio(gui)
        expected = min(size.width_in, size.height_in / scene_ratio)
        if fmt == "png":
            image = QImage(str(path))
            assert image.height() / 100 <= size.height_in + 0.011
            assert image.width() / 100 == pytest.approx(expected, abs=0.011)
        else:
            read = _svg_width_in if fmt == "svg" else _pdf_width_in
            assert read(path) == pytest.approx(expected, rel=0.03)


def own_circuit_ratio(gui) -> float:
    from qcs.gui.canvas.scene import CircuitScene

    scene = CircuitScene()
    scene.populate(gui.ctx.document.model, paper(gui), set())
    return scene.sceneRect().height() / scene.sceneRect().width()


def draw(fig) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    FigureCanvasAgg(fig).draw()


def paper(gui) -> dict:
    return export.export_tokens(gui.ctx, "paper")


def test_a_long_formula_says_how_many_terms_are_shown(gui) -> None:
    """32 個複數項放不進單欄：寧可少寫幾項並註明，也不能露出半項。"""
    rng = np.random.default_rng(7)
    vector = rng.normal(size=32) + 1j * rng.normal(size=32)
    fig = ket_figure(vector / np.linalg.norm(vector), paper(gui), size=(3.375, 1.32))
    draw(fig)
    assert outside(fig) == []
    texts = fig.axes[0].texts
    assert texts[-1].get_text().endswith(r"\cdots$")
    shown = sum(t.get_text().count("rangle") for t in texts) - 1  # 扣掉開頭的 |ψ⟩
    assert 0 < shown < 32 and str(shown) in fig._qcs_ket_note.get_text()
    before = [(t.get_text(), t.get_fontsize(), t.get_position()) for t in texts]
    draw(fig)  # 重畫一次不能再縮小
    assert [(t.get_text(), t.get_fontsize(), t.get_position()) for t in texts] == before
    fig.set_size_inches(14, 9)
    draw(fig)
    assert not fig._qcs_ket_note.get_visible()  # 放大之後全部回來


def test_pauli_labels_prefer_the_largest_bars_and_return_when_there_is_room(gui) -> None:
    state = np.zeros(8, dtype=complex)
    state[[0, 7]] = 2**-0.5  # GHZ：III、XXX 等 8 個字串的期望值是 ±1，其餘是 0
    fig = paulivec_figure(state, paper(gui), size=(3.375, 2.4))
    draw(fig)
    ax = fig.axes[0]
    labels = [t.get_text() for t in ax.get_xticklabels()]
    heights = {
        label: ax.patches[int(x)].get_height()
        for x, label in zip(ax.get_xticks(), labels, strict=True)
    }
    assert len(ax.patches) == 64 and len(labels) < 64
    assert sum(abs(h) > 0.99 for h in heights.values()) >= 6
    fig.set_size_inches(14, 4)
    draw(fig)
    assert len(ax.get_xticklabels()) == 64


def test_phase_labels_stay_when_they_do_not_touch_a_bar(gui) -> None:
    vector = np.array([0.8, 0, 0, 0.6], dtype=complex)
    fig = statevector_figure(vector, paper(gui), size=(6, 4), angle_text=lambda _p: "0.0000π")
    draw(fig)
    assert [t.get_visible() for t in fig.axes[0].texts] == [True, True]


@pytest.mark.parametrize("language", ["zh_TW", "en"])
@pytest.mark.parametrize("font", ["sans", "serif", "mono"])
def test_the_two_notes_under_a_long_formula_do_not_touch(gui, language, font) -> None:
    """單欄最窄：左邊是位元順序，右邊是「只顯示前幾項」，英文最長。"""
    from qcs.core import messages
    from qcs.core.viz.figures import apply_export_style
    from qcs.core.viz.quantum_plots import KET_LEFT, add_order_note

    before = messages.language()
    messages.set_language(language)
    try:
        rng = np.random.default_rng(7)
        vector = rng.normal(size=32) + 1j * rng.normal(size=32)
        tokens = paper(gui)
        fig = ket_figure(vector / np.linalg.norm(vector), tokens, size=(3.375, 1.32))
        add_order_note(fig, tokens, x=KET_LEFT)
        apply_export_style(fig, font_family=font, font_size=8, line_width=0.8)
        draw(fig)
    finally:
        messages.set_language(before)
    order, count = fig._qcs_order_note, fig._qcs_ket_note
    assert ("leftmost" in order.get_text()) == (language == "en")
    assert count.get_visible() and outside(fig) == []
    renderer = fig._get_renderer()
    boxes = [t.get_window_extent(renderer) for t in (order, count, *fig.axes[0].texts)]
    assert not any(a.overlaps(b) for a, b in itertools.combinations(boxes, 2))
