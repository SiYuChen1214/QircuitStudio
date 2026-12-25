"""閘屬性面板的角度單位（弧度／度）：輸入、顯示、存進電路的永遠是弧度。"""

from __future__ import annotations

import math

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel

from qcs.app.edits import AddOperation
from qcs.app.settings_search import search

pytestmark = pytest.mark.gui


def inspector(gui):
    return gui.window.docking.docks["gate.inspector"].widget()


def select_new(gui, gate, qubits, params=None):
    edit = AddOperation(gate, qubits, params=params)
    gui.ctx.document.execute(edit)
    gui.ctx.selection.set({edit.created_id})
    return edit.created_id


def params_of(gui, op_id):
    model = gui.ctx.document.model
    return model.operations[model.index_of(op_id)].params


def test_the_default_unit_is_radians_and_nothing_changes(gui) -> None:
    op = select_new(gui, "rx", (0,), ("pi/2",))
    panel = inspector(gui)
    assert gui.ctx.settings.get("edit.angle_unit") == "rad"
    assert panel.edits[0].text() == "pi/2"
    assert panel.unit_box.currentData() == "rad" and not panel.unit_row.isHidden()
    assert params_of(gui, op) == ("pi/2",)


def test_choosing_degrees_shows_the_angle_in_degrees_and_stores_nothing_new(gui) -> None:
    op = select_new(gui, "rx", (0,), ("pi/2",))
    panel = inspector(gui)
    revision = gui.ctx.document.revision
    panel.unit_box.setCurrentIndex(panel.unit_box.findData("deg"))
    assert gui.ctx.settings.get("edit.angle_unit") == "deg"  # 選擇存進設定
    assert panel.edits[0].text() == "90"
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # 上一輪重建留下的舊標籤
    suffixes = [w.text() for w in panel.findChildren(QLabel) if w.text() in ("°", "rad")]
    assert suffixes == ["°"]
    assert "度數" in panel.param_hint.text()
    assert gui.ctx.document.revision == revision and params_of(gui, op) == (
        "pi/2",
    )  # 單位只是顯示方式


def test_typing_degrees_stores_radians_and_undo_brings_the_old_value_back(gui) -> None:
    op = select_new(gui, "rx", (0,), ("pi/2",))
    panel = inspector(gui)
    gui.ctx.settings.set("edit.angle_unit", "deg")
    panel.edits[0].setText("45")
    panel._apply()
    assert params_of(gui, op) == ("pi/4",)
    assert panel.edits[0].text() == "45"  # 重畫之後顯示同一個度數
    gui.ctx.run_command("edit.undo")
    assert params_of(gui, op) == ("pi/2",)


def test_a_box_you_did_not_touch_is_not_rewritten_by_the_unit_conversion(gui) -> None:
    """電路裡存的是別的寫法（例如 1.5707963267948966）：顯示成 90，但只是看看、離開輸入框，不能把它悄悄換成 pi/2。"""
    op = select_new(gui, "rx", (0,), ("1.5707963267948966",))
    panel = inspector(gui)
    gui.ctx.settings.set("edit.angle_unit", "deg")
    assert panel.edits[0].text() == "90"
    revision = gui.ctx.document.revision
    panel._apply()
    assert gui.ctx.document.revision == revision and params_of(gui, op) == ("1.5707963267948966",)


def test_only_the_edited_box_of_a_multi_parameter_gate_changes(gui) -> None:
    op = select_new(gui, "u", (0,), ("pi/2", "pi/4", "1.25"))
    panel = inspector(gui)
    gui.ctx.settings.set("edit.angle_unit", "deg")
    assert [e.text() for e in panel.edits] == ["90", "45", "71.61972439"]
    panel.edits[1].setText("60")
    panel._apply()
    assert params_of(gui, op) == ("pi/2", "pi/3", "1.25")  # 沒動的兩個保留原本的寫法


def test_a_bad_degree_expression_is_explained_and_nothing_is_written(gui) -> None:
    op = select_new(gui, "rx", (0,), ("pi/2",))
    panel = inspector(gui)
    gui.ctx.settings.set("edit.angle_unit", "deg")
    panel.edits[0].setText("9o")
    panel._apply()
    assert not panel.error.isHidden() and panel.error.text()
    assert params_of(gui, op) == ("pi/2",)


def test_named_parameters_work_in_degree_mode(gui) -> None:
    from qcs.app.edits import SetVariable

    gui.ctx.document.execute(SetVariable("theta", 1.0))
    op = select_new(gui, "rx", (0,), ("pi/2",))
    panel = inspector(gui)
    gui.ctx.settings.set("edit.angle_unit", "deg")
    panel.edits[0].setText("theta")
    panel._apply()
    assert params_of(gui, op) == ("(theta)*pi/180",)  # theta 的單位也是度：1 度
    assert panel.edits[0].text() == "theta"  # 顯示成使用者寫的樣子


def test_the_tau_symbol_on_the_canvas_can_be_typed_in_the_angle_box(gui) -> None:
    """閘上把 tau 畫成 τ。照著打回去，不能說沒有定義「τ」。"""
    op = select_new(gui, "rx", (0,), ("pi/2",))
    panel = inspector(gui)
    panel.edits[0].setText("τ/2")
    panel._validate()
    assert panel.error.isHidden()
    panel._apply()
    assert params_of(gui, op) == ("τ/2",)
    model = gui.ctx.document.model
    assert model.param_values(model.operations[0]) == [pytest.approx(math.pi)]
    gui.ctx.settings.set("edit.angle_unit", "deg")
    assert panel.edits[0].text() == "180"


def test_a_parameter_called_the_tau_symbol_is_used_in_degree_mode(gui) -> None:
    """以前的專案可能有參數就叫 τ：用度輸入時也要當成那個參數，不能變成 2π 度。"""
    from qcs.app.edits import SetVariable

    gui.ctx.document.execute(SetVariable("τ", 30.0))
    op = select_new(gui, "rx", (0,), ("τ/2",))
    panel = inspector(gui)
    gui.ctx.settings.set("edit.angle_unit", "deg")
    assert panel.edits[0].text() == "(τ/2)*180/pi"  # 不是 180
    panel.edits[0].setText("τ")
    assert panel._validate()
    panel._apply()
    assert params_of(gui, op) == ("(τ)*pi/180",)
    assert panel.edits[0].text() == "τ"
    model = gui.ctx.document.model
    assert model.param_values(model.operations[0]) == [pytest.approx(math.pi / 6)]
    gui.ctx.document.execute(SetVariable("τ", 0.0))
    panel.edits[0].setText("1/τ")
    assert not panel._validate()  # 除以 0


def test_switching_back_to_radians_shows_the_stored_text(gui) -> None:
    select_new(gui, "rx", (0,), ("pi/3",))
    panel = inspector(gui)
    gui.ctx.settings.set("edit.angle_unit", "deg")
    assert panel.edits[0].text() == "60"
    panel.unit_box.setCurrentIndex(panel.unit_box.findData("rad"))
    assert panel.edits[0].text() == "pi/3"


def test_changing_the_setting_elsewhere_updates_the_box_and_the_unit_row_hides_without_parameters(
    gui,
) -> None:
    panel = inspector(gui)
    select_new(gui, "h", (0,))
    assert panel.unit_row.isHidden()  # H 沒有角度
    select_new(gui, "ry", (0,), ("pi",))
    assert not panel.unit_row.isHidden()
    gui.ctx.settings.set("edit.angle_unit", "deg")  # 例如從設定視窗改
    assert panel.unit_box.currentData() == "deg" and panel.edits[0].text() == "180"
    gui.ctx.selection.clear()
    assert panel.unit_row.isHidden()


def test_the_setting_can_be_found_in_the_settings_window_by_angle_words(gui) -> None:
    for query in ("角度", "弧度", "degree", "angle"):
        assert "edit.angle_unit" in {s.id for s in search(gui.ctx, query).specs}, query
