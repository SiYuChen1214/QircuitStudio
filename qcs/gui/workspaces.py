"""工作區的介面層：切換、另存、管理頁。

版面本身由 DockingHost 存取；這裡負責「問使用者名稱」「顯示清單」「套用設定覆寫」。
"""

from __future__ import annotations

import contextlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.settings import write_json
from qcs.app.workspaces import (
    ALL_PANELS,
    BUILTINS,
    DEFAULT_WORKSPACE,
    REPORT_WORKSPACE,
    BuiltinWorkspace,
    UserWorkspace,
)
from qcs.core.events import Signal
from qcs.core.messages import lmsg
from qcs.gui.dialogs import release_when_closed
from qcs.gui.docking.host import DockingHost
from qcs.gui.motion import MotionDialog, workspace_transition
from qcs.gui.widgets import hold_confirm
from qcs.gui.widgets.scroll_fade import sync_dock_fades

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    builtin: bool


class WorkspaceManager:
    def __init__(self, window: QMainWindow, ctx: AppContext, docking: DockingHost) -> None:
        self.window, self.ctx, self.docking = window, ctx, docking
        self.current: str | None = None
        self.changed = Signal()  # 目前的工作區或清單變了（下拉選單同步用）
        self._backup: dict[str, Any] = {}  # 切換到有設定覆寫的工作區時，記下原本的值
        self._applied: dict[str, Any] = {}
        # 內建工作區各自「離開時的樣子」（面板的位置與比例、結果分頁、逐步檢視的位置）。
        # 切回去就照原樣還原，不是每次都回到預設版面（實測：調好的比例切一圈就沒了）
        self._memory: dict[str, dict[str, Any]] = {}
        self._pending_memory: dict[str, dict[str, Any]] = {}
        # 進入入門模式前用的工作區：切回完整模式時回到那裡，不是一律「全面」
        self.before_beginner: str | None = None
        # 報告截圖模式沒有功能區（畫面才乾淨），沒有按鈕可以切回去：記下從哪來，Esc 帶你回去
        self._before_report: str | None = None
        ctx.settings.changed.connect(self._on_setting_changed)
        self._memory_timer = QTimer(window)
        self._memory_timer.setSingleShot(True)
        self._memory_timer.timeout.connect(self.flush_memory)
        ctx.workspaces.reserved = lambda: {ctx.tr(b.title_key) for b in BUILTINS}

    # ── 清單 ───────────────────────────────────────────
    def entries(self) -> list[Entry]:
        out = [Entry(b.id, self.ctx.tr(b.title_key), True) for b in BUILTINS]
        user, _warnings = self.ctx.workspaces.list_user()
        out += [Entry(w.id, w.name, False) for w in user]
        return out

    def entry_at(self, index: int) -> Entry | None:
        entries = self.entries()
        return entries[index] if 0 <= index < len(entries) else None

    # ── 切換 ───────────────────────────────────────────
    def switch(self, entry_id: str) -> bool:
        # 保留工作區的逐面板過場；面板狀態沒有變時由 DockingHost 略過重繪。
        with workspace_transition(
            self.window, self.ctx, self.docking.docks, saved=entry_id.startswith("user.")
        ):
            switched = self._switch(entry_id)
            if switched:
                # 在過場取得新畫面之前對齊；後續的尺寸變動仍由各捲動區自行處理。
                sync_dock_fades(self.window)
            return switched

    def _on_setting_changed(self, key: str) -> None:
        if key == "ui.mode":
            self.enter_mode(self.ctx.settings.get(key))

    def leave_report(self) -> bool:
        """離開報告截圖模式，回到進來之前的工作區（沒記到或已被刪掉就回預設的「全面」）。"""
        if self.current != REPORT_WORKSPACE:
            return False
        target = self._before_report or DEFAULT_WORKSPACE
        self._before_report = None
        if not self.switch(target):
            self.switch(DEFAULT_WORKSPACE)
        return True

    def enter_mode(self, mode: str) -> None:
        """介面模式（ui.mode）換了，把版面一起帶過去。

        入門：切到入門工作區，並記下原本在哪。完整：只有目前還停在入門工作區時才切走
        （回到原本的、沒有就預設的「全面」）；使用者在入門模式自己換去別的工作區，就尊重他的選擇。
        """
        if mode == "beginner":
            if self.current != "builtin.beginner":
                self.before_beginner = self.current
                self.switch("builtin.beginner")
        else:
            # 即使中途手動換了工作區，這次的返回位置也已失效。
            target = self.before_beginner
            self.before_beginner = None
            if self.current == "builtin.beginner":
                # 上次關閉後，使用者工作區可能已從磁碟移除。失效的名稱直接退回全面。
                if (
                    not target
                    or target == "builtin.beginner"
                    or (
                        not self._is_builtin(target)
                        and target not in {e.id for e in self.entries()}
                    )
                ):
                    target = DEFAULT_WORKSPACE
                self.switch(target)

    # ── 內建工作區的記憶 ─────────────────────────────────
    def _memory_dir(self) -> Path:
        # 放在子資料夾裡：使用者工作區的清單只讀 workspaces\ 底下的 *.json，不會把這些當成工作區
        return self.ctx.paths.workspaces_dir / "_builtin"

    def _is_builtin(self, entry_id: str | None) -> bool:
        return entry_id is not None and any(b.id == entry_id for b in BUILTINS)

    def _snapshot(self) -> dict[str, Any]:
        """目前版面「使用者調過的部分」：上下比例、左中右欄寬、結果分頁、各面板自己的狀態、逐步檢視的位置。

        不存整個 QtAds 版面（restoreState 要 0.8 秒，切換工作區會變慢）；面板開哪些是工作區本身決定的，
        使用者調的是比例與分頁，這些才需要記。"""
        entry: dict[str, Any] = {
            "canvas_ratio": self.docking.canvas_ratio(),
            "canvas_ratio_auto": self.docking.ratio_is_automatic(),
        }
        columns = self.docking._find_column_splitter(self.docking.manager.rootSplitter())
        if columns is not None:
            sizes = [int(v) for v in columns.sizes()]
            total = sum(sizes)
            if total > 0 and len(sizes) > 1:
                entry["columns"] = [v / total for v in sizes]
        tab = self._results_tab()
        if tab is not None:
            entry["results_tab"] = tab
        try:
            entry["panel_states"] = self.docking.panel_states()
            json.dumps(entry["panel_states"])
        except (TypeError, ValueError):
            entry.pop("panel_states", None)
        insp = self.ctx.services.get("step_inspector")
        if insp is not None and insp.engaged:
            entry["step"] = int(insp.step)
        return entry

    def _results_tab(self) -> str | None:
        dock = self.docking.docks.get("results.histogram")
        try:
            area = dock.dockAreaWidget() if dock is not None else None
            current = area.currentDockWidget() if area is not None else None
            name = current.objectName() if current is not None else ""
        except (RuntimeError, AttributeError):
            return None
        # 「模型」也在結果區，但面板識別碼屬於 physics；不擴及其他 physics 面板。
        return name if name.startswith("results.") or name == "physics.model" else None

    def _remember_current(self, leaving_for: str) -> None:
        """離開目前的內建工作區之前，記下使用者調過的樣子（也寫進檔案，下次開程式還在）。"""
        current = self.current
        if not self._is_builtin(current) or current == leaving_for:
            return
        try:
            entry = self._snapshot()
            self._memory[current] = entry
            self._pending_memory[current] = entry
            self._memory_timer.start(200)
        except (TypeError, ValueError, RuntimeError):
            log.warning("記不下工作區的樣子：%s", current, exc_info=True)

    def flush_memory(self) -> None:
        """切換完成後再存磁碟；關閉視窗時也會明確呼叫，避免遺失最後一次切換。"""
        self._memory_timer.stop()
        pending, self._pending_memory = self._pending_memory, {}
        for entry_id, entry in pending.items():
            try:
                write_json(self._memory_dir() / f"{entry_id}.json", entry)
            except (OSError, TypeError, ValueError):
                log.warning("記不下工作區的樣子：%s", entry_id, exc_info=True)

    def _recall(self, entry_id: str) -> dict[str, Any] | None:
        entry = self._memory.get(entry_id)
        if entry is None:
            path = self._memory_dir() / f"{entry_id}.json"
            try:
                entry = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
            except (OSError, ValueError):
                entry = None
            if not isinstance(entry, dict):
                return None
            self._memory[entry_id] = entry
        return entry

    def forget_memory(self) -> None:
        """「重設版面」：忘掉所有內建工作區記下的樣子，回到預設。"""
        self._memory.clear()
        self._pending_memory.clear()
        self._memory_timer.stop()
        try:
            for path in self._memory_dir().glob("*.json"):
                path.unlink(missing_ok=True)
        except OSError:
            log.warning("清不掉工作區的記憶檔", exc_info=True)

    def _apply_remembered(self, entry: dict[str, Any], default_ratio: float | None = None) -> None:
        """切過去之後，把記下的比例、分頁、步進位置放回去。每一項都獨立：壞掉的資料略過那一項。
        default_ratio：這個工作區預設的比例；舊版沒有記比例是誰設的，不會比預設給結果更少。"""
        docking = self.docking
        ratio = entry.get("canvas_ratio")
        if isinstance(ratio, float) and 0.1 < ratio < 0.95:
            if "canvas_ratio_auto" not in entry and default_ratio is not None:
                ratio = min(ratio, default_ratio)
            docking.set_canvas_ratio(ratio, auto=entry.get("canvas_ratio_auto") is not False)
        fractions = entry.get("columns")
        columns = docking._find_column_splitter(docking.manager.rootSplitter())
        if (
            isinstance(fractions, list)
            and columns is not None
            and len(fractions) == len(columns.sizes())
            and all(type(f) in (int, float) and 0 <= f <= 1 for f in fractions)
            and any(fractions)
        ):
            # 和 _snapshot 一樣只算面板本身。把分隔把手算進去，Qt 每次會從
            # 中央欄扣掉多出來的寬度，來回切幾次就會愈來愈窄。
            total = sum(columns.sizes()) or self.window.width()
            with contextlib.suppress(TypeError, ValueError, RuntimeError):
                columns.setSizes([max(1, round(total * f)) for f in fractions])
        tab = entry.get("results_tab")
        if isinstance(tab, str) and docking.is_panel_open(tab):
            docking.docks[tab].raise_()
        states = entry.get("panel_states")
        if isinstance(states, dict):
            with contextlib.suppress(TypeError, ValueError, RuntimeError):
                docking.restore_panel_states(states)
        step = entry.get("step")
        insp = self.ctx.services.get("step_inspector")
        if isinstance(step, int) and insp is not None and docking.is_panel_open("results.steps"):
            with contextlib.suppress(TypeError, ValueError):
                insp.set_step(max(0, min(step, insp.last_step)))

    def _switch(self, entry_id: str) -> bool:
        self.docking.leave_maximized()
        self._remember_current(entry_id)
        workspace = next((b for b in BUILTINS if b.id == entry_id), None) or self._user(entry_id)
        if workspace is None:
            self.ctx.report_error("workspace.switch", ValueError(lmsg("gui.workspaces.01")))
            return False
        # 自訂版面也可能換主題。面板、比例與設定一起套用，不顯示中間狀態。
        was_enabled = self.window.updatesEnabled()
        self.window.setUpdatesEnabled(False)
        restored = True
        try:
            if isinstance(workspace, BuiltinWorkspace):
                recalled = self._recall(entry_id)
                tab = recalled.get("results_tab") if recalled else None
                self.docking.apply_panels(
                    self._panels_for(workspace), results_tab=tab if isinstance(tab, str) else None
                )
                if recalled is not None:
                    self._apply_remembered(recalled, workspace.canvas_ratio)
                elif workspace.canvas_ratio is not None:
                    self.docking.set_canvas_ratio(workspace.canvas_ratio, auto=True)
            else:
                # 保留目前主視窗尺寸，以免過場快照失效。
                restored = self.docking.restore_state(
                    workspace.layout, restore_window_geometry=False
                )
                if not restored:
                    self.docking.reset_layout()
            self._apply_overrides(workspace.overrides)
            if self.ctx.results.result is not None:
                self.docking.expand_results()  # 結果可能是在沒有結果區的工作區跑出來的
        finally:
            self.window.setUpdatesEnabled(was_enabled)
        if not restored:
            self.ctx.report_error(
                "workspace.switch",
                ValueError(lmsg("gui.workspaces.02")),
            )
        if entry_id == REPORT_WORKSPACE and self.current != REPORT_WORKSPACE:
            self._before_report = self.current
            notify = getattr(self.window, "notify_status", None)
            if notify is not None:
                notify("workspace.report.hint")
        self.current = entry_id
        self.changed.emit()
        return True

    def _panels_for(self, builtin) -> list[str]:
        """這組內建工作區要顯示的面板。外掛加的面板（不在 ALL_PANELS 裡）原本開著的就留著：
        切換工作區不該把使用者開的外掛面板關掉（報告截圖模式例外，它要乾淨）。"""
        if builtin.everything:
            return list(self.docking.docks)
        panels = list(builtin.panels)
        if builtin.keep_plugin_panels:
            panels += [
                pid
                for pid in self.docking.docks
                if pid not in ALL_PANELS and self.docking.is_panel_open(pid)
            ]
        return panels

    def infer_current(self) -> None:
        """依目前打開的面板，猜是哪一組內建工作區（程式剛啟動、還原上次版面後用）。

        沒有對得上的（使用者自己調過）就是 None，工具列的切換鈕全部不亮。
        """
        # 只比內建面板：外掛面板開不開，不影響「是哪一組」（切換時外掛面板會保留）
        builtin_ids = set(ALL_PANELS)
        opened = {
            pid
            for pid, dock in self.docking.docks.items()
            if pid in builtin_ids and not dock.isClosed()
        }
        current = None
        for b in BUILTINS:
            if set(b.panels) | {"circuit.canvas"} == opened:
                current = b.id
                break
        if current != self.current:
            self.current = current
            self.changed.emit()

    def reset_to_default(self) -> bool:
        """「重設版面」：回到目前介面模式的預設工作區（入門模式是入門版面，完整模式是「全面」；
        同時還原報告模式的主題覆寫），而且忘掉各個內建工作區記下的樣子，下次切過去也是預設的樣子。"""
        self.forget_memory()
        beginner = self.ctx.settings.get("ui.mode") == "beginner"
        try:
            return self.switch("builtin.beginner" if beginner else DEFAULT_WORKSPACE)
        finally:
            self.forget_memory()  # 離開目前的工作區時又記了一次，也要忘掉

    def _user(self, entry_id: str) -> UserWorkspace | None:
        name = entry_id.removeprefix("user.")
        return self.ctx.workspaces.get(name)

    def release_overrides(self) -> None:
        """把目前工作區的設定覆寫還原成原本的值（只在使用者沒有自己再改過時）。

        關閉程式前一定要呼叫：覆寫（例如報告截圖模式的紙本主題）是直接寫進設定的，設定一改就存檔，
        原本的值只記在記憶體裡；不還原的話，下次啟動就會停在被覆寫的值。
        """
        settings = self.ctx.settings
        changed = {key for key, value in self._applied.items() if settings.get(key) != value}
        # 主題和跟隨系統是一次選擇；只要改過其中一項，就不能還原另一半。
        theme_keys = {"appearance.theme", "appearance.follow_system"}
        if changed & theme_keys:
            changed.update(theme_keys)
        # 閘色等欄位的預設是「未指定」，不是可直接寫入的色碼；用 reset 還原。
        restore = {k: v for k, v in self._backup.items() if k not in changed}
        resets = self._applied.keys() - self._backup.keys() - changed
        settings.set_many(restore, resets)
        self._backup, self._applied = {}, {}

    def _apply_overrides(self, overrides: dict[str, Any]) -> None:
        """先把上一個工作區的覆寫還原，再套用新的。"""
        settings = self.ctx.settings
        self.release_overrides()
        # 手動換工作區不能切換介面模式，舊版或匯入的覆寫也不能觸發巢狀切換。
        if "ui.mode" in overrides:
            overrides = {key: value for key, value in overrides.items() if key != "ui.mode"}
        if "appearance.theme" in overrides or "appearance.follow_system" in overrides:
            # 舊工作區的明確主題優先於跟隨系統，但離開工作區後必須連同模式一起還原。
            overrides = {
                "appearance.theme": settings.get("appearance.theme"),
                "appearance.follow_system": False,
                **overrides,
            }
        if not overrides:
            return
        # 原本不存在的值離開時應刪除，不能把預設值當成手動設定寫回。局部欄位不在匯出清單中。
        saved = settings.export_values()
        backup = {
            key: settings.get(key)
            for key in overrides
            if key in saved or getattr(settings.specs.get(key), "local", False)
        }
        settings.set_many(overrides)
        self._backup, self._applied = backup, dict(overrides)

    # ── 儲存、刪除、改名 ────────────────────────────────
    def save_current(self, name: str, overrides: dict[str, Any] | None = None) -> None:
        layout = self.docking.save_state()
        self.ctx.workspaces.save(name, layout, overrides)
        self.current = f"user.{name.strip()}"
        self.changed.emit()

    def delete(self, entry_id: str) -> None:
        if entry_id.startswith("user."):
            self.ctx.workspaces.delete(entry_id.removeprefix("user."))
            if self.current == entry_id:
                self.current = None
            if self.before_beginner == entry_id:
                self.before_beginner = None
            if self._before_report == entry_id:
                self._before_report = None
            self.changed.emit()

    def rename(self, entry_id: str, new_name: str) -> None:
        self.ctx.workspaces.rename(entry_id.removeprefix("user."), new_name)
        if self.current == entry_id:
            self.current = f"user.{new_name.strip()}"
        if self.before_beginner == entry_id:
            self.before_beginner = f"user.{new_name.strip()}"
        if self._before_report == entry_id:
            self._before_report = f"user.{new_name.strip()}"
        self.changed.emit()

    # ── 命令用的互動流程 ─────────────────────────────────
    def prompt_and_save(self) -> bool:
        ctx = self.ctx
        name, ok = QInputDialog.getText(
            self.window, ctx.tr("workspace.save.title"), ctx.tr("workspace.save.prompt")
        )
        if not ok or not name.strip():
            return False
        if ctx.workspaces.get(name.strip()) is not None and not self._confirm_overwrite(
            name.strip()
        ):
            return False
        try:
            self.save_current(name)
        except (ValueError, OSError) as exc:
            ctx.report_error("workspace.save", exc)
            return False
        self._notify("status.workspace_saved", name=name.strip())
        return True

    def _confirm_overwrite(self, name: str) -> bool:
        box = QMessageBox(self.window)
        release_when_closed(box)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.ctx.tr("workspace.overwrite.title"))
        box.setText(self.ctx.tr("workspace.overwrite.body", name=name))
        yes = box.addButton(
            self.ctx.tr("workspace.overwrite.yes"), QMessageBox.ButtonRole.AcceptRole
        )
        box.addButton(self.ctx.tr("template.dialog.close"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    def prompt_and_switch(self) -> bool:
        entries = self.entries()
        titles = [e.title for e in entries]
        title, ok = QInputDialog.getItem(
            self.window,
            self.ctx.tr("workspace.switch.title"),
            self.ctx.tr("workspace.switch.prompt"),
            titles,
            0,
            False,
        )
        return ok and self.switch(entries[titles.index(title)].id)

    def _notify(self, key: str, **kwargs: str) -> None:
        notify = self.ctx.services.get("notify_status")
        if notify is not None:
            notify(key, **kwargs)


class WorkspaceDialog(MotionDialog):
    """工作區管理頁：切換、另存目前版面、重新命名、刪除。內建的幾組只能切換。"""

    def __init__(self, manager: WorkspaceManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.manager, self.ctx = manager, manager.ctx
        self.setObjectName("WorkspaceDialog")
        self.setWindowTitle(self.ctx.tr("workspace.manage.title"))
        self.resize(460, 380)
        layout = QVBoxLayout(self)
        intro = QLabel(self.ctx.tr("workspace.manage.intro"))
        intro.setWordWrap(True)
        intro.setProperty("qcsRole", "muted")
        layout.addWidget(intro)
        self.list = QListWidget()
        self.list.setObjectName("WorkspaceList")
        self.list.itemDoubleClicked.connect(lambda _i: self.switch_selected())
        self.list.currentItemChanged.connect(lambda *_: self._update_buttons())
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.switch_button = self._button(
            "workspace.manage.switch", self.switch_selected, "WsSwitch"
        )
        self.save_button = self._button("workspace.manage.save", self.save_as, "WsSave")
        self.rename_button = self._button(
            "workspace.manage.rename", self.rename_selected, "WsRename"
        )
        self.delete_button = self._button(
            "workspace.manage.delete", self.delete_selected, "WsDelete"
        )
        for b in (self.switch_button, self.save_button, self.rename_button, self.delete_button):
            row.addWidget(b)
        layout.addLayout(row)
        self.message = QLabel("")
        self.message.setProperty("qcsRole", "muted")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.fill()

    def _button(self, key: str, handler, name: str) -> QPushButton:
        b = QPushButton(self.ctx.tr(key))
        b.setObjectName(name)
        b.clicked.connect(lambda _c=False: handler())
        return b

    def fill(self, select: str | None = None) -> None:
        self.list.clear()
        for e in self.manager.entries():
            suffix = self.ctx.tr("workspace.manage.builtin") if e.builtin else ""
            item = QListWidgetItem(f"{e.title}{suffix}")
            # 目前的工作區在文字前面放一顆圓點；其他列放同樣大小的空白圖示，文字才會對齊
            # （原本用「● 」與空白字元當前綴，兩者寬度不同，文字歪掉）
            item.setIcon(self._marker(e.id == self.manager.current))
            item.setData(Qt.ItemDataRole.UserRole, e.id)
            item.setData(Qt.ItemDataRole.UserRole + 1, e.builtin)
            self.list.addItem(item)
            if e.id == select:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self._update_buttons()

    def _marker(self, on: bool) -> QIcon:
        size = 10
        icon = QIcon()
        for mode, role in (
            (QIcon.Mode.Normal, QPalette.ColorRole.Text),
            (QIcon.Mode.Selected, QPalette.ColorRole.HighlightedText),
        ):
            pix = QPixmap(size * 2, size * 2)  # 兩倍大：高解析螢幕上不會糊
            pix.setDevicePixelRatio(2.0)
            pix.fill(Qt.GlobalColor.transparent)
            if on:
                painter = QPainter(pix)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(self.palette().color(role)))
                painter.drawEllipse(QRectF(1.5, 1.5, size - 3, size - 3))
                painter.end()
            icon.addPixmap(pix, mode)
        return icon

    def selected(self) -> tuple[str, bool] | None:
        item = self.list.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole), bool(item.data(Qt.ItemDataRole.UserRole + 1))

    def _update_buttons(self) -> None:
        sel = self.selected()
        self.switch_button.setEnabled(sel is not None)
        editable = sel is not None and not sel[1]
        self.rename_button.setEnabled(editable)
        self.delete_button.setEnabled(editable)

    def switch_selected(self) -> None:
        sel = self.selected()
        if sel is not None and self.manager.switch(sel[0]):
            self.message.setText("")
            self.fill(select=sel[0])

    def save_as(self) -> None:
        if self.manager.prompt_and_save():
            self.message.setText("")
            self.fill(select=self.manager.current)

    def rename_selected(self) -> None:
        sel = self.selected()
        if sel is None or sel[1]:
            return
        old = sel[0].removeprefix("user.")
        new, ok = QInputDialog.getText(
            self,
            self.ctx.tr("workspace.rename.title"),
            self.ctx.tr("workspace.save.prompt"),
            text=old,
        )
        if not ok or not new.strip():
            return
        try:
            self.manager.rename(sel[0], new)
        except (ValueError, OSError) as exc:
            self.message.setText(str(exc))
            return
        self.message.setText("")
        self.fill(select=f"user.{new.strip()}")

    def delete_selected(self) -> None:
        sel = self.selected()
        if sel is None or sel[1]:
            return
        item = self.list.currentItem()
        name = item.text() if item is not None else sel[0]
        if not hold_confirm.confirm_hold(
            self.ctx,
            self,
            self.ctx.tr("workspace.manage.delete"),
            self.ctx.tr("workspace.confirm_delete", name=name),
            self.ctx.tr("hold.action.delete"),
        ):
            return
        self.manager.delete(sel[0])
        self.message.setText("")
        self.fill()
