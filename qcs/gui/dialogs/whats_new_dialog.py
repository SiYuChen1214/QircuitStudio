"""「更新內容」：每個版本改了什麼（白話版），新的在上面。資料在 qcs/app/whats_new.json。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QFrame,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from qcs import __version__
from qcs.app.context import AppContext
from qcs.app.whats_new import ReleaseNotes, load_notes
from qcs.gui.metrics import space
from qcs.gui.motion import MotionDialog


class WhatsNewDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("WhatsNewDialog")
        self.setWindowTitle(ctx.tr("whatsnew.title"))
        self.resize(560, 600)
        self.notes = load_notes(ctx.catalog.language)

        root = QVBoxLayout(self)
        root.addWidget(QLabel(ctx.tr("whatsnew.current", version=__version__)))
        self.scroll = QScrollArea()
        self.scroll.setObjectName("WhatsNewScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self.body_layout = QVBoxLayout(body)
        self.body_layout.setSpacing(space(ctx, 3))
        for note in self.notes:
            self._add_release(note)
        self.body_layout.addStretch(1)
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(
            ctx.tr("template.dialog.close")
        )
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _add_release(self, note: ReleaseNotes) -> None:
        ctx = self.ctx
        title = f"v{note.version}" + (f"　{note.date}" if note.date else "")
        if note.version == __version__:
            title += "　" + ctx.tr("whatsnew.installed")
        heading = QLabel(title)
        heading.setProperty("qcsRole", "heading")
        self.body_layout.addWidget(heading)
        for key, items in (("whatsnew.new", note.new), ("whatsnew.fixed", note.fixed)):
            if not items:
                continue
            label = QLabel(ctx.tr(key))
            label.setProperty("qcsRole", "muted")
            self.body_layout.addWidget(label)
            for text in items:
                row = QLabel("•  " + text)
                row.setWordWrap(True)
                row.setTextFormat(Qt.TextFormat.PlainText)  # 內容是純文字：不當成 HTML 解讀
                row.setObjectName("WhatsNewItem")
                self.body_layout.addWidget(row)
