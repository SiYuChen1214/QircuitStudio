"""逐步檢視的糾纏曲線（階段 5f）：每一步對同一個二分的子系統熵或對數負性。

- 線型和掃描圖一致：理想畫虛線、含雜訊畫實線。顏色來自設計權杖，理想／雜訊和直方圖用同兩格，
  之後「圖表資料色和強調色分開」（P2 第 4 批）會一起涵蓋這張圖。
- 實心點：整個態是純態；空心點：是混態（雜訊，或測量／重置之後「所有結果的平均」）。
  混態時子系統熵 S 不是糾纏量，圖例會寫明。
- 游標（直線＋那一步的圓圈）用 set_curve_cursor 移動，不整張重畫：播放時每一步都會移動。
- 圖很矮時收起軸名稱、圖例排成一排放在圖的上面，高度留給曲線；圖的大小改變時呼叫 curve_relayout。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import matplotlib
import numpy as np
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

from qcs.core.inspector.entanglement import EntanglementCurve
from qcs.core.viz.figures import mpl_rc

MARKERS_UP_TO = 80  # 步驟比這多就不畫點（點會擠成一條粗線）
SHORT_PT = 112.0  # 比這矮（約 155 px）算是很矮的圖：縱軸名稱已經比繪圖區還高


def _palette(tokens: Mapping[str, Any]) -> tuple[str, str]:
    """理想、雜訊的顏色：和直方圖同兩格。"""
    return tokens["chart.ideal"], tokens["chart.noisy"]


def _draw(ax, curve: EntanglementCurve, measure: str, color: str, style: str, label: str) -> None:
    x, y = curve.steps, curve.values(measure)
    ax.plot(x, y, style, color=color, linewidth=1.6, label=label, zorder=3)
    if len(x) > MARKERS_UP_TO:
        return
    pure = curve.pure
    if pure.any():
        ax.scatter(x[pure], y[pure], s=18, color=color, zorder=4, linewidths=0)
    if (~pure).any():
        ax.scatter(
            x[~pure], y[~pure], s=22, facecolors="none", edgecolors=color, linewidths=1.2, zorder=4
        )


def entanglement_figure(
    ideal: EntanglementCurve,
    noisy: EntanglementCurve | None,
    measure: str,
    num_qubits: int,
    tokens: Mapping[str, Any],
    *,
    cursor: int | None = None,
    labels: Mapping[str, str] | None = None,
    size: tuple[float, float] = (5.0, 3.0),
) -> Figure:
    """labels：已翻譯的 ideal、noisy、x（橫軸）、y（縱軸）、mixed（空心點的圖例）、title。"""
    labels = labels or {}
    ideal_color, noisy_color = _palette(tokens)
    muted = tokens["color.text-muted"]
    a = len(ideal.subsystem)
    ceiling = float(min(a, num_qubits - a))  # 純態的最大值：min(|A|, |B|) 位元
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        ax = fig.subplots()
        _draw(ax, ideal, measure, ideal_color, "--", labels.get("ideal", ""))
        if noisy is not None:
            _draw(ax, noisy, measure, noisy_color, "-", labels.get("noisy", ""))
        mixed = (~ideal.pure).any() or (noisy is not None and (~noisy.pure).any())
        if mixed and labels.get("mixed") and len(ideal.steps) <= MARKERS_UP_TO:
            ax.scatter(
                [], [], s=22, facecolors="none", edgecolors=muted, linewidths=1.2,
                label=labels["mixed"],
            )  # fmt: skip
        top = max(ceiling, float(np.max(ideal.values(measure), initial=0.0)))
        if noisy is not None:
            top = max(top, float(np.max(noisy.values(measure), initial=0.0)))
        ax.set_ylim(-0.04 * max(top, 1.0), max(top, 1.0) * 1.08)
        last = int(ideal.steps[-1]) if len(ideal.steps) else 0
        ax.set_xlim(-0.4, last + 0.4)
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.set_xlabel(labels.get("x", ""))
        ax.set_ylabel(labels.get("y", ""))
        ax.grid(alpha=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        if labels.get("title"):
            ax.set_title(labels["title"])
        line = ax.axvline(0, color=muted, linewidth=1.0, alpha=0.9, zorder=2)
        ring = ax.scatter(
            [], [], s=70, facecolors="none", edgecolors=tokens["color.text"], linewidths=1.4,
            zorder=5, clip_on=False,  # 圖很矮時，最高與最低的那一圈會超出繪圖區
        )  # fmt: skip
        fig._qcs_curve = (ax, line, ring, ideal, measure)  # type: ignore[attr-defined]
        set_curve_cursor(fig, cursor)
    fig._qcs_curve_rc = mpl_rc(tokens)  # type: ignore[attr-defined]  # 之後重建圖例要用同樣的字型與顏色
    curve_relayout(fig)
    return fig


def curve_relayout(fig: Figure) -> None:
    """依圖現在的高度決定要不要軸名稱、圖例放哪裡。

    量的名稱在圖上方的按鈕、步驟在滑桿旁邊都有，矮的時候先收起來。"""
    info = getattr(fig, "_qcs_curve", None)
    short = fig.get_figheight() * 72.0 < SHORT_PT
    if info is None or short == getattr(fig, "_qcs_curve_short", None):
        return
    fig._qcs_curve_short = short  # type: ignore[attr-defined]
    fig.set_layout_engine("tight", pad=0.3 if short else 1.08)  # 1.08 是 matplotlib 的預設
    ax = info[0]
    ax.xaxis.label.set_visible(not short)
    ax.yaxis.label.set_visible(not short)
    if not ax.get_legend_handles_labels()[0]:
        return
    with matplotlib.rc_context(fig._qcs_curve_rc):  # type: ignore[attr-defined]
        if short:
            ax.legend(
                frameon=False, loc="lower left", bbox_to_anchor=(0.0, 1.0), ncols=3, fontsize=8,
                borderpad=0.1, borderaxespad=0.0, columnspacing=1.4,
            )  # fmt: skip
        else:
            ax.legend(frameon=False, loc="upper left", fontsize=8)


def set_curve_cursor(fig: Figure, step: int | None) -> None:
    """把游標（直線＋圓圈）移到這一步；None 就藏起來。"""
    info = getattr(fig, "_qcs_curve", None)
    if info is None:
        return
    _ax, line, ring, ideal, measure = info
    if step is None:
        line.set_visible(False)
        ring.set_offsets(np.empty((0, 2)))
        return
    line.set_visible(True)
    line.set_xdata([step, step])
    hit = np.flatnonzero(ideal.steps == step)
    if hit.size:
        ring.set_offsets([[step, float(ideal.values(measure)[hit[0]])]])
    else:
        ring.set_offsets(np.empty((0, 2)))


def curve_step_at(fig: Figure, xdata: float | None) -> int | None:
    """點圖：離橫座標最近的步驟（超出範圍就是頭尾）。"""
    info = getattr(fig, "_qcs_curve", None)
    if info is None or xdata is None or not np.isfinite(xdata):
        return None
    steps = info[3].steps
    if steps.size == 0:
        return None
    return int(steps[int(np.argmin(np.abs(steps - xdata)))])
