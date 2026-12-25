"""布洛赫向量：已知態的解析值，以及和直接算 Pauli 期望值互相核對。"""

from __future__ import annotations

import numpy as np
import pytest
from qiskit.quantum_info import SparsePauliOp, Statevector

from qcs.app.style.tokens import build_tokens
from qcs.core.analysis import bloch_info, bloch_vectors
from qcs.core.viz import bloch_figure, bloch_relayout, name_bloch_spheres


def test_single_qubit_states_match_known_vectors() -> None:
    s = 1 / np.sqrt(2)
    cases = {
        "zero": (np.array([1, 0]), (0, 0, 1)),
        "one": (np.array([0, 1]), (0, 0, -1)),
        "plus": (np.array([s, s]), (1, 0, 0)),
        "plus_i": (np.array([s, 1j * s]), (0, 1, 0)),
    }
    for name, (vec, expected) in cases.items():
        assert bloch_vectors(vec)[0] == pytest.approx(expected, abs=1e-12), name


def test_bell_state_has_zero_vectors_on_both_qubits() -> None:
    s = 1 / np.sqrt(2)
    for v in bloch_vectors(np.array([s, 0, 0, s])):
        assert v == pytest.approx((0, 0, 0), abs=1e-12)


def _reduced_purity(vec: np.ndarray, qubit: int) -> float:
    """用 Qiskit 的部分跡直接算單一位元的 Tr(ρ²)，當作獨立的參考答案。"""
    from qiskit.quantum_info import DensityMatrix, partial_trace

    n = int(np.log2(vec.size))
    rho = partial_trace(DensityMatrix(Statevector(vec)), [q for q in range(n) if q != qubit])
    return float(np.real(np.trace(rho.data @ rho.data)))


def test_entangled_states_have_zero_length_vectors_and_minimum_purity() -> None:
    """糾纏態：整體是純態，但每個位元單獨看是最大混合態 I/2，向量縮到球心，純度 1/2。"""
    s = 1 / np.sqrt(2)
    states = {
        "bell_phi_plus": np.array([s, 0, 0, s]),
        "bell_psi_minus": np.array([0, s, -s, 0]),
        "ghz3": np.array([s, 0, 0, 0, 0, 0, 0, s]),
    }
    for name, vec in states.items():
        for q, v in enumerate(bloch_vectors(vec)):
            info = bloch_info(v)
            assert info.radius == pytest.approx(0.0, abs=1e-12), (name, q)
            assert info.purity == pytest.approx(0.5, abs=1e-12), (name, q)
            assert _reduced_purity(vec, q) == pytest.approx(0.5, abs=1e-12), (name, q)


def test_partially_entangled_state_is_mixed_not_on_the_sphere() -> None:
    """cos(a)|00> + sin(a)|11>：每個位元的 |r| = |cos 2a|，不是 1 也不是 0。"""
    a = 0.3
    vec = np.array([np.cos(a), 0, 0, np.sin(a)])
    for v in bloch_vectors(vec):
        info = bloch_info(v)
        assert info.radius == pytest.approx(abs(np.cos(2 * a)), abs=1e-12)
        assert 0.5 < info.purity < 1.0


def test_purity_formula_matches_the_reduced_density_matrix_for_random_states() -> None:
    rng = np.random.default_rng(11)
    for n in (2, 3, 4):
        vec = rng.normal(size=2**n) + 1j * rng.normal(size=2**n)
        vec /= np.linalg.norm(vec)
        for q, v in enumerate(bloch_vectors(vec)):
            assert bloch_info(v).purity == pytest.approx(_reduced_purity(vec, q), abs=1e-12)


def test_pure_single_qubit_states_have_unit_length_and_purity_one() -> None:
    rng = np.random.default_rng(3)
    for _ in range(20):
        vec = rng.normal(size=2) + 1j * rng.normal(size=2)
        vec /= np.linalg.norm(vec)
        info = bloch_info(bloch_vectors(vec)[0])
        assert info.radius == pytest.approx(1.0, abs=1e-12)
        assert info.purity == pytest.approx(1.0, abs=1e-12)


@pytest.mark.parametrize(
    ("vector", "theta", "phi"),
    [
        ((0, 0, 1), 0.0, None),  # |0>：在 +z 軸上，方位角沒有定義
        ((0, 0, -1), 180.0, None),  # |1>
        ((1, 0, 0), 90.0, 0.0),  # |+>
        ((0, 1, 0), 90.0, 90.0),  # |+i>
        ((-1, 0, 0), 90.0, 180.0),  # |->
        ((0, -1, 0), 90.0, 270.0),
        ((np.sin(np.radians(18)), 0, np.cos(np.radians(18))), 18.0, 0.0),
        ((0, 0, 0), None, None),  # 最大混合：沒有方向
        ((0.3, 0.3, 0.0), 90.0, 45.0),  # 混合態：方向角仍由向量方向決定，和長度無關
    ],
)
def test_bloch_info_angles(vector, theta, phi) -> None:
    info = bloch_info(vector)
    for got, want in ((info.theta_deg, theta), (info.phi_deg, phi)):
        if want is None:
            assert got is None
        else:
            assert got == pytest.approx(want, abs=1e-9)


def test_phi_is_always_in_0_to_360() -> None:
    rng = np.random.default_rng(5)
    for _ in range(200):
        v = rng.normal(size=3)
        v /= max(np.linalg.norm(v), 1.0)
        info = bloch_info(tuple(v))
        assert info.phi_deg is None or 0.0 <= info.phi_deg < 360.0
        assert info.theta_deg is None or 0.0 <= info.theta_deg <= 180.0


def test_product_state_uses_little_endian_qubit_order() -> None:
    # q0 = |1>, q1 = |0>  →  索引 0b01 = 1
    vec = np.zeros(4)
    vec[1] = 1
    v0, v1 = bloch_vectors(vec)
    assert v0 == pytest.approx((0, 0, -1), abs=1e-12)
    assert v1 == pytest.approx((0, 0, 1), abs=1e-12)


def test_random_state_matches_direct_pauli_expectations() -> None:
    rng = np.random.default_rng(7)
    vec = rng.normal(size=8) + 1j * rng.normal(size=8)
    vec /= np.linalg.norm(vec)
    sv = Statevector(vec)
    for q, got in enumerate(bloch_vectors(vec)):
        expected = []
        for axis in "XYZ":
            label = ["I"] * 3
            label[2 - q] = axis  # Qiskit 標籤最右邊是 q0
            expected.append(float(sv.expectation_value(SparsePauliOp("".join(label))).real))
        assert got == pytest.approx(expected, abs=1e-12)


def test_bloch_figure_draws_without_warnings() -> None:
    import warnings

    from matplotlib.backends.backend_agg import FigureCanvasAgg

    fig = bloch_figure([(0, 0, 1), (0.6, 0, 0.0)], build_tokens("light"), title="布洛赫球")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        FigureCanvasAgg(fig).draw()


def _sphere_contrast(tokens, vector=(0.6, 0.3, 0.5)) -> float:
    """畫出來的球體區域，平均顏色和背景（card）差多少（0～255 各色版的平均差）。"""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    fig = bloch_figure([vector], tokens, size=(3.0, 3.0))
    fig.set_facecolor(tokens["color.card"])
    canvas = FigureCanvasAgg(fig)
    canvas.draw()
    img = np.asarray(canvas.buffer_rgba())[..., :3].astype(float)
    h, w = img.shape[:2]
    patch = img[int(h * 0.25) : int(h * 0.65), int(w * 0.3) : int(w * 0.7)]  # 球的中央，避開標籤
    card = np.array([int(tokens["color.card"][i : i + 2], 16) for i in (1, 3, 5)], dtype=float)
    return float(np.abs(patch.reshape(-1, 3).mean(axis=0) - card).mean())


@pytest.mark.parametrize(
    "theme_id", ["light", "dark", "high-contrast-light", "high-contrast-dark", "paper"]
)
def test_bloch_sphere_body_is_clearly_visible_in_every_theme(theme_id: str, monkeypatch) -> None:
    """使用者回報球體「太不明顯」：細線框在深色底上幾乎看不到。球體要有半透明的實心身體。"""
    import qcs.core.viz.figures as figures
    from qcs.app.style.themes import BUILTIN_THEMES

    th = BUILTIN_THEMES[theme_id]
    tokens = build_tokens(th.mode, contrast=th.contrast, surface=th.surface)
    with_body = _sphere_contrast(tokens)
    monkeypatch.setattr(figures, "BLOCH_BODY_ALPHA", 0.0)
    without_body = _sphere_contrast(tokens)
    assert with_body >= 20, with_body  # 球體和背景有明顯的色差
    assert with_body - without_body >= 8, (with_body, without_body)  # 而且這個差異是球體身體貢獻的


@pytest.mark.parametrize("accent", ["#000000", "#ffffff", "#2ec4b6", "#e5534b", "#808080"])
def test_bloch_sphere_stays_visible_for_any_accent(accent: str) -> None:
    for mode in ("light", "dark"):
        assert _sphere_contrast(build_tokens(mode, accent)) >= 20, (mode, accent)


def test_bloch_sphere_follows_the_accent_color() -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    def mean_rgb(accent: str) -> np.ndarray:
        tokens = build_tokens("dark", accent)
        fig = bloch_figure([(0, 0, 0)], tokens, size=(3.0, 3.0))  # 零向量：沒有箭頭，只看球
        fig.set_facecolor(tokens["color.card"])
        canvas = FigureCanvasAgg(fig)
        canvas.draw()
        img = np.asarray(canvas.buffer_rgba())[..., :3].astype(float)
        h, w = img.shape[:2]
        return (
            img[int(h * 0.25) : int(h * 0.65), int(w * 0.3) : int(w * 0.7)].reshape(-1, 3).mean(0)
        )

    blue, red = mean_rgb("#3b82f6"), mean_rgb("#e5534b")
    assert blue[2] > blue[0] and red[0] > red[2]  # 藍色強調色的球偏藍、紅色的偏紅


def test_arrow_is_drawn_above_the_sphere_surface() -> None:
    """球面是半透明的，箭頭（強調色）要畫在它上面，不能被球面蓋住。"""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    tokens = build_tokens("dark")
    fig = bloch_figure([(0.0, 0.0, 1.0)], tokens, size=(3.0, 3.0))
    ax = fig.axes[0]
    assert ax.computed_zorder is False
    surface = next(c for c in ax.collections if c.__class__.__name__ == "Poly3DCollection")
    arrows = [c for c in ax.collections if c.__class__.__name__ == "Line3DCollection"]
    assert arrows and all(a.get_zorder() > surface.get_zorder() for a in arrows)
    FigureCanvasAgg(fig).draw()


# ── 排版：文字不可以重疊、不可以超出圖 ──────────────────────
def _text_boxes(fig) -> list[tuple[str, object]]:
    """畫完之後，圖上每一個「看得到」的文字的外框（像素）。包含球上的 |0⟩ |1⟩ x y。"""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    canvas = FigureCanvasAgg(fig)
    canvas.draw()
    renderer = canvas.get_renderer()
    boxes = []
    for t in fig.texts:
        if t.get_visible() and t.get_text():
            boxes.append((t.get_text(), t.get_window_extent(renderer)))
    from matplotlib.transforms import Bbox
    from mpl_toolkits.mplot3d import proj3d

    for ax in fig.axes:
        for t in ax.texts:
            if not (t.get_visible() and t.get_text()):
                continue
            # 3D 文字的 get_window_extent 不可靠（座標是畫圖當下才投影的）。
            # 自己用投影矩陣算出它畫在畫面的哪裡，大小仍用 matplotlib 量的文字大小
            x, y, z = t.get_position_3d()
            px, py = ax.transData.transform(proj3d.proj_transform(x, y, z, ax.M)[:2])
            size = t.get_window_extent(renderer)
            half_w, half_h = size.width / 2, size.height / 2
            boxes.append(
                (t.get_text(), Bbox([[px - half_w, py - half_h], [px + half_w, py + half_h]]))
            )
    return boxes


def _overlaps(a, b) -> bool:
    return a.x0 < b.x1 - 0.5 and b.x0 < a.x1 - 0.5 and a.y0 < b.y1 - 0.5 and b.y0 < a.y1 - 0.5


LAYOUT_CASES = [
    (1, (4.2, 4.2)),
    (1, (6.0, 3.4)),
    (2, (6.4, 2.6)),  # GUI 裡常見：又寬又矮
    (2, (6.4, 1.6)),
    (3, (9.0, 3.6)),
    (3, (6.4, 2.6)),
    (4, (6.4, 3.0)),
    (6, (13.0, 3.4)),
    (6, (6.4, 2.6)),  # 最擠的情況：六顆球擠在窄面板
    (6, (5.0, 2.0)),
    (6, (4.0, 4.0)),
]


@pytest.mark.parametrize(("n", "size"), LAYOUT_CASES)
@pytest.mark.parametrize("theme_id", ["dark", "paper"])
def test_bloch_text_never_overlaps_and_stays_inside_the_figure(n, size, theme_id) -> None:
    from qcs.app.style.themes import BUILTIN_THEMES

    th = BUILTIN_THEMES[theme_id]
    tokens = build_tokens(th.mode, contrast=th.contrast, surface=th.surface)
    vectors = [(0.0, 0.0, 1.0), (0.6, 0.3, 0.5), (0.0, 0.0, 0.0), (0.3, -0.7, 0.2)]
    vectors = (vectors * 2)[:n]
    fig = bloch_figure(vectors, tokens, size=size)
    boxes = _text_boxes(fig)
    assert len(boxes) >= n * 6  # 每顆球至少：名稱、|r|、|0⟩、|1⟩、x、y
    width, height = fig.get_size_inches() * fig.dpi
    for label, box in boxes:
        assert box.x0 >= -1 and box.y0 >= -1 and box.x1 <= width + 1 and box.y1 <= height + 1, (
            label,
            box,
            (width, height),
        )
    clashes = [
        (a[0], b[0]) for i, a in enumerate(boxes) for b in boxes[i + 1 :] if _overlaps(a[1], b[1])
    ]
    assert not clashes, clashes


@pytest.mark.parametrize(("n", "size"), [(1, (4.2, 4.2)), (3, (9.0, 3.6)), (6, (13.0, 3.4))])
def test_bloch_text_does_not_overlap_when_the_figure_is_resized(n, size) -> None:
    """面板縮放時圖的大小會一直改變；每次重新排版後都不能重疊（這是原本最明顯的問題）。"""
    tokens = build_tokens("dark")
    fig = bloch_figure([(0.0, 0.0, 1.0), (0.6, 0.3, 0.5)] * 3, tokens, size=size)
    fig = bloch_figure(
        ([(0.0, 0.0, 1.0), (0.6, 0.3, 0.5), (0.2, 0.2, 0.2)] * 2)[:n], tokens, size=size
    )
    for w, h in [(8, 4), (6.4, 2.0), (5, 5), (10, 1.5), (4, 2.5), (14, 6), (3, 3)]:
        fig.set_size_inches(w, h)
        bloch_relayout(fig)
        boxes = _text_boxes(fig)
        width, height = fig.get_size_inches() * fig.dpi
        for label, box in boxes:
            assert box.x1 <= width + 1 and box.y1 <= height + 1 and box.x0 >= -1 and box.y0 >= -1, (
                label,
                (w, h),
            )
        clashes = [
            (a[0], b[0], (w, h))
            for i, a in enumerate(boxes)
            for b in boxes[i + 1 :]
            if _overlaps(a[1], b[1])
        ]
        assert not clashes, clashes


LONG_NAMES = ["作用前 · q[0]", "作用後 · q[0]"]  # 逐步檢視的球：比 q[0] 長很多


def two_named_spheres(width: float, height: float, names: list[str] = LONG_NAMES):
    fig = bloch_figure([(0.0, 0.0, 1.0), (0.6, 0.3, 0.5)], build_tokens("light"))
    name_bloch_spheres(fig, names)
    fig.set_size_inches(width, height)
    bloch_relayout(fig)
    return fig


def sphere_side(fig) -> float:
    """最小的那顆球所在格子的短邊（吋）。"""
    w, h = fig.get_size_inches()
    cells = [s.ax.get_position(original=True) for s in fig._qcs_bloch]
    return min(min(c.width * w, c.height * h) for c in cells)


@pytest.mark.parametrize("width", [1.4, 1.58, 1.75])
def test_a_tall_narrow_figure_stacks_the_spheres(width) -> None:
    """1280×720 的預設版面只給雙球 140～160 px 寬、310 px 高。並排的話球更小，名稱要折行、
    |r| 收起來，下面卻空一大塊。"""
    fig = two_named_spheres(width, 3.1)
    first, second = (s.ax.get_position(original=True) for s in fig._qcs_bloch)
    assert first.y0 >= second.y1 - 1e-9  # 「前」在上、「後」在下
    assert sphere_side(fig) > width / 2  # 並排時球最多這麼大
    assert [s.name.get_text() for s in fig._qcs_bloch] == LONG_NAMES
    assert all(s.radius.get_visible() for s in fig._qcs_bloch)


def test_spheres_stay_side_by_side_unless_stacking_makes_them_much_bigger() -> None:
    for size in ((3.1, 3.1), (6.0, 3.4), (2.6, 2.8)):
        fig = two_named_spheres(*size)
        first, second = (s.ax.get_position(original=True) for s in fig._qcs_bloch)
        assert first.y0 == second.y0 and first.x1 <= second.x0 + 1e-9, size


def test_six_spheres_use_the_height_of_a_tall_figure() -> None:
    fig = bloch_figure([(0.0, 0.0, 1.0)] * 6, build_tokens("light"))
    fig.set_size_inches(6.0, 5.6)
    bloch_relayout(fig)
    assert sphere_side(fig) > 1.6  # 一橫排只有 1.0
    cells = [s.ax.get_position(original=True) for s in fig._qcs_bloch]
    reading_order = sorted(range(6), key=lambda k: (-cells[k].y0, cells[k].x0))
    assert reading_order == list(range(6))  # 由左到右、由上到下


@pytest.mark.parametrize("size", [(1.4, 3.1), (1.4, 1.5), (1.6, 1.2), (1.0, 1.0), (2.2, 1.4)])
@pytest.mark.parametrize("names", [LONG_NAMES, ["Before · my_long_register_name"] * 2])
def test_long_names_never_run_into_the_next_sphere(size, names) -> None:
    fig = two_named_spheres(*size, names)
    boxes = _text_boxes(fig)
    width, height = fig.get_size_inches() * fig.dpi
    for label, box in boxes:
        assert box.x0 >= -1 and box.x1 <= width + 1 and box.y0 >= -1 and box.y1 <= height + 1, label
    clashes = [
        (a[0], b[0]) for i, a in enumerate(boxes) for b in boxes[i + 1 :] if _overlaps(a[1], b[1])
    ]
    assert not clashes, clashes


def test_a_shortened_name_comes_back_when_there_is_room_again() -> None:
    fig = two_named_spheres(1.0, 1.0)
    fig.set_size_inches(6.0, 3.4)
    bloch_relayout(fig)
    assert [s.name.get_text() for s in fig._qcs_bloch] == LONG_NAMES


def test_bloch_footer_is_hidden_when_there_is_no_room_for_it() -> None:
    fig = bloch_figure([(0.0, 0.0, 1.0)], build_tokens("dark"), size=(6.0, 3.4))
    sphere = fig._qcs_bloch[0]
    assert sphere.theta.get_visible() and sphere.phi.get_visible()
    fig.set_size_inches(6.0, 1.2)  # 太矮：球會被擠成一小點，所以收起下方數值
    bloch_relayout(fig)
    assert not sphere.theta.get_visible() and not sphere.phi.get_visible()
    fig.set_size_inches(6.0, 3.4)  # 空間回來了就再顯示
    bloch_relayout(fig)
    assert sphere.theta.get_visible()


def test_bloch_header_and_footer_show_the_right_numbers() -> None:
    fig = bloch_figure(
        [(0.0, 0.0, 0.0), (0.6, 0.0, 0.8)],
        build_tokens("light"),
        labels={"theta": "Theta {v}"},
        size=(8.0, 3.6),
    )
    mixed, pure = fig._qcs_bloch
    assert mixed.name.get_text() == "q[0]" and mixed.radius.get_text() == "|r| = 0.000"
    assert mixed.phi.get_text() == "φ = —"
    assert mixed.theta.get_text() == "Theta —"  # 標籤可以換成翻譯
    assert pure.name.get_text() == "q[1]" and pure.radius.get_text() == "|r| = 1.000"
    assert pure.phi.get_text() == "φ = 0.0°"
    assert pure.theta.get_text() == "Theta 36.9°"


def test_bloch_vectors_do_not_build_a_full_density_matrix(monkeypatch) -> None:
    from qiskit.quantum_info import DensityMatrix

    original = DensityMatrix.__init__

    def guard(self, data, *args, **kwargs):
        assert np.asarray(data).size <= 4, "單一位元只需要 2×2 的約化密度矩陣"
        original(self, data, *args, **kwargs)

    monkeypatch.setattr(DensityMatrix, "__init__", guard)
    vec = np.zeros(2**10, dtype=complex)
    vec[0] = vec[-1] = 1 / np.sqrt(2)
    np.testing.assert_allclose(bloch_vectors(vec), np.zeros((10, 3)), atol=1e-12)
