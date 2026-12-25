"""Visual feedback for QtAds' native in-strip tab reorder."""

from __future__ import annotations

import PySide6QtAds as ads  # noqa: N813
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid

from qcs.app.spring import Spring1D
from qcs.gui.motion import Ticker

RESPONSE = 0.24  # 讓位的彈簧（臨界阻尼，不過衝）：約 0.25 秒走完 99%


class TabDragPreview(QObject):
    """拖曳分頁排序時，旁邊的分頁先滑開讓位；QtAds 放下時依據的順序不受影響。

    按下、放下、拖出去停靠或浮動都由 QtAds 處理。在分頁列裡，由這裡移動被抓住的分頁，
    旁邊的分頁只是畫面上先讓開。每個讓位的分頁各有一根彈簧：滑鼠來回移動、目標一直換的時候，
    位置和速度都接著走，不會每換一次目標就從靜止重新衝一次。
    """

    def __init__(self, parent, settings) -> None:
        super().__init__(parent)
        self._settings = settings
        self._pressed = None
        self._press_global = QPoint()
        self._press_offset = 0
        self._tab = None
        self._container = None
        self._slots = []
        self._source = -1
        self._target = -1
        self._springs: dict[int, Spring1D] = {}  # 第幾個分頁 → 它的水平位置
        self._ticker = Ticker(self, self._tick)

    def observe(self, tab, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._clear()
            self._pressed = tab
            self._press_global = event.globalPosition().toPoint()
            self._press_offset = event.position().toPoint().x()
            return False
        if kind in (QEvent.Type.Hide, QEvent.Type.ParentChange):
            if tab is self._pressed or any(tab is widget for widget, _ in self._slots):
                self._reset()
            return False
        if kind == QEvent.Type.UngrabMouse or (
            kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton
        ):
            if tab is self._pressed:
                self._reset()
            return False
        if kind != QEvent.Type.MouseMove or tab is not self._pressed:
            return False
        if not event.buttons() & Qt.MouseButton.LeftButton:
            self._reset()
            return False
        if tab.dragState() != ads.DraggingTab:
            self._clear()
            return False

        container = tab.parentWidget()
        global_pos = event.globalPosition().toPoint()
        cursor = container.mapFromGlobal(global_pos)
        # Leave undocking to QtAds. In particular, do not intercept a
        # deliberate vertical pull or hold sibling previews across that pull.
        if (
            not container.rect().contains(cursor)
            or abs(global_pos.y() - self._press_global.y()) >= ads.CDockManager.startDragDistance()
        ):
            self._clear()
            return False
        if self._tab is not tab:
            self._begin(tab, container)
        if self._tab is None:
            return False

        # QtAds' in-strip handler can interpret fast reversals as an undock:
        # it moves the tab, then compares the event's pre-move local position.
        # Moving in stable container coordinates keeps the anchor under the mouse.
        left = max(0, min(container.width() - tab.width(), cursor.x() - self._press_offset))
        if tab.x() != left:
            tab.move(left, tab.y())
        if self._settings.get("appearance.motion") == "on":
            # Native drop uses the original slot under the cursor, not
            # the shifted preview or the center of the grabbed widget.
            target = next(
                (i for i, (_widget, rect) in enumerate(self._slots) if rect.contains(cursor)),
                self._source,
            )
            if target != self._target:
                self._retarget(target)
        event.accept()
        return True

    def _reset(self) -> None:
        self._clear()
        self._pressed = None

    def _begin(self, tab, container) -> None:
        self._clear()
        layout = container.layout()
        if layout is None:
            return
        slots = []
        source = -1
        for i in range(layout.count()):
            item = layout.itemAt(i)
            widget = item.widget()
            if not isinstance(widget, ads.CDockWidgetTab) or widget.isHidden():
                continue
            if widget is tab:
                source = len(slots)
            slots.append((widget, QRect(widget.geometry())))
        if source < 0 or len(slots) < 2:
            return
        self._tab, self._container = tab, container
        self._slots, self._source, self._target = slots, source, source
        tab.raise_()

    def _retarget(self, target: int) -> None:
        self._target = target
        source = self._source
        width = self._slots[source][1].width() + max(0, self._container.layout().spacing())
        for i, (widget, rect) in enumerate(self._slots):
            if i == source or not self._in_container(widget):
                continue
            offset = -width if source < i <= target else width if target <= i < source else 0
            spring = self._springs.get(i)
            if spring is None:
                if not offset:
                    continue
                spring = self._springs[i] = Spring1D(float(rect.x()), response=RESPONSE, eps=0.5)
            spring.retarget(float(rect.x() + offset))
        self._ticker.start()

    def _tick(self, dt: float) -> bool:
        moving = False
        for i, spring in self._springs.items():
            widget, rect = self._slots[i]
            if not self._in_container(widget):
                continue
            spring.step(dt)
            x = round(spring.value)
            if widget.x() != x:
                widget.move(QPoint(x, rect.y()))
            moving = moving or not spring.settled
        return moving

    def _in_container(self, widget: QWidget) -> bool:
        return isValid(widget) and widget.parentWidget() is self._container

    def _clear(self) -> None:
        self._ticker.stop()
        for i, (widget, rect) in enumerate(self._slots):
            if i != self._source and self._in_container(widget) and widget.pos() != rect.topLeft():
                widget.move(rect.topLeft())
        self._tab = self._container = None
        self._slots = []
        self._springs = {}
        self._source = self._target = -1
