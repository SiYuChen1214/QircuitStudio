"""P2 第 2 批（設計審查第 3、4、6、7 點）：輸入框的六種狀態（一般、滑過、焦點、唯讀、停用、錯誤）、
數字框的上下箭頭、雜訊數值的「不作用」。只測行為與顏色，不做整張圖的像素比對。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QLineEdit,
    QSpinBox,
    QStyle,
    QStyleOptionSpinBox,
    QVBoxLayout,
    QWidget,
)

from qcs.gui.widgets.field_state import HOVER_PROPERTY, field_state, set_field_state, set_spin_hover

pytestmark = pytest.mark.gui

# Studio 深淺色、高對比深色、液態玻璃深色（玻璃權杖是 rgba，要疊在卡片上才知道實際顏色）
THEMES = ["studio-dark", "studio-light", "high-contrast-dark", "dark"]


def distance(a: QColor, b: QColor) -> int:
    return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())


def stage(qtbot, t, *widgets: QWidget) -> QWidget:
    """把元件放在卡片色的底上（輸入框平常就在面板卡片裡）。"""
    root = QWidget()
    root.setObjectName("InputProbe")
    root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    root.setStyleSheet(f"QWidget#InputProbe {{ background: {t['color.card']}; }}")
    layout = QVBoxLayout(root)
    for w in widgets:
        w.setFixedWidth(260)
        layout.addWidget(w)
    qtbot.addWidget(root)
    root.show()
    qtbot.waitExposed(root)
    for w in widgets:
        w.ensurePolished()
    return root


def top_edge(w: QWidget, row: int = 0) -> QColor:
    """上緣正中間：那一段是直線（圓角只在左右兩端），不會有反鋸齒的混色。"""
    image = w.grab().toImage()
    return image.pixelColor(image.width() // 2, row)


def inside(w: QWidget) -> QColor:
    """外框裡面、字的上方（內距那一條）。"""
    image = w.grab().toImage()
    return image.pixelColor(image.width() // 2, 3)


def near(w: QWidget, color: str, left: int, right: int, *, tolerance: int = 60) -> int:
    """元件右端 [寬 − left, 寬 − right) 那一段、上下置中 ±8 px 裡接近 color 的像素數。"""
    image = w.grab().toImage()
    target = QColor(color)
    mid = image.height() // 2
    return sum(
        distance(image.pixelColor(x, y), target) <= tolerance
        for x in range(image.width() - left, image.width() - right)
        for y in range(mid - 8, mid + 9)
    )


def hover(w: QWidget) -> None:
    """模擬滑鼠停在上面：樣式表的 :hover 看的是 WA_UnderMouse。"""
    w.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    w.update()


def focus(qtbot, w: QWidget) -> None:
    w.window().activateWindow()
    w.setFocus()
    qtbot.waitUntil(w.hasFocus, timeout=2000)


# ── 一般與滑過：深色主題的外框淡一點（第 3 點）─────────────
@pytest.mark.parametrize("theme_id", THEMES)
def test_input_border_is_quiet_until_hover(themed, qtbot, theme_id) -> None:
    """一個面板二十個輸入框時，深色主題亮灰色的外框一圈一圈很累眼：平常淡一點，滑過才變清楚，
    而且滑過時底色也亮（暗）一點，看得出滑鼠在哪一格。高對比主題維持清楚的外框。"""
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    line, combo = QLineEdit("0.0100"), QComboBox()
    combo.addItem("Z")
    _root = stage(qtbot, t, line, combo)
    for w in (line, combo):
        assert top_edge(w) == QColor(t["color.input-border"]), type(w).__name__
        normal_fill = inside(w)
        hover(w)
        assert top_edge(w) == QColor(t["color.input-border-hover"]), type(w).__name__
        assert distance(inside(w), normal_fill) >= 6  # 底色也變了
    if theme_id.startswith("high-contrast") or t["mode"] == "light":
        assert t["color.input-border"] == t["color.border-strong"]


# ── 焦點：2 px 焦點環，字不跳（第 4 點）─────────────────────
def text_left(w: QWidget, background: QColor) -> int:
    """最左邊一個「字」的像素（和底色差很多）的 x。"""
    image = w.grab().toImage()
    mid = image.height() // 2
    for x in range(4, image.width() - 40):
        for y in range(mid - 5, mid + 6):
            if distance(image.pixelColor(x, y), background) > 200:
                return x
    raise AssertionError("找不到字")


@pytest.mark.parametrize("theme_id", ["studio-dark", "studio-light"])
def test_focus_draws_a_two_pixel_ring_without_moving_the_text(themed, qtbot, theme_id) -> None:
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    line, combo, other = QLineEdit("MMMM"), QComboBox(), QLineEdit()
    combo.addItem("MMMM")
    _root = stage(qtbot, t, line, combo, other)
    for w in (line, combo):
        focus(qtbot, other)
        background = inside(w)
        before = text_left(w, background)
        focus(qtbot, w)
        ring = QColor(t["color.focus-ring"])
        assert top_edge(w, 0) == ring and top_edge(w, 1) == ring, type(w).__name__
        assert text_left(w, background) == before, type(w).__name__


# ── 唯讀：可以讀、可以選取複製，不能改（第 4 點）───────────────
@pytest.mark.parametrize("theme_id", THEMES)
def test_read_only_field_shows_a_lock_and_keeps_readable_text(themed, qtbot, theme_id) -> None:
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    editable, locked = QLineEdit("0.0100"), QLineEdit("0.0100")
    locked.setReadOnly(True)
    _root = stage(qtbot, t, editable, locked)
    assert near(locked, t["color.text-muted"], 34, 6) >= 6  # 右邊有鎖頭
    assert near(editable, t["color.text-muted"], 34, 6) == 0
    assert inside(locked) == QColor(t["color.input-readonly"])
    text = locked.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.Text)
    assert text == QColor(t["color.text-muted"])  # 不是停用的淡字
    # 唯讀也要看得出焦點（鍵盤移過去選取、複製）
    focus(qtbot, locked)
    assert top_edge(locked, 1) == QColor(t["color.focus-ring"])


# ── 錯誤：紅框＋驚嘆號＋原因（第 4 點）────────────────────────
@pytest.mark.parametrize("theme_id", THEMES)
def test_invalid_field_turns_red_with_an_icon_and_says_why(themed, qtbot, theme_id) -> None:
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    line, other = QLineEdit("2*pi/"), QLineEdit()
    line.setToolTip("參數的值")
    _root = stage(qtbot, t, line, other)
    set_field_state(line, "invalid", "算式沒有寫完")
    assert field_state(line) == "invalid"
    error = QColor(t["color.error"])
    assert top_edge(line) == error
    assert near(line, t["color.error"], 34, 6) >= 6  # 右邊的驚嘆號
    assert line.toolTip().startswith("算式沒有寫完") and "參數的值" in line.toolTip()
    assert line.accessibleDescription() == "算式沒有寫完"
    hover(line)
    assert top_edge(line) == error  # 滑過時不會被換回一般的外框
    assert near(line, t["color.error"], 34, 6) >= 6  # 驚嘆號也還在（滑過只換底色，不清背景圖）
    focus(qtbot, line)
    assert top_edge(line, 0) == error and top_edge(line, 1) == error  # 焦點環也是紅的
    set_field_state(line, None)
    focus(qtbot, other)
    line.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    assert top_edge(line) == QColor(t["color.input-border"])
    assert line.toolTip() == "參數的值" and line.accessibleDescription() == ""


# ── 數字框：上下箭頭平常藏起來，滑過或有焦點才出現（第 6 點）────────
NO_STEPPER = 10


def stepper_pixels(spin: QSpinBox, t) -> int:
    """小膠囊是不透明的實心底色：只數幾乎一模一樣的像素。出現時有上百個；唯讀數字框鎖頭邊緣的
    反鋸齒可能剛好有幾個點同色，所以「沒有」用 < NO_STEPPER 判斷，不用 == 0。"""
    return near(spin, t["color.stepper"], 30, 6, tolerance=2)


def up_button_center(spin: QSpinBox):
    option = QStyleOptionSpinBox()
    spin.initStyleOption(option)
    rect = spin.style().subControlRect(
        QStyle.ComplexControl.CC_SpinBox, option, QStyle.SubControl.SC_SpinBoxUp, spin
    )
    return rect.center()


def text_right_end(spin: QSpinBox, t) -> int:
    """小膠囊左邊、上下置中那一帶，最右邊一個文字色像素的 x（小膠囊裡的箭頭也是文字色，不算）。"""
    image = spin.grab().toImage()
    target = QColor(t["color.text"])
    mid = image.height() // 2
    chip_left = spin.width() - int(t["stepper.inset"]) - int(t["stepper.width"]) - 2
    return max(
        (
            x
            for x in range(chip_left)
            for y in range(mid - 6, mid + 7)
            if distance(image.pixelColor(x, y), target) <= 60
        ),
        default=-1,
    )


@pytest.mark.parametrize("theme_id", THEMES)
def test_spin_arrows_show_only_on_hover_or_focus(themed, qtbot, theme_id) -> None:
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    spin, decimal, other = QSpinBox(), QDoubleSpinBox(), QLineEdit()
    spin.setRange(0, 10000)
    spin.setValue(4096)
    _root = stage(qtbot, t, spin, decimal, other)
    for w in (spin, decimal):
        assert stepper_pixels(w, t) < NO_STEPPER, type(w).__name__  # 平常沒有
        set_spin_hover(w, True)
        assert stepper_pixels(w, t) >= 40, type(w).__name__  # 滑過：右邊一顆小膠囊
        set_spin_hover(w, False)
        focus(qtbot, w)
        assert stepper_pixels(w, t) >= 40, type(w).__name__  # 有焦點也有
        focus(qtbot, other)
    # 點小膠囊的上半部：數字加一（箭頭是真的按鈕，不是裝飾）
    set_spin_hover(spin, True)
    qtbot.mouseClick(spin, Qt.MouseButton.LeftButton, pos=up_button_center(spin))
    assert spin.value() == 4097


def test_spin_arrows_stay_hidden_when_disabled_or_read_only(themed, qtbot) -> None:
    ctx, theme = themed
    ctx.settings.set("appearance.theme", "studio-dark")
    t = theme.tokens
    disabled, locked = QSpinBox(), QSpinBox()
    disabled.setEnabled(False)
    locked.setReadOnly(True)
    _root = stage(qtbot, t, disabled, locked)
    set_spin_hover(disabled, True)
    set_spin_hover(locked, True)
    assert not disabled.property(HOVER_PROPERTY) and not locked.property(HOVER_PROPERTY)
    focus(qtbot, locked)
    assert stepper_pixels(locked, t) < NO_STEPPER  # 唯讀有焦點（可以選取複製）也不出現


def test_mouse_entering_a_spin_box_reveals_its_arrows(themed, qtbot) -> None:
    """整個程式共用的事件篩選器負責：滑鼠進來設 qcsHover、離開清掉。"""
    _ctx, theme = themed
    t = theme.tokens
    spin = QSpinBox()
    _root = stage(qtbot, t, spin)
    point = QPointF(5, 5)
    QApplication.sendEvent(spin, QEnterEvent(point, point, spin.mapToGlobal(point)))
    assert spin.property(HOVER_PROPERTY) is True
    QApplication.sendEvent(spin, QEvent(QEvent.Type.Leave))
    assert spin.property(HOVER_PROPERTY) is False


@pytest.mark.parametrize("theme_id", ["studio-dark", "studio-light"])
def test_spin_boxes_show_the_lock_and_the_alert_where_the_arrows_go(
    themed, qtbot, theme_id
) -> None:
    """設計稿的唯讀、錯誤列是數字框：圖示畫在上下箭頭小膠囊的位置。唯讀沒有小膠囊，鎖頭一直在
    （滑過也在）。錯誤的數字框滑過或有焦點時，小膠囊出現、驚嘆號移到它左邊：正在改錯的時候
    最需要看到錯誤（第三次設計審查第 1 點）。"""
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    locked, wrong, plain = QDoubleSpinBox(), QSpinBox(), QSpinBox()
    locked.setReadOnly(True)
    _root = stage(qtbot, t, locked, wrong, plain)
    set_field_state(wrong, "invalid", "超出範圍")
    assert near(locked, t["color.text-muted"], 34, 6) >= 6
    hover(locked)
    set_spin_hover(locked, True)  # 唯讀時會被擋下來，小膠囊不出現
    assert near(locked, t["color.text-muted"], 34, 6) >= 6  # 滑過時鎖頭還在
    assert near(wrong, t["color.error"], 34, 6) >= 6  # 平常：驚嘆號在最右邊
    assert near(wrong, t["color.error"], 50, 30) == 0
    assert near(plain, t["color.error"], 50, 6) == 0
    # 數字靠右對齊：字的右端就是字的區域的右界，量它有沒有碰到驚嘆號
    for spin in (wrong, plain):
        spin.setRange(0, 100)
        spin.setValue(88)
        spin.setAlignment(Qt.AlignmentFlag.AlignRight)
    resting_text_end = text_right_end(wrong, t)
    assert 0 < resting_text_end < text_right_end(plain, t)  # 錯誤時字的區域右邊讓出來

    def alert_beside_the_arrows() -> None:
        assert stepper_pixels(wrong, t) >= 40  # 小膠囊出現
        assert near(wrong, t["color.error"], 50, 30) >= 6  # 驚嘆號還在，移到小膠囊左邊
        assert near(wrong, t["color.error"], 26, 8) == 0  # 不和小膠囊疊在一起
        # 字停在驚嘆號左邊（不會壓到圖示），而且和平常停在同一個地方（按下去或移過去字不會跳）
        alert_left = wrong.width() - int(t["stepper.inset"]) - int(t["stepper.width"])
        alert_left -= int(t["stepper.gap"]) + 14
        assert text_right_end(wrong, t) <= alert_left - 4  # 中間至少空 4 px
        assert abs(text_right_end(wrong, t) - resting_text_end) <= 1

    hover(wrong)
    set_spin_hover(wrong, True)
    alert_beside_the_arrows()
    set_spin_hover(wrong, False)
    wrong.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
    focus(qtbot, wrong)
    alert_beside_the_arrows()
    # 鍵盤照樣可以調整數值
    qtbot.keyClick(wrong, Qt.Key.Key_Up)
    assert wrong.value() == 89
    # 改好了：右邊的文字邊距收回來，和一般的數字框一樣
    set_field_state(wrong, None)
    assert wrong.lineEdit().textMargins() == plain.lineEdit().textMargins()
