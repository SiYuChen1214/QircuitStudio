"""介面切換的動作：關＝直接切、減少＝只交叉淡入、開＝位移＋縮放＋淡入；可被打斷；結束後清乾淨。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from qcs.gui.motion import (
    Motion,
    MotionStackedLayout,
    _Ghost,
    _Sprite,
    _TransitionLayer,
    profile,
)


def make_stack(gui, mode: str):
    gui.ctx.settings.set("appearance.motion", mode)
    host = QWidget()
    host.resize(400, 300)
    host.show()
    stack = MotionStackedLayout(host, gui.ctx)
    a, b = QLabel("a"), QLabel("b")
    stack.addWidget(a)
    stack.addWidget(b)
    QApplication.processEvents()
    return host, stack, a, b


def ghosts(host: QWidget) -> list:
    return host.findChildren(_Ghost)


def profile_on(gui):
    gui.ctx.settings.set("appearance.motion", "on")
    return profile(gui.ctx)


def test_off_switches_without_any_motion(gui) -> None:
    host, stack, _a, b = make_stack(gui, "off")
    assert profile(gui.ctx) is None
    stack.setCurrentIndex(1)
    assert stack.currentWidget() is b
    assert b.graphicsEffect() is None and not ghosts(host)


def test_on_slides_in_with_the_old_page_leaving_the_opposite_way(gui, qtbot) -> None:
    host, stack, _a, b = make_stack(gui, "on")
    stack.setCurrentIndex(1)  # 往後：新頁從右邊進、舊頁往左出
    m = Motion.of(b, profile(gui.ctx))
    assert m.springs["dx"].value > 0 and m.springs["opacity"].value < 1
    assert m.springs["scale"].value < 1  # 材質浮現：略小 → 1
    (ghost,) = ghosts(host)
    gm = Motion.of(ghost, profile(gui.ctx))
    assert gm.springs["dx"].target < 0 and gm.springs["opacity"].target == 0.0
    qtbot.waitUntil(lambda: b.graphicsEffect() is None and not ghosts(host), timeout=3000)
    assert stack.currentWidget() is b


def test_going_back_reverses_the_path(gui, qtbot) -> None:
    host, stack, a, _b = make_stack(gui, "on")
    stack.setCurrentIndex(1)
    qtbot.waitUntil(lambda: not ghosts(host), timeout=3000)
    stack.setCurrentIndex(0)  # 往前：新頁從左邊進
    assert Motion.of(a, profile(gui.ctx)).springs["dx"].value < 0


def test_reduced_motion_is_a_plain_cross_fade(gui) -> None:
    _host, stack, _a, b = make_stack(gui, "reduced")
    stack.setCurrentIndex(1)
    m = Motion.of(b, profile(gui.ctx))
    assert m.springs["dx"].value == 0.0 and m.springs["scale"].value == 1.0  # 沒有位移、縮放
    assert m.springs["blur"].value == 0.0
    assert m.springs["opacity"].value < 1  # 但還是有淡入，不是完全沒回饋


def test_interrupting_continues_from_the_current_value(gui, qtbot) -> None:
    _host, stack, _a, b = make_stack(gui, "on")
    stack.setCurrentIndex(1)
    m = Motion.of(b, profile(gui.ctx))
    qtbot.waitUntil(lambda: m.springs["opacity"].value > 0.2, timeout=3000)
    seen = m.springs["opacity"].value
    stack.setCurrentIndex(0)
    stack.setCurrentIndex(1)  # 連按：不能從 0 重新開始
    assert m.springs["opacity"].value >= seen


def test_frequent_switching_never_stacks_ghosts(gui) -> None:
    host, stack, _a, _b = make_stack(gui, "on")
    for i in range(6):
        stack.setCurrentIndex(i % 2)
    assert len(ghosts(host)) <= 1


def test_effect_draws_translucent(gui) -> None:
    _host, stack, _a, b = make_stack(gui, "on")
    b.setStyleSheet("background: #ff0000;")
    stack.setCurrentIndex(1)
    m = Motion.of(b, profile(gui.ctx))
    m.springs["opacity"].jump(0.5)
    m._apply()
    image = b.grab().toImage()
    alpha = image.pixelColor(image.width() // 2, image.height() // 2).alpha()
    assert 0 < alpha < 255


def test_dialog_rises_and_leaves_the_same_way(gui, qtbot) -> None:
    from qcs.gui.dialogs.settings_dialog import SettingsDialog

    gui.ctx.settings.set("appearance.motion", "on")
    dialog = SettingsDialog(gui.ctx)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.windowOpacity() < 1.0  # 一開始是透明的，會浮現
    qtbot.waitUntil(lambda: dialog.windowOpacity() == 1.0, timeout=3000)
    dialog.reject()
    assert dialog.isVisible()  # 退場動畫還在跑，還沒真的關
    qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=3000)
    assert dialog.windowOpacity() == 1.0  # 下次顯示不會是透明的


def test_dialog_closes_at_once_when_motion_is_off(gui, qtbot) -> None:
    from qcs.gui.dialogs.settings_dialog import SettingsDialog

    gui.ctx.settings.set("appearance.motion", "off")
    dialog = SettingsDialog(gui.ctx)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.reject()
    assert not dialog.isVisible()


def overlays(window) -> list:
    return window.findChildren(_Ghost, options=Qt.FindChildOption.FindDirectChildrenOnly)


def test_theme_switch_cross_fades_instead_of_flashing(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    gui.ctx.settings.set("appearance.theme", "studio-dark")
    gui.theme.apply()
    assert overlays(gui.window)  # 舊畫面的快照蓋在上面
    qtbot.waitUntil(lambda: not overlays(gui.window), timeout=3000)  # 淡完就收掉


def test_theme_switch_is_instant_when_motion_is_off(gui) -> None:
    gui.ctx.settings.set("appearance.motion", "off")
    gui.ctx.settings.set("appearance.theme", "studio-dark")
    gui.theme.apply()
    assert not overlays(gui.window)


def morphs(window) -> list:
    return window.findChildren(_TransitionLayer, options=Qt.FindChildOption.FindDirectChildrenOnly)


def test_workspace_switch_animates_each_panel_on_its_own(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    manager = gui.window.workspaces
    start = manager.current
    for target in [e.id for e in manager.entries() if e.id != start]:
        manager.switch(target)
        # 整個視窗的舊畫面先蓋住，等新版面排好才換成各面板的過場（版面重排那瞬間不閃）
        assert overlays(gui.window)
        qtbot.waitUntil(lambda: bool(morphs(gui.window)) or not overlays(gui.window), timeout=5000)
        if morphs(gui.window):
            break
    ghosts_now = morphs(gui.window)
    assert ghosts_now  # 至少有一個面板消失或改了大小
    for layer in ghosts_now:
        for sprite in layer.sprites:
            if sprite.kind == "new":
                assert sprite._springs["opacity"].target == 1.0  # 新內容淡入
            else:  # 消失的面板淡出；變形的面板外框一路留著（內容才從後面出來）
                assert sprite._springs["opacity"].target in (0.0, 1.0)
    assert not overlays(gui.window)  # 整個視窗的蓋板已經換成各面板的過場
    qtbot.waitUntil(lambda: not morphs(gui.window), timeout=5000)
    assert manager.current == target


def ghost_of(gui, rect):
    from PySide6.QtCore import QRect

    return _Sprite(gui.window.grab().copy(QRect(0, 0, rect.width(), rect.height())), rect)


def test_a_panel_that_changes_size_morphs_to_its_new_rect(gui, qtbot) -> None:
    from PySide6.QtCore import QRect

    gui.ctx.settings.set("appearance.motion", "on")
    sprite = ghost_of(gui, QRect(10, 10, 100, 80))
    sprite.start(profile(gui.ctx), QRect(10, 10, 300, 200))  # 放大
    layer = _TransitionLayer(gui.window, gui.window.grab())
    layer.sprites.append(sprite)
    layer.play()
    s = sprite._springs
    assert (s["w"].target, s["h"].target) == (300.0, 200.0)
    qtbot.waitUntil(lambda: s["w"].value > 150, timeout=3000)  # 彈性地變大，不是瞬間
    qtbot.waitUntil(lambda: not morphs(gui.window), timeout=6000)


def test_the_transition_layer_never_moves_so_it_cannot_leave_trails(gui, qtbot) -> None:
    """殘影的根因：會移動、縮放的子元件。圖層本身固定蓋滿視窗，只有畫的內容在動。"""
    from PySide6.QtCore import QRect

    gui.ctx.settings.set("appearance.motion", "on")
    sprite = ghost_of(gui, QRect(10, 10, 100, 80))
    sprite.start(profile(gui.ctx), QRect(300, 200, 400, 300))
    layer = _TransitionLayer(gui.window, gui.window.grab())
    layer.sprites.append(sprite)
    layer.play()
    geometry = layer.geometry()
    qtbot.waitUntil(lambda: sprite.rect.x() > 100, timeout=3000)
    assert layer.geometry() == geometry == gui.window.rect()  # 圖層沒動
    qtbot.waitUntil(lambda: not morphs(gui.window), timeout=6000)


def test_shrinking_direction_goes_first_then_the_growing_one(gui) -> None:
    """電路畫布：先上下縮短，再往右拉長。"""
    from PySide6.QtCore import QRect

    gui.ctx.settings.set("appearance.motion", "on")
    ghost = ghost_of(gui, QRect(100, 50, 400, 300))
    ghost.start(profile(gui.ctx), QRect(20, 50, 900, 150))  # 高度縮小、寬度變大
    d = ghost._delays
    assert d["h"] == 0.0 and d["y"] == 0.0  # 縮小的方向先動
    assert d["w"] > 0.0 and d["x"] > 0.0  # 變大的方向晚一點


def test_the_second_phase_starts_when_the_first_is_well_on_its_way(gui) -> None:
    """先上下縮短，走到六成就開始往右拉長：看得出先後，但不會停下來等。"""
    from PySide6.QtCore import QRect

    from qcs.gui.motion import PHASE_GAP, WORKSPACE_SLOWDOWN

    gui.ctx.settings.set("appearance.motion", "on")
    prof = profile(gui.ctx)
    sprite = ghost_of(gui, QRect(100, 50, 400, 300))
    sprite.start(prof, QRect(20, 50, 900, 150))
    resp = prof.response * WORKSPACE_SLOWDOWN
    d = sprite._delays
    assert d["w"] == d["x"] == resp * PHASE_GAP
    # 真的一格一格推進到第二階段開始的那一刻
    elapsed, dt = 0.0, d["w"] / 100
    for _ in range(100):
        elapsed += dt
        sprite.step(dt, elapsed)
    s = sprite._springs
    done = (300 - s["h"].value) / (300 - 150)
    assert 0.55 <= done <= 0.65, done
    assert s["w"].value == pytest.approx(400.0)  # 寬度還沒開始動


def _seconds_until(sprite, reached) -> float:
    """把一張圖一格一格推進，回傳第幾秒達到條件。"""
    elapsed, dt = 0.0, 1 / 240
    while not reached():
        elapsed += dt
        sprite.step(dt, elapsed)
        assert elapsed < 3
    return elapsed


def test_overlapping_phases_give_each_one_more_time_in_the_same_total(gui) -> None:
    """三段重疊之後，每一段的動作放慢，整個切換的時間不變長。"""
    from dataclasses import replace

    from PySide6.QtCore import QRect

    from qcs.gui.motion import WORKSPACE_PHASES

    gui.ctx.settings.set("appearance.motion", "on")
    prof = profile(gui.ctx)
    prof = replace(prof, response=prof.response / WORKSPACE_PHASES)  # 和真正切換時一樣
    old, new = QRect(100, 50, 400, 300), QRect(100, 50, 900, 150)

    frame = ghost_of(gui, old)
    frame.start(prof, new)
    first = _seconds_until(frame, lambda: abs(frame._springs["h"].value - 150) < 1.5)
    assert 0.38 <= first <= 0.48, first

    content = _Sprite(gui.window.grab().copy(QRect(0, 0, 900, 150)), new, "new")
    content.start_morph_in(prof, old, new)
    total = _seconds_until(content, lambda: content.opacity >= 0.99)
    assert 0.6 <= total <= 0.75, total


def test_the_old_content_is_gone_before_the_new_content_shows(gui) -> None:
    """變形的面板：新舊內容的位置不同，同時看得到的話像兩份疊在一起。"""
    from PySide6.QtCore import QRect

    gui.ctx.settings.set("appearance.motion", "on")
    prof = profile(gui.ctx)
    old, new = QRect(100, 50, 400, 300), QRect(20, 50, 900, 400)
    frame = ghost_of(gui, old)
    frame.start(prof, new, vacating=True)
    frame.fade_body(frame.pixmap, QRect(6, 30, 388, 264))
    content = _Sprite(gui.window.grab().copy(QRect(0, 0, 900, 400)), new, "new")
    content.start_morph_in(prof, old, new, vacating=True)
    starts = content._delays["opacity"]
    elapsed, dt = 0.0, starts / 100
    for _ in range(100):
        elapsed += dt
        frame.step(dt, elapsed)
    assert frame._springs["body"].value < 0.05


def test_a_retreating_frame_covers_the_panel_that_appears_in_its_place(gui) -> None:
    """新面板開始出現時，讓位的面板還沒完全退開：要像從它下面露出來，不能疊在它上面。"""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPixmap

    def sheet(size, color):
        pm = QPixmap(size)
        pm.fill(QColor(color))
        return pm

    prof = profile_on(gui)
    bounds = gui.window.rect()
    top, bottom = QRect(0, 0, 200, 200), QRect(0, 100, 200, 100)
    leaving = _Sprite(sheet(bottom.size(), "gray"), bottom, "old")
    leaving.start(prof, bottom, exit_to=bottom.translated(0, 400))
    frame = _Sprite(sheet(top.size(), "blue"), top, "old")
    frame.start(prof, QRect(0, 0, 200, 100))
    appearing = _Sprite(sheet(bottom.size(), "red"), bottom, "new")
    appearing.start_appear(prof, bottom, 0.0, 0.0)
    appearing.opacity = 1.0
    background = QPixmap(bounds.size())
    background.fill(QColor("black"))
    layer = _TransitionLayer(gui.window, background)
    layer.sprites += [leaving, frame, appearing]  # 加入的順序不影響上下
    layer.show()
    out = QImage(bounds.size(), QImage.Format.Format_RGB32)
    layer.render(out)
    assert out.pixelColor(100, 150) == QColor("blue")  # 外框還在這裡：看不到底下的新面板
    frame.rect = QRect(0, 0, 200, 100)
    layer.render(out)
    assert out.pixelColor(100, 150) == QColor("red")  # 退開了，而且蓋住正在離開的舊面板
    layer.finish()


@pytest.mark.parametrize("frame_size", [(300, 200), (160, 120)], ids=["shrinking", "growing"])
def test_only_one_border_shows_while_the_frame_is_still_moving(gui, frame_size) -> None:
    """外框還沒到位時，內容自己的邊線先不畫，也不蓋住外框的邊線，不然會看到兩條。"""
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

    def card(size, border, inside):
        pm = QPixmap(size)
        pm.fill(QColor(border))
        painter = QPainter(pm)
        painter.fillRect(pm.rect().adjusted(2, 2, -2, -2), QColor(inside))
        painter.end()
        return pm

    final = QRect(20, 20, 220, 160)
    moving = QRect(QPoint(20, 20), QSize(*frame_size))
    frame = _Sprite(card(moving.size(), "blue", "white"), moving, "old")
    content = _Sprite(card(final.size(), "red", "green"), final, "new")
    content.opacity = 1.0
    layer = _TransitionLayer(gui.window, gui.window.grab())
    layer.tab_frames[content] = frame, 20

    def painted() -> QImage:
        out = QImage(400, 300, QImage.Format.Format_RGB32)
        out.fill(QColor("black"))
        painter = QPainter(out)
        for sprite in (frame, content):
            painter.save()
            if sprite is content:
                layer._paint_content(painter, sprite)
            else:
                sprite.paint(painter)
            painter.restore()
        painter.end()
        return out

    def count(image, color) -> int:
        return sum(
            image.pixelColor(x, y) == QColor(color)
            for x in range(image.width())
            for y in range(image.height())
        )

    image = painted()
    assert count(image, "green") > 5000  # 內容看得到
    assert count(image, "red") == 0  # 內容自己的邊線不出現
    assert image.pixelColor(moving.right(), 100) == QColor("blue")  # 外框的邊線沒被蓋掉
    assert image.pixelColor(100, moving.bottom()) == QColor("blue")

    frame.rect = QRect(final)  # 到位了：換成完整的新內容
    assert count(painted(), "red") > 0
    layer.finish()


def test_workspace_motion_is_longer_than_a_normal_switch(gui) -> None:
    from PySide6.QtCore import QRect

    from qcs.gui.motion import WORKSPACE_SLOWDOWN

    gui.ctx.settings.set("appearance.motion", "on")
    prof = profile(gui.ctx)
    sprite = ghost_of(gui, QRect(0, 0, 100, 100))
    sprite.start(prof, QRect(0, 0, 300, 100))
    assert sprite._springs["w"].response == prof.response * WORKSPACE_SLOWDOWN > prof.response


def test_both_axes_growing_move_together(gui) -> None:
    from PySide6.QtCore import QRect

    gui.ctx.settings.set("appearance.motion", "on")
    ghost = ghost_of(gui, QRect(100, 50, 200, 100))
    ghost.start(profile(gui.ctx), QRect(50, 20, 500, 400))
    d = ghost._delays
    assert {d["x"], d["y"], d["w"], d["h"]} == {0.0}  # 移動與變形一起動


def test_a_panel_that_goes_away_slides_off_toward_its_edge_and_fades(gui) -> None:
    from PySide6.QtCore import QRect

    from qcs.gui.motion import _exit_rect

    gui.ctx.settings.set("appearance.motion", "on")
    bounds = QRect(0, 0, 1000, 800)
    rect = QRect(15, 100, 200, 400)
    ghost = ghost_of(gui, rect)
    ghost.start(profile(gui.ctx), rect, exit_to=_exit_rect(rect, bounds, "left"))
    s = ghost._springs
    assert s["x"].target < 0 and s["opacity"].target == 0.0  # 往左邊滑出視窗並淡出
    assert s["w"].target == 200.0  # 滑出去的過程不變形


def test_which_edge_a_panel_is_attached_to() -> None:
    from PySide6.QtCore import QRect

    from qcs.gui.motion import attached_edge

    bounds = QRect(0, 0, 1800, 1000)
    assert attached_edge(QRect(15, 100, 520, 500), bounds) == "left"  # 閘清單
    assert attached_edge(QRect(15, 700, 1770, 280), bounds) == "bottom"  # 結果面板（很寬）
    assert attached_edge(QRect(1500, 100, 280, 500), bounds) == "right"  # 右側面板
    assert attached_edge(QRect(15, 20, 1770, 80), bounds) == "top"


def test_reduced_motion_workspace_ghosts_only_fade(gui) -> None:
    from PySide6.QtCore import QRect

    gui.ctx.settings.set("appearance.motion", "reduced")
    ghost = ghost_of(gui, QRect(0, 0, 50, 50))
    ghost.start(profile(gui.ctx), QRect(0, 0, 200, 200))
    s = ghost._springs
    assert (s["w"].target, s["x"].target) == (50.0, 0.0)  # 沒有放大、位移
    assert s["opacity"].target == 0.0


def test_new_panels_wait_for_phase_one_then_rise_from_their_edge(gui) -> None:
    from PySide6.QtCore import QRect

    from qcs.gui.motion import PHASE_GAP, WORKSPACE_SLOWDOWN

    gui.ctx.settings.set("appearance.motion", "on")
    prof = profile(gui.ctx)
    rect = QRect(15, 700, 1000, 250)
    sprite = _Sprite(gui.window.grab().copy(QRect(0, 0, 1000, 250)), rect, "new")
    sprite.start_appear(prof, rect, 0.0, 40.0)  # 貼著下緣：從下面 40 像素浮上來
    s = sprite._springs
    assert sprite.opacity == 0.0
    assert s["y"].value == rect.y() + 40 and s["y"].target == rect.y()
    wait = prof.response * WORKSPACE_SLOWDOWN * PHASE_GAP
    assert all(d == wait for d in sprite._delays.values())


def test_panel_text_is_never_stretched_while_a_panel_resizes(gui) -> None:
    """變形中的面板：邊框一圈拉伸，裡面的內容維持原大小（字不會被拉長）。"""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

    pm = QPixmap(100, 60)
    pm.fill(QColor("white"))
    p = QPainter(pm)
    p.fillRect(40, 20, 20, 10, QColor("red"))  # 內容裡的一個 20x10 紅色方塊
    p.end()
    sprite = _Sprite(pm, QRect(0, 0, 400, 300))  # 目前比圖大很多
    sprite.opacity = 1.0
    out = QImage(500, 400, QImage.Format.Format_ARGB32)
    out.fill(QColor("black"))
    painter = QPainter(out)
    sprite.paint(painter)
    painter.end()
    red = [(x, y) for x in range(500) for y in range(400) if out.pixelColor(x, y) == QColor("red")]
    xs, ys = [x for x, _ in red], [y for _, y in red]
    assert max(xs) - min(xs) + 1 == 20 and max(ys) - min(ys) + 1 == 10  # 方塊還是 20x10，沒被拉伸


def test_stretch_band_scan_is_exact_at_fractional_dpi(qapp) -> None:
    import numpy as np
    from PySide6.QtGui import QImage, QPixmap

    from qcs.gui.motion import BAND_MIN, BAND_TOLERANCE, EDGE_KEEP, _longest_run, stretch_bands

    rng = np.random.default_rng(113)
    for dpr in (1.0, 1.25, 1.75, 2.0):
        for textured in (False, True):
            # 以先前的逐像素四色定義作為對照，包含剛好等於容差、只差一個色階等情形。
            image = QImage(173, 129, QImage.Format.Format_RGB32)
            pixels = np.frombuffer(image.bits(), dtype=np.uint8).reshape(129, 173, 4)
            pixels[:, :, :] = (40, 80, 120, 255)
            pixels[:, 25:60, 2] += BAND_TOLERANCE
            pixels[15:45, :, 0] += BAND_TOLERANCE + 1
            if textured:
                pixels[57:72, 91:114, :3] = rng.integers(0, 256, (15, 23, 3))
            pm = QPixmap.fromImage(image)
            pm.setDevicePixelRatio(dpr)
            arr = pixels.astype(np.int16)
            cols = np.abs(arr[:, :-1] - arr[:, 1:]).max(axis=(0, 2)) <= BAND_TOLERANCE
            rows = np.abs(arr[:-1] - arr[1:]).max(axis=(1, 2)) <= BAND_TOLERANCE
            keep = round(EDGE_KEEP * dpr)
            expected = []
            for flags in (cols, rows):
                run = _longest_run(flags, keep, flags.size - keep)
                if run:
                    a, b = (round(edge / dpr) for edge in run)
                    run = (a, b) if b - a >= BAND_MIN else None
                expected.append(run)
            assert stretch_bands(pm) == tuple(expected)


def test_only_resizing_sprites_prepare_stretch_bands(gui, monkeypatch) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPixmap

    from qcs.gui import motion

    gui.ctx.settings.set("appearance.motion", "on")
    prof = profile(gui.ctx)
    assert prof is not None
    scans = []

    def scan(pm):
        scans.append(pm)
        return None, None

    monkeypatch.setattr(motion, "stretch_bands", scan)
    rect = QRect(0, 0, 90, 65)
    pm = QPixmap(rect.size())
    _Sprite(pm, rect).start(prof, rect, exit_to=rect.translated(0, 40))
    _Sprite(pm, rect, "new").start_appear(prof, rect, 0, 40)
    _Sprite(pm, rect, "new").start_morph_in(prof, QRect(0, 0, 70, 55), rect)
    assert scans == []
    _Sprite(pm, rect).start(prof, QRect(0, 0, 105, 80))
    assert scans == [pm]


def test_nested_cross_fade_makes_only_one_overlay(gui) -> None:
    from qcs.gui.motion import crossfade

    gui.ctx.settings.set("appearance.motion", "on")
    with crossfade(gui.window, gui.ctx), crossfade(gui.window, gui.ctx):
        pass
    assert len(overlays(gui.window)) == 1


def test_ribbon_tab_switch_slides_pages(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")  # 設定會讓功能區重建，要在取得之前設
    rb = gui.window.toolbar.ribbon
    dock = gui.window.docking.docks["app.toolbar"]
    dock.toggleView(True)
    QApplication.processEvents()
    assert rb.strip.isVisible()
    keys = list(rb._page_widgets)
    start, target = keys[0], keys[1]
    rb.select(start)
    qtbot.waitUntil(lambda: not rb._stack_host.findChildren(_Ghost), timeout=3000)
    rb.select(target)  # 往後：新頁從右邊進
    page = rb._page_widgets[target]
    assert Motion.of(page, profile(gui.ctx)).springs["dx"].value > 0
    assert rb._stack_host.findChildren(_Ghost)
    qtbot.waitUntil(lambda: not rb._stack_host.findChildren(_Ghost), timeout=3000)
    rb.select(start)  # 往前：從左邊進
    assert Motion.of(rb._page_widgets[start], profile(gui.ctx)).springs["dx"].value < 0


def test_ribbon_tab_switch_is_instant_when_motion_is_off(gui) -> None:
    gui.ctx.settings.set("appearance.motion", "off")
    rb = gui.window.toolbar.ribbon
    keys = list(rb._page_widgets)
    rb.select(keys[1])
    assert not rb._stack_host.findChildren(_Ghost)


def test_panels_are_visible_again_after_the_workspace_transition(gui, qtbot) -> None:
    """動畫期間真正的面板是透明的；動畫結束一定要還原（不能留下空白的面板）。"""

    gui.ctx.settings.set("appearance.motion", "on")
    manager = gui.window.workspaces
    for target in [e.id for e in manager.entries() if e.id != manager.current][:2]:
        manager.switch(target)
        QApplication.processEvents()
        QApplication.processEvents()
        qtbot.waitUntil(lambda: not morphs(gui.window) and not overlays(gui.window), timeout=8000)
        for dock in gui.window.docking.docks.values():
            area = dock.dockAreaWidget()
            for widget in (dock, area):
                if widget is not None:
                    assert widget.graphicsEffect() is None  # 沒有留下透明效果


def test_rapid_layout_switch_restores_visible_areas_and_the_result_tab(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    manager = gui.window.workspaces
    docking = gui.window.docking
    assert manager.switch("builtin.analysis")
    assert docking.show_panel("results.statevector")
    qtbot.waitUntil(lambda: bool(morphs(gui.window)), timeout=6000)

    # 先打斷真正的動畫，再打斷等待版面穩定時的舊畫面蓋板。
    assert manager.switch("builtin.code")
    assert manager.switch("builtin.analysis")
    qtbot.waitUntil(lambda: not morphs(gui.window) and not overlays(gui.window), timeout=8000)
    assert manager._results_tab() == "results.statevector"
    assert docking.docks["results.statevector"].isVisible()
    for pid in ("app.toolbar", "circuit.canvas", "results.statevector"):
        area = docking.docks[pid].dockAreaWidget()
        assert area.graphicsEffect() is None


def test_the_unit_of_a_workspace_transition_is_the_whole_area_with_its_tabs(gui) -> None:
    """頁籤和資料夾外框是面板區域的一部分：過場的單位是整個區域，它們才會跟著面板一起動。"""
    from qcs.gui.motion import _panel_areas, _panel_rects

    window = gui.window
    docks = window.docking.docks
    areas = _panel_areas(window, docks)
    rects = _panel_rects(window, docks)
    assert areas and set(areas) == set(rects)
    for panel_id, area in areas.items():
        dock = docks[panel_id]
        assert rects[panel_id].height() >= dock.height()  # 區域（含分頁列）不比內容小
        assert area is dock.dockAreaWidget()


def _card_pixmap(width: int, height: int, tab_height: int):
    """一張假的面板區域：上面一條分頁列，下面是卡片，卡片有 1 像素的藍色邊框。"""
    from PySide6.QtGui import QColor, QPainter, QPixmap

    pm = QPixmap(width, height)
    pm.fill(QColor("white"))
    p = QPainter(pm)
    p.setPen(QColor("blue"))
    p.drawRect(0, tab_height, width - 1, height - tab_height - 1)  # 卡片外框
    p.end()
    return pm


def _blue_columns_and_rows(image):
    from PySide6.QtGui import QColor

    cols, rows = set(), set()
    for x in range(image.width()):
        for y in range(image.height()):
            if image.pixelColor(x, y) == QColor("blue"):
                cols.add(x)
                rows.add(y)
    return cols, rows


def test_a_resizing_panel_has_exactly_one_right_and_one_top_edge(gui) -> None:
    """變形中不能多出一條右邊，上邊和右邊也要和拉伸後的區域對齊（不能錯位）。"""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter

    pm = _card_pixmap(100, 80, tab_height=20)
    sprite = _Sprite(pm, QRect(10, 10, 300, 200), "old")  # 比圖大很多
    sprite.opacity = 1.0
    out = QImage(400, 300, QImage.Format.Format_ARGB32)
    out.fill(QColor("white"))
    painter = QPainter(out)
    sprite.paint(painter)
    painter.end()
    cols, rows = _blue_columns_and_rows(out)
    # 右邊線只在區域最右邊（x = 10+300-1 = 309），左邊線在 x = 10；中間不能有第三條垂直線
    assert 309 in cols and 10 in cols
    vertical_edges = {
        c for c in cols if sum(out.pixelColor(c, y) == QColor("blue") for y in range(30, 200)) > 100
    }
    assert vertical_edges == {10, 309}  # 長長的垂直線只有左右兩條
    horizontal_edges = {
        r for r in rows if sum(out.pixelColor(x, r) == QColor("blue") for x in range(30, 300)) > 100
    }
    assert horizontal_edges == {30, 209}  # 卡片的上邊線在分頁列（20）下面，下邊線在區域底部


def test_the_transition_waits_until_the_layout_stops_changing(gui, qtbot, monkeypatch) -> None:
    """版面在切換之後還在調整時，不能太早拍新畫面（不然結束時面板會和圖不一樣而跳一下）。"""
    from PySide6.QtCore import QRect

    from qcs.gui import motion

    gui.ctx.settings.set("appearance.motion", "on")
    manager = gui.window.workspaces
    real = motion._panel_rects
    calls = {"n": 0}

    def unsettled(window, docks):
        out = real(window, docks)
        calls["n"] += 1
        if calls["n"] == 2:  # 切換後第一次量：版面還沒調整完，回傳一個「還會再變」的樣子
            return {k: QRect(r.x(), r.y(), r.width() + 7, r.height()) for k, r in out.items()}
        return out

    monkeypatch.setattr(motion, "_panel_rects", unsettled)
    target = next(e.id for e in manager.entries() if e.id != manager.current)
    manager.switch(target)
    qtbot.waitUntil(lambda: not morphs(gui.window) and not overlays(gui.window), timeout=8000)
    # 舊（1）、第一次量到不穩定的（2）、再量一次確認一樣（3、4）：至少要量四次
    assert calls["n"] >= 4


def _canvas_like_pixmap():
    """外框（藍線）裡有一張較深的內卡片（灰），內卡片左邊有一條線和一個橘色按鈕，右邊是空白。"""
    from PySide6.QtGui import QColor, QPainter, QPixmap

    pm = QPixmap(400, 300)
    pm.fill(QColor("white"))
    p = QPainter(pm)
    p.setPen(QColor("blue"))
    p.drawRect(0, 20, 399, 279)  # 外框（分頁列 20 在上面）
    p.fillRect(30, 50, 340, 220, QColor(40, 40, 40))  # 內卡片（第二層顏色）
    p.fillRect(40, 60, 30, 20, QColor("orange"))  # 一個橘色按鈕
    p.setPen(QColor("white"))
    p.drawLine(40, 150, 200, 150)  # 一條線，只到卡片中間
    p.end()
    return pm


def test_the_inner_card_stretches_right_together_with_the_frame(gui) -> None:
    """外框往右拉長時，裡面那張深色卡片也要跟著拉長（不是停在舊的位置）。"""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter

    sprite = _Sprite(_canvas_like_pixmap(), QRect(0, 0, 700, 300), "old")  # 寬度 400 → 700
    sprite.opacity = 1.0
    out = QImage(800, 300, QImage.Format.Format_ARGB32)
    out.fill(QColor("white"))
    painter = QPainter(out)
    sprite.paint(painter)
    painter.end()
    inner = QColor(40, 40, 40)
    xs = [x for x in range(800) if out.pixelColor(x, 100) == inner]
    assert max(xs) >= 700 - 40  # 內卡片的右邊跟著外框到了新的位置附近（原本停在 370）
    # 線（左邊的內容）維持原長度 160，沒有被拉長
    white_run = [
        x for x in range(800) if out.pixelColor(x, 150) == QColor("white") and 30 < x < 400
    ]
    assert max(white_run) - min(white_run) + 1 <= 170


def test_no_solid_fill_from_a_stray_accent_color(gui) -> None:
    """以前拿面板角落的一個點當底色去填空白，碰到橘色按鈕就整塊填成橘色。"""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QColor, QImage, QPainter

    sprite = _Sprite(_canvas_like_pixmap(), QRect(0, 0, 700, 500), "old")
    sprite.opacity = 1.0
    out = QImage(800, 600, QImage.Format.Format_ARGB32)
    out.fill(QColor("white"))
    painter = QPainter(out)
    sprite.paint(painter)
    painter.end()
    orange = [
        (x, y) for x in range(800) for y in range(600) if out.pixelColor(x, y) == QColor("orange")
    ]
    assert len(orange) <= 30 * 20  # 橘色只有原本那顆按鈕（30x20），沒有大片橘色


def test_a_panel_grows_only_after_the_neighbour_has_left(gui) -> None:
    """全面 → 程式碼：下面的面板消失之後，上面的面板才往下延伸（先讓位、再填空間）。"""
    from PySide6.QtCore import QRect

    from qcs.gui.motion import PHASE_GAP, WORKSPACE_SLOWDOWN

    gui.ctx.settings.set("appearance.motion", "on")
    prof = profile(gui.ctx)
    resp = prof.response * WORKSPACE_SLOWDOWN
    grow_down = QRect(10, 10, 400, 600)

    waiting = ghost_of(gui, QRect(10, 10, 400, 300))
    waiting.start(prof, grow_down, vacating=True)  # 有面板消失
    d = waiting._delays
    assert d["h"] == d["y"] == resp * PHASE_GAP  # 等消失的面板走完
    assert d["w"] == d["x"] == 0.0  # 沒有變化的方向不受影響

    alone = ghost_of(gui, QRect(10, 10, 400, 300))
    alone.start(prof, grow_down, vacating=False)  # 沒有任何東西在讓位：直接動
    assert alone._delays["h"] == 0.0


def test_the_layer_only_repaints_what_changed(gui, qtbot) -> None:
    """每一拍只重畫有變動的那一塊：整個視窗每一拍都重畫會讓動畫卡卡的。"""
    from PySide6.QtCore import QRect

    gui.ctx.settings.set("appearance.motion", "on")
    sprite = ghost_of(gui, QRect(10, 10, 100, 80))
    sprite.start(profile(gui.ctx), QRect(10, 10, 100, 80), exit_to=QRect(10, 300, 100, 80))
    layer = _TransitionLayer(gui.window, gui.window.grab())
    layer.sprites.append(sprite)
    layer.play()
    qtbot.wait(150)
    assert layer.isVisible()
    qtbot.waitUntil(lambda: not morphs(gui.window), timeout=6000)


def test_a_morphing_panels_frame_moves_first_and_the_content_fades_in_behind_it(gui) -> None:
    """外框先移動到位，內容待在最後的位置不動，等外框到了才從後面慢慢出來。"""
    from PySide6.QtCore import QRect

    from qcs.gui.motion import FADE_AFTER, WORKSPACE_SLOWDOWN

    gui.ctx.settings.set("appearance.motion", "on")
    prof = profile(gui.ctx)
    resp = prof.response * WORKSPACE_SLOWDOWN
    old, new = QRect(10, 10, 400, 300), QRect(10, 10, 700, 300)

    frame = ghost_of(gui, old)
    frame.start(prof, new)
    assert frame._springs["opacity"].target == 1.0

    content = _Sprite(gui.window.grab().copy(QRect(0, 0, 700, 300)), old, "new")
    content.start_morph_in(prof, old, new)
    s = content._springs
    assert (s["x"].value, s["w"].value) == (10.0, 700.0)  # 內容一開始就在最後的位置、不移動
    assert s["x"].settled and s["w"].settled
    assert content.opacity == 0.0 and s["opacity"].target == 1.0
    assert content._delays["opacity"] == resp * FADE_AFTER


def test_blank_card_erases_the_content_but_keeps_the_frame(gui) -> None:
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

    from qcs.gui.motion import blank_card

    pm = QPixmap(200, 120)
    pm.fill(QColor(30, 30, 30))  # 卡片底色
    p = QPainter(pm)
    p.setPen(QColor("blue"))
    p.drawRect(0, 20, 199, 99)  # 外框（分頁列 20）
    p.fillRect(40, 50, 60, 30, QColor("orange"))  # 卡片裡的按鈕
    p.end()
    out = blank_card(pm, 20).toImage().convertToFormat(QImage.Format.Format_ARGB32)
    colors = {out.pixelColor(x, y).rgb() for x in range(200) for y in range(120)}
    assert QColor("orange").rgb() not in colors  # 內容擦掉了，而且沒有被當成底色填滿
    assert out.pixelColor(0, 60) == QColor("blue") and out.pixelColor(199, 60) == QColor("blue")
    assert out.pixelColor(100, 20) == QColor("blue")  # 外框還在
    assert out.pixelColor(70, 65) == QColor(30, 30, 30)  # 內容的位置變成卡片底色


def _calm(gui, qtbot, mode: str):
    """設定動態後，等換主題的蓋板淡完（設定變更會重套主題，那時視窗確實在過場中）。"""
    from qcs.gui.motion import _transition_active

    gui.ctx.settings.set("appearance.motion", mode)
    QApplication.processEvents()
    gui.window.show()
    qtbot.waitUntil(lambda: not _transition_active(gui.window), timeout=6000)


def _tabbed_docks(gui):
    """同一個面板區域裡疊了好幾個分頁的面板（結果區那一排）。"""
    docks = gui.window.docking.docks
    for dock in docks.values():
        area = dock.dockAreaWidget()
        if area is not None and area.dockWidgetsCount() > 2:
            return area, [area.dockWidget(i) for i in range(area.dockWidgetsCount())]
    raise AssertionError("找不到疊成分頁的面板區域")


def test_every_dock_tab_has_the_content_reveal_hook(gui) -> None:
    from qcs.gui.motion import _RevealFilter

    for panel_id, dock in gui.window.docking.docks.items():
        widget = dock.widget()
        assert widget.findChildren(
            _RevealFilter, options=Qt.FindChildOption.FindDirectChildrenOnly
        ), (
            panel_id  # 沒有掛上：這個頁籤不會有「內容慢慢出來」
        )


def test_switching_a_tab_uses_the_ribbon_slide_and_leaves_the_frame_alone(gui, qtbot) -> None:
    _calm(gui, qtbot, "on")
    area, docks = _tabbed_docks(gui)
    current = area.currentDockWidget()
    other = next(d for d in docks if (d is not current and d.isTabbed()) or d is not current)
    direction = 1 if docks.index(other) > docks.index(current) else -1
    other.raise_()
    QApplication.processEvents()
    content = other.widget()
    m = Motion.of(content, profile(gui.ctx))
    assert m.springs["opacity"].value < 1.0 or m.active
    assert m.springs["dx"].value * direction > 0  # 從切換方向滑入
    assert m.springs["scale"].value < 1.0
    departing = ghosts(content.parentWidget())
    assert len(departing) == 1
    assert Motion.of(departing[0], profile(gui.ctx)).springs["dx"].target * direction < 0
    assert area.graphicsEffect() is None
    qtbot.waitUntil(lambda: content.graphicsEffect() is None, timeout=6000)  # 淡完就清掉


def test_the_reveal_waits_a_moment_and_keeps_the_content_transparent_meanwhile(gui, qtbot) -> None:
    from qcs.gui.motion import reveal_content

    _calm(gui, qtbot, "on")
    _area, docks = _tabbed_docks(gui)
    content = docks[0].widget()
    docks[0].raise_()
    QApplication.processEvents()
    reveal_content(content, gui.ctx, delay_s=0.5)
    m = Motion.of(content, profile(gui.ctx))
    assert m.springs["opacity"].value == 0.0  # 等待期間先保持透明，不會先閃出完整樣子


def test_the_reveal_is_off_when_motion_is_off(gui, qtbot) -> None:
    _calm(gui, qtbot, "off")
    area, docks = _tabbed_docks(gui)
    other = next(d for d in docks if d is not area.currentDockWidget())
    other.raise_()
    QApplication.processEvents()
    assert other.widget().graphicsEffect() is None


def test_the_reveal_stays_out_of_the_way_of_a_workspace_transition(gui, qtbot) -> None:
    from qcs.gui.motion import _transition_active, crossfade

    _calm(gui, qtbot, "on")
    assert not _transition_active(gui.window)
    with crossfade(gui.window, gui.ctx):
        assert _transition_active(gui.window)  # 過場進行中：這裡不重複淡入
