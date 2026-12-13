"""P2 第 3a 批（第四份設計審查第 3 點）：全域的行內提示元件（InlineNotice）。

只測行為與顏色：五種語氣的底色和圖示確實來自權杖、圖示只畫一次並和第一行文字對齊、放在卡片裡也看得到、
標題留空時只剩說明、螢幕閱讀器念得到內容。不做整張圖的像素比對。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QFrame, QVBoxLayout, QWidget

from qcs.app.style.tokens import NOTICE_TONES
from qcs.gui.widgets.inline_notice import InlineNotice

pytestmark = pytest.mark.gui

THEMES = ["studio-dark", "studio-light", "high-contrast-dark", "dark"]


def distance(a: QColor, b: QColor) -> int:
    return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())


def stage(qtbot, *notices: InlineNotice, card: bool = False) -> QWidget:
    """放在一般面板，或卡片（卡片裡有一條 QFrame[qcsRole="card"] QLabel 的透明底規則）裡。"""
    root = QFrame()
    if card:
        root.setProperty("qcsRole", "card")
    layout = QVBoxLayout(root)
    for notice in notices:
        layout.addWidget(notice)
    root.setFixedWidth(340)
    qtbot.addWidget(root)
    root.show()
    qtbot.waitExposed(root)
    QApplication.processEvents()
    return root


def icon_pixels(notice: InlineNotice, color: str) -> list[tuple[int, int]]:
    """圖示範圍裡和圖示色接近的像素（反鋸齒的邊緣不算）。"""
    image = notice.icon.grab().toImage()
    target = QColor(color)
    return [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if distance(image.pixelColor(x, y), target) < 60
    ]


@pytest.mark.parametrize("theme_id", THEMES)
@pytest.mark.parametrize("card", [False, True])
def test_each_tone_paints_its_own_background_and_icon(themed, qtbot, theme_id, card) -> None:
    ctx, theme = themed
    ctx.settings.set("appearance.theme", theme_id)
    t = theme.tokens
    notices = [InlineNotice(tone, f"標題 {tone}", "一行說明。") for tone in NOTICE_TONES]
    _root = stage(qtbot, *notices, card=card)
    for notice in notices:
        tone = notice.tone()
        image = notice.grab().toImage()
        # 右邊中間：圓角只在四個角，那裡是純底色
        bg = image.pixelColor(image.width() - 4, image.height() // 2)
        assert distance(bg, QColor(t[f"notice.{tone}.bg"])) <= 6, (tone, bg.name())
        assert notice.title_label.palette().color(notice.title_label.foregroundRole()).name() == (
            QColor(t[f"notice.{tone}.text"]).name()
        )
        # 圖示真的畫出來了（卡片的透明底規則沒有把它蓋掉）
        assert len(icon_pixels(notice, t[f"notice.{tone}.icon"])) >= 8, tone


def assert_first_line_aligned(notice: InlineNotice) -> None:
    # 中英混排的標題在窄欄可能換行。先確認文字沒有被壓扁或拉高，再量第一行而非整段的中心。
    first = notice.title_label if notice.title() else notice.text_label
    for label in (notice.title_label, notice.text_label):
        if label.isVisible():
            assert label.height() == label.heightForWidth(label.width())
    first_mid = first.geometry().top() + (first.fontMetrics().height() - 1) // 2
    assert abs(notice.icon.geometry().center().y() - first_mid) <= 1


def test_the_icon_is_drawn_once_and_lines_up_with_the_first_line(themed, qtbot) -> None:
    """回歸：background-repeat 寫在另一條規則時，Qt 不合併，圖示會上下重複貼兩次。"""
    ctx, theme = themed
    ctx.settings.set("appearance.theme", "studio-light")
    t = theme.tokens
    notice = InlineNotice("info", "雜訊來自假後端 FakeManilaV2", "下面的數值都不套用。" * 4)
    _root = stage(qtbot, notice)
    size = int(t["notice.icon-size"])
    rows = sorted({y for _, y in icon_pixels(notice, t["notice.info.icon"])})
    # grab 的列號是實體像素，樣式權杖和元件的幾何位置則是邏輯像素。
    dpr = notice.icon.devicePixelRatioF()
    assert rows and (rows[-1] - rows[0]) / dpr <= size, rows
    assert abs((rows[0] + rows[-1] + 1) / (2 * dpr) - notice.icon.height() / 2) <= 1
    assert_first_line_aligned(notice)
    # 圖示和文字之間有間距（樣式表的 margin-right），文字不會貼著圖示
    gap = notice.title_label.geometry().left() - (notice.icon.geometry().left() + size)
    assert gap >= int(t["space.2"]) - 1


def test_padding_comes_from_the_style_sheet(themed, qtbot) -> None:
    _ctx, theme = themed
    t = theme.tokens
    notice = InlineNotice("neutral", "標題", "說明")
    _root = stage(qtbot, notice)
    assert notice.layout().contentsMargins().left() == 0
    assert notice.icon.geometry().left() == int(t["space.3"])
    assert notice.icon.geometry().top() == int(t["space.2"])


def test_title_or_text_can_be_left_out_and_screen_readers_get_the_content(themed, qtbot) -> None:
    only_text = InlineNotice("neutral", "", "只有一行說明。")
    full = InlineNotice("warning", "這個規則不會作用", "目標閘不在電路裡。")
    _root = stage(qtbot, only_text, full)
    assert not only_text.title_label.isVisible() and only_text.text_label.isVisible()
    assert only_text.accessibleName() == "只有一行說明。"
    assert only_text.accessibleDescription() == ""
    assert full.accessibleName() == "這個規則不會作用"
    assert full.accessibleDescription() == "目標閘不在電路裡。"
    # 標題留空時，圖示對齊說明的第一行
    assert (
        abs(
            only_text.icon.geometry().center().y()
            - only_text.text_label.geometry().top()
            - only_text.text_label.fontMetrics().height() / 2
        )
        <= 1.5
    )


def test_changing_the_tone_restyles_the_notice(themed, qtbot) -> None:
    ctx, theme = themed
    ctx.settings.set("appearance.theme", "studio-dark")
    t = theme.tokens
    notice = InlineNotice("info", "標題", "說明")
    _root = stage(qtbot, notice)
    notice.set_message("error", "讀不到設定檔", "檔案格式不對。")
    QApplication.processEvents()
    image = notice.grab().toImage()
    bg = image.pixelColor(image.width() - 4, image.height() // 2)
    assert distance(bg, QColor(t["notice.error.bg"])) <= 6
    assert notice.property("qcsTone") == "error" and notice.icon.property("qcsTone") == "error"


def test_names_with_angle_brackets_show_literally(themed, qtbot) -> None:
    notice = InlineNotice("info", "後端 <FakeManilaV2>", "")
    _root = stage(qtbot, notice)
    assert notice.title_label.textFormat() == Qt.TextFormat.PlainText


def test_an_unknown_tone_is_rejected(qapp) -> None:
    with pytest.raises(ValueError):
        InlineNotice("danger")


def test_the_icon_stays_aligned_after_the_font_size_changes(themed, qtbot) -> None:
    """換字級時外框可能比裡面的標籤先收到事件，會用到舊的行高：換完之後圖示仍要和第一行對齊。"""
    ctx, theme = themed
    notice = InlineNotice("info", "雜訊來自假後端 FakeManilaV2", "下面的數值都不套用。")
    _root = stage(qtbot, notice)
    ctx.settings.set("appearance.font_size", 20)
    for _ in range(4):
        QApplication.processEvents()
    size = int(theme.tokens["notice.icon-size"])
    assert size == round(20 * 1.15)
    icon = notice.icon
    margins = icon.contentsMargins()
    assert icon.width() - margins.left() - margins.right() == size
    assert icon.height() == max(notice.title_label.fontMetrics().height(), size)
    assert_first_line_aligned(notice)


def test_extra_height_stays_below_the_text_and_wrapping_can_shrink(themed, qtbot) -> None:
    notice = InlineNotice("info", "標題", "說明")
    root = stage(qtbot, notice)
    root.resize(root.width(), 360)
    QApplication.processEvents()
    # 單行標題仍直接比兩個元件的中心；多餘高度不可讓標題垂直置中而離開圖示。
    icon_mid = notice.icon.geometry().center().y()
    assert abs(icon_mid - notice.title_label.geometry().center().y()) <= 1
    assert_first_line_aligned(notice)

    notice.set_message("info", "", "這段文字在窄欄需要換行。" * 5)
    QApplication.processEvents()
    assert_first_line_aligned(notice)
    narrow_height = notice.minimumSizeHint().height()
    root.setFixedWidth(720)
    QApplication.processEvents()
    assert_first_line_aligned(notice)
    assert notice.minimumSizeHint().height() < narrow_height
