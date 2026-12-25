"""填色只蓋到一部分時，同一行字分兩種顏色畫（分段按鈕、長按確認）。"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath


def draw_two_tone_text(
    p: QPainter, rect: QRectF, text: str, fill: QPainterPath, on_fill: QColor, plain: QColor
) -> None:
    """文字置中畫在 rect 裡：fill 蓋到的部分用 on_fill，其餘用 plain。

    兩種顏色各自裁切，不能先畫一整行再把另一種顏色疊上去：字緣是半透明的，底下那層會透出來，
    變成一圈雜色邊；兩種顏色相同時，字會變粗。"""
    if not fill.intersects(rect):
        p.setPen(plain)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        return
    rest = QPainterPath()  # 預設是奇偶填色：重疊的部分會挖空，剩下的剛好是 fill 以外
    rest.addRect(rect)
    rest.addPath(fill)
    for clip, color in ((rest, plain), (fill, on_fill)):
        p.save()
        p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        p.setPen(color)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()
