"""匯出圖片對話框。預設值來自設定（export.*），預設存到程式資料夾旁的 output\\。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.gui.export import (
    FIGURE_KEYS,
    FORMATS,
    PRESETS,
    ExportOptions,
    StaleResultError,
    export_figures,
)
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.progress_ring import ProgressRing


class ExportDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("ExportDialog")
        self.setWindowTitle(ctx.tr("export.title"))
        self.written: list[Path] = []
        s = ctx.settings

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(ctx.tr("export.what")))
        self.checks: dict[str, QCheckBox] = {}
        figures = QGridLayout()  # 兩欄：排成一直欄的話，1280×720 的螢幕看不到最下面的「匯出」
        rows = (len(FIGURE_KEYS) + 1) // 2
        for i, key in enumerate(FIGURE_KEYS):
            box = QCheckBox(ctx.tr(f"export.{key}"))
            box.setObjectName(f"Export_{key}")
            box.setChecked(key in ("circuit_own", "hist_z", "hist_x"))  # 報告需要的三張圖
            self.checks[key] = box
            figures.addWidget(box, i % rows, i // rows)
        layout.addLayout(figures)

        form = QFormLayout()
        self.fmt = QComboBox()
        self.fmt.addItems([f.upper() for f in FORMATS])
        self.preset = QComboBox()
        for key in PRESETS:
            self.preset.addItem(ctx.tr(f"export.preset.{key}"), key)
        self.preset.setCurrentIndex(list(PRESETS).index(s.get("export.preset")))
        self.dpi = QSpinBox()
        self.dpi.setRange(72, 1200)
        self.dpi.setValue(s.get("export.dpi"))
        self.theme = QComboBox()
        self.theme.addItem(ctx.tr("export.theme.paper"), "paper")
        self.theme.addItem(ctx.tr("export.theme.follow"), "follow")
        self.theme.setCurrentIndex(0 if s.get("export.theme") == "paper" else 1)
        self.folder = QLineEdit(str(ctx.export_start_dir()))
        self.folder.setObjectName("ExportFolder")
        self.folder.textChanged.connect(self._show_destination)
        choose = QPushButton(ctx.tr("export.choose_folder"))
        choose.clicked.connect(self._choose_folder)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(choose)
        form.addRow(ctx.tr("export.format"), self.fmt)
        form.addRow(ctx.tr("export.preset"), self.preset)
        form.addRow(ctx.tr("export.dpi"), self.dpi)
        form.addRow(ctx.tr("export.theme"), self.theme)
        form.addRow(ctx.tr("export.folder"), folder_row)
        layout.addLayout(form)
        # 完整路徑：欄位放不下時看不到資料夾在哪，另外寫成一行（可以選取、複製）
        self.destination = QLabel("")
        self.destination.setObjectName("ExportDestination")
        self.destination.setProperty("qcsRole", "muted")
        self.destination.setWordWrap(True)
        self.destination.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.destination)
        self._show_destination()
        # 同名檔案預設另存（-2、-3…）：直接覆寫會把上一批圖蓋掉，而且一旦蓋掉就回不來
        self.overwrite = QCheckBox(ctx.tr("export.overwrite"))
        self.overwrite.setObjectName("ExportOverwrite")
        layout.addWidget(self.overwrite)

        self.message = QLabel("")
        self.message.setProperty("qcsRole", "muted")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        # 結果過期時才出現：先重新執行（電路與結果對得上），跑完自動接著匯出
        self.rerun = QPushButton(ctx.tr("export.rerun"))
        self.rerun.setObjectName("ExportRerun")
        self.rerun.setVisible(False)
        self.rerun.clicked.connect(self.rerun_and_export)
        layout.addWidget(self.rerun)
        self._stop_waiting = None
        self._seen_running = False
        self.go = QPushButton(ctx.tr("export.go"))
        self.go.setProperty("qcsVariant", "primary")
        self.go.clicked.connect(self.do_export)
        # 匯出的進度環：一張一張做，做完幾張就填幾分之幾（只在匯出時出現）
        self.ring = ProgressRing(ctx)
        self.ring.setObjectName("ExportRing")
        self.ring.hide()
        go_row = QHBoxLayout()
        go_row.addWidget(self.go, 1)
        go_row.addWidget(self.ring)
        layout.addLayout(go_row)

    def options(self) -> ExportOptions:
        return ExportOptions(
            figures=tuple(k for k, box in self.checks.items() if box.isChecked()),
            fmt=self.fmt.currentText().lower(),
            preset=self.preset.currentData(),
            dpi=self.dpi.value(),
            theme=self.theme.currentData(),
            folder=Path(self.folder.text()),
            overwrite=self.overwrite.isChecked(),
        )

    def _show_destination(self) -> None:
        full = str(Path(self.folder.text()).expanduser().resolve()) if self.folder.text() else ""
        self.folder.setToolTip(full)
        self.destination.setText(self.ctx.tr("export.destination", path=full) if full else "")

    def _export_failed(self) -> None:
        self.go.setEnabled(True)
        self.ring.hide()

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
        self.rerun.setVisible(False)
        self.ring.setValue(0.0)
        self.ring.show()
        self.go.setEnabled(False)  # 進度環更新時會處理事件：不讓使用者在匯出途中又按一次
        try:
            self.written = export_figures(self.ctx, self.options(), self._progress)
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
        self.go.setEnabled(True)
        options = self.options()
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
        self._cancel_waiting()  # 對話框關掉了就不要再接收「執行結束」
        super().done(result)
