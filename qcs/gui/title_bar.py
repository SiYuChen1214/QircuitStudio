"""自製標題列：選單放在原本標題文字的位置，右邊是最小化／放大／關閉。

視窗改成無邊框後，系統不再幫忙畫標題列、也不會處理拖曳與縮放，這個檔案把這幾件事補回來：
- 在標題列空白處按住拖曳＝移動視窗（交給系統處理，所以貼齊螢幕邊緣、Win+方向鍵都照常）；
- 雙擊空白處＝放大／還原；
- 視窗邊緣 6 px 內按住拖曳＝縮放（也交給系統）。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QThread
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenuBar, QToolButton, QWidget

from qcs.gui.app_events import listen_app_events
from qcs.gui.metrics import control_height, space
from qcs.gui.widgets.focus_ring import FocusRingToolButton

EDGE = 6  # 視窗邊緣多少像素內算「縮放區」


class TitleBar(QWidget):
    def __init__(self, window: QWidget, menubar: QMenuBar) -> None:
        super().__init__()
        self.setObjectName("TitleBar")
        self._window = window
        row = QHBoxLayout(self)
        row.setContentsMargins(
            space(None, 2), 2, space(None, 1), 0
        )  # 上面 2（原本 4），配合選單列：標題列高度從 44 縮到約 32
        row.setSpacing(0)
        menubar.setParent(self)
        row.addWidget(menubar)
        # 命令改由功能區（Ribbon）的分頁提供；選單列仍會建好（命令與快捷鍵的來源），但不再顯示
        menubar.hide()
        self.title = QLabel()  # 檔名與未存檔標記（標題列不再顯示它；檔名在工作列的視窗標題）
        self.title.hide()
        self.title.setObjectName("TitleText")
        self.title.setProperty("qcsRole", "muted")
        row.addWidget(self.title, 1, Qt.AlignmentFlag.AlignCenter)
        self.buttons: dict[str, QToolButton] = {}
        for key, text, handler in (
            ("min", "—", window.showMinimized),
            ("max", "▢", self.toggle_maximized),
            ("close", "✕", window.close),
        ):
            button = FocusRingToolButton()
            button.setObjectName("TitleButton")
            button.setProperty("qcsTitleButton", key)
            button.setText(text)
            button.setFixedHeight(control_height(None, "md"))
            button.clicked.connect(lambda _checked=False, h=handler: h())
            row.addWidget(button)
            self.buttons[key] = button

    def set_title(self, text: str) -> None:
        self.title.setText(text)

    def toggle_maximized(self) -> None:
        # 無邊框視窗用自己的「填滿」：系統的最大化會蓋住整個螢幕，連自動隱藏的工作列
        # 也叫不出來（滑鼠移到螢幕最底下沒有東西可以觸發）。自己填滿會在最底下留 1 px。
        window = self._window
        if hasattr(window, "toggle_fill"):
            window.toggle_fill()
        elif window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    # 空白處拖曳／雙擊（按在選單或按鈕上時，事件由它們自己處理，不會到這裡）
    def mousePressEvent(self, event) -> None:
        handle = self._window.windowHandle()
        if event.button() == Qt.MouseButton.LeftButton and handle is not None:
            handle.startSystemMove()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
        super().mouseDoubleClickEvent(event)


class EdgeResizer(QObject):
    """無邊框視窗的邊緣縮放：滑鼠靠近邊緣時換游標，按下就請系統開始縮放。"""

    _KINDS = (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress)

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._cursor_set = False
        listen_app_events(self, self._KINDS)

    def _edges(self, p) -> Qt.Edge:
        w = self._window
        if w.isMaximized() or w.isFullScreen() or not w.isVisible() or getattr(w, "filled", False):
            return Qt.Edge(0)
        r = w.frameGeometry()
        if not r.adjusted(-2, -2, 2, 2).contains(p):
            return Qt.Edge(0)
        edges = Qt.Edge(0)
        if p.x() - r.left() <= EDGE:
            edges |= Qt.Edge.LeftEdge
        if r.right() - p.x() <= EDGE:
            edges |= Qt.Edge.RightEdge
        if p.y() - r.top() <= EDGE:
            edges |= Qt.Edge.TopEdge
        if r.bottom() - p.y() <= EDGE:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor(edges: Qt.Edge) -> Qt.CursorShape:
        left, right = bool(edges & Qt.Edge.LeftEdge), bool(edges & Qt.Edge.RightEdge)
        top, bottom = bool(edges & Qt.Edge.TopEdge), bool(edges & Qt.Edge.BottomEdge)
        if (left or right) and (top or bottom):
            same_diagonal = (left and top) or (right and bottom)
            return (
                Qt.CursorShape.SizeFDiagCursor if same_diagonal else Qt.CursorShape.SizeBDiagCursor
            )
        return Qt.CursorShape.SizeHorCursor if (left or right) else Qt.CursorShape.SizeVerCursor

    def eventFilter(self, obj, event) -> bool:
        # QApplication 層級的過濾器會在「收到事件的執行緒」裡被呼叫：背景執行緒物件收到事件時
        # 不能碰 Qt 元件（會 access violation），只處理主執行緒的事件
        if not QThread.isMainThread():
            return False
        kind = event.type()
        if kind not in self._KINDS:
            return False
        if not isinstance(obj, QWidget) or obj.window() is not self._window:
            return False
        edges = self._edges(event.globalPosition().toPoint())
        if kind == QEvent.Type.MouseMove:
            if edges and not self._cursor_set:
                QGuiApplication.setOverrideCursor(self._cursor(edges))
                self._cursor_set = True
            elif edges:
                QGuiApplication.changeOverrideCursor(self._cursor(edges))
            elif self._cursor_set:
                QGuiApplication.restoreOverrideCursor()
                self._cursor_set = False
            return False
        if edges and event.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None:
                handle.startSystemResize(edges)
                return True
        return False
