"""填色只蓋到一部分時，同一行字分兩種顏色畫（分段按鈕、長按確認）。"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QBitmap, QColor, QPainter, QPainterPath, QRegion


def draw_two_tone_text(
    p: QPainter, rect: QRectF, text: str, fill: QPainterPath, on_fill: QColor, plain: QColor
) -> None:
    """文字置中畫在 rect 裡：fill 蓋到的部分用 on_fill，其餘用 plain。

    兩種顏色各自裁切，不能先畫一整行再把另一種顏色疊上去：字緣是半透明的，底下那層會透出來，
    變成一圈雜色邊；兩種顏色相同時，字會變粗。

    也不能直接用 fill 裁切：邊緣只蓋到一部分的像素，Qt 照樣把字畫滿，兩種顏色又在交界疊在一起。
    只關掉抗鋸齒不夠，畫面有縮放時還是會疊。所以改用整數個實際像素的區域，每個像素只屬於一邊。"""
    if not fill.intersects(rect):
        p.setPen(plain)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        return
    world, to_device = p.transform(), p.deviceTransform()
    area = to_device.mapRect(rect).toAlignedRect()
    inside = _pixels_in(to_device.map(fill), area)
    for region, color in ((QRegion(area).subtracted(inside), plain), (inside, on_fill)):
        p.save()
        p.setTransform(to_device.inverted()[0], True)  # 之後的座標就是實際像素
        p.setClipRegion(region, Qt.ClipOperation.IntersectClip)
        p.setTransform(world)
        p.setPen(color)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()


def _pixels_in(shape: QPainterPath, area: QRect) -> QRegion:
    """area 裡中心落在 shape 裡面的像素。

    不用 QRegion(多邊形)：它先把頂點四捨五入，圓角的弧線會偏掉將近一個像素。"""
    mask = QBitmap(area.size())
    mask.clear()
    p = QPainter(mask)
    p.translate(-area.topLeft())
    p.fillPath(shape, Qt.GlobalColor.color1)
    p.end()
    return QRegion(mask).translated(area.topLeft())
