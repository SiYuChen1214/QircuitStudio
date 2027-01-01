"""結果圖（matplotlib）。介面面板與匯出用同一份程式，所以畫面和報告上的圖一致。

只用 matplotlib 的 Figure（不用 pyplot），所以不需要 Qt，也沒有全域狀態。
顏色全部來自設計權杖，匯出時換成「紙本」權杖就是白底的報告用圖。
"""

from __future__ import annotations

import colorsys
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import matplotlib
import matplotlib.colors
import matplotlib.ticker
import numpy as np
from matplotlib import font_manager
from matplotlib.artist import Artist
from matplotlib.collections import PolyCollection
from matplotlib.figure import Figure
from matplotlib.layout_engine import ConstrainedLayoutEngine, TightLayoutEngine
from matplotlib.legend import Legend
from matplotlib.lines import Line2D
from matplotlib.offsetbox import AnnotationBbox, DrawingArea
from matplotlib.text import Text
from matplotlib.transforms import ScaledTranslation
from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection

from qcs.core import bitorder
from qcs.core.messages import lmsg

# 圖的外觀只由主題決定。使用者常為了自己的論文圖改過 matplotlibrc（解析度、字級、線寬），
# 不還原的話，解析度設 200 就會讓圖上的字大一倍，圖被擠成一小塊。
matplotlib.rcdefaults()
matplotlib.rcParams["axes.unicode_minus"] = False
# 圖上的字型順序。要「靜態」字型（Regular、Medium、Bold 各一個檔）：matplotlib 不支援可變字型（VF）
# 選粗細，會一律用預設實例，而且把 Noto Sans TC 的可變字型當成最細的 100（Thin），結果所有圖上的字
# 都又細又淡，連「粗體」都沒有效果。所以可變字型的 Noto Sans TC 排在最後面才用。
# IBM Plex Sans TC 與介面字型一致；微軟正黑體是 Windows 內建的靜態字型（有 Regular 與 Bold）。
CJK_FONTS = [
    "IBM Plex Sans TC",
    "Microsoft JhengHei",
    "Microsoft JhengHei UI",
    "Noto Sans CJK TC",
    "DejaVu Sans",
    "Noto Sans TC",
]
PLEX_FILES = ("Regular", "Medium", "SemiBold", "Bold")


def _register_plex_fonts() -> None:
    """把安裝在使用者字型資料夾的 IBM Plex Sans TC 告訴 matplotlib。

    matplotlib 的字型快取只在第一次（或快取被清掉時）掃描；之後才安裝的字型不會自動出現，
    所以每次啟動都明確加進去（檔案不存在就略過；已經在快取裡也不會重複）。
    """
    import os

    known = {f.fname for f in font_manager.fontManager.ttflist}
    roots = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    ]
    for root in roots:
        for style in PLEX_FILES:
            path = root / f"IBMPlexSansTC-{style}.ttf"
            if path.is_file() and str(path) not in known:
                try:
                    font_manager.fontManager.addfont(str(path))
                except (OSError, RuntimeError):
                    continue  # 壞掉的字型檔：略過，用清單裡的下一個


_register_plex_fonts()
# 字型清單要設成全域：matplotlib 是在「繪製」時才依清單尋找字型，
# 只放在建立圖形時的 rc_context 裡，繪製時已經失效，中文會變成方框。
matplotlib.rcParams["font.family"] = "sans-serif"
matplotlib.rcParams["font.sans-serif"] = [
    *CJK_FONTS,
    *[f for f in matplotlib.rcParams["font.sans-serif"] if f not in CJK_FONTS],
]
MAX_ALL_STATES_QUBITS = 6  # 位元數不多時，橫軸列出全部 2ⁿ 種狀態
MAX_AMPLITUDE_BARS = 64
MAX_ANGLE_LABELS = 16  # 長條不超過這麼多根，才在長條上方標出相位角度
ANGLE_LABEL_MIN_AMPLITUDE = 1e-9

# 圖表的座標與數值：等寬字型（SF Mono 沒裝就用後面的）
MONO_FONTS = ["SF Mono", "JetBrains Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono"]
SERIF_FONTS = ["DejaVu Serif", "STIXGeneral", "Times New Roman", "Noto Serif CJK TC", *CJK_FONTS]
EXPORT_FONT_MAP = {"sans": "sans-serif", "serif": "serif", "mono": "monospace"}


def export_font_families(key: str) -> list[str]:
    """匯出字型選項 → matplotlib 的字型清單。

    只寫 "serif" 或 "monospace" 時，matplotlib 會挑出一個字型用到底，不會逐字往後找，中文就變成方框。
    列出具體名稱才會逐字換用後面的中文字型。沒安裝的先拿掉，不然每次繪製都會記錄找不到字型。
    無襯線的第一個字型本來就有中文，維持原本的寫法。
    """
    generic = EXPORT_FONT_MAP.get(key, "sans-serif")
    if generic == "sans-serif":
        return [generic]
    installed = {font.name for font in font_manager.fontManager.ttflist}
    names = SERIF_FONTS if generic == "serif" else [*MONO_FONTS, *CJK_FONTS]
    # 通用名稱放最後：SVG 在沒有這些字型的電腦上開啟時還有得用
    return [*(name for name in names if name in installed), generic]


def _mixes_cjk_and_math(text: str) -> bool:
    """中文和 $…$ 數學式寫在同一個字串。"""
    return "$" in text and any("\u2e80" <= ch <= "\uffef" for ch in text)


def mpl_rc(tokens: Mapping[str, Any]) -> dict[str, Any]:
    """由設計權杖產生 matplotlib 的 rcParams。匯出預設組若有指定字型、字級與線寬，一併套用。"""
    family = export_font_families(str(tokens.get("export.font_family", "sans")))
    rc: dict[str, Any] = {
        "figure.facecolor": tokens["color.card"],
        "axes.facecolor": tokens["color.card"],
        "axes.edgecolor": tokens["color.border-strong"],
        "axes.labelcolor": tokens["color.text"],
        "axes.titlecolor": tokens["color.text"],
        "text.color": tokens["color.text"],
        "xtick.color": tokens["color.text-muted"],
        "ytick.color": tokens["color.text-muted"],
        "grid.color": tokens["color.border"],
        "font.family": family,
        "font.sans-serif": CJK_FONTS,
        "font.serif": SERIF_FONTS,
        "font.monospace": [*MONO_FONTS, *CJK_FONTS],
        "axes.unicode_minus": False,
    }
    if "export.font_size" in tokens:
        fs = float(tokens["export.font_size"])
        rc.update(
            {
                "font.size": fs,
                "axes.titlesize": fs * 1.1,
                "axes.labelsize": fs,
                "xtick.labelsize": max(5.5, fs * 0.9),
                "ytick.labelsize": max(5.5, fs * 0.9),
                "legend.fontsize": max(5.5, fs * 0.9),
            }
        )
    if "export.line_width" in tokens:
        lw = float(tokens["export.line_width"])
        rc.update(
            {
                "lines.linewidth": lw,
                "axes.linewidth": max(0.4, lw * 0.7),
                "patch.linewidth": max(0.3, lw * 0.6),
                "grid.linewidth": max(0.3, lw * 0.5),
            }
        )
    return rc


def apply_export_style(
    fig: Figure,
    *,
    font_family: str = "sans",
    font_size: int = 10,
    line_width: float = 1.3,
) -> None:
    """把匯出預設組的字型、字級與線寬套到已建立的 Figure 上，確保手寫 fontsize／linewidth 也一致。"""
    from matplotlib.patches import Patch

    family = export_font_families(font_family)
    font_scale = float(font_size) / 10.0
    fig._qcs_font_scale = font_scale  # 繪製時才決定字級的版面（狀態向量）要照這個比例
    line_scale = float(line_width) / 1.3

    for text in fig.findobj(Text):
        # 含數學式的字串由 mathtext 排版，只用清單的第一個字型，所以混有中文時改用第一個就有中文的無襯線
        text.set_fontfamily("sans-serif" if _mixes_cjk_and_math(text.get_text()) else family)
        cur = text.get_fontsize()
        if isinstance(cur, (int, float)) and cur > 0:
            text.set_fontsize(max(5.0, min(28.0, cur * font_scale)))

    for line in fig.findobj(Line2D):
        lw = line.get_linewidth()
        if isinstance(lw, (int, float)) and lw > 0:
            line.set_linewidth(max(0.3, min(6.0, lw * line_scale)))

    for coll in fig.findobj(Line3DCollection):
        lws = coll.get_linewidths()
        if len(lws):
            coll.set_linewidths([max(0.25, min(6.0, float(w) * line_scale)) for w in lws])

    for patch in fig.findobj(Patch):
        lw = patch.get_linewidth()
        if isinstance(lw, (int, float)) and lw > 0:
            patch.set_linewidth(max(0.25, min(6.0, lw * line_scale)))

    for ax in fig.axes:
        for spine in ax.spines.values():
            lw = spine.get_linewidth()
            if isinstance(lw, (int, float)) and lw > 0:
                spine.set_linewidth(max(0.35, min(4.0, lw * line_scale)))


def _all_states(num_qubits: int) -> list[str]:
    return [format(i, f"0{num_qubits}b") for i in range(2**num_qubits)]


def _slot(slots: Sequence[int] | None, k: int) -> int:
    """系列 k 的調色盤位置：固定依「系列身分」（理想／含雜訊／緩解後），
    關掉其中一組時，剩下的顏色不會跟著換，才和上方核取方塊的顏色一致。"""
    return (slots[k] if slots else k) % 4


def _fmt_prob(v: float) -> str:
    """機率文字：不為 0 但小於 0.001 的值寫成 <0.001，不要讓它看起來像 0。"""
    return "<0.001" if 0 < abs(v) < 0.0005 else f"{v:.3f}"


VALUE_LABEL_SIZES = (8.5, 7.5)  # 長條上的數值：先用 8.5 點，擠不下時縮成 7.5 點，再擠就不畫
VALUE_LABEL_GAP = 1.5  # 相鄰兩個數值之間至少留這麼多點的空隙


def _boxes_collide(boxes: Sequence[Any], gap: float) -> bool:
    """任兩個文字框（左右多留 gap 像素）有沒有疊在一起。高度不同、上下錯開的不算。"""
    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            side_by_side = b.x0 < a.x1 + gap and a.x0 < b.x1 + gap
            if side_by_side and b.y0 < a.y1 and a.y0 < b.y1:
                return True
    return False


class _FitValueLabels(Artist):
    """長條上的數值擠在一起時（例如三組長條並排、窄視窗）讓它們不互相蓋住。

    圖會跟著視窗改變大小，數字擠不擠要到真正繪製時才知道：這個看不見的元件比長條和文字都早畫
    （zorder 0），在同一次繪製裡先量好每個數字的實際寬度，擠的話縮小一號，還是擠就整組不畫
    （逐步檢視的指標表、結果面板的表格都看得到數字）。放大視窗後重新判斷，數字會回來。"""

    def __init__(
        self,
        labels: Sequence[Any],
        sizes: Sequence[float] = VALUE_LABEL_SIZES,
        bars: Sequence[Any] = (),  # 文字也不能蓋住這些長條（矮長條的文字會伸到旁邊的高長條上）
    ) -> None:
        super().__init__()
        self._bars = list(bars)
        self.zorder = 0
        self.set_in_layout(False)  # 本身沒有大小，不能讓排版把它算進去
        self._labels = list(labels)
        self._sizes = sizes

    def draw(self, renderer) -> None:
        self.fit(renderer)

    def leave_layout(self) -> None:
        """排版時不算這些數字：第一次畫還看得見、之後收起來，四周的留白就會前後不一樣。"""
        for label in self._labels:
            label.set_in_layout(False)

    def fit(self, renderer) -> bool:
        """放得下就留著（必要時縮小一號），放不下就整組不畫。回傳有沒有畫。"""
        gap = renderer.points_to_pixels(VALUE_LABEL_GAP)
        for size in self._sizes:
            for label in self._labels:
                label.set_visible(True)
                label.set_fontsize(size)
            boxes = [label.get_window_extent(renderer) for label in self._labels]
            if not _boxes_collide(boxes, gap) and not self._over_bars(boxes, renderer):
                return True
        for label in self._labels:
            label.set_visible(False)
        return False

    def _over_bars(self, boxes: Sequence[Any], renderer) -> bool:
        bars = [bar.get_window_extent(renderer) for bar in self._bars]
        return any(
            box.x0 < bar.x1 and bar.x0 < box.x1 and box.y0 < bar.y1 and bar.y0 < box.y1
            for box in boxes
            for bar in bars
        )


PANEL_TEXT = 8.5  # 面板裡的圖：標題那一排的字級（點）
PANEL_PAD = 0.7  # 圖的四周留幾個字高；外面的圓角框自己也有留白
HEADING_GAP = 7.0  # 標題那一排的基線離資料多高（點）
STATE_LABEL_SIZES = (8.5, 7.5)  # 橫軸的基底態：放不下時先縮小一號，再放不下就隔幾個標一個
DOT_SIZE = 90.0  # 點狀圖的點（面積，平方點）
# 直方圖上緣的標題與圖例。距離都用點，和字級同一個單位，不隨圖的大小縮放
HEADER_GAP = 6.0  # 同一列的兩段文字之間至少留這麼寬
HEADER_ROW_GAP = 4.0  # 標題、圖例、繪圖區上下之間的空隙
HEADER_MARGIN = 5.0  # 排得很滿時，文字離圖的邊緣至少這麼遠
TITLE_PAD = 10.0  # 標題與圖例同一列時，標題離繪圖區這麼遠


def _joined(title: str | Sequence[str]) -> str:
    return title if isinstance(title, str) else " · ".join(t for t in title if t)


def _wrapped_legend(ax, legend: Callable[..., Legend], room: float, **place) -> Legend:
    """圖例排成最少的列數，寬度不超過 room（像素）。matplotlib 的圖例建好之後不能改欄數，要重做。

    它不參與邊界的計算：圖例比繪圖區寬時，長條才不會被擠窄。上緣要留多高由呼叫的人決定。"""
    for columns in range(len(ax.get_legend().get_texts()), 0, -1):
        wrapped = legend(ncols=columns, **place)
        wrapped.set_in_layout(False)
        if wrapped.get_window_extent().width <= room:
            return wrapped
    # 分成一欄還是放不下：有名稱比圖還寬。不縮短的話，連色塊都在圖外
    names = wrapped.get_texts()
    widest = max(name.get_window_extent().width for name in names)
    room -= wrapped.get_window_extent().width - widest  # 扣掉色塊與留白
    for name in names:
        _elide_middle(name, room)
    return wrapped


def _elide_middle(text: Text, width: float) -> None:
    """太寬就省略中間。名稱常常只差在開頭或結尾，兩頭都要留著。"""
    full = text.get_text()
    keep = min(len(full), round(len(full) * width / text.get_window_extent().width) + 2)
    while text.get_window_extent().width > width and keep > 2:
        keep -= 1
        head = (keep + 1) // 2
        text.set_text(f"{full[:head]}…{full[len(full) - keep + head :]}")


class _PanelLayout(TightLayoutEngine):
    """結果面板裡的圖：標題、圖例、欄標題併成一排，其餘高度都留給資料。

    先照固定的字級排版，再看排好的寬高放得下什麼。每次都從同一個起點排，
    同樣大小的圖永遠排成同一個樣子，不會重畫一次就差幾個像素。"""

    def __init__(self, ax, title: str | Sequence[str], color: str) -> None:
        super().__init__(pad=PANEL_PAD)
        self._parts = [title] if isinstance(title, str) else [t for t in title if t]
        self._title = ax.set_title(
            _joined(title), loc="left", pad=HEADING_GAP, fontsize=PANEL_TEXT, color=color
        )

    def execute(self, fig: Figure) -> None:
        ax = fig.axes[0]
        self._title.set_text(_joined(self._parts))
        self._reset(ax)
        super().execute(fig)
        renderer = fig._get_renderer()
        self._fit(ax, renderer)
        self._fit_title(ax, renderer)

    def title_contains(self, x: float, y: float) -> bool:
        return bool(self._title.get_text()) and self._title.get_window_extent().contains(x, y)

    def _reset(self, ax) -> None:
        """排版之前的樣子。"""

    def _fit(self, ax, renderer) -> None:
        """依排好的寬高調整內容；不能再改變四周要留多少。"""

    def _fit_title(self, ax, renderer) -> None:
        """放不下就從最前面的一段開始收：基底在圖上方的按鈕也看得到，後面的數字只有這裡有。"""
        beside = [a for a in (ax.get_legend(), *ax.artists) if a is not None]
        right = min((a.get_window_extent(renderer).x0 for a in beside), default=ax.bbox.x1)
        room = right - ax.bbox.x0 - renderer.points_to_pixels(PANEL_TEXT)
        for k in range(len(self._parts) + 1):
            self._title.set_text(_joined(self._parts[k:]))
            if self._title.get_window_extent(renderer).width <= room:
                return


def _fit_state_ticks(ax, states: Sequence[str], *, compact: bool) -> None:
    """只調整刻度，保留首尾結果及每根長條。尺寸用點數，匯出時不受 DPI 影響。"""
    width, height = ax.get_figure().get_size_inches() * 72
    bits, count = len(states[0]), len(states)
    endpoints = min(2, count)
    available = max(1, width - (50 if compact else 76))
    # 面板一律水平。獨立圖片夠高時才直排，避免長字串擠壓繪圖區。
    vertical = not compact and count > 8 and height >= 105 + 5.5 * bits
    limit = min(8, count) if count > 64 else count
    if vertical:
        size = 8.5 if available >= 12 * limit else 7.5
    else:
        size = 8.5 if available >= 11 * bits + 12 else 7
    # 最多有 64 個古典位元。連首尾兩個結果都放不下時，換行保留完整字串。
    columns = bits if vertical else max(8, int((available / endpoints - 6) / (0.65 * size)))
    spacing = size + 3 if vertical else 0.65 * size * min(bits, columns) + 9
    stride = max(1, math.ceil(limit * spacing / available))
    ticks = np.linspace(0, count - 1, max(endpoints, 1 + (limit - 1) // stride), dtype=int)
    labels = []
    for i in ticks:
        word = states[i]
        labels.append("\n".join(word[j : j + columns] for j in range(0, len(word), columns)))
    ax.set_xticks(ticks, labels, rotation=90 if vertical else 0, fontsize=size)


class _BarLayout(_PanelLayout):
    """長條圖：橫軸的基底態一律水平；長條上的數字不頂到標題；圖例比圖還寬時分成幾列。"""

    def __init__(
        self, ax, title, color, states, top: float, values: _FitValueLabels | None,
        legend: Callable[..., Legend],
    ) -> None:  # fmt: skip
        super().__init__(ax, title, color)
        self._states, self._top, self._values, self._legend = states, top, values, legend
        self._long_labels = len(states[0]) > MAX_ALL_STATES_QUBITS
        if values is not None:
            values.leave_layout()

    def _reset(self, ax) -> None:
        if self._long_labels:
            _fit_state_ticks(ax, self._states, compact=True)
        else:
            # 短標籤先只標第一個，排好後再依長條寬度決定間隔
            ax.set_xticks([0], self._states[:1], fontsize=STATE_LABEL_SIZES[0])
        ax.set_ylim(0, self._top * 1.04)
        if ax.get_legend() is not None:
            fig = ax.get_figure()
            margin = (PANEL_PAD * matplotlib.rcParams["font.size"] + HEADER_MARGIN) * fig.dpi / 72
            _wrapped_legend(ax, self._legend, fig.bbox.width - 2 * margin)

    def _fit(self, ax, renderer) -> None:
        self._leave_room_for_legend(ax, renderer)
        if not self._long_labels:
            self._label_states(ax, renderer)
        if self._values is None:
            return
        height, room = ax.bbox.height, renderer.points_to_pixels(3 + 1.3 * VALUE_LABEL_SIZES[0])
        ax.set_ylim(0, self._top * height / max(height - room, 1))
        if not self._values.fit(renderer):
            ax.set_ylim(0, self._top * 1.04)

    def _leave_room_for_legend(self, ax, renderer) -> None:
        """標題那一排的高度排版時已經留了，圖例多出來的幾列再往下讓。"""
        fig, legend = ax.get_figure(), ax.get_legend()
        if legend is None:
            return
        edge = PANEL_PAD * renderer.points_to_pixels(matplotlib.rcParams["font.size"])
        over = legend.get_window_extent(renderer).y1 - (fig.bbox.y1 - edge)
        if over > 0:
            fig.subplots_adjust(top=(ax.bbox.y1 - over) / fig.bbox.height)

    def _label_states(self, ax, renderer) -> None:
        states, slot = self._states, ax.bbox.width / len(self._states)
        largest = STATE_LABEL_SIZES[0]
        width = ax.get_xticklabels()[0].get_window_extent(renderer).width
        needed = width * (1 + 0.5 / len(states[0]))  # 標籤之間至少空半個字
        step, size = 1, None
        while size is None:
            size = next((s for s in STATE_LABEL_SIZES if needed * s / largest <= slot * step), None)
            if size is None and step >= len(states):
                size = STATE_LABEL_SIZES[-1]
            elif size is None:
                step *= 2
        reach = ax.get_figure().bbox.x1 - ax.bbox.x0 - width * size / largest / 2
        at = [i for i in range(0, len(states), step) if (i + 0.5) * slot <= reach]
        ax.set_xticks(at, [states[i] for i in at], fontsize=size)


class _DotLayout(_PanelLayout):
    """點狀圖：一列很矮時點跟著縮小，不疊到上下兩列。"""

    def _fit(self, ax, renderer) -> None:
        low, high = ax.get_ylim()
        row = ax.bbox.height / abs(high - low) / renderer.points_to_pixels(1)
        for points in ax.collections:
            points.set_sizes([min(DOT_SIZE, (0.85 * row) ** 2)])


def histogram_bar_at(
    fig: Figure, ax: Any, x: float | None, y: float | None
) -> tuple[str, dict[str, float]] | None:
    """滑鼠指著的長條：（基底態, {系列名稱: 數值}），不在長條上就是 None。"""
    info = getattr(fig, "_qcs_bars", None)
    if info is None or ax is not fig.axes[0] or x is None or y is None:
        return None
    states, data = info
    k, scale = round(x), ax.get_ylim()[1]
    if not 0 <= k < len(states):
        return None
    values = {name: column[k] for name, column in data.items()}
    # 很矮的長條也要指得到：高度不到兩成的都當作兩成
    if not -0.03 * scale <= y <= max(*values.values(), 0.2 * scale):
        return None
    return states[k], values


def histogram_title_at(fig: Figure, x: float, y: float) -> bool:
    """滑鼠（圖上的像素，原點在左下角）是不是指著面板裡那張圖的標題。"""
    layout = fig.get_layout_engine()
    return isinstance(layout, _PanelLayout) and layout.title_contains(x, y)


def _above_axes(ax: Any, x: float, y: float) -> Any:
    """上緣文字的定位：從繪圖區的上緣往右 x 點、往上 y 點。"""
    return ax.transAxes + ScaledTranslation(x / 72, y / 72, ax.figure.dpi_scale_trans)


class HeaderLayout(TightLayoutEngine):
    """長條圖、掃描圖的標題與圖例：同一列放得下就標題靠左、圖例靠右；放不下時圖例移到標題下方，
    比圖還寬的圖例再分成幾列。

    圖會跟著面板改變大小，放不放得下要到繪製時才知道，所以每次排版都重新判斷，放大後會回到同一列。
    圖例不參與邊界的計算（set_in_layout(False)）：圖例比繪圖區寬時，長條才不會被擠窄。"""

    def __init__(
        self,
        title: Text,
        legend: Callable[..., Legend],
        *,
        gap: float = TITLE_PAD,
        **padding: float,
    ) -> None:
        """gap：同一列時，標題離繪圖區幾點。padding：圖的四周留多少（見 TightLayoutEngine）。"""
        super().__init__(**padding)
        self._title = title
        self._gap = gap
        self._legend = legend  # 依排法重做圖例

    def execute(self, fig: Figure) -> None:
        ax = fig.axes[0]
        px = fig.dpi / 72  # 一點是幾個像素
        self._title.set_transform(_above_axes(ax, 0, self._gap))
        legend = self._legend()
        legend.set_in_layout(False)
        super().execute(fig)
        title = self._title.get_window_extent()
        # 上緣的高度是標題留的：沒有標題時，圖例自己排一列
        if self._title.get_text() and title.x1 + HEADER_GAP * px <= legend.get_window_extent().x0:
            return
        room = fig.bbox.width / px - 2 * HEADER_MARGIN
        legend = _wrapped_legend(
            ax, self._legend, room * px, loc="lower left", borderpad=0, borderaxespad=0
        )
        width, height = legend.get_window_extent().size / px
        # 標題與圖例都從繪圖區的左緣開始；右邊會超出時一起往左移，最多移到圖的左緣
        left = ax.bbox.x0 / px - HEADER_MARGIN
        shift = -min(max(0, left + max(width, title.width / px) - room), left)
        legend.set_bbox_to_anchor((0, 1), _above_axes(ax, shift, HEADER_ROW_GAP))
        base = height + 2 * HEADER_ROW_GAP  # 標題的字底離繪圖區這麼高
        descent = self._gap - (title.y0 - ax.bbox.y1) / px
        self._title.set_transform(_above_axes(ax, shift, base + descent))
        # 上緣只留 HEADER_MARGIN：多出來的這一列大多由原本的留白吸收，長條幾乎不會變矮
        fig.subplots_adjust(top=1 - ((base + HEADER_MARGIN) * px + title.height) / fig.bbox.height)


class _ExportBarLayout(TightLayoutEngine):
    """先替長刻度預留空間，再依照標題和圖例的實際寬度排版。"""

    def __init__(self, states: Sequence[str], header: HeaderLayout | None) -> None:
        super().__init__()
        self._states, self._header = states, header

    def execute(self, fig: Figure) -> None:
        _fit_state_ticks(fig.axes[0], self._states, compact=False)
        if self._header is None:
            super().execute(fig)
        else:
            self._header.execute(fig)


def histogram_figure(
    series: Mapping[str, Mapping[str, int]],
    num_qubits: int,
    tokens: Mapping[str, Any],
    *,
    title: str | Sequence[str] = "",
    mode: str = "counts",
    size: tuple[float, float] = (6.0, 3.6),
    ylabel_counts: str | None = None,  # None＝依目前的語言
    ylabel_prob: str | None = None,
    xlabel: str | None = None,
    value_labels: bool = True,
    slots: Sequence[int] | None = None,  # 每個系列用調色盤的第幾格（沒給＝依順序）
    compact: bool = False,
) -> Figure:
    """直方圖。series：{圖例名稱: 計數}，例如 {"理想": …, "雜訊": …}，並排顯示，長條上標數值
    （繪製時數字擠在一起會自動縮小或不畫；完全不要數值可以用 value_labels=False）。

    compact：放在面板裡用。標題和圖例併成一排、不寫軸名稱，高度留給長條；橫軸的標籤一律水平，
    放不下就隔幾個標一個，其餘的用 histogram_bar_at 查。匯出或單獨看的圖不要用。
    title 給好幾段時用「·」串起來，compact 的圖太窄就從前面的開始省略。

    計數的鍵是 Qiskit 慣例（最右邊是 q0）；橫軸依介面順序（最左邊是 q0）標示與排列。"""
    series = {name: bitorder.display_counts(c) for name, c in series.items()}
    ylabel_counts = ylabel_counts or lmsg("core.viz.figures.04")
    ylabel_prob = ylabel_prob or lmsg("core.viz.figures.05")
    xlabel = xlabel or lmsg("core.viz.figures.06")
    palette = [
        tokens["chart.ideal"],
        tokens["chart.noisy"],
        tokens["chart.mitigated"],
        tokens["chart.reference"],
    ]
    if num_qubits <= MAX_ALL_STATES_QUBITS:
        states = _all_states(num_qubits)
    else:
        states = sorted({s for c in series.values() for s in c})
    n_series = max(len(series), 1)
    muted = tokens["color.text-muted"]
    group = 0.72  # 一組（各系列並排）占的寬度：組與組之間留出呼吸空間
    width = group / n_series
    gap = 0.045 if n_series > 1 else 0.0  # 同組長條之間的細縫
    x = np.arange(len(states))
    dense = len(states) > 64
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        ax = fig.subplots()
        top = 0.0
        value_texts = []
        data: dict[str, list[float]] = {}
        for k, (label, counts) in enumerate(series.items()):
            total = sum(counts.values()) or 1
            values = [counts.get(s, 0) / (total if mode == "prob" else 1) for s in states]
            data[label] = values
            top = max(top, max(values, default=0.0))
            centers = x + (k - (n_series - 1) / 2) * width
            if dense:
                # 同一系列一次送給繪圖後端，仍保留每個結果的實際位置與高度。
                vertices = np.empty((len(states), 4, 2))
                vertices[:, :, 0] = centers[:, None] + width * np.array([-0.5, -0.5, 0.5, 0.5])
                vertices[:, (0, 3), 1] = 0
                vertices[:, (1, 2), 1] = np.asarray(values)[:, None]
                ax.add_collection(
                    PolyCollection(
                        vertices,
                        facecolors=palette[_slot(slots, k)],
                        edgecolors="none",
                        label=label,
                    )
                )
                continue
            # 半透明填色＋同色實線邊：比一整塊飽和色更輕盈，疊在深色或白色底都不刺眼
            bars = ax.bar(
                centers,
                values,
                width - gap,
                label=label,
                color=matplotlib.colors.to_rgba(palette[_slot(slots, k)], 0.78),
                edgecolor=palette[_slot(slots, k)],
                linewidth=1.2,
                joinstyle="round",
            )
            for bar, v in zip(bars, values, strict=True):
                if v > 0 and value_labels:
                    text = _fmt_prob(v) if mode == "prob" else f"{round(v)}"
                    value_texts.append(
                        ax.annotate(
                            text,
                            (bar.get_x() + bar.get_width() / 2, v),
                            xytext=(0, 3),  # 離長條頂端留 3 點的空隙，數字不貼著邊
                            textcoords="offset points",
                            ha="center",
                            va="bottom",
                            fontsize=VALUE_LABEL_SIZES[0],
                            family="monospace",  # 數值：等寬字型
                            color=tokens["color.text"],
                            annotation_clip=False,  # 長條頂端一定在圖內，不必每次量字都查一遍
                        )
                    )
        fig._qcs_bars = (states, data)  # type: ignore[attr-defined]  # 給 histogram_bar_at
        fitted = _FitValueLabels(value_texts) if value_texts else None
        if fitted is not None and not compact:
            ax.add_artist(fitted)
        ax.tick_params(
            labelfontfamily="monospace", labelsize=8.5, length=0, pad=6
        )  # 座標刻度：等寬字型
        if dense or compact:
            ax.set_xlim(-0.5, max(len(states), 1) - 0.5)
        if dense and not compact:
            ticks = np.linspace(0, len(states) - 1, 8, dtype=int)
            ax.set_xticks(ticks, [states[i] for i in ticks], rotation=60)
        elif not compact:
            ax.set_xticks(x, states, rotation=0 if len(states) <= 8 else 60)
        if not compact:
            ax.set_ylabel(ylabel_prob if mode == "prob" else ylabel_counts, color=muted, fontsize=9)
            ax.set_xlabel(xlabel, color=muted, fontsize=9, labelpad=6)
            ax.set_ylim(0, top * 1.15 if top > 0 else 1)
        # 格線：很淡的虛線，只當高度的參考；y 軸的線拿掉，數字自己就夠了
        ax.grid(axis="y", alpha=0.45, linestyle=(0, (2, 4)), linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(tokens["color.border"])
        if title and not compact:
            # 標題靠左、圖例放在圖外的右上角同一列：圖很矮時，圖例在圖裡面會蓋住長條與數字、
            # 還會和置中的標題擠在一起（實測）。同一列放不下時由 HeaderLayout 改排
            heading = ax.set_title(
                _joined(title), loc="left" if n_series > 1 else "center", pad=TITLE_PAD,
                fontsize=11, fontweight="semibold",
            )  # fmt: skip

        def legend(**place) -> Legend:
            style = {
                "frameon": False,
                "loc": "lower right",
                "bbox_to_anchor": (1.0, 1.0),
                "ncols": n_series,
                "borderaxespad": 0.6 if compact else 0.2,
                "borderpad": 0.0 if compact else 0.4,
                "fontsize": PANEL_TEXT if compact else 9,
                "handlelength": 0.9,  # 色塊縮成小方塊（原本是一條粗扁的橫棒）
                "handleheight": 0.9,
                "handletextpad": 0.5,
                "columnspacing": 1.4,
                "labelcolor": tokens["color.text"],  # 繪製時會重做圖例，那時 rc_context 已經失效
            }
            return ax.legend(**(style | place))

        if n_series > 1:
            legend()
        # 視窗改變大小時，每次繪製都會重新排版
        if compact and states:
            fig.set_layout_engine(_BarLayout(ax, title, muted, states, top or 1.0, fitted, legend))
        else:
            header = (
                HeaderLayout(heading, legend) if title and n_series > 1 and not compact else None
            )
            if states and (len(states) > 8 or num_qubits > MAX_ALL_STATES_QUBITS):
                fig.set_layout_engine(_ExportBarLayout(states, header))
            else:
                fig.set_layout_engine(header or "tight")
    return fig


MAX_DOT_STATES = 8  # 保留給直接呼叫點狀圖的程式。應用程式一律使用長條圖。


def histogram_dots_figure(
    series: Mapping[str, Mapping[str, float]],
    num_qubits: int,
    tokens: Mapping[str, Any],
    *,
    title: str | Sequence[str] = "",
    mode: str = "counts",
    size: tuple[float, float] = (6.0, 3.6),
    slots: Sequence[int] | None = None,
) -> Figure:
    """橫向點狀比較圖：每個測量結果一列，各系列（理想／含雜訊／緩解後）是同一列上的點，
    用短線連起來；右側直接寫出數值，兩組時另寫「雜訊使它變了多少」。

    比雙柱圖更適合回答「雜訊讓哪個結果偏移了多少」：兩組高柱不再像兩堵牆，
    機率很小的結果（01、10）也不會貼在底線上看不見，而且 X 軸從 0 開始，不會誤導。
    只用在結果面板裡：標題、圖例、欄標題併成一排，欄標題左邊的記號就是圖例，軸名稱不寫，
    高度都留給每一列。title 給好幾段時用「·」串起來，太窄就從前面的開始省略。

    計數的鍵是 Qiskit 慣例（最右邊是 q0）；每一列的標籤依介面順序（最左邊是 q0）。"""
    series = {name: bitorder.display_counts(c) for name, c in series.items()}
    palette = [
        tokens["chart.ideal"],
        tokens["chart.noisy"],
        tokens["chart.mitigated"],
        tokens["chart.reference"],
    ]
    states = (
        _all_states(num_qubits)
        if num_qubits <= MAX_ALL_STATES_QUBITS
        else sorted({s for c in series.values() for s in c})
    )
    muted = tokens["color.text-muted"]
    rows = np.arange(len(states))
    data = []
    for counts in series.values():
        total = sum(counts.values()) or 1
        data.append([counts.get(s, 0) / (total if mode == "prob" else 1) for s in states])
    top = max((max(v, default=0.0) for v in data), default=0.0) or 1.0
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        ax = fig.subplots()
        for row in rows:  # 每一列的底軌：很淡的橫線，讓視線順著列走
            ax.plot([0, top * 1.0], [row, row], color=tokens["color.border"], lw=0.6, alpha=0.2,
                    zorder=0, solid_capstyle="round")  # fmt: skip
        for row in rows:  # 同一列上的點之間的連線
            ys = [v[row] for v in data]
            if len(ys) > 1 and max(ys) > min(ys):
                ax.plot([min(ys), max(ys)], [row, row], color=muted, lw=3.6, alpha=0.7,
                        zorder=1, solid_capstyle="round")  # fmt: skip
        fmt = _fmt_prob if mode == "prob" else (lambda v: f"{round(v):,}")
        # 右側的欄：理想／含雜訊（各系列一欄）、變化（兩組時）。數字靠右對齊
        columns = [
            (label, palette[_slot(slots, k)], "osD^"[_slot(slots, k)], [fmt(v) for v in values])
            for k, (label, values) in enumerate(zip(series, data, strict=True))
        ]
        for (label, color, marker, _cells), values in zip(columns, data, strict=True):
            # 點形也依系列身分固定（圓／方／菱）：顏色接近或色盲時仍分得出
            ax.scatter(
                values, rows, s=DOT_SIZE, color=color, edgecolors=tokens["color.card"],
                linewidths=1.6, zorder=3, label=label, marker=marker,
            )  # fmt: skip
        if len(data) == 2:
            changes = [b - a for a, b in zip(*data, strict=True)]
            signs = ["+" if d > 0 else "−" if d < 0 else "±" for d in changes]
            cells = [f"{sign}{fmt(abs(d))}" for sign, d in zip(signs, changes, strict=True)]
            columns.append((lmsg("core.viz.figures.08"), muted, "", cells))
        right = 2.0
        for label, color, marker, cells in columns:
            name = 10.0 + _text_width_pt(label, PANEL_TEXT, 600) + (9.0 if marker else 0.0)
            right += max(name, 8.0 + 6.2 * max(5, *map(len, cells)))
            # 系列的名稱用一般文字色：系列色的字在底色上對比不到 3.5，有記號就認得出來
            ink = tokens["color.text"]
            _column(ax, right, label, ink if marker else color, (marker, color), cells, ink)
        ax.set_yticks(rows, states)
        ax.set_ylim(len(states) - 0.5, -0.5)
        ax.set_xlim(-top * 0.035, top * 1.04)  # 左邊留出半個圓點，0 的點才不會被切掉
        ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(4))  # 格線只留 3～4 條
        ax.tick_params(labelfontfamily="monospace", labelsize=8.5, length=0, pad=6)
        ax.tick_params(axis="y", labelcolor=tokens["color.text"])
        ax.grid(axis="x", alpha=0.16, linestyle=(0, (2, 4)), linewidth=0.7)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left", "bottom"):
            ax.spines[side].set_visible(False)
        fig.set_layout_engine(_DotLayout(ax, title, muted))
    return fig


def _column(
    ax, right: float, label: str, label_color: str, key: tuple[str, str], cells: Sequence[str],
    ink: str,
) -> None:  # fmt: skip
    """點狀圖右側的一欄數字，右緣在繪圖區右邊 right 點。
    欄標題左邊畫上同樣的點（key：點形與顏色；點形是空字串就不畫），就是圖例。"""
    marker, color = key
    place = {
        "xycoords": ax.get_yaxis_transform(),
        "textcoords": "offset points",
        "ha": "right",
        "fontsize": PANEL_TEXT,
        "annotation_clip": False,
    }
    name = ax.annotate(
        label, (1.0, -0.5), xytext=(right, HEADING_GAP), va="baseline", color=label_color,
        fontweight="semibold", **place,
    )  # fmt: skip
    for row, cell in enumerate(cells):
        ax.annotate(
            cell,
            (1.0, row),
            xytext=(right, 0),
            va="center_baseline",
            family="monospace",
            color=ink,
            **place,
        )
    if not marker:
        return
    box = DrawingArea(6, 6)
    box.add_artist(
        Line2D([3], [3], marker=marker, markersize=5.6, color=color, markeredgewidth=0, ls="none")
    )
    ax.add_artist(
        AnnotationBbox(
            box, (0, 0.5), xycoords=name, xybox=(-3, 0), boxcoords="offset points",
            box_alignment=(1, 0.5), frameon=False, pad=0,
        )
    )  # fmt: skip


def phase_base(tokens: Mapping[str, Any]) -> str:
    """相位 0 的顏色：權杖 color.phase0（設定「相位配色」選「固定色環」時有值，所有主題一樣），
    沒有就沿用主題的強調色。所有畫相位的地方（長條、色環、布洛赫球箭頭、Q-sphere…）都從這裡取，
    才不會有的圖固定、有的圖跟著主題。"""
    return tokens.get("color.phase0") or tokens["color.accent"]


def phase_color(phase: float, accent: str) -> tuple[float, float, float]:
    """相位（弧度）對應的顏色：相位 0（最常見的正實數振幅）就是主題的強調色，
    其他相位沿著色相環轉。這樣狀態向量不會突然冒出一個和整個介面無關的紅色，
    圖與相位色環（PhaseWheel）也用同一個函式，顏色一定一致。"""
    h, light, sat = colorsys.rgb_to_hls(*matplotlib.colors.to_rgb(accent))
    if sat < 0.25:  # 灰（白）色的強調色（高對比主題）：轉色相看不出差別，要換成有顏色、亮度適中的
        sat = 0.65
        light = min(max(light, 0.45), 0.7)
    return colorsys.hls_to_rgb((h + phase / (2 * np.pi)) % 1.0, light, sat)


def _draw_phase_legend(ax, tokens: Mapping[str, Any], title: str) -> None:
    """相位色環圖例（極座標的一圈彩色小扇形）：0 在右邊、逆時針增加，和長條用同一個 phase_color。"""
    steps = 72
    width = 2 * np.pi / steps
    theta = np.arange(steps) * width
    colors = [phase_color(float(t + width / 2), phase_base(tokens)) for t in theta]
    ax.bar(
        theta, 0.4, width=width, bottom=0.6, align="edge", color=colors,
        edgecolor=colors, linewidth=0.4,
    )  # fmt: skip  # 邊線同色：扇形之間不留細縫
    ax.set_ylim(0, 1)
    ax.set_yticks([])
    ax.set_xticks([0, np.pi / 2, np.pi, 3 * np.pi / 2], ["0", "π/2", "π", "3π/2"])
    ax.tick_params(axis="x", labelsize=7, pad=1, labelcolor=tokens["color.text-muted"])
    ax.grid(False)
    ax.spines["polar"].set_visible(False)
    ax.set_facecolor("none")
    ax.text(0, 0, title, ha="center", va="center", fontsize=6.5, color=tokens["color.text-muted"])


def largest_amplitude_indices(magnitudes: np.ndarray, limit: int) -> np.ndarray:
    """依輸入順序取出振幅大小前 limit 筆的索引，門檻同高時優先取前面的項目。"""
    if limit <= 0:
        return np.empty(0, dtype=np.intp)
    if len(magnitudes) <= limit:
        return np.arange(len(magnitudes))
    cutoff = np.partition(magnitudes, -limit)[-limit]
    larger = np.flatnonzero(magnitudes > cutoff)
    tied = np.flatnonzero(magnitudes == cutoff)[: limit - len(larger)]
    return np.sort(np.concatenate((larger, tied)))


class _StatevectorLayout(ConstrainedLayoutEngine):
    """長條很多時只縮減刻度，保留所有長條、滑鼠提示和首尾基底態。"""

    def __init__(self, states: list[str]) -> None:
        super().__init__()
        self.states = states

    def execute(self, fig: Figure):
        ax = fig.axes[0]
        width, height = fig.get_size_inches() * 72  # 點，與輸出解析度無關
        bits = len(self.states[0])
        compact = height < 105 + 4 * bits
        scale = getattr(fig, "_qcs_font_scale", None)  # 匯出的圖才有
        if len(self.states) > 8:
            # 不夠高時改用橫排。預留相位色環、縱軸標題及長條圖兩側的留白。
            spacing = 5 * bits + 8 if compact else 8
            count = len(self.states)
            stride = math.ceil(count * spacing / max(1, width * 0.72 - 40))
            ticks = np.linspace(0, count - 1, max(2, 1 + (count - 1) // stride), dtype=int)
            ax.set_xticks(
                ticks,
                [self.states[i] for i in ticks],
                rotation=0 if compact else 90,
                fontsize=6 if scale is None else max(5.0, 6 * scale),
            )
            labels = ax.get_xticklabels()
            for label in labels:
                label.set_ha("center")
            if compact and len(labels) == 2:
                labels[0].set_ha("left")
                labels[-1].set_ha("right")
        ax.title.set_visible(height >= 110 and width >= 280)
        if scale is None:  # 匯出的圖照預設組的字級，不在這裡蓋掉
            ax.xaxis.label.set_fontsize(7 if compact or width < 340 else 10)
            ax.yaxis.label.set_fontsize(8 if height < 140 else 10)
        return super().execute(fig)


def statevector_figure(
    vector: np.ndarray,
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (5.0, 3.2),
    title: str = "",
    ylabel: str | None = None,  # None＝依目前的語言
    legend_title: str | None = None,
    angle_text: Callable[[float], str] | None = None,
    probabilities: bool = False,
) -> Figure:
    """狀態向量：長條高度＝振幅大小 |aᵢ| 或機率 |aᵢ|²，顏色＝相位（見 phase_color）。

    angle_text：把相位（弧度）轉成文字的函式（呼叫的人依「角度單位」設定做，core 不依賴 app 層）。
    有給的話，長條不多（≤ MAX_ANGLE_LABELS 根）時在每根長條上方寫出角度，顏色就不再是唯一的線索
    （色盲、換主題顏色改變時仍然讀得出相位）；長條太多會擠在一起，就不標（滑鼠移上去有提示）。

    相位色環畫在圖的右上角當圖例（第二個座標軸），匯出成圖片時也跟著帶出去；
    第一個座標軸（axes[0]）永遠是長條圖。

    vector 是 Qiskit 的狀態向量；長條依介面順序（最左邊是 q0）排列，`_qcs_amplitudes` 也是這個順序。
    """
    vector = bitorder.vector(vector)
    ylabel = ylabel or lmsg("core.viz.figures.05" if probabilities else "core.viz.figures.07")
    legend_title = legend_title or lmsg("core.viz.quantum_plots.03")
    n = int(round(np.log2(len(vector))))
    amps = np.abs(vector)
    xlabel = lmsg("core.viz.figures.01")
    indices = largest_amplitude_indices(amps, MAX_AMPLITUDE_BARS)
    if len(vector) > MAX_AMPLITUDE_BARS:
        xlabel += lmsg(
            "core.viz.figures.02", MAX_AMPLITUDE_BARS=MAX_AMPLITUDE_BARS, vector=len(vector)
        )
    states = [format(i, f"0{n}b") for i in indices]
    positions = np.arange(len(indices))
    heights = amps[indices] ** 2 if probabilities else amps[indices]
    colors = [phase_color(float(np.angle(a)), phase_base(tokens)) for a in vector[indices]]
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size)
        grid = fig.add_gridspec(1, 2, width_ratios=[1, 0.17], wspace=0.04)
        ax = fig.add_subplot(grid[0, 0])
        # 色環佔整條右欄、靠上對齊（極座標軸會自己縮成正方形）。以前只給右欄的上半，
        # 面板又寬又矮時色環縮成幾十像素，中間的「相位」兩個字比洞還大，蓋在圓環上
        legend = fig.add_subplot(grid[0, 1], projection="polar")
        legend.set_anchor("N")
        _draw_phase_legend(legend, tokens, legend_title)
        bars = ax.bar(positions, heights, color=colors)
        labelled = angle_text is not None and len(indices) <= MAX_ANGLE_LABELS
        if labelled:
            for pos, height, value in zip(positions, heights, vector[indices], strict=True):
                if abs(value) <= ANGLE_LABEL_MIN_AMPLITUDE:  # 振幅是 0 的態沒有相位：不標
                    continue
                ax.annotate(
                    angle_text(float(np.angle(value))),
                    (pos, float(height)),
                    xytext=(0, 2),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=7 if len(indices) > 8 else 8,
                    color=tokens["color.text-muted"],
                )
            ax.add_artist(
                _FitValueLabels(ax.texts, (7, 6) if len(indices) > 8 else (8, 7, 6), bars)
            )
        # 基底態很多時標籤直立、縮小：斜 60 度的 64 個七位數標籤會佔掉整片圖
        many = len(states) > 8
        ax.set_xticks(
            positions, states, rotation=90 if many else 0, fontsize=6 if len(states) > 16 else None
        )
        # 很多態均分機率時，固定到 1 會讓每一根都比一個像素矮。
        peak = float(heights.max())
        upper = peak * (1.2 if labelled else 1.1)
        ax.set_ylim(0, upper if many and 0 < peak < 0.25 else max(1.0, upper))
        ax.set_ylabel(ylabel)
        ax.set_xlabel(xlabel)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        if title:
            ax.set_title(title)
        fig.set_layout_engine(_StatevectorLayout(states))
        fig._qcs_amplitudes = (indices, np.asarray(vector)[indices], n)  # 滑鼠提示用
    return fig


MAX_BLOCH_SPHERES = 6  # 最多同時畫幾顆球（再多就看不清楚了）
BLOCH_BODY_ALPHA = 0.55  # 球體的不透明度
# 球的細緻程度：越細越圓，但拖曳旋轉時每一格都要整張重畫，太細就會卡。
# 實測（螢幕縮放 175%、兩顆球）：每條圓 97 點，一次重畫約 39 ms；65 點約 30 ms，球面格數則幾乎不影響速度。
BLOCH_LINE_POINTS = 65  # 每條經緯線用幾個點（每 5.6 度一小段，大尺寸下仍看不出折線）
BLOCH_BODY_FACETS = (48, 24)  # 實心球面的（經度, 緯度）格數；再少，半透明球的輪廓會看出稜角
# 球旁邊的文字要清楚：一般文字用 Medium（500）、名稱用 SemiBold（600）。Regular（400）的細線條在深色背景上
# 看起來會「糊掉」；字型沒有這個粗細時 matplotlib 會自動選最接近的。
BLOCH_TEXT_WEIGHT = 500
BLOCH_NAME_WEIGHT = 600
BLOCH_ZOOM = 1.18  # 球在自己那一格裡的大小；再大 |0⟩、|1⟩、x、y 標籤會超出格子
BLOCH_DEFAULT_VIEW = (30.0, -60.0)  # 預設視角（仰角, 方位角），所有球共用同一個，才好比較向量方向
# 經緯線與大圓的不透明度（面向使用者的一半, 背面的一半）。背面淡很多，球才有立體感，
# 而且「球是座標參考，向量才是主角」。視角改變時由 apply_depth_cue() 重算
BLOCH_GRID_ALPHA = (0.30, 0.10)
BLOCH_CIRCLE_ALPHA = (0.90, 0.30)
BLOCH_EQUATOR_WIDTH = 1.6  # 赤道最明顯
BLOCH_MERIDIAN_WIDTH = 0.9
BLOCH_AXIS_WIDTH = 1.3  # 三個主軸
BLOCH_GRID_WIDTH = 0.5
BLOCH_ARROW_WIDTH = 2.4  # 箭頭的桿子（比頭細，頭才看得出來是尖的）
BLOCH_HEAD_LENGTH = 0.26  # 箭頭的頭長（單位球半徑為 1）；不隨向量長度縮小
BLOCH_HEAD_FACETS = 10  # 尖錐的邊數
BLOCH_HEAD_HALF_ANGLE = 11.0  # 箭頭頭部的半角（度）：越小越尖；matplotlib 內建的 quiver 固定是 15

# 排版（單位：點，1 點 = 1/72 吋）。文字全部放在球「外面」的上下兩條帶，不擠進 3D 區，
# 而且用點而不是圖的比例定位，所以面板縮放時文字不會互相壓到
_EDGE_PT = 6.0
_HEADER_LINE_PT = 17.0
_FOOTER_LINE_PT = 14.0
_TITLE_PT = 18.0
_MIN_FONT_SCALE = 0.62  # 欄位太窄時字最多縮到這個比例；再窄就只留名稱
_MIN_LABEL_SIDE_PT = 62.0  # 球所在的格子比這個小，球上的標籤就收起來
_MIN_SPHERE_PT = 74.0  # 球的高度比這個小就收起底下的數值，把空間讓給球
_H_PAD_PT = 10.0
_STACK_GAIN = 1.25  # 排成好幾列，球要大過這個倍數才值得：一橫排最好比較
_READABLE_COL_PT = 80.0  # 一橫排時每欄比這個窄，名稱與 |r| 就得縮小或收起來：球只要變大一點就值得換
BLOCH_NAME_SEPARATOR = " · "  # 球名的兩個部分（作用前 · q[0]）；欄位太窄時從這裡分成兩行

BLOCH_TEXT = {
    "qubit": "q[{k}]",
    "radius": "|r| = {r}",
    "theta": "θ = {v}",
    "phi": "φ = {v}",
    "undefined": "—",
}


@dataclass(frozen=True)
class BlochOptions:
    """要顯示什麼。預設只放最必要的，詳細數字在滑鼠懸停時才顯示。"""

    grid: bool = True  # 經緯線
    axes: bool = True  # 三個主軸
    labels: bool = True  # |0⟩、|1⟩、x、y
    values: bool = True  # 底下的 θ、φ


@dataclass
class _Sphere:
    ax: Any
    info: Any
    name: Any  # 以下都是 matplotlib 的 Text
    radius: Any
    theta: Any
    phi: Any
    depth: list[tuple[Any, np.ndarray, tuple[float, float]]] = field(default_factory=list)
    arrow: Any = None  # 布洛赫向量的箭頭（向量長度 0 時沒有）；原地更新時換掉它
    full_name: str = ""  # 完整的名稱；name 上顯示的可能分行或截短過
    axis_labels: list[
        tuple[
            tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], Any
        ]
    ] = field(default_factory=list)


def _text_width_pt(text: str, size: float, weight: int = 400) -> float:
    """估計一段文字最寬那一行的寬度（點）。中日韓字全形，其他約 0.58 個字高；越粗越寬一點。"""
    wide = max(sum(1.0 if ord(c) >= 0x2E80 else 0.58 for c in line) for line in text.split("\n"))
    return wide * size * (1.08 if weight >= 600 else 1.04 if weight >= 500 else 1.0)


def _shorten(line: str, size: float, weight: int, width: float) -> str:
    """放不下就從尾端截短，補上「…」。"""
    if _text_width_pt(line, size, weight) <= width:
        return line
    while len(line) > 1 and _text_width_pt(line + "…", size, weight) > width:
        line = line[:-1]
    return line + "…"


def _polyline_segments(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """一條折線切成線段，以及每段中點的單位向量（球面上的法線，用來判斷面向哪一側）。"""
    segments = np.stack([points[:-1], points[1:]], axis=1)
    mid = segments.mean(axis=1)
    norm = np.linalg.norm(mid, axis=1, keepdims=True)
    return segments, mid / np.where(norm < 1e-12, 1.0, norm)


def _sphere_lines() -> tuple[list[np.ndarray], list[np.ndarray], list[np.ndarray]]:
    """（緯線＋經線的折線, 赤道, 兩個子午圈）。經緯線每 30° 一條，赤道與 0°／90° 經線另外畫粗。"""
    t = np.linspace(0, 2 * np.pi, BLOCH_LINE_POINTS)
    grid = []
    for lat in np.radians([30, 60, 120, 150]):  # 緯線（不含赤道）
        grid.append(
            np.stack([np.sin(lat) * np.cos(t), np.sin(lat) * np.sin(t), np.cos(lat) + 0 * t], 1)
        )
    s = np.linspace(0, 2 * np.pi, BLOCH_LINE_POINTS)
    for lon in np.radians(np.arange(0, 180, 30)):  # 經線（整圈：每條涵蓋 lon 與 lon+180°）
        grid.append(np.stack([np.cos(lon) * np.sin(s), np.sin(lon) * np.sin(s), np.cos(s)], 1))
    equator = [np.stack([np.cos(t), np.sin(t), 0 * t], 1)]
    meridians = [
        np.stack([np.sin(s), 0 * s, np.cos(s)], 1),  # xz 平面
        np.stack([0 * s, np.sin(s), np.cos(s)], 1),  # yz 平面
    ]
    return grid, equator, meridians


def _add_lines(ax, polylines, color, width, alpha, zorder, depth) -> None:
    from mpl_toolkits.mplot3d.art3d import Line3DCollection

    segs, mids = zip(*(_polyline_segments(p) for p in polylines), strict=True)
    collection = Line3DCollection(np.concatenate(segs), linewidths=width, zorder=zorder)
    ax.add_collection3d(collection)
    mid = np.concatenate(mids)
    collection.set_color(matplotlib.colors.to_rgba(color))  # 先設色，之後由 depth cue 設不透明度
    depth.append((collection, mid, alpha, matplotlib.colors.to_rgb(color)))


def apply_depth_cue(fig: Figure) -> None:
    """依目前視角，把面向使用者那一半的線條畫得較清楚、背面那一半畫得較淡。視角每改變一次要呼叫一次。"""
    for ax in fig.axes:
        elev, azim = np.radians(getattr(ax, "elev", 30.0)), np.radians(getattr(ax, "azim", -60.0))
        camera = np.array(
            [np.cos(elev) * np.cos(azim), np.cos(elev) * np.sin(azim), np.sin(elev)]
        )  # 相機相對於球心的方向
        fade = float(getattr(ax, "_qcs_fade", 1.0))  # 球剛出現時淡入（set_bloch_sphere_opacity）
        for collection, mid, (front, back), rgb in getattr(ax, "_qcs_depth", []):
            facing = mid @ camera  # > 0 面向使用者
            t = np.clip((facing + 0.15) / 0.30, 0.0, 1.0)  # 在邊緣附近平滑過渡
            t = t * t * (3 - 2 * t)
            alpha = (back + (front - back) * t) * fade
            collection.set_color(np.column_stack([np.tile(rgb, (len(alpha), 1)), alpha]))


def set_bloch_view(fig: Figure, elev: float, azim: float, roll: float = 0.0) -> None:
    """把所有球轉到同一個視角（不重畫，呼叫的人要 draw_idle）。

    roll 是繞著視線方向的翻滾角。matplotlib 預設的拖曳旋轉（arcball）會一起改變仰角、方位角
    與翻滾角；這裡如果只傳前兩個，view_init 會把翻滾角歸零，拖曳時就轉不出「繞著視線轉」的效果，
    所以拖曳同步時一定要把 roll 一起帶過來。預設視角與四個預設視角的 roll 都是 0。
    """
    for ax in fig.axes:
        if hasattr(ax, "view_init"):
            ax.view_init(elev=elev, azim=azim, roll=roll)
    apply_depth_cue(fig)


def bloch_view(fig: Figure) -> tuple[float, float] | None:
    """目前的視角（取第一顆球）；圖裡沒有 3D 球就回傳 None。"""
    for ax in fig.axes:
        if hasattr(ax, "elev"):
            return float(ax.elev), float(ax.azim)
    return None


def bloch_roll(fig: Figure) -> float:
    """目前的翻滾角（取第一顆球）；圖裡沒有 3D 球就是 0。"""
    for ax in fig.axes:
        if hasattr(ax, "roll"):
            return float(ax.roll)
    return 0.0


def name_bloch_spheres(fig: Figure, names: Sequence[str]) -> None:
    """換掉球的名稱（預設是 q[k]）。之後要呼叫 bloch_relayout。"""
    for sphere, name in zip(fig._qcs_bloch, names, strict=True):
        sphere.full_name = name


def _bloch_grid(w: float, h: float, n: int) -> tuple[int, int]:
    """n 顆球要排成（幾列, 幾欄）：選球最大的排法。

    只看圖的大小，不看文字：逐步播放時角度的字數一直變，排法不能跟著換來換去。"""

    def side(rows: int) -> float:  # 扣掉名稱與 |r| 各一行
        return min(w / math.ceil(n / rows), h / rows - 2 * (_EDGE_PT + _HEADER_LINE_PT))

    best = max(range(1, n + 1), key=side)
    gain = _STACK_GAIN if w / n >= _READABLE_COL_PT else 1.0
    rows = best if side(best) > gain * side(1) else 1
    return rows, math.ceil(n / rows)


def bloch_relayout(fig: Figure) -> None:
    """依圖「現在」的大小重新排版：上方名稱與 |r|、中間是球、下方 θ φ。

    圖的大小改變（視窗縮放）時要再呼叫一次。平常排成一橫排；圖又窄又高時改成好幾列，球才夠大。
    空間不夠時依序退讓，文字絕不會超出自己那一格：一行放不下就分成兩行或三行；還不夠就把字縮小
    （最多縮到六成）；再窄就收起 |r| 與下方數值，只留名稱（分成兩行、縮小、最後截短）；
    球太小也會收起下方數值，把空間讓給球。
    """
    spheres: list[_Sphere] | None = getattr(fig, "_qcs_bloch", None)
    if not spheres:
        return
    opts: BlochOptions = fig._qcs_bloch_options
    w, h = (v * 72.0 for v in fig.get_size_inches())
    if w <= 0 or h <= 0:
        return  # 版面排到一半，圖短暫沒有高度：留著上次的位置，排好之後會再呼叫一次
    title_pt = _TITLE_PT if fig._suptitle is not None else 0.0
    rows, cols = _bloch_grid(w, h - title_pt, len(spheres))
    col, cell_h = w / cols, (h - title_pt) / rows
    pad = max(2.0, min(_H_PAD_PT, col * 0.06))
    avail = col - 2 * pad
    for s in spheres:
        s.name.set_text(s.full_name)

    # 字縮多少才放得下這一欄裡最寬的那段文字
    base = {"name": (11.0, BLOCH_NAME_WEIGHT), "radius": (10.0, BLOCH_TEXT_WEIGHT),
            "theta": (10.0, BLOCH_TEXT_WEIGHT), "phi": (10.0, BLOCH_TEXT_WEIGHT)}  # fmt: skip
    widest = max(
        _text_width_pt(getattr(s, key).get_text(), size, weight)
        for s in spheres
        for key, (size, weight) in base.items()
    )
    scale = min(1.0, avail / widest) if widest > 0 else 1.0
    compact = scale >= _MIN_FONT_SCALE  # 縮到六成還放得下，就全部留著；否則只留名稱
    if not compact:
        for s in spheres:
            s.name.set_text(s.full_name.replace(BLOCH_NAME_SEPARATOR, "\n", 1))
        widest = max(_text_width_pt(s.name.get_text(), *base["name"]) for s in spheres)
        scale = min(1.0, avail / widest)
    scale = max(scale, _MIN_FONT_SCALE)

    def size_of(key: str) -> float:
        return base[key][0] * scale

    for s in spheres:
        for key in base:
            getattr(s, key).set_fontsize(size_of(key))
        s.radius.set_visible(compact)
        if not compact:
            lines = s.name.get_text().split("\n")
            name_font = size_of("name"), base["name"][1]
            s.name.set_text("\n".join(_shorten(line, *name_font, avail) for line in lines))

    # 上方：名稱靠左、|r| 靠右；一行放不下就疊成兩行
    def width(s: _Sphere, key: str) -> float:
        return _text_width_pt(getattr(s, key).get_text(), size_of(key), base[key][1])

    if compact:
        one_line = all(width(s, "name") + width(s, "radius") + 14 <= avail for s in spheres)
    else:
        one_line = not any("\n" in s.name.get_text() for s in spheres)
    header_lines = 1 if one_line else 2
    header_h = _EDGE_PT + header_lines * _HEADER_LINE_PT

    # 下方：只放 θ、φ（純度與完整向量在滑鼠懸停的卡片裡，平常不重複）。一行放不下就上下疊兩行
    def footer_lines() -> int:
        one = max(width(s, "theta") + width(s, "phi") + 16 for s in spheres)
        return 1 if one <= avail else 2

    show_values = opts.values and compact
    lines = footer_lines() if show_values else 0
    footer_h = _EDGE_PT + (lines * _FOOTER_LINE_PT if lines else 0.0)
    if show_values and cell_h - header_h - footer_h < _MIN_SPHERE_PT:
        show_values, lines, footer_h = False, 0, _EDGE_PT  # 球會太小：收起數值，把空間讓給球
    sphere_h = max(cell_h - header_h - footer_h, 1.0)
    # 球小到標籤（|0⟩、|1⟩、x、y）會互相壓到，就把球上的標籤也收起來，只留球的幾何
    labels_fit = min(col, sphere_h) >= _MIN_LABEL_SIDE_PT
    for s in spheres:
        for t in s.ax.texts:
            t.set_visible(labels_fit)

    def fx(x: float) -> float:
        return x / w

    def fy(y: float) -> float:
        return y / h

    for k, s in enumerate(spheres):
        x0, y0 = (k % cols) * col, (rows - 1 - k // cols) * cell_h  # 這一格的左下角
        s.ax.set_position([fx(x0), fy(y0 + footer_h), fx(col), fy(sphere_h)])
        top = y0 + cell_h - _EDGE_PT
        s.name.set_position((fx(x0 + pad), fy(top)))
        s.name.set_ha("left")
        s.name.set_va("top")
        if header_lines == 1:
            s.radius.set_position((fx(x0 + col - pad), fy(top - 1)))
            s.radius.set_ha("right")
        else:
            s.radius.set_position((fx(x0 + pad), fy(top - _HEADER_LINE_PT)))
            s.radius.set_ha("left")
        s.radius.set_va("top")
        for t in (s.theta, s.phi):
            t.set_visible(show_values)
            t.set_va("bottom")
        if not show_values:
            continue
        left, right, center = x0 + pad, x0 + col - pad, x0 + col / 2
        row = [y0 + _EDGE_PT + i * _FOOTER_LINE_PT for i in range(2)]  # 由下往上的兩條行基線
        if lines == 1:
            placed = [(s.theta, left, "left", row[0]), (s.phi, right, "right", row[0])]
        else:
            placed = [(s.theta, center, "center", row[1]), (s.phi, center, "center", row[0])]
        for text, x, ha, y in placed:
            text.set_position((fx(x), fy(y)))
            text.set_ha(ha)
    if fig._suptitle is not None:
        fig._suptitle.set_position((0.5, fy(h - _EDGE_PT)))
        fig._suptitle.set_va("top")


class _Arrow:
    """布洛赫向量的箭頭：一根桿子（線）加一個實心的尖錐（三角形）。remove() 一次拿掉兩個。"""

    def __init__(self, parts: list) -> None:
        self.parts = parts

    def remove(self) -> None:
        for part in self.parts:
            part.remove()


def _bloch_arrow(ax, info, color: str):
    """布洛赫向量的箭頭；向量長度（幾乎）是 0 時不畫（最大混合態）。

    不用 ax.quiver：它的頭是兩條夾角固定 15 度的細線，沒辦法變尖。這裡自己畫：
    桿子＋實心的尖錐（BLOCH_HEAD_HALF_ANGLE 是錐的半角，越小越尖）。
    頭長固定是 BLOCH_HEAD_LENGTH（向量變短時縮短的是桿子，頭維持原樣），整支最短就是一個頭。
    """
    if info.radius <= 1e-9:
        return None
    # 顏色＝向量的方位角 φ（|0⟩ 與 |1⟩ 的相對相位），和旁邊的相位色環、狀態向量圖用同一個 phase_color；
    # 向量在 z 軸上（φ 沒有定義）就用相位 0 的顏色，也就是主題的強調色
    color = phase_color(math.radians(info.phi_deg) if info.phi_deg is not None else 0.0, color)
    tip = np.array([info.x, info.y, info.z], dtype=float)
    direction = tip / info.radius
    head = min(BLOCH_HEAD_LENGTH, info.radius)
    helper = np.array([1.0, 0.0, 0.0]) if abs(direction[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    side1 = np.cross(direction, helper)
    side1 /= np.linalg.norm(side1)
    side2 = np.cross(direction, side1)  # 和 side1、direction 都垂直
    half_width = head * np.tan(np.radians(BLOCH_HEAD_HALF_ANGLE))
    base = tip - direction * head
    angles = np.linspace(0.0, 2 * np.pi, BLOCH_HEAD_FACETS, endpoint=False)
    ring = [base + half_width * (np.cos(a) * side1 + np.sin(a) * side2) for a in angles]
    triangles = [[tip, ring[k], ring[(k + 1) % len(ring)]] for k in range(len(ring))]
    shaft = Line3DCollection(
        [[(0.0, 0.0, 0.0), tuple(base)]], colors=[color], linewidths=BLOCH_ARROW_WIDTH, zorder=8
    )
    cone = Poly3DCollection(
        triangles, facecolors=[color], edgecolors=[color], linewidths=0.4, zorder=8
    )
    ax.add_collection3d(shaft)
    ax.add_collection3d(cone)
    return _Arrow([shaft, cone])


def _bloch_key(count: int, tokens: Mapping[str, Any], text, opts, size, title) -> tuple:
    """決定「圖的結構」的所有東西：球的數量、主題權杖、文字模板、顯示選項、大小、標題。
    這些都沒變，就只有箭頭與數字會不一樣，可以原地更新（update_bloch_figure）。"""
    return (
        count,
        tuple(sorted((k, str(v)) for k, v in tokens.items())),
        tuple(sorted(text.items())),
        opts,
        tuple(size),
        title,
    )


def update_bloch_figure(
    fig: Figure,
    vectors: list[tuple[float, float, float]],
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (6.0, 3.4),
    title: str = "",
    mixed_label: str | None = None,
    labels: Mapping[str, str] | None = None,
    options: BlochOptions | None = None,
) -> bool:
    """結構沒變時，只換箭頭與文字（|r|、θ、φ），不重建球面、經緯線與座標軸。

    實測重建整張圖：2 位元 21 ms、20 位元（畫 6 顆）116 ms，而且每次編輯後都會發生；但會變的
    只有箭頭與幾段文字。結構（見 _bloch_key）不同就回傳 False，呼叫的人改用 bloch_figure 重建。
    結果和用 bloch_figure 重新畫的圖逐像素相同（tests/core/test_bloch_update.py）。"""
    from qcs.core.analysis.bloch import bloch_info

    spheres = getattr(fig, "_qcs_bloch", None)
    opts = options or BlochOptions()
    text = {**BLOCH_TEXT, **(labels or {})}
    if mixed_label is not None:
        text["radius"] = mixed_label
    shown = vectors[:MAX_BLOCH_SPHERES]
    if not spheres or len(spheres) != len(shown):
        return False
    if getattr(fig, "_qcs_bloch_key", None) != _bloch_key(
        len(shown), tokens, text, opts, size, title
    ):
        return False

    def fmt_angle(v: float | None) -> str:
        return text["undefined"] if v is None else f"{v:.1f}°"

    for sphere, vec in zip(spheres, shown, strict=True):
        info = bloch_info(vec)
        if sphere.arrow is not None:
            sphere.arrow.remove()
        sphere.arrow = _bloch_arrow(sphere.ax, info, fig._qcs_bloch_accent)
        sphere.info = info
        _place_axis_labels(sphere, info)
        sphere.radius.set_text(text["radius"].format(r=f"{info.radius:.3f}"))
        sphere.theta.set_text(text["theta"].format(v=fmt_angle(info.theta_deg)))
        sphere.phi.set_text(text["phi"].format(v=fmt_angle(info.phi_deg)))
    bloch_relayout(fig)  # 文字變長變短，字級與換行要重新決定
    return True


BLOCH_ZOOM_RANGE = (0.5, 3.0)  # 使用者縮放的倍率範圍（1 = 預設大小）


def set_bloch_zoom(fig: Figure, factor: float) -> float:
    """所有球一起縮放（不重畫，呼叫的人要 draw_idle）；回傳實際套用的倍率。

    matplotlib 內建的滑鼠縮放是每個軸各自改自己的範圍，兩顆球會變得不一樣大。
    這裡改成對每顆球設定同一個倍率，所以多顆球永遠同樣大。"""
    low, high = BLOCH_ZOOM_RANGE
    factor = min(max(float(factor), low), high)
    for ax in fig.axes:
        if hasattr(ax, "set_box_aspect") and hasattr(ax, "view_init"):
            ax.set_box_aspect((1, 1, 1), zoom=BLOCH_ZOOM * factor)
    fig._qcs_bloch_zoom = factor
    return factor


def bloch_zoom(fig: Figure) -> float:
    return float(getattr(fig, "_qcs_bloch_zoom", 1.0))


def set_bloch_sphere_opacity(fig: Figure, index: int, alpha: float) -> None:
    """第 index 顆球整顆（球面、經緯線、座標軸、箭頭、文字）一起淡入淡出；1 = 完全顯示。
    呼叫的人要 draw_idle。球剛出現時從 0 淡入，才不會「蹦」一下就在那裡。"""
    spheres = getattr(fig, "_qcs_bloch", None)
    if not spheres or not 0 <= index < len(spheres):
        return
    alpha = min(max(float(alpha), 0.0), 1.0)
    sphere = spheres[index]
    ax = sphere.ax
    ax._qcs_fade = alpha
    depth_collections = {id(item[0]) for item in getattr(ax, "_qcs_depth", [])}
    for artist in ax.collections:
        if id(artist) in depth_collections:
            continue  # 經緯線的透明度由 apply_depth_cue 一起算進去
        base = BLOCH_BODY_ALPHA if artist.get_zorder() == 1 else 1.0  # zorder 1 = 半透明的實心球
        artist.set_alpha(base * alpha)
    for artist in (*ax.lines, *ax.texts):
        artist.set_alpha(alpha)
    for text in (sphere.name, sphere.radius, sphere.theta, sphere.phi):
        text.set_alpha(alpha)
    _fade_arrow(sphere, alpha)
    apply_depth_cue(fig)


_BLOCH_AXIS_LABELS = (
    (r"$|0\rangle$", (0.0, 0.0, 1.0), (0.0, 0.0, 1.24), (0.20, 0.14, 1.24)),
    (r"$|1\rangle$", (0.0, 0.0, -1.0), (0.0, 0.0, -1.30), (0.20, 0.14, -1.30)),
    (r"$x$", (1.0, 0.0, 0.0), (1.25, 0.0, 0.0), (1.25, 0.18, 0.16)),
    (r"$y$", (0.0, 1.0, 0.0), (0.0, 1.25, 0.0), (0.18, 1.25, 0.16)),
)


def _axis_label_pos(
    axis_dir: tuple[float, float, float],
    base_pos: tuple[float, float, float],
    nudged_pos: tuple[float, float, float],
    info: Any,
) -> tuple[float, float, float]:
    """向量貼著主軸時把對應的軸標籤稍微側移，避免和箭頭尖端重疊。"""
    if info.radius > 0.6:
        dot = info.x * axis_dir[0] + info.y * axis_dir[1] + info.z * axis_dir[2]
        if dot > 0.85:
            return nudged_pos
    return base_pos


def _place_axis_labels(sphere: _Sphere, info: Any) -> None:
    for axis_dir, base_pos, nudged_pos, artist in sphere.axis_labels:
        artist.set_position_3d(_axis_label_pos(axis_dir, base_pos, nudged_pos, info))


def _fade_arrow(sphere: _Sphere, alpha: float) -> None:
    if sphere.arrow is not None:
        for part in sphere.arrow.parts:
            part.set_alpha(alpha)


def set_bloch_arrow(fig: Figure, index: int, vector: tuple[float, float, float]) -> None:
    """只換第 index 顆球的箭頭（動畫用，不改文字；呼叫的人要 draw_idle）。"""
    from qcs.core.analysis.bloch import bloch_info

    spheres = getattr(fig, "_qcs_bloch", None)
    if not spheres or not 0 <= index < len(spheres):
        return
    sphere = spheres[index]
    if sphere.arrow is not None:
        sphere.arrow.remove()
    info = bloch_info(vector)
    sphere.arrow = _bloch_arrow(sphere.ax, info, fig._qcs_bloch_accent)
    _place_axis_labels(sphere, info)
    fade = float(getattr(sphere.ax, "_qcs_fade", 1.0))
    if fade < 1.0:
        _fade_arrow(sphere, fade)  # 淡入途中換的箭頭也要一樣淡


def bloch_moving_artists(fig: Figure) -> list[Artist]:
    """換箭頭或換步驟時需要重畫的東西，依繪製順序：每顆球的箭頭、疊在箭頭上面的座標軸標籤，
    以及跟著步驟變的文字（名稱、|r|、θ、φ）。球面與經緯線沿用底圖。"""
    moving: list[Artist] = []
    for sphere in getattr(fig, "_qcs_bloch", ()):
        moving += sphere.arrow.parts if sphere.arrow is not None else []
        moving += sphere.ax.texts
        moving += [sphere.name, sphere.radius, sphere.theta, sphere.phi]
    return moving


def bloch_figure(
    vectors: list[tuple[float, float, float]],
    tokens: Mapping[str, Any],
    *,
    size: tuple[float, float] = (6.0, 3.4),
    title: str = "",
    mixed_label: str | None = None,
    labels: Mapping[str, str] | None = None,
    options: BlochOptions | None = None,
    view: tuple[float, float] = BLOCH_DEFAULT_VIEW,
    roll: float = 0.0,
    exact_size: bool = False,
) -> Figure:
    """布洛赫球：每個量子位元一顆球，箭頭是布洛赫向量（長度 < 1 代表混合態／糾纏）。

    每顆球分成三部分：上方是量子位元名稱與 |r|，中間是球，下方是 θ、φ。
    球本身只畫幾何：半透明的實心球、三個大圓、經緯線（背面較淡）、三個主軸，狀態向量最亮。

    labels：文字模板（含 {k}、{r}、{v}），讓 GUI 可以換成翻譯；mixed_label 是舊的 |r| 模板，仍可用。
    """
    from qcs.core.analysis.bloch import bloch_info

    opts = options or BlochOptions()
    text = {**BLOCH_TEXT, **(labels or {})}
    if mixed_label is not None:
        text["radius"] = mixed_label
    shown = vectors[:MAX_BLOCH_SPHERES]
    count = max(len(shown), 1)
    bu, bv = np.mgrid[
        0 : 2 * np.pi : BLOCH_BODY_FACETS[0] * 1j, 0 : np.pi : BLOCH_BODY_FACETS[1] * 1j
    ]  # 實心球的面數多一點，邊緣才圓
    bx, by, bz = np.cos(bu) * np.sin(bv), np.sin(bu) * np.sin(bv), np.cos(bv)
    grid, equator, meridians = _sphere_lines()
    edge = tokens["color.border-strong"]
    with matplotlib.rc_context(mpl_rc(tokens)):
        fig = Figure(figsize=size if exact_size else (max(size[0], 2.4 * count), size[1]))
        spheres: list[_Sphere] = []
        for k, vec in enumerate(shown):
            info = bloch_info(vec)
            ax = fig.add_axes([0, 0, 1, 1], projection="3d")  # 位置由 bloch_relayout 決定
            ax.set_facecolor(tokens["color.card"])
            ax.computed_zorder = False  # 依 zorder 由下往上畫，箭頭才不會被半透明的球面蓋住
            ax.plot_surface(
                bx, by, bz, color=tokens["color.accent-container"], alpha=BLOCH_BODY_ALPHA,
                linewidth=0, antialiased=True, shade=False, zorder=1,
            )  # fmt: skip
            depth: list = []
            if opts.grid:
                _add_lines(ax, grid, edge, BLOCH_GRID_WIDTH, BLOCH_GRID_ALPHA, 2, depth)
            _add_lines(ax, meridians, edge, BLOCH_MERIDIAN_WIDTH, BLOCH_CIRCLE_ALPHA, 3, depth)
            _add_lines(ax, equator, edge, BLOCH_EQUATOR_WIDTH, BLOCH_CIRCLE_ALPHA, 4, depth)
            if opts.axes:
                for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
                    ax.plot(
                        [-axis[0], axis[0]], [-axis[1], axis[1]], [-axis[2], axis[2]],
                        color=edge, linewidth=BLOCH_AXIS_WIDTH, zorder=5,
                    )  # fmt: skip
            arrow = _bloch_arrow(ax, info, phase_base(tokens))
            ax.scatter([0], [0], [0], color=tokens["color.text-muted"], s=6, zorder=7)
            axis_labels = []
            if opts.labels:
                for label, axis_dir, base_pos, nudged_pos in _BLOCH_AXIS_LABELS:
                    pos = _axis_label_pos(axis_dir, base_pos, nudged_pos, info)
                    artist = ax.text(
                        *pos, label, color=tokens["color.text-muted"], fontsize=9, ha="center",
                        va="center", zorder=9, clip_on=False,
                    )  # fmt: skip
                    axis_labels.append((axis_dir, base_pos, nudged_pos, artist))
            ax.set_xlim(-1.12, 1.12)
            ax.set_ylim(-1.12, 1.12)
            ax.set_zlim(-1.12, 1.12)
            ax.set_box_aspect((1, 1, 1), zoom=BLOCH_ZOOM)
            ax.set_axis_off()
            ax.view_init(elev=view[0], azim=view[1], roll=roll)
            ax._qcs_depth = depth

            def fmt_angle(v: float | None) -> str:
                return text["undefined"] if v is None else f"{v:.1f}°"

            def label(content: str, size: float, color: str, weight: int = BLOCH_TEXT_WEIGHT):
                return fig.text(
                    0, 0, content, fontsize=size, color=color, transform=fig.transFigure,
                    fontweight=weight,
                )  # fmt: skip

            muted = tokens["color.text-muted"]
            spheres.append(
                _Sphere(
                    ax=ax,
                    info=info,
                    name=label(
                        text["qubit"].format(k=k), 11, tokens["color.text"], BLOCH_NAME_WEIGHT
                    ),
                    radius=label(
                        text["radius"].format(r=f"{info.radius:.3f}"),
                        10,
                        tokens["color.accent-text"],
                    ),
                    theta=label(text["theta"].format(v=fmt_angle(info.theta_deg)), 10, muted),
                    phi=label(text["phi"].format(v=fmt_angle(info.phi_deg)), 10, muted),
                    depth=depth,
                    arrow=arrow,
                    full_name=text["qubit"].format(k=k),
                    axis_labels=axis_labels,
                )
            )
        if not shown:  # 沒有任何量子位元（不應該發生）：留一張空圖
            fig.add_axes([0, 0, 1, 1]).set_axis_off()
        if title:
            fig.suptitle(title, fontsize=10)
        fig._qcs_bloch = spheres
        fig._qcs_bloch_options = opts
        fig._qcs_bloch_text = text
        fig._qcs_bloch_accent = phase_base(tokens)
        fig._qcs_bloch_key = _bloch_key(len(shown), tokens, text, opts, size, title)
        apply_depth_cue(fig)
        bloch_relayout(fig)
    return fig


def save_figure(fig: Figure, path: Path, dpi: int = 200) -> None:
    """依副檔名存成 PNG、SVG 或 PDF（向量圖保留可編輯字型：PDF Type 42、SVG 文字）。"""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    suffix = path.suffix.lower()
    if suffix not in (".png", ".svg", ".pdf"):
        raise ValueError(lmsg("core.viz.figures.03", suffix=suffix))
    path.parent.mkdir(parents=True, exist_ok=True)
    FigureCanvasAgg(fig)
    with matplotlib.rc_context({"svg.fonttype": "none", "pdf.fonttype": 42}):
        fig.savefig(path, dpi=dpi, facecolor=fig.get_facecolor())
