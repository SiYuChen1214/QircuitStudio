"""曲線圖：參數掃描、能階與熵。理想的值畫虛線、含雜訊的畫實線；顏色來自設計權杖。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import matplotlib
from matplotlib.figure import Figure
from matplotlib.layout_engine import TightLayoutEngine
from matplotlib.legend import Legend

from qcs.core.sim.scan import ScanResult
from qcs.core.viz.figures import (
    HEADER_MARGIN,
    HEADER_ROW_GAP,
    HEADING_GAP,
    PANEL_PAD,
    PANEL_TEXT,
    HeaderLayout,
    mpl_rc,
)

METRICS = ("fidelity", "prob", "expval")  # 圖上可以選的三組曲線
MARKERS = (None, "o", "s", "^")  # 顏色只有四種，第五條起用標記分開（最多 16 條機率曲線）
MAX_HEADER_LINES = 4  # 線再多，圖例就不和標題放在一起：列數太多，曲線會沒有高度
MAX_NAMED_LINES = 12  # 能階再多就不畫圖例


class _SideLegend(TightLayoutEngine):
    """圖例直的排在繪圖區右邊，最下面一列留給橫軸的名稱。太高就先縮小、排密，再不行才分成幾欄。

    圖例不參與邊界的計算：它比繪圖區高時，曲線才不會跟著被壓扁。"""

    def __init__(self, legend: Callable[..., Legend]) -> None:
        super().__init__(pad=PANEL_PAD)
        self._legend = legend  # matplotlib 的圖例建好之後不能改欄數，要重做

    def execute(self, fig: Figure) -> None:
        ax, margin = fig.axes[0], HEADER_MARGIN * fig.dpi / 72
        count = len(ax.get_legend().get_texts())
        ax.get_legend().set_in_layout(False)
        # 從同一個起點排：橫軸的名稱比繪圖區寬時會影響邊界，重畫一次大小才不會變
        fig.subplots_adjust(left=0.1, right=0.9)
        super().execute(fig)
        ax.get_tightbbox(fig._get_renderer())  # 橫軸的名稱移到新的位置
        room = fig.bbox.height - ax.xaxis.label.get_window_extent().y1 - 2 * margin
        at = (1 - margin / fig.bbox.width, 1 - margin / fig.bbox.height)
        small = {"fontsize": 7.5, "labelspacing": 0.05}
        for style in ({"ncols": 1}, *({"ncols": n, **small} for n in range(1, count + 1))):
            legend = self._legend(
                loc="upper right", bbox_to_anchor=at, bbox_transform=fig.transFigure,
                borderpad=0, borderaxespad=0, **style,
            )  # fmt: skip
            legend.set_in_layout(False)
            box = legend.get_window_extent()
            if box.height <= room:
                break
        fig.subplots_adjust(right=(box.x0 - 2 * margin) / fig.bbox.width)


def add_line_header(fig: Figure, ax, tokens: Mapping[str, Any], title: str = "") -> None:
    """圖的左上角寫一行小字，線多於一條時加圖例，然後決定四周留多少。

    面板裡的圖又矮又窄：圖例畫在圖裡會蓋住曲線，固定放在右邊會把曲線擠成一小條。"""
    count = len(ax.get_legend_handles_labels()[1])
    beside = count > MAX_HEADER_LINES  # 圖例放在曲線右邊，左上角的字不必和它對齊
    heading = ax.set_title(
        title,
        loc="left",
        pad=HEADER_ROW_GAP if beside else HEADING_GAP,
        fontsize=PANEL_TEXT,
        color=tokens["color.text-muted"],
    )

    def legend(**place) -> Legend:
        style = {
            "frameon": False,
            "loc": "lower right",
            "bbox_to_anchor": (1.0, 1.0),
            "ncols": count,
            "borderaxespad": 0.6,
            "borderpad": 0,
            "fontsize": PANEL_TEXT,
            "handlelength": 1.3,
            "handletextpad": 0.4,
            "columnspacing": 0.8,
            "labelcolor": tokens["color.text"],  # 繪製時會重做圖例，那時 rc_context 已經失效
        }
        return ax.legend(**(style | place))

    if count < 2:  # 只有一條線時，縱軸或左上角已經寫了是什麼
        fig.set_layout_engine("tight", pad=PANEL_PAD)
        return
    legend()
    fig.set_layout_engine(
        _SideLegend(legend)
        if beside
        else HeaderLayout(heading, legend, gap=HEADING_GAP, pad=PANEL_PAD)
    )


def available_metrics(result: ScanResult) -> list[str]:
    """這份結果裡有哪幾組曲線可以畫。"""
    keys = list(result.series)
    out = []
    if "fidelity" in keys:
        out.append("fidelity")
    if any(k.startswith("p:") or k.startswith("p_ideal:") for k in keys):
        out.append("prob")
    if "expval" in keys or "expval_ideal" in keys:
        out.append("expval")
    return out


def scan_figure(
    result: ScanResult,
    tokens: Mapping[str, Any],
    metric: str,
    *,
    title: str = "",
    x_label: str | None = None,
    labels: Mapping[str, str] | None = None,
    size: tuple[float, float] = (6.0, 3.6),
) -> Figure:
    """metric：fidelity、prob 或 expval。labels：曲線名稱的翻譯（理想、含雜訊、保真度、⟨…⟩）。
    title：左上角的一行小字，用來說明圖例看不出來的事（例如虛線是理想值）。"""
    labels = labels or {}
    palette = [
        tokens["chart.ideal"],
        tokens["chart.noisy"],
        tokens["chart.mitigated"],
        tokens["color.text-muted"],  # 第四條：gate.rotation 和主色太像，改用灰色
    ]
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        ax = fig.subplots()
        x = result.x
        if metric == "fidelity":
            if "fidelity" in result.series:
                ax.plot(
                    x, result.series["fidelity"], color=palette[0], label=labels.get("fidelity")
                )
            ax.set_ylabel(labels.get("fidelity", ""))
        elif metric == "expval":
            text = result.pauli
            if "expval_ideal" in result.series:
                ax.plot(
                    x, result.series["expval_ideal"], "--", color=palette[0],
                    label=f"{labels.get('ideal', '')} 〈{text}〉",
                )  # fmt: skip
            if "expval" in result.series:
                ax.plot(
                    x, result.series["expval"], color=palette[1],
                    label=f"{labels.get('noisy', '')} 〈{text}〉",
                )  # fmt: skip
            ax.set_ylabel(f"〈{text}〉")
        else:
            states = sorted(
                {k.split(":", 1)[1] for k in result.series if k.startswith(("p:", "p_ideal:"))}
            )
            # 標記疏一點，曲線才看得清楚；各條錯開，重疊的線也看得到底下那條
            gap = max(len(x) // 8, 1)
            for i, state in enumerate(states):
                look = {
                    "color": palette[i % len(palette)],
                    "marker": MARKERS[i // len(palette) % len(MARKERS)],
                    "markevery": (i % gap, gap),
                    "markersize": 4,
                }
                if f"p_ideal:{state}" in result.series:
                    ax.plot(x, result.series[f"p_ideal:{state}"], "--", alpha=0.85, **look)
                if f"p:{state}" in result.series:
                    ax.plot(x, result.series[f"p:{state}"], label=f"|{state}〉", **look)
                elif f"p_ideal:{state}" in result.series:  # 沒有雜訊時圖例掛在理想的線上
                    ax.lines[-1].set_label(f"|{state}〉")
            ax.set_ylabel(labels.get("prob", ""))
        ax.set_xlabel(x_label if x_label is not None else result.x_label, fontsize=9)
        ax.grid(alpha=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        add_line_header(fig, ax, tokens, title)
    return fig


def line_figure(x, lines, tokens, xlabel, ylabel, names) -> Figure:
    """能階與熵：和掃描圖同樣的主題、線條與座標格式。

    縱軸的名稱橫寫在左上角：直寫的「Subsystem entropy (bits)」比面板裡的圖還高，頭尾會被切掉。"""
    palette = (
        tokens.get("chart.ideal") or tokens["color.accent"],
        tokens.get("chart.noisy") or tokens["gate.multi"],
        tokens.get("chart.mitigated") or tokens["gate.phase"],
        tokens.get("chart.reference") or tokens["color.text-muted"],
    )
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=(6, 3.6))
        ax = fig.subplots()
        styles = ("-", "--", "-.", ":")
        named = len(names) <= MAX_NAMED_LINES
        for i, (values, name) in enumerate(zip(lines, names, strict=True)):
            ax.plot(
                x,
                values,
                color=palette[i % len(palette)],
                linestyle=styles[i // len(palette) % len(styles)],
                label=name if named else None,
            )
        ax.set_xlabel(xlabel, fontsize=9)
        ax.grid(alpha=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        add_line_header(fig, ax, tokens, ylabel)
        return fig
