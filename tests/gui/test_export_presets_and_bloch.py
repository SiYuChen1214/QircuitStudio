"""階段 13：論文等級圖表匯出預設組（含自訂儲存）、電路圖套用與布洛赫球匯出。"""

from __future__ import annotations

import re
import warnings
from pathlib import Path

import pytest
from matplotlib import font_manager
from PySide6.QtGui import QImage

from qcs.app.edits import AddOperation
from qcs.core.viz.figures import CJK_FONTS
from qcs.gui.dialogs.export_dialog import ExportDialog
from qcs.gui.export import (
    BUILTIN_PRESETS,
    FIGURE_KEYS,
    ExportOptions,
    ExportPreset,
    all_presets,
    delete_custom_preset,
    export_figures,
    needs_run_result,
    save_custom_preset,
)

pytestmark = pytest.mark.gui


def _svg_width_in(path: Path) -> float:
    """讀回 SVG 根元素的寬度並換算成吋（支援 pt / mm / in / px）。"""
    text = path.read_text(encoding="utf-8")
    m = re.search(r'<svg[^>]*\bwidth="([0-9.]+)(pt|mm|in|px)?"', text)
    assert m is not None, f"SVG width not found in {path.name}"
    val, unit = float(m.group(1)), m.group(2) or "px"
    if unit == "pt":
        return val / 72.0
    if unit == "mm":
        return val / 25.4
    if unit == "in":
        return val
    return val / 96.0


def _pdf_width_in(path: Path) -> float:
    """讀回 PDF MediaBox 的頁面寬度並換算成吋（1 pt = 1/72 in）。"""
    raw = path.read_bytes()
    m = re.search(rb"/MediaBox\s*\[\s*([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s*\]", raw)
    assert m is not None, f"PDF MediaBox not found in {path.name}"
    return (float(m.group(3)) - float(m.group(1))) / 72.0


def test_builtin_journal_presets_match_official_spec(gui) -> None:
    single = BUILTIN_PRESETS["journal_single"]
    assert (single.width_in, single.height_in) == (3.375, 2.4)
    assert (single.font_family, single.font_size, single.line_width, single.dpi) == (
        "sans",
        8,
        0.8,
        600,
    )

    double = BUILTIN_PRESETS["journal_double"]
    assert (double.width_in, double.height_in) == (7.0, 3.5)
    assert (double.font_family, double.font_size, double.line_width, double.dpi) == (
        "sans",
        9,
        1.0,
        600,
    )


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_export_i18n_keys_complete_for_presets_and_bloch(gui, lang: str) -> None:
    gui.ctx.catalog.load(lang)
    assert "bloch" in FIGURE_KEYS
    for key in FIGURE_KEYS:
        assert gui.ctx.tr(f"export.{key}") != f"export.{key}", (lang, key)
    for key in BUILTIN_PRESETS:
        assert gui.ctx.tr(f"export.preset.{key}") != f"export.preset.{key}", (lang, key)
    for key in (
        "export.group.circuit",
        "export.group.basic",
        "export.group.advanced",
        "export.select_all",
        "export.select_none",
        "export.preset.save",
        "export.preset.delete",
        "export.size",
        "export.font_family",
        "export.font.sans",
        "export.font.serif",
        "export.font.mono",
        "export.font_size",
        "export.line_width",
    ):
        assert gui.ctx.tr(key) != key, (lang, key)


def test_custom_preset_save_overwrite_persist_and_delete(gui) -> None:
    ctx = gui.ctx
    # 內建預設組不可刪除
    assert not delete_custom_preset(ctx, "journal_single")

    key = save_custom_preset(
        ctx,
        ExportPreset(
            key="",
            name="Nature Single",
            width_in=3.504,
            height_in=2.6,
            font_family="serif",
            font_size=8,
            line_width=0.9,
            dpi=300,
        ),
    )
    assert key in all_presets(ctx)
    assert all_presets(ctx)[key].width_in == pytest.approx(3.504)
    assert all_presets(ctx)[key].font_family == "serif"

    # 同名覆寫
    save_custom_preset(
        ctx,
        ExportPreset(
            key="",
            name="Nature Single",
            width_in=3.5,
            height_in=2.4,
            font_family="mono",
            font_size=9,
            line_width=1.1,
            dpi=600,
        ),
    )
    updated = all_presets(ctx)[key]
    assert (updated.width_in, updated.font_family, updated.dpi) == (3.5, "mono", 600)

    # 對話框能載入、切換並刪除自訂預設組
    dialog = ExportDialog(ctx, gui.window)
    idx = dialog.preset.findData(key)
    assert idx >= 0
    dialog.preset.setCurrentIndex(idx)
    assert dialog.width_spin.value() == pytest.approx(3.5)
    assert dialog.font_family.currentData() == "mono"
    assert dialog.dpi.value() == 600
    assert dialog.delete_preset_btn.isEnabled()

    assert dialog.delete_selected_preset()
    assert key not in all_presets(ctx)
    assert not dialog.delete_preset_btn.isEnabled()


def test_dialog_preset_switch_and_toggle_all(gui) -> None:
    dialog = ExportDialog(gui.ctx, gui.window)
    idx = dialog.preset.findData("journal_single")
    dialog.preset.setCurrentIndex(idx)
    assert dialog.width_spin.value() == pytest.approx(3.375)
    assert dialog.height_spin.value() == pytest.approx(2.4)
    assert dialog.font_size.value() == 8
    assert dialog.line_width.value() == pytest.approx(0.8)
    assert dialog.dpi.value() == 600
    assert not dialog.delete_preset_btn.isEnabled()

    # 全選與全不選切換
    dialog._toggle_all_figures()
    assert all(box.isChecked() for box in dialog.checks.values())
    dialog._toggle_all_figures()
    assert not any(box.isChecked() for box in dialog.checks.values())


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_circuit_own_applies_the_preset_width(gui, tmp_path, fmt: str) -> None:
    """Qiskit 樣式改為同時不超過寬與高，尺寸在 test_export_text_fits.py 檢查。"""
    gui.ctx.run_command("template.load.bell.phi_plus")
    for preset_key, expected_w in (("journal_single", 3.375), ("journal_double", 7.0)):
        out = tmp_path / f"{preset_key}_{fmt}"
        written = export_figures(
            gui.ctx,
            ExportOptions(
                ("circuit_own",),
                fmt=fmt,
                preset=preset_key,
                dpi=100,
                folder=out,
            ),
        )
        for path in written:
            assert path.stat().st_size > 500
            if fmt == "png":
                img = QImage(str(path))
                assert img.width() / 100.0 == pytest.approx(expected_w, rel=0.03)
            elif fmt == "svg":
                assert _svg_width_in(path) == pytest.approx(expected_w, rel=0.03)
            else:
                assert _pdf_width_in(path) == pytest.approx(expected_w, rel=0.03)


def test_svg_readback_verifies_preset_font_family(gui, tmp_path, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision,
        timeout=30000,
    )
    serif_svg = export_figures(
        gui.ctx,
        ExportOptions(
            ("statevector",),
            fmt="svg",
            preset="journal_single",
            font_family="serif",
            folder=tmp_path / "serif",
        ),
    )[0]
    text = serif_svg.read_text(encoding="utf-8")
    assert _svg_width_in(serif_svg) == pytest.approx(3.375, rel=0.03)
    assert "DejaVu Serif" in text or "serif" in text.lower()


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
@pytest.mark.parametrize("family", ["serif", "mono"])
def test_chinese_text_survives_serif_and_mono_export(
    gui, tmp_path, qtbot, caplog, family: str, fmt: str
) -> None:
    """襯線與等寬字型沒有中文字，要逐字換用中文字型，否則標題和圖例會變成方框。"""
    installed = {font.name for font in font_manager.fontManager.ttflist}
    if not installed & (set(CJK_FONTS) - {"DejaVu Sans"}):
        pytest.skip("這台電腦沒有中文字型")
    gui.ctx.catalog.load("zh_TW")
    gui.ctx.run_command("template.load.bell.phi_plus")
    gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.result_state() == "valid", timeout=60000)
    # 精確狀態另外在背景計算，可能比計數晚到
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=30000
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        written = export_figures(
            gui.ctx,
            ExportOptions(
                ("hist_z", "statevector", "bloch"),
                fmt=fmt,
                preset="journal_double",
                dpi=100,
                font_family=family,
                folder=tmp_path,
            ),
        )
    assert len(written) == 3
    assert [str(w.message) for w in caught if "missing from font" in str(w.message)] == []
    assert "does not have a glyph" not in caplog.text  # 中文和數學式混排的標籤
    if fmt == "svg":  # 在別台電腦開啟時，最後還有通用字型可以用
        text = written[0].read_text(encoding="utf-8")
        assert re.search(r"[\u4e00-\u9fff]", text)
        assert {"serif": "serif", "mono": "monospace"}[family] in text


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_bloch_exports_in_all_formats_with_exact_preset_size(
    gui, tmp_path, qtbot, fmt: str
) -> None:
    assert not needs_run_result(("bloch",))
    gui.ctx.run_command("template.load.bell.phi_plus")
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision,
        timeout=30000,
    )
    path = export_figures(
        gui.ctx,
        ExportOptions(
            ("bloch",),
            fmt=fmt,
            preset="journal_single",
            dpi=100,
            theme="paper",
            folder=tmp_path,
        ),
    )[0]
    assert path.name == f"bloch.{fmt}"
    assert path.stat().st_size > 1000
    if fmt == "png":
        img = QImage(str(path))
        assert img.width() / 100.0 == pytest.approx(3.375, rel=0.03)
        assert img.height() / 100.0 == pytest.approx(2.4, rel=0.03)
        assert img.pixelColor(2, 2).lightness() > 200  # 紙本白底
    elif fmt == "svg":
        assert _svg_width_in(path) == pytest.approx(3.375, rel=0.03)
    else:
        assert _pdf_width_in(path) == pytest.approx(3.375, rel=0.03)


def test_bloch_export_guards_pending_statevector(gui, tmp_path, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision,
        timeout=30000,
    )
    gui.ctx.document.execute(AddOperation("x", (0,)))
    assert gui.ctx.results.statevector_revision != gui.ctx.document.revision
    with pytest.raises(ValueError, match="更新"):
        export_figures(gui.ctx, ExportOptions(("bloch",), dpi=80, folder=tmp_path))
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize("key", list(BUILTIN_PRESETS))
def test_dialog_opens_with_the_dpi_of_the_preset(gui, key: str) -> None:
    """沒改過「匯出解析度」時，開啟視窗就用預設組的 DPI（以前一律是 200）。"""
    gui.ctx.settings.set("export.preset", key)
    dialog = ExportDialog(gui.ctx, gui.window)
    assert dialog.preset.currentData() == key
    assert dialog.dpi.value() == BUILTIN_PRESETS[key].dpi


@pytest.mark.parametrize("dpi", [150, 200])
def test_dialog_keeps_the_dpi_the_user_chose(gui, dpi: int) -> None:
    """自己改過的 DPI 優先，剛好等於原始預設值 200 也一樣；還原預設後回到預設組的值。"""
    settings = gui.ctx.settings
    settings.set("export.preset", "journal_single")
    settings.set("export.dpi", 150)
    settings.set("export.dpi", dpi)
    dialog = ExportDialog(gui.ctx, gui.window)
    assert dialog.dpi.value() == dpi

    dialog.preset.setCurrentIndex(dialog.preset.findData("a4"))
    assert dialog.dpi.value() == 300  # 在視窗裡換預設組，仍帶入該組的 DPI

    settings.reset("export.dpi")
    assert ExportDialog(gui.ctx, gui.window).dpi.value() == 600


def test_exported_png_uses_the_dpi_shown_when_the_dialog_opens(gui, tmp_path: Path) -> None:
    gui.ctx.settings.set("export.preset", "journal_single")
    dialog = ExportDialog(gui.ctx, gui.window)
    dialog.folder.setText(str(tmp_path))
    for key, box in dialog.checks.items():
        box.setChecked(key == "circuit_own")  # 不用等模擬結果
    dialog.do_export()
    (png,) = tmp_path.glob("*.png")
    assert QImage(str(png)).width() == pytest.approx(3.375 * 600, abs=2)
