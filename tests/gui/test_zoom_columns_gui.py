"""縮放與欄位命令。"""

from __future__ import annotations

from itertools import pairwise

import pytest

from qcs.app.edits import AddOperation
from qcs.core.model.layout import compute_columns
from qcs.gui.canvas.view import CircuitView

pytestmark = pytest.mark.gui


def view(gui) -> CircuitView:
    return gui.window.docking.docks["circuit.canvas"].widget().findChild(CircuitView)


def ops(gui):
    return gui.ctx.document.model.operations


def test_zoom_commands_and_limits(gui) -> None:
    v = view(gui)
    assert v.zoom == 1.0
    gui.ctx.run_command("view.zoom_in")
    assert v.zoom == pytest.approx(1.2)
    for _ in range(30):
        gui.ctx.run_command("view.zoom_in")
    assert v.zoom == v.ZOOM_MAX
    for _ in range(60):
        gui.ctx.run_command("view.zoom_out")
    assert v.zoom == v.ZOOM_MIN
    gui.ctx.run_command("view.zoom_reset")
    assert v.zoom == 1.0 and v.transform().m11() == 1.0


class _SixtyHertzClock:
    """假的計時器：每一格剛好 1/60 秒，結果和電腦忙不忙無關。"""

    def start(self) -> None:
        pass

    def nsecsElapsed(self) -> int:
        return 16_666_667


def _glide_frames(v) -> list[float]:
    """把放大縮小的動畫一格一格走完，回傳每一格的倍率。"""
    v._zoom_glide._clock = _SixtyHertzClock()
    zooms = []
    while v._zoom_glide.running:
        v._zoom_glide._tick()
        zooms.append(v.zoom)
        assert len(zooms) < 120, "停不下來"
    return zooms


def test_zoom_commands_glide_in_about_an_eighth_of_a_second(gui) -> None:
    """放大的時候電路是長大的，看得出原本在看的地方跑到哪裡；以前一下子就換成新的大小。"""
    v = view(gui)
    gui.ctx.settings.set("appearance.motion", "on")
    gui.ctx.run_command("view.zoom_in")
    assert v.zoom == 1.0  # 剛按下去：還沒動
    zooms = _glide_frames(v)
    assert all(a <= b for a, b in pairwise(zooms))  # 不過衝
    assert len({round(zoom, 3) for zoom in zooms[:8]}) == 8  # 中間每一格都不一樣
    assert zooms[7] > 1.19  # 8 格＝0.13 秒：已經走完九成五
    assert v.zoom == 1.2 and v.transform().m11() == 1.2


def test_every_quick_zoom_press_counts(gui) -> None:
    """連按三下就是三格：下一格從「要去的倍率」算，不是從動畫走到一半的倍率算。"""
    v = view(gui)
    gui.ctx.settings.set("appearance.motion", "on")
    v._zoom_glide._clock = _SixtyHertzClock()
    for _ in range(3):
        gui.ctx.run_command("view.zoom_in")
        v._zoom_glide._tick()
    assert _glide_frames(v)[-1] == pytest.approx(1.2**3)
    gui.ctx.run_command("view.zoom_out")
    assert _glide_frames(v)[-1] == pytest.approx(1.2**2)
    gui.ctx.run_command("view.zoom_reset")
    assert _glide_frames(v)[-1] == 1.0


def test_the_wheel_takes_over_a_running_zoom(gui) -> None:
    """滾輪和觸控板跟著手走，不能有動畫；動畫走到一半時轉滾輪，就從畫面上的大小接手。"""
    v = view(gui)
    gui.ctx.settings.set("appearance.motion", "on")
    gui.ctx.run_command("view.zoom_in")
    v._zoom_glide._clock = _SixtyHertzClock()
    for _ in range(3):
        v._zoom_glide._tick()
    seen = v.zoom
    assert 1.0 < seen < 1.2
    v.zoom_by(1.2)  # 滾輪一格
    assert v.zoom == pytest.approx(seen * 1.2) and not v._zoom_glide.running


def test_a_glide_ends_exactly_where_an_instant_zoom_does(gui, qapp) -> None:
    v = view(gui)
    gui.window.show()
    for _ in range(40):  # 夠寬：放大前後都能左右捲
        gui.ctx.document.execute(AddOperation("h", (0,)))
    qapp.processEvents()
    bar = v.horizontalScrollBar()

    def zoom_in_from_the_middle() -> tuple[float, int, int]:
        v.set_zoom(1.0)
        bar.setValue(bar.maximum() // 2)
        gui.ctx.run_command("view.zoom_in")
        if v._zoom_glide.running:
            _glide_frames(v)
        return v.transform().m11(), bar.value(), bar.maximum()

    instant = zoom_in_from_the_middle()
    assert instant[1] > 0
    gui.ctx.settings.set("appearance.motion", "on")
    assert zoom_in_from_the_middle() == instant


def test_drop_still_lands_in_the_right_column_when_zoomed(gui) -> None:
    v = view(gui)
    v.set_zoom(1.5)
    v.drop_gate("h", 2, 0)
    assert compute_columns(ops(gui)) == [2]


def test_column_commands(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    gui.ctx.selection.set({ops(gui)[1].id})  # cx 在第 1 欄
    assert gui.ctx.run_command("circuit.insert_column")
    assert compute_columns(ops(gui)) == [0, 2]
    assert gui.ctx.run_command("circuit.compact_columns")
    assert compute_columns(ops(gui)) == [0, 1]
    assert gui.ctx.run_command("circuit.delete_column")
    assert [o.gate for o in ops(gui)] == ["h"]
    gui.ctx.run_command("edit.undo")
    assert [o.gate for o in ops(gui)] == ["h", "cx"]


def test_register_commands_and_canvas_labels(gui, monkeypatch) -> None:
    from PySide6.QtWidgets import QGraphicsSimpleTextItem, QInputDialog

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("data", True))
    monkeypatch.setattr(QInputDialog, "getInt", lambda *a, **k: (2, True))
    assert gui.ctx.run_command("register.add_q")
    labels = [i.text() for i in view(gui).scene_.items() if isinstance(i, QGraphicsSimpleTextItem)]
    assert {"q[0]", "q[1]", "data[0]", "data[1]"} <= set(labels)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("量子 data（2 個位元）", True))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("work", True))
    assert gui.ctx.run_command("register.rename")
    assert gui.ctx.document.model.effective_qregs()[-1][0] == "work"
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: ("量子 work（2 個位元）", True))
    assert gui.ctx.run_command("register.delete")
    assert gui.ctx.document.model.num_qubits == 2
