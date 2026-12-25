"""「數值」與「狀態向量」分頁：統計卡、沒有數值時的原因、理想態標示、表格不被切掉、相位顏色。"""

from __future__ import annotations

import numpy as np
import pytest

from qcs.core.sim import SimResult
from qcs.core.sim.service import MAX_FIDELITY_QUBITS, BasisResult

pytestmark = pytest.mark.gui

S = 1 / np.sqrt(2)


def numbers_panel(gui):
    """像使用者一樣把這個面板的分頁切到前面再讀內容：看不到的結果面板不會重畫（等切換出來才畫）。"""
    from PySide6.QtWidgets import QApplication

    dock = gui.window.docking.docks["results.numbers"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def sv_panel(gui):
    """像使用者一樣把這個面板的分頁切到前面再讀內容：看不到的結果面板不會重畫（等切換出來才畫）。"""
    from PySide6.QtWidgets import QApplication

    dock = gui.window.docking.docks["results.statevector"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def basis_result(basis: str, *, noisy: bool) -> BasisResult:
    counts = {"00": 2048, "11": 2048}
    return BasisResult(
        basis=basis,
        ideal_counts=counts,
        noisy_counts={"00": 1900, "11": 1900, "01": 148, "10": 148} if noisy else None,
        ideal_parity=1.0,
        noisy_parity=-0.875 if noisy else None,
        noisy_odd_probability=0.9375 if noisy else None,
    )


def give_result(gui, *, noise=True, bases=("Z", "X"), fidelity=0.995, **extra) -> SimResult:
    ctx = gui.ctx
    extra.setdefault("statevector", np.array([S, 0, 0, S], dtype=complex))
    result = SimResult(
        revision=ctx.document.revision,
        num_qubits=2,
        shots=4096,
        seed=42,
        noise_enabled=noise,
        fidelity=fidelity if noise else None,
        bases={b: basis_result(b, noisy=noise) for b in bases},
        elapsed=0.3,
        **extra,
    )
    assert ctx.results.accept_result(result, ctx.document.revision)
    return result


# ── 數值：統計卡 ──────────────────────────────────────────
def test_numbers_are_four_stat_cards_with_a_line_of_explanation(gui) -> None:
    give_result(gui)
    panel = numbers_panel(gui)
    assert list(panel.stat_cards) == ["fidelity", "zz", "xx", "odd"]
    assert all(card.property("qcsRole") == "stat-card" for card in panel.stat_cards.values())
    assert panel.values["fidelity"].text() == "0.9950"
    assert panel.values["zz"].text() == "-0.875" and panel.values["xx"].text() == "-0.875"
    assert panel.values["odd"].text() == "93.75%"  # 機率用百分比
    # 保真度到底是什麼：和誰比、含不含讀取錯誤，直接寫在卡片上
    assert "理想末態" in panel.subtitles["fidelity"].text()
    assert "不含讀取錯誤" in panel.subtitles["fidelity"].text()
    assert "含雜訊與讀取錯誤" in panel.subtitles["zz"].text()
    assert panel.meta.text() == "shots 4096 · seed 42 · 耗時 0.30 秒"


def test_stat_cards_and_values_have_a_tooltip_with_the_full_definition(gui) -> None:
    give_result(gui)
    panel = numbers_panel(gui)
    for key in panel.KEYS:
        assert panel.stat_cards[key].toolTip() == panel.values[key].toolTip() != ""
    assert "|Φ⟩" in panel.values["fidelity"].toolTip()


# ── 數值：「—」要說明原因 ───────────────────────────────────
def test_a_missing_value_says_why_when_noise_is_off(gui) -> None:
    give_result(gui, noise=False)
    panel = numbers_panel(gui)
    # 保真度是「含雜訊 vs 理想」，沒有雜訊就沒有可比的東西；其餘三項改顯示理想值（見下一個測試）
    assert panel.values["fidelity"].text() == "—"
    assert panel.subtitles["fidelity"].text() == "雜訊已關閉，沒有含雜訊的數值"


def test_ideal_mode_shows_analytic_values_and_the_sampled_ones(gui) -> None:
    """實測：理想模式下「數值」頁全是「—」，使用者以為壞了。理想純態有解析值，取樣值一起列出。"""
    give_result(gui, noise=False)
    panel = numbers_panel(gui)
    assert panel.values["zz"].text() == "+1.000"
    assert panel.values["xx"].text() == "+1.000"
    assert panel.values["odd"].text() == "0.00%"
    for key in ("zz", "xx", "odd"):
        sub = panel.subtitles[key].text()
        assert "解析" in sub and "取樣" in sub and "4096" in sub


def test_ideal_mode_without_a_final_state_shows_sampled_values(gui) -> None:
    give_result(gui, noise=False, statevector=None)
    panel = numbers_panel(gui)
    assert panel.values["zz"].text() == "+1.000"  # ideal_parity=1.0（取樣）
    assert "取樣" in panel.subtitles["zz"].text()
    assert "解析" in panel.subtitles["zz"].text()  # 說明為什麼沒有解析值


def test_a_missing_value_says_which_basis_was_not_measured(gui) -> None:
    give_result(gui, bases=("Z",))
    panel = numbers_panel(gui)
    assert panel.values["xx"].text() == "—"
    assert "沒有量 X 基底" in panel.subtitles["xx"].text()
    assert "兩種基底都計算" in panel.subtitles["xx"].text()  # 告訴使用者去哪裡開
    assert panel.values["zz"].text() == "-0.875"  # 有的數值照常顯示，說明也換回定義
    assert "Z 基底相關量" in panel.subtitles["zz"].text()


def test_fidelity_says_why_it_is_missing(gui) -> None:
    result = give_result(gui, fidelity=None, state_unavailable="measure")
    result.statevector = None
    numbers_panel(gui).refresh()
    panel = numbers_panel(gui)
    assert panel.values["fidelity"].text() == "—"
    assert "中途測量、重置或條件" in panel.subtitles["fidelity"].text()
    result.statevector = np.array([S, 0, 0, S], dtype=complex)
    result.state_unavailable = None
    panel.refresh()
    assert str(MAX_FIDELITY_QUBITS) in panel.subtitles["fidelity"].text()  # 位元數太多


# ── 數值：複製 ─────────────────────────────────────────────
def test_copy_numbers_puts_a_tab_separated_table_on_the_clipboard(gui) -> None:
    from PySide6.QtGui import QGuiApplication

    give_result(gui)
    assert gui.ctx.run_command("numbers.copy")
    lines = QGuiApplication.clipboard().text().splitlines()
    assert lines[0] == "項目\t值\t說明"
    assert any(line.startswith("F\t0.995000\t") for line in lines)


def test_copy_numbers_needs_a_result(gui) -> None:
    assert not gui.ctx.commands.is_enabled("numbers.copy", gui.ctx.command_context)


# ── 狀態向量：標明是理想態 ───────────────────────────────────
def give_statevector(gui, vector) -> None:
    """注入一個狀態向量。先等背景對「目前電路」的計算送達，否則它稍後送到時會把注入的資料蓋掉
    （以前沒出事只是因為讀取時剛好還沒送達）。"""
    import time

    from PySide6.QtWidgets import QApplication

    ctx = gui.ctx
    deadline = time.time() + 30
    while ctx.results.statevector_revision != ctx.document.revision and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    rev = ctx.document.revision
    assert ctx.results.accept_statevector(rev, np.asarray(vector, dtype=complex), rev)


def test_statevector_is_labelled_as_the_ideal_state(gui) -> None:
    give_statevector(gui, [S, 0, 0, S])
    panel = sv_panel(gui)
    assert gui.ctx.tr("results.sv.title") == "理想狀態向量（測量前）"
    assert panel.figure.figure.axes[0].get_title() == "理想狀態向量（測量前）"
    assert "理想" in panel.note.text() and not panel.note.isHidden()


# ── 狀態向量：表格不被切掉 ───────────────────────────────────
def test_the_table_scrolls_one_row_at_a_time(gui) -> None:
    """逐像素捲動會停在半列：第一列被表頭切掉一半。逐列捲動就不會。"""
    from PySide6.QtWidgets import QAbstractItemView

    panel = sv_panel(gui)
    assert panel.table.verticalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerItem


# ── 相位顏色 ───────────────────────────────────────────────
def test_a_positive_real_amplitude_is_drawn_in_the_accent_colour(gui) -> None:
    """回歸：相位 0 原本是色相環的紅色，和整個介面（紫色代表理想）無關。"""
    from matplotlib.colors import to_rgb

    from qcs.gui.panels.results import current_tokens

    give_statevector(gui, [1, 0, 0, 0])
    bars = sv_panel(gui).figure.figure.axes[0].patches
    assert bars[0].get_facecolor()[:3] == pytest.approx(
        to_rgb(current_tokens(gui.ctx)["color.accent"]), abs=1e-6
    )


# ═══ 第十一輪：精簡說明、振幅大小、圖例、篩選與排序、等寬字型 ═══
def test_the_note_is_one_short_line_and_the_explanation_is_a_tooltip(gui) -> None:
    """說明太長會在圖上方換行、被截斷：畫面上只留一行，物理原理放進提示文字。"""
    give_statevector(gui, [S, 0, 0, S])
    panel = sv_panel(gui)
    assert len(panel.note.text()) <= 25 and "\n" not in panel.note.text()
    assert "理想" in panel.note.text() and "相位" in panel.note.text()
    assert "混合態" in panel.note.toolTip() and "保真度 F" in panel.note.toolTip()
    assert panel.note.toolTip() == panel.figure.toolTip()  # 滑鼠停在圖上也看得到


def test_the_y_axis_says_it_is_the_magnitude_of_the_amplitude(gui) -> None:
    """長條高度是複數振幅的模長 |aᵢ|，不是複數振幅本身。"""
    give_statevector(gui, [S, 0, 0, S])
    label = sv_panel(gui).figure.figure.axes[0].get_ylabel()
    assert "振幅大小" in label and "|a_i|" in label


def test_the_phase_legend_is_part_of_the_figure(gui) -> None:
    """相位色環是圖裡的圖例（匯出成圖片也會帶著），不是另外一個漂在旁邊的元件。"""
    from qcs.core.viz import phase_color
    from qcs.gui.panels.results import current_tokens

    give_statevector(gui, [S, 0, 0, S])
    fig = sv_panel(gui).figure.figure
    bars, legend = fig.axes
    assert legend.name == "polar" and any(t.get_text() == "相位" for t in legend.texts)
    accent = current_tokens(gui.ctx)["color.accent"]
    wedges = legend.patches
    assert len(wedges) == 72
    assert wedges[0].get_facecolor()[:3] == pytest.approx(
        phase_color(math.pi / 72, accent), abs=1e-6
    )
    assert bars.name == "rectilinear"
    assert not hasattr(sv_panel(gui), "wheel")  # 舊的獨立色環元件已經移除


import math  # noqa: E402


# ── 狀態向量：大型向量的篩選與排序 ──────────────────────────
def test_state_rows_filters_zero_amplitudes() -> None:
    from qcs.gui.panels.results import state_rows

    vec = np.array([0.6, 0, 1e-12, 0.8], dtype=complex)  # 1e-12 是浮點誤差，當作 0
    index, total = state_rows(vec, only_nonzero=True, by_probability=False, limit=64)
    assert list(index) == [0, 3] and total == 2
    index, total = state_rows(vec, only_nonzero=False, by_probability=False, limit=64)
    # 依介面上的字串排列：00、01、10、11 在 Qiskit 向量裡是索引 0、2、1、3
    assert list(index) == [0, 2, 1, 3] and total == 4


def test_state_rows_sorts_by_probability_and_limits() -> None:
    from qcs.gui.panels.results import state_rows

    vec = np.sqrt(np.array([0.1, 0.5, 0.1, 0.3]))
    index, total = state_rows(vec.astype(complex), only_nonzero=False, by_probability=True, limit=3)
    assert list(index) == [1, 3, 0] and total == 4  # 機率相同的維持原本的順序
    index, _ = state_rows(vec.astype(complex), only_nonzero=False, by_probability=False, limit=3)
    assert list(index) == [0, 2, 1]  # 介面順序：00、01、10


@pytest.mark.parametrize("nonzero", [False, True])
def test_state_rows_and_chart_agree_on_ties_at_the_cutoff(nonzero) -> None:
    from qcs.app.style.tokens import build_tokens
    from qcs.core import bitorder
    from qcs.core.viz import statevector_figure
    from qcs.gui.panels.results import state_rows

    vec = np.ones(1024, dtype=complex)
    vec[::7] = 0
    vec[-2:] = 2j
    vec /= np.linalg.norm(vec)
    index, total = state_rows(vec, only_nonzero=nonzero, by_probability=True, limit=64)
    order = bitorder.order(10)
    expected = order[np.argsort(-np.abs(vec[order]), kind="stable")[:64]]
    assert total == (np.count_nonzero(vec) if nonzero else len(vec))
    np.testing.assert_array_equal(index, expected)
    plotted, _, _ = statevector_figure(vec, build_tokens("light"))._qcs_amplitudes
    np.testing.assert_array_equal(plotted, np.sort(order[index]))


def test_state_rows_picks_the_same_top_rows_for_a_huge_vector() -> None:
    """大型向量只挑出最大的幾筆再排序（不用把幾十萬筆全部排一遍），結果要和完整排序一樣。"""
    from qcs.gui.panels.results import state_rows

    rng = np.random.default_rng(7)
    vec = rng.normal(size=1 << 15) + 1j * rng.normal(size=1 << 15)
    vec /= np.linalg.norm(vec)
    index, total = state_rows(vec, only_nonzero=False, by_probability=True, limit=64)
    expected = np.argsort(-(np.abs(vec) ** 2), kind="stable")[:64]
    assert list(index) == list(expected) and total == 1 << 15


def table_states(panel) -> list[str]:
    return [panel.table.item(r, 0).text() for r in range(panel.table.rowCount())]


def test_the_only_nonzero_checkbox_hides_zero_rows(gui) -> None:
    give_statevector(gui, [S, 0, 0, S])
    panel = sv_panel(gui)
    assert table_states(panel) == ["00", "01", "10", "11"]
    panel.only_nonzero.setChecked(True)
    assert table_states(panel) == ["00", "11"]
    assert panel.count.text() == "顯示 2／共 2 筆"


def test_sorting_by_probability_puts_the_big_ones_first(gui) -> None:
    give_statevector(gui, np.sqrt([0.1, 0.6, 0.1, 0.2]))
    panel = sv_panel(gui)
    panel.sort_control.set_value("prob")
    panel.sort_control.changed.emit("prob")
    # Qiskit 索引 1（q0 = 1）的機率最大，介面上寫成 10（最左邊是 q0）
    assert table_states(panel) == ["10", "11", "00", "01"]
    assert float(panel.table.item(0, 2).text()) == pytest.approx(0.6)


def test_a_large_vector_says_how_many_rows_are_shown(gui) -> None:
    vec = np.ones(128, dtype=complex) / np.sqrt(128)
    give_statevector(gui, vec)
    panel = sv_panel(gui)
    assert panel.table.rowCount() == panel.MAX_ROWS == 64
    assert "前 64／共 128 筆" in panel.count.text()  # 告訴使用者還有更多，以及怎麼找到它們
    assert "只顯示非零" in panel.count.text()
    panel.sort_control.set_value("prob")
    panel.sort_control.changed.emit("prob")
    assert "機率最大的 64／共 128 筆" in panel.count.text()


def test_filter_and_sort_are_saved_with_the_workspace(gui) -> None:
    panel = sv_panel(gui)
    give_statevector(gui, [S, 0, 0, S])
    panel.restore_state({"only_nonzero": True, "sort": "prob"})
    assert panel.save_state() == {"only_nonzero": True, "sort": "prob"}
    panel.restore_state({"only_nonzero": "yes", "sort": "bogus"})  # 壞掉的資料：略過，不當掉
    assert panel.save_state() == {"only_nonzero": True, "sort": "prob"}


# ── 狀態向量：表格 ─────────────────────────────────────────
def test_table_numbers_line_up_at_the_sign_and_the_decimal_point(gui) -> None:
    """正負號與小數點要上下對齊：數字靠右，而且每個數字、加號、畫出來的負號都一樣寬。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFontMetricsF

    give_statevector(gui, [S, 1j * S, 0, 0])
    table = sv_panel(gui).table
    metrics = QFontMetricsF(table.font())
    assert len({round(metrics.horizontalAdvance(c), 2) for c in "0123456789"}) == 1
    assert metrics.horizontalAdvance("+") == pytest.approx(metrics.horizontalAdvance("−"))
    for column in (1, 2, 3):
        assert table.item(0, column).textAlignment() & Qt.AlignmentFlag.AlignRight
        assert table.horizontalHeaderItem(column).textAlignment() & Qt.AlignmentFlag.AlignRight


def test_amplitudes_are_written_like_in_a_textbook(gui) -> None:
    from qcs.gui.panels.results import format_amplitude

    assert format_amplitude(0.4674 - 0.3197j) == "0.4674 - 0.3197i"
    assert format_amplitude(-0.5 + 0.5j) == "-0.5000 + 0.5000i"
    assert format_amplitude(complex(-1e-17, -1e-17)) == "0.0000 + 0.0000i"  # 不寫 −0.0000
    give_statevector(gui, [0.6, 0, -0.8j, 0])
    table = sv_panel(gui).table
    rows = {table.item(r, 0).text(): table.item(r, 1).text() for r in range(4)}
    assert rows["00"] == "0.6000 + 0.0000i"
    assert rows["01"] == "0.0000 - 0.8000i"  # 內部索引 2 是 q1 = 1，介面寫成 01


def test_zero_amplitude_keeps_a_dash_for_its_phase(gui) -> None:
    give_statevector(gui, [1, 0, 0, 0])
    panel = sv_panel(gui)
    assert panel.table.item(0, 3).text() == "0.0" and panel.table.item(1, 3).text() == "—"


def test_the_table_is_guaranteed_room_for_a_few_rows(gui) -> None:
    """回歸：表格被圖擠到只露出三列半，看不出下面還有資料。至少保證露出 MIN_ROWS 列，
    預設露出 VISIBLE_ROWS 列；使用者可以自己拖分隔線。"""
    panel = sv_panel(gui)
    extra = panel._controls.sizeHint().height() + 4
    give_statevector(gui, np.full(8, 1 / np.sqrt(8)))
    assert panel._bottom.minimumHeight() == panel._table_height(panel.MIN_ROWS) + extra
    assert panel._wanted_bottom == panel._table_height(panel.VISIBLE_ROWS) + extra
    give_statevector(gui, np.full(2, S))  # 只有 2 列：全部露出，不留空白
    assert panel._wanted_bottom == panel._table_height(2) + extra


def test_refreshing_does_not_reset_the_split_the_user_dragged(gui) -> None:
    panel = sv_panel(gui)
    give_statevector(gui, np.full(8, 1 / np.sqrt(8)))
    panel._split_pending = False
    sizes = panel._content.sizes()
    give_statevector(gui, np.full(8, 1 / np.sqrt(8)))  # 列數沒變（例如改了電路但還是 3 個位元）
    assert panel._split_pending is False and panel._content.sizes() == sizes


# ── 數值：保真度的定義 ─────────────────────────────────────
def test_the_fidelity_tooltip_gives_the_formula_and_the_reference_state(gui) -> None:
    give_result(gui)
    tip = numbers_panel(gui).values["fidelity"].toolTip()
    assert "F = ⟨Φ|ρ|Φ⟩" in tip and "Tr(ρ" in tip
    assert "純態" in tip and "密度矩陣" in tip and "state_fidelity" in tip
    assert "讀取錯誤" in tip
