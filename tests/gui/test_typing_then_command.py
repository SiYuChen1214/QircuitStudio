"""欄位打字打到一半（還沒按 Enter）就按快捷鍵：存檔、執行、關閉視窗都要用到剛打的值。

快捷鍵和選單不會移走焦點，欄位不會自己套用。以前打完角度直接按 F5，畫面顯示新的角度，算的卻是舊的。
QASM 編輯器停止打字約半秒才套用，以前半秒內按 Ctrl+S，剛打的那一行就不見了。
"""

from __future__ import annotations

import json
from typing import NamedTuple

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QPushButton

from qcs.app.edits import AddOperation
from qcs.app.physics_model import model_of
from qcs.app.project import save_project_to
from qcs.core.io.project import load_project
from qcs.core.physics.hamiltonian import HamiltonianSpec
from qcs.gui.file_actions import CANCEL
from qcs.gui.panels.gate_palette import GateTile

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


@pytest.mark.parametrize("typed", [12, 40])
def test_saving_right_after_typing_the_model_size_keeps_all_digits(
    gui, qtbot, tmp_path, typed
) -> None:
    """輸入 40 會先經過 4，存進專案檔的不能是途中的數字。"""
    ctx, window = gui.ctx, gui.window
    window.docking.docks["physics.model"].raise_()
    QApplication.processEvents()
    model_of(ctx).set(HamiltonianSpec(qubits=10))
    path = save_project_to(ctx, tmp_path / "chain")
    _type_into(ctx.services["phase8_model_panel"].qubits, str(typed), qtbot)
    QTest.keyClick(window, Qt.Key.Key_S, CTRL)
    assert load_project(path).hamiltonian == HamiltonianSpec(qubits=typed)


# ── QASM 編輯器：停止打字約半秒才套用 ─────────────────
class Qasm(NamedTuple):
    ctx: object
    window: object
    panel: object
    edit: QPlainTextEdit
    path: object

    def gates(self) -> list[str]:
        return [op.gate for op in self.ctx.document.model.operations]

    def saved_gates(self) -> list[str]:
        return [op.gate for op in load_project(self.path).model.operations]

    def on_screen(self) -> tuple[str, int]:
        return self.edit.toPlainText(), self.edit.textCursor().position()

    def press_save(self) -> None:
        self.path.unlink()  # 讀到的一定是這次存的
        QTest.keyClick(self.window, Qt.Key.Key_S, CTRL)


def _open_qasm(gui, qtbot, path, editor="qasm_edit") -> Qasm:
    """電路只有一個 H，已存檔。游標在 H 那一行的行尾。"""
    ctx, window = gui.ctx, gui.window
    window.show_engine_versions()
    ctx.document.execute(AddOperation("h", (0,)))
    path = save_project_to(ctx, path)
    panel = window.docking.docks["code.view"].widget()
    edit = getattr(panel, editor)
    panel.tabs.setCurrentWidget(edit)
    window.activateWindow()
    edit.setFocus()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is edit)
    edit.setTextCursor(edit.document().find("h q[0];"))  # 移到這一行就會選取 H
    QTest.keyClick(edit, Qt.Key.Key_End)
    return Qasm(ctx, window, panel, edit, path)


@pytest.fixture
def qasm(gui, qtbot, tmp_path) -> Qasm:
    """在 H 下面開了新的一行，等著打字。"""
    opened = _open_qasm(gui, qtbot, tmp_path / "demo")
    QTest.keyClick(opened.edit, Qt.Key.Key_Return)
    return opened


@pytest.mark.parametrize("editor", ["qasm_edit", "qasm2_edit"])
def test_the_save_shortcut_writes_the_qasm_just_typed(gui, qtbot, tmp_path, editor) -> None:
    qasm = _open_qasm(gui, qtbot, tmp_path / "demo", editor)
    QTest.keyClick(qasm.edit, Qt.Key.Key_Return)
    QTest.keyClicks(qasm.edit, "x q[1];")
    typed = qasm.on_screen()
    qasm.press_save()
    assert qasm.saved_gates() == ["h", "x"]
    assert not qasm.ctx.document.dirty
    assert qasm.on_screen() == typed


def test_the_run_shortcut_uses_the_qasm_just_typed(qasm, qtbot) -> None:
    ctx = qasm.ctx
    QTest.keyClicks(qasm.edit, "x q[1];")
    typed = qasm.on_screen()
    QTest.keyClick(qasm.window, Qt.Key.Key_F5)
    qtbot.waitUntil(lambda: ctx.results.result is not None, timeout=30000)
    # 內部的字串 q0 在最右：X 讓左邊的 q1 一定是 1，沒有 X 會是 00 與 01
    assert set(ctx.results.result.bases["Z"].ideal_counts) == {"10", "11"}
    assert qasm.on_screen() == typed


def test_the_rerun_button_uses_the_qasm_just_typed(qasm, qtbot) -> None:
    """面板上的按鈕直接執行命令，不經過快捷鍵和選單那條路，靠焦點離開編輯器時套用。"""
    ctx = qasm.ctx
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.result_state() == "valid", timeout=30000)
    ctx.settings.set("sim.shots", 500)  # 結果過期，「重新執行」才會出現
    buttons = qasm.window.findChildren(QPushButton, "ResultRerunButton")
    rerun = next(button for button in buttons if button.isVisible())
    QTest.keyClicks(qasm.edit, "x q[1];")
    QTest.mouseClick(rerun, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: ctx.result_state() == "valid", timeout=30000)
    assert set(ctx.results.result.bases["Z"].ideal_counts) == {"10", "11"}


def test_clicking_a_gate_tile_keeps_the_qasm_just_typed(qasm) -> None:
    """按下去焦點就離開編輯器：先套用剛打的那一行，再加閘。以前那一行直接被新的電路蓋掉。"""
    tiles = qasm.window.findChildren(GateTile, "GateTile_z")
    tile = next(tile for tile in tiles if tile.isVisible())
    QTest.keyClicks(qasm.edit, "x q[1];")
    QTest.mouseClick(tile, Qt.MouseButton.LeftButton)
    assert qasm.gates() == ["h", "x", "z"]


def test_closing_the_window_asks_about_the_qasm_just_typed(qasm, monkeypatch) -> None:
    asked = []
    monkeypatch.setattr(qasm.window.files, "prompt_unsaved", lambda: asked.append(True) or CANCEL)
    QTest.keyClicks(qasm.edit, "x q[1];")
    typed = qasm.on_screen()
    qasm.window.close()
    assert asked
    assert qasm.gates() == ["h", "x"]
    assert qasm.on_screen() == typed


@pytest.mark.parametrize("reason_shown", [False, True], ids=["just-typed", "reason-shown"])
def test_saving_keeps_unreadable_qasm_and_the_reason(qasm, qtbot, reason_shown) -> None:
    QTest.keyClicks(qasm.edit, "x q[1")
    message = qasm.panel.message
    if reason_shown:
        qtbot.waitUntil(message.isVisible)
    typed = qasm.on_screen()
    qasm.press_save()
    assert qasm.saved_gates() == ["h"]
    assert qasm.on_screen() == typed
    assert message.isVisible() and "電路維持原樣" in message.text()


def test_saving_keeps_the_comment_in_the_qasm(qasm, qtbot) -> None:
    QTest.keyClicks(qasm.edit, "x q[1]; // mine")
    qtbot.waitUntil(lambda: qasm.gates() == ["h", "x"])
    typed = qasm.on_screen()
    qasm.press_save()
    assert qasm.saved_gates() == ["h", "x"]
    assert qasm.on_screen() == typed


def test_saving_while_rewriting_the_selected_gate_keeps_the_cursor(gui, qtbot, tmp_path) -> None:
    """游標所在那一行的閘是選取的。套用時游標跳到行首，接著打的字就插錯地方。"""
    qasm = _open_qasm(gui, qtbot, tmp_path / "demo")
    assert qasm.ctx.selection.ids  # 前提：H 是選取的
    for _ in "0];":
        QTest.keyClick(qasm.edit, Qt.Key.Key_Backspace)
    QTest.keyClicks(qasm.edit, "1];")
    typed = qasm.on_screen()
    qasm.press_save()
    assert load_project(qasm.path).model.operations[0].qubits == (1,)
    assert qasm.on_screen() == typed


def test_undoing_in_the_editor_takes_the_gate_out_again(gui, qtbot, tmp_path) -> None:
    """回到程式產生的文字也是一次編輯。不套用的話，畫面上沒有 X，存進檔案的卻有。"""
    qasm = _open_qasm(gui, qtbot, tmp_path / "demo")
    QTest.keyClick(qasm.edit, Qt.Key.Key_End, CTRL)
    QTest.keyClicks(qasm.edit, "x q[1];")
    qtbot.waitUntil(lambda: qasm.gates() == ["h", "x"])
    QTest.keyClick(qasm.edit, Qt.Key.Key_Z, CTRL)
    typed = qasm.on_screen()
    qasm.press_save()
    assert qasm.saved_gates() == ["h"]
    assert qasm.on_screen() == typed


def test_leaving_the_editor_with_nothing_typed_does_not_touch_the_circuit(qasm) -> None:
    """I 閘寫成 QASM 再讀回來會變成 U：沒有新打的字，就不能把畫面上的文字再匯入一次。"""
    QTest.keyClicks(qasm.edit, "x q[1];")
    qasm.press_save()
    qasm.ctx.document.execute(AddOperation("id", (0,)))
    qasm.panel.language.setFocus()
    assert not qasm.edit.hasFocus()
    assert qasm.gates() == ["h", "x", "id"]


@pytest.mark.parametrize("reason_shown", [False, True], ids=["just-typed", "reason-shown"])
def test_taking_back_what_was_typed_leaves_the_circuit_alone(
    gui, qtbot, tmp_path, reason_shown
) -> None:
    """打錯再刪掉，文字和電路又一致了：不能再匯入一次（I 會變成 U），讀不懂的原因也要收起來。"""
    qasm = _open_qasm(gui, qtbot, tmp_path / "demo")
    qasm.ctx.document.execute(AddOperation("id", (1,)))
    QTest.keyClick(qasm.edit, Qt.Key.Key_End, CTRL)
    QTest.keyClicks(qasm.edit, "x")
    if reason_shown:
        qtbot.waitUntil(qasm.panel.message.isVisible)
    QTest.keyClick(qasm.edit, Qt.Key.Key_Backspace)
    qasm.press_save()
    assert qasm.saved_gates() == ["h", "id"]
    assert not qasm.panel.message.isVisible()
