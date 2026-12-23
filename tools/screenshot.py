"""自動截圖：用暫存資料夾開一個視窗，存成 docs/screenshots 裡的圖。

用法：在專案資料夾執行 .venv/Scripts/python.exe tools/screenshot.py 階段名稱
會短暫在螢幕上出現一個視窗（用真實平台才有中文字型，離屏模式字會變方框）。
階段名稱不是 phase0 時，會先載入 Bell 範本、套用作業設定並執行一次，讓圖裡有結果。
"""

import sys
import tempfile
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # 直接執行時只會到 tools/ 找模組

from qcs.app.paths import resolve_paths
from qcs.gui.app import build_context
from qcs.gui.early import prepare_application
from qcs.gui.main_window import MainWindow
from qcs.gui.theme.engine import ThemeEngine
from tests.preset import apply_bell_noise_preset

OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"


def main(stage: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    paths = resolve_paths(program=Path(tempfile.mkdtemp()))
    app = QApplication([])
    app.setStyle("Fusion")
    prepare_application()
    ctx, _ = build_context(paths, gui=True)
    # 換主題的過場會先蓋著舊畫面，程式碼框的底緣漸淡會取到舊主題的顏色
    ctx.settings.set("appearance.motion", "off")
    ThemeEngine(app, ctx).apply()
    window = MainWindow(ctx, restore_layout=False)
    window.resize(1360, 820)
    window.show()
    app.processEvents()
    window.show_engine_versions()
    if stage != "phase0":
        ctx.run_command("template.load.bell.phi_plus")
        apply_bell_noise_preset(ctx)
        if stage == "phase2c":  # 第 2 階段第 3 批：測量、重置、隔板、條件、多控制 X
            from qcs.app.edits import AddOperation, AddQubit, ClearCircuit

            ctx.document.execute(ClearCircuit())
            ctx.document.execute(AddQubit())
            ctx.document.execute(AddOperation("h", (0,)))
            ctx.document.execute(AddOperation("barrier", (0, 1, 2)))
            ctx.document.execute(AddOperation("measure", (0,)))
            cond = AddOperation("x", (1,), condition=(0, 1))
            ctx.document.execute(cond)
            ctx.document.execute(AddOperation("reset", (2,)))
            ctx.document.execute(AddOperation("mcx", (0, 1, 2)))
            ctx.document.execute(AddOperation("measure", (1,)))
            ctx.document.execute(AddOperation("measure", (2,)))
            ctx.selection.set({cond.created_id})
        elif stage == "phase2d":  # 第 2 階段第 3 批 3b-1：範本庫
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QSpinBox

            from qcs.gui.dialogs.template_dialog import TemplateDialog

            dialog = TemplateDialog(ctx, window)
            for row in range(dialog.list.count()):
                item = dialog.list.item(row)
                if item.data(Qt.ItemDataRole.UserRole) == "grover":
                    dialog.list.setCurrentItem(item)
            dialog.findChild(QSpinBox, "TemplateParam_n").setValue(4)
            dialog.findChild(QSpinBox, "TemplateParam_target").setValue(9)
            dialog.show()
            app.processEvents()
            dialog.grab().save(str(OUT / f"{stage}-dialog.png"))
            dialog.load_current()
            app.processEvents()
        elif stage != "phase1":  # 第 2 階段起：多放幾個含參數的閘，展示屬性面板
            from qcs.app.edits import AddOperation, SetVariable

            ctx.document.execute(SetVariable("theta", 0.8))
            edit = AddOperation("ry", (1,), params=("theta*2",))
            ctx.document.execute(edit)
            ctx.document.execute(AddOperation("rx", (0,)))
            ctx.document.execute(AddOperation("crz", (0, 1), params=("pi/4",)))
            ctx.selection.set({edit.created_id})
        ctx.run_command("sim.run")
        deadline = time.time() + 120
        while ctx.results.result is None and time.time() < deadline:
            app.processEvents()
            time.sleep(0.05)
        for _ in range(20):  # 讓圖表有時間畫完
            app.processEvents()
            time.sleep(0.05)
    for mode in ("light", "dark"):
        ctx.settings.set_many(
            {"appearance.theme": f"studio-{mode}", "appearance.follow_system": False}
        )
        for _ in range(10):
            app.processEvents()
            time.sleep(0.03)
        window.grab().save(str(OUT / f"{stage}-{mode}.png"))
    ctx.run_command("view.command_palette")
    app.processEvents()
    ctx.services["window"]._palette.input.setText("主題")
    app.processEvents()
    ctx.services["window"]._palette.grab().save(str(OUT / f"{stage}-palette.png"))
    print("已存到", OUT)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "phase0")
