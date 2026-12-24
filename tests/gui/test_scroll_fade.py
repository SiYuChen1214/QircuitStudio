"""內容比框長時，底緣淡出提示還可以往下捲（捲軸隱藏了，不然被截斷的內容看起來像「被切掉」）。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QScrollArea, QWidget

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


def colour_below_the_text(edit) -> QColor:
    """編輯框下內距（沒有文字）實際畫出來的顏色。"""
    view = edit.viewport().geometry()
    band_top = view.bottom() + 1
    band = edit.height() - band_top
    assert band >= 3, "這個測試要有下內距可以取樣"
    window = edit.window()
    point = edit.mapTo(window, QPoint(view.center().x(), band_top + band // 2))
    edit.fade.hide()
    try:
        return window.grab(QRect(point, QSize(1, 1))).toImage().pixelColor(0, 0)
    finally:
        edit.fade.show()


def close_to(got: QColor, want: QColor) -> bool:
    return all(abs(a - b) <= 4 for a, b in zip(got.getRgb()[:3], want.getRgb()[:3], strict=True))


def test_the_fade_color_is_the_color_the_editor_really_shows(gui) -> None:
    """編輯框的底色是半透明的玻璃色，每個主題都不一樣：淡出的顏色要和實際畫出來的一樣，
    不然框底會多出一條不同顏色的帶子。取樣框下緣（下內距，沒有文字）一個點，和淡出隱藏時同一點的實際顏色比。"""
    edit = panel_of(gui, "code.view").qasm_edit
    fill(edit, 400)
    sampled, actual = edit.fade.fade_color(), colour_below_the_text(edit)
    assert close_to(sampled, actual), (sampled.name(), actual.name())


def test_the_fade_color_follows_every_theme(gui) -> None:
    # 取樣發生在樣式換到一半時，淡出會停在上一個主題的底色
    edit = panel_of(gui, "code.view").qasm_edit
    fill(edit, 400)
    for theme in ("studio-dark", "emerald-dark", "clay-light", "studio-light"):
        gui.ctx.settings.set("appearance.theme", theme)
        QApplication.processEvents()
        sampled, actual = edit.fade.fade_color(), colour_below_the_text(edit)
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


def test_sampling_the_color_does_not_start_another_sampling(themed, qtbot, monkeypatch) -> None:
    """拍底色時 Qt 會補送「顯示前搬過」的事件，那個事件又會要求取樣：不擋就一層一層拍到遞迴過深。"""
    grab, depth, deepest = ScrollFade._grab_background, 0, 0

    def counted(self) -> QColor | None:
        nonlocal depth, deepest
        depth += 1
        deepest = max(deepest, depth)
        try:
            return grab(self) if depth < 5 else None
        finally:
            depth -= 1

    monkeypatch.setattr(ScrollFade, "_grab_background", counted)
    window = QWidget()
    qtbot.addWidget(window)
    window.show()
    edit = coloured_editor(window)
    fade = ScrollFade(edit, themed.ctx, match_background=True)
    edit.show()
    QApplication.processEvents()
    assert fade.fade_color().name() == EDITOR_COLOR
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
