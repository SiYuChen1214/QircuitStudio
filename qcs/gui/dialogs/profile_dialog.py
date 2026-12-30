"""匯出與匯入設定檔（.qcsprofile）。邏輯在 app/profile.py；這裡只負責問使用者、顯示結果。

匯入流程：選檔 → 驗證（壞了就用白話說明）→ 預覽視窗（每一類有幾個、勾選要匯入哪些，
說明哪些會被取代、哪些是加進來）→ 備份目前的設定 → 套用 → 顯示結果與警告。
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.profile import (
    CATEGORIES,
    SUFFIX,
    ApplyReport,
    Profile,
    ProfileError,
    apply_profile,
    build_profile,
    load_profile,
    save_profile,
)
from qcs.core.messages import lmsg
from qcs.gui.dialogs import release_when_closed
from qcs.gui.motion import MotionDialog

# 這幾類是「取代」，其他是「加進來（同名覆蓋）」
REPLACED = {"settings", "keymap"}


def format_profile_time(raw: str) -> str:
    """ISO 8601 時間改成本地時間格式（YYYY-MM-DD HH:MM:SS）；無法解析時原樣回傳。"""
    text = raw.strip()
    if not text:
        return "?"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return text
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def summary_text(
    ctx: AppContext, counts: dict[str, int], *, include_zero_keymap: bool = False
) -> str:
    parts = [
        ctx.tr(f"profile.cat.{c}", n=counts[c])
        for c in CATEGORIES
        if c in counts and (counts[c] or (include_zero_keymap and c == "keymap"))
    ]
    return lmsg("app.style.themes.05").join(parts) if parts else ctx.tr("profile.empty")


def export_profile(
    ctx: AppContext, parent: QWidget | None, path: Path | None = None
) -> Path | None:
    """問存到哪裡（測試可以直接給 path），寫檔，說明包含什麼、不包含什麼。"""
    if path is None:
        default = ctx.export_start_dir() / f"QircuitStudio-{date.today():%Y%m%d}{SUFFIX}"
        chosen, _ = QFileDialog.getSaveFileName(
            parent, ctx.tr("profile.export.title"), str(default), ctx.tr("profile.filter")
        )
        if not chosen:
            return None
        path = Path(chosen)
    try:
        profile = build_profile(ctx)
        saved = save_profile(path, profile)
    except OSError as exc:
        ctx.report_error("profile.export", exc)
        return None
    QMessageBox.information(
        parent,
        ctx.tr("profile.export.title"),
        ctx.tr("profile.export.done", path=str(saved), summary=summary_text(ctx, profile.counts()))
        + "\n\n"
        + ctx.tr("profile.not_included"),
    )
    return saved


class ProfileImportDialog(MotionDialog):
    def __init__(
        self, ctx: AppContext, profile: Profile, path: Path, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.ctx, self.profile, self.path = ctx, profile, path
        self.report: ApplyReport | None = None
        self.setObjectName("ProfileImportDialog")
        self.setWindowTitle(ctx.tr("profile.import.title"))
        self.resize(560, 0)
        layout = QVBoxLayout(self)
        origin = ctx.tr(
            "profile.import.origin",
            file=path.name,
            version=profile.app_version or "?",
            created=format_profile_time(profile.created),
        )
        head = QLabel(origin)
        head.setWordWrap(True)
        layout.addWidget(head)
        layout.addWidget(QLabel(ctx.tr("profile.import.pick")))
        self.boxes: dict[str, QCheckBox] = {}
        counts = profile.counts()
        for category in CATEGORIES:
            n = counts[category]
            how = ctx.tr("profile.how.replace" if category in REPLACED else "profile.how.add")
            box = QCheckBox(
                lmsg(
                    "gui.dialogs.profile_dialog.01",
                    n=ctx.tr(f"profile.cat.{category}", n=n),
                    how=how,
                )
            )
            box.setObjectName(f"ProfileCat_{category}")
            box.setChecked(n > 0)
            # 快捷鍵是「取代」：即使備份裡是 0 項，也允許勾選以還原清空後來新增的快捷鍵
            box.setEnabled(n > 0 or category == "keymap")
            names = profile.names(category)
            if names:
                box.setToolTip("\n".join(names[:30]) + ("\n…" if len(names) > 30 else ""))
            self.boxes[category] = box
            layout.addWidget(box)
        note = QLabel(ctx.tr("profile.import.note"))
        note.setWordWrap(True)
        note.setProperty("qcsRole", "muted")
        layout.addWidget(note)
        if profile.enabled_plugins:
            plugins = QLabel(
                ctx.tr(
                    "profile.import.plugins",
                    plugins=lmsg("app.style.themes.05").join(profile.enabled_plugins),
                )
            )
            plugins.setObjectName("ProfilePlugins")
            plugins.setWordWrap(True)
            plugins.setProperty("qcsRole", "muted")
            layout.addWidget(plugins)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(ctx.tr("profile.import.go"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            ctx.tr("template.dialog.close")
        )
        self.buttons.accepted.connect(self.apply)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        for box in self.boxes.values():
            box.toggled.connect(self._update_ok)
        self._update_ok()

    def chosen(self) -> set[str]:
        return {c for c, box in self.boxes.items() if box.isChecked() and box.isEnabled()}

    def _update_ok(self, *_args) -> None:
        self.ok_button.setEnabled(bool(self.chosen()))

    def apply(self) -> None:
        ctx = self.ctx
        try:
            report = apply_profile(ctx, self.profile, self.chosen())
        except OSError as exc:
            ctx.report_error("profile.import", exc)
            return
        self.report = report
        theme = ctx.services.get("theme")
        if theme is not None and (report.themes_changed or report.snippets_changed):
            theme.reload_themes()  # 新主題出現在清單、片段重新掃描
            theme.apply()
        self.accept()
        self.show_result(report)

    def show_result(self, report: ApplyReport) -> None:
        ctx = self.ctx
        lines = [
            ctx.tr(
                "profile.result.done",
                summary=summary_text(ctx, report.applied, include_zero_keymap=True),
            )
        ]
        if report.backup is not None:
            lines.append(ctx.tr("profile.result.backup", path=str(report.backup)))
        launched = ctx.services.get("ui_scale_at_launch")
        if launched is not None and ctx.settings.get("appearance.scale") != launched:
            lines.append(ctx.tr("profile.result.restart"))
        if report.skipped:
            shown_skip = report.skipped[:8]
            more_skip = len(report.skipped) - len(shown_skip)
            lines.append(ctx.tr("profile.result.skipped", n=len(report.skipped)))
            lines += [f"・{s}" for s in shown_skip]
            if more_skip > 0:
                lines.append(ctx.tr("profile.result.more", n=more_skip))
        if report.warnings:
            shown = report.warnings[:8]
            more = len(report.warnings) - len(shown)
            lines.append(ctx.tr("profile.result.warnings", n=len(report.warnings)))
            lines += [f"・{w}" for w in shown]
            if more > 0:
                lines.append(ctx.tr("profile.result.more", n=more))
        self.result_text = "\n".join(lines)
        box = QMessageBox(
            QMessageBox.Icon.Warning if report.warnings else QMessageBox.Icon.Information,
            ctx.tr("profile.import.title"),
            self.result_text,
            QMessageBox.StandardButton.Ok,
            self.parent(),
        )
        box.setObjectName("ProfileResult")
        release_when_closed(box)
        ctx.services["profile_result"] = box
        box.open()


def import_profile(
    ctx: AppContext, parent: QWidget | None, path: Path | None = None
) -> ProfileImportDialog | None:
    """問要匯入哪個檔（測試可以直接給 path），驗證，開預覽視窗。壞檔用白話說明後回傳 None。"""
    if path is None:
        chosen, _ = QFileDialog.getOpenFileName(
            parent, ctx.tr("profile.import.title"), str(Path.home()), ctx.tr("profile.filter")
        )
        if not chosen:
            return None
        path = Path(chosen)
    try:
        profile = load_profile(path)
    except ProfileError as exc:
        QMessageBox.warning(
            parent, ctx.tr("profile.import.title"), ctx.tr("profile.import.bad", reason=str(exc))
        )
        return None
    dialog = ProfileImportDialog(ctx, profile, path, parent)
    ctx.services["profile_dialog"] = dialog
    dialog.open()
    return dialog
