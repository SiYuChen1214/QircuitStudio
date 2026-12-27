"""資料表的共用規則：一種字型、表頭和欄位靠同一側、數字對齊小數點、欄寬不截斷也不跳動。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QItemSelectionModel, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QHelpEvent, QImage
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
)

from qcs.gui.dialogs.keymap_dialog import KeymapDialog
from qcs.gui.widgets.data_table import MARK, NAME, NUMBER, TEXT, DataTable
from qcs.gui.widgets.scroll_fade import ScrollFade

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("layout_font")]
BLOCK = "\u2588"  # 實心方塊：左右沒有留白，看得到文字真正從哪裡開始、到哪裡結束


def show(table: QTableWidget, width: int = 480, height: int = 200) -> QTableWidget:
    table.resize(width, height)
    table.show()
    QApplication.processEvents()
    return table


def ink(image: QImage, rect: QRect) -> tuple[int, int]:
    """這個範圍裡文字的左右邊界（像素）。背景色取範圍的左上角。"""
    background = image.pixel(rect.topLeft())
    found = [
        x
        for x in range(rect.left(), rect.right() + 1)
        if any(image.pixel(x, y) != background for y in range(rect.top(), rect.bottom() - 1))
    ]
    return found[0], found[-1]


@pytest.fixture
def table(themed):
    made: list[QTableWidget] = []

    def make(columns, rows=(), **options) -> DataTable:
        t = DataTable(themed.ctx, "TryTable", columns, **options)
        t.setRowCount(len(rows))
        for r, texts in enumerate(rows):
            for c, text in enumerate(texts):
                t.put(r, c, text)
        t.fit()
        made.append(t)
        return t

    yield make
    for t in made:
        t.close()
        t.deleteLater()


def test_header_text_is_flush_with_the_cells_below_it(table) -> None:
    """文字欄對齊左邊、數字欄對齊右邊；以前表頭一律置中，和底下的內容對不起來。"""
    t = table([(BLOCK, TEXT), (BLOCK, NUMBER)], [(BLOCK, BLOCK), ("", "")])
    t.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # 焦點外框會被當成文字的邊緣
    show(t)
    header = t.horizontalHeader()
    heads = header.viewport().grab().toImage()
    cells = t.viewport().grab().toImage()
    for column, side in ((0, 0), (1, 1)):
        x, w = t.columnViewportPosition(column), t.columnWidth(column)
        head = ink(heads, QRect(x, 0, w, header.height() - 2))
        cell = ink(cells, QRect(x, 0, w, t.rowHeight(0) - 2))
        assert abs(head[side] - cell[side]) <= 1, (column, head, cell)


def test_a_mark_column_is_centred_together_with_its_header(table) -> None:
    t = table([("等價", MARK)], [("✓",)])
    centre = Qt.AlignmentFlag.AlignHCenter
    assert t.item(0, 0).textAlignment() & centre
    assert t.horizontalHeaderItem(0).textAlignment() & centre


@pytest.mark.parametrize("theme", ["studio-light", "emerald-dark", "clay-light"])
def test_every_digit_is_equally_wide_so_decimal_points_line_up(themed, table, theme) -> None:
    """Inter 這類字型的數字預設寬窄不一（1 比 0 窄四成），小數點就對不齊。"""
    t = show(table([("p", NUMBER)], [("0.1111",)]))
    themed.ctx.settings.set("appearance.theme", theme)
    QApplication.processEvents()
    metrics = QFontMetricsF(t.font())
    assert len({round(metrics.horizontalAdvance(d), 2) for d in "0123456789"}) == 1
    assert t.font().family() == QApplication.font().family()  # 換主題時字型跟著換
    assert t.font().pixelSize() == QApplication.font().pixelSize()


def cell_image(t: DataTable, row: int, column: int) -> QImage:
    return t.viewport().grab(t.visualItemRect(t.item(row, column))).toImage()


def test_negative_numbers_are_drawn_with_a_minus_sign_as_wide_as_plus(table) -> None:
    """鍵盤上的 - 只有數字的六成寬，複數的實部會對不齊。文字欄的連字號不動。"""
    t = table([("名稱", TEXT), ("值", NUMBER)], [("X-Y", "-0.5000"), ("X−Y", "−0.5000"), ("", "")])
    t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    show(t)
    assert cell_image(t, 0, 1) == cell_image(t, 1, 1)
    assert cell_image(t, 0, 0) != cell_image(t, 1, 0)
    metrics = QFontMetricsF(t.font())
    assert metrics.horizontalAdvance("−") == pytest.approx(metrics.horizontalAdvance("+"))


def test_copied_numbers_keep_the_keyboard_minus_sign(table, qtbot) -> None:
    """− 只是畫面上的樣子。複製整列出去時，數值欄仍保留鍵盤減號，貼進 Python 或試算表才讀得懂。"""
    t = show(table([("名稱", TEXT), ("值", NUMBER)], [("a", "-0.5000")]))
    t.setCurrentCell(0, 1)
    qtbot.keyClick(t, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    copied = QApplication.clipboard().text()
    assert copied == "a\t-0.5000"
    assert float(copied.split("\t")[1]) == -0.5


def test_an_empty_table_that_cannot_be_selected_has_no_row_to_copy(table) -> None:
    """沒有目前的列時不能算成第 -1 列，複製出一串空白的 Tab。"""
    t = show(table([("名稱", TEXT), ("值", NUMBER)]))
    t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    assert t.selected_rows_tsv() == ""


def test_a_narrow_table_scrolls_instead_of_cutting_numbers(table) -> None:
    rows = [("布洛赫向量 q[0]", "(0.707, 0.000, 0.707)", "(0.000, 0.000, 1.000)")]
    t = show(table([("指標", TEXT), ("作用前", NUMBER), ("作用後", NUMBER)], rows), width=240)
    for c in range(3):
        assert t.columnWidth(c) >= t.sizeHintForColumn(c)
    assert t.horizontalScrollBar().maximum() > 0


LONG_NAME = "Command with a rather long name"
COLUMNS = [("Command", NAME), ("Keys", TEXT), ("Default", TEXT)]
COMMANDS = [(LONG_NAME, "Ctrl+Shift+F5", "F5"), ("Undo", "Ctrl+Z", "Ctrl+Z")]


def natural_widths(table, columns, rows) -> list[int]:
    """每一欄剛好放得下內容的寬度：不能縮短的欄（TEXT）窄到要捲動時，就是這個寬度。"""
    t = show(table([(label, TEXT) for label, _kind in columns], rows), 60)
    return [t.columnWidth(c) for c in range(t.columnCount())]


def hover(qtbot, t: DataTable, row: int, column: int) -> str:
    """滑鼠停在某一格上，回傳看到的提示。"""
    QToolTip.hideText()
    # 收起來有一點延遲，而且關閉後要等 Qt 刪掉那個元件，text() 才不會回傳上一次的文字
    qtbot.waitUntil(lambda: not QToolTip.text())
    spot = t.visualItemRect(t.item(row, column)).center()
    where = t.viewport().mapToGlobal(spot)
    QApplication.sendEvent(t.viewport(), QHelpEvent(QEvent.Type.ToolTip, spot, where))
    return QToolTip.text()


def test_a_name_gives_way_before_other_columns_leave_the_screen(table, qtbot) -> None:
    """命令名稱很長時，右邊的快捷鍵仍然要看得到；名稱縮成「…」，停著看得到全文。"""
    name, *others = natural_widths(table, COLUMNS, COMMANDS)
    t = show(table(COLUMNS, COMMANDS), 600)
    frame = t.width() - t.viewport().width()
    show(t, frame + sum(others) + round(name * 0.7))
    assert t.horizontalScrollBar().maximum() == 0
    assert [t.columnWidth(1), t.columnWidth(2)] == others
    assert hover(qtbot, t, 0, 0) == LONG_NAME
    assert hover(qtbot, t, 1, 0) == ""  # 沒有縮短的不用提示
    assert hover(qtbot, t, 0, 1) == ""


def test_a_name_is_never_squeezed_to_a_few_letters(table) -> None:
    """縮到一半還放不下就停在一半，其餘的左右捲動。以前這時會整個放棄縮短，右邊的欄反而離得更遠。"""
    name, *others = natural_widths(table, COLUMNS, COMMANDS)
    t = show(table(COLUMNS, COMMANDS), 600)
    frame = t.width() - t.viewport().width()
    show(t, frame + sum(others) + round(name * 0.3))
    assert t.horizontalScrollBar().maximum() > 0
    assert [t.columnWidth(1), t.columnWidth(2)] == others
    assert t.columnWidth(0) == pytest.approx(name / 2, abs=1)


def test_one_very_long_name_does_not_claim_half_the_table(table) -> None:
    """一個特別長的名稱，一半也還是很長。縮到約 12 個字寬就認得出來，寬度留給別的欄。"""
    rows = [(f"{LONG_NAME}, {LONG_NAME}, {LONG_NAME}", "Ctrl+Shift+F5", "F5"), *COMMANDS]
    _name, *others = natural_widths(table, COLUMNS, rows)
    t = show(table(COLUMNS, rows), 600)
    frame, em = t.width() - t.viewport().width(), t.fontInfo().pixelSize()
    show(t, frame + sum(others) + 13 * em)
    assert t.horizontalScrollBar().maximum() == 0
    assert [t.columnWidth(1), t.columnWidth(2)] == others


@pytest.mark.parametrize(("size", "visible"), [(14, 4), (20, 3)])
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_shortcut_column_is_visible_in_the_default_dialog(
    themed, qtbot, language, size, visible
) -> None:
    """最大字級時只有最後的「預設」欄可以要捲動才看得完；目前的快捷鍵一定要看得到。"""
    themed.ctx.catalog.load(language)
    themed.ctx.settings.set("appearance.font_size", size)
    dialog = KeymapDialog(themed.ctx)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    table = dialog.table
    assert sum(table.columnWidth(c) for c in range(visible)) <= table.viewport().width()


def test_spare_width_is_shared_by_all_columns(table) -> None:
    """以前多的寬度全給最後一欄，靠右的數字就被推到老遠。"""
    t = show(table([("a", TEXT), ("b", NUMBER), ("c", NUMBER)], [("1", "2", "3")]), width=600)
    widths = [t.columnWidth(c) for c in range(3)]
    assert sum(widths) == t.viewport().width()
    assert max(widths) - min(widths) <= 2
    t.resize(900, 200)
    QApplication.processEvents()
    assert sum(t.columnWidth(c) for c in range(3)) == t.viewport().width()


def test_one_column_can_take_all_the_spare_width(table) -> None:
    t = show(table([("命令", TEXT), ("按鍵", TEXT)], [("復原", "Ctrl+Z")], stretch=0), width=600)
    narrow = show(table([("命令", TEXT), ("按鍵", TEXT)], [("復原", "Ctrl+Z")]), width=60)
    assert t.columnWidth(1) == narrow.columnWidth(1)  # 只有自己需要的寬度
    assert t.columnWidth(0) + t.columnWidth(1) == t.viewport().width()


def test_a_long_column_name_takes_no_more_room_than_its_text(table) -> None:
    """Qt 量欄名時另外多留 8 px。相位表有四欄是欄名比內容寬，加起來就把最後一欄推出畫面。"""
    t = show(table([(BLOCK * 6, NUMBER), ("b", TEXT)], [("1", "1")], stretch=1))
    header = t.horizontalHeader()
    heads = header.viewport().grab().toImage()
    right = ink(heads, QRect(0, 0, t.columnWidth(0), header.height() - 2))
    blank_left, blank_right = right[0], t.columnWidth(0) - 1 - right[1]
    assert blank_left == pytest.approx(blank_right, abs=1)


def test_a_reserved_width_keeps_columns_still_when_a_sign_appears(table) -> None:
    """逐步播放時正負號一直變，欄寬跟著內容的話整張表會左右抖。"""
    t = show(table([("前", NUMBER), ("後", NUMBER)], [("0.0000", "0.0000")]), width=120)
    t.reserve(0, "−0.0000")
    t.fit()
    before = t.columnViewportPosition(1)
    t.put(0, 0, "-0.7071")
    t.fit()
    assert t.columnViewportPosition(1) == before


def test_a_table_wider_than_its_frame_fades_at_the_right_edge(table) -> None:
    """捲軸是隱藏的：沒有提示的話，右邊的欄像是不存在。"""
    t = show(table([("a", NUMBER), ("b", NUMBER)], [("0.1234567", "0.1234567")]), width=130)
    fade = t.findChild(ScrollFade)
    assert fade.isVisible()
    t.resize(600, 200)
    QApplication.processEvents()
    assert not fade.isVisible()


def test_hiding_a_column_gives_its_room_to_the_others(table) -> None:
    t = show(table([("a", TEXT), ("b", NUMBER), ("c", NUMBER)], [("1", "2", "3")]), width=600)
    t.setColumnHidden(1, True)
    t.fit()
    assert t.columnWidth(0) + t.columnWidth(2) == t.viewport().width()


def test_row_height_follows_the_font_size(themed, table) -> None:
    t = show(table([("a", TEXT)], [("量子",), ("位元",)]))
    small = t.rowHeight(0)
    themed.ctx.settings.set("appearance.font_size", 20)
    QApplication.processEvents()
    assert t.rowHeight(0) > small
    assert t.rowHeight(0) >= QFontMetricsF(t.font()).height() + 4  # 大字級時上下仍有空隙


def test_changing_the_font_size_refits_the_columns(themed, table) -> None:
    t = show(table([("值", NUMBER), ("值", NUMBER)], [("0.70710678", "0.70710678")]), width=100)
    themed.ctx.settings.set("appearance.font_size", 20)
    QApplication.processEvents()
    for c in range(2):
        assert t.columnWidth(c) >= t.sizeHintForColumn(c)


def test_a_selected_row_ignores_the_colours_of_its_cells(themed, table) -> None:
    """相位 0 的文字色就是強調色，和選取長條一樣，選到那一列時數字整個消失。"""
    t = show(table([("φ", NUMBER)], [("0.0000π",), ("0.0000π",)]))
    t.item(0, 0).setForeground(QColor(themed.theme.tokens["color.accent"]))
    t.item(0, 0).setBackground(QColor("#ff00ff"))
    t.selectRow(0)
    plain = cell_image(t, 0, 0)
    t.item(0, 0).setData(Qt.ItemDataRole.ForegroundRole, None)
    t.item(0, 0).setData(Qt.ItemDataRole.BackgroundRole, None)
    assert plain == cell_image(t, 0, 0)  # 和沒有自己顏色的格子畫得一模一樣


def test_dimmed_cells_follow_the_theme(themed, table) -> None:
    """停用的雜訊規則淡一階。以前記下填表當時的顏色，換成深色主題後幾乎看不見。"""
    t = table([("通道", TEXT)], [("",)])
    t.put(0, 0, BLOCK * 3, dim=True)
    show(t)
    for theme in ("studio-light", "studio-dark"):
        themed.ctx.settings.set("appearance.theme", theme)
        QApplication.processEvents()
        image = cell_image(t, 0, 0)
        middle = image.pixelColor(12 + t.columnViewportPosition(0), image.height() // 2)
        assert middle.name() == QColor(themed.theme.tokens["color.text-muted"]).name(), theme


def test_missing_values_are_drawn_in_the_muted_colour(themed, table) -> None:
    themed.ctx.settings.set("appearance.theme", "studio-light")
    t = show(table([("a", NUMBER), ("b", NUMBER)], [("—", "—"), ("8", "8")]))
    t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    image = t.viewport().grab().toImage()

    def darkest(row: int) -> int:
        y0 = t.rowViewportPosition(row) + 2
        return min(
            QColor(image.pixel(x, y)).lightness()
            for x in range(t.columnWidth(0))
            for y in range(y0, y0 + t.rowHeight(row) - 4)
        )

    assert darkest(0) > darkest(1) + 20
    assert abs(darkest(0) - QColor(themed.theme.tokens["color.text-muted"]).lightness()) < 25


def test_row_labels_have_no_dark_strip_below_them(themed) -> None:
    """外掛自己開的表格常留著直排表頭：最後一列下面的空白以前是一塊視窗底色，貼在圓角表格裡。"""
    t = QTableWidget(1, 1)
    t.setItem(0, 0, QTableWidgetItem("x"))
    show(t, 300, 260)
    image = t.grab().toImage()
    label = t.verticalHeader()
    y = label.y() + label.height() - 20
    below_label = image.pixel(label.x() + label.width() // 2, y)
    below_cell = image.pixel(t.viewport().x() + 40, y)
    assert below_label == below_cell
    t.close()


def test_keyboard_focus_outlines_the_row_instead_of_a_grey_box_on_one_cell(themed, table) -> None:
    """選取是整列的，焦點也要是整列的。Qt 預設在第一格畫一塊方形的灰底。"""
    themed.ctx.settings.set("appearance.theme", "studio-light")
    t = table([("a", TEXT), ("b", TEXT)], [("", ""), ("", ""), ("", "")])
    show(t)
    t.activateWindow()
    t.setFocus()
    t.selectionModel().setCurrentIndex(
        t.model().index(1, 0), QItemSelectionModel.SelectionFlag.NoUpdate
    )
    QApplication.processEvents()
    assert t.hasFocus() and not t.selectedItems()
    image = t.viewport().grab().toImage()
    ring = QColor(themed.theme.tokens["color.focus-ring"]).rgb()
    plain = image.pixel(t.columnWidth(0) // 2, t.rowHeight(0) // 2)
    top, height = t.rowViewportPosition(1), t.rowHeight(1)
    for column in range(2):  # 每一格的中間都有上緣的外框，格子裡沒有灰底
        x = t.columnViewportPosition(column) + t.columnWidth(column) // 2
        assert ring in {image.pixel(x, y) for y in range(top, top + 6)}, column
        assert image.pixel(x, top + height // 2) == plain


def checks(ctx, states: list[bool]) -> DataTable:
    t = DataTable(ctx, "TryChecks", [("啟用", MARK), ("名稱", TEXT)])
    t.setRowCount(len(states))
    for r, on in enumerate(states):
        t.put_check(r, 0, on)
        t.put(r, 1, f"規則 {r + 1}")
    return show(t)


def test_check_boxes_in_tables_match_the_other_check_boxes(themed) -> None:
    themed.ctx.settings.set("appearance.theme", "studio-light")
    t = checks(themed.ctx, [True])
    box = QCheckBox()
    box.setChecked(True)
    box.show()
    QApplication.processEvents()
    accent = QColor(themed.theme.tokens["color.accent"]).rgb()

    def filled(widget) -> int:
        image = widget.grab().toImage()
        return sum(
            image.pixel(x, y) == accent for x in range(image.width()) for y in range(image.height())
        )

    assert filled(box) > 80
    assert abs(filled(t.viewport()) - filled(box)) <= 8  # 圓角的邊緣和各自的底色混合，差幾個像素
    box.close()
    t.close()


def test_a_check_box_is_centred_under_its_header(themed) -> None:
    themed.ctx.settings.set("appearance.theme", "studio-light")
    t = checks(themed.ctx, [False, False])
    left, right = ink(t.viewport().grab().toImage(), QRect(0, 0, t.columnWidth(0), 28))
    assert abs((left + right) / 2 - t.columnWidth(0) / 2) <= 1
    t.close()


def test_the_check_box_is_still_readable_on_the_selected_row(themed) -> None:
    """選取的長條和勾選框同是強調色：框外要留一圈淺色，才看得出有沒有勾。"""
    themed.ctx.settings.set("appearance.theme", "studio-light")
    t = checks(themed.ctx, [True, False])
    accent = QColor(themed.theme.tokens["color.accent"]).rgb()
    for row in range(2):
        t.selectRow(row)
        QApplication.processEvents()
        image = t.viewport().grab().toImage()
        y = t.rowViewportPosition(row) + t.rowHeight(row) // 2
        across = [image.pixel(x, y) == accent for x in range(t.columnWidth(0))]
        first, last = across.index(False), len(across) - 1 - across[::-1].index(False)
        assert 18 <= last - first <= 28  # 長條、一圈淺色、勾選框、一圈淺色、長條
    t.close()


def test_space_toggles_the_check_box_of_the_current_row(themed, qtbot) -> None:
    """選取是整列的：游標停在名稱那一欄時，空白鍵也要能勾選。"""
    t = checks(themed.ctx, [True, False])
    t.setCurrentCell(1, 1)
    qtbot.keyClick(t, Qt.Key.Key_Space)
    assert t.item(1, 0).checkState() == Qt.CheckState.Checked
    assert t.item(0, 0).checkState() == Qt.CheckState.Checked
    qtbot.keyClick(t, Qt.Key.Key_Space)
    assert t.item(1, 0).checkState() == Qt.CheckState.Unchecked
    t.close()


def test_clicking_the_check_box_toggles_it_once(themed, qtbot) -> None:
    t = checks(themed.ctx, [True, False])
    centre = t.visualItemRect(t.item(1, 0)).center()
    qtbot.mouseClick(t.viewport(), Qt.MouseButton.LeftButton, pos=centre)
    assert t.item(1, 0).checkState() == Qt.CheckState.Checked
    t.close()


def test_a_button_in_a_cell_is_shown_whole_at_any_font_size(themed, table) -> None:
    """按鈕比一列文字高：列高固定的話，按鈕會疊到下一列，字也被切掉。"""
    t = show(table([("名稱", TEXT), ("", TEXT)], [("a", ""), ("b", "")], stretch=0), height=300)
    for size in (14, 20):
        themed.ctx.settings.set("appearance.font_size", size)
        buttons = [QPushButton("編輯"), QPushButton("編輯")]
        with t.filling():  # 視窗已經顯示時重填（重新載入片段）也要對
            for row, button in enumerate(buttons):
                t.put_widget(row, 1, button)
        QApplication.processEvents()
        for row, button in enumerate(buttons):
            hint = button.sizeHint()
            assert button.width() >= hint.width() and button.height() >= hint.height(), size
            top = button.mapTo(t.viewport(), QPoint(0, 0)).y()
            assert top >= t.rowViewportPosition(row)
            assert top + button.height() < t.rowViewportPosition(row) + t.rowHeight(row)
    themed.ctx.settings.set("appearance.font_size", 14)  # 內容沒有重填，只換字級
    QApplication.processEvents()
    assert all(b.height() >= b.sizeHint().height() for b in buttons)


def test_every_table_is_built_with_the_shared_component() -> None:
    """直接用 QTableWidget 開的表格沒有共用的字型、對齊與欄寬規則，看起來就會和別的不一樣。"""
    root = Path(__file__).resolve().parents[2]
    sources = [p for folder in ("qcs", "plugins") for p in (root / folder).rglob("*.py")]
    assert len(sources) > 100
    direct = [
        p.relative_to(root).as_posix()
        for p in sources
        if re.search(r"= QTableWidget\(", p.read_text(encoding="utf-8"))
    ]
    assert direct == []


def test_a_table_can_show_an_exact_number_of_rows_at_any_font_size(themed, table) -> None:
    t = table([("a", TEXT)], [("量子",)] * 5)
    t.show_rows(5, exactly=True)
    show(t, height=t.maximumHeight())
    for size in (14, 20, 12):
        themed.ctx.settings.set("appearance.font_size", size)
        QApplication.processEvents()
        assert t.verticalScrollBar().maximum() == 0, size  # 最後一列沒有被切掉
        spare = t.viewport().height() - 5 * t.rowHeight(0)
        assert 0 <= spare <= 4, size  # 底下也沒有空一條
