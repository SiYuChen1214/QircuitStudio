"""在「獨立的新行程」裡模擬一次完整的啟動與關閉，給重新啟動測試用。

用法：python _restart_helper.py <save|check> <假的程式資料夾>
- save：開視窗、隱藏「機率直方圖」面板、關閉視窗（會自動存版面）
- check：開視窗，印出目前開著的面板 id（JSON）
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from qcs.app.paths import resolve_paths
from qcs.app.startup import load_user_data
from qcs.gui.app import build_context
from qcs.gui.main_window import MainWindow
from qcs.gui.theme.engine import ThemeEngine


def main() -> None:
    mode, program = sys.argv[1], Path(sys.argv[2])
    paths = resolve_paths(program=program)
    app = QApplication([])
    app.setStyle("Fusion")
    ctx, _ = build_context(paths, gui=True)
    load_user_data(ctx)
    ThemeEngine(app, ctx).apply()
    window = MainWindow(ctx)
    window.show()
    app.processEvents()
    if mode == "save":
        window.docking.hide_panel("results.histogram")
        app.processEvents()
        window.close()
        print(json.dumps({"saved": True}))
    else:
        print(json.dumps({"open": window.docking.open_panel_ids()}))
        window.close()


if __name__ == "__main__":
    main()
