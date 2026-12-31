"""階段 4 的圖：資料函式和 Qiskit／解析值比對；畫出來的圖照主題上色、元素數量正確、規模限制有白話說明。"""

from __future__ import annotations

import math
import re
import warnings
from fractions import Fraction

import numpy as np
import pytest
import qiskit.quantum_info as qi
from matplotlib.backends.backend_agg import FigureCanvasAgg
from qiskit.quantum_info import DensityMatrix, Pauli, Statevector

from qcs.app.builtin import DEFAULT_ACCENT
from qcs.app.style.themes import BUILTIN_THEMES
from qcs.app.style.tokens import build_tokens
from qcs.core import bitorder
from qcs.core.analysis.info import AnalysisError
from qcs.core.expr import evaluate
from qcs.core.viz import quantum_plots as Q  # noqa: N812

S = 1 / math.sqrt(2)


def tokens_for(theme_id: str):
    """內建主題的權杖（和匯出、介面用同一套：模式、對比、表面都跟著主題）。"""
    spec = BUILTIN_THEMES[theme_id]
    return build_tokens(spec.mode, DEFAULT_ACCENT, contrast=spec.contrast, surface=spec.surface)


# ── 測試用的「LaTeX 振幅 → 數字」：獨立驗證產生的算式真的是那個數 ───────────
def _expr(latex: str) -> str:
    """把 \\frac、\\sqrt、\\pi 寫成 qcs.core.expr 看得懂的算式（只處理本模組會產生的寫法）。"""
    text = latex.replace("\\pi", "pi")
    text = re.sub(r"(\d)pi", r"\1*pi", text)  # 3pi -> 3*pi
    while "\\frac" in text:
        text = re.sub(
            r"\\frac\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}",
            r"((\1)/(\2))",
            text,
        )
        if (
            "\\frac" in text
            and not re.search(r"\\frac\{[^{}]*\}\{[^{}]*\}", text)
            and "((" not in text
        ):
            break
    text = re.sub(r"\\sqrt\{([^{}]*)\}", r"sqrt(\1)", text)
    text = re.sub(r"(\d)\s*(sqrt|\()", r"\1*\2", text)  # 2sqrt(3) → 2*sqrt(3)
    return text


def amplitude_from_latex(sign: int, body: str) -> complex:
    if body == "":
        return complex(sign)
    phase = 1 + 0j
    modulus_text = body
    angle = re.search(r"e\^\{(-?)i(.*)\}$", body)
    angle_tail = None if angle else re.search(r"e\^\{(.*)i\}$", body)
    if angle:
        modulus_text = body[: angle.start()]
        theta = evaluate(_expr(angle.group(2)), {})
        theta = -theta if angle.group(1) else theta
        phase = complex(math.cos(theta), math.sin(theta))
    elif angle_tail:
        modulus_text = body[: angle_tail.start()]
        theta = evaluate(_expr(angle_tail.group(1)), {})
        phase = complex(math.cos(theta), math.sin(theta))
    elif body.endswith("i"):
        modulus_text = body[:-1]
        phase = 1j
    elif body == "i":
        modulus_text, phase = "", 1j
    modulus = 1.0 if modulus_text == "" else evaluate(_expr(modulus_text), {})
    return sign * modulus * phase


# ═══ LaTeX ═════════════════════════════════════════════════════
@pytest.mark.parametrize(
    ("vector", "expected"),
    [
        ([1, 0], r"|\psi\rangle = |0\rangle"),
        ([0, 1], r"|\psi\rangle = |1\rangle"),
        (
            [S, 0, 0, S],
            r"|\psi\rangle = \frac{1}{\sqrt{2}}|00\rangle + \frac{1}{\sqrt{2}}|11\rangle",
        ),
        (
            [S, 0, 0, -S],
            r"|\psi\rangle = \frac{1}{\sqrt{2}}|00\rangle - \frac{1}{\sqrt{2}}|11\rangle",
        ),
        ([S, 1j * S], r"|\psi\rangle = \frac{1}{\sqrt{2}}|0\rangle + \frac{1}{\sqrt{2}}i|1\rangle"),
        (
            [0.5, 0.5, 0.5, 0.5],
            r"|\psi\rangle = \frac{1}{2}|00\rangle + \frac{1}{2}|01\rangle + \frac{1}{2}|10\rangle + \frac{1}{2}|11\rangle",
        ),
        (
            [math.sqrt(3) / 2, 0.5],
            r"|\psi\rangle = \frac{\sqrt{3}}{2}|0\rangle + \frac{1}{2}|1\rangle",
        ),
        (
            [S, S * np.exp(1j * math.pi / 4)],
            r"|\psi\rangle = \frac{1}{\sqrt{2}}|0\rangle + \frac{1}{\sqrt{2}}e^{i\frac{\pi}{4}}|1\rangle",
        ),
    ],
)
def test_ket_latex_of_textbook_states(vector, expected) -> None:
    assert Q.ket_latex(np.array(vector, dtype=complex)) == expected


def test_ket_latex_accepts_a_statevector_object_and_skips_zero_amplitudes() -> None:
    w = np.zeros(8, dtype=complex)
    w[[1, 2, 4]] = 1 / math.sqrt(3)
    text = Q.ket_latex(Statevector(w))
    assert (
        text.count("|") == 4
    )  # 「|ψ⟩」一個、三個基底態各一個 and "001" in text and "010" in text and "100" in text
    assert "000" not in text and r"\frac{1}{\sqrt{3}}" in text


def test_ket_latex_lines_split_long_states_and_mark_truncation() -> None:
    uniform = np.full(8, 1 / math.sqrt(8), dtype=complex)
    lines, truncated = Q.ket_latex_lines(uniform, per_line=3)
    assert [line.count("rangle") for line in lines] == [4, 3, 1][: len(lines)] or sum(
        line.count("rangle") for line in lines
    ) == 9  # 第一行有「|ψ⟩ =」多一個 rangle
    assert lines[0].startswith(r"|\psi\rangle = ") and lines[1].lstrip().startswith("+")
    assert not truncated
    big = np.full(256, 1 / 16, dtype=complex)
    lines, truncated = Q.ket_latex_lines(big, per_line=4, max_terms=16)
    assert truncated and lines[-1].endswith(r"\cdots")


def test_ket_copy_formats_only_the_visible_prefix(monkeypatch) -> None:
    formatted = []
    original = Q.amplitude_latex

    def track(value):
        formatted.append(value)
        return original(value)

    monkeypatch.setattr(Q, "amplitude_latex", track)
    vec = np.full(4096, 1 / 64, dtype=complex)
    text = Q.ket_latex(vec)
    assert text.count("|") == 1 + Q.LATEX_MAX_TERMS
    assert text.endswith(r"\cdots")
    assert len(formatted) == Q.LATEX_MAX_TERMS


def test_ket_preview_selects_largest_and_breaks_ties_in_display_order(monkeypatch) -> None:
    formatted = []
    original = Q.amplitude_latex

    def track(value):
        formatted.append(value)
        return original(value)

    monkeypatch.setattr(Q, "amplitude_latex", track)
    vec = np.ones(4096, dtype=complex)
    vec[0] = 0
    vec[1] = -3j
    vec[3] = 2
    vec /= np.linalg.norm(vec)
    fig = Q.ket_figure(vec, build_tokens(), preview=True)
    FigureCanvasAgg(fig).draw()
    text = "".join(t.get_text() for t in fig.axes[0].texts)
    shown = text.count("|") - 1
    assert 3 <= shown <= Q.KET_PREVIEW_TERMS
    assert len(formatted) == Q.KET_PREVIEW_TERMS
    assert text.index("|100000000000") < text.index("|110000000000") < text.index("|000000000001")
    assert "|000000000000" not in text
    assert str(4095 - shown) in fig._qcs_ket_note.get_text()
    assert fig._qcs_ket_note.get_visible() and r"\cdots" in text


def test_ket_preview_keeps_sparse_states_in_display_order() -> None:
    vec = np.zeros(64, dtype=complex)
    vec[2], vec[1] = np.sqrt(0.1), np.sqrt(0.9)
    fig = Q.ket_figure(Statevector(vec), build_tokens(), preview=True)
    FigureCanvasAgg(fig).draw()
    text = "".join(t.get_text() for t in fig.axes[0].texts)
    assert text.index("|010000") < text.index("|100000")
    assert not fig._qcs_ket_note.get_visible()


def test_every_generated_amplitude_evaluates_back_to_the_number() -> None:
    """用獨立的小算式讀回來：隨機組合「常見的大小」與「π/8 的倍數的相位」，產生的 LaTeX 必須等於原來的複數。"""
    moduli = [
        1.0,
        0.5,
        S,
        math.sqrt(3) / 2,
        1 / math.sqrt(3),
        math.sqrt(2 / 3),
        1 / (2 * math.sqrt(2)),
        1 / 3,
        math.sqrt(5) / 3,
        0.25,
    ]
    rng = np.random.default_rng(7)
    for _ in range(300):
        r = moduli[int(rng.integers(len(moduli)))]
        phase = math.pi * int(rng.integers(-7, 9)) / 8
        a = r * complex(math.cos(phase), math.sin(phase))
        sign, body = Q.amplitude_latex(a)
        assert amplitude_from_latex(sign, body) == pytest.approx(a, abs=1e-9), (a, sign, body)


def test_amplitudes_that_are_not_nice_fall_back_to_decimals_that_still_match() -> None:
    vec = qi.random_statevector(4, seed=3).data
    for term in Q.ket_terms(vec):
        assert re.search(r"\d\.\d", term.body), term.body  # 小數
        assert amplitude_from_latex(term.sign, term.body) == pytest.approx(term.amplitude, abs=1e-3)


def test_ket_terms_are_ordered_by_basis_state_and_carry_the_exact_amplitude() -> None:
    vec = qi.random_statevector(8, seed=5).data
    terms = Q.ket_terms(vec)
    # 依介面上的位元字串排列（最左邊是 q0）；index 是 Qiskit 狀態向量的索引
    assert [t.index for t in terms] == list(bitorder.order(3))
    assert [t.ket for t in terms] == [format(i, "03b") for i in range(8)]
    assert all(t.ket == bitorder.label(t.index, 3) for t in terms)
    assert np.allclose([t.amplitude for t in terms], vec[bitorder.order(3)])


@pytest.mark.parametrize("n", [1, 2, 3])
def test_matrix_latex_of_known_gates_and_round_trip(n) -> None:
    h = np.array([[1, 1], [1, -1]]) / math.sqrt(2)
    assert Q.matrix_latex(h) == (
        r"\begin{pmatrix} \frac{1}{\sqrt{2}} & \frac{1}{\sqrt{2}} \\ "
        r"\frac{1}{\sqrt{2}} & -\frac{1}{\sqrt{2}} \end{pmatrix}"
    )
    unitary = qi.Operator.from_label("H" * n).data
    text = Q.matrix_latex(unitary)
    rows = text.removeprefix(r"\begin{pmatrix} ").removesuffix(r" \end{pmatrix}").split(r" \\ ")
    parsed = np.array(
        [
            [
                amplitude_from_latex(-1 if c.startswith("-") else 1, c.removeprefix("-"))
                if c != "0"
                else 0
                for c in row.split(" & ")
            ]
            for row in rows
        ]
    )
    assert np.allclose(parsed, unitary, atol=1e-9)


# ═══ Q-sphere ══════════════════════════════════════════════════
@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 6])
def test_qsphere_points_sit_on_the_unit_sphere_with_hamming_weight_latitude(n) -> None:
    vec = qi.random_statevector(2**n, seed=40 + n).data
    points = Q.qsphere_points(vec)
    assert [p.index for p in points] == list(bitorder.order(n))  # 依介面上的字串排列
    for p in points:
        assert p.x**2 + p.y**2 + p.z**2 == pytest.approx(1.0, abs=1e-12)
        weight = bin(p.index).count("1")
        assert p.z == pytest.approx(
            math.cos(math.pi * weight / n), abs=1e-12
        )  # 緯度只看 Hamming weight
        assert p.probability == pytest.approx(abs(vec[p.index]) ** 2, abs=1e-12)
        assert p.phase == pytest.approx(np.angle(vec[p.index]), abs=1e-12)
    assert points[0].z == pytest.approx(1.0) and points[-1].z == pytest.approx(
        -1.0
    )  # |0…0⟩ 北極、|1…1⟩ 南極
    coordinates = np.array([(p.x, p.y, p.z) for p in points])
    distances = [
        np.linalg.norm(a - b) for i, a in enumerate(coordinates) for b in coordinates[i + 1 :]
    ]
    assert min(distances) > 0.05  # 沒有兩個基底態疊在同一點


def test_qsphere_for_one_qubit_agrees_with_the_bloch_sphere_poles() -> None:
    zero, one = Q.qsphere_points(np.array([1, 0], dtype=complex))
    assert (zero.x, zero.y, zero.z) == pytest.approx((0, 0, 1)) and zero.probability == 1.0
    assert (one.x, one.y, one.z) == pytest.approx((0, 0, -1)) and one.probability == 0.0


def test_qsphere_probabilities_of_a_bell_state_are_the_two_halves() -> None:
    points = Q.qsphere_points(np.array([S, 0, 0, S], dtype=complex))
    assert [round(p.probability, 12) for p in points] == [0.5, 0.0, 0.0, 0.5]
    assert sum(p.probability for p in points) == pytest.approx(1.0)


# ═══ 密度矩陣 ═══════════════════════════════════════════════════
def test_city_data_lists_exactly_the_nonzero_real_and_imaginary_parts() -> None:
    rho = qi.random_density_matrix(4, seed=8).data
    real, imag = Q.city_data(rho)
    rebuilt = np.zeros((4, 4), dtype=complex)
    for bar in real:
        rebuilt[bar.row, bar.col] += bar.value
    for bar in imag:
        rebuilt[bar.row, bar.col] += 1j * bar.value
    assert np.allclose(rebuilt, bitorder.matrix(rho), atol=1e-8)  # 列與行依介面順序
    bell = np.outer([S, 0, 0, S], [S, 0, 0, S]).astype(complex)
    real, imag = Q.city_data(bell)
    assert {(b.row, b.col) for b in real} == {(0, 0), (0, 3), (3, 0), (3, 3)} and all(
        b.value == pytest.approx(0.5) for b in real
    )
    assert imag == []  # Bell 態的密度矩陣沒有虛部


def test_hinton_squares_have_area_proportional_to_magnitude_and_phase_equal_to_the_angle() -> None:
    rho = np.array([[0.5, 0.25j], [-0.25j, 0.5]], dtype=complex)  # 有虛部的混合態
    cells = {(c.row, c.col): c for c in Q.hinton_data(rho)}
    assert len(cells) == 4
    assert cells[(0, 0)].side == pytest.approx(1.0)  # 最大的元素是滿格
    assert cells[(0, 1)].side ** 2 == pytest.approx(0.25 / 0.5)  # 面積比 = 大小比
    assert cells[(0, 1)].phase == pytest.approx(math.pi / 2) and cells[
        (1, 0)
    ].phase == pytest.approx(-math.pi / 2)
    assert Q.hinton_data(np.zeros((2, 2))) == []


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_paulivec_values_match_qiskit_expectation_values_for_every_pauli_string(n) -> None:
    for seed in (1, 2):
        rho = qi.random_density_matrix(2**n, seed=100 * n + seed)
        labels, values = Q.paulivec_data(rho)
        assert labels == Q.pauli_labels(n) and len(values) == 4**n
        for label, value in zip(labels, values, strict=True):
            assert value == pytest.approx(
                float(rho.expectation_value(Pauli(bitorder.pauli_from_display(label))).real),
                abs=1e-10,
            ), label
        assert values[0] == pytest.approx(1.0, abs=1e-10)  # ⟨I…I⟩ = Tr ρ = 1
        # Σ⟨P⟩² = 2ⁿ·Tr(ρ²)（Pauli 展開的 Parseval 恆等式）
        assert np.sum(values**2) == pytest.approx(2**n * qi.purity(rho), abs=1e-9)


def test_paulivec_of_bell_state_has_the_known_nonzero_strings() -> None:
    labels, values = Q.paulivec_data(Statevector([S, 0, 0, S]))
    nonzero = {
        label: round(float(v), 12) for label, v in zip(labels, values, strict=True) if abs(v) > 1e-9
    }
    assert nonzero == {"II": 1.0, "XX": 1.0, "YY": -1.0, "ZZ": 1.0}


def test_complex_number_formats() -> None:
    assert Q.format_complex(0.5 + 0.5j) == "0.5+0.5i"
    assert (
        Q.format_complex(1j) == "1i"
        and Q.format_complex(-1) == "-1"
        and Q.format_complex(0.25) == "0.25"
    )
    assert Q.format_complex(1 + 1j, "polar") == "1.41∠45°"
    assert Q.format_complex(-1j, "polar") == "1∠-90°" and Q.format_complex(0j, "polar") == "0"


# ═══ 規模限制 ═══════════════════════════════════════════════════
@pytest.mark.parametrize(
    ("builder", "limit", "word"),
    [
        (
            lambda n: Q.density_city_figure(np.eye(2**n) / 2**n, tokens_for("dark")),
            Q.CITY_MAX_QUBITS,
            "城市圖",
        ),
        (
            lambda n: Q.hinton_figure(np.eye(2**n) / 2**n, tokens_for("dark")),
            Q.HINTON_MAX_QUBITS,
            "Hinton 圖",
        ),
        (
            lambda n: Q.paulivec_figure(np.eye(2**n) / 2**n, tokens_for("dark")),
            Q.PAULIVEC_MAX_QUBITS,
            "Pauli 向量圖",
        ),
        (
            lambda n: Q.qsphere_figure(np.eye(2**n)[0].astype(complex), tokens_for("dark")),
            Q.QSPHERE_MAX_QUBITS,
            "Q-sphere",
        ),
        (
            lambda n: Q.unitary_figure(np.eye(2**n), tokens_for("dark")),
            Q.UNITARY_MAX_QUBITS,
            "么正矩陣",
        ),
    ],
)
def test_one_qubit_over_the_limit_gets_a_plain_message(builder, limit, word) -> None:
    builder(limit)  # 剛好在上限：可以畫
    with pytest.raises(AnalysisError, match=rf"{word}最多畫 {limit} 個量子位元"):
        builder(limit + 1)


# ═══ 畫出來的圖 ═════════════════════════════════════════════════
def render(fig) -> np.ndarray:
    """畫成像素。圖上的字如果字型裡沒有（例如 ⟨ ⟩），matplotlib 只會警告、畫出方框：這裡把警告當錯誤。"""
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=r"Glyph .* missing from font")
        canvas = FigureCanvasAgg(fig)
        canvas.draw()
    return np.asarray(canvas.buffer_rgba()).copy()


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


BELL_RHO = np.outer([S, 0, 0, S], [S, 0, 0, S]).astype(complex)
FIGURES = {
    "ket": lambda t: Q.ket_figure(np.array([S, 0, 0, S], dtype=complex), t),
    "qsphere": lambda t: Q.qsphere_figure(
        np.array([S, 0, 0, S * 1j], dtype=complex), t, title="Q-sphere"
    ),
    "city": lambda t: Q.density_city_figure(BELL_RHO, t, title="城市圖"),
    "hinton": lambda t: Q.hinton_figure(BELL_RHO, t, title="Hinton 圖"),
    "paulivec": lambda t: Q.paulivec_figure(BELL_RHO, t, title="Pauli 向量圖"),
    "unitary": lambda t: Q.unitary_figure(qi.Operator.from_label("HH").data, t, title="么正矩陣"),
}


@pytest.mark.parametrize("name", sorted(FIGURES))
@pytest.mark.parametrize("theme", ["dark", "light", "paper", "high-contrast-dark"])
def test_every_figure_builds_follows_the_theme_and_is_not_blank(name, theme) -> None:
    tokens = tokens_for(theme)
    pixels = render(FIGURES[name](tokens))
    assert pixels.shape[0] > 50 and pixels.shape[1] > 50
    background = hex_to_rgb(tokens["color.card"]) if tokens["color.card"].startswith("#") else None
    if background is not None:
        assert tuple(pixels[2, 2, :3]) == pytest.approx(background, abs=2)  # 左上角就是主題的背景色
    assert pixels[..., :3].reshape(-1, 3).std(axis=0).max() > 5  # 有畫東西，不是一整片單色


def test_figures_change_with_the_theme_and_paper_is_light() -> None:
    dark, paper = tokens_for("dark"), tokens_for("paper")
    for name, build in FIGURES.items():
        a, b = render(build(dark)), render(build(paper))
        assert not np.array_equal(a, b), name
        assert b[2, 2, :3].mean() > 200 and a[2, 2, :3].mean() < 100, (
            name
        )  # 匯出用紙本主題是白底、介面是深色


def test_figure_elements_match_the_data() -> None:
    tokens = tokens_for("dark")
    hinton = Q.hinton_figure(BELL_RHO, tokens)
    assert len(hinton.axes[0].patches) == 4  # Bell 態的密度矩陣有 4 個非零元素
    paulivec = Q.paulivec_figure(BELL_RHO, tokens)
    assert len(paulivec.axes[0].patches) == 16  # 2 位元：4² = 16 根長條
    big = Q.paulivec_figure(np.eye(16) / 16, tokens)  # 4 位元：256 個字串，只畫最大的 64 個
    assert len(big.axes[0].patches) == 64 and "只顯示" in big.axes[0].get_xlabel()
    unitary = Q.unitary_figure(qi.Operator.from_label("HH").data, tokens)
    assert len(unitary.axes[0].texts) == 16  # 4×4 全部非零，格子裡都寫了複數
    big_unitary = Q.unitary_figure(np.eye(16), tokens)
    assert len(big_unitary.axes[0].texts) == 0  # 4 位元以上只畫顏色


@pytest.mark.parametrize("n", [2, 3, 5])
def test_short_unitary_fits_and_restores_its_labels(n) -> None:
    fig = Q.unitary_figure(qi.Operator.from_label("H" * n).data, tokens_for("dark"), title="U")
    ax = fig.axes[0]
    canvas = FigureCanvasAgg(fig)
    for size in [(4.45, 1.28), (6.2, 5.4), (4.45, 1.28)]:
        fig.set_size_inches(*size)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            canvas.draw()
        renderer = canvas.get_renderer()
        for axis in fig.axes:
            box = axis.get_tightbbox(renderer)
            assert fig.bbox.contains(*box.min) and fig.bbox.contains(*box.max)
        side = ax.get_window_extent().width / 2**n
        visible = [text for text in ax.texts if text.get_visible()]
        assert all(text.get_window_extent(renderer).width <= side for text in visible)
        if size[1] > 5:
            assert ax.title.get_visible() and ax.xaxis.label.get_visible()
            assert len(visible) == (4**n if n <= 3 else 0)


def test_qsphere_marks_lit_points_and_hollow_dark_ones() -> None:
    tokens = tokens_for("dark")
    fig = Q.qsphere_figure(np.array([S, 0, 0, S], dtype=complex), tokens)
    three_d, polar = fig.axes[0], fig.axes[1]
    assert three_d.name == "3d" and polar.name == "polar"  # 相位色環是第二個座標軸
    sizes = [c.get_sizes().tolist() for c in three_d.collections if len(c.get_sizes()) == 2]
    assert sizes and all(
        s[0] == pytest.approx(30 + 900 * 0.5) for s in sizes
    )  # 兩個亮點，機率各 1/2


def test_the_city_plot_has_a_real_and_an_imaginary_panel() -> None:
    fig = Q.density_city_figure(BELL_RHO, tokens_for("dark"))
    assert [a.name for a in fig.axes] == ["3d", "3d"]
    assert [a.get_title() for a in fig.axes] == ["實部 Re(ρ)", "虛部 Im(ρ)"]
    assert (
        len(fig.axes[0].collections) >= 1 and len(fig.axes[1].collections) == 0
    )  # Bell 態沒有虛部：右邊沒有長條


def test_a_density_matrix_or_a_statevector_can_be_given_for_density_figures() -> None:
    vec = np.array([S, 0, 0, S], dtype=complex)
    tokens = tokens_for("dark")
    assert len(Q.hinton_figure(vec, tokens).axes[0].patches) == 4
    assert len(Q.hinton_figure(DensityMatrix(BELL_RHO), tokens).axes[0].patches) == 4
    with pytest.raises(AnalysisError, match="密度矩陣"):
        Q.hinton_figure(np.zeros((2, 3)), tokens)


def test_the_fractions_module_is_what_decides_which_amplitudes_are_nice() -> None:
    """r² 要是分母不超過 64 的有理數（誤差 1e-9）才寫成分數；其他一律是小數，不會硬湊出錯誤的分數。"""
    assert Q._nice_modulus(0.5) == r"\frac{1}{\sqrt{2}}"
    assert Q._nice_modulus(0.25) == r"\frac{1}{2}"
    assert Q._nice_modulus(0.75) == r"\frac{\sqrt{3}}{2}"
    assert Q._nice_modulus(2 / 3) == r"\sqrt{\frac{2}{3}}"
    assert Q._nice_modulus(0.123456789) is None
    assert Q._nice_modulus(1.0) == ""
    assert Fraction(0.5).limit_denominator(64) == Fraction(1, 2)
