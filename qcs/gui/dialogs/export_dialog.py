"""匯出圖片對話框。預設值來自設定（export.*），預設存到程式資料夾旁的 output\。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.gui.export import (
    ADVANCED_KEYS,
    BASIC_KEYS,
    BUILTIN_PRESETS,
    CIRCUIT_KEYS,
    FONT_FAMILIES,
    FORMATS,
    ExportOptions,
    ExportPreset,
    StaleResultError,
    all_presets,
    delete_custom_preset,
    export_figures,
    save_custom_preset,
)
from qcs.gui.metrics import space
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.progress_ring import ProgressRing
from qcs.gui.widgets.strict_spin import StrictDoubleSpinBox, StrictSpinBox

CROWDED_PT_PER_INCH = 4.5  # 圖的短邊每一吋放得下幾點的字級（內建預設組都在這以下）


class ExportDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("ExportDialog")
        self.setWindowTitle(ctx.tr("export.title"))
        self.written: list[Path] = []
        self._destination_folder: Path | None = None
        self._exporting = False
        s = ctx.settings

        root = QVBoxLayout(self)
        root.setSpacing(space(ctx, 2.5))

        # ── 上半部：左欄圖表清單（可捲動）＋右欄匯出設定表單 ─────────
        top = QHBoxLayout()
        top.setSpacing(space(ctx, 4))

        # 左欄：要匯出的圖（分 3 組）
        left_col = QVBoxLayout()
        left_col.setSpacing(space(ctx, 1.5))
        left_head = QHBoxLayout()
        left_head.setSpacing(space(ctx, 2))
        left_head.addWidget(QLabel(ctx.tr("export.what")), 1)
        self.toggle_all_btn = QPushButton(ctx.tr("export.select_all"))
        self.toggle_all_btn.setObjectName("ExportToggleAll")
        self.toggle_all_btn.clicked.connect(self._toggle_all_figures)
        left_head.addWidget(self.toggle_all_btn)
        left_col.addLayout(left_head)

        list_container = QWidget()
        list_layout = QVBoxLayout(list_container)
        list_layout.setContentsMargins(0, 0, space(ctx, 1.5), 0)
        list_layout.setSpacing(space(ctx, 1))
        self.checks: dict[str, QCheckBox] = {}
        groups = (
            ("export.group.circuit", CIRCUIT_KEYS),
            ("export.group.basic", BASIC_KEYS),
            ("export.group.advanced", ADVANCED_KEYS),
        )
        for idx, (group_key, keys) in enumerate(groups):
            if idx > 0:
                list_layout.addSpacing(space(ctx, 1.5))
            heading = QLabel(ctx.tr(group_key))
            heading.setProperty("qcsRole", "muted")
            list_layout.addWidget(heading)
            for key in keys:
                box = QCheckBox(ctx.tr(f"export.{key}"))
                box.setObjectName(f"Export_{key}")
                box.setChecked(key in ("circuit_own", "hist_z", "hist_x"))  # 報告需要的三張圖
                box.toggled.connect(self._sync_toggle_button)
                self.checks[key] = box
                list_layout.addWidget(box)
        list_layout.addStretch(1)

        self.figures_scroll = QScrollArea()
        self.figures_scroll.setObjectName("ExportFiguresScroll")
        self.figures_scroll.setWidgetResizable(True)
        self.figures_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.figures_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.figures_scroll.setWidget(list_container)
        left_col.addWidget(self.figures_scroll, 1)
        top.addLayout(left_col, 44)

        # 右欄：匯出設定表單（短欄位併排，確保 1280×720 不爆版）
        form = QFormLayout()
        form.setSpacing(space(ctx, 2))

        self.preset = QComboBox()
        self.preset.setObjectName("ExportPreset")
        self.save_preset_btn = QPushButton(ctx.tr("export.preset.save"))
        self.save_preset_btn.setObjectName("ExportSavePreset")
        self.save_preset_btn.clicked.connect(lambda: self.save_current_preset())
        self.delete_preset_btn = QPushButton(ctx.tr("export.preset.delete"))
        self.delete_preset_btn.setObjectName("ExportDeletePreset")
        self.delete_preset_btn.clicked.connect(lambda: self.delete_selected_preset())
        preset_row = QHBoxLayout()
        preset_row.setSpacing(space(ctx, 1.5))
        preset_row.addWidget(self.preset, 1)
        preset_row.addWidget(self.save_preset_btn)
        preset_row.addWidget(self.delete_preset_btn)
        form.addRow(ctx.tr("export.preset"), preset_row)

        self.width_spin = StrictDoubleSpinBox()
        self.width_spin.setObjectName("ExportWidth")
        self.width_spin.setRange(1.5, 20.0)
        self.width_spin.setDecimals(3)
        self.width_spin.setSingleStep(0.125)
        self.height_spin = StrictDoubleSpinBox()
        self.height_spin.setObjectName("ExportHeight")
        self.height_spin.setRange(1.5, 20.0)
        self.height_spin.setDecimals(3)
        self.height_spin.setSingleStep(0.125)
        size_row = QHBoxLayout()
        size_row.setSpacing(space(ctx, 1.5))
        size_row.addWidget(QLabel(ctx.tr("export.width")))
        size_row.addWidget(self.width_spin, 1)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(QLabel(ctx.tr("export.height")))
        size_row.addWidget(self.height_spin, 1)
        size_row.addWidget(QLabel(ctx.tr("export.unit.in")))
        form.addRow(ctx.tr("export.size"), size_row)

        self.font_family = QComboBox()
        self.font_family.setObjectName("ExportFontFamily")
        for fam in FONT_FAMILIES:
            self.font_family.addItem(ctx.tr(f"export.font.{fam}"), fam)
        self.font_size = StrictSpinBox()
        self.font_size.setObjectName("ExportFontSize")
        self.font_size.setRange(6, 24)
        self.font_size.setSuffix(" pt")
        font_row = QHBoxLayout()
        font_row.setSpacing(space(ctx, 1.5))
        font_row.addWidget(self.font_family, 1)
        font_row.addWidget(QLabel(ctx.tr("export.font_size")))
        font_row.addWidget(self.font_size)
        form.addRow(ctx.tr("export.font_family"), font_row)

        self.line_width = StrictDoubleSpinBox()
        self.line_width.setObjectName("ExportLineWidth")
        self.line_width.setRange(0.4, 4.0)
        self.line_width.setDecimals(1)
        self.line_width.setSingleStep(0.1)
        self.line_width.setSuffix(" pt")
        self.dpi = StrictSpinBox()
        self.dpi.setObjectName("ExportDpi")
        self.dpi.setRange(72, 1200)
        line_row = QHBoxLayout()
        line_row.setSpacing(space(ctx, 1.5))
        line_row.addWidget(self.line_width, 1)
        line_row.addWidget(QLabel(ctx.tr("export.dpi")))
        line_row.addWidget(self.dpi)
        form.addRow(ctx.tr("export.line_width"), line_row)

        self.fmt = QComboBox()
        self.fmt.setObjectName("ExportFormat")
        self.fmt.addItems([f.upper() for f in FORMATS])
        self.theme = QComboBox()
        self.theme.setObjectName("ExportTheme")
        self.theme.addItem(ctx.tr("export.theme.paper"), "paper")
        self.theme.addItem(ctx.tr("export.theme.follow"), "follow")
        self.theme.setCurrentIndex(0 if s.get("export.theme") == "paper" else 1)
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(space(ctx, 1.5))
        fmt_row.addWidget(self.fmt, 1)
        fmt_row.addWidget(QLabel(ctx.tr("export.theme")))
        fmt_row.addWidget(self.theme, 1)
        form.addRow(ctx.tr("export.format"), fmt_row)

        right_col = QVBoxLayout()
        right_col.addLayout(form)
        right_col.addStretch(1)
        top.addLayout(right_col, 56)
        root.addLayout(top, 1)

        # ── 底部通欄（固定在視窗底部、不捲動） ────────────────────────
        self.folder = QLineEdit(str(ctx.export_start_dir()))
        self.folder.setObjectName("ExportFolder")
        choose = QPushButton(ctx.tr("export.choose_folder"))
        choose.clicked.connect(self._choose_folder)
        folder_row = QHBoxLayout()
        folder_row.setSpacing(space(ctx, 1.5))
        folder_row.addWidget(QLabel(ctx.tr("export.folder")))
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(choose)
        root.addLayout(folder_row)

        # 完整路徑：欄位放不下時看不到資料夾在哪，另外寫成一行（可以選取、複製）
        self.destination = QLabel("")
        self.destination.setObjectName("ExportDestination")
        self.destination.setProperty("qcsRole", "muted")
        self.destination.setWordWrap(True)
        self.destination.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.destination)

        self.crowded = QLabel(ctx.tr("export.crowded"))
        self.crowded.setObjectName("ExportCrowded")
        self.crowded.setProperty("qcsRole", "muted")
        self.crowded.setWordWrap(True)
        root.addWidget(self.crowded)

        # 同名檔案預設另存（-2、-3…）：直接覆寫會把上一批圖蓋掉，而且一旦蓋掉就回不來
        self.overwrite = QCheckBox(ctx.tr("export.overwrite"))
        self.overwrite.setObjectName("ExportOverwrite")
        root.addWidget(self.overwrite)

        self.message = QLabel("")
        self.message.setProperty("qcsRole", "muted")
        self.message.setWordWrap(True)
        root.addWidget(self.message)

        # 結果過期時才出現：先重新執行（電路與結果對得上），跑完自動接著匯出
        self.rerun = QPushButton(ctx.tr("export.rerun"))
        self.rerun.setObjectName("ExportRerun")
        self.rerun.setVisible(False)
        self.rerun.clicked.connect(self.rerun_and_export)
        root.addWidget(self.rerun)
        self._stop_waiting = None
        self._seen_running = False

        self.go = QPushButton(ctx.tr("export.go"))
        self.go.setObjectName("ExportGo")
        self.go.setProperty("qcsVariant", "primary")
        self.go.clicked.connect(self.do_export)
        # 匯出的進度環：一張一張做，做完幾張就填幾分之幾（只在匯出時出現）
        self.ring = ProgressRing(ctx)
        self.ring.setObjectName("ExportRing")
        self.ring.hide()
        go_row = QHBoxLayout()
        go_row.setSpacing(space(ctx, 2))
        go_row.addWidget(self.go, 1)
        go_row.addWidget(self.ring)
        root.addLayout(go_row)

        for spin in (self.width_spin, self.height_spin, self.font_size):
            spin.valueChanged.connect(self._check_crowding)
        self.folder.textChanged.connect(self._show_destination)
        self._show_destination()
        self.preset.currentIndexChanged.connect(self._on_preset_changed)
        self._reload_presets(select_key=str(s.get("export.preset")))
        # 使用者在設定頁改過 DPI 才優先；沒改過就用預設組的，不能讓設定的原始預設值蓋掉
        if s.is_customized("export.dpi"):
            self.dpi.setValue(int(s.get("export.dpi")))
        self._sync_toggle_button()
        self._check_crowding()

    def _check_crowding(self) -> None:
        """字級相對於圖的短邊太大時，提醒文字可能重疊（不擋匯出）。"""
        short = min(self.width_spin.value(), self.height_spin.value())
        self.crowded.setVisible(self.font_size.value() > short * CROWDED_PT_PER_INCH)

    def _reload_presets(self, select_key: str | None = None) -> None:
        presets = all_presets(self.ctx)
        self.preset.blockSignals(True)
        self.preset.clear()
        for key, item in presets.items():
            label = self.ctx.tr(f"export.preset.{key}") if item.builtin else item.name
            self.preset.addItem(label, key)
        idx = self.preset.findData(select_key) if select_key else -1
        if idx < 0:
            idx = self.preset.findData("a4")
        self.preset.setCurrentIndex(max(0, idx))
        self.preset.blockSignals(False)
        self._on_preset_changed()

    def _on_preset_changed(self) -> None:
        key = self.preset.currentData()
        presets = all_presets(self.ctx)
        item = presets.get(key, BUILTIN_PRESETS["a4"])
        self.width_spin.setValue(item.width_in)
        self.height_spin.setValue(item.height_in)
        fam_idx = self.font_family.findData(item.font_family)
        if fam_idx >= 0:
            self.font_family.setCurrentIndex(fam_idx)
        self.font_size.setValue(item.font_size)
        self.line_width.setValue(item.line_width)
        self.dpi.setValue(item.dpi)
        self.delete_preset_btn.setEnabled(not item.builtin)

    def _prompt_preset_name(self) -> str | None:
        name, ok = QInputDialog.getText(
            self,
            self.ctx.tr("export.preset.save_title"),
            self.ctx.tr("export.preset.save_prompt"),
        )
        return name.strip() if ok else None

    def save_current_preset(self, name: str | None = None) -> str | None:
        chosen = self._prompt_preset_name() if name is None else name.strip()
        if chosen is None:
            return None
        if not chosen:
            self.message.setText(self.ctx.tr("export.preset.empty_name"))
            return None
        preset = ExportPreset(
            key="",
            name=chosen,
            width_in=self.width_spin.value(),
            height_in=self.height_spin.value(),
            font_family=self.font_family.currentData(),
            font_size=self.font_size.value(),
            line_width=self.line_width.value(),
            dpi=self.dpi.value(),
            builtin=False,
        )
        key = save_custom_preset(self.ctx, preset)
        self._reload_presets(select_key=key)
        self.message.setText("")
        return key

    def delete_selected_preset(self) -> bool:
        key = self.preset.currentData()
        if not delete_custom_preset(self.ctx, key):
            return False
        self._reload_presets(select_key="a4")
        return True

    def _sync_toggle_button(self) -> None:
        all_checked = all(box.isChecked() for box in self.checks.values())
        self.toggle_all_btn.setText(
            self.ctx.tr("export.select_none" if all_checked else "export.select_all")
        )

    def _toggle_all_figures(self) -> None:
        target = not all(box.isChecked() for box in self.checks.values())
        for box in self.checks.values():
            box.setChecked(target)
        self._sync_toggle_button()

    def options(self) -> ExportOptions:
        if self._destination_folder is None:
            raise ValueError(self.ctx.tr("export.folder_required"))
        return ExportOptions(
            figures=tuple(k for k, box in self.checks.items() if box.isChecked()),
            fmt=self.fmt.currentText().lower(),
            preset=self.preset.currentData(),
            dpi=self.dpi.value(),
            theme=self.theme.currentData(),
            folder=self._destination_folder,
            overwrite=self.overwrite.isChecked(),
            width_in=self.width_spin.value(),
            height_in=self.height_spin.value(),
            font_family=self.font_family.currentData(),
            font_size=self.font_size.value(),
            line_width=self.line_width.value(),
        )

    def _show_destination(self) -> None:
        raw = self.folder.text()
        try:
            self._destination_folder = Path(raw).expanduser().resolve() if raw.strip() else None
        except (OSError, RuntimeError, ValueError):
            # 例如輸入中的 ~帳號不存在；不要誤用上一次有效的目的地。
            self._destination_folder = None
        folder = self._destination_folder
        self.folder.setToolTip(str(folder) if folder is not None else "")
        self.destination.setText(
            self.ctx.tr("export.destination", path=str(folder))
            if folder is not None
            else self.ctx.tr("export.folder_required")
        )
        self.go.setEnabled(folder is not None and not self._exporting)

    def _export_failed(self) -> None:
        self._exporting = False
        self.go.setEnabled(self._destination_folder is not None)
        self.ring.hide()

    def _lock_controls(self) -> list[QWidget]:
        """停用進度環以外的控制項，回傳這次停用的（原本就停用的不算，解鎖時才不會誤開）。"""
        children = self.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
        locked = [w for w in children if w is not self.ring and w.isEnabled()]
        for widget in locked:
            widget.setEnabled(False)
        return locked

    def _progress(self, done: int, total: int) -> None:
        self.ring.setValue(done / total if total else 1.0)
        QApplication.processEvents()  # 一張圖要幾百毫秒：讓進度環真的畫出來

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, self.ctx.tr("export.folder"), self.folder.text()
        )
        if folder:
            self.folder.setText(folder)

    def do_export(self) -> None:
        if self._exporting or self._destination_folder is None:
            return
        options = self.options()
        self._exporting = True
        self.rerun.setVisible(False)
        self.ring.setValue(0.0)
        self.ring.show()
        # 進度環更新時會處理事件：匯出途中不能再按一次，也不能改這批的內容
        locked = self._lock_controls()
        try:
            self.written = export_figures(self.ctx, options, self._progress)
        except StaleResultError as exc:
            self.message.setText(str(exc))
            self.rerun.setVisible(True)
            self.rerun.setEnabled(True)
            self._export_failed()
            return
        except (ValueError, OSError) as exc:
            self.message.setText(str(exc))
            self._export_failed()
            return
        except Exception:
            self._export_failed()  # 沒料到的錯誤照樣往外傳、照樣記錄，但視窗要能再按一次
            raise
        finally:
            for widget in locked:
                widget.setEnabled(True)
        self._exporting = False
        self.go.setEnabled(self._destination_folder is not None)
        self.ctx.remember_export_folder(self.written[0].parent)
        renamed = any(
            path.name != f"{key}.{options.fmt}"
            for key, path in zip(options.figures, self.written, strict=True)
        )
        notify = self.ctx.services.get("notify_status", lambda *_a, **_k: None)
        notify(
            "status.figures_saved_renamed" if renamed else "status.figures_saved",
            count=len(self.written),
            folder=str(self.written[0].parent),
        )
        self.accept()

    # ── 重新執行後匯出 ─────────────────────────────────────
    def rerun_and_export(self) -> None:
        """結果過期時：重新執行模擬，跑完（結果有效）才匯出。電路與結果一定來自同一次。"""
        self.rerun.setEnabled(False)
        self.message.setText(self.ctx.tr("export.rerunning"))
        self._seen_running = bool(self.ctx.results.running)
        self._stop_waiting = self.ctx.results.run_state_changed.connect(self._after_run)
        if not self.ctx.results.running:
            self.ctx.run_command("sim.run")
        if not self.ctx.results.running and not self._seen_running:
            # 沒有真的開始（例如被擋下、記憶體不夠）：不要一直等
            self._cancel_waiting()
            self.message.setText(self.ctx.tr("export.rerun_failed"))
            self.rerun.setEnabled(True)

    def _after_run(self) -> None:
        # 執行器在標成「執行中」之前也會發出通知（清掉舊訊息）：要先看到「執行中」，之後的「結束」才算數，
        # 不然按下按鈕的瞬間就會誤判成「重新執行沒有成功」
        if self.ctx.results.running:
            self._seen_running = True
            return
        if not self._seen_running:
            return
        self._cancel_waiting()
        if self.ctx.result_state() != "valid":
            self.message.setText(self.ctx.tr("export.rerun_failed"))
            self.rerun.setEnabled(True)
            return
        self.do_export()

    def _cancel_waiting(self) -> None:
        if self._stop_waiting is not None:
            self._stop_waiting()
            self._stop_waiting = None

    def done(self, result: int) -> None:
        if self._exporting:
            return  # 匯出途中按 Esc 或關閉：關掉會釋放元件，寫完還要用到
        self._cancel_waiting()  # 對話框關掉了就不要再接收「執行結束」
        super().done(result)
