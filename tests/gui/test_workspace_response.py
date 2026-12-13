"""只有完整的工作區過場延長，減少動態仍在原處短淡入淡出。"""

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QPixmap

from qcs.gui import motion

pytestmark = pytest.mark.gui


@pytest.mark.parametrize(("full", "scale"), [(True, 1.56), (False, 1.3)])
def test_only_full_motion_slows_down_without_delaying_the_first_phase(qapp, full, scale):
    rect = QRect(10, 10, 120, 100)
    prof = motion.Profile(
        full=full, blur=False, damping=1.0, response=0.55 / motion.WORKSPACE_PHASES
    )
    old = motion._Sprite(QPixmap(rect.size()), rect)
    old.start(prof, rect, exit_to=rect.translated(-150, 0))
    assert old._springs["x"].response == pytest.approx(prof.response * scale)
    old.step(1 / 60, 1 / 60)
    assert old.opacity < 1.0
    new = motion._Sprite(QPixmap(rect.size()), rect, "new")
    new.start_appear(prof, rect, 40.0, 0.0)
    assert new._springs["x"].response == pytest.approx(prof.response * scale)
    assert new._delays["x"] == pytest.approx(
        prof.response * scale * motion.PHASE_GAP if full else 0
    )
    new.start_morph_in(prof, rect, rect.translated(40, 0))
    assert new._springs["x"].response == pytest.approx(prof.response * scale)
