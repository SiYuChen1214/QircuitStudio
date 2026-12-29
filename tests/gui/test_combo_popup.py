"""測真正的原生下拉視窗，不能只檢查樣式表或目前選到的文字。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QApplication,
    QComboBox,
    QListView,
    QMainWindow,
    QStyledItemDelegate,
)

pytestmark = pytest.mark.gui


def _show(box):
    box.showPopup()
    QApplication.processEvents()
    view = box.view()
    assert view.window().isVisible()
    return view


def _whole_rows(view):
    viewport = view.viewport().rect()
    rects = [view.visualRect(view.model().index(i, 0)) for i in range(view.model().rowCount())]
    visible = [i for i, r in enumerate(rects) if viewport.intersects(r)]
    assert visible and all(viewport.contains(rects[i]) for i in visible)
    assert len({r.height() for r in rects}) == 1
    height = rects[0].height()
    assert height > view.fontMetrics().height()
    assert viewport.height() == len(visible) * height
    area = view.screen().availableGeometry()
    assert area.contains(view.window().geometry())
    capacity = (area.height() - 2 * view.frameWidth()) // height
    assert len(visible) == min(capacity, len(rects))
    assert view.verticalScrollBar().isVisible() == (capacity < len(rects))
    return visible


def _pixel(image, point):
    ratio = image.devicePixelRatio()
    return image.pixelColor(round(point.x() * ratio), round(point.y() * ratio)).name()


def test_vqe_choices_have_transparent_corners_and_inset_selection(themed, qtbot):
    from qcs.gui.panels.vqe import VqePanel

    ctx, theme = themed
    ctx.settings.set("appearance.motion", "off")
    ctx.settings.set("appearance.radius_mode", "theme")
    ctx.settings.set("appearance.theme", "clay-dark")
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    panel.show()
    QApplication.processEvents()
    assert [panel.method.itemText(i) for i in range(panel.method.count())] == ["L-BFGS-B", "COBYLA"]
    assert [panel.kind.itemData(i) for i in range(panel.kind.count())] == ["hva", "hea"]
    for box in (panel.method, panel.kind):
        box.setCurrentIndex(1)
        view = _show(box)
        assert _whole_rows(view) == [0, 1]
        popup = view.window()
        image = popup.grab().toImage()
        assert image.pixelColor(0, 0).alpha() == 0
        row = view.visualRect(view.currentIndex())
        origin = view.viewport().mapTo(popup, row.topLeft())
        assert _pixel(image, origin + QPoint(1, 1)) == theme.tokens["color.surface-raised"].lower()
        assert (
            _pixel(image, origin + QPoint(row.width() - 12, row.height() // 2))
            == theme.tokens["color.accent-container"].lower()
        )
        box.hidePopup()


def test_short_and_long_backend_lists_fit_the_work_area_and_keep_native_controls(themed, qtbot):
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", "off")
    box = QComboBox()
    box.setObjectName("IbmBackend")
    qtbot.addWidget(box)
    box.setPlaceholderText("選擇後端")
    area = box.screen().availableGeometry()
    box.resize(220, 40)
    box.move(area.right() - box.width(), area.bottom() - box.height() - 8)
    box.show()
    QApplication.processEvents()
    for n in (3, 12, 80, 3):
        box.clear()
        for i in range(n):
            box.addItem(f"ibm_backend_{i}（156 個位元，排隊 1 個）", i)
        assert box.currentIndex() == -1
        view = _show(box)
        assert _whole_rows(view)[0] == 0
        assert view.viewport().width() >= view.fontMetrics().horizontalAdvance(box.itemText(n - 1))
        qtbot.keyClick(view, Qt.Key.Key_Down)
        qtbot.keyClick(view, Qt.Key.Key_End)
        assert _whole_rows(view)[-1] == n - 1
        qtbot.keyClick(view, Qt.Key.Key_Escape)
        assert box.currentIndex() == -1 and not view.window().isVisible()
        box.setCurrentIndex(0)
        view = _show(box)
        qtbot.keyClick(view, Qt.Key.Key_End)
        qtbot.keyClick(view, Qt.Key.Key_Return)
        assert box.currentData() == n - 1 and not view.window().isVisible()
        view = _show(box)
        assert _whole_rows(view)[-1] == n - 1
        box.hidePopup()
        box.setCurrentIndex(0)
        view = _show(box)
        viewport = view.viewport()
        pt = viewport.rect().center()
        if view.verticalScrollBar().isVisible():
            assert view.verticalScrollBar().width() > 0
            for _ in range(n):
                wheel = QWheelEvent(
                    pt,
                    viewport.mapToGlobal(pt),
                    QPoint(),
                    QPoint(0, -120),
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.NoScrollPhase,
                    False,
                )
                QApplication.sendEvent(viewport, wheel)
        assert _whole_rows(view)[-1] == n - 1
        last = view.visualRect(view.model().index(n - 1, 0)).center()
        qtbot.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=last)
        assert box.currentData() == n - 1 and not view.window().isVisible()


def test_combo_recomputes_all_rows_after_theme_and_font_changes(themed, qtbot):
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", "off")
    box = QComboBox()
    qtbot.addWidget(box)
    box.addItems(["A", "寬字型", "B", "0123"] * 3)
    box.show()
    for theme, size, density in (
        ("studio-light", 12, "compact"),
        ("high-contrast-dark", 20, "comfortable"),
    ):
        ctx.settings.set("appearance.theme", theme)
        ctx.settings.set("appearance.font_size", size)
        ctx.settings.set("appearance.density", density)
        QApplication.processEvents()
        view = _show(box)
        assert _whole_rows(view)[0] == 0
        ctx.settings.set("appearance.density", "standard")
        QApplication.processEvents()
        assert view.window().isVisible() and _whole_rows(view)[0] == 0
        box.hidePopup()


def test_switching_themes_does_not_pile_up_popup_delegates(themed, qtbot):
    """換主題會先卸下舊樣式。Qt 在那一刻換一次繪製器，套回新樣式又換一次，舊的都不刪。"""
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", "off")

    class Box(QComboBox):
        style_changes = 0

        def changeEvent(self, event):
            if event.type() == QEvent.Type.StyleChange:
                self.style_changes += 1
            super().changeEvent(event)

    host = QMainWindow()  # 有顯示中的主視窗，換主題才會先卸下舊樣式
    qtbot.addWidget(host)
    box = Box()
    host.setCentralWidget(box)
    box.addItems(["A", "B", "C"])
    host.show()
    _show(box)
    box.hidePopup()

    def switch(name):
        ctx.settings.set("appearance.theme", name)
        QApplication.processEvents()
        return len(box.findChildren(QAbstractItemDelegate))

    first = switch("studio-dark")
    for name in ("studio-light", "clay-dark", "high-contrast-dark", "studio-light"):
        before = box.style_changes
        assert switch(name) == first
        assert box.style_changes > before  # 新主題的通知還是要收到
        view = _show(box)
        assert _whole_rows(view) == [0, 1, 2]
        assert view.window().grab().toImage().pixelColor(0, 0).alpha() == 0
        box.hidePopup()


def test_no_choice_in_the_main_window_piles_up_delegates(gui) -> None:
    """有些面板收到換字型的通知時會重套樣式，那一刻也沒有樣式表，同樣不能多留繪製器。"""

    def counts():
        return {
            box: len(box.findChildren(QAbstractItemDelegate))
            for box in gui.window.findChildren(QComboBox)
            if box.property("qcsRoundedChoice")
        }

    themes = ("studio-dark", "studio-light", "studio-dark", "studio-light")
    for name in themes[:2]:  # 第一次換主題時，有些選單才剛建立
        gui.ctx.settings.set("appearance.theme", name)
        QApplication.processEvents()
    before = counts()
    assert {"CodeLanguage", "NoiseProfiles"} <= {box.objectName() for box in before}
    for name in themes[2:]:
        gui.ctx.settings.set("appearance.theme", name)
        QApplication.processEvents()
    after = counts()
    assert {box.objectName(): after[box] - n for box, n in before.items() if after[box] > n} == {}


def test_editable_and_custom_combo_boxes_keep_their_view_and_delegate(themed, qtbot):
    for kind in ("editable", "delegate", "view", "opt-out"):
        box = QComboBox()
        qtbot.addWidget(box)
        if kind == "editable":
            box.setEditable(True)
        elif kind == "delegate":
            box.setItemDelegate(QStyledItemDelegate(box))
        elif kind == "view":
            box.setView(QListView(box))
        else:
            box.setProperty("qcsRoundedChoice", False)
        box.addItems(["A", "B"])
        view = box.view()
        delegate = box.itemDelegate()
        box.show()
        QApplication.processEvents()
        assert not box.property("qcsRoundedChoice")
        assert box.view() is view
        assert box.itemDelegate() is delegate
        if kind == "editable":
            box.setEditText("new value")
            assert box.currentText() == "new value"


@pytest.mark.parametrize("mode", ["on", "reduced"])
def test_fixed_phase_choice_survives_collection_during_the_popup_fade(themed, qtbot, mode):
    import gc
    import weakref

    from qcs.app.style.tokens import FIXED_PHASE0
    from qcs.gui.dialogs.settings_dialog import SettingsDialog

    ctx, theme = themed
    ctx.settings.set("appearance.motion", mode)
    ctx.settings.set("appearance.theme", "clay-dark")
    original = theme.tokens["color.phase0"]
    host = QMainWindow()
    qtbot.addWidget(host)
    host.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    host.show()
    dialog = SettingsDialog(ctx, host)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.show()
    key = "appearance.phase_colors"
    box = dialog.rows[key].editor
    dialog.scroll.ensureWidgetVisible(box)
    box.view().window().setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    QApplication.processEvents()
    for choice, expected in (("fixed", FIXED_PHASE0), ("theme", original)):
        box.showPopup()
        # 和實際點選一樣，測試不能替 Qt 的私有視窗保留強參照。
        popup = weakref.ref(box.view().window())
        assert popup()._qcs_feedback.active
        gc.collect()
        assert popup() is box.view().window()
        popup().grab()  # 真的呼叫繪製效果，然後讓計時器把動畫跑完。
        qtbot.waitUntil(lambda: box.view().window().graphicsEffect() is None)
        index = box.model().index(box.findData(choice), 0)
        qtbot.mouseClick(
            box.view().viewport(),
            Qt.MouseButton.LeftButton,
            pos=box.view().visualRect(index).center(),
        )
        assert not popup().isVisible()
        assert not popup()._qcs_feedback.active
        assert ctx.settings.get(key) == choice
        assert theme.tokens["color.phase0"] == expected
    dialog.hide()
