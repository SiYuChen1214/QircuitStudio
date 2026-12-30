"""自動儲存的介面層：計時、寫檔、啟動時問要不要復原。

檔案怎麼寫、怎麼讀、怎麼放回編輯器，都在 `qcs.app.recovery`（不依賴 Qt）；這裡只負責
「什麼時候寫」（QTimer）和「問使用者」（對話框，包成 `prompt_restore`，測試時直接換掉）。

寫入時機：有未存變更、而且計時器沒在跑時，第一次修改後開始倒數（設定 `files.autosave_interval`，
預設 30 秒），時間到就寫一次。手動執行模擬前也立即檢查一次，縮短首次寫入前的空窗。
電路一回到沒有未存變更（存檔、新增、開啟別的檔案），復原檔就刪掉。「有未存變更」沿用文件的定義
（看版本號，所以 Undo 之後仍算有變更，和視窗標題的 * 一致）。

寫檔在介面執行緒做：電路的 JSON 很小（毫秒等級），不值得為它另開執行緒。寫失敗只記日誌，
絕對不能因為自動儲存出問題而打斷使用者正在做的事。
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox, QWidget

from qcs.app.context import AppContext
from qcs.app.experiment import experiment_from_settings
from qcs.app.recovery import RecoveryInfo, RecoveryStore, restore_into
from qcs.core.io.migrations import FormatError
from qcs.core.model import Experiment
from qcs.gui.dialogs import release_when_closed

log = logging.getLogger("qcs")

RESTORE, DISCARD = "restore", "discard"


class AutosaveController(QObject):
    def __init__(
        self, window: QWidget, ctx: AppContext, store: RecoveryStore | None = None
    ) -> None:
        super().__init__(window)
        self.window, self.ctx = window, ctx
        self.store = store or RecoveryStore(ctx.paths.recovery_dir)
        self._written_revision: tuple[tuple[int, int], Experiment] | None = None
        # 啟動時就有復原檔＝上次沒正常結束。在使用者回答「要不要復原」之前，什麼都不動
        # （不能因為一開始是乾淨的新電路，就把還沒問過使用者的復原檔刪掉）
        self._holding = self.store.exists()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.flush)
        ctx.document.changed.connect(self._on_changed)
        ctx.settings.changed.connect(self._on_setting_changed)

    # ── 設定 ───────────────────────────────────────────
    def enabled(self) -> bool:
        return bool(self.ctx.settings.get("files.autosave"))

    def interval_ms(self) -> int:
        return int(self.ctx.settings.get("files.autosave_interval")) * 1000

    def _on_setting_changed(self, key: str) -> None:
        if self._holding or not self.ctx.document.dirty:
            return
        if key in ("files.autosave", "files.autosave_interval"):
            self._timer.stop()
        elif not key.startswith("sim."):
            return
        self._on_changed(self.ctx.document.revision)

    # ── 文件有變動 ─────────────────────────────────────
    def _on_changed(self, _revision: int) -> None:
        if self._holding:
            return
        if not self.ctx.document.dirty:
            self._timer.stop()
            self._written_revision = None
            self.store.clear()
            return
        if self.enabled() and not self._timer.isActive():
            self._timer.start(self.interval_ms())

    def flush(self) -> None:
        """計時器到期或即將執行模擬。電路、附加資料和實驗設定都沒變就不重寫。"""
        if self._holding or not self.enabled():
            return
        document = self.ctx.document
        if not document.dirty:
            return
        try:
            version = (document.version_key, experiment_from_settings(self.ctx.settings))
            if version == self._written_revision:
                return
            self.store.write(self.ctx)
        except (OSError, TypeError, ValueError):
            log.warning("自動儲存失敗（會在下個間隔再試）", exc_info=True)
            self._on_changed(document.revision)
            return
        self._written_revision = version

    def finish(self) -> None:
        """正常結束：使用者已經存檔或選了「不儲存」，復原檔不需要了。"""
        self._timer.stop()
        self.store.clear()

    # ── 啟動時：問要不要復原 ───────────────────────────
    def prompt_restore(self, info: RecoveryInfo) -> str:
        box = QMessageBox(self.window)
        release_when_closed(box)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.ctx.tr("file.recover.title"))
        name = (
            info.project_path.name
            if info.project_path is not None
            else self.ctx.tr("file.untitled")
        )
        box.setText(
            self.ctx.tr(
                "file.recover.body",
                name=name,
                time=info.saved_at_text,
                qubits=info.num_qubits,
                gates=info.num_gates,
            )
        )
        restore = box.addButton(
            self.ctx.tr("file.recover.restore"), QMessageBox.ButtonRole.AcceptRole
        )
        discard = box.addButton(
            self.ctx.tr("file.recover.discard"), QMessageBox.ButtonRole.DestructiveRole
        )
        box.setDefaultButton(restore)  # 預設是復原：誤按 Enter 不會丟掉東西
        box.setEscapeButton(restore)
        box.exec()
        return DISCARD if box.clickedButton() is discard else RESTORE

    def offer_restore(self) -> bool:
        """有復原檔就問使用者。回傳有沒有真的復原。要在主視窗顯示之後、使用者開始操作之前呼叫。"""
        if not self._holding:
            return False
        restored = False
        try:
            info = self.store.read()
            if info is not None:
                if self.prompt_restore(info) == RESTORE:
                    restore_into(self.ctx, info)
                    notify = self.ctx.services.get("notify_status")
                    if notify is not None:
                        notify("status.recovered", time=info.saved_at_text)
                    restored = True
                else:
                    self.store.clear()  # 使用者明確說不要：不要下次又問
        except (FormatError, ValueError, OSError) as exc:
            # 讀不回來（檔案壞了、版本不認得、含有已停用外掛的閘…）：留下一份給人檢查，說明原因
            bad = self.store.quarantine()
            log.warning("自動儲存檔讀不回來，已另存：%s", bad, exc_info=True)
            if bad is not None:
                msg = self.ctx.tr(
                    "file.recover.corrupted",
                    name=bad.name,
                    path=str(bad),
                    reason=str(exc),
                )
                self.ctx.report_error("file.recover", ValueError(msg))
            else:
                self.ctx.report_error("file.recover", exc)
        finally:
            self._holding = False
        if restored:
            self._on_changed(self.ctx.document.revision)  # 復原之後也要繼續自動儲存
        return restored


__all__ = ["DISCARD", "RESTORE", "AutosaveController"]
