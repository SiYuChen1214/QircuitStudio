"""在獨立行程裡從命令面板執行「新增專案」，給閃退回歸測試用（閃退會帶走整個行程）。

用法：python _palette_helper.py <click|double|enter> <cancel|save|discard> <假的程式資料夾>
印出 JSON：詢問視窗跳出幾次、存檔幾次、剩下幾個閘。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from qcs.app.edits import AddOperation
from qcs.app.paths import resolve_paths
from qcs.app.startup import load_user_data
from qcs.gui.app import build_context
from qcs.gui.main_window import MainWindow
from qcs.gui.startup import load_qiskit
from qcs.gui.theme.engine import ThemeEngine

BUTTONS = {
    "cancel": QMessageBox.ButtonRole.RejectRole,
    "save": QMessageBox.ButtonRole.AcceptRole,
    "discard": QMessageBox.ButtonRole.DestructiveRole,
}


def main() -> None:
    how, answer, program = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    app = QApplication([])
    app.setStyle("Fusion")
    load_qiskit()
    ctx, _ = build_context(resolve_paths(program=program), gui=True)
    load_user_data(ctx)
    ThemeEngine(app, ctx).apply()
    window = MainWindow(ctx)
    window.show()
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("cx", (0, 1)))
    gates = len(ctx.document.model.operations)

    result = {"prompts": 0, "saves": 0, "before": gates}
    window.files.save = lambda: result.__setitem__("saves", result["saves"] + 1) or True

    answered: list[QMessageBox] = []

    def press(box: QMessageBox) -> None:
        next(b for b in box.buttons() if box.buttonRole(b) == BUTTONS[answer]).click()

    def watch_prompt() -> None:
        box = app.activeModalWidget()
        if isinstance(box, QMessageBox) and box not in answered:
            answered.append(box)
            result["prompts"] += 1
            # 像真人一樣過一下才按：命令面板的關閉動畫要在詢問視窗開著時走完，才會重現閃退
            QTimer.singleShot(1000, lambda: press(box))

    watching = QTimer(interval=50, timeout=watch_prompt)
    watching.start()

    def run() -> None:
        window.open_palette()
        palette = window._palette
        palette.input.setText(ctx.command_title(ctx.commands.get("file.new")))
        assert palette.visible_command_ids()[0] == "file.new"
        app.processEvents()
        view = palette.list
        point = view.visualItemRect(view.item(0)).center()
        if how == "enter":
            QTest.keyClick(palette.input, Qt.Key.Key_Return)
            return
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        if how == "double":  # 第一下已經關掉面板的話，第二下不該再執行一次
            QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)

    def report() -> None:
        result["after"] = len(ctx.document.model.operations)
        print(json.dumps(result), flush=True)
        # 要正常關閉、停掉背景執行緒：直接 os._exit 在 Windows 上偶爾會以 0xC0000005 結束
        window.files.prompt_unsaved = lambda: "discard"
        watching.stop()
        window.close()
        app.quit()

    QTimer.singleShot(0, run)
    QTimer.singleShot(3000, report)
    app.exec()


if __name__ == "__main__":
    main()
