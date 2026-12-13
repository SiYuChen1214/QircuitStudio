"""只為結構相同的單視窗工作區取出可就地還原的資料。其他格式仍由 QtAds 還原。"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter

# 內建版面只有約 2 KiB。只在小型、已知的 qCompress 格式上嘗試快速路徑。
_MAX_XML = 256 * 1024
_MAX_SIZE = 16_777_215  # QWidget 的單邊尺寸上限


@dataclass(frozen=True)
class DockLayout:
    structure: bytes
    opened: frozenset[str]
    selected: tuple[str, ...]
    focused: str | None
    sizes: tuple[tuple[str, tuple[int, ...]], ...]


def _layout(state: bytes) -> DockLayout | None:
    """拆出可變欄位。其餘 XML 保留作完整比對，含分割方向、分頁順序、旗標和面板識別碼。"""
    length = int.from_bytes(state[:4], "big")
    if not 0 < length <= _MAX_XML:
        return None
    decoder = zlib.decompressobj()
    xml = decoder.decompress(state[4:], length + 1)
    if len(xml) != length or not decoder.eof or decoder.unused_data or b"<!" in xml or b"\0" in xml:
        return None
    root = ET.fromstring(xml.decode("utf-8"))
    if (
        root.tag != "QtAdvancedDockingSystem"
        or root.get("Version") != "1"
        or root.get("Containers") != "1"
        or len(root) != 1
        or root[0].tag != "Container"
        or root[0].get("Floating") != "0"
        or len(root[0]) != 1
        or root[0][0].tag != "Splitter"
    ):
        return None
    focused = root.attrib.pop("FocusedDockWidget", None)
    opened, selected = set(), []
    for area in root.iter("Area"):
        current = area.attrib.pop("Current", "")
        visible = set()
        for widget in area:
            closed = widget.attrib.pop("Closed", None)
            if widget.tag != "Widget" or closed not in ("0", "1"):
                return None
            if closed == "0":
                visible.add(widget.attrib["Name"])
        if visible:
            if current not in visible:
                return None
            selected.append(current)
            opened.update(visible)
    sizes = []
    for splitter in root.iter("Splitter"):
        element = splitter.find("Sizes")
        if element is None or not element.text:
            return None
        parts = tuple(map(int, element.text.split()))
        if len(parts) != len(splitter) - 1 or any(not 0 <= size <= _MAX_SIZE for size in parts):
            return None
        sizes.append((splitter.attrib["Orientation"], parts))
        element.text = None
    return DockLayout(ET.tostring(root), frozenset(opened), tuple(selected), focused, tuple(sizes))


def matching_layout(current: bytes, target: bytes) -> DockLayout | None:
    """別假設所有版本都沿用相同格式。兩份結構必須完全相符才修改現有元件。"""
    try:
        desired = _layout(target)
        live = _layout(current) if desired is not None else None
    except (ET.ParseError, ValueError, KeyError, LookupError, zlib.error, RecursionError):
        return None
    if desired is None or live is None or desired.structure != live.structure:
        return None
    return desired


def splitters_for(root: QSplitter, layout: DockLayout) -> list[QSplitter] | None:
    """依 QtAds 寫檔順序（由外而內）核對真正的分隔器。"""
    splitters: list[QSplitter] = []

    def visit(widget) -> None:
        if isinstance(widget, QSplitter):
            splitters.append(widget)
            for i in range(widget.count()):
                visit(widget.widget(i))

    visit(root)
    if len(splitters) != len(layout.sizes):
        return None
    for splitter, (direction, sizes) in zip(splitters, layout.sizes, strict=True):
        orientation = "|" if splitter.orientation() == Qt.Orientation.Horizontal else "-"
        if direction != orientation or splitter.count() != len(sizes):
            return None
    return splitters
