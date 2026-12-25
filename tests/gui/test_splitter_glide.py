"""畫布最大化、程式碼展開：面板高度用彈簧滑過去，不是直接跳（動態「開」）；其他動態設定直接到位。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QSplitter, QWidget

from qcs.gui.docking.splitter_glide import SplitterGlide

pytestmark = pytest.mark.gui


def make_splitter(qtbot) -> QSplitter:
    splitter = QSplitter(Qt.Orientation.Vertical)
    for _ in range(2):
        splitter.addWidget(QWidget())
    qtbot.addWidget(splitter)
    splitter.resize(200, 400)
    splitter.show()
    splitter.setSizes([300, 100])
    return splitter


def motion(gui, mode: str) -> None:
    gui.ctx.settings.set("appearance.motion", mode)


def near(actual: list[int], expected: list[int], tol: int = 8) -> bool:
    """QSplitter 的總長度要扣掉分隔線的寬度，所以各區塊的大小和要求的會差幾個像素。"""
    return all(abs(a - b) <= tol for a, b in zip(actual, expected, strict=True))


def settle(docking, qtbot, probe=None) -> list[float]:
    """等所有分割器的滑動結束；動畫每畫一格就量一次 probe()，回傳量到的值（看有沒有中間的畫面）。

    在每一格動畫之後量，而不是在 waitUntil 每次輪詢時量：機器忙的時候（例如 CI 平行跑測試），
    兩次輪詢之間可能已經跑過好幾格，只在輪詢時量會錯過中間的畫面。"""
    seen: list[float] = []
    glides = list(docking.__dict__.get("_glides", {}).values())

    def record(_t: float) -> None:
        seen.append(probe())

    if probe is not None:
        for glide in glides:  # 接在 SplitterGlide._apply 之後，量到的是這一格設定好的大小
            glide._spring.changed.connect(record)
    try:
        qtbot.waitUntil(lambda: not any(g.gliding() for g in glides), timeout=5000)
    finally:
        if probe is not None:
            for glide in glides:
                glide._spring.changed.disconnect(record)
    return seen


def test_it_glides_and_ends_at_the_target_when_motion_is_on(gui, qtbot) -> None:
    motion(gui, "on")
    splitter = make_splitter(qtbot)
    glide = SplitterGlide(gui.ctx, splitter)
    glide.to([100, 300])
    assert glide.gliding()
    qtbot.waitUntil(lambda: not glide.gliding(), timeout=4000)
    assert near(splitter.sizes(), [100, 300])


def test_the_first_frames_are_between_start_and_target(gui, qtbot) -> None:
    motion(gui, "on")
    splitter = make_splitter(qtbot)
    start = splitter.sizes()[0]
    glide = SplitterGlide(gui.ctx, splitter)
    # 每畫一格就記下大小，而不是固定等 60 ms 再看一次：機器忙的時候（CI 平行跑測試），
    # 60 ms 內可能一格都還沒畫，量到的還是起點
    frames: list[int] = []
    glide._spring.changed.connect(lambda _t: frames.append(splitter.sizes()[0]))
    glide.to([100, 300])
    qtbot.waitUntil(lambda: not glide.gliding(), timeout=4000)
    # 有在路上的畫面（不是直接跳到終點，也不是停在起點）
    assert any(110 < size < start - 10 for size in frames), frames


def test_a_target_beyond_the_minimum_size_does_not_hit_a_wall(gui, qtbot) -> None:
    """要求的大小超過另一塊的最小高度時，以到得了的大小當終點。不然邊界會在最快的時候突然停住：
    1280×720 按「畫布最大化」0.18 秒就到，還原卻要 0.42 秒。"""
    motion(gui, "on")
    splitter = make_splitter(qtbot)
    splitter.widget(1).setMinimumHeight(60)
    start, total = splitter.sizes()[0], sum(splitter.sizes())
    glide = SplitterGlide(gui.ctx, splitter)
    frames: list[tuple[float, int]] = []
    glide._spring.changed.connect(lambda t: frames.append((t, splitter.sizes()[0])))
    glide.to([total - 10, 10])
    qtbot.waitUntil(lambda: not glide.gliding(), timeout=4000)
    final = splitter.sizes()[0]
    assert splitter.sizes()[1] == 60
    # 每一格的大小都要跟著彈簧走，不能提早到終點
    assert [f for f in frames if abs(f[1] - (start + (final - start) * f[0])) > 3] == []


def test_motion_off_or_reduced_sets_the_sizes_at_once(gui, qtbot) -> None:
    for mode in ("off", "reduced"):
        motion(gui, mode)
        splitter = make_splitter(qtbot)
        glide = SplitterGlide(gui.ctx, splitter)
        glide.to([120, 280])
        assert near(splitter.sizes(), [120, 280]) and not glide.gliding()


def test_interrupting_continues_from_where_it_is(gui, qtbot) -> None:
    motion(gui, "on")
    splitter = make_splitter(qtbot)
    glide = SplitterGlide(gui.ctx, splitter)
    glide.to([100, 300])
    qtbot.wait(70)
    mid = splitter.sizes()[0]
    glide.to([300, 100])  # 還沒滑完又按一次：從現在的位置往回走
    qtbot.wait(5)
    now = splitter.sizes()[0]
    assert abs(now - mid) < 60  # 沒有跳回起點或終點
    qtbot.waitUntil(lambda: not glide.gliding(), timeout=4000)
    assert near(splitter.sizes(), [300, 100])


def test_a_deleted_splitter_does_not_raise(gui, qtbot) -> None:
    motion(gui, "on")
    splitter = make_splitter(qtbot)
    glide = SplitterGlide(gui.ctx, splitter)
    glide.to([100, 300])
    splitter.deleteLater()
    QApplication.sendPostedEvents(None, 52)  # DeferredDelete
    qtbot.wait(150)  # 計時器到了不會出錯、不會無窮遞迴
    assert not glide.gliding()


def test_canvas_maximize_glides_and_restores_in_the_real_layout(gui, qtbot) -> None:
    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    docking = gui.window.docking
    motion(gui, "on")
    before = docking.canvas_ratio()
    docking.toggle_canvas_maximized()
    seen = settle(docking, qtbot, docking.canvas_ratio)
    final = docking.canvas_ratio()
    assert before + 0.05 < final  # 畫布真的變大了（結果區有最小高度，不一定到 94%）
    assert any(before + 0.01 < r < final - 0.01 for r in seen), seen  # 中間有過渡的畫面
    docking.toggle_canvas_maximized()  # 還原
    settle(docking, qtbot)
    assert abs(docking.canvas_ratio() - before) < 0.02


def test_code_expand_glides_and_restores(gui, qtbot) -> None:
    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    docking = gui.window.docking
    motion(gui, "on")
    area = docking.docks["code.view"].dockAreaWidget()
    splitter = area.parentWidget()
    while splitter is not None and not isinstance(splitter, QSplitter):
        splitter = splitter.parentWidget()
    index = splitter.indexOf(area)
    before = splitter.sizes()[index]
    assert docking.toggle_panel_maximized("code.view")
    seen = settle(docking, qtbot, lambda: splitter.sizes()[index])
    big = splitter.sizes()[index]
    assert big > before * 1.3
    assert any(before + 4 < v < big - 4 for v in seen), seen  # 中間有過渡的畫面
    assert docking.toggle_panel_maximized("code.view")  # 再按一次：還原
    settle(docking, qtbot)
    assert abs(splitter.sizes()[index] - before) < 6


def test_with_motion_off_the_commands_still_jump_straight_there(gui, qtbot) -> None:
    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    docking = gui.window.docking
    motion(gui, "off")
    before = docking.canvas_ratio()
    docking.toggle_canvas_maximized()
    assert docking.canvas_ratio() > before + 0.05  # 馬上就到，不用等
    assert not any(g.gliding() for g in docking.__dict__.get("_glides", {}).values())


def test_code_expand_also_widens_its_column(gui, qtbot) -> None:
    """展開程式碼：連所在的欄一起撐寬（長行不會被截在窄欄），再按一次欄寬還原。"""
    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    docking = gui.window.docking
    motion(gui, "off")
    area = docking.docks["code.view"].dockAreaWidget()
    before = area.width()
    assert docking.toggle_panel_maximized("code.view")
    QApplication.processEvents()
    assert area.width() > before * 1.8
    assert docking.toggle_panel_maximized("code.view")
    QApplication.processEvents()
    assert abs(area.width() - before) < 8


def test_tabs_menu_button_is_not_collapsed_by_the_stylesheet(gui, qtbot) -> None:
    """結果區的常駐選單不能被標題列的通用樣式壓成 0 寬。"""
    import PySide6QtAds as QtAds

    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    area = gui.window.docking.docks["results.histogram"].dockAreaWidget()
    button = next(
        b for b in area.findChildren(QtAds.CTitleBarButton) if b.objectName() == "tabsMenuButton"
    )
    qtbot.wait(300)
    assert button.width() >= 20
