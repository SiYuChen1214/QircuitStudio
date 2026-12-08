"""P2 第 1 批：互動狀態統一（停用、按下）、分頁列兩端被切的分頁、說明文字最後一行不只一個字。"""

from __future__ import annotations

import gc
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QToolButton,
    QWidget,
)

pytestmark = pytest.mark.gui


@pytest.fixture
def themed(qapp, paths) -> Iterator[tuple]:
    """只套用主題、不建主視窗（比 gui 快很多）。測完把樣式表清掉，不影響後面的測試。"""
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context
    from qcs.gui.theme.engine import ThemeEngine

    qapp.setStyle("Fusion")
    ctx, _host = build_context(paths, gui=True)
    load_user_data(ctx)
    theme = ThemeEngine(qapp, ctx)
    theme.apply()
    yield ctx, theme
    theme.shutdown()
    qapp.setStyleSheet("")


def controls(parent: QWidget) -> list[QWidget]:
    segment = QPushButton("Z", parent)
    segment.setProperty("qcsRole", "segment")
    segment.setCheckable(True)
    transport = QToolButton(parent)
    transport.setProperty("qcsRole", "transport")
    transport.setText(">")
    combo = QComboBox(parent)
    combo.addItem("item")
    return [
        QLineEdit("abc", parent),
        combo,
        QSpinBox(parent),
        QDoubleSpinBox(parent),
        QPlainTextEdit("text", parent),
        QCheckBox("check", parent),
        QLabel("label", parent),
        segment,
        transport,
    ]


# ── 停用 ─────────────────────────────────────────────
@pytest.mark.parametrize(
    "theme_id", ["studio-light", "studio-dark", "high-contrast-light", "emerald-dark", "light"]
)
def test_disabled_controls_switch_to_the_disabled_text_color(themed, qtbot, theme_id) -> None:
    """回歸：最上面的 `QWidget { color }` 對停用的元件也有效，以前停用的數字框（例如選了假後端時
    雜訊面板的 p₁、p₂、e）、下拉選單、勾選框看起來和可以用的時候一模一樣。停用的字色要換成
    color.text-disabled。"""
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    root = QWidget()
    qtbot.addWidget(root)
    widgets = controls(root)
    root.show()
    for w in widgets:
        w.setEnabled(False)
        w.ensurePolished()
    disabled = QColor(t["color.text-disabled"]).name()
    roles = (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText)
    for w in widgets:
        pal = w.palette()
        for role in roles:
            got = pal.color(QPalette.ColorGroup.Disabled, role).name()
            assert got == disabled, (type(w).__name__, role, got, disabled)
    # 可以用的時候還是一般的文字色：只有停用才變淡
    field = widgets[0]
    assert field.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.Text) == QColor(
        t["color.text"]
    )


def over(top: str, bottom: QColor, alpha: float) -> QColor:
    """top 以不透明度 alpha 疊在 bottom 上的顏色。"""
    color = QColor(top)
    mixed = [
        round(a * alpha + b * (1 - alpha))
        for a, b in zip(color.getRgb()[:3], bottom.getRgb()[:3], strict=True)
    ]
    return QColor(*mixed)


def distance(a: QColor, b: QColor) -> int:
    return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())


@pytest.mark.parametrize("theme_id", ["studio-light", "studio-dark", "light", "high-contrast-dark"])
def test_a_disabled_slider_greys_its_fill_but_still_shows_the_value(
    themed, qtbot, theme_id
) -> None:
    """回歸：停用的滑桿（選了假後端時雜訊面板 p₁、p₂、e 的滑桿）整支變淡，填滿的那一段卻還是
    強調色。停用時改用文字色（整支淡到 45%，看起來是灰的），和軌道的對比仍至少 2：看得出拉到哪裡。"""
    from qcs.app.style.contrast import contrast_ratio
    from qcs.gui.widgets.apple_slider import DISABLED_OPACITY, AppleSlider

    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    root = QWidget()
    root.setObjectName("SliderProbe")
    root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    root.setStyleSheet(f"QWidget#SliderProbe {{ background: {t['color.card']}; }}")
    qtbot.addWidget(root)
    slider = AppleSlider(ctx, root)
    slider.setRange(0, 100)
    slider.setValue(50)
    slider.setGeometry(10, 10, 300, slider.height())
    root.resize(320, slider.height() + 20)
    root.show()
    left, right = slider.track_span()

    def pixel(x: float) -> QColor:
        """軌道正中間那一列（軌道 4 px 高，這一列沒有反鋸齒的邊）。"""
        image = root.grab().toImage()
        return image.pixelColor(slider.mapTo(root, QPoint(int(x), slider.height() // 2)))

    assert pixel(left + 10) == QColor(t["color.accent"])  # 量對地方：可以用的時候是強調色
    slider.setEnabled(False)
    fill, track = pixel(left + 10), pixel(right - 10)
    greyed = over(t["color.text"], track, DISABLED_OPACITY)  # 填滿的那段疊在淡掉的軌道上
    tinted = over(t["color.accent"], track, DISABLED_OPACITY)
    assert distance(fill, greyed) <= 9 < distance(fill, tinted), (fill.name(), greyed.name())
    assert contrast_ratio(fill.name(), track.name()) >= 2.0


def check_pixels(box: QCheckBox, color: str) -> int:
    """勾選框內側（扣掉 2 px 邊框）接近 color 的像素數：有畫勾才會有。"""
    from PySide6.QtWidgets import QStyle, QStyleOptionButton

    option = QStyleOptionButton()
    box.initStyleOption(option)
    rect = box.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, box)
    rect = rect.adjusted(2, 2, -2, -2)
    image = box.grab().toImage()
    target = QColor(color)
    return sum(
        distance(image.pixelColor(x, y), target) <= 90
        for x in range(rect.left(), rect.right() + 1)
        for y in range(rect.top(), rect.bottom() + 1)
    )


@pytest.mark.parametrize("theme_id", ["studio-light", "studio-dark", "high-contrast-dark"])
def test_checked_boxes_draw_a_checkmark_not_just_a_filled_square(themed, qtbot, theme_id) -> None:
    """回歸（設計審查第 1 點）：勾選只填滿強調色、沒有勾，看起來像一塊色塊，也不能只靠顏色分辨。
    一般、結果比較「有雜訊」那組、停用的勾選框，勾的顏色都和填色成對。"""
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    root = QWidget()
    qtbot.addWidget(root)
    plain, noisy, disabled = (QCheckBox("check", root) for _ in range(3))
    noisy.setProperty("qcsSeries", "noisy")
    for i, box in enumerate((plain, noisy, disabled)):
        box.setChecked(True)
        box.move(0, 30 * i)
    disabled.setEnabled(False)
    root.show()
    for box in (plain, noisy, disabled):
        box.ensurePolished()
    assert check_pixels(plain, t["color.accent"]) >= 20  # 量對地方：框裡大半是填色
    assert check_pixels(plain, t["color.on-accent"]) >= 4
    assert check_pixels(noisy, t["gate.multi.on"]) >= 4
    assert check_pixels(disabled, t["color.card"]) >= 4


# ── 按下 ─────────────────────────────────────────────
def label_pixels(button: QPushButton, background: QColor) -> int:
    """按鈕中央（避開邊框）和底色明顯不同的像素數：字看得到就會有。"""
    image = button.grab().toImage()
    inset = 6
    count = 0
    for x in range(inset, image.width() - inset):
        for y in range(inset, image.height() - inset):
            c = image.pixelColor(x, y)
            diff = abs(c.red() - background.red()) + abs(c.green() - background.green())
            diff += abs(c.blue() - background.blue())
            if diff > 120:
                count += 1
    return count


@pytest.mark.parametrize("theme_id", ["studio-light", "studio-dark"])
def test_pressing_an_unselected_segment_keeps_its_label_visible(themed, qtbot, theme_id) -> None:
    """回歸：按住「沒選的那一段」時，底色被分段按鈕自己的規則蓋回白色，字卻是按下用的白字，
    整個字消失。現在按下是比滑過深一階的灰（glass.pressed），字用一般文字色。"""
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    root = QWidget()
    qtbot.addWidget(root)
    segment = QPushButton("MMMM", root)
    segment.setProperty("qcsRole", "segment")
    segment.setCheckable(True)
    segment.resize(140, 44)
    root.show()
    segment.setDown(True)
    pressed = QColor(t["glass.pressed"])
    image = segment.grab().toImage()
    assert image.pixelColor(4, image.height() // 2) == pressed  # 底色是按下的灰
    assert label_pixels(segment, pressed) > 20  # 字還在


@pytest.mark.parametrize(
    "theme_id", ["studio-light", "studio-dark", "mono-dark", "high-contrast-dark"]
)
def test_a_disabled_segment_still_shows_which_option_is_selected(themed, qtbot, theme_id) -> None:
    """回歸：已選但停用的那一段以前用 color.border 當底色，深色主題和沒選的那一段幾乎一樣
    （實驗設定勾了「兩種基底都算」時，看不出預設顯示的是 Z 還是 X）。"""
    from qcs.app.style.contrast import contrast_ratio

    ctx, _theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    root = QWidget()
    qtbot.addWidget(root)
    picked, other = QPushButton("Z", root), QPushButton("X", root)
    for button in (picked, other):
        button.setProperty("qcsRole", "segment")
        button.setCheckable(True)
        button.resize(80, 36)
        button.setEnabled(False)
    picked.setChecked(True)
    other.move(90, 0)
    root.show()

    def fill(button: QPushButton) -> str:  # 邊框裡面、字的左邊
        image = button.grab().toImage()
        return image.pixelColor(5, image.height() // 2).name()

    assert contrast_ratio(fill(picked), fill(other)) >= 1.2


# ── 分頁列兩端被切的分頁 ─────────────────────────────────
def results_outline(gui):
    """結果分頁區的外框圖層。刻意不留著區域的包裝物件（和程式平常的狀況一樣）。"""
    from qcs.gui.docking.host import FolderOutline

    for outline in gui.window.findChildren(FolderOutline):
        if "results.histogram" in [d.objectName() for d in outline.area.dockWidgets()]:
            return outline
    raise AssertionError("找不到結果分頁區")


def test_a_tab_cut_by_the_strip_edge_is_covered_even_when_nobody_holds_the_area(gui, qtbot) -> None:
    """回歸：PySide6-QtAds 的 titleBar()、tabBar() 會把傳回的物件登記成呼叫者的子物件。外框圖層寫成
    _tab_strip(self.area) 時，暫時的區域包裝物件這一行結束就被回收，分頁列跟著被標成「已刪除」，
    被切一半的分頁（1280×720 的「逐步檢」）找不到、沒被蓋住。

    要先跑一次模擬：剛開視窗時還有別的地方留著區域的包裝物件，舊的寫法也會碰巧成功、測不出來
    （實測：只開視窗、只套範本都測不出來，跑過模擬之後才會失敗）。"""
    from qcs.gui.docking.host import _tab_strip

    gui.window.resize(1280, 720)
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(
        lambda: gui.ctx.results.result is not None and not gui.ctx.results.running,
        timeout=60000,
    )
    for _ in range(10):
        QApplication.processEvents()
        qtbot.wait(30)
    outline = results_outline(gui)
    gc.collect()  # 測試自己拿過的暫時物件都先回收掉，確定沒有人留著區域
    unheld = outline.cut_tabs()  # 舊的寫法在這裡就拿不到分頁列，回傳 (None, None)
    image = gui.window.grab().toImage()  # 重畫時也一樣沒有人留著區域
    area = outline.area  # 量完上面兩個之後才留著區域
    held = outline.cut_tabs()
    assert unheld == held
    _left, right = held
    if right is None or right[1]:
        pytest.skip("這個視窗大小右端沒有被切的分頁（或被切的是目前的分頁，只淡出）")
    # 蓋住的地方（扣掉邊緣的漸層）只剩視窗底色，看不到「逐步檢」的字
    rect = right[0]
    view = _tab_strip(area).viewport()
    view_left = view.mapTo(area, QPoint(0, 0)).x()
    xs = range(max(rect.left(), view_left) + outline.COVER_LEAD + 2, view_left + view.width() - 2)
    y = rect.center().y()
    colors = {image.pixelColor(area.mapTo(gui.window, QPoint(x, y))).name() for x in xs}
    assert len(xs) > 10 and len(colors) == 1, colors


# ── 說明文字最後一行不只一個字 ─────────────────────────────
def test_keep_tail_together_glues_the_last_three_characters() -> None:
    from qcs.gui.widgets.cards import WORD_JOINER as J
    from qcs.gui.widgets.cards import keep_tail_together

    assert keep_tail_together("兩邊的結果都有。") == f"兩邊的結果都{J}有{J}。"
    assert keep_tail_together("結果都有。\n") == f"結果都{J}有{J}。\n"  # 結尾的換行保留
    assert keep_tail_together("有。") == "有。"  # 太短：不動
    # 英文只在空白處換行：空白前後不插連接符，單字本身黏起來也沒差
    assert keep_tail_together("a b c") == "a b c"
    assert keep_tail_together("run it now") == f"run it n{J}o{J}w"


def test_no_orphan_label_reports_the_plain_text(qtbot) -> None:
    from qcs.gui.widgets.cards import WORD_JOINER, EmptyState, NoOrphanLabel

    label = NoOrphanLabel()
    qtbot.addWidget(label)
    label.setText("兩邊的結果都有。")
    assert label.text() == "兩邊的結果都有。"  # 外部比對、複製文字都和一般 QLabel 一樣
    assert WORD_JOINER in QLabel.text(label)  # 實際顯示的文字有連接符
    label.setText("<b>粗體的說明文字</b>")
    assert WORD_JOINER not in QLabel.text(label)  # 富文字不動（連接符會插進標籤裡）
    empty = EmptyState("標題", "比較兩組結果時，理想那一組永遠都有。")
    qtbot.addWidget(empty)
    assert empty.body_label.text() == "比較兩組結果時，理想那一組永遠都有。"
    assert WORD_JOINER in QLabel.text(empty.body_label)
