"""內容比框長時，底緣淡出提示還可以往下捲（捲軸隱藏了，不然被截斷的內容看起來像「被切掉」）。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QPlainTextEdit,
    QScrollArea,
    QTableWidget,
    QWidget,
)

from qcs.gui import motion
from qcs.gui.widgets.scroll_fade import DOCK_SCROLL_AREA, FADE_HEIGHT, ScrollFade


def panel_of(gui, panel_id: str):
    dock = gui.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def fill(edit, lines: int) -> None:
    edit.setPlainText("\n".join(f"h q[{i}];" for i in range(lines)))
    QApplication.processEvents()


def real_color(fade: ScrollFade) -> QColor:
    """框的內距在畫面上實際的顏色。那裡沒有文字，淡出也蓋不到；過場結束後才量得準。"""
    area, view = fade.area, fade.area.viewport().geometry()
    if fade.edge == "right":
        start, stop = view.right() + 1, area.width()
        point = QPoint((start + stop) // 2, view.center().y())
    else:
        start, stop = view.bottom() + 1, area.height()
        point = QPoint(view.center().x(), (start + stop) // 2)
    assert stop - start >= 3, "這個測試要有內距可以取樣"
    window = area.window()
    spot = QRect(area.mapTo(window, point), QSize(1, 1))
    return window.grab(spot).toImage().pixelColor(0, 0)


def close_to(got: QColor, want: QColor) -> bool:
    return all(abs(a - b) <= 4 for a, b in zip(got.getRgb()[:3], want.getRgb()[:3], strict=True))


def settle(window, qtbot) -> None:
    qtbot.waitUntil(lambda: not motion._transition_active(window), timeout=7000)


def use_motion(ctx, mode: str, theme: str) -> None:
    """conftest 預設關掉動態效果，過場的測試要自己打開。"""
    ctx.settings.set_many(
        {
            "appearance.motion": mode,
            "appearance.theme": theme,
            "appearance.follow_system": False,
        }
    )


def long_program(gui, qtbot, mode: str, theme: str = "studio-light"):
    """動態效果開著，編輯框裡的程式碼長到要捲動，之前的過場都結束了。"""
    use_motion(gui.ctx, mode, theme)
    edit = panel_of(gui, "code.view").qasm_edit
    fill(edit, 400)
    settle(gui.window, qtbot)
    assert edit.fade.isVisible()
    return edit


def assert_right_from_the_first_frame(fade: ScrollFade, qtbot) -> None:
    """過場從頭到尾，淡出用的都是最後該有的顏色。等過場結束才更正的話，最後會看到顏色跳一下。"""
    shown = set()

    def ended() -> bool:
        shown.add(fade.fade_color().name())
        layer = fade.area
        while layer is not None and layer.graphicsEffect() is None:
            layer = layer.parentWidget()
        return layer is None and not motion._transition_active(fade.area.window())

    qtbot.waitUntil(ended, timeout=7000)
    assert fade.isVisible()
    want = real_color(fade)
    assert all(close_to(QColor(name), want) for name in shown), (shown, want.name())


def test_a_long_program_fades_at_the_bottom_and_a_short_one_does_not(gui) -> None:
    edit = panel_of(gui, "code.view").qasm_edit
    fill(edit, 3)
    assert not edit.fade.isVisible()  # 內容放得下：不用提示
    fill(edit, 400)
    assert edit.fade.isVisible()  # 下面還有


def test_the_fade_goes_away_at_the_end_and_comes_back_when_scrolling_up(gui) -> None:
    edit = panel_of(gui, "code.view").qasm_edit
    fill(edit, 400)
    bar = edit.verticalScrollBar()
    bar.setValue(bar.maximum())
    QApplication.processEvents()
    assert not edit.fade.isVisible()  # 已經在最底下：沒有「下面還有」
    bar.setValue(0)
    QApplication.processEvents()
    assert edit.fade.isVisible()


def test_the_fade_covers_only_the_text_area_not_the_frame_or_rounded_corners(gui) -> None:
    """編輯框有圓角邊線；漸層若蓋到邊線，框的下緣就消失了。"""
    edit = panel_of(gui, "code.view").qasm_edit
    fill(edit, 400)
    view = edit.viewport().geometry()
    fade = edit.fade.geometry()
    assert view.contains(fade), (view, fade)
    assert fade.height() <= FADE_HEIGHT and fade.bottom() == view.bottom()


def test_the_fade_color_is_the_color_the_editor_really_shows(gui) -> None:
    """編輯框的底色是半透明的玻璃色，每個主題都不一樣：淡出的顏色要和實際畫出來的一樣，
    不然框底會多出一條不同顏色的帶子。"""
    edit = panel_of(gui, "code.view").qasm_edit
    fill(edit, 400)
    sampled, actual = edit.fade.fade_color(), real_color(edit.fade)
    assert close_to(sampled, actual), (sampled.name(), actual.name())


def test_the_fade_color_follows_every_theme(gui) -> None:
    # 取樣發生在樣式換到一半時，淡出會停在上一個主題的底色
    edit = panel_of(gui, "code.view").qasm_edit
    fill(edit, 400)
    for theme in ("studio-dark", "emerald-dark", "clay-light", "studio-light"):
        gui.ctx.settings.set("appearance.theme", theme)
        QApplication.processEvents()
        sampled, actual = edit.fade.fade_color(), real_color(edit.fade)
        assert close_to(sampled, actual), (theme, sampled.name(), actual.name())


EDITOR_COLOR = "#204060"


def coloured_editor(parent: QWidget | None = None) -> QPlainTextEdit:
    """底色和面板明顯不同的長文字框：取錯顏色時一看就知道。"""
    edit = QPlainTextEdit(parent)
    edit.setStyleSheet(f"background: {EDITOR_COLOR}; border: 1px solid black; padding: 8px;")
    edit.setPlainText("\n".join("h q[0];" for _ in range(200)))
    edit.resize(300, 200)
    return edit


def test_a_shorter_editor_keeps_the_fade_in_its_own_color(themed, qtbot) -> None:
    """框變矮的那一刻，文字區還沒跟著變矮，下內距量起來是零，取不到底色。以前記住這次失敗就不再取，
    淡出停在面板的底色：拉矮程式碼面板之後，框底會多出一條不同顏色的帶子。"""
    edit = coloured_editor()
    fade = ScrollFade(edit, themed.ctx, match_background=True)
    qtbot.addWidget(edit)
    edit.show()
    QApplication.processEvents()
    assert fade.fade_color().name() == EDITOR_COLOR

    edit.resize(300, 150)
    QApplication.processEvents()
    assert fade.fade_color().name() == EDITOR_COLOR


def test_an_editor_on_a_hidden_tab_is_sampled_when_it_is_shown(themed, qtbot) -> None:
    """還沒切到的分頁拍到的是後面的底色；記下來的話，切過去之後大小沒變，就一直用錯的顏色。"""
    window = QWidget()
    qtbot.addWidget(window)
    window.show()
    edit = coloured_editor(window)  # 視窗已經開著，所以它還沒顯示
    edit.ensurePolished()
    window.grab()  # 排好文字區
    fade = ScrollFade(edit, themed.ctx, match_background=True)
    edit.show()
    QApplication.processEvents()
    assert fade.fade_color().name() == EDITOR_COLOR


def test_an_editor_scrolled_out_of_view_is_sampled_when_it_scrolls_in(themed, qtbot) -> None:
    """面板太矮時，編輯框的下緣一開始在畫面外：拍到的是蓋在那裡的別的東西。捲進來之後要重取。"""
    window = QWidget()
    window.resize(400, 300)
    outer = QScrollArea(window)
    outer.setGeometry(0, 0, 360, 100)  # 下半部的 200 px 是視窗自己的底色
    qtbot.addWidget(window)
    page = QWidget()
    page.setFixedSize(340, 210)
    edit = coloured_editor(page)
    fade = ScrollFade(edit, themed.ctx, match_background=True)
    outer.setWidget(page)
    window.show()
    QApplication.processEvents()
    bar = outer.verticalScrollBar()
    bar.setValue(bar.maximum())
    qtbot.waitUntil(lambda: fade.fade_color().name() == EDITOR_COLOR, timeout=1000)


@pytest.mark.parametrize("mode", ["on", "reduced"])
def test_the_fade_takes_the_new_theme_under_the_old_frame(gui, qtbot, mode) -> None:
    """換主題時，舊畫面蓋在最上層慢慢淡出。取到它的顏色，框底就會留下一段舊主題的底色。"""
    fade = long_program(gui, qtbot, mode).fade
    for theme in ("studio-dark", "studio-light"):
        gui.ctx.run_command("view.toggle_theme")
        assert gui.ctx.settings.get("appearance.theme") == theme
        assert motion._transition_active(gui.window)
        assert_right_from_the_first_frame(fade, qtbot)


@pytest.mark.parametrize("mode", ["on", "reduced"])
def test_toggling_again_during_the_transition_ends_on_the_last_theme(gui, qtbot, mode) -> None:
    """上一張舊畫面淡到一半又換一次：畫面上是兩個主題的混色，也不能取到。"""
    fade = long_program(gui, qtbot, mode).fade
    for presses in (2, 3):  # 從淺色開始，最後分別停在淺色與深色
        for press in range(presses):
            if press:
                old_frame = gui.window.findChild(
                    motion._Ghost, options=Qt.FindChildOption.FindDirectChildrenOnly
                )
                qtbot.waitUntil(lambda ghost=old_frame: ghost.graphicsEffect().opacity < 0.9)
                assert motion._transition_active(gui.window)
            gui.ctx.run_command("view.toggle_theme")
        assert_right_from_the_first_frame(fade, qtbot)


@pytest.mark.parametrize("mode", ["on", "reduced"])
def test_the_fade_ignores_the_old_frame_of_a_workspace_switch(gui, qtbot, mode) -> None:
    """「報告」工作區固定用白底的紙本主題。切回來排版時，整個視窗還蓋著那張舊畫面。"""
    fade = long_program(gui, qtbot, mode, "studio-dark").fade
    assert gui.window.workspaces.switch("builtin.report")
    settle(gui.window, qtbot)
    assert gui.window.workspaces.switch("builtin.code")
    assert gui.window.findChild(motion._WorkspaceCover) is not None
    assert_right_from_the_first_frame(fade, qtbot)


@pytest.mark.parametrize("mode", ["on", "reduced"])
def test_the_fade_ignores_that_a_reopened_panel_is_still_transparent(gui, qtbot, mode) -> None:
    """面板打開時內容從透明慢慢浮現，這時畫面上看到的是底下的視窗背景。"""
    fade = long_program(gui, qtbot, mode, "studio-dark").fade
    dock = gui.window.docking.docks["code.view"]
    dock.toggleView(False)
    QApplication.processEvents()
    dock.toggleView(True)
    assert dock.widget().graphicsEffect().opacity == 0
    assert_right_from_the_first_frame(fade, qtbot)


@pytest.mark.parametrize("mode", ["on", "reduced"])
def test_a_theme_change_that_never_moves_the_editor_is_noticed_too(gui, qtbot, mode) -> None:
    """Clay 的字型和 Studio 不同，樣式表是原地換掉的，編輯框的位置和大小從頭到尾都沒有變。"""
    fade = long_program(gui, qtbot, mode).fade
    gui.ctx.settings.set("appearance.theme", "clay-light")
    assert_right_from_the_first_frame(fade, qtbot)


@pytest.mark.parametrize("seen", [False, True])
def test_a_language_tab_hidden_during_a_theme_change_opens_in_the_new_color(
    gui, qtbot, seen
) -> None:
    """換主題時收在後面的分頁沒有畫出來，切過去才取得到；不能把「取不到」當成取過了。"""
    first = long_program(gui, qtbot, "on")
    tabs = gui.window.docking.docks["code.view"].widget().tabs
    other = tabs.widget(1)
    fill(other, 400)
    if seen:  # 以前打開過的分頁，再打開時位置和大小都不會變
        tabs.setCurrentWidget(other)
        assert_right_from_the_first_frame(other.fade, qtbot)
        tabs.setCurrentWidget(first)
    gui.ctx.settings.set("appearance.theme", "clay-light")
    settle(gui.window, qtbot)
    tabs.setCurrentWidget(other)
    assert_right_from_the_first_frame(other.fade, qtbot)


def test_a_theme_change_while_the_editor_itself_is_fading_in(gui, qtbot) -> None:
    """剛切到別的語言分頁就換主題：編輯框自己還是透明的，要的是淡入結束後的底色。"""
    long_program(gui, qtbot, "on")
    tabs = gui.window.docking.docks["code.view"].widget().tabs
    edit = tabs.widget(1)
    fill(edit, 400)
    tabs.setCurrentWidget(edit)
    gui.ctx.run_command("view.toggle_theme")
    assert edit.graphicsEffect().opacity < 1
    assert_right_from_the_first_frame(edit.fade, qtbot)


@pytest.mark.parametrize("mode", ["on", "reduced"])
def test_a_table_that_scrolls_sideways_takes_the_new_theme_too(themed, qtbot, mode) -> None:
    """逐步檢視的數值表在右緣用同一種淡出。"""
    use_motion(themed.ctx, mode, "studio-light")
    window = QMainWindow()
    qtbot.addWidget(window)
    table = QTableWidget(3, 30)
    window.setCentralWidget(table)
    fade = ScrollFade(table, themed.ctx, match_background=True, edge="right")
    window.resize(480, 320)
    window.show()
    qtbot.waitUntil(fade.isVisible)
    for _toggle in range(2):
        themed.ctx.run_command("view.toggle_theme")
        assert motion._transition_active(window)
        assert_right_from_the_first_frame(fade, qtbot)


@pytest.mark.parametrize(("edge", "end"), [("bottom", "x2: 0, y2: 1"), ("right", "x2: 1, y2: 0")])
def test_a_gradient_background_is_matched_at_the_faded_edge(themed, qtbot, edge, end) -> None:
    """自訂樣式片段可以把編輯框設成漸層底色：要取淡出最濃的那一端，不是框的中央。"""
    window = QMainWindow()
    qtbot.addWidget(window)
    edit = QPlainTextEdit("\n".join(["h q[0]; " * 60] * 200))
    edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    edit.setStyleSheet(
        "QPlainTextEdit { padding: 8px; background: qlineargradient("
        f"x1: 0, y1: 0, {end}, stop: 0 #ffffff, stop: 1 #808080); }}"
    )
    window.setCentralWidget(edit)
    fade = ScrollFade(edit, themed.ctx, match_background=True, edge=edge)
    window.show()
    for size in (QSize(480, 320), QSize(700, 460), QSize(400, 240)):
        window.resize(size)
        QApplication.processEvents()
        assert fade.isVisible()
        sampled, actual = fade.fade_color(), real_color(fade)
        assert close_to(sampled, actual), (size, sampled.name(), actual.name())


def test_scrolling_does_not_sample_the_background_again(gui, qtbot, monkeypatch) -> None:
    """取樣要重畫底下每一層元件；換主題後取過一次，捲動時就不能再取。"""
    edit = long_program(gui, qtbot, "on")
    gui.ctx.run_command("view.toggle_theme")
    settle(gui.window, qtbot)
    samples = []
    sample = ScrollFade._sample_background
    monkeypatch.setattr(
        ScrollFade,
        "_sample_background",
        lambda fade, spot: samples.append(spot) or sample(fade, spot),
    )
    bar = edit.verticalScrollBar()
    for value in range(1, 60):
        bar.setValue(value)
        QApplication.processEvents()
    assert edit.fade.isVisible() and bar.value() == 59
    assert not samples


def test_sampling_does_not_restart_inside_itself(gui, qtbot, monkeypatch) -> None:
    """分頁第一次顯示時，還有移動、縮放事件沒送出。取樣時 Qt 會先補送，又回到這條淡出：
    再取一次就會一路遞迴下去，而 RecursionError 也是 RuntimeError，會被當成「捲動區已刪除」吞掉。"""
    long_program(gui, qtbot, "on")
    tabs = gui.window.docking.docks["code.view"].widget().tabs
    active: list[ScrollFade] = []
    deepest = 0
    sample = ScrollFade._sample_background

    def watched(fade, spot):
        nonlocal deepest
        active.append(fade)
        deepest = max(deepest, active.count(fade))
        try:
            return sample(fade, spot)
        finally:
            active.pop()

    monkeypatch.setattr(ScrollFade, "_sample_background", watched)
    for index in range(1, tabs.count()):
        fill(tabs.widget(index), 400)
        tabs.setCurrentIndex(index)
        QApplication.processEvents()
        assert tabs.widget(index).fade.isVisible()
    assert deepest == 1


def test_every_panel_scroll_area_with_too_much_content_gets_a_fade(gui) -> None:
    """QtAds 把每個停靠面板包在外層捲動區裡：全部自動有淡出提示，不用一個個面板去掛。"""
    for panel_id in list(gui.window.docking.docks):
        dock = gui.window.docking.docks[panel_id]
        dock.toggleView(True)
    QApplication.processEvents()
    areas = [a for a in gui.window.findChildren(QScrollArea) if a.objectName() == DOCK_SCROLL_AREA]
    assert areas, "找不到任何停靠面板的外層捲動區"
    for area in areas:
        if area.parentWidget().objectName() == "app.toolbar":
            assert not area.property("qcsFade")  # 功能區高度固定、不捲動，刻意不裝淡出
            continue
        if area.isVisible():
            assert area.property("qcsFade") is True, area
            assert area.findChild(ScrollFade) is not None


def test_noise_and_compare_panels_have_their_own_fade(gui) -> None:
    assert isinstance(panel_of(gui, "noise.editor").fade, ScrollFade)
    assert isinstance(panel_of(gui, "results.compare").entries_fade, ScrollFade)


@pytest.mark.parametrize("panel_id", ["results.info", "results.scan", "results.histogram"])
def test_same_size_workspace_restores_the_result_fade_to_the_viewport_edge(
    gui, qapp, panel_id
) -> None:
    # QtAds 還原同尺寸面板時，內容區未必再收到 Resize 或 Show。
    ws = gui.window.workspaces
    panel = panel_of(gui, panel_id)
    panel.setMinimumHeight(gui.window.height() + 200)
    qapp.processEvents()
    dock = gui.window.docking.docks[panel_id]
    area = dock.findChild(QScrollArea, DOCK_SCROLL_AREA)
    fade = area.findChild(ScrollFade)
    assert fade.isVisible() and fade.more_below()
    ws.save_current("same")
    # 重現上一個版面殘留在中央的淡出帶。沒有再捲動，也要在這次切換自動校正。
    fade.move(0, area.viewport().height() // 2)
    assert fade.geometry().bottom() != area.viewport().geometry().bottom()
    assert ws.switch("user.same")
    qapp.processEvents()
    assert fade.isVisible()
    assert fade.geometry().bottom() == area.viewport().geometry().bottom()
    assert fade.width() == area.viewport().width()
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    assert not fade.isVisible()


def test_the_fade_never_blocks_the_mouse(gui) -> None:
    from PySide6.QtCore import Qt

    edit = panel_of(gui, "code.view").qasm_edit
    assert edit.fade.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_dock_fades_keep_their_python_object_alive_after_a_gc(gui) -> None:
    """回歸：安裝器沒留參照時，Python 端的淡出物件被回收，重畫就一直丟 AttributeError（按最大化最明顯）。"""
    import gc

    from PySide6.QtWidgets import QApplication, QScrollArea

    window = gui.window
    window.show()
    QApplication.processEvents()
    areas = [
        a
        for a in window.findChildren(QScrollArea)
        if a.objectName() == "dockWidgetScrollArea" and a.property("qcsFade")
    ]
    assert areas
    gc.collect()
    from qcs.gui.widgets import scroll_fade

    assert len(scroll_fade._ALIVE) >= len(areas)
    for fade in list(scroll_fade._ALIVE.values()):
        assert fade.match_background in (True, False)  # 屬性還在，不是空殼
        assert hasattr(fade, "_watcher") and hasattr(fade._watcher, "_fade")
    window.fill_screen()  # 最大化
    QApplication.processEvents()
    gc.collect()
    window.grab()  # 整個視窗重畫一次：不能丟例外


def test_application_event_filters_ignore_events_in_other_threads(gui) -> None:
    """回歸：裝在 QApplication 上的過濾器會在「收到事件的執行緒」裡被呼叫。背景執行緒物件的事件在這裡碰
    Qt 元件會 access violation，視窗開不起來（間歇性）。非主執行緒一律直接放行、不碰任何東西。"""
    import threading

    from qcs.gui.theme.engine import RoundedPopupFilter
    from qcs.gui.title_bar import EdgeResizer
    from qcs.gui.widgets.scroll_fade import _DockFadeInstaller

    fade_filter = _DockFadeInstaller(gui.window, gui.ctx)
    popup_filter = RoundedPopupFilter(gui.window)
    resizer = next(c for c in gui.window.children() if isinstance(c, EdgeResizer))
    results: list[object] = []

    def run() -> None:
        # obj 與 event 故意傳 None：如果過濾器沒有先檢查執行緒，這裡會直接丟例外
        for f in (fade_filter, popup_filter, resizer):
            results.append(f.eventFilter(None, None))

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    assert results == [False, False, False]
