"""工作區過場的工作量與中斷行為。用重排、繪圖和顯示次數檢查，避免依賴機器速度。"""

from __future__ import annotations

import pytest
from matplotlib.figure import Figure
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QTableWidget, QWidget

from qcs.gui import motion
from qcs.gui.docking.host import TabScrollSnap
from qcs.gui.widgets.mpl_view import FigureView


class _Shown(QObject):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.names: list[str] = []

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Show:
            self.names.append(obj.objectName())
        return False


def test_only_the_remembered_result_is_shown_when_reopening_a_stack(gui, qtbot) -> None:
    window = gui.window
    manager = window.workspaces
    docks = window.docking.docks
    assert manager.switch("builtin.analysis")
    assert window.docking.show_panel("results.statevector")
    assert manager.switch("builtin.edit")
    area = docks["results.histogram"].dockAreaWidget()
    seen = _Shown(window)
    for dock in area.dockWidgets():
        dock.installEventFilter(seen)

    assert manager.switch("builtin.analysis")
    qtbot.waitUntil(docks["results.statevector"].isVisible)
    assert set(seen.names) == {"results.statevector"}
    for dock in area.dockWidgets():
        assert dock.tabWidget().isVisible() == (not dock.isClosed())
        assert dock.toggleViewAction().isChecked() == (not dock.isClosed())
    # 背景分頁可以再被選中、關閉和打開，存檔時也和真正打開的分頁一致。
    steps = docks["results.steps"]
    area.setCurrentDockWidget(steps)
    assert steps.isVisible()
    steps.toggleViewAction().trigger()
    assert steps.isClosed() and steps.objectName() not in window.docking.save_state()["open_panels"]
    steps.toggleViewAction().trigger()
    assert steps.isVisible() and not steps.isClosed()


def test_statevector_arrival_during_switch_does_not_recheck_the_sample_result(gui, monkeypatch):
    from tests.gui.test_results_round10 import give_result

    ctx, window = gui.ctx, gui.window
    give_result(gui, config_hash=ctx.current_config_hash())
    summary = window.run_label.full_text()
    assert summary and ctx.result_state() == "valid"
    assert window.workspaces.switch("builtin.analysis")
    assert window.docking.show_panel("results.statevector")
    vector_panel = window.docking.docks["results.statevector"].widget()
    assert window.workspaces.switch("builtin.edit")
    assert not vector_panel.isVisible() and not vector_panel._stale
    checks = []
    config_hash = ctx.current_config_hash

    def counted_hash():
        checks.append(True)
        return config_hash()

    monkeypatch.setattr(ctx, "current_config_hash", counted_hash)
    revision = ctx.document.revision
    assert ctx.results.accept_statevector(revision, ctx.results.result.statevector, revision)
    assert vector_panel._stale  # 隱藏的圖表仍會在下次顯示時更新
    assert not checks
    assert window.run_label.full_text() == summary

    # 真正會影響結果的變更仍然同步更新所有狀態，即使分頁尚未重新打開。
    hist_panel = window.docking.docks["results.histogram"].widget()
    shots = ctx.settings.get("sim.shots")
    ctx.settings.set("sim.shots", shots * 2)
    assert checks and hist_panel.status_bar.state == "stale"
    assert vector_panel.status_bar.state == "valid"
    assert window.run_label.full_text() != summary
    ctx.settings.set("sim.shots", shots)
    assert hist_panel.status_bar.state == "valid"
    assert window.run_label.full_text() == summary
    assert window.workspaces.switch("builtin.analysis")
    assert vector_panel.isVisible() and not vector_panel._stale


def test_report_switch_keeps_status_bar_and_table_fonts_in_sync(gui, qapp) -> None:
    window = gui.window
    gui.ctx.settings.set("appearance.theme", "studio-dark")
    table = window.findChild(QTableWidget, "NoiseRulesTable")
    assert table is not None
    for mode, theme in (("report", "paper"), ("edit", "studio-dark")):
        assert window.workspaces.switch(f"builtin.{mode}")
        QApplication.processEvents()
        assert gui.ctx.settings.get("appearance.theme") == theme
        assert window.updatesEnabled() and qapp.styleSheet() == gui.theme.stylesheet
        for widget in (window.statusBar(), table, table.horizontalHeader()):
            assert widget.font().family() == qapp.font().family()
            assert widget.font().pixelSize() == qapp.font().pixelSize()


def test_repeated_switches_keep_the_exact_widths_and_canvas_height(gui) -> None:
    window, host = gui.window, gui.window.docking
    window.resize(1463, 822)
    manager = window.workspaces

    def switch(name):
        assert manager.switch(f"builtin.{name}")
        QApplication.processEvents()
        return host._find_column_splitter(host.manager.rootSplitter())

    def sizes(columns):
        center, _ = host._center_splitter()
        return columns.sizes(), center.sizes()

    expected = {}
    for name, widths in (
        ("edit", [318, 746, 367]),
        ("analysis", [0, 939, 500]),
        ("code", [0, 950, 489]),
        ("all", [321, 661, 449]),
    ):
        columns = switch(name)
        columns.setSizes(widths)
        if name in ("analysis", "all"):
            host.set_canvas_ratio(0.337 if name == "analysis" else 0.471)
        QApplication.processEvents()
        expected[name] = sizes(columns)
    for _ in range(3):
        for name, saved in expected.items():
            assert sizes(switch(name)) == saved, name


def test_ready_tab_strip_reveals_the_selection_before_the_next_paint(gui) -> None:
    window = gui.window
    window.resize(1360, 820)
    dock = window.docking.docks["results.bloch"]
    area = dock.dockAreaWidget()
    strip = area.titleBar().tabBar()
    container = strip.findChild(QWidget, "tabsContainerWidget")
    snap = area.findChild(TabScrollSnap)
    for _ in range(5):
        QApplication.processEvents()
    area.setCurrentDockWidget(dock)
    # 模擬換頁時容器只差一小段右側補白。分頁位置已能同步確定。
    container.setMinimumWidth(container.minimumWidth() + 8)
    snap._queue_reveal()
    snap._reveal()
    assert not snap._reveal_pending
    left = dock.tabWidget().mapTo(area, QPoint()).x()
    for _ in range(4):
        QApplication.processEvents()
    assert dock.tabWidget().mapTo(area, QPoint()).x() == left


def test_reopening_squeezed_result_tabs_stops_relaying_out(gui, monkeypatch) -> None:
    window = gui.window
    window.resize(1463, 822)
    area = window.docking.docks["results.histogram"].dockAreaWidget()
    strip = area.titleBar().tabBar()
    snap = area.findChild(TabScrollSnap)
    assert window.workspaces.switch("builtin.analysis")
    for _ in range(6):
        QApplication.processEvents()
    strip.setFixedWidth(654)
    container = strip.findChild(QWidget, "tabsContainerWidget")
    container.setMinimumWidth(1122)
    assert window.workspaces.switch("builtin.all")
    for _ in range(16):
        QApplication.processEvents()

    changes = []
    original = snap._apply

    def observe(**kwargs):
        before = container.minimumWidth()
        original(**kwargs)
        if before != container.minimumWidth():
            changes.append(container.minimumWidth())

    monkeypatch.setattr(snap, "_apply", observe)
    for _ in range(6):
        QApplication.processEvents()
    assert not changes and not snap._reveal_pending
    assert container.width() >= container.minimumSizeHint().width()


def test_fade_starts_when_the_frame_moves_and_respects_partial_ticks(qapp) -> None:
    rect = QRect(0, 0, 160, 100)
    pixmap = QPixmap(rect.size())
    pixmap.fill(Qt.GlobalColor.white)
    original = QPixmap(pixmap)
    with QPainter(original) as painter:
        painter.fillRect(20, 30, 12, 10, Qt.GlobalColor.red)
    sprite = motion._Sprite(pixmap, rect)
    prof = motion.Profile(True, False, 1, 0.2)
    sprite.start(prof, QRect(0, 0, 200, 150), vacating=True)
    sprite.fade_body(original, rect.adjusted(6, 20, -6, -6))
    start = sprite._delays["w"]
    sprite.step(0.016, start - 0.001)
    frame = QPixmap(230, 170)
    with QPainter(frame) as painter:
        sprite.paint(painter)
    assert frame.toImage().pixelColor(25, 35) == QColor("red")
    sprite.step(0.016, start + 0.001)
    assert sprite.rect == rect  # 只有 1 ms 落在第二階段，不該跳過整整一拍
    assert 0.99 < sprite._springs["body"].value < 1
    assert sprite.step(1, start + 1)
    assert sprite._springs["body"].value == 0


@pytest.mark.parametrize(
    ("target", "live"),
    [
        (QRect(8, 0, 304, 114), True),
        (QRect(8, 0, 304, 116), True),
        (QRect(8, 0, 304, 113), False),
        (QRect(8, 0, 260, 115), False),
        (QRect(8, 8, 304, 115), False),
    ],
)
def test_only_ribbon_height_rounding_is_exempt_from_panel_morphs(themed, qtbot, target, live):
    class Dock(QWidget):
        def dockAreaWidget(self):
            return self

        def widget(self):
            return self

    ctx, _theme = themed
    ctx.settings.set("appearance.motion", "on")
    window = QWidget()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    qtbot.addWidget(window)
    window.resize(320, 240)
    toolbar, body = Dock(window), Dock(window)
    toolbar.setGeometry(8, 0, 304, 115)
    body.setGeometry(8, 132, 180, 100)
    window.show()
    docks = {"app.toolbar": toolbar, "body": body}
    with motion.workspace_transition(window, ctx, docks, saved=True):
        toolbar.setGeometry(target)
        body.resize(260, 100)

    def uncovered(widget):
        # Qt 的空遮罩表示整個元件都會畫，不是整個透明。
        return not widget.mask().isEmpty() and not widget.mask().contains(target.center())

    assert uncovered(window.findChild(motion._WorkspaceCover)) == live
    qtbot.waitUntil(lambda: window.findChild(motion._TransitionLayer) is not None)
    layer = window.findChild(motion._TransitionLayer)
    assert uncovered(layer) == live
    assert layer.mask().contains(body.geometry().center())
    assert len(layer.sprites) == (2 if live else 4)
    layer.finish()


def test_one_window_snapshot_and_live_mode_buttons_during_transition(
    gui, qtbot, monkeypatch
) -> None:
    window = gui.window
    gui.ctx.settings.set("appearance.motion", "on")
    qtbot.waitUntil(lambda: not motion._transition_active(window), timeout=6000)
    calls = []
    original = motion.grab_window

    def capture(*args):
        calls.append(True)
        return original(*args)

    monkeypatch.setattr(motion, "grab_window", capture)
    window.toolbar.mode_control._buttons["edit"].click()
    cover = window.findChild(motion._WorkspaceCover)
    center = motion._panel_rects(window, window.docking.docks)["app.toolbar"].center()
    assert cover is not None and not cover.mask().contains(center)
    qtbot.waitUntil(lambda: window.findChild(motion._TransitionLayer) is not None, timeout=6000)
    layer = window.findChild(motion._TransitionLayer)
    assert not layer.mask().contains(center)
    assert len(calls) == 1
    area = window.docking.docks["circuit.canvas"].dockAreaWidget()
    assert area.graphicsEffect() is None
    # 內部換頁不應在工作區快照裡再淡入一次。
    old, new = QLabel("a", window), QLabel("b", window)
    new.show()
    motion.switch(old, new, gui.ctx, 1)
    assert new.graphicsEffect() is None
    assert window.workspaces.switch("builtin.code")
    assert window.findChild(motion._WorkspaceCover).interrupted
    assert window.workspaces.switch("builtin.analysis")
    qtbot.waitUntil(lambda: not motion._transition_active(window), timeout=6000)
    assert window.workspaces.current == "builtin.analysis"
    assert window.docking.docks["results.histogram"].isVisible()


def test_hidden_plot_waits_for_the_final_size_and_draws_on_show(qtbot, monkeypatch) -> None:
    view = FigureView()
    qtbot.addWidget(view)
    figure = Figure()
    figure.subplots().plot([1, 2, 3])
    view.set_figure(figure)
    canvas = view.canvas
    sizes = []
    original = canvas.draw

    def draw():
        sizes.append(canvas.size())
        original()

    monkeypatch.setattr(canvas, "draw", draw)
    for width in (320, 450, 650):
        view.resize(width, 240)
        canvas.draw_idle()
        QApplication.processEvents()
    assert not sizes
    view.show()
    qtbot.waitUntil(lambda: bool(sizes))
    assert sizes[-1] == canvas.size()


def test_return_to_the_same_plot_size_reuses_only_unchanged_data(themed, qtbot, monkeypatch):
    ctx, _ = themed
    ctx.settings.set("appearance.motion", "on")
    window = QWidget()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    qtbot.addWidget(window)
    window.resize(560, 270)
    plot = FigureView()
    plot.setParent(window)
    plot.resize(361, 243)
    figure = Figure()
    (line,) = figure.subplots().plot([1, 2, 3])
    plot.set_figure(figure)
    window.show()
    canvas = plot.canvas
    qtbot.waitUntil(lambda: hasattr(canvas, "renderer"))
    original, draws = canvas.draw, []

    def draw():
        draws.append(canvas.size())
        original()

    monkeypatch.setattr(canvas, "draw", draw)
    for changed in (False, True):
        with motion.workspace_transition(window, ctx, {}):
            plot.hide()
            plot.resize(480, 220)
            plot.show()
            plot.resize(361, 243)
            if changed:
                line.set_ydata([3, 2, 1])
                canvas.draw_idle()
        qtbot.waitUntil(lambda: not motion._transition_active(window))
        motion.grab_clear(plot)
        assert draws == ([canvas.size()] if changed else [])


def test_covered_plot_draws_once_at_final_size_with_latest_data(themed, qtbot, monkeypatch):
    class Plot(FigureView):
        def dockAreaWidget(self):
            return self

    ctx, _ = themed
    ctx.settings.set("appearance.motion", "on")
    window = QWidget()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    qtbot.addWidget(window)
    window.resize(520, 280)
    plot = Plot()
    plot.setParent(window)
    plot.setGeometry(0, 0, 340, 240)
    figure = Figure()
    patch = figure.subplots().fill_between([0, 1], 0, 1, color="blue")
    plot.set_figure(figure)
    canvas = plot.canvas
    window.show()
    qtbot.waitUntil(lambda: hasattr(canvas, "renderer"))
    draws = []
    original = canvas.draw

    def draw():
        draws.append(canvas.size())
        original()

    monkeypatch.setattr(canvas, "draw", draw)
    with motion.workspace_transition(window, ctx, {"plot": plot}):
        plot.resize(450, 240)
    # 這時仍蓋著舊圖。捲軸消失前 Qt 送來一次繪製要求，尺寸還會再變。
    motion.grab_clear(plot)
    assert not draws
    plot.resize(458, 240)
    patch.set_facecolor("red")
    canvas.draw_idle()
    qtbot.waitUntil(lambda: window.findChild(motion._TransitionLayer) is not None)
    layer = window.findChild(motion._TransitionLayer)
    assert draws == [canvas.size()]
    image = next(s.pixmap for s in layer.sprites if s.kind == "new").toImage()
    assert image.pixelColor(image.rect().center()) == QColor("red")
    layer.finish()


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5, 1.75, 2.0])
def test_snapshot_pixels_do_not_shift_at_half_pixel_boundaries(qapp, dpr):
    source = QPixmap(320, 200)
    source.fill(Qt.GlobalColor.white)
    with QPainter(source) as painter:
        for x in range(1, 320, 3):
            painter.fillRect(x, 0, 1, 200, Qt.GlobalColor.blue)
        for y in range(1, 200, 4):
            painter.fillRect(0, y, 320, 1, Qt.GlobalColor.black)
    source.setDevicePixelRatio(dpr)
    # 左上角落在半像素，或右下邊界取整後和「原點加上取整的寬高」差一個像素。
    for rect in (QRect(6, 10, 67, 31), QRect(21, 13, 65, 33), QRect(3, 7, 47, 27)):
        crop = motion._crop(source, rect)
        sprite = motion._Sprite(crop, rect, source_size=rect.size())
        reference, frame = QPixmap(source.size()), QPixmap(source.size())
        for target in (reference, frame):
            target.setDevicePixelRatio(dpr)
            target.fill(Qt.GlobalColor.red)
        with QPainter(reference) as painter:
            painter.setClipRect(rect)
            painter.drawPixmap(QPoint(), source)
        with QPainter(frame) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            sprite.paint(painter)
        assert frame.toImage() == reference.toImage(), rect


def test_incoming_panel_pixels_match_the_real_window(themed, qtbot):
    class Grid(QWidget):
        def dockAreaWidget(self):
            return self

        def paintEvent(self, _event):
            with QPainter(self) as painter:
                painter.fillRect(self.rect(), Qt.GlobalColor.white)
                for x in range(1, self.width(), 3):
                    painter.fillRect(x, 0, 1, self.height(), Qt.GlobalColor.blue)

    ctx, _ = themed
    ctx.settings.set("appearance.motion", "on")
    window = QWidget()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    qtbot.addWidget(window)
    window.resize(330, 140)
    panel, right, fixed = Grid(window), Grid(window), Grid(window)
    panel.setGeometry(21, 13, 165, 97)
    right.setGeometry(195, 13, 69, 97)
    fixed.setGeometry(274, 13, 50, 97)
    window.show()
    QApplication.processEvents()
    target = window.grab()
    reference = motion._crop(target, panel.geometry())
    # QWidget.grab() 可回傳 RGB32，透明快照則是 ARGB32。比較實際顏色與透明度。
    incoming = motion.grab_clear(panel)
    fmt = QImage.Format.Format_RGBA8888
    assert incoming.devicePixelRatio() == reference.devicePixelRatio()
    assert incoming.toImage().convertToFormat(fmt) == reference.toImage().convertToFormat(fmt)

    # 多個區域同時變動時共用一次局部繪製。每張圖仍要和最後的畫面一樣，
    # 沒動的區域不參與，而且拿來暫存的背景也不能留下舊圖。
    panel.resize(109, 97)
    right.setGeometry(139, 13, 125, 97)
    with motion.workspace_transition(window, ctx, {"left": panel, "right": right, "fixed": fixed}):
        panel.resize(165, 97)
        right.setGeometry(195, 13, 69, 97)
    qtbot.waitUntil(lambda: window.findChild(motion._TransitionLayer) is not None)
    layer = window.findChild(motion._TransitionLayer)
    sprites = [s for s in layer.sprites if s.kind == "new"]
    assert len(sprites) == 2
    for widget in (panel, right):
        rect = widget.geometry()
        shot = next(s.pixmap for s in sprites if s.rect == rect)
        expected = motion._crop(target, rect).toImage().convertToFormat(fmt)
        assert shot.toImage().convertToFormat(fmt) == expected
        center = rect.center() * layer.background.devicePixelRatio()
        assert layer.background.toImage().pixelColor(center) == motion.base_color(window, ctx)
    layer.finish()


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.75, 2.0])
def test_sparse_stretch_scan_detects_a_single_outlier(qapp, dpr) -> None:
    pm = QPixmap(420, 240)
    pm.fill(Qt.GlobalColor.white)
    with QPainter(pm) as painter:
        painter.fillRect(79, 66, 1, 1, QColor(255, 252, 255))  # 在容差內
        painter.fillRect(180, 90, 1, 1, QColor(255, 255, 251))  # 不得把筆畫拉長
    pm.setDevicePixelRatio(dpr)
    x, y = motion.stretch_bands(pm)
    assert x[0] == round(181 / dpr)
    assert y[0] == round(91 / dpr)
