"""原生下拉選單的圓角與整列定位；不接管鍵盤或滑鼠選取。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, Qt
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QWidget

from qcs.gui.metrics import space


def _default_list(box: QComboBox):
    """外掛的可編輯欄位、自訂檢視和繪製器保留原行為。"""
    if box.isEditable() or box.property("qcsRoundedChoice") is False:
        return
    view = box.view()
    delegate = view.itemDelegate()
    if (
        not view.inherits("QComboBoxListView")
        or not delegate
        or not (delegate.inherits("QComboMenuDelegate") or delegate.inherits("QComboBoxDelegate"))
    ):
        return
    return view


def prepare_choice(box: QComboBox) -> None:
    """在第一次彈出前讓最外層視窗透明，否則圓角外仍會露出方框。"""
    view = _default_list(box)
    if view is None:
        return
    popup = view.window()
    if not popup.inherits("QComboBoxPrivateContainer"):
        return
    box.setProperty("qcsRoundedChoice", True)
    popup.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
    popup.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
    popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
    view.setUniformItemSizes(True)


class _IgnoreStyleChange(QObject):
    def eventFilter(self, _obj: QObject, event: QEvent) -> bool:
        return event.type() == QEvent.Type.StyleChange


@contextmanager
def popup_delegates_kept(app: QApplication) -> Iterator[None]:
    """卸下舊樣式表的期間，原生下拉選單先不處理樣式變更。

    沒有樣式表的那一刻，Qt 會把清單的繪製器換成選單用的，套上新樣式又換回來。換下來的舊繪製器
    要等下拉選單銷毀才會刪，換越多次主題就積越多。套新樣式時一定會再通知一次，所以可以略過這次。
    可編輯欄位與外掛自訂的檢視、繪製器不受影響。
    """
    ignore = _IgnoreStyleChange()
    boxes = [
        box
        for box in app.allWidgets()
        if isinstance(box, QComboBox)
        and box.property("qcsRoundedChoice")
        and _default_list(box) is not None
    ]
    for box in boxes:
        box.installEventFilter(ignore)
    try:
        yield
    finally:
        for box in boxes:
            box.removeEventFilter(ignore)


def position_choice(popup: QWidget, ctx) -> None:
    box = popup.parentWidget()
    if not isinstance(box, QComboBox) or not box.property("qcsRoundedChoice"):
        return
    view = _default_list(box)
    if view is None or view.window() is not popup:
        return
    # 有些選單在 QSS 套用前就建好了，Qt 仍用選單的繪製器和上下捲動箭頭。
    # 只對這種情況請 Qt 重讀 combobox-popup，保留原生點選和鍵盤處理。
    if view.itemDelegate().inherits("QComboMenuDelegate"):
        QCoreApplication.sendEvent(box, QEvent(QEvent.Type.StyleChange))
    view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    view.doItemsLayout()
    screen = QApplication.screenAt(box.mapToGlobal(box.rect().center())) or box.screen()
    area = screen.availableGeometry()
    pos = box.mapToGlobal(QPoint())
    gap = space(ctx, 1)
    below = pos.y() + box.height() + gap
    above = pos.y() - gap
    frame = view.frameWidth() * 2
    row = view.visualRect(box.model().index(0, box.modelColumn(), box.rootModelIndex())).height()
    if row <= 0:
        return
    # 先以整個螢幕工作區決定完整列數，不能用 maxVisibleItems 的預設 10 列。
    count = max(1, min(box.count(), (area.height() - frame) // row))
    height = count * row + frame
    bar = view.verticalScrollBar().sizeHint().width() if count < box.count() else 0
    width = min(
        area.width(), max(box.width(), view.sizeHintForColumn(box.modelColumn()) + frame + bar)
    )
    # 上下都容不下時才覆蓋欄位；仍要避開工作列和其他螢幕。
    if below + height <= area.bottom() + 1:
        y = below
    elif above - height >= area.top():
        y = above - height
    elif above - area.top() >= area.bottom() + 1 - below:
        y = area.top()
    else:
        y = area.bottom() + 1 - height
    x = max(area.left(), min(pos.x(), area.right() - width + 1))
    popup.setGeometry(x, y, width, height)
    if view.currentIndex().isValid():
        view.scrollTo(view.currentIndex())
    else:
        view.scrollToTop()  # 後端清單重新載入，尚未選取時不要沿用舊捲動位置。
