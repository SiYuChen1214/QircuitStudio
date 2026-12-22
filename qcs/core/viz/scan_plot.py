"""參數掃描的曲線圖。理想的值畫虛線、含雜訊的畫實線；顏色來自設計權杖，介面與匯出共用。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import matplotlib
from matplotlib.figure import Figure

from qcs.core.sim.scan import ScanResult
from qcs.core.viz.figures import mpl_rc

METRICS = ("fidelity", "prob", "expval")  # 圖上可以選的三組曲線
MARKERS = (None, "o", "s", "^")  # 顏色只有四種，第五條起用標記分開（最多 16 條機率曲線）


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
    """metric：fidelity、prob 或 expval。labels：曲線名稱的翻譯（理想、含雜訊、保真度、⟨…⟩）。"""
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
        ax.set_xlabel(x_label if x_label is not None else result.x_label)
        ax.grid(alpha=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        if title:
            ax.set_title(title)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(frameon=False, loc="center left", bbox_to_anchor=(1.01, 0.5))
        fig.set_layout_engine("tight")
    return fig


def line_figure(x, lines, tokens, xlabel, ylabel, names) -> Figure:
    """共用掃描圖的主題、線條及座標格式，也可畫能階與熵。"""
    palette = (
        tokens.get("chart.ideal") or tokens["color.accent"],
        tokens.get("chart.noisy") or tokens["gate.multi"],
        tokens.get("chart.mitigated") or tokens["gate.phase"],
        tokens.get("chart.reference") or tokens["color.text-muted"],
    )
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=(6, 3.6), constrained_layout=True)
        ax = fig.subplots()
        styles = ("-", "--", "-.", ":")
        for i, (values, name) in enumerate(zip(lines, names, strict=True)):
            ax.plot(
                x,
                values,
                color=palette[i % len(palette)],
                linestyle=styles[i // len(palette) % len(styles)],
                label=name,
            )
        ax.set(xlabel=xlabel, ylabel=ylabel)
        ax.grid(alpha=0.6)
        ax.set_axisbelow(True)
        if 1 < len(names) <= 12:
            ax.legend()
        return fig
