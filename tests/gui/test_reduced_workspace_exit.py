"""減少動態：離開的面板也只能淡出，不往視窗外滑動。"""

from PySide6.QtCore import QRect
from PySide6.QtGui import QPixmap

from qcs.gui.motion import Profile, _Sprite


def test_reduced_motion_departing_workspace_panel_fades_in_place(qapp):
    rect = QRect(8, 123, 290, 373)
    sprite = _Sprite(QPixmap(rect.size()), rect)
    reduced = Profile(full=False, blur=False, damping=1.0, response=0.3)
    sprite.start(reduced, rect, exit_to=rect.translated(-320, 0))
    sprite.step(1 / 60, 1 / 60)
    assert 0 < sprite.opacity < 1
    assert sprite.rect == rect
