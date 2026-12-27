"""外掛管理頁：清單、啟用與停用、錯誤說明、開啟外掛資料夾。

外掛本身由 app/plugins.py 的 PluginHost 載入與卸載；這裡只是它的操作介面。
啟用或停用後，外掛註冊的閘、面板、命令、設定會立刻出現或消失，不需要重新啟動。

外掛是會在這台電腦上執行的 Python 程式，所以啟用前一定先問使用者（說明風險）。
新放進資料夾的外掛預設是停用的（D7）；安全模式（啟動時按住 Shift）整次不載入外掛。
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.plugins import API_VERSION, PluginInfo, PluginInUseError
from qcs.gui.metrics import PLUGINS_LIST_MAX_WIDTH
from qcs.gui.motion import MotionDialog

STATUS_KEYS = {
    "enabled": "plugins.status.enabled",
    "disabled": "plugins.status.disabled",
    "failed": "plugins.status.failed",
    "incompatible": "plugins.status.incompatible",
}


def open_folder(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(folder)
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def explain_status(ctx: AppContext, info: PluginInfo) -> str:
    """狀態的白話說明（技術細節另外收在下面）。"""
    if info.status == "failed":
        return ctx.tr("plugins.error.failed")
    if info.status == "incompatible":
        return ctx.tr(
            "plugins.error.incompatible", theirs=info.api_version or "?", ours=API_VERSION
        )
    return ""


class PluginsDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.host = ctx.plugins
        self.setObjectName("PluginsDialog")
        self.setWindowTitle(ctx.tr("plugins.title"))
        self.resize(820, 560)
        self.confirm_enable = self._ask_enable  # 測試可以換掉

        layout = QVBoxLayout(self)
        intro = QLabel(ctx.tr("plugins.intro"))
        intro.setObjectName("PluginsIntro")
        intro.setWordWrap(True)
        intro.setProperty("qcsRole", "muted")
        layout.addWidget(intro)
        self.safe_banner = QLabel(ctx.tr("plugins.safe_mode"))
        self.safe_banner.setObjectName("PluginsSafeBanner")
        self.safe_banner.setWordWrap(True)
        self.safe_banner.setProperty("qcsRole", "warning")
        # 先放進對話框再決定顯不顯示：還沒有父元件就設成可見，會先開成獨立的視窗
        layout.addWidget(self.safe_banner)
        self.safe_banner.setVisible(bool(ctx.services.get("safe_mode")))

        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setObjectName("PluginsList")
        self.list.setMaximumWidth(PLUGINS_LIST_MAX_WIDTH)
        self.list.currentRowChanged.connect(self._show_details)
        body.addWidget(self.list)

        detail = QVBoxLayout()
        self.name_label = QLabel()
        self.name_label.setObjectName("PluginName")
        self.name_label.setProperty("qcsRole", "title")
        self.name_label.setWordWrap(True)
        detail.addWidget(self.name_label)
        self.status_label = QLabel()
        self.status_label.setObjectName("PluginStatus")
        detail.addWidget(self.status_label)
        self.explain_label = QLabel()
        self.explain_label.setObjectName("PluginExplain")
        self.explain_label.setWordWrap(True)
        self.explain_label.setProperty("qcsRole", "warning")
        detail.addWidget(self.explain_label)
        self.technical_label = QLabel()
        self.technical_label.setObjectName("PluginTechnical")
        self.technical_label.setWordWrap(True)
        self.technical_label.setProperty("qcsRole", "muted")
        self.technical_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail.addWidget(self.technical_label)
        self.description_label = QLabel()
        self.description_label.setObjectName("PluginDescription")
        self.description_label.setWordWrap(True)
        detail.addWidget(self.description_label)
        self.meta_label = QLabel()
        self.meta_label.setObjectName("PluginMeta")
        self.meta_label.setWordWrap(True)
        self.meta_label.setProperty("qcsRole", "muted")
        self.meta_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail.addWidget(self.meta_label)
        self.provides_label = QLabel()
        self.provides_label.setObjectName("PluginProvides")
        self.provides_label.setWordWrap(True)
        detail.addWidget(self.provides_label)
        detail.addStretch(1)

        buttons = QHBoxLayout()
        self.toggle_button = QPushButton()
        self.toggle_button.setObjectName("PluginToggle")
        self.toggle_button.clicked.connect(self.toggle_current)
        buttons.addWidget(self.toggle_button)
        self.reload_button = QPushButton(ctx.tr("plugins.reload"))
        self.reload_button.setObjectName("PluginReload")
        self.reload_button.setToolTip(ctx.tr("plugins.reload.tip"))
        self.reload_button.clicked.connect(self.reload_current)
        buttons.addWidget(self.reload_button)
        buttons.addStretch(1)
        detail.addLayout(buttons)
        body.addLayout(detail, 1)
        layout.addLayout(body, 1)

        self.empty_label = QLabel(ctx.tr("plugins.empty"))
        self.empty_label.setObjectName("PluginsEmpty")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        bottom = QHBoxLayout()
        self.folder_button = QPushButton(ctx.tr("plugins.open_folder"))
        self.folder_button.setObjectName("PluginsFolder")
        self.folder_button.clicked.connect(lambda: open_folder(ctx.paths.user_plugins_dir))
        bottom.addWidget(self.folder_button)
        self.rescan_button = QPushButton(ctx.tr("plugins.rescan"))
        self.rescan_button.setObjectName("PluginsRescan")
        self.rescan_button.clicked.connect(self.rescan)
        bottom.addWidget(self.rescan_button)
        bottom.addStretch(1)
        layout.addLayout(bottom)

        self.refresh()

    # ── 清單與詳細資料 ─────────────────────────────────
    def plugins(self) -> list[PluginInfo]:
        return (
            sorted(self.host.plugins.values(), key=lambda i: (i.name.lower(), i.id))
            if self.host
            else []
        )

    def current(self) -> PluginInfo | None:
        item = self.list.currentItem()
        if item is None or self.host is None:
            return None
        return self.host.plugins.get(item.data(Qt.ItemDataRole.UserRole))

    def refresh(self, select: str | None = None) -> None:
        keep = select or (self.current().id if self.current() else None)
        self.list.blockSignals(True)
        self.list.clear()
        for info in self.plugins():
            status = self.ctx.tr(STATUS_KEYS[info.status])
            item = QListWidgetItem(f"{info.name}\n{status}")
            item.setData(Qt.ItemDataRole.UserRole, info.id)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.empty_label.setVisible(self.list.count() == 0)
        row = next(
            (
                i
                for i in range(self.list.count())
                if self.list.item(i).data(Qt.ItemDataRole.UserRole) == keep
            ),
            0 if self.list.count() else -1,
        )
        self.list.setCurrentRow(row)
        self._show_details()

    def _show_details(self, *_args) -> None:
        ctx, info = self.ctx, self.current()
        has = info is not None
        for label in (
            self.name_label, self.status_label, self.explain_label, self.technical_label,
            self.description_label, self.meta_label, self.provides_label,
        ):  # fmt: skip
            label.setVisible(has)
        self.toggle_button.setVisible(has)
        self.reload_button.setVisible(has)
        if info is None:
            return
        self.name_label.setText(info.name)
        self.status_label.setText(
            ctx.tr("plugins.status.line", status=ctx.tr(STATUS_KEYS[info.status]))
        )
        explain = explain_status(ctx, info)
        self.explain_label.setText(explain)
        self.explain_label.setVisible(bool(explain))
        technical = ctx.tr("plugins.error.detail", detail=info.error) if info.error else ""
        self.technical_label.setText(technical)
        self.technical_label.setVisible(bool(technical))
        self.description_label.setText(info.description or ctx.tr("plugins.no_description"))
        meta = [ctx.tr("plugins.meta.version", version=info.version or "?")]
        if info.author:
            meta.append(ctx.tr("plugins.meta.author", author=info.author))
        meta += [
            ctx.tr("plugins.meta.id", id=info.id),
            ctx.tr("plugins.meta.path", path=str(info.path)),
        ]
        self.meta_label.setText("\n".join(meta))
        if info.status == "enabled":
            lines = info.registered or [ctx.tr("plugins.provides.nothing")]
            self.provides_label.setText(
                ctx.tr("plugins.provides") + "\n" + "\n".join(f"・{x}" for x in lines)
            )
        else:
            self.provides_label.setText(ctx.tr("plugins.provides.after_enable"))
        blocked = bool(ctx.services.get("safe_mode")) or info.status == "incompatible"
        if info.status == "enabled":
            self.toggle_button.setText(ctx.tr("plugins.disable"))
        elif info.status == "failed":
            self.toggle_button.setText(ctx.tr("plugins.retry"))
        else:
            self.toggle_button.setText(ctx.tr("plugins.enable"))
        enabling = info.status != "enabled"
        self.toggle_button.setEnabled(not (blocked and enabling))
        self.reload_button.setVisible(info.status == "enabled")
        self.reload_button.setEnabled(not bool(ctx.services.get("safe_mode")))

    # ── 動作 ───────────────────────────────────────────
    def _ask_enable(self, info: PluginInfo) -> bool:
        answer = QMessageBox.question(
            self,
            self.ctx.tr("plugins.confirm.title"),
            self.ctx.tr("plugins.confirm.text", name=info.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def toggle_current(self) -> None:
        info = self.current()
        if info is None or self.host is None:
            return
        if info.status == "enabled":
            self._disable(info)
        else:
            if not self.confirm_enable(info):
                return
            self.host.enable(info.id)  # 載入失敗不會丟例外，會標成「載入失敗」並在詳細資料說明
            self.refresh(select=info.id)

    def _disable(self, info: PluginInfo) -> bool:
        try:
            self.host.disable(info.id)
        except PluginInUseError as exc:
            QMessageBox.warning(self, self.ctx.tr("plugins.in_use.title"), str(exc))
            return False
        self.refresh(select=info.id)
        return True

    def reload_current(self) -> None:
        """停用再啟用：改了外掛的程式碼之後，不用重新啟動程式就能看到效果（寫外掛時用）。"""
        info = self.current()
        if info is None or info.status != "enabled":
            return
        if self._disable(info):
            self.host.enable(info.id)
            self.refresh(select=info.id)

    def rescan(self) -> None:
        if self.host is not None:
            self.host.discover()
        self.refresh()
