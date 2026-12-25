"""匯出圖片：電路圖（本程式樣式與 Qiskit 原生樣式）、直方圖、狀態向量。

預設用「紙本」主題（白底），不管介面是深是淺，匯出的圖都適合列印。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, QSizeF
from PySide6.QtGui import (
    QColor,
    QImage,
    QPageLayout,
    QPageSize,
    QPaintDevice,
    QPainter,
    QPdfWriter,
)
from PySide6.QtSvg import QSvgGenerator

from qcs.app.builtin import DEFAULT_ACCENT
from qcs.app.context import AppContext
from qcs.app.style.themes import BUILTIN_THEMES
from qcs.app.style.tokens import FIXED_PHASE0, build_tokens
from qcs.core.convert import to_qiskit
from qcs.core.messages import lmsg
from qcs.core.viz import save_figure
from qcs.gui.canvas.scene import CircuitScene
from qcs.gui.panels.results import default_histogram_mode, histogram_for, statevector_for

PRESETS = {"a4": (6.0, 4.0), "slides": (11.0, 6.2)}  # 圖的大小（吋）
FORMATS = ("png", "svg", "pdf")
ADVANCED_KEYS = (
    "ket",
    "qsphere",
    "city_ideal",
    "city_noisy",
    "hinton_ideal",
    "hinton_noisy",
    "paulivec_ideal",
    "paulivec_noisy",
    "unitary",
)  # 階段 4 的圖：和「進階圖表」面板同一批畫圖函式
FIGURE_KEYS = ("circuit_own", "circuit_qiskit", "hist_z", "hist_x", "statevector", *ADVANCED_KEYS)


@dataclass(frozen=True)
class ExportOptions:
    figures: tuple[str, ...]
    fmt: str = "png"
    preset: str = "a4"
    dpi: int = 200
    theme: str = "paper"  # "paper" | "follow"
    folder: Path | None = None
    overwrite: bool = False  # False：同名檔案已經存在就另存新名字（-2、-3…），不覆寫


class StaleResultError(ValueError):
    """要匯出的圖用到「執行結果」（直方圖、含雜訊的圖），但結果已經過期（電路或設定改過）。

    直接匯出會是「目前的電路」配「上一次的結果」，兩者對不上（例如電路已經復原成 2 位元，
    直方圖還是 3 位元）。呼叫端應該請使用者先重新執行。"""


def needs_run_result(keys: tuple[str, ...]) -> bool:
    """這些圖有沒有用到「執行結果」。狀態向量與理想態的圖用的是隨電路自動更新的精確態，不算。"""
    return any(k in ("hist_z", "hist_x") or k.endswith("_noisy") for k in keys)


def _check_sources(ctx: AppContext, keys: tuple[str, ...]) -> None:
    """先確認整批所需資料都有跟上目前電路，避免寫到中途才發現缺圖或混入舊的精確態。"""
    result = ctx.results.result
    # 執行中的狀態列會顯示 running，此時留在畫面上的上一批計數仍可能已過期。
    if (
        needs_run_result(keys)
        and result is not None
        and ctx.results.is_stale(ctx.current_config_hash())
    ):
        raise StaleResultError(ctx.tr("export.stale"))
    for key in keys:
        if key not in FIGURE_KEYS:
            raise ValueError(lmsg("gui.export.04", key=key))
        if key in ("hist_z", "hist_x"):
            if result is None or key[-1].upper() not in result.bases:
                raise ValueError(ctx.tr("export.need_result"))
        elif key.endswith("_noisy"):
            if result is None or result.density_matrix is None:
                raise ValueError(ctx.tr("export.need_noisy"))
        elif key in ("statevector", "ket", "qsphere") or key.endswith("_ideal"):
            if ctx.results.statevector is None:
                raise ValueError(ctx.tr("export.need_result"))
            if ctx.results.statevector_revision != ctx.document.revision:
                raise ValueError(ctx.tr("export.state_pending"))


def unique_batch_paths(folder: Path, names: list[str], fmt: str) -> list[Path]:
    """這一批圖的檔案路徑。有任何一個同名檔案已經存在，整批一起加同一個後綴（-2、-3…）。

    整批用同一個編號：一批圖是同一次模擬的一組，分成不同編號會看不出誰跟誰是一起的。"""
    number = 1
    while True:
        suffix = "" if number == 1 else f"-{number}"
        paths = [folder / f"{name}{suffix}.{fmt}" for name in names]
        if not any(p.exists() for p in paths):
            return paths
        number += 1


def export_tokens(ctx: AppContext, theme_mode: str) -> dict:
    if theme_mode == "follow":
        theme = ctx.services.get("theme")
        if theme is not None and theme.tokens:
            return dict(theme.tokens)
    # 紙本主題：白底、黑字、無半透明。不管介面是什麼主題，匯出的圖都適合列印
    paper = BUILTIN_THEMES["paper"]
    tokens = build_tokens(
        paper.mode, DEFAULT_ACCENT, contrast=paper.contrast, surface=paper.surface
    )
    if ctx.settings.get("appearance.phase_colors") == "fixed":  # 匯出的圖也照「相位配色」設定
        tokens["color.phase0"] = FIXED_PHASE0
    return tokens


def _painter_for(device: QPaintDevice, path: Path) -> QPainter:
    """SVG、PDF 是開始畫的時候才開檔，打不開（例如 PDF 正被別的程式開著）也不會丟錯誤，要自己檢查。"""
    painter = QPainter(device)
    if not painter.isActive():
        raise OSError(lmsg("gui.export.01", path=path))
    return painter


def render_circuit_own(ctx: AppContext, tokens: dict, path: Path, dpi: int) -> None:
    """用本程式的樣式畫電路圖，輸出 PNG、SVG 或 PDF。"""
    scene = CircuitScene()
    scene.populate(ctx.document.model, tokens, set())  # 匯出不要選取框，也不要提示文字
    rect = scene.sceneRect()
    suffix = path.suffix.lower()
    path.parent.mkdir(parents=True, exist_ok=True)
    if suffix == ".png":
        scale = dpi / 96
        image = QImage(
            int(rect.width() * scale), int(rect.height() * scale), QImage.Format.Format_ARGB32
        )
        image.fill(QColor(tokens["color.card"]))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scene.render(painter, QRectF(image.rect()), rect)
        painter.end()
        image.setDotsPerMeterX(int(dpi / 0.0254))
        image.setDotsPerMeterY(int(dpi / 0.0254))
        if not image.save(str(path)):
            raise OSError(lmsg("gui.export.01", path=path))
    elif suffix == ".svg":
        gen = QSvgGenerator()
        gen.setFileName(str(path))
        gen.setSize(rect.size().toSize())
        gen.setViewBox(QRectF(0, 0, rect.width(), rect.height()))  # 場景的左緣可能是負的
        painter = _painter_for(gen, path)
        scene.render(painter, QRectF(0, 0, rect.width(), rect.height()), rect)
        painter.end()
    elif suffix == ".pdf":
        writer = QPdfWriter(str(path))
        writer.setResolution(dpi)
        writer.setPageSize(
            QPageSize(
                QSizeF(rect.width() / 96 * 25.4, rect.height() / 96 * 25.4),
                QPageSize.Unit.Millimeter,
            )
        )
        writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
        painter = _painter_for(writer, path)
        page = writer.pageLayout().paintRectPixels(dpi)
        scene.render(painter, QRectF(page), rect)
        painter.end()
    else:
        raise ValueError(lmsg("gui.export.02", suffix=suffix))


def render_circuit_qiskit(ctx: AppContext, path: Path, dpi: int) -> None:
    """Qiskit 原生的 draw("mpl") 樣式。"""
    import matplotlib.pyplot as plt

    fig = to_qiskit(ctx.document.model).draw("mpl")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=dpi, bbox_inches="tight")
    finally:
        plt.close(fig)


def advanced_figure(ctx: AppContext, key: str, tokens: dict, size: tuple[float, float]):
    """階段 4 的圖。key 是「種類」或「種類_ideal／種類_noisy」；缺資料時丟 ValueError（白話）。"""
    from qcs.core.sim.channel import circuit_operator
    from qcs.core.viz import quantum_plots as plots

    kind, _, source = key.partition("_")
    title = ctx.tr(f"results.adv.title.{kind}")
    if kind == "unitary":
        plots.require_qubits(
            ctx.document.model.num_qubits,
            plots.UNITARY_MAX_QUBITS,
            lmsg("core.viz.quantum_plots.14"),
        )
        return plots.unitary_figure(
            circuit_operator(ctx.document.model).data, tokens, size=size, title=title
        )
    if source == "noisy":
        result = ctx.results.result
        state = result.density_matrix if result is not None else None
        if state is None:
            raise ValueError(ctx.tr("export.need_noisy"))
    else:
        state = ctx.results.statevector
        if state is None:
            raise ValueError(ctx.tr("export.need_result"))
    if kind == "ket":
        return plots.ket_figure(state, tokens, size=(size[0], size[1] * 0.55))
    if kind == "qsphere":
        return plots.qsphere_figure(state, tokens, size=size, title=title)
    builder = {
        "city": plots.density_city_figure,
        "hinton": plots.hinton_figure,
        "paulivec": plots.paulivec_figure,
    }[kind]
    return builder(state, tokens, size=size, title=title)


def export_figures(
    ctx: AppContext,
    options: ExportOptions,
    progress: Callable[[int, int], None] | None = None,
) -> list[Path]:
    """匯出選取的圖，回傳寫出的檔案。缺少結果的圖會丟出 ValueError（呼叫端轉成白話）。

    progress(已完成幾張, 共幾張)：每張圖開始前、全部做完時各呼叫一次（匯出視窗的進度環用）。"""
    if not options.figures:
        raise ValueError(ctx.tr("export.nothing"))
    if options.fmt not in FORMATS:
        raise ValueError(lmsg("gui.export.03", fmt=options.fmt))
    folder = options.folder or ctx.export_start_dir()
    _check_sources(ctx, options.figures)
    tokens = export_tokens(ctx, options.theme)
    size = PRESETS[options.preset]
    result = ctx.results.result
    written: list[Path] = []
    window = ctx.services.get("window")
    dock = window.docking.docks.get("results.histogram") if window is not None else None
    histogram = dock.widget() if dock is not None else None
    mode = histogram.mode_control.value if histogram is not None else default_histogram_mode(ctx)
    if options.overwrite:
        paths = [folder / f"{key}.{options.fmt}" for key in options.figures]
    else:
        paths = unique_batch_paths(folder, list(options.figures), options.fmt)

    total = len(options.figures)
    for done, (key, path) in enumerate(zip(options.figures, paths, strict=True)):
        if progress is not None:
            progress(done, total)
        if key == "circuit_own":
            render_circuit_own(ctx, tokens, path, options.dpi)
        elif key == "circuit_qiskit":
            render_circuit_qiskit(ctx, path, options.dpi)
        elif key in ("hist_z", "hist_x"):
            basis = key[-1].upper()
            if result is None or basis not in result.bases:
                raise ValueError(ctx.tr("export.need_result"))
            fig = histogram_for(ctx, result, basis, mode, tokens, size=size)
            save_figure(fig, path, options.dpi)
        elif key == "statevector":
            vec = ctx.results.statevector
            if vec is None:
                raise ValueError(ctx.tr("export.need_result"))
            save_figure(statevector_for(ctx, vec, tokens, size=size), path, options.dpi)
        elif key in ADVANCED_KEYS:
            save_figure(advanced_figure(ctx, key, tokens, size), path, options.dpi)
        else:
            raise ValueError(lmsg("gui.export.04", key=key))
        written.append(path)
    if progress is not None:
        progress(total, total)
    return written
