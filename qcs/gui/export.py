"""匯出圖片：電路圖（本程式樣式與 Qiskit 原生樣式）、直方圖、狀態向量、布洛赫球與進階圖表。

預設用「紙本」主題（白底），不管介面是深是淺，匯出的圖都適合列印與論文排版。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, QSize, QSizeF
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
from qcs.core.analysis import bloch_vectors
from qcs.core.convert import to_qiskit
from qcs.core.messages import lmsg
from qcs.core.viz import (
    BlochOptions,
    apply_export_style,
    bloch_figure,
    bloch_relayout,
    mpl_rc,
    save_figure,
)
from qcs.gui.canvas.scene import CircuitScene
from qcs.gui.panels.results import (
    BLOCH_TOGGLES,
    default_histogram_mode,
    histogram_for,
    statevector_for,
)

FORMATS = ("png", "svg", "pdf")
FONT_FAMILIES = ("sans", "serif", "mono")
CUSTOM_PREFIX = "custom:"


@dataclass(frozen=True)
class ExportPreset:
    key: str
    name: str
    width_in: float
    height_in: float
    font_family: str = "sans"
    font_size: int = 10
    line_width: float = 1.3
    dpi: int = 200
    builtin: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "width_in": round(float(self.width_in), 3),
            "height_in": round(float(self.height_in), 3),
            "font_family": self.font_family,
            "font_size": int(self.font_size),
            "line_width": round(float(self.line_width), 2),
            "dpi": int(self.dpi),
        }


BUILTIN_PRESETS: dict[str, ExportPreset] = {
    "journal_single": ExportPreset(
        key="journal_single",
        name="",
        width_in=3.375,
        height_in=2.4,
        font_family="sans",
        font_size=8,
        line_width=0.8,
        dpi=600,
        builtin=True,
    ),
    "journal_double": ExportPreset(
        key="journal_double",
        name="",
        width_in=7.0,
        height_in=3.5,
        font_family="sans",
        font_size=9,
        line_width=1.0,
        dpi=600,
        builtin=True,
    ),
    "a4": ExportPreset(
        key="a4",
        name="",
        width_in=6.0,
        height_in=4.0,
        font_family="sans",
        font_size=10,
        line_width=1.2,
        dpi=300,
        builtin=True,
    ),
    "slides": ExportPreset(
        key="slides",
        name="",
        width_in=11.0,
        height_in=6.2,
        font_family="sans",
        font_size=13,
        line_width=1.6,
        dpi=200,
        builtin=True,
    ),
}
# 向下相容：舊程式與測試若直接查 PRESETS[key]，仍可取得 (width_in, height_in)
PRESETS: dict[str, tuple[float, float]] = {
    k: (p.width_in, p.height_in) for k, p in BUILTIN_PRESETS.items()
}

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
CIRCUIT_KEYS = ("circuit_own", "circuit_qiskit")
BASIC_KEYS = ("hist_z", "hist_x", "statevector", "bloch")
FIGURE_KEYS = (*CIRCUIT_KEYS, *BASIC_KEYS, *ADVANCED_KEYS)


def _validate_preset_numbers(
    width_in: float,
    height_in: float,
    font_family: str,
    font_size: int,
    line_width: float,
    dpi: int,
    *,
    min_dpi: int = 72,
) -> None:
    for v in (width_in, height_in, line_width):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError("Invalid numeric value in export preset")
    if not (1.5 <= float(width_in) <= 20.0 and 1.5 <= float(height_in) <= 20.0):
        raise ValueError("Preset size out of range (1.5-20.0 in)")
    if font_family not in FONT_FAMILIES:
        raise ValueError(f"Unsupported font family: {font_family}")
    if isinstance(font_size, bool) or not isinstance(font_size, int) or not (6 <= font_size <= 24):
        raise ValueError("Preset font size out of range (6-24 pt)")
    if not (0.4 <= float(line_width) <= 4.0):
        raise ValueError("Preset line width out of range (0.4-4.0 pt)")
    if isinstance(dpi, bool) or not isinstance(dpi, int) or not (min_dpi <= dpi <= 1200):
        raise ValueError(f"Preset DPI out of range ({min_dpi}-1200)")


def custom_presets_from_list(raw: object) -> list[ExportPreset]:
    """把設定檔裡的自訂預設組清單轉成 ExportPreset；格式不合法就丟 ValueError。"""
    if not isinstance(raw, list):
        raise ValueError("Custom presets must be a list")
    out: list[ExportPreset] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Each custom preset must be a dict")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Custom preset name must be non-empty")
        name = name.strip()
        if name in seen:
            continue
        seen.add(name)
        width_in = item.get("width_in")
        height_in = item.get("height_in")
        font_family = item.get("font_family", "sans")
        font_size = item.get("font_size", 10)
        line_width = item.get("line_width", 1.3)
        dpi = item.get("dpi", 200)
        _validate_preset_numbers(width_in, height_in, font_family, font_size, line_width, dpi)
        out.append(
            ExportPreset(
                key=f"{CUSTOM_PREFIX}{name}",
                name=name,
                width_in=round(float(width_in), 3),
                height_in=round(float(height_in), 3),
                font_family=str(font_family),
                font_size=int(font_size),
                line_width=round(float(line_width), 2),
                dpi=int(dpi),
                builtin=False,
            )
        )
    return out


def all_presets(ctx: AppContext) -> dict[str, ExportPreset]:
    """內建 4 組在前，接著使用者儲存的自訂預設組。"""
    presets = dict(BUILTIN_PRESETS)
    raw = ctx.settings.get("export.custom_presets")
    for p in custom_presets_from_list(raw):
        presets[p.key] = p
    return presets


def save_custom_preset(ctx: AppContext, preset: ExportPreset) -> str:
    """新增或覆寫同名自訂預設組，寫回設定檔並回傳它的 key。"""
    name = preset.name.strip()
    if not name:
        raise ValueError(ctx.tr("export.preset.empty_name"))
    _validate_preset_numbers(
        preset.width_in,
        preset.height_in,
        preset.font_family,
        preset.font_size,
        preset.line_width,
        preset.dpi,
    )
    cleaned = ExportPreset(
        key=f"{CUSTOM_PREFIX}{name}",
        name=name,
        width_in=round(float(preset.width_in), 3),
        height_in=round(float(preset.height_in), 3),
        font_family=preset.font_family,
        font_size=int(preset.font_size),
        line_width=round(float(preset.line_width), 2),
        dpi=int(preset.dpi),
        builtin=False,
    )
    existing = custom_presets_from_list(ctx.settings.get("export.custom_presets"))
    updated = [p for p in existing if p.name != name]
    updated.append(cleaned)
    ctx.settings.set("export.custom_presets", [p.to_dict() for p in updated])
    return cleaned.key


def delete_custom_preset(ctx: AppContext, key: str) -> bool:
    """刪除自訂預設組；內建預設組不可刪除，回傳 False。"""
    if key in BUILTIN_PRESETS or not key.startswith(CUSTOM_PREFIX):
        return False
    name = key[len(CUSTOM_PREFIX) :]
    existing = custom_presets_from_list(ctx.settings.get("export.custom_presets"))
    remaining = [p for p in existing if p.name != name]
    if len(remaining) == len(existing):
        return False
    ctx.settings.set("export.custom_presets", [p.to_dict() for p in remaining])
    return True


@dataclass(frozen=True)
class ExportOptions:
    figures: tuple[str, ...]
    fmt: str = "png"
    preset: str = "a4"
    dpi: int | None = None
    theme: str = "paper"  # "paper" | "follow"
    folder: Path | None = None
    overwrite: bool = False  # False：同名檔案已經存在就另存新名字（-2、-3…），不覆寫
    width_in: float | None = None
    height_in: float | None = None
    font_family: str | None = None
    font_size: int | None = None
    line_width: float | None = None


def resolve_preset(ctx: AppContext, options: ExportOptions) -> ExportPreset:
    """解析這次匯出實際套用的尺寸、字型、字級、線寬與 DPI（options 有填的欄位覆蓋預設組）。"""
    presets = all_presets(ctx)
    base = presets.get(options.preset, BUILTIN_PRESETS["a4"])
    resolved = ExportPreset(
        key=base.key,
        name=base.name,
        width_in=base.width_in if options.width_in is None else float(options.width_in),
        height_in=base.height_in if options.height_in is None else float(options.height_in),
        font_family=base.font_family if options.font_family is None else options.font_family,
        font_size=base.font_size if options.font_size is None else int(options.font_size),
        line_width=base.line_width if options.line_width is None else float(options.line_width),
        dpi=base.dpi if options.dpi is None else int(options.dpi),
        builtin=base.builtin,
    )
    _validate_preset_numbers(
        resolved.width_in,
        resolved.height_in,
        resolved.font_family,
        resolved.font_size,
        resolved.line_width,
        resolved.dpi,
        min_dpi=1,
    )
    return resolved


class StaleResultError(ValueError):
    """要匯出的圖用到「執行結果」（直方圖、含雜訊的圖），但結果已經過期（電路或設定改過）。

    直接匯出會是「目前的電路」配「上一次的結果」，兩者對不上（例如電路已經復原成 2 位元，
    直方圖還是 3 位元）。呼叫端應該請使用者先重新執行。"""


def needs_run_result(keys: tuple[str, ...]) -> bool:
    """這些圖有沒有用到「執行結果」。狀態向量、布洛赫球與理想態的圖用的是隨電路自動更新的精確態，不算。"""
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
        elif key in ("statevector", "bloch", "ket", "qsphere") or key.endswith("_ideal"):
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


def export_tokens(ctx: AppContext, theme_mode: str, *, preset: ExportPreset | None = None) -> dict:
    if theme_mode == "follow":
        theme = ctx.services.get("theme")
        tokens = dict(theme.tokens) if theme is not None and theme.tokens else None
    else:
        tokens = None
    if tokens is None:
        # 紙本主題：白底、黑字、無半透明。不管介面是什麼主題，匯出的圖都適合列印
        paper = BUILTIN_THEMES["paper"]
        tokens = build_tokens(
            paper.mode, DEFAULT_ACCENT, contrast=paper.contrast, surface=paper.surface
        )
        if ctx.settings.get("appearance.phase_colors") == "fixed":  # 匯出的圖也照「相位配色」設定
            tokens["color.phase0"] = FIXED_PHASE0
    if preset is not None:
        tokens["export.font_family"] = preset.font_family
        tokens["export.font_size"] = preset.font_size
        tokens["export.line_width"] = preset.line_width
    return tokens


def _painter_for(device: QPaintDevice, path: Path) -> QPainter:
    """SVG、PDF 是開始畫的時候才開檔，打不開（例如 PDF 正被別的程式開著）也不會丟錯誤，要自己檢查。"""
    painter = QPainter(device)
    if not painter.isActive():
        raise OSError(lmsg("gui.export.01", path=path))
    return painter


def render_circuit_own(
    ctx: AppContext,
    tokens: dict,
    path: Path,
    dpi: int,
    *,
    preset: ExportPreset | None = None,
) -> None:
    """用本程式的樣式畫電路圖，輸出 PNG、SVG 或 PDF；寬度對齊預設組 width_in，高度依電路自然比例縮放。"""
    scene = CircuitScene()
    scene.populate(ctx.document.model, tokens, set())  # 匯出不要選取框，也不要提示文字
    rect = scene.sceneRect()
    aspect = rect.height() / rect.width() if rect.width() > 0 else 0.5
    width_in = preset.width_in if preset is not None else rect.width() / 96.0
    height_in = max(0.5, width_in * aspect)

    suffix = path.suffix.lower()
    path.parent.mkdir(parents=True, exist_ok=True)
    if suffix == ".png":
        px_w = max(1, round(width_in * dpi))
        px_h = max(1, round(height_in * dpi))
        image = QImage(px_w, px_h, QImage.Format.Format_ARGB32)
        image.fill(QColor(tokens["color.card"]))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scene.render(painter, QRectF(image.rect()), rect)
        painter.end()
        dpm = round(dpi / 0.0254)
        image.setDotsPerMeterX(dpm)
        image.setDotsPerMeterY(dpm)
        if not image.save(str(path)):
            raise OSError(lmsg("gui.export.01", path=path))
    elif suffix == ".svg":
        svg_dpi = 96
        gen = QSvgGenerator()
        gen.setFileName(str(path))
        gen.setResolution(svg_dpi)
        gen.setSize(QSize(max(1, round(width_in * svg_dpi)), max(1, round(height_in * svg_dpi))))
        gen.setViewBox(QRectF(0, 0, rect.width(), rect.height()))  # 場景的左緣可能是負的
        painter = _painter_for(gen, path)
        scene.render(painter, QRectF(0, 0, rect.width(), rect.height()), rect)
        painter.end()
    elif suffix == ".pdf":
        writer = QPdfWriter(str(path))
        writer.setResolution(dpi)
        writer.setPageSize(
            QPageSize(
                QSizeF(width_in * 25.4, height_in * 25.4),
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


def render_circuit_qiskit(
    ctx: AppContext,
    path: Path,
    dpi: int,
    *,
    preset: ExportPreset | None = None,
    tokens: dict | None = None,
) -> None:
    """Qiskit 原生的 draw("mpl") 樣式，套用匯出預設組的寬度、字型、字級與線寬。"""
    import matplotlib
    import matplotlib.pyplot as plt

    eff = preset or BUILTIN_PRESETS["a4"]
    rc = mpl_rc(tokens) if tokens is not None else {}
    with matplotlib.rc_context(rc):
        fig = to_qiskit(ctx.document.model).draw(
            "mpl",
            style={
                "fontsize": eff.font_size,
                "subfontsize": max(6, eff.font_size - 2),
                "dpi": dpi,
            },
        )
    try:
        orig_w, orig_h = fig.get_size_inches()
        aspect = orig_h / orig_w if orig_w > 0 else 0.5
        fig.set_size_inches(eff.width_in, max(0.8, eff.width_in * aspect))
        apply_export_style(
            fig,
            font_family=eff.font_family,
            font_size=eff.font_size,
            line_width=eff.line_width,
        )
        save_figure(fig, path, dpi, tokens=tokens)
    finally:
        plt.close(fig)


def bloch_for_export(
    ctx: AppContext,
    tokens: dict,
    size: tuple[float, float],
    preset: ExportPreset,
):
    """建立供匯出的布洛赫球 Figure，套用預設組尺寸、字型、字級、線寬與使用者顯示偏好。"""
    vec = ctx.results.statevector
    if vec is None:
        raise ValueError(ctx.tr("export.need_result"))
    vectors = bloch_vectors(vec)
    tr = ctx.tr
    labels = {
        key: tr(f"results.bloch.{key}") for key in ("qubit", "radius", "theta", "phi", "undefined")
    }
    s = ctx.settings
    opts = BlochOptions(**{name: bool(s.get(f"bloch.show_{name}")) for name in BLOCH_TOGGLES})
    fig = bloch_figure(
        vectors,
        tokens,
        size=size,
        labels=labels,
        options=opts,
        exact_size=True,
    )
    apply_export_style(
        fig,
        font_family=preset.font_family,
        font_size=preset.font_size,
        line_width=preset.line_width,
    )
    bloch_relayout(fig)
    return fig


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
    preset = resolve_preset(ctx, options)
    tokens = export_tokens(ctx, options.theme, preset=preset)
    size = (preset.width_in, preset.height_in)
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
            render_circuit_own(ctx, tokens, path, preset.dpi, preset=preset)
        elif key == "circuit_qiskit":
            render_circuit_qiskit(ctx, path, preset.dpi, preset=preset, tokens=tokens)
        elif key in ("hist_z", "hist_x"):
            basis = key[-1].upper()
            if result is None or basis not in result.bases:
                raise ValueError(ctx.tr("export.need_result"))
            fig = histogram_for(ctx, result, basis, mode, tokens, size=size)
            apply_export_style(
                fig,
                font_family=preset.font_family,
                font_size=preset.font_size,
                line_width=preset.line_width,
            )
            save_figure(fig, path, preset.dpi, tokens=tokens)
        elif key == "statevector":
            vec = ctx.results.statevector
            if vec is None:
                raise ValueError(ctx.tr("export.need_result"))
            fig = statevector_for(ctx, vec, tokens, size=size)
            apply_export_style(
                fig,
                font_family=preset.font_family,
                font_size=preset.font_size,
                line_width=preset.line_width,
            )
            save_figure(fig, path, preset.dpi, tokens=tokens)
        elif key == "bloch":
            fig = bloch_for_export(ctx, tokens, size, preset)
            save_figure(fig, path, preset.dpi, tokens=tokens)
        elif key in ADVANCED_KEYS:
            fig = advanced_figure(ctx, key, tokens, size)
            apply_export_style(
                fig,
                font_family=preset.font_family,
                font_size=preset.font_size,
                line_width=preset.line_width,
            )
            save_figure(fig, path, preset.dpi, tokens=tokens)
        else:
            raise ValueError(lmsg("gui.export.04", key=key))
        written.append(path)
    if progress is not None:
        progress(total, total)
    return written
