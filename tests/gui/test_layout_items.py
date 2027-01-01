"""從版面拿掉的項目要刪掉（issue #73）。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import shiboken6
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from qcs.gui.widgets.flow_layout import FlowLayout
from qcs.gui.widgets.layouts import discard_item

pytestmark = pytest.mark.gui
GUI = Path(__file__).resolve().parents[2] / "qcs" / "gui"


@pytest.mark.parametrize("make", [QVBoxLayout, QGridLayout, FlowLayout])
def test_discarding_deletes_the_item_but_not_the_widget(qtbot, monkeypatch, make) -> None:
    host = QWidget()
    qtbot.addWidget(host)
    layout = make(host)
    label = QLabel("x")
    layout.addWidget(label, 0, 0) if make is QGridLayout else layout.addWidget(label)
    deleted: list[object] = []
    delete = shiboken6.delete
    monkeypatch.setattr(shiboken6, "delete", lambda item: deleted.append(item) or delete(item))

    assert discard_item(layout, 0) is label

    assert layout.count() == 0
    assert len(deleted) == 1 and not shiboken6.isValid(deleted[0])
    assert shiboken6.isValid(label)


def test_nothing_in_the_gui_takes_a_layout_item_without_deleting_it() -> None:
    allowed = {"flow_layout.py", "layouts.py"}
    found = [
        path.name
        for path in GUI.rglob("*.py")
        if path.name not in allowed and re.search(r"\.takeAt\(", path.read_text(encoding="utf-8"))
    ]
    assert not found
