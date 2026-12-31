"""主視窗：選單與工具列（都由命令產生）、停靠面板、狀態列。"""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import date
from typing import Any

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, QUrl, Slot
from PySide6.QtGui import QCloseEvent, QDesktopServices, QGuiApplication, QKeySequence, QScreen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenuBar,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QTextEdit,
    QToolButton,
    QWidget,
)

from qcs import __version__
from qcs.app.context import AppContext
from qcs.app.errors import ErrorInfo
from qcs.app.update_check import PackageUpdate, find_updates, is_due, upgrade_command
from qcs.app.whats_new import has_unseen, load_notes
from qcs.core.gates.custom import custom_name, is_custom
from qcs.core.messages import lmsg
from qcs.gui.autosave import AutosaveController
from qcs.gui.commands.actions import CommandActions
from qcs.gui.commands.palette import CommandPalette
from qcs.gui.dialogs import release_when_closed
from qcs.gui.docking.host import DockingHost
from qcs.gui.file_actions import FileController
from qcs.gui.jobs.runner import JobRunner
from qcs.gui.metrics import STATUS_GATES_MAX_WIDTH, STATUS_PROGRESS_WIDTH, space
from qcs.gui.panels.experiment_card import stage_text
from qcs.gui.startup import load_qiskit
from qcs.gui.title_bar import EdgeResizer, TitleBar
from qcs.gui.update_check import UpdateChecker
from qcs.gui.widgets.busy import BusyIndicator
from qcs.gui.widgets.elided_label import ElidedLabel
from qcs.gui.widgets.scroll_fade import install_dock_fades
from qcs.gui.workspaces import WorkspaceManager

log = logging.getLogger(__name__)

LAST_LAYOUT_NAME = "last.json"  # 關閉程式時自動存的「上次的版面」
TOOLBAR_COMMANDS = ("edit.undo", "edit.redo", "sim.run", "sim.cancel")  # 工具列也只放命令
RESCALE_SETTLE_MS = 400  # 視窗停下來這麼久，才依新螢幕的縮放換字型
MIN_WINDOW_SIZE = (1024, 640)  # 視窗不能再縮小（再小，面板只能互相疊著捲動）


class MainWindow(QMainWindow):
    STATUS_GATE_KINDS = 3  # 狀態列最多列出幾種閘（其餘在提示裡）

    def __init__(self, ctx: AppContext, *, restore_layout: bool = True) -> None:
        super().__init__()
        self.ctx = ctx
        self._rescale_timer = QTimer(self)  # 建立視窗的途中就可能收到縮放改變的事件
        self._rescale_timer.setSingleShot(True)
        self._rescale_timer.setInterval(RESCALE_SETTLE_MS)
        self._rescale_timer.timeout.connect(self._follow_screen_scale)
        self.setObjectName("MainWindow")
        self.setWindowTitle(ctx.tr("app.name"))
        # 無邊框＋自製標題列：選單放在原本標題文字的位置，右邊是視窗按鈕
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self._menubar = QMenuBar()
        # 不再佔一整條：三顆視窗按鈕浮在右上角（見 _place_title_bar），拖曳／雙擊交給功能區的分頁列
        self.title_bar = TitleBar(self, self._menubar)
        self.title_bar.setParent(self)
        self._edge_resizer = EdgeResizer(self)
        # 保證可用的最小尺寸是 1280×720（1920×1080 的筆電開 150% 縮放）。真的最小值再小一些：
        # 那種螢幕最大化後扣掉工作列只剩約 1280×690，最小值訂成 720 高，視窗會比螢幕還大
        self.setMinimumSize(*MIN_WINDOW_SIZE)
        self.resize(1360, 820)
        self._error_boxes: list[QMessageBox] = []
        self._closing_jobs: list[QThread] | None = None
        self._results_seen = False
        self._palette: CommandPalette | None = None
        self.runner = JobRunner(ctx)
        self.docking = DockingHost(self, ctx)
        self.actions = CommandActions(self, ctx)
        self.workspaces = WorkspaceManager(self, ctx, self.docking)
        # 命令面板與還原版面不經過 QAction.triggered，也要同步報告模式的 Esc。
        self.workspaces.changed.connect(self.actions.refresh_enabled)
        self._build_status_bar()
        self.files = FileController(self, ctx)
        install_dock_fades(self, ctx)  # 每個停靠面板內容太長時，底緣淡出提示還可以往下捲
        self.autosave = AutosaveController(self, ctx)  # 啟動時的「要不要復原」由 app.run() 呼叫
        self.runner.experiment_starting.connect(self.autosave.flush)
        self._register_services()
        # 先依預設建好全部面板；有上次的版面就讓 QtAds 還原，還原失敗就退回預設版面
        self.docking.build_default_layout()
        self.toolbar = self.docking.docks["app.toolbar"].widget()
        self.toolbar.populate(self.actions.actions)
        self.actions.rebuilt.connect(lambda: self.toolbar.populate(self.actions.actions))
        # 功能區展開／收合：停靠區的高度要跟著變（視窗還沒顯示時由預設比例處理）
        self.toolbar.outline_changed.connect(self.docking.refresh_toolbar_outline)
        # 功能區重建（切介面模式、換主題、改設定）或展開／收合後，分頁列的位置會變，
        # 浮在右上角的視窗按鈕要重新對位；不然它們會停在舊的位置（偏高或偏低）
        self.toolbar.height_changed.connect(self._replace_title_bar_soon)
        self.toolbar.outline_changed.connect(self._replace_title_bar_soon)
        self.docking.docks["app.toolbar"].visibilityChanged.connect(self._replace_title_bar_soon)
        self.toolbar.height_changed.connect(
            lambda: self.isVisible() and QTimer.singleShot(0, self, self._fit_toolbar)
        )
        self._size_defaults_on_show = True  # 預設版面的欄寬要等視窗真的顯示、有實際大小才能算
        if restore_layout:
            layout_file = ctx.paths.workspaces_dir / LAST_LAYOUT_NAME
            if layout_file.exists():
                if self.docking.restore_from_file(layout_file):
                    self._size_defaults_on_show = False  # 還原的版面自己帶著大小
                else:
                    log.warning("上次的版面無法還原，改用預設版面")
                    self.docking.reset_layout()
        if self._size_defaults_on_show:
            # 用的是預設版面（沒有上次存下的版面）：結果分頁區預設停在直方圖，不是最後加進去的「轉譯」。
            # 上次的版面照原樣還原，不動使用者自己選的分頁
            self.docking.show_primary_result()
        self.workspaces.infer_current()  # 預設版面（全部打開）就是「全面」；還原的版面也對一下
        if self._size_defaults_on_show and ctx.settings.get("ui.mode") == "beginner":
            # 首次選完模式後若未正常關閉，設定可能比上次版面早一步存好。
            self.workspaces.enter_mode("beginner")
            self._size_defaults_on_show = False  # 不用全面工作區的比例蓋掉入門版面
        ctx.error_occurred.connect(self.show_error)
        theme = ctx.services.get("theme")
        if (
            theme is not None
        ):  # 已開啟的樣式片段出問題：不要跳對話框（存檔時每次都會跳），顯示在狀態列

            def show_snippet_problem(name: str, message: str) -> None:
                self.statusBar().showMessage(
                    ctx.tr("status.snippet_problem", name=name, message=message), 20000
                )

            theme.snippet_problem.connect(show_snippet_problem)
            # 第一次套用早於主視窗，當時發出的訊號還沒有接收者。
            if not theme.safe_mode:
                for snippet in theme.snippets:
                    if snippet.enabled and snippet.error:
                        show_snippet_problem(snippet.name, snippet.error)
                        break
        ctx.document.changed.connect(lambda _rev: self._update_status())
        # 收到取樣結果時也會發出 run_state_changed。一般的 changed 還包含
        # 逐步檢視的切換，這時摘要沒變，重設文字只會讓狀態列重新排版。
        ctx.results.run_state_changed.connect(self._update_run_state)
        ctx.document.changed.connect(self._update_run_summary)
        ctx.settings.changed.connect(
            lambda k: self._update_run_summary() if k.startswith("sim.") or k == "ui.mode" else None
        )
        self._update_status()
        self.pending_updates: list[PackageUpdate] = []
        self._update_checker: UpdateChecker | None = None
        self._show_update_result = False
        self.qiskit_label.setText(ctx.tr("status.qiskit_loading"))

    def show_engine_versions(self) -> None:
        """正式啟動與離屏工具都已預載引擎，直接取版本，避免再啟動短命執行緒。"""
        qiskit = load_qiskit()
        import qiskit_aer

        self._on_qiskit_ready(qiskit.__version__, qiskit_aer.__version__)

    # ── 更新內容 ─────────────────────────────────────────
    def offer_whats_new(self) -> None:
        """升級後第一次開程式：狀態列出現「新版內容」按鈕（不彈視窗）。看過這一版就不再出現。"""
        notes = load_notes(self.ctx.catalog.language)
        if has_unseen(notes, __version__, str(self.ctx.settings.get("whatsnew.seen"))):
            self.whatsnew_button.show()
            # 啟動時設定備份、安全模式或片段警告還沒顯示第一幀；保留它，更新按鈕仍可使用。
            if not self.statusBar().currentMessage():
                self.notify_status("whatsnew.updated", version=__version__)

    def show_whats_new(self) -> None:
        from qcs.gui.dialogs.whats_new_dialog import WhatsNewDialog

        self.ctx.settings.set("whatsnew.seen", __version__)
        self.whatsnew_button.hide()
        WhatsNewDialog(self.ctx, self).exec()

    # ── 套件新版提醒 ─────────────────────────────────────
    # 測試與離線環境可以換掉查詢函式；不換就是真的連 PyPI
    _update_finder = staticmethod(find_updates)

    def start_update_check(self, *, force: bool = False) -> None:
        """背景查核心套件有沒有新版。自動檢查：設定開著、今天還沒查過、不是打包版才查；
        手動（force）：不看開關與日期，查完一定告訴使用者結果。"""
        settings = self.ctx.settings
        packaged = bool(getattr(sys, "frozen", False))  # 打包版的套件版本固定，升級要換新的發行版
        if packaged:
            if force:
                self.notify_status("update.packaged")
            return
        if not force and not (
            settings.get("updates.check")
            and is_due(settings.get("updates.last_check"), date.today())
        ):
            return
        # 執行緒退出後，結果可能還在 Qt 的事件佇列裡。主視窗收到結果前只共用這次查詢。
        if self._update_checker is not None:
            self._show_update_result |= force
            return
        self._show_update_result = force
        self._update_checker = UpdateChecker(type(self)._update_finder, self)
        self._update_checker.done.connect(self._on_update_checked)
        self._update_checker.done.connect(self._update_checker.deleteLater)
        self._update_checker.start()

    @Slot(list, bool)
    def _on_update_checked(self, updates: list, complete: bool) -> None:
        if self._update_checker is None or self.sender() is not self._update_checker:
            return  # 關閉已確認，不能再改設定或開啟提醒視窗。
        self._update_checker = None
        forced = self._show_update_result
        if complete:  # 網路失敗不記，下次開程式再試
            self.ctx.settings.set("updates.last_check", date.today().isoformat())
        self.pending_updates = list(updates)
        if updates:
            self.update_button.setText(self.ctx.tr("update.button", count=len(updates)))
            self.update_button.setToolTip(self.ctx.tr("update.button.tip"))
            self.update_button.show()
            if forced or not self.statusBar().currentMessage():
                self.notify_status("update.found", count=len(updates))
            if forced:
                self.show_updates()
        else:
            self.update_button.hide()
            if forced:
                self.notify_status("update.latest" if complete else "update.failed")

    def show_updates(self) -> None:
        if not self.pending_updates:
            return
        lines = "\n".join(f"{u.name}　{u.installed} → {u.latest}" for u in self.pending_updates)
        command = upgrade_command(self.pending_updates)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(self.ctx.tr("update.title"))
        box.setText(self.ctx.tr("update.body", count=len(self.pending_updates), lines=lines))
        box.setInformativeText(self.ctx.tr("update.how", command=command))
        copy = box.addButton(self.ctx.tr("update.copy"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        copy.clicked.connect(lambda _c=False: QGuiApplication.clipboard().setText(command))
        self._show_box(box)

    # ── 填滿螢幕（取代系統最大化）─────────────────────────
    filled = False
    _restore_rect = None

    def fill_screen(self, *, screen: QScreen | None = None) -> None:
        """填滿可用區域，但在最底下留 1 px：Windows 自動隱藏的工作列要靠滑鼠碰到螢幕邊緣才會跳出來。"""
        if not self.filled:
            self._restore_rect = self.geometry()
        screen = (
            screen
            or QGuiApplication.screenAt(self.geometry().center())
            or self.screen()
            or QGuiApplication.primaryScreen()
        )
        self.filled = True
        self.setGeometry(screen.availableGeometry().adjusted(0, 0, 0, -1))

    def unfill_screen(self) -> None:
        self.filled = False
        if self._restore_rect is not None:
            self.setGeometry(self._restore_rect)

    def toggle_fill(self) -> None:
        if self.isFullScreen():  # 全螢幕時按放大鈕／雙擊分頁列＝先離開全螢幕
            self.toggle_fullscreen()
            return
        self.unfill_screen() if self.filled else self.fill_screen()

    def toggle_fullscreen(self) -> None:
        """真正的全螢幕：蓋住工作列，視窗外沒有任何留白（「填滿螢幕」會留 1 px 讓自動隱藏的工作列叫得出來）。
        離開時回到原本的大小（原本是填滿就還是填滿）。"""
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        # 系統最大化（還原上次視窗狀態、Win+↑）會蓋住工作列：改成我們自己的填滿
        if event.type() == QEvent.Type.WindowStateChange and self.isMaximized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMaximized)
            self.fill_screen()

    def _title_bar_y(self, bar) -> int:
        """視窗按鈕的 y：讓按鈕的垂直中線對齊功能區分頁列（分頁、模式切換、展開鈕）的中線；
        功能區藏起來時（「報告」工作區）對齊最上面那排面板的分頁，不然會壓在面板的框線上。
        以前寫死 14，比分頁列低了約 7 px。版面還沒排好時退回 14。"""
        toolbar = getattr(self, "toolbar", None)
        ribbon = getattr(toolbar, "ribbon", None)
        row = getattr(ribbon, "tab_row", None)
        center = None
        if row is not None and row.isVisible() and row.height() > 0:
            # 左右兩邊的東西比分頁抬高一點（見 Ribbon._lift），視窗按鈕和它們同一條中線
            center = row.mapTo(self, row.rect().center()).y() + ribbon.item_center_offset()
        elif toolbar is not None and not toolbar.isVisible():
            center = self.docking.top_tabs_center()
        return 14 if center is None else center - bar.buttons["min"].geometry().center().y()

    def _fit_toolbar(self) -> None:
        self.docking.fit_toolbar_height()
        # 切換模式重建功能區時，等新分頁列排好再對齊視窗按鈕。
        self._place_title_bar()

    def _place_title_bar(self) -> None:
        bar = self.title_bar
        bar.adjustSize()
        bar.move(self.width() - bar.width() - 12, self._title_bar_y(bar))
        bar.raise_()
        toolbar = getattr(self, "toolbar", None)
        if toolbar is not None:  # 分頁列右邊讓出視窗按鈕的寬度，才不會疊在一起
            toolbar.set_right_reserve(bar.width() + 20)

    def _replace_title_bar_soon(self) -> None:
        """版面排好後再對位：先等事件迴圈跑完一輪，再補一次（停靠區高度調整會晚一點才定案）。"""
        if self.isVisible():
            QTimer.singleShot(0, self, self._place_title_bar)
            QTimer.singleShot(120, self, self._place_title_bar)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_title_bar()

    @staticmethod
    def _focus_has_selected_text(widget: QWidget | None) -> bool:
        """焦點所在的唯讀文字框、輸入框或可選取標籤有沒有選取文字。"""
        if isinstance(widget, (QPlainTextEdit, QTextEdit)):
            return widget.textCursor().hasSelection()
        if isinstance(widget, (QLineEdit, QLabel)):
            return widget.hasSelectedText()
        return False

    # ── 螢幕縮放與文字複製 ───────────────────────────────
    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self._rescale_timer.start()
        elif (
            event.type() == QEvent.Type.ShortcutOverride
            and event.matches(QKeySequence.StandardKey.Copy)
            and self._focus_has_selected_text(self.focusWidget())
        ):
            # 唯讀文字框與可選取 QLabel 在有選取文字時放行 Ctrl+C 複製文字，
            # 避免被主視窗層級的「複製閘」快捷鍵接走；未選字時維持複製閘。
            event.accept()
            return True
        return super().event(event)

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        if self._rescale_timer.isActive():
            self._rescale_timer.start()  # 還在拖：換字型要重排整個介面，視窗會卡在半路

    def _follow_screen_scale(self) -> None:
        """搬到縮放不同的螢幕，或在系統設定改了縮放：小字用的字型可能要換（見 `CRISP_CJK_FONTS`）。"""
        scale = self.devicePixelRatioF()
        theme = self.ctx.services.get("theme")
        if theme is None or scale == self.ctx.services.get("screen_scale"):
            return
        self.ctx.services["screen_scale"] = scale
        theme.apply()

    def menuBar(self) -> QMenuBar:
        return self._menubar

    # ── 版面 ───────────────────────────────────────────
    def save_layout(self) -> None:
        self.docking.save_to_file(self.ctx.paths.workspaces_dir / LAST_LAYOUT_NAME)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._place_title_bar()
        # 顯示後排好分頁再對齊中線。指定視窗為計時器的接收者，若已銷毀就略過排版。
        QTimer.singleShot(0, self, self._place_title_bar)
        if self._size_defaults_on_show:
            self._size_defaults_on_show = False
            QTimer.singleShot(0, self, self.docking.apply_default_sizes)

    restart_requested = False

    def restart(self) -> None:
        """關閉並重新啟動；有未存變更時一樣會先問，選「取消」就什麼都不做。
        真正開新行程在 app.run() 結束、放掉單一執行個體的鎖之後。"""
        self.restart_requested = True
        self.close()

    def _resume_close(self) -> None:
        # 等待期間事件迴圈必須繼續：不能卡住 GUI，也不能強制中斷 Aer／轉譯。
        if self._closing_jobs is None:
            return
        if any(job.isRunning() for job in self._closing_jobs):
            QTimer.singleShot(50, self, self._resume_close)
            return
        self._closing_jobs.clear()
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._closing_jobs is not None:
            if self._closing_jobs:
                event.ignore()  # 已確認關閉，等待工作結束時的重複點擊不再詢問
            else:
                self._closing_jobs = None
                super().closeEvent(event)
            return
        if not self.files.confirm_discard():  # 有未存檔的變更：問使用者，選「取消」就不關
            self.restart_requested = False
            event.ignore()
            return
        self._update_checker = None
        jobs = []
        for pid in ("results.info", "results.transpile"):
            dock = self.docking.docks.get(pid)
            # 面板工廠失敗時，DockingHost 會改放沒有背景工作的說明頁。
            prepare = getattr(dock.widget(), "prepare_shutdown", None) if dock else None
            if callable(prepare):
                job = prepare()
                if job is not None:
                    jobs.append(job)
        self.autosave.finish()  # 存了或選「不儲存」＝正常結束，復原檔不需要了
        inspector_runner = self.ctx.services.get("inspector_runner")
        if inspector_runner is not None:  # 逐步檢視的背景計算：結束前一定要等它停下來
            inspector_runner.shutdown()
        self.runner.shutdown()
        try:
            self.save_layout()
            self.workspaces.flush_memory()
            self.workspaces.release_overrides()  # 報告截圖模式的紙本主題等：還原後才存設定，下次啟動才不會停在它
            self.ctx.settings.save()
            self.ctx.keymap.save()
        except OSError:
            log.exception("關閉時存檔失敗")
        if any(job.isRunning() for job in jobs):
            event.ignore()
            self._closing_jobs = jobs
            self.setEnabled(False)  # 已確認未存檔，等待期間不能再編輯或重複啟動工作
            self.setCursor(Qt.CursorShape.WaitCursor)
            QTimer.singleShot(50, self, self._resume_close)
            return
        super().closeEvent(event)

    # ── 狀態列 ─────────────────────────────────────────
    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        self.stage_label = QLabel()
        self.progress = QProgressBar()
        self.progress.setObjectName("StatusProgress")
        self.progress.setRange(0, 1000)
        self.progress.setFixedWidth(STATUS_PROGRESS_WIDTH)
        self.progress.setTextVisible(False)
        self.progress.hide()
        self.busy = BusyIndicator(self.ctx)  # 背景在算的時候起伏的小長條（動態不是「開」就靜止）
        self.busy.hide()
        # 三段：左＝電路結構、中＝模擬設定與最近一次執行、右＝版本與程式狀態
        self._running_summary: tuple[str, str] | None = None
        self.run_label = ElidedLabel(alignment=Qt.AlignmentFlag.AlignHCenter)
        self.run_label.setObjectName("RunSummary")
        self.qubits_label = QLabel()
        self.depth_label = QLabel()
        self.gates_label = ElidedLabel()  # 閘的細項很長：窄了就縮略，完整內容在提示裡
        self.qiskit_label = QLabel()
        # 查到套件有新版才會出現；點一下看清單與升級指令
        self.update_button = QToolButton()
        self.update_button.setObjectName("UpdateNotice")
        self.update_button.setAutoRaise(True)
        self.update_button.hide()
        self.update_button.clicked.connect(lambda _c=False: self.show_updates())
        # 程式剛升級過才出現；點開看更新內容，看過就記下目前版本、按鈕消失
        self.whatsnew_button = QToolButton()
        self.whatsnew_button.setObjectName("WhatsNewNotice")
        self.whatsnew_button.setAutoRaise(True)
        self.whatsnew_button.setText(self.ctx.tr("whatsnew.button"))
        self.whatsnew_button.setToolTip(self.ctx.tr("whatsnew.button.tip"))
        self.whatsnew_button.hide()
        self.whatsnew_button.clicked.connect(lambda _c=False: self.show_whats_new())
        self.ready_label = QLabel(self.ctx.tr("status.ready"))
        self.ready_label.setObjectName("ReadyState")

        def separator() -> QFrame:
            line = QFrame()
            line.setObjectName("StatusSeparator")
            line.setFrameShape(QFrame.Shape.VLine)
            return line

        left = QWidget()
        # 電路結構（位元、深度、閘）維持自己需要的寬度：不夠寬時縮略的是中間那段執行摘要，
        # 不是這裡（實測 1360 px 寬時閘統計被擠成 0 px，整段看不到）
        left.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.gates_label.setMaximumWidth(
            STATUS_GATES_MAX_WIDTH
        )  # 閘的種類很多時最多佔這麼寬，其餘縮略
        # ElidedLabel 預設是 Ignored（不參與版面的大小計算），這裡要讓它的建議寬度算進左邊那段
        self.gates_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        left_row = QHBoxLayout(left)
        left_row.setContentsMargins(0, 0, 0, 0)
        left_row.setSpacing(space(self.ctx, 2))
        for w in (self.qubits_label, separator(), self.depth_label, separator(), self.gates_label):
            left_row.addWidget(w)
        right = QWidget()
        right_row = QHBoxLayout(right)
        right_row.setContentsMargins(0, 0, 0, 0)
        right_row.setSpacing(space(self.ctx, 2))
        for w in (
            self.stage_label,
            self.busy,
            self.progress,
            self.whatsnew_button,
            self.update_button,
            self.qiskit_label,
            separator(),
            self.ready_label,
        ):
            right_row.addWidget(w)
        # 臨時訊息只借用中間的摘要欄位，保留電路數字、進度和通知按鈕。
        self.status_message = ElidedLabel()
        self.status_message.setObjectName("StatusMessage")
        self.status_message.hide()
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(space(self.ctx, 2), 0, space(self.ctx, 2), 0)
        layout.setSpacing(space(self.ctx, 3))
        layout.addWidget(left, 0)
        layout.addWidget(self.run_label, 1)
        layout.addWidget(self.status_message, 1)
        layout.addWidget(right, 0)
        bar.addPermanentWidget(row, 1)

        def display_message(text: str) -> None:
            self.run_label.setVisible(not text)
            self.status_message.setText(text)
            self.status_message.setVisible(bool(text))

        bar.messageChanged.connect(display_message)
        if self.ctx.paths.used_fallback:
            bar.showMessage(
                self.ctx.tr("status.data_fallback", path=str(self.ctx.paths.data)), 10000
            )

    def _update_status(self) -> None:
        model = self.ctx.document.model
        self.qubits_label.setText(self.ctx.tr("status.qubits", qubits=model.num_qubits))
        self.depth_label.setText(self.ctx.tr("status.depth", depth=model.depth()))
        counts = model.gate_counts()
        # 自訂閘的代號是「custom:名稱」，顯示使用者取的名稱就好
        parts = [
            f"{custom_name(g) if is_custom(g) else g.upper()}×{n}"
            for g, n in sorted(counts.items())
        ]
        sep = lmsg("gui.dialogs.template_dialog.01")
        # 狀態列很窄：只列前 3 種，其餘用「…」帶過，完整清單放在提示裡（不會被切成半截）
        shown = sep.join(parts[: self.STATUS_GATE_KINDS]) + (
            "…" if len(parts) > self.STATUS_GATE_KINDS else ""
        )
        head = self.ctx.tr("status.gates", count=len(model.operations))
        self.gates_label.setText(head + (lmsg("gui.main_window.01", detail=shown) if shown else ""))
        self.gates_label.setToolTip(
            head + (lmsg("gui.main_window.01", detail=sep.join(parts)) if parts else "")
        )

    def _update_run_summary(self, *_args) -> None:
        """底部狀態列：位元數 · 深度 · shots · 理想／雜訊 · seed · 完成時間 · 狀態（過期時顯示「已過期」）。"""
        ctx = self.ctx
        state = ctx.result_state()
        beginner = ctx.settings.get("ui.mode") == "beginner"
        if state == "running":
            # 開始時記一次。進度事件不應重算電路深度，執行中編輯也不改變送出的工作。
            if self._running_summary is None:
                model = ctx.document.model
                noisy = ctx.settings.get("sim.noise_enabled")
                mode = ctx.tr("status.run_summary.noisy" if noisy else "status.run_summary.ideal")
                summary = ctx.tr(
                    "status.run_summary.active",
                    qubits=model.num_qubits,
                    depth=model.depth(),
                    shots=ctx.settings.get("sim.shots"),
                    mode=mode,
                )
                self._running_summary = summary, mode
            summary, mode = self._running_summary
            self.run_label.setText(mode if beginner else summary)
            self.run_label.setToolTip(summary)
            return
        self._running_summary = None
        result = ctx.results.result
        if result is None:
            self.run_label.setText("")
            return
        label = "stale" if state == "stale" else "completed"
        mode = ctx.tr(
            "status.run_summary.noisy" if result.noise_enabled else "status.run_summary.ideal"
        )
        state_text = ctx.tr(f"status.run_summary.{label}")
        summary = ctx.tr(
            "status.run_summary",
            qubits=result.num_qubits,
            depth=result.depth,
            shots=result.shots,
            mode=mode,
            seed=result.seed,
            time=time.strftime("%H:%M:%S", time.localtime(result.finished_at)),
            state=state_text,
        )
        self.run_label.setText(
            ctx.tr("status.run_summary.beginner", mode=mode, state=state_text)
            if beginner
            else summary
        )
        if beginner:
            # ElidedLabel.setText 會同步更新提示，必須在它之後再放入完整數據。
            self.run_label.setToolTip(summary)

    def _update_run_state(self) -> None:
        r = self.ctx.results
        self._update_run_summary()
        self.ready_label.setText(
            self.ctx.tr("status.run_summary.running" if r.running else "status.ready")
        )
        self.progress.setVisible(r.running)
        self.busy.setVisible(r.running)
        self.busy.set_active(r.running)
        self.progress.setValue(int(r.progress * 1000))
        self.stage_label.setText(stage_text(self.ctx, r.progress_stage) if r.running else "")
        if not r.running and r.message_key:
            self.notify_status(r.message_key)
        if not r.running and r.result is not None and not self._results_seen:
            self._results_seen = True
            self.docking.expand_results()  # 第一次有結果：把結果區拉大
        self.actions.refresh_enabled()

    def notify_status(self, key: str, **params: Any) -> None:
        self.statusBar().showMessage(self.ctx.tr(key, **params), 8000)

    def _on_qiskit_ready(self, qiskit_version: str, aer_version: str) -> None:
        self.qiskit_label.setText(
            self.ctx.tr("status.qiskit_ready", qiskit=qiskit_version, aer=aer_version)
        )
        self.ctx.qiskit_ready = True
        self.ctx.qiskit_ready_changed.emit()

    # ── 命令實作（放進 ctx.services，讓命令呼叫）─────────
    def _register_services(self) -> None:
        s = self.ctx.services
        s["window"] = self
        s["quit"] = self.close
        s["toggle_fullscreen"] = self.toggle_fullscreen
        s["restart"] = self.restart
        s["open_palette"] = self.open_palette
        s["refresh_commands"] = self.actions.refresh_enabled
        s["reset_layout"] = self.workspaces.reset_to_default
        s["show_panel"] = self.docking.show_panel
        s["set_layout_preset"] = lambda key: self.docking.set_canvas_ratio(
            self.docking.CANVAS_RATIOS[key], animate=True
        )
        s["toggle_canvas_max"] = self.docking.toggle_canvas_maximized
        s["toggle_results_max"] = self.docking.toggle_results_zoom
        s["results_zoomed"] = self.docking.results_zoomed
        s["toggle_code_max"] = lambda: self.docking.toggle_panel_maximized("code.view")
        s["open_data_folder"] = self.open_data_folder
        s["about"] = self.show_about
        s["whats_new"] = self.show_whats_new
        s["check_updates"] = lambda: self.start_update_check(force=True)
        s["run_simulation"] = self.runner.run_experiment
        s["cancel_simulation"] = self.runner.cancel
        s["notify_status"] = self.notify_status
        s["file_new"] = self.files.new
        s["file_open"] = self.files.open
        s["file_open_recent"] = self.files.open_recent
        s["file_save"] = self.files.save
        s["file_save_as"] = self.files.save_as
        s["file_import_qasm"] = self.files.import_qasm
        s["file_export_qasm3"] = lambda: self.files.export_qasm(3)
        s["file_export_qasm2"] = lambda: self.files.export_qasm(2)
        s["file_export_latex"] = self.files.export_latex
        s["file_export_script"] = self.files.export_script
        s["export_format"] = self.files.export_format
        s["workspaces"] = self.workspaces

    def open_palette(self) -> None:
        self._palette = CommandPalette(self.ctx, self)
        self._palette.open()

    def open_data_folder(self) -> None:
        folder = self.ctx.paths.data
        if os.name == "nt":
            os.startfile(folder)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def show_about(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(self.ctx.tr("dialog.about.title"))
        box.setText(self.ctx.tr("dialog.about.body", version=__version__))
        self._show_box(box)

    def show_error(self, info: ErrorInfo) -> None:
        """白話錯誤：標題＋原因＋解法；技術細節收在「顯示詳細資料」。不阻塞（open 而不是 exec）。"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self.ctx.tr("dialog.error.title"))
        box.setText(self.ctx.tr(info.title_key))
        lines = [info.message] if info.message else []  # 我們自己寫的具體訊息放最前面
        lines += [self.ctx.tr(info.cause_key), self.ctx.tr(info.fix_key)]
        box.setInformativeText("\n".join(lines))
        box.setDetailedText(info.detail)
        self._show_box(box)

    def _show_box(self, box: QMessageBox) -> None:
        """顯示訊息但不阻塞；關掉就從清單拿掉並釋放。"""
        release_when_closed(box)
        self._error_boxes.append(box)
        box.finished.connect(
            lambda _r: self._error_boxes.remove(box) if box in self._error_boxes else None
        )
        box.open()
