"""欄位打字打到一半（還沒按 Enter）就按快捷鍵：存檔、執行、關閉視窗都要用到剛打的值。

快捷鍵和選單不會移走焦點，欄位不會自己套用。以前打完角度直接按 F5，畫面顯示新的角度，算的卻是舊的。
"""

from __future__ import annotations

import json
from typing import NamedTuple

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from qcs.app.edits import AddOperation
from qcs.app.physics_model import model_of
from qcs.app.project import save_project_to
from qcs.core.physics.hamiltonian import HamiltonianSpec
from qcs.gui.file_actions import CANCEL

pytestmark = pytest.mark.gui

CTRL = Qt.KeyboardModifier.ControlModifier


class Typed(NamedTuple):
    ctx: object
    window: object
    field: QLineEdit
    path: object

    def angle(self) -> str:
        return self.ctx.document.model.operations[0].params[0]

    def saved_angle(self) -> str:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return data["circuit"]["operations"][0]["params"][0]


def _type_into(field, text: str, qtbot) -> None:
    field.window().activateWindow()
    field.setFocus()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is field)
    field.selectAll()
    QTest.keyClicks(field, text)


@pytest.fixture
def angle_field(gui, qtbot, tmp_path) -> Typed:
    """一個 RX(π/2)，已存檔，屬性面板開著它的角度。"""
    ctx, window = gui.ctx, gui.window
    edit = AddOperation("rx", (0,), params=("pi/2",))
    ctx.document.execute(edit)
    path = save_project_to(ctx, tmp_path / "demo")
    ctx.selection.set({edit.created_id})
    window.docking.docks["gate.inspector"].raise_()
    QApplication.processEvents()
    return Typed(ctx, window, window.findChild(QLineEdit, "ParamEdit0"), path)


def test_the_run_shortcut_uses_the_angle_just_typed(angle_field, qtbot) -> None:
    ctx = angle_field.ctx
    _type_into(angle_field.field, "pi/3", qtbot)
    QTest.keyClick(angle_field.window, Qt.Key.Key_F5)
    qtbot.waitUntil(lambda: ctx.results.result is not None, timeout=30000)
    result = ctx.results.result
    ones = result.bases["Z"].ideal_counts.get("01", 0) / result.shots
    assert ones == pytest.approx(0.25, abs=0.05)  # sin²(π/6)；舊的角度 π/2 會是 0.5
    assert angle_field.angle() == "pi/3"


def test_the_save_shortcut_writes_the_angle_just_typed(angle_field, qtbot) -> None:
    _type_into(angle_field.field, "pi/3", qtbot)
    QTest.keyClick(angle_field.window, Qt.Key.Key_S, CTRL)
    assert angle_field.saved_angle() == "pi/3"
    assert not angle_field.ctx.document.dirty


def test_closing_the_window_asks_about_the_angle_just_typed(
    angle_field, qtbot, monkeypatch
) -> None:
    """不問就關掉，剛打的字會不見。"""
    asked = []
    monkeypatch.setattr(
        angle_field.window.files, "prompt_unsaved", lambda: asked.append(True) or CANCEL
    )
    _type_into(angle_field.field, "pi/3", qtbot)
    angle_field.window.close()
    assert asked
    assert angle_field.angle() == "pi/3"


def test_a_half_typed_angle_is_not_saved(angle_field, qtbot) -> None:
    _type_into(angle_field.field, "pi/", qtbot)
    QTest.keyClick(angle_field.window, Qt.Key.Key_S, CTRL)
    assert angle_field.saved_angle() == "pi/2"
    assert angle_field.field.text() == "pi/"  # 留著讓使用者改完


@pytest.mark.parametrize(("typed", "saved"), [("12", 12), ("40", 10)])
def test_the_model_never_saves_a_half_typed_size(gui, qtbot, tmp_path, typed, saved) -> None:
    """輸入 40 會先經過 4。超過 16 個位元不能存進專案檔，這時留著原本的 10，不是存成 4。"""
    ctx, window = gui.ctx, gui.window
    window.docking.docks["physics.model"].raise_()
    QApplication.processEvents()
    model_of(ctx).set(HamiltonianSpec(qubits=10))
    path = save_project_to(ctx, tmp_path / "chain")
    _type_into(ctx.services["phase8_model_panel"].qubits, typed, qtbot)
    QTest.keyClick(window, Qt.Key.Key_S, CTRL)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["hamiltonian"]["qubits"] == saved
