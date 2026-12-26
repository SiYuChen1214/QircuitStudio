"""P2：圖表資料色、互動、鍵盤與高 DPI、設定視窗的回歸測試。"""

from __future__ import annotations

import numpy as np
import pytest
from matplotlib.colors import to_hex
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QImage
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QGraphicsOpacityEffect,
    QLabel,
    QMenu,
    QPushButton,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from qcs.app.style.contrast import contrast_ratio
from qcs.app.style.themes import BUILTIN_THEMES
from qcs.app.style.tokens import solid_color
from qcs.core.viz.figures import histogram_dots_figure, histogram_figure
from qcs.gui.dialogs.settings_dialog import SettingRow
from qcs.gui.theme.engine import tokens_from_settings
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.hold_confirm import HoldToConfirmButton

THEMES = ("studio-light", "studio-dark", "high-contrast-light", "high-contrast-dark")
DATA = ("chart.ideal", "chart.noisy", "chart.mitigated", "chart.reference")


@pytest.mark.parametrize("theme_id", tuple(BUILTIN_THEMES))
def test_data_defaults_match_old_palette_but_custom_accent_is_independent(themed, theme_id):
    ctx, _theme = themed
    spec = BUILTIN_THEMES[theme_id]
    original = tokens_from_settings(ctx, spec)
    assert [original[key] for key in DATA] == [
        original[key] for key in ("color.accent", "gate.multi", "gate.phase", "gate.rotation")
    ]
    ctx.settings.set("appearance.accent", "#f36410")
    ctx.settings.set("appearance.gate.multi", "#987654")
    updated = tokens_from_settings(ctx, spec)
    assert updated["color.accent"] != original["color.accent"]
    assert [updated[key] for key in DATA] == [original[key] for key in DATA]
    custom = tokens_from_settings(ctx, spec, {"chart.ideal": "#9456cc"})
    assert custom["chart.ideal"] == "#9456cc"


def test_bar_and_dot_charts_keep_semantic_slots_when_ideal_hidden(themed):
    ctx, _theme = themed
    colors = ["#d13232", "#239a41", "#4e3cd5"]
    tokens = tokens_from_settings(ctx, snippet_tokens=dict(zip(DATA, colors, strict=False)))
    result = {"Noisy": {"0": 10}, "Mitigated": {"1": 11}}
    bars = histogram_figure(result, 1, tokens, slots=[1, 2])
    dots = histogram_dots_figure(result, 1, tokens, slots=[1, 2])
    assert [to_hex(c.patches[0].get_facecolor()) for c in bars.axes[0].containers] == colors[1:]
    assert [to_hex(c.get_facecolors()[0]) for c in dots.axes[0].collections] == colors[1:]


@pytest.mark.parametrize("theme_id", THEMES)
def test_segment_fill_and_focus_contrast_in_four_themes(themed, theme_id):
    ctx, _theme = themed
    tokens = tokens_from_settings(ctx, BUILTIN_THEMES[theme_id])
    high = "high-contrast" in theme_id
    text_min, outline_min = (7, 4.5) if high else (4.5, 3)
    for key in ("color.accent", "color.accent-pressed"):
        assert contrast_ratio(tokens["color.on-accent"], tokens[key]) >= text_min
    for key in ("color.focus-ring", "slider.thumb"):
        assert contrast_ratio(tokens[key], tokens["color.card"]) >= outline_min
    for key in (*DATA[:3], "slider.thumb"):
        assert contrast_ratio(tokens[f"{key}.on"], tokens[key]) >= 4.5
    bg = solid_color(tokens, "glass.pressed")
    assert contrast_ratio(tokens["color.text-muted"], bg) >= outline_min


def _seg_host(themed, qtbot):
    ctx, _theme = themed
    w = QWidget()
    w.ctx = ctx
    layout = QVBoxLayout(w)
    seg = SegmentedControl([("a", "First"), ("b", "Middle"), ("c", "Last segment")], "a")
    layout.addWidget(QLabel("Choose"))
    layout.addWidget(seg)
    w.resize(390, 115)
    qtbot.addWidget(w)
    w.show()
    w.activateWindow()
    qtbot.waitUntil(w.isActiveWindow)
    return w, seg


def _segment_edge(segment, button):
    # 內圈上緣的正中央：避開圓弧和文字，直接驗證實際畫出來的顏色。
    image = segment.grab().toImage()
    dpr = image.devicePixelRatio()
    pos = button.mapTo(segment, QPoint(button.width() // 2, 3))
    return image.pixelColor(round(pos.x() * dpr), round(pos.y() * dpr)).name()


@pytest.mark.parametrize("mode", ["on", "reduced", "off"])
def test_segment_mouse_click_has_no_ring_even_after_keyboard_focus(themed, qtbot, mode):
    ctx, theme = themed
    ctx.settings.set("appearance.motion", mode)
    _host, seg = _seg_host(themed, qtbot)
    last = seg._buttons["c"]
    fill = QColor(theme.tokens["color.accent"]).name()
    ring = QColor(theme.tokens["color.on-accent"]).name()
    qtbot.mouseClick(last, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not seg._sliding or not seg._sliding.running)
    assert seg.value == "c" and last.hasFocus()
    assert _segment_edge(seg, last) == fill

    for reason in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
        last.clearFocus()
        last.setFocus(reason)
        qtbot.waitUntil(lambda: _segment_edge(seg, last) == ring, timeout=1500)
        qtbot.mouseClick(last, Qt.MouseButton.LeftButton)
        # 同一顆按鈕不會再收到 FocusIn；滑鼠按下時就要去掉鍵盤內圈。
        assert last.hasFocus() and _segment_edge(seg, last) == fill


def test_segment_keys_restore_the_ring_even_without_a_focus_change(themed, qtbot):
    ctx, theme = themed
    ctx.settings.set("appearance.motion", "off")
    _host, seg = _seg_host(themed, qtbot)
    ring = QColor(theme.tokens["color.on-accent"]).name()
    for source, key, target in (
        ("c", Qt.Key.Key_End, "c"),
        ("a", Qt.Key.Key_Home, "a"),
        ("c", Qt.Key.Key_Left, "b"),
        ("a", Qt.Key.Key_Down, "b"),
        ("a", Qt.Key.Key_End, "c"),
        ("c", Qt.Key.Key_Home, "a"),
        ("c", Qt.Key.Key_Space, "c"),
        ("a", Qt.Key.Key_Return, "a"),
    ):
        button, selected = seg._buttons[source], seg._buttons[target]
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
        qtbot.keyClick(button, key)
        assert seg.value == target and selected.hasFocus()
        assert _segment_edge(seg, selected) == ring, key


def test_segment_arrow_keys_skip_disabled_keep_tab_stop_and_signal(themed, qtbot):
    _, seg = _seg_host(themed, qtbot)
    seg.set_options_enabled({"b": False})
    seg._buttons["a"].setFocus(Qt.FocusReason.TabFocusReason)
    assert seg._buttons["a"].hasFocus()
    with qtbot.waitSignal(seg.changed, check_params_cb=lambda key: key == "c"):
        qtbot.keyClick(seg._buttons["a"], Qt.Key.Key_Right)
    assert seg.value == "c"
    assert seg._buttons["c"].hasFocus()
    assert sum(bool(b.focusPolicy() & Qt.FocusPolicy.TabFocus) for b in seg._buttons.values()) == 1
    seg.set_options_enabled({"c": False})
    assert seg.value == "c"
    assert not seg._chip_rect().isEmpty()


@pytest.mark.parametrize("mode", ["on", "reduced", "off"])
def test_segment_slide_obeys_motion_mode_without_layout_jump(themed, qtbot, mode):
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", mode)
    host, seg = _seg_host(themed, qtbot)
    qtbot.waitUntil(lambda: seg._buttons["a"].width() > 50)
    geometry = [b.geometry() for b in seg._buttons.values()]
    start, end = seg._chip_rect(), seg._button_rect(seg._buttons["c"])
    seg.set_value("c")
    if mode == "on":
        assert seg._sliding.running
        assert seg._chip_rect() == start
        qtbot.waitUntil(lambda: seg._chip_rect() == end, timeout=1500)
    else:
        assert seg._chip_rect() == end
    assert [b.geometry() for b in seg._buttons.values()] == geometry
    assert host.grab().devicePixelRatio() == pytest.approx(host.devicePixelRatioF())


def test_segment_renders_with_requested_dpi(themed, qtbot):
    import os

    ctx, theme = themed
    ctx.settings.set("appearance.motion", "off")
    host, seg = _seg_host(themed, qtbot)
    pixmap = host.grab()
    dpr = float(os.environ.get("QCS_P2_DPR", host.devicePixelRatioF()))
    assert pixmap.devicePixelRatio() == pytest.approx(dpr)
    # 分段控制項不能因留白而比選取底高一大截。
    assert seg.height() == seg._buttons["a"].height()
    assert seg._chip_rect().height() == seg.height() - 2
    for key in ("a", "c", "b"):
        seg.set_value(key)
        image = host.grab().toImage()
        # 在選取底內部讀實際顏色，避開文字、圓弧和焦點框；背景同樣不透明，不能只比較 alpha。
        center = seg.mapTo(host, seg._chip_rect().center().toPoint())
        sample = image.pixelColor(round(center.x() * dpr), round((center.y() - 9) * dpr))
        assert sample.name() == QColor(theme.tokens["color.accent"]).name()
        assert seg._chip_rect() == seg._button_rect(seg._buttons[key])


# 一般的字用紅色、填色上的字用藍色，底全部是綠色：填色裡有紅色就是疊畫，綠色剩多少就是字有多濃。
PRIMARIES = {
    "color.text": "#ff0000",
    **dict.fromkeys(("color.on-accent", "color.on-error"), "#0000ff"),
    **dict.fromkeys(("color.accent", "color.error", "color.card"), "#00ff00"),
    **dict.fromkeys(("glass.fill-strong", "color.border-strong"), "#00ff00"),
    "radius.pill": 0,  # 選取底的左右兩邊是直線，交界在哪一欄才說得準
}


def _rgb(widget, scale: float | None = None) -> list[np.ndarray]:
    """scale：畫面的縮放倍率，預設和元件所在的螢幕相同。"""
    scale = scale or widget.devicePixelRatioF()
    image = QImage((QSizeF(widget.size()) * scale).toSize(), QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(scale)
    image.fill(Qt.GlobalColor.white)
    widget.render(image)
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1)
    pixels = rows[:, : image.width() * 3].reshape(image.height(), image.width(), 3)
    return [pixels[..., channel].copy() for channel in range(3)]


def _assert_text_painted_once(widget, plain: list[np.ndarray], fill: QRectF) -> None:
    """plain 是沒有填色時的畫面，每個字只用紅色畫一次。"""
    left, right = (round(x * widget.devicePixelRatioF()) for x in (fill.left(), fill.right()))
    body = plain[2] == 0  # 圓角外面是視窗的白底，不算
    red, green, blue = _rgb(widget)
    assert np.array_equal(green[body], plain[1][body]), "字的濃淡和只畫一次時不同"
    for edge in (left, right):  # 填色只蓋到一部分的像素，用哪一種顏色都對
        body[:, max(0, edge - 1) : edge + 1] = False
    inside, outside = body.copy(), body.copy()
    inside[:, :left] = inside[:, right:] = outside[:, left:right] = False
    assert blue[inside].max() > 200  # 填色真的蓋到字
    assert red[inside].max() == 0, "填色上的字透出一般文字的顏色"
    assert blue[outside].max(initial=0) == 0, "填色外面的字用錯顏色"


@pytest.mark.parametrize("slide", [0.3, 0.6, 1])
def test_segment_text_is_painted_once_even_while_the_chip_slides(themed, qtbot, slide):
    """回歸：字先用一般文字色畫一次，選取底蓋到的部分再疊畫一次。字緣是半透明的，
    底下那層會透出來：Emerald 深色的「入門｜完整」是綠底黑字，外面多一圈白邊。"""
    ctx, theme = themed
    ctx.settings.set("appearance.motion", "on")
    _host, seg = _seg_host(themed, qtbot)
    theme.tokens = {**theme.tokens, **PRIMARIES}
    seg.clear_value()
    plain = _rgb(seg)
    seg.set_value("a")
    seg.set_value("b")
    seg._sliding.jump(slide)
    seg._sliding.retarget(1)
    _assert_text_painted_once(seg, plain, seg._chip_rect())


@pytest.mark.parametrize("scale", [1, 1.25])
def test_segment_text_changes_colour_exactly_at_the_chip_edge(themed, qtbot, scale):
    """回歸：選取底滑過文字時，邊緣只蓋到一部分的像素，兩種顏色都畫了一次，交界多一條雜色。

    有縮放時 Qt 裁切文字的結果不同，兩種都要測。"""
    ctx, theme = themed
    ctx.settings.set("appearance.motion", "on")
    _host, seg = _seg_host(themed, qtbot)
    text = {**theme.tokens, **PRIMARIES, "radius.pill": 999}  # 和畫面上一樣是膠囊形，交界是弧線
    # 字是透明的、選取底是洋紅色：紅色有多少，就是選取底在那個像素蓋到多少
    chip = {
        **text,
        **dict.fromkeys(("color.text", "color.on-accent"), "#00000000"),
        "color.accent": "#ff00ff",
    }
    theme.tokens = text
    seg.clear_value()
    _red, once, corner = _rgb(seg, scale)
    track = corner == 0  # 圓角外面是視窗的白底，不算
    seg.set_value("a")
    seg.set_value("c")
    for slide in np.linspace(0.02, 0.98, 49):
        seg._sliding.jump(slide)
        seg._sliding.retarget(1)
        theme.tokens = chip
        covered = _rgb(seg, scale)[0] / 255
        theme.tokens = text
        plain, green, on_chip = _rgb(seg, scale)
        assert np.array_equal(green[track], once[track]), f"滑到 {slide:.2f}：交界疊畫或缺了一塊"
        assert covered[track & (on_chip > 0)].min(initial=1) > 0.4, f"滑到 {slide:.2f}：太早換色"
        assert covered[track & (plain > 0)].max(initial=0) < 0.6, f"滑到 {slide:.2f}：太晚換色"


@pytest.mark.parametrize("fraction", [0.4, 0.6, 1])
def test_hold_button_text_is_painted_once_while_it_fills(themed, qtbot, fraction):
    ctx, theme = themed
    button = HoldToConfirmButton("Hold to delete", ctx)
    qtbot.addWidget(button)
    button.show()
    theme.tokens = {**theme.tokens, **PRIMARIES}
    plain = _rgb(button)
    button._fill.jump(fraction)
    filled = QRectF(0.5, 0, (button.width() - 1) * fraction, button.height())
    _assert_text_painted_once(button, plain, filled)


def test_toolbar_segment_chip_gap_follows_the_button_even_when_retargeted(gui, qtbot):
    gui.ctx.settings.set("appearance.motion", "on")
    QApplication.processEvents()  # 變更動態設定會重建工具列
    seg = gui.window.toolbar.mode_control
    geometry = [b.geometry() for b in seg._buttons.values()]
    for key in ("all", "edit", "analysis", "code"):
        seg.set_value(key)
        if seg._sliding is not None:
            seg._sliding.jump(1)
        chip = seg._chip_rect()
        assert chip == QRectF(seg._buttons[key].geometry()).adjusted(3, 3, -3, -3)
        assert chip.center() == QRectF(seg._buttons[key].geometry()).center()
    for outer, inner in ((0, 0), (2, 0), (6, 3.5), (999, chip.height() / 2)):
        assert seg._radius(chip, {"radius.pill": outer}) == inner

    seg.set_value("all")
    seg._sliding.jump(0.5)
    seg._sliding.retarget(1)
    mid = seg._chip_rect()
    assert mid.y() == 3 and mid.height() == seg.height() - 6
    assert mid.center().x() == pytest.approx(
        (chip.center().x() + QRectF(seg._buttons["all"].geometry()).center().x()) / 2
    )
    seg.set_value("code")
    assert seg._chip_rect() == mid
    qtbot.waitUntil(lambda: not seg._sliding.running)
    assert seg._chip_rect() == chip
    assert [b.geometry() for b in seg._buttons.values()] == geometry


def test_toolbar_segment_mouse_and_keyboard_stay_inside_the_gap(gui, qtbot):
    gui.ctx.settings.set("appearance.theme", "studio-dark")
    gui.window.activateWindow()
    qtbot.waitUntil(gui.window.isActiveWindow)
    QApplication.processEvents()
    seg = gui.window.toolbar.mode_control
    button = seg._buttons["code"]
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    fill = QColor(gui.theme.tokens["color.accent"]).name()
    ring = QColor(gui.theme.tokens["color.on-accent"]).name()

    def sample(y):
        image = seg.grab().toImage()
        dpr = image.devicePixelRatio()
        return image.pixelColor(int(seg._chip_rect().center().x() * dpr), int(y * dpr)).name()

    for step, expected in (("click", fill), ("key", ring), ("again", fill)):
        if step == "key":
            qtbot.keyClick(button, Qt.Key.Key_End)
        elif step == "again":
            qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
        assert sample(3.5) == expected
        assert sample(2) not in (fill, ring)
        assert sample(seg.height() - 2) not in (fill, ring)


def test_settings_row_stacks_at_narrow_width_but_aligns_at_wide_width(themed, qtbot):
    ctx, _theme = themed
    row = SettingRow(ctx, ctx.setting_specs.get("sim.shots"))
    qtbot.addWidget(row)
    row.show()
    row.resize(310, 160)
    qtbot.waitUntil(lambda: row._row.direction() == QBoxLayout.Direction.TopToBottom)
    assert row._actions.y() >= row._labels.geometry().bottom()
    row.resize(860, 100)
    qtbot.waitUntil(lambda: row._row.direction() == QBoxLayout.Direction.LeftToRight)
    qtbot.waitUntil(lambda: row._actions.x() > row._labels.x())
    assert row.editor.width() < 300


def _controls(themed, qtbot, mode):
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", mode)
    host = QWidget()
    host.ctx = ctx
    layout = QVBoxLayout(host)
    button = QPushButton("Action")
    check = QCheckBox("Toggle")
    combo = QComboBox()
    combo.addItems(["First", "Second"])
    for control in (button, check, combo):
        layout.addWidget(control)
    host.resize(420, 180)
    qtbot.addWidget(host)
    host.show()
    host.activateWindow()
    qtbot.waitUntil(host.isActiveWindow)
    return host, button, check, combo


def _feedback_running(widget):
    motion = getattr(widget, "_qcs_feedback", None)
    return motion is not None and motion.active


@pytest.mark.parametrize("mode", ["on", "reduced", "off"])
def test_click_space_check_and_disable_preserve_native_input_and_geometry(themed, qtbot, mode):
    host, button, check, combo = _controls(themed, qtbot, mode)
    initial = [w.geometry() for w in (button, check, combo)]
    clicks = []
    button.clicked.connect(lambda: clicks.append(1))
    qtbot.mousePress(button, Qt.MouseButton.LeftButton)
    assert _feedback_running(button) == (mode == "on")
    if mode == "on":
        assert button._qcs_feedback.springs["scale"].target == 0.98
        assert button._qcs_feedback.prof.response == 0.08
    qtbot.mouseRelease(button, Qt.MouseButton.LeftButton)
    qtbot.keyClick(button, Qt.Key.Key_Space)
    assert clicks == [1, 1]
    check.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(check, Qt.Key.Key_Space)
    assert check.isChecked()
    assert _feedback_running(check) == (mode == "on")
    if mode == "on":
        assert check._qcs_feedback.prof.response == 0.15
    button.setEnabled(False)
    button.click()
    assert clicks == [1, 1]
    assert [w.geometry() for w in (button, check, combo)] == initial
    qtbot.waitUntil(lambda: button.graphicsEffect() is None and check.graphicsEffect() is None)
    assert host.isVisible()


def test_hover_and_keyboard_focus_do_not_capture_pointer_or_change_size(themed, qtbot):
    ctx, _theme = themed
    host, button, check, _combo = _controls(themed, qtbot, "on")
    initial = button.geometry()
    check.setFocus()
    button.setFocus(Qt.FocusReason.TabFocusReason)
    pos = QPointF(button.rect().center())
    QApplication.sendEvent(button, QEnterEvent(pos, pos, pos))
    cue = button._qcs_cue
    qtbot.waitUntil(lambda: cue.isVisible() and cue.focus.value > 0.8 and cue.hover.value > 0.2)
    assert cue.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert host.childAt(button.geometry().center()) is button
    assert button.geometry() == initial
    QApplication.sendEvent(button, QEvent(QEvent.Type.Leave))
    check.setFocus()
    qtbot.waitUntil(lambda: not cue.isVisible())
    qtbot.mousePress(button, Qt.MouseButton.LeftButton)
    ctx.settings.set("appearance.motion", "off")
    assert button.graphicsEffect() is None and not _feedback_running(button)
    qtbot.mouseRelease(button, Qt.MouseButton.LeftButton)


def test_hidden_button_and_foreign_effect_do_not_leave_a_stale_animation(themed, qtbot):
    _host, button, _check, _combo = _controls(themed, qtbot, "on")
    qtbot.mousePress(button, Qt.MouseButton.LeftButton)
    button.hide()
    assert not _feedback_running(button)
    assert button.graphicsEffect() is None
    button.show()
    qtbot.mouseRelease(button, Qt.MouseButton.LeftButton)
    qtbot.mousePress(button, Qt.MouseButton.LeftButton)
    foreign = QGraphicsOpacityEffect(button)
    button.setGraphicsEffect(foreign)
    qtbot.mouseRelease(button, Qt.MouseButton.LeftButton)
    # Qt 已銷毀舊效果，計時器不能再呼叫它；也不能把新效果一起移除。
    qtbot.waitUntil(lambda: not _feedback_running(button))
    assert button.graphicsEffect() is foreign
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert button.graphicsEffect() is foreign


@pytest.mark.parametrize("mode", ["on", "reduced", "off"])
def test_combo_menu_and_tip_clean_up_even_when_closed_immediately(themed, qtbot, mode):
    from qcs.gui.widgets.rounded_tip import _instance, hide_tip, show_tip

    _ctx, theme = themed
    host, _button, _check, combo = _controls(themed, qtbot, mode)
    menu = QMenu(host)
    menu.addAction("Action")
    cursor = host.mapToGlobal(QPoint(5, 5))
    try:
        for _ in range(2):
            for popup, show, hide, response in (
                (combo.view().window(), combo.showPopup, combo.hidePopup, 0.16),
                (menu, lambda: menu.popup(cursor), menu.hide, 0.16),
                (_instance(), lambda: show_tip("Example", cursor, theme.tokens), hide_tip, 0.12),
            ):
                show()
                assert popup.isVisible()
                assert _feedback_running(popup) == (mode != "off")
                if mode != "off":
                    motion = popup._qcs_feedback
                    assert motion.prof.response == response
                    assert motion.springs["dy"].value == (
                        -3.0 if mode == "on" and response == 0.16 else 0.0
                    )
                hide()
                assert not _feedback_running(popup)
                assert popup.graphicsEffect() is None
    finally:
        combo.hidePopup()
        menu.hide()
        hide_tip()
    qtbot.keyClick(combo, Qt.Key.Key_Down)
    assert combo.currentIndex() == 1


def test_interrupt_slide_then_clear_does_not_restore_old_selection(themed, qtbot):
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", "on")
    _host, seg = _seg_host(themed, qtbot)
    seg.set_value("c")
    before = seg._chip_rect()
    seg.set_value("b")
    assert seg._chip_rect() == before
    seg.clear_value()
    assert seg.value is None and seg._chip_rect().isEmpty()
    assert not seg._sliding.running
    seg.set_value("a")
    assert seg._chip_rect() == seg._button_rect(seg._buttons["a"])
    assert not seg._sliding.running


def test_segment_uses_one_tab_stop_and_supports_home_end_return_and_rtl(themed, qtbot):
    _host, seg = _seg_host(themed, qtbot)
    seg._buttons["a"].setFocus(Qt.FocusReason.TabFocusReason)
    seg.set_options_enabled({"b": False})
    for key, expected in ((Qt.Key.Key_End, "c"), (Qt.Key.Key_Home, "a")):
        qtbot.keyClick(seg._buttons[seg.value], key)
        assert seg.value == expected and seg._buttons[expected].hasFocus()
    seg.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    seg.set_options_enabled({"b": True})
    qtbot.keyClick(seg._buttons["a"], Qt.Key.Key_Right)
    assert seg.value == "c"
    with qtbot.waitSignal(seg.changed, check_params_cb=lambda key: key == "c"):
        qtbot.keyClick(seg._buttons["c"], Qt.Key.Key_Return)


@pytest.mark.parametrize("theme_id", THEMES)
def test_selected_focus_contrast_is_visible_on_the_actual_chip(themed, qtbot, theme_id):
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    ctx.settings.set("appearance.motion", "off")
    host, seg = _seg_host(themed, qtbot)
    button = seg._buttons["a"]
    # 首顆可能已因視窗啟用而有焦點；在原位 setFocus 不會再送 FocusIn。
    other = host.findChild(QLabel)
    other.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    other.setFocus()
    assert other.hasFocus()
    qtbot.keyClick(other, Qt.Key.Key_Tab)
    assert button.hasFocus()
    image = seg.grab().toImage()
    dpr = image.devicePixelRatio()
    x = round(button.geometry().center().x() * dpr)
    y = round((button.y() + 3) * dpr)
    ring = max(
        contrast_ratio(image.pixelColor(x, row).name(), theme.tokens["color.accent"])
        for row in range(y - 1, y + 2)
    )
    assert ring >= (4.5 if "high-contrast" in theme_id else 3)


def test_chart_legend_checkboxes_follow_data_not_custom_accent_or_gate_colors(themed, qtbot):
    ctx, theme = themed
    ctx.settings.set("appearance.accent", "#ee7814")
    ctx.settings.set("appearance.gate.multi", "#800011")
    ctx.settings.set("appearance.gate.phase", "#110033")
    for slot in ("ideal", "noisy", "mitigated"):
        check = QCheckBox("Series")
        check.setProperty("qcsSeries", slot)
        check.setChecked(True)
        qtbot.addWidget(check)
        check.show()
        option = QStyleOptionButton()
        check.initStyleOption(option)
        rect = check.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, check)
        image = check.grab().toImage()
        dpr = image.devicePixelRatio()
        pixels = [
            image.pixelColor(round(x * dpr), round(y * dpr)).name()
            for x in range(rect.left() + 1, rect.right())
            for y in range(rect.top() + 1, rect.bottom())
        ]
        assert pixels.count(theme.tokens[f"chart.{slot}"].lower()) > 20
        assert pixels.count(theme.tokens[f"chart.{slot}.on"].lower()) >= 1


@pytest.mark.parametrize(("key", "token"), (("font_ui", "font.sans"), ("font_mono", "font.mono")))
def test_empty_font_field_shows_real_family_without_writing_a_setting(themed, qtbot, key, token):
    ctx, theme = themed
    spec_id = f"appearance.{key}"
    row = SettingRow(ctx, ctx.setting_specs.get(spec_id))
    qtbot.addWidget(row)
    row.show()
    assert row.editor.text() == ""
    assert row.editor.placeholderText() == theme.tokens[token]
    row.editor.editingFinished.emit()
    assert ctx.settings.get(spec_id) == ""
    row.editor.setText("Still typing")
    ctx.settings.set("appearance.theme", "emerald-dark")
    assert row.editor.text() == "Still typing"
    assert row.editor.placeholderText() == theme.tokens[token]


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_settings_choices_fit_large_text_after_stylesheet_padding(themed, qtbot, lang):
    from PySide6.QtWidgets import QStyleOptionComboBox

    from qcs.gui.dialogs.settings_dialog import SettingsDialog

    ctx, _theme = themed
    ctx.catalog.load(lang)
    ctx.settings.set("appearance.motion", "off")
    ctx.settings.set("appearance.font_size", 20)
    ctx.settings.set("appearance.density", "comfortable")
    dialog = SettingsDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.advanced.setChecked(True)
    dialog.show()
    for width in (780, 430, 740):
        dialog.resize(width, 620)
        QApplication.processEvents()  # 改成上下排列後，Qt 會在下一輪重新分配寬度。
        qtbot.waitUntil(lambda: dialog.scroll.horizontalScrollBar().maximum() == 0)
        for key, row in dialog.rows.items():
            combo = row.editor
            if not isinstance(combo, QComboBox):
                continue
            option = QStyleOptionComboBox()
            combo.initStyleOption(option)
            area = combo.style().subControlRect(
                QStyle.ComplexControl.CC_ComboBox,
                option,
                QStyle.SubControl.SC_ComboBoxEditField,
                combo,
            )
            for index in range(combo.count()):
                choice = combo.itemText(index)
                assert area.width() >= combo.fontMetrics().horizontalAdvance(choice), (key, choice)
    dialog.reject()


def test_pressed_effect_is_centered_in_device_independent_coordinates(themed, qtbot):
    from qcs.gui.motion import Motion, Profile

    host = QWidget()
    qtbot.addWidget(host)
    host.setObjectName("Probe")
    host.setStyleSheet("QWidget#Probe { background: #000000; }")
    button = QWidget(host)
    button.setObjectName("Sample")
    button.setStyleSheet("QWidget#Sample { background: #ffffff; }")
    button.setGeometry(32, 28, 320, 60)
    host.resize(400, 120)
    host.show()
    motion = Motion.of(button, Profile(True, False, 1.0, 0.08))
    motion.jump(scale=0.8)
    motion.hold()
    image = host.grab().toImage()
    dpr = image.devicePixelRatio()
    y = round(button.geometry().center().y() * dpr)
    lit = [x for x in range(image.width()) if image.pixelColor(x, y).red() > 128]
    assert lit
    assert (lit[0] + lit[-1] + 1) / (2 * dpr) == pytest.approx(192, abs=1)
    assert len(lit) / dpr == pytest.approx(256, abs=1)
    motion.jump(scale=1.0)
    motion.finish()
    assert button.graphicsEffect() is None


@pytest.mark.usefixtures("layout_font")
def test_a_squeezable_segment_gives_up_padding_but_never_its_text(themed, qtbot) -> None:
    labels = ["Metrics", "Prob", "Phase", "Entangle", "Checks", "Optimize"]
    options = [(label, label) for label in labels]
    fixed = SegmentedControl(options, "Prob")
    control = SegmentedControl(options, "Prob", squeeze=True)
    for widget in (fixed, control):
        qtbot.addWidget(widget)
        widget.show()
    assert control.sizeHint() == fixed.sizeHint()  # 空間夠的時候兩種一樣
    assert fixed.minimumSizeHint() == fixed.sizeHint()
    narrow = control.minimumSizeHint().width()
    assert narrow < control.sizeHint().width()
    control.resize(narrow, control.height())
    QApplication.processEvents()
    for button in control.findChildren(QPushButton):
        text = button.fontMetrics().horizontalAdvance(button.text())
        assert button.width() >= text + 8, button.text()
