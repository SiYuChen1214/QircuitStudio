"""One UI 風格的小控制項：分段按鈕（SegmentedControl）。樣式在 QSS 的 qcsRole="segment"。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget


class SegmentedControl(QWidget):
    """互斥的一排按鈕，例如測量基底 Z／X。value 是被選中那一項的代號。"""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str | None = None) -> None:
        super().__init__()
        self.setObjectName("SegmentedControl")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}
        for i, (key, label) in enumerate(options):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setProperty("qcsRole", "segment")
            position = "first" if i == 0 else "last" if i == len(options) - 1 else "middle"
            button.setProperty("qcsSegment", position)
            button.clicked.connect(lambda _c=False, k=key: self.changed.emit(k))
            self._group.addButton(button)
            layout.addWidget(button)
            self._buttons[key] = button
        if value is not None:
            self.set_value(value)

    @property
    def value(self) -> str | None:
        for key, button in self._buttons.items():
            if button.isChecked():
                return key
        return None

    def set_value(self, value: str) -> None:
        if value in self._buttons:
            self._buttons[value].setChecked(True)

    def clear_value(self) -> None:
        """都不選（例如目前的工作區不是三個內建模式之一）。互斥群組沒辦法直接取消勾選，要暫時放寬。"""
        self._group.setExclusive(False)
        for button in self._buttons.values():
            button.setChecked(False)
        self._group.setExclusive(True)

    def set_options_enabled(self, enabled: dict[str, bool]) -> None:
        for key, ok in enabled.items():
            if key in self._buttons:
                self._buttons[key].setEnabled(ok)
