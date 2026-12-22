"""結果旁的執行紀錄：完整模式直接顯示，入門模式收在展開區，兩邊都可以複製。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea

from tests.gui.test_lazy_result_panels import show
from tests.gui.test_results_round10 import give_result
from tests.gui.test_script_export import accept
from tests.gui.test_small_window import settle, visible_in
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


@pytest.fixture
def ran(gui):
    """有一筆用種子 987654 跑出來的結果。"""
    apply_bell_noise_preset(gui.ctx)
    accept(gui, 987654)
    return gui


def shown_text(view) -> str:
    return "\n".join(label.text() for label in view.findChildren(QLabel) if label.isVisible())


def scroll_bar(panel):
    area = panel.parentWidget()
    while not isinstance(area, QScrollArea):
        area = area.parentWidget()
    return area.verticalScrollBar()


def test_full_mode_shows_the_record_under_the_numbers(ran) -> None:
    numbers = show(ran, "results.numbers")
    assert numbers.record.isVisible() and numbers.record.toggle.isHidden()
    text = shown_text(numbers.record)
    for expected in (
        "987654",
        "4096",
        "optimization_level=0",
        "p1=0.01",
        ran.ctx.tr("backend.aer"),
    ):
        assert expected in text, expected
    assert not show(ran, "results.histogram").record.isVisible()  # 旁邊就有數值分頁，不重複放


def test_record_stays_with_its_result_after_the_settings_change(ran) -> None:
    numbers = show(ran, "results.numbers")
    ran.ctx.settings.set("sim.shots", 256)
    assert ran.ctx.result_state() == "stale"
    cells = shown_text(numbers.record).split("\n")
    assert cells[cells.index("shots") + 1] == "4096"


def test_copying_the_record(ran) -> None:
    numbers = show(ran, "results.numbers")
    QApplication.clipboard().clear()
    numbers.record.copy_button.click()
    copied = QApplication.clipboard().text()
    assert "seed：987654" in copied and "qiskit-aer" in copied


def test_nothing_to_show_or_copy_without_a_record(gui) -> None:
    numbers = show(gui, "results.numbers")
    assert not numbers.record.isVisible()
    assert not gui.ctx.commands.is_enabled("record.copy", gui.ctx.command_context)
    give_result(gui, noise=False)  # 手工組出來的結果沒有帶實驗設定
    assert not numbers.record.isVisible()
    assert not gui.ctx.commands.is_enabled("record.copy", gui.ctx.command_context)


def test_beginner_can_unfold_the_record_next_to_the_histogram(ran, qtbot) -> None:
    """入門工作區沒有數值分頁，紀錄要放在看得到的直方圖旁邊，而且預設收起來。"""
    ctx = ran.ctx
    ctx.run_command("ui.mode.beginner")
    hist = show(ran, "results.histogram")
    settle(qtbot, 3)
    assert hist.record.toggle.isVisible() and not hist.record.isVisible()
    hist.record.toggle.click()
    assert ctx.settings.get("ui.beginner_record") and hist.record.isVisible()
    assert "987654" in shown_text(hist.record)
    ctx.run_command("view.toggle_run_record")
    assert not hist.record.isVisible() and not hist.record.toggle.isChecked()
    ctx.run_command("ui.mode.research")
    settle(qtbot, 3)
    assert hist.record.toggle.isHidden() and not hist.record.isVisible()


def test_unfolding_the_record_does_not_squash_the_histogram(ran, qtbot) -> None:
    ran.window.resize(1280, 720)
    ran.ctx.run_command("ui.mode.beginner")
    hist = show(ran, "results.histogram")
    settle(qtbot)
    assert visible_in(hist.record.toggle, hist.parentWidget())
    before = hist.figure.height()
    hist.record.toggle.click()
    settle(qtbot)
    assert hist.figure.height() >= min(before, 200)  # 再矮，標題、圖例與長條上的數字會疊在一起
    bottom = hist.record.mapTo(hist, hist.record.rect().bottomLeft()).y()
    assert bottom <= hist.height()  # 整份紀錄都在面板裡（外層可以捲動），沒有被切掉


def test_unfolding_the_record_scrolls_to_it(ran, qtbot) -> None:
    """小視窗裡紀錄整個在圖的下方：不捲過去的話，勾了像沒有反應。新結果進來時則不亂捲。"""
    ran.window.resize(1280, 720)
    ran.ctx.run_command("ui.mode.beginner")
    hist = show(ran, "results.histogram")
    settle(qtbot)
    hist.record.toggle.click()
    settle(qtbot)
    viewport = hist.parentWidget()
    assert visible_in(hist.record.copy_button, viewport)
    scrolled = -hist.y()
    assert scrolled > 0
    hist.record.toggle.click()
    hist.record.toggle.click()
    settle(qtbot)
    bar = scroll_bar(hist)
    bar.setValue(0)
    accept(ran, 5)
    settle(qtbot)
    assert bar.value() == 0


@pytest.mark.parametrize(
    "mode, panel_id", [("research", "results.numbers"), ("beginner", "results.histogram")]
)
def test_new_result_keeps_the_reading_position(ran, qtbot, mode, panel_id) -> None:
    """看著紀錄時再按一次執行：只換內容，不能跳回面板開頭。"""
    ran.window.resize(1280, 720)
    ran.ctx.settings.set("ui.beginner_record", True)
    ran.ctx.run_command(f"ui.mode.{mode}")
    panel = show(ran, panel_id)
    settle(qtbot)
    bar = scroll_bar(panel)
    bar.setValue(bar.maximum())
    before = bar.value()
    assert before > 0
    accept(ran, 123456)  # 位數和原本的種子一樣，紀錄的高度不變
    settle(qtbot)
    assert "123456" in shown_text(panel.record)
    assert bar.value() == before


class Heights(QObject):
    """記下元件每次改變大小後的高度：一閃而過的中間狀態，等畫面穩定後就看不到了。"""

    def __init__(self, widget) -> None:
        super().__init__(widget)
        self.seen: list[int] = []
        widget.installEventFilter(self)

    def eventFilter(self, _widget, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            self.seen.append(event.size().height())
        return False


def test_histogram_is_never_squashed_while_a_new_result_comes_in(ran, qtbot) -> None:
    """實測：紀錄換新的那一瞬間高度算成 0，圖被壓到 58 px 又彈回來。"""
    ran.window.resize(1280, 720)
    ran.ctx.settings.set("ui.beginner_record", True)
    ran.ctx.run_command("ui.mode.beginner")
    hist = show(ran, "results.histogram")
    settle(qtbot)
    normal = hist.figure.height()
    heights = Heights(hist.figure)
    accept(ran, 123456)
    settle(qtbot)
    assert min(heights.seen, default=normal) >= min(normal, 200), heights.seen


def test_plugin_supplied_names_are_shown_as_plain_text(ran) -> None:
    result = ran.ctx.results.result
    result.versions = {"<b>qiskit</b>": "1"}
    numbers = show(ran, "results.numbers")
    numbers.refresh()
    assert "<b>qiskit</b> 1" in shown_text(numbers.record)
    assert all(
        label.textFormat().name == "PlainText"
        for label in numbers.record.findChildren(QLabel, "RunRecordValue")
    )
