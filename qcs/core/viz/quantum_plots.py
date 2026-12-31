"""階段 4 的圖：狀態向量的 LaTeX、Q-sphere、密度矩陣的城市圖與 Hinton 圖、Pauli 向量圖、么正矩陣。

每種圖分成兩層：
1. **資料函式**（`*_data`、`ket_terms`…）：純數字、沒有 matplotlib，可以直接和 Qiskit 或解析值比對。
2. **畫圖函式**（`*_figure`）：用設計權杖（tokens）上色，和直方圖、狀態向量圖一樣跟著主題走，
   匯出時換成紙本主題就是白底黑字。

顏色的意思全程一致：**相位**用 `phase_color`（相位 0＝強調色，沿色相環轉），和狀態向量圖、相位色環相同；
密度矩陣元素是複數，所以城市圖的實部與虛部用「正（相位 0）」與「負（相位 π）」兩個顏色。
位元順序：基底態寫成 `|q_0 q_1…q_{n-1}⟩`，**最左邊是 q0**（介面順序，見 `qcs.core.bitorder`）。
輸入的狀態向量、密度矩陣、么正矩陣是 Qiskit 慣例；這裡的資料函式與圖一律換成介面順序再排列、標示。
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

import matplotlib
import numpy as np
from matplotlib.artist import Artist
from matplotlib.figure import Figure
from matplotlib.layout_engine import ConstrainedLayoutEngine, LayoutEngine
from matplotlib.patches import Rectangle

from qcs.core import bitorder
from qcs.core.analysis.info import AnalysisError, num_qubits_of
from qcs.core.messages import lmsg
from qcs.core.viz.figures import _draw_phase_legend, mpl_rc, phase_base, phase_color

# 各種圖的規模上限：超過就沒有意義（看不清楚）或太慢（每一格都是一個 3D 物件）
CITY_MAX_QUBITS = 4  # 16×16 = 256 根長條 ×2
HINTON_MAX_QUBITS = 5  # 32×32 = 1024 個方塊
PAULIVEC_MAX_QUBITS = 5  # 4⁵ = 1024 種 Pauli 字串
PAULIVEC_MAX_BARS = 64  # 圖上最多畫幾根長條（其餘依大小取最大的）
QSPHERE_MAX_QUBITS = 6  # 2⁶ = 64 個點
UNITARY_TEXT_MAX_QUBITS = 3  # 8×8：每格寫得下數字
UNITARY_MAX_QUBITS = 5  # 32×32：只畫顏色
LATEX_MAX_TERMS = 64
KET_PREVIEW_TERMS = 6  # 進階圖表即時預覽的上限，複製與匯出仍用 LATEX_MAX_TERMS
LABEL_MAX_QUBITS = 4  # Q-sphere 上最多標到幾個位元的基底態名稱（再多就擠成一團）
KET_LEFT, KET_INDENT, KET_RIGHT = 0.04, 0.1, 0.97  # 算式第一行、後面各行的起點，與最右邊的界線
KET_SCALES = (1.0, 0.9, 0.8, 0.7, 0.6, 0.5)  # 放不下時字級依序縮小
KET_MIN_SIZE = 5.0  # 算式最小的字級（點）
KET_NOTE_ROOM = 0.16  # 有位元順序或「只顯示幾項」的說明時，下緣留給它的高度比例
AMP_TOL = 1e-9  # 振幅小於這個值當作 0


def require_qubits(n: int, limit: int, what: str) -> None:
    """位元數超過這種圖的上限就丟白話的 AnalysisError（畫圖前先檢查，才不會白算一大堆）。"""
    if n > limit:
        raise AnalysisError(lmsg("core.viz.quantum_plots.01", what=what, limit=limit, n=n))


# ═══ 1. 狀態向量的 LaTeX ═══════════════════════════════════════════
@dataclass(frozen=True)
class KetTerm:
    index: int  # 基底態的索引
    ket: str  # 位元字串，最左邊是 q0
    amplitude: complex
    sign: int  # +1 或 −1（整個係數的正負號；虛數單位 i 放在 body 裡）
    body: str  # 係數去掉正負號的 LaTeX，例如 \frac{1}{\sqrt{2}}、i\frac{1}{2}；係數是 1 時是空字串


def _square_free(k: int) -> tuple[int, int]:
    """k = a²·b（b 沒有平方因子）→ (a, b)，讓 √k = a·√b。"""
    a, b, f = 1, k, 2
    while f * f <= b:
        while b % (f * f) == 0:
            a *= f
            b //= f * f
        f += 1
    return a, b


def _nice_modulus(r2: float) -> str | None:
    """振幅大小 r（傳入 r²，比較準）的 LaTeX；認不出常見的形式就回傳 None；r = 1 回傳空字串。

    常見的形式：1/2、1/√2、1/√3、√3/2、1/2√2…（分母不超過 64 的有理數的平方根）。
    """
    if r2 < AMP_TOL:
        return None
    fraction = Fraction(r2).limit_denominator(64)
    if abs(float(fraction) - r2) > 1e-9:
        return None
    p, q = fraction.numerator, fraction.denominator
    if p == q:
        return ""
    (pa, pb), (qa, qb) = _square_free(p), _square_free(q)
    if pb != 1 and qb != 1:  # 分子分母都有根號：整個包在一個根號裡
        return rf"\sqrt{{\frac{{{p}}}{{{q}}}}}"
    num = str(pa) if pb == 1 else (rf"{pa}\sqrt{{{pb}}}" if pa > 1 else rf"\sqrt{{{pb}}}")
    root_b = rf"{qa}\sqrt{{{qb}}}" if qa > 1 else rf"\sqrt{{{qb}}}"
    den = str(qa) if qb == 1 else root_b
    return num if den == "1" else rf"\frac{{{num}}}{{{den}}}"


def _angle_latex(phase: float) -> str | None:
    """相位（弧度，已化到 (−π, π]）的 LaTeX：π 的簡單分數（分母 ≤ 12）就寫成 e^{iπ·k/m}，否則 None。"""
    ratio = Fraction(phase / math.pi).limit_denominator(12)
    if abs(float(ratio) * math.pi - phase) > 1e-9:
        return None
    k, m = ratio.numerator, ratio.denominator
    sign = "-" if k < 0 else ""
    k = abs(k)
    top = "\\pi" if k == 1 else f"{k}\\pi"
    return f"e^{{{sign}i{top}}}" if m == 1 else f"e^{{{sign}i\\frac{{{top}}}{{{m}}}}}"


def amplitude_latex(a: complex) -> tuple[int, str]:
    """一個複數振幅 → (正負號, 去掉正負號的 LaTeX)。正負號的「+」「−」由呼叫端接在項與項之間。

    - 實數：±（大小）；純虛數：±i（大小）；
    - 其他複數：（大小）e^{iφ}（φ 是 π 的簡單分數時），認不出的寫成小數。
    大小是常見形式（1、1/2、1/√2、√3/2、1/√3…）就寫成分數與根號，否則寫成小數。
    """
    r = abs(a)
    phase = math.atan2(a.imag, a.real)
    if abs(phase) < 1e-9:
        sign, unit = 1, ""
    elif abs(abs(phase) - math.pi) < 1e-9:
        sign, unit = -1, ""
    elif abs(phase - math.pi / 2) < 1e-9:
        sign, unit = 1, "i"
    elif abs(phase + math.pi / 2) < 1e-9:
        sign, unit = -1, "i"
    else:
        fallback = f"e^{{{phase:.4g}i}}" if phase < 0 else f"e^{{i\\,{phase:.4g}}}"
        sign, unit = 1, _angle_latex(phase) or fallback
    modulus = _nice_modulus(r * r)
    if modulus is None:
        modulus = f"{r:.4g}"
    return sign, f"{modulus}{unit}"


def ket_terms(vector: Any, *, tol: float = AMP_TOL) -> list[KetTerm]:
    """狀態向量裡每一個不為 0 的基底態，依介面上的位元字串（最左邊是 q0）排列。

    KetTerm.index 是 Qiskit 狀態向量的索引；KetTerm.ket 是介面上的字串。"""
    vec = np.asarray(getattr(vector, "data", vector), dtype=complex)
    n = num_qubits_of(vec)
    terms, _ = _ket_selection(vec, n, limit=None, tol=tol)
    return terms


def _ket_selection(
    vec: np.ndarray, n: int, *, limit: int | None, strongest: bool = False, tol: float = AMP_TOL
) -> tuple[list[KetTerm], int]:
    """先挑出要顯示的項再辨認分數和相位，避免替整個向量排算式。另回傳非零項總數。"""
    order = bitorder.order(n)
    magnitudes = np.abs(vec)[order]
    total = int(np.count_nonzero(magnitudes > tol))
    if strongest and limit and total > limit:
        # 只排序入選的少數項。分界上的等大振幅按介面位元順序取，結果不隨分割演算法改變。
        cutoff = np.partition(magnitudes, -limit)[-limit]
        larger = np.flatnonzero(magnitudes > cutoff)
        larger = larger[np.argsort(-magnitudes[larger], kind="stable")]
        tied = np.flatnonzero(magnitudes == cutoff)[: limit - len(larger)]
        selected = np.concatenate((larger, tied))
    else:
        selected = np.flatnonzero(magnitudes > tol)[:limit]
    terms = []
    for index in order[selected]:
        value = complex(vec[index])
        sign, body = amplitude_latex(value)
        terms.append(KetTerm(int(index), bitorder.label(int(index), n), value, sign, body))
    return terms, total


def _term_latex(term: KetTerm, first: bool) -> str:
    """一項。第一項正號省略、負號貼在最前面；後面的項一律帶「+ 」或「- 」（符號和項之間有空格）。"""
    ket = rf"{term.body}|{term.ket}\rangle"
    if first:
        return f"-{ket}" if term.sign < 0 else ket
    return f"- {ket}" if term.sign < 0 else f"+ {ket}"


def ket_latex_lines(
    vector: Any, *, per_line: int = 3, name: str = "\\psi", max_terms: int = LATEX_MAX_TERMS
) -> tuple[list[str], bool]:
    """狀態向量的 LaTeX，分成幾行（每行最多 per_line 項），可以直接放進 $…$ 或 matplotlib 的 mathtext。

    回傳（各行, 是否因為項數太多而截斷）。第一行以「|ψ⟩ = 」開頭，之後的行以「+」或「−」開頭。
    """
    vec = np.asarray(getattr(vector, "data", vector), dtype=complex)
    shown, total = _ket_selection(vec, num_qubits_of(vec), limit=max_terms)
    truncated = total > max_terms
    if not shown:
        return [f"|{name}\\rangle = 0"], False
    pieces = []
    for i, term in enumerate(shown):
        text = _term_latex(term, first=i == 0)
        pieces.append(text)
    lines = []
    for start in range(0, len(pieces), per_line):
        body = " ".join(pieces[start : start + per_line])
        lines.append(f"|{name}\\rangle = {body}" if start == 0 else body)
    if truncated:
        lines[-1] += " + \\cdots"
    return lines, truncated


def ket_latex(vector: Any, *, name: str = "\\psi", max_terms: int = LATEX_MAX_TERMS) -> str:
    """整個算式的 LaTeX 原始碼（一行，給「複製 LaTeX」用）。"""
    lines, _truncated = ket_latex_lines(vector, per_line=max_terms, name=name, max_terms=max_terms)
    return " ".join(lines)


def add_order_note(fig: Figure, tokens: Mapping[str, Any], *, x: float = 0.5) -> None:
    """在圖的下緣註明位元字串的順序。單獨看一張圖時，會以為和 Qiskit 一樣最右邊是 q0。

    匯出用；面板旁邊已經有說明。算式與城市圖排版時會避開這行字。"""
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig._qcs_order_note = fig.text(
            x, 0.02, lmsg("core.viz.figures.01"), ha="left" if x < 0.5 else "center", va="bottom",
            fontsize=8, color=tokens["color.text-muted"],
        )  # fmt: skip


class _KetLayout(LayoutEngine):
    """繪製時依文字的實際寬度換行。字型與字級在建圖之後還可能改（匯出預設組），不能先估算。

    先減少每行的項數，還是放不下才縮小字級。縮到最小仍放不下就少寫幾項並註明，不讓任何一項只露出一半。"""

    _adjust_compatible = True
    _colorbar_gridspec = False

    def __init__(
        self, ax, pieces: list[str], head: str, per_line: int, total: int, *, preview: bool
    ) -> None:
        super().__init__()
        self._preview = preview
        self._ax, self._pieces, self._head = ax, pieces, head
        self._per_line, self._total = per_line, total
        self._applied: float | None = None
        self._base = 0.0

    def _wrap(self, per_line: int, count: int) -> list[str]:
        shown = self._pieces[:count]
        lines = [" ".join(shown[i : i + per_line]) for i in range(0, count, per_line)]
        lines[0] = self._head + lines[0]
        if count < self._total:
            lines[-1] += " + \\cdots"
        return lines

    def _place(self, lines: list[str], size: float, bottom: float) -> None:
        ax = self._ax
        while len(ax.texts) > len(lines):
            ax.texts[-1].remove()
        while len(ax.texts) < len(lines):
            ax.text(0, 0, "", transform=ax.transAxes).update_from(ax.texts[0])
        for i, (text, line) in enumerate(zip(ax.texts, lines, strict=True)):
            y = 0.95 - (i + 0.5) / len(lines) * (0.95 - bottom)
            text.set(position=(KET_LEFT if i == 0 else KET_INDENT, y), text=f"${line}$")
            text.set_fontsize(size)

    def _fits(self, renderer, bottom: float) -> bool:
        width, height = self._ax.bbox.width, self._ax.bbox.height
        boxes = (text.get_window_extent(renderer) for text in self._ax.texts)
        row = height * (0.95 - bottom) / len(self._ax.texts)
        left = self._ax.bbox.x0
        return all(b.x1 - left <= width * KET_RIGHT and b.height <= row for b in boxes)

    def execute(self, fig: Figure) -> None:
        current = self._ax.texts[0].get_fontsize()
        if current != self._applied:  # 外面改過字級：以新的為準，之後每次都從同一個起點排
            self._base = current
        renderer = fig._get_renderer()
        note = fig._qcs_ket_note
        sizes = [self._base * k for k in KET_SCALES if self._base * k >= KET_MIN_SIZE]
        count = len(self._pieces)
        while True:
            hidden = count < self._total
            note.set_visible(hidden)
            if hidden:
                note.set_text(
                    lmsg("core.viz.quantum_plots.omitted", omitted=self._total - count)
                    if self._preview
                    else lmsg("core.viz.quantum_plots.02", LATEX_MAX_TERMS=count)
                )
            noted = hidden or hasattr(fig, "_qcs_order_note")
            bottom = KET_NOTE_ROOM if noted else 0.05
            for size in sizes or [self._base]:
                for per_line in range(min(self._per_line, count), 0, -1):
                    self._place(self._wrap(per_line, count), size, bottom)
                    if self._fits(renderer, bottom):
                        self._applied = size
                        return
            if count == 1:  # 圖小到連一項都放不下
                self._applied = size
                return
            count = max(1, count * 3 // 4)


def ket_figure(
    vector: Any,
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (6.0, 2.4),
    name: str = "\\psi",
    preview: bool = False,
) -> Figure:
    """把狀態向量寫成算式的圖。面板預覽限制排版工作量，匯出仍保留原來的項數與順序。"""
    vec = np.asarray(getattr(vector, "data", vector), dtype=complex)
    n = num_qubits_of(vec)
    per_line = max(1, min(4, int(size[0] * 0.45 / max(n * 0.12, 0.5))))
    limit = KET_PREVIEW_TERMS if preview and n >= 6 else LATEX_MAX_TERMS
    terms, total = _ket_selection(vec, n, limit=limit, strongest=preview)
    pieces = [_term_latex(term, first=i == 0) for i, term in enumerate(terms)]
    head = f"|{name}\\rangle = "
    if not pieces:
        pieces, total = ["0"], 1
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        ax = fig.add_axes((0, 0, 1, 1))
        ax.axis("off")
        ax.text(0, 0, "", transform=ax.transAxes, ha="left", va="center",
                fontsize=15 if per_line < 4 else 13, color=tokens["color.text"])  # fmt: skip
        fig._qcs_ket_note = fig.text(
            0.96, 0.02, "", ha="right", va="bottom", fontsize=8, color=tokens["color.text-muted"]
        )
        fig.set_layout_engine(_KetLayout(ax, pieces, head, per_line, total, preview=preview))
    return fig


# ═══ 2. Q-sphere ══════════════════════════════════════════════════
@dataclass(frozen=True)
class QSpherePoint:
    index: int
    ket: str
    x: float
    y: float
    z: float
    probability: float
    phase: float  # 弧度，(−π, π]


def qsphere_points(vector: Any) -> list[QSpherePoint]:
    """Q-sphere 上每個基底態的位置。

    - **緯度由 Hamming weight（1 的個數）決定**：|0…0⟩ 在北極、|1…1⟩ 在南極，
      weight 為 w 的基底態在極角 θ = π·w/n 的那一圈。
    - **同一圈裡**依介面上的位元字串（最左邊是 q0）排列，經度平均分開（每一圈錯開半格，
      才不會所有圈的第一個點連成一條線）。QSpherePoint.index 是 Qiskit 狀態向量的索引。
    - 點的大小＝機率、顏色＝相位（畫圖時處理）。
    """
    vec = np.asarray(getattr(vector, "data", vector), dtype=complex)
    n = num_qubits_of(vec)
    by_weight: dict[int, list[int]] = {}
    for index in bitorder.order(n):
        by_weight.setdefault(bin(int(index)).count("1"), []).append(int(index))
    points = []
    for weight, indices in by_weight.items():
        theta = math.pi * weight / n if n else 0.0
        count = len(indices)
        for k, index in enumerate(indices):
            phi = 2 * math.pi * (k + (0.5 if weight % 2 else 0.0)) / count
            amp = vec[index]
            points.append(
                QSpherePoint(
                    index=index,
                    ket=bitorder.label(index, n),
                    x=math.sin(theta) * math.cos(phi),
                    y=math.sin(theta) * math.sin(phi),
                    z=math.cos(theta),
                    probability=float(abs(amp) ** 2),
                    phase=float(np.angle(amp)) if abs(amp) > AMP_TOL else 0.0,
                )
            )
    return sorted(points, key=lambda p: p.ket)


def _label_side(z: float) -> str:
    if abs(z) < 1e-9:
        return "center"
    return "bottom" if z > 0 else "top"


def qsphere_figure(
    vector: Any,
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (4.6, 4.2),
    title: str = "",
    view: tuple[float, float] = (20.0, -60.0),
) -> Figure:
    """Q-sphere：每個基底態一個點，大小＝機率、顏色＝相位。振幅為 0 的基底態畫成小小的空心點（標出位置）。"""
    vec = np.asarray(getattr(vector, "data", vector), dtype=complex)
    n = num_qubits_of(vec)
    require_qubits(n, QSPHERE_MAX_QUBITS, "Q-sphere")
    points = qsphere_points(vec)
    accent = phase_base(tokens)
    # 圓點的大小以「點」計，不會跟著圖縮小：小尺寸要自己縮，不然蓋住基底態的名稱
    dot_scale = min(1.0, min(size) / 4.2) ** 2
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        grid = fig.add_gridspec(
            2, 2, width_ratios=[1, 0.2], height_ratios=[0.5, 0.5], wspace=0.0, hspace=0.0
        )
        ax = fig.add_subplot(grid[:, 0], projection="3d")
        _draw_phase_legend(
            fig.add_subplot(grid[0, 1], projection="polar"),
            tokens,
            lmsg("core.viz.quantum_plots.03"),
        )
        # 球的骨架：赤道與兩條經線，淡淡的
        t = np.linspace(0, 2 * np.pi, 120)
        line_color = tokens["color.border-strong"]
        ax.plot(np.cos(t), np.sin(t), 0 * t, color=line_color, lw=0.8, alpha=0.7)
        ax.plot(np.cos(t), 0 * t, np.sin(t), color=line_color, lw=0.6, alpha=0.4)
        ax.plot(0 * t, np.cos(t), np.sin(t), color=line_color, lw=0.6, alpha=0.4)
        ax.plot([0, 0], [0, 0], [-1.15, 1.15], color=line_color, lw=0.8, alpha=0.6)
        lit = [p for p in points if p.probability > AMP_TOL]
        dark = [p for p in points if p.probability <= AMP_TOL]
        if dark:
            ax.scatter(
                [p.x for p in dark], [p.y for p in dark], [p.z for p in dark],
                s=10, facecolors="none", edgecolors=tokens["color.text-muted"], linewidths=0.6,
            )  # fmt: skip
        if lit:
            ax.scatter(
                [p.x for p in lit], [p.y for p in lit], [p.z for p in lit],
                s=[(30 + 900 * p.probability) * dot_scale for p in lit],
                c=[phase_color(p.phase, accent) for p in lit],
                edgecolors=tokens["color.text"], linewidths=0.7, depthshade=False,
            )  # fmt: skip
            # 把有機率的點連到球心：看得出方向，也像 Bloch 球的向量
            for p in lit:
                ax.plot([0, p.x], [0, p.y], [0, p.z], color=line_color, lw=0.5, alpha=0.5)
        if n <= LABEL_MAX_QUBITS:
            for p in points if n <= 3 else lit:
                ax.text(
                    p.x * 1.22, p.y * 1.22, p.z * 1.22 + 0.02, rf"$|{p.ket}\rangle$", fontsize=7,
                    # 上半球往上長、下半球往下長：字級再大也不會蓋回圓點上
                    ha="center", va=_label_side(p.z), color=tokens["color.text"],
                )  # fmt: skip
        if n > LABEL_MAX_QUBITS:  # 位元少時每個點都有標籤，北極與南極不再另外標（會疊在一起）
            ax.text(
                0,
                0,
                1.3,
                r"$|0\cdots0\rangle$" if n > 1 else r"$|0\rangle$",
                ha="center",
                fontsize=8,
                color=tokens["color.text-muted"],
            )
            ax.text(
                0,
                0,
                -1.34,
                rf"$|{'1' * n}\rangle$" if n <= 3 else r"$|1\cdots1\rangle$",
                ha="center",
                fontsize=8,
                color=tokens["color.text-muted"],
            )
        ax.set_box_aspect((1, 1, 1), zoom=1.35)
        ax.set_xlim(-1, 1)
        ax.set_ylim(-1, 1)
        ax.set_zlim(-1, 1)
        ax.set_axis_off()
        ax.view_init(elev=view[0], azim=view[1])
        if title:
            fig.suptitle(title, color=tokens["color.text"], fontsize=11)
    return fig


# ═══ 3. 密度矩陣：城市圖、Hinton 圖 ═════════════════════════════════
def _density_array(rho: Any) -> np.ndarray:
    """Qiskit 慣例的密度矩陣（純態向量會先變成 |ψ⟩⟨ψ|）。"""
    data = np.asarray(getattr(rho, "data", rho), dtype=complex)
    if data.ndim == 1:
        data = np.outer(data, data.conj())
    if data.ndim != 2 or data.shape[0] != data.shape[1]:
        raise AnalysisError(lmsg("core.viz.quantum_plots.04"))
    num_qubits_of(data)
    return data


def _display_density(rho: Any) -> np.ndarray:
    """密度矩陣的列與行換成介面順序（第 i 列的基底態是 `_basis_labels(n)[i]`）。"""
    return bitorder.matrix(_density_array(rho))


def _basis_labels(n: int) -> list[str]:
    """介面順序的基底態標籤（最左邊是 q0）：第 i 個就是 i 的 n 位二進位。"""
    return [format(i, f"0{n}b") for i in range(2**n)]


@dataclass(frozen=True)
class CityBar:
    row: int
    col: int
    value: float


def city_data(rho: Any) -> tuple[list[CityBar], list[CityBar]]:
    """城市圖的長條：（實部, 虛部）。值為 0 的格子不列出。row、col 是介面順序的索引。"""
    data = _display_density(rho)
    real = [
        CityBar(i, j, float(data[i, j].real))
        for i, j in np.ndindex(*data.shape)
        if abs(data[i, j].real) > AMP_TOL
    ]
    imag = [
        CityBar(i, j, float(data[i, j].imag))
        for i, j in np.ndindex(*data.shape)
        if abs(data[i, j].imag) > AMP_TOL
    ]
    return real, imag


class _CityLayout(LayoutEngine):
    """3D 座標軸的刻度文字在軸的範圍外面。量出實際大小後縮放、置中，讓每一格的文字都留在自己那一半。"""

    _adjust_compatible = True
    _colorbar_gridspec = False

    def execute(self, fig: Figure) -> None:
        renderer = fig._get_renderer()
        pad = renderer.points_to_pixels(3)
        width, height = fig.bbox.width, fig.bbox.height
        note = getattr(fig, "_qcs_order_note", None)
        titles = [
            t.get_window_extent(renderer).y0 for t in fig.texts if t.get_text() and t is not note
        ]
        low_edge = pad if note is None else note.get_window_extent(renderer).y1 + pad
        top = min(titles, default=height) - pad
        cell = width / len(fig.axes)
        for k, ax in enumerate(fig.axes):
            x0, x1, y0 = k * cell + pad, (k + 1) * cell - pad, low_edge
            ax.set_position((k / len(fig.axes), 0, 1 / len(fig.axes), top / height))
            for _ in range(6):  # 文字不隨軸縮放，一次算不準，反覆逼近
                self._thin(ax, renderer)
                box, pos = ax.get_tightbbox(renderer), ax.get_position()
                scale = min((x1 - x0) / box.width, (top - y0) / box.height, 1.0)
                inside = box.x0 >= x0 and box.x1 <= x1 and box.y0 >= y0 and box.y1 <= top
                if inside:
                    break
                w, h = pos.width * width * scale, pos.height * height * scale
                # 外框中心相對於軸的中心偏多少，縮放後就往回移多少
                dx = (box.x0 + box.x1) / 2 - (pos.x0 + pos.x1) / 2 * width
                dy = (box.y0 + box.y1) / 2 - (pos.y0 + pos.y1) / 2 * height
                left = (x0 + x1) / 2 - dx * scale - w / 2
                low = (y0 + top) / 2 - dy * scale - h / 2
                ax.set_position((left / width, low / height, w / width, h / height))

    @staticmethod
    def _thin(ax, renderer) -> None:
        """刻度文字擠在一起時隔幾個標一個，第一個一定留著。"""
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            labels = axis.get_ticklabels()
            for label in labels:
                label.set_visible(True)
            axis.get_tightbbox(renderer)  # 3D 刻度的位置要先算過一次才正確
            boxes = [label.get_window_extent(renderer) for label in labels]
            step = 1
            while step < len(boxes) and any(
                a.overlaps(b) for a, b in itertools.pairwise(boxes[::step])
            ):
                step *= 2
            for i, label in enumerate(labels):
                label.set_visible(i % step == 0)


def density_city_figure(
    rho: Any,
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (7.0, 3.8),
    title: str = "",
    view: tuple[float, float] = (28.0, -55.0),
    fit_labels: bool = False,
) -> Figure:
    """密度矩陣的城市圖：左邊實部 Re(ρ)、右邊虛部 Im(ρ)，長條高度＝元素值，正的與負的用不同顏色。

    fit_labels：匯出用，保證刻度文字不被圖的邊緣切掉。面板要能順暢旋轉，不重新排版。"""
    data = _display_density(rho)
    n = num_qubits_of(data)
    require_qubits(n, CITY_MAX_QUBITS, lmsg("core.viz.quantum_plots.05"))
    dim = 2**n
    positive = phase_color(0.0, phase_base(tokens))
    negative = phase_color(math.pi, phase_base(tokens))
    limit = max(float(np.abs(data.real).max()), float(np.abs(data.imag).max()), 1e-9)
    labels = _basis_labels(n)
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        for k, (part, name) in enumerate(
            (
                (data.real, lmsg("core.viz.quantum_plots.18")),
                (data.imag, lmsg("core.viz.quantum_plots.19")),
            )
        ):
            ax = fig.add_subplot(1, 2, k + 1, projection="3d")
            xs, ys = np.meshgrid(np.arange(dim), np.arange(dim))
            xs, ys, values = xs.ravel(), ys.ravel(), part.T.ravel()  # part.T：x＝行、y＝列
            keep = np.abs(values) > AMP_TOL
            colors = [positive if v > 0 else negative for v in values[keep]]
            if keep.any():  # 虛部全是 0（例如 Bell 態）：這一格是空的，沒有長條可畫
                ax.bar3d(
                    xs[keep] - 0.35, ys[keep] - 0.35, np.zeros(keep.sum()), 0.7, 0.7, values[keep],
                    color=colors, shade=True, edgecolor=tokens["color.border-strong"], linewidth=0.2,
                )  # fmt: skip
            ax.set_zlim(-limit * 1.05, limit * 1.05)
            ticks = np.arange(dim) if dim <= 8 else np.arange(0, dim, 2)
            ax.set_xticks(
                ticks, [labels[i] for i in ticks], fontsize=5, rotation=90 if n > 2 else 0
            )
            ax.set_yticks(ticks, [labels[i] for i in ticks], fontsize=5)
            ax.tick_params(axis="z", labelsize=6)
            ax.set_title(name, fontsize=9, pad=0)
            ax.view_init(elev=view[0], azim=view[1])
            for pane in (ax.xaxis, ax.yaxis, ax.zaxis):
                pane.set_pane_color((0, 0, 0, 0))
        if title:
            fig.suptitle(title, color=tokens["color.text"], fontsize=11)
        fig.subplots_adjust(left=0.0, right=1.0, bottom=0.10, top=0.90, wspace=0.0)
        if fit_labels:
            fig.set_layout_engine(_CityLayout())
    return fig


@dataclass(frozen=True)
class HintonCell:
    row: int
    col: int
    magnitude: float  # |ρ_ij|
    phase: float
    side: float  # 方塊邊長（0～1，面積正比於 |ρ_ij|）


def hinton_data(rho: Any) -> list[HintonCell]:
    """Hinton 圖的方塊：面積 ∝ |ρ_ij|（以最大的元素為滿格），顏色＝相位。0 不畫。
    row、col 是介面順序的索引。"""
    data = _display_density(rho)
    biggest = float(np.abs(data).max())
    if biggest < AMP_TOL:
        return []
    cells = []
    for i, j in np.ndindex(*data.shape):
        magnitude = float(abs(data[i, j]))
        if magnitude > AMP_TOL:
            cells.append(
                HintonCell(
                    i, j, magnitude, float(np.angle(data[i, j])), math.sqrt(magnitude / biggest)
                )
            )
    return cells


def hinton_figure(
    rho: Any,
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (4.6, 4.2),
    title: str = "",
) -> Figure:
    """Hinton 圖：每個元素一個方塊，面積＝|ρ_ij|、顏色＝相位。看得出哪些元素大、有沒有相位差。"""
    data = _density_array(rho)
    n = num_qubits_of(data)
    require_qubits(n, HINTON_MAX_QUBITS, lmsg("core.viz.quantum_plots.06"))
    dim = 2**n
    labels = _basis_labels(n)
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        grid = fig.add_gridspec(
            2, 2, width_ratios=[1, 0.17], height_ratios=[0.5, 0.5], wspace=0.04, hspace=0.0
        )
        ax = fig.add_subplot(grid[:, 0])
        _draw_phase_legend(
            fig.add_subplot(grid[0, 1], projection="polar"),
            tokens,
            lmsg("core.viz.quantum_plots.03"),
        )
        ax.set_facecolor(tokens["color.card"])
        for cell in hinton_data(data):
            ax.add_patch(
                Rectangle(
                    (cell.col - cell.side / 2, dim - 1 - cell.row - cell.side / 2), cell.side, cell.side,
                    facecolor=phase_color(cell.phase, phase_base(tokens)), edgecolor="none",
                )
            )  # fmt: skip
        ax.set_xlim(-0.6, dim - 0.4)
        ax.set_ylim(-0.6, dim - 0.4)
        ax.set_aspect("equal")
        step = 1 if dim <= 16 else 2
        ticks = np.arange(0, dim, step)
        ax.set_xticks(ticks, [labels[i] for i in ticks], rotation=90 if n > 2 else 0, fontsize=6)
        ax.set_yticks(dim - 1 - ticks, [labels[i] for i in ticks], fontsize=6)
        ax.set_xlabel(lmsg("core.viz.quantum_plots.07"))
        ax.set_ylabel(lmsg("core.viz.quantum_plots.08"))
        ax.grid(True, color=tokens["color.border"], linewidth=0.4, alpha=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        if title:
            ax.set_title(title)
        fig.set_layout_engine("constrained")
    return fig


# ═══ 4. Pauli 向量圖 ═════════════════════════════════════════════
def pauli_labels(n: int) -> list[str]:
    """所有 n 個位元的 Pauli 字串（最左邊是 q0），依 I X Y Z 的字典序。"""
    return ["".join(p) for p in itertools.product("IXYZ", repeat=n)]


def paulivec_data(state: Any) -> tuple[list[str], np.ndarray]:
    """Pauli 展開：ρ = 2⁻ⁿ Σ_P ⟨P⟩ P，回傳（Pauli 字串, 期望值 ⟨P⟩ = Tr(ρP)），依 pauli_labels 的順序。

    用 SparsePauliOp.from_operator 一次把整個矩陣展開（比逐一算 4ⁿ 個期望值快很多）。
    """
    from qiskit.quantum_info import Operator, SparsePauliOp

    data = _density_array(state)
    n = num_qubits_of(data)
    require_qubits(n, PAULIVEC_MAX_QUBITS, lmsg("core.viz.quantum_plots.09"))
    expansion = SparsePauliOp.from_operator(Operator(data))
    coefficients = {
        p.to_label(): c for p, c in zip(expansion.paulis, expansion.coeffs, strict=True)
    }
    labels = pauli_labels(n)
    values = np.array(
        [
            (coefficients.get(bitorder.pauli_from_display(label), 0.0) * 2**n).real
            for label in labels
        ]
    )
    return labels, values


class _PauliLayout(ConstrainedLayoutEngine):
    """橫軸的 Pauli 字串放不下時，優先標期望值最大的長條，其餘不標。長條全部保留。"""

    def __init__(self, labels: list[str], values: np.ndarray) -> None:
        super().__init__()
        self._labels = labels
        self._order = np.argsort(-np.abs(values), kind="stable")

    def execute(self, fig: Figure):
        ax = fig.axes[0]
        ax.set_xticks(range(len(self._labels)), self._labels)
        result = super().execute(fig)
        renderer = fig._get_renderer()
        size = ax.get_xticklabels()[0].get_window_extent(renderer).width
        spacing = ax.transData.transform([(0, 0), (1, 0)])[:, 0]
        gap = math.ceil((size + renderer.points_to_pixels(0.5)) / (spacing[1] - spacing[0]))
        if gap > 1:
            shown: list[int] = []
            for i in self._order:
                if all(abs(int(i) - k) >= gap for k in shown):
                    shown.append(int(i))
            shown.sort()
            ax.set_xticks(shown, [self._labels[i] for i in shown])
        return result


def paulivec_figure(
    state: Any,
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (6.0, 3.2),
    title: str = "",
    max_bars: int = PAULIVEC_MAX_BARS,
) -> Figure:
    """Pauli 向量圖：每個 Pauli 字串的期望值 ⟨P⟩（−1～+1）。字串很多時只畫絕對值最大的 max_bars 個。"""
    labels, values = paulivec_data(state)
    order = np.arange(len(labels))
    note = ""
    if len(labels) > max_bars:
        keep = np.sort(np.argsort(-np.abs(values), kind="stable")[:max_bars])
        order = keep
        note = lmsg("core.viz.quantum_plots.10", max_bars=max_bars, labels=len(labels))
    positive = phase_color(0.0, phase_base(tokens))
    negative = phase_color(math.pi, phase_base(tokens))
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        ax = fig.add_subplot(111)
        shown = values[order]
        ax.bar(
            np.arange(len(order)), shown, color=[positive if v >= 0 else negative for v in shown]
        )
        ax.set_xticks(
            np.arange(len(order)),
            [labels[i] for i in order],
            rotation=90,
            fontsize=6 if len(order) > 16 else 8,
        )
        ax.set_ylim(-1.05, 1.05)
        ax.axhline(0, color=tokens["color.border-strong"], linewidth=0.8)
        ax.set_ylabel(lmsg("core.viz.quantum_plots.11"))
        ax.set_xlabel(lmsg("core.viz.quantum_plots.12") + (f"\n{note}" if note else ""))
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        if title:
            ax.set_title(title)
        fig.set_layout_engine(_PauliLayout([labels[i] for i in order], shown))
    return fig


# ═══ 5. 么正矩陣 ═════════════════════════════════════════════════
def format_complex(z: complex, style: str = "rect", digits: int = 3) -> str:
    """複數的文字：rect＝a+bi，polar＝r∠θ°。接近 0 的實部或虛部不寫。"""
    if style == "polar":
        r, deg = abs(z), math.degrees(math.atan2(z.imag, z.real))
        if r < 10 ** (-digits):
            return "0"
        return f"{r:.{digits}g}∠{deg:.0f}°"
    re, im = round(z.real, digits) + 0.0, round(z.imag, digits) + 0.0
    if im == 0:
        return f"{re:.{digits}g}"
    if re == 0:
        return f"{im:.{digits}g}i"
    return f"{re:.{digits}g}{im:+.{digits}g}i"


class _UnitaryLayout(ConstrainedLayoutEngine):
    """窄小面板用刻度和面板說明標示輸入／輸出，放大後恢復標題。"""

    def __init__(self, labels: list[str]) -> None:
        super().__init__()
        self.labels = labels

    def execute(self, fig: Figure):
        ax = fig.axes[0]
        width, height = fig.get_size_inches() * 72
        compact = height < 150 or width < 230
        ax.set_anchor("C" if compact else "W")
        for label in (ax.title, ax.xaxis.label, ax.yaxis.label):
            label.set_visible(not compact)
        side = min(width * 0.75, height) - (38 if compact else 75)
        dim = len(self.labels)
        step = max(1 if dim <= 16 else 2, math.ceil(dim * 10 / max(10, side)))
        ticks = np.arange(0, dim, step)
        labels = [self.labels[i] for i in ticks]
        ax.set_xticks(ticks, labels)
        ax.set_yticks(ticks, labels)
        return super().execute(fig)


class _FitCellLabels(Artist):
    """依實際文字寬度判斷格子是否足夠寬，避免複數疊在相鄰數值上。"""

    def __init__(self, dim: int) -> None:
        super().__init__()
        self.dim = dim
        self.set_in_layout(False)
        self.zorder = 0

    def draw(self, renderer) -> None:
        side = self.axes.get_window_extent(renderer).width / self.dim
        for label in self.axes.texts:
            label.set_visible(True)
        fits = all(
            max(box.width, box.height) + renderer.points_to_pixels(1) <= side
            for box in (label.get_window_extent(renderer) for label in self.axes.texts)
        )
        for label in self.axes.texts:
            label.set_visible(fits)


def unitary_figure(
    matrix: Any,
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (5.2, 4.6),
    title: str = "",
    style: str = "rect",
) -> Figure:
    """么正矩陣：每格的**底色深淺＝|u_ij|、色相＝相位**；位元數 ≤ 3 時格子裡寫出複數（style 決定 a+bi 或 r∠θ）。"""
    data = np.asarray(getattr(matrix, "data", matrix), dtype=complex)
    if data.ndim != 2 or data.shape[0] != data.shape[1]:
        raise AnalysisError(lmsg("core.viz.quantum_plots.13"))
    n = num_qubits_of(data)
    data = bitorder.matrix(data)  # 列與行依介面順序（最左邊是 q0）
    require_qubits(n, UNITARY_MAX_QUBITS, lmsg("core.viz.quantum_plots.14"))
    dim = 2**n
    labels = _basis_labels(n)
    accent = phase_base(tokens)
    card = matplotlib.colors.to_rgb(tokens["color.card"])
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        grid = fig.add_gridspec(1, 2, width_ratios=[1, 0.17], wspace=0.04)
        ax = fig.add_subplot(grid[0, 0])
        legend = fig.add_subplot(grid[0, 1], projection="polar")
        legend.set_anchor("N")
        _draw_phase_legend(legend, tokens, lmsg("core.viz.quantum_plots.03"))
        image = np.zeros((dim, dim, 3))
        for i, j in np.ndindex(dim, dim):
            weight = min(abs(data[i, j]), 1.0)
            color = np.array(phase_color(float(np.angle(data[i, j])), accent))
            image[i, j] = (1 - weight) * np.array(card) + weight * color  # 0 → 背景色，1 → 滿色
        ax.imshow(image, interpolation="nearest", aspect="equal")
        if n <= UNITARY_TEXT_MAX_QUBITS:
            for i, j in np.ndindex(dim, dim):
                if abs(data[i, j]) > AMP_TOL:
                    ax.text(j, i, format_complex(complex(data[i, j]), style), ha="center", va="center",
                            fontsize=7 if dim <= 4 else 5.5, color=tokens["color.text"])  # fmt: skip
            ax.add_artist(_FitCellLabels(dim))
        step = 1 if dim <= 16 else 2
        ticks = np.arange(0, dim, step)
        ax.set_xticks(ticks, [labels[i] for i in ticks], rotation=90 if n > 2 else 0, fontsize=6)
        ax.set_yticks(ticks, [labels[i] for i in ticks], fontsize=6)
        ax.set_xlabel(lmsg("core.viz.quantum_plots.15"))
        ax.set_ylabel(lmsg("core.viz.quantum_plots.16"))
        for side in ax.spines.values():
            side.set_visible(False)
        if title:
            ax.set_title(title)
        fig.set_layout_engine(_UnitaryLayout(labels))
        fig._qcs_unitary = data  # 供面板提示使用，與畫面相同的 q0 最左順序。
    return fig


def matrix_latex(matrix: Any, *, max_qubits: int = UNITARY_TEXT_MAX_QUBITS) -> str:
    """矩陣的 LaTeX 原始碼（pmatrix）。元素的寫法和狀態向量的算式一樣（常見的分數與根號寫成 \\frac、\\sqrt）。

    matrix 是 Qiskit 慣例；寫出來的列與行依介面順序（|00⟩、|01⟩、…，最左邊是 q0），和教科書一致。"""
    data = np.asarray(getattr(matrix, "data", matrix), dtype=complex)
    n = num_qubits_of(data)
    data = bitorder.matrix(data)
    require_qubits(n, max_qubits, lmsg("core.viz.quantum_plots.17"))
    rows = []
    for row in data:
        cells = []
        for z in row:
            if abs(z) < AMP_TOL:
                cells.append("0")
                continue
            sign, body = amplitude_latex(complex(z))
            cells.append(("-" if sign < 0 else "") + (body or "1"))
        rows.append(" & ".join(cells))
    return "\\begin{pmatrix} " + " \\\\ ".join(rows) + " \\end{pmatrix}"
