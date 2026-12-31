"""匯出圖片：電路圖（本程式樣式與 Qiskit 原生樣式）、直方圖、狀態向量、布洛赫球與進階圖表。

預設用「紙本」主題（白底），不管介面是深是淺，匯出的圖都適合列印與論文排版。
"""

from __future__ import annotations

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
from qcs.core.viz.figures import MAX_BLOCH_SPHERES
from qcs.core.viz.quantum_plots import (
    CITY_MAX_QUBITS,
    HINTON_MAX_QUBITS,
    PAULIVEC_MAX_QUBITS,
    QSPHERE_MAX_QUBITS,
    UNITARY_MAX_QUBITS,
    require_qubits,
)
from qcs.gui.canvas.scene import CircuitScene
from qcs.gui.panels.results import (
    BLOCH_TOGGLES,
    default_histogram_mode,
    histogram_for,
    statevector_for,
)
from qcs.gui.pyplot_figure import close_figure

FORMATS = ("png", "svg", "pdf")

from qcs.app.export_presets import (  # noqa: E402
    BUILTIN_PRESETS as BUILTIN_PRESETS,
)
from qcs.app.export_presets import (  # noqa: E402
    CUSTOM_PREFIX as CUSTOM_PREFIX,
)
from qcs.app.export_presets import (  # noqa: E402
    FONT_FAMILIES as FONT_FAMILIES,
)
from qcs.app.export_presets import (  # noqa: E402
    PRESETS as PRESETS,
)
from qcs.app.export_presets import (  # noqa: E402
    ExportPreset as ExportPreset,
)
from qcs.app.export_presets import (  # noqa: E402
    custom_presets_from_list as custom_presets_from_list,
)
from qcs.app.export_presets import (  # noqa: E402
    validate_preset_numbers as validate_preset_numbers,
)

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
    validate_preset_numbers(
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
    validate_preset_numbers(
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


QUBIT_LIMITS = {  # 圖的種類 → 最多幾個量子位元
    "unitary": UNITARY_MAX_QUBITS,
    "qsphere": QSPHERE_MAX_QUBITS,
    "city": CITY_MAX_QUBITS,
    "hinton": HINTON_MAX_QUBITS,
    "paulivec": PAULIVEC_MAX_QUBITS,
}


def _bloch_title(ctx: AppContext, total: int) -> str:
    """球畫不下時在圖上註明，看圖的人才知道後面的量子位元沒畫出來。"""
    if total <= MAX_BLOCH_SPHERES:
        return ""
    return ctx.tr("export.bloch_truncated", shown=MAX_BLOCH_SPHERES, total=total)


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
    model = ctx.document.model
    blocker = model.state_blocker()
    # 位元數上限與「這種電路畫不出來」要在寫第一張之前擋下，不然會留下半批檔案
    for key in keys:
        if key not in FIGURE_KEYS:
            raise ValueError(lmsg("gui.export.04", key=key))
        kind = key.partition("_")[0]
        if kind in QUBIT_LIMITS:
            require_qubits(model.num_qubits, QUBIT_LIMITS[kind], ctx.tr(f"export.{key}"))
        if blocker is not None:
            if key == "unitary":
                raise ValueError(lmsg("core.sim.channel.03"))
            if key in ("statevector", "bloch", "ket", "qsphere") or key.endswith("_ideal"):
                raise ValueError(ctx.tr("export.no_single_state"))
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
    """用本程式的樣式畫電路圖，輸出 PNG、SVG 或 PDF；等比例縮放到不超過預設組的寬與高。"""
    scene = CircuitScene()
    scene.populate(ctx.document.model, tokens, set())  # 匯出不要選取框，也不要提示文字
    rect = scene.sceneRect()
    aspect = rect.height() / rect.width() if rect.width() > 0 else 0.5
    width_in = preset.width_in if preset is not None else rect.width() / 96.0
    height_in = max(0.5, width_in * aspect)
    if preset is not None and height_in > preset.height_in:  # 位元多、電路淺：改由高度決定大小
        width_in, height_in = width_in * preset.height_in / height_in, preset.height_in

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


def _save_with_tokens(fig, path: Path, dpi: int, tokens: dict | None) -> None:
    """套用匯出字型／樣式 rcParams 後呼叫 save_figure（維持 3 參數介面相容於現有測試 mock）。"""
    import matplotlib

    if tokens is None:
        save_figure(fig, path, dpi)
    else:
        with matplotlib.rc_context(mpl_rc(tokens)):
            save_figure(fig, path, dpi)


def render_circuit_qiskit(
    ctx: AppContext,
    path: Path,
    dpi: int,
    *,
    preset: ExportPreset | None = None,
    tokens: dict | None = None,
) -> None:
    """Qiskit 原生的 draw("mpl") 樣式，等比例縮放到不超過預設組的寬與高，並套用字型、字級與線寬。"""
    import matplotlib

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
        scale = min(eff.width_in / orig_w, eff.height_in / orig_h)
        fig.set_size_inches(orig_w * scale, orig_h * scale)
        apply_export_style(
            fig,
            font_family=eff.font_family,
            font_size=eff.font_size,
            line_width=eff.line_width,
        )
        _save_with_tokens(fig, path, dpi, tokens)
    finally:
        close_figure(fig)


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
        title=_bloch_title(ctx, len(vectors)),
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
        fig = plots.ket_figure(state, tokens, size=(size[0], size[1] * 0.55))
        plots.add_order_note(fig, tokens, x=plots.KET_LEFT)
        return fig
    if kind == "qsphere":
        fig = plots.qsphere_figure(state, tokens, size=size, title=title)
        plots.add_order_note(fig, tokens)
        return fig
    if kind == "city":
        fig = plots.density_city_figure(state, tokens, size=size, title=title, fit_labels=True)
        plots.add_order_note(fig, tokens)
        return fig
    builder = {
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
    try:  # 名稱不合法、同名的是檔案、沒有權限：原始的系統訊息（[WinError 123]）看不懂
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(ctx.tr("export.bad_folder", path=str(folder))) from exc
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
            _save_with_tokens(fig, path, preset.dpi, tokens)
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
            _save_with_tokens(fig, path, preset.dpi, tokens)
        elif key == "bloch":
            fig = bloch_for_export(ctx, tokens, size, preset)
            _save_with_tokens(fig, path, preset.dpi, tokens)
        elif key in ADVANCED_KEYS:
            fig = advanced_figure(ctx, key, tokens, size)
            apply_export_style(
                fig,
                font_family=preset.font_family,
                font_size=preset.font_size,
                line_width=preset.line_width,
            )
            _save_with_tokens(fig, path, preset.dpi, tokens)
        else:
            raise ValueError(lmsg("gui.export.04", key=key))
        written.append(path)
    if progress is not None:
        progress(total, total)
    return written
