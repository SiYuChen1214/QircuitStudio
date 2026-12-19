"""用實際的 Qt 拖放事件錄製入門教學 GIF。在專案根目錄執行 python -m tools.record_bell。"""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QAbstractButton, QLabel

from qcs.gui.canvas.scene import column_x, wire_y
from qcs.gui.canvas.view import MIME_GATE
from tools.screenshot_docs import OUT, Env, boot, pump, wait_until


def record(env: Env) -> None:
    ctx, window = env.ctx, env.window
    ctx.settings.set("appearance.motion", "off")
    ctx.run_command("ui.mode.beginner")
    window.resize(1160, 748)
    palette = window.docking.docks["gates.palette"].widget()
    view = ctx.services["canvas_view"]
    frames: list[Image.Image] = []
    durations: list[int] = []

    def capture(ms: int) -> None:
        env.app.processEvents()
        frames.append(Image.fromqimage(window.grab().toImage()).convert("RGB"))
        durations.append(ms)

    pump(env.app, 0.6)
    capture(900)
    for column, name in enumerate(("h", "cx")):
        palette.search.setText(name.upper())
        pump(env.app, 0.3)
        tile = next(t for t in palette.tiles if t.spec.id == name)
        tile.setDown(True)
        capture(700)
        # 離屏平台不繪製系統游標。用閘本身的 Qt 方塊作為拖放預覽，終點由畫布座標決定。
        ghost = QLabel(window)
        ghost.setPixmap(tile.grab())
        ghost.resize(tile.size())
        ghost.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        tile.setDown(False)
        start = tile.mapTo(window, tile.rect().center())
        pos = view.mapFromScene(QPointF(column_x(column), wire_y(0)))
        target = view.viewport().mapTo(window, pos)
        mime = QMimeData()
        mime.setData(MIME_GATE, name.encode())
        args = (
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        entered = False
        for step in range(1, 13):
            point = start + (target - start) * (step / 12)
            ghost.move(point - ghost.rect().center())
            ghost.show()
            local = view.viewport().mapFrom(window, point)
            if view.viewport().rect().contains(local):
                if not entered:
                    view.dragEnterEvent(QDragEnterEvent(QPointF(local), *args))
                    entered = True
                view.dragMoveEvent(QDragMoveEvent(QPointF(local), *args))
            capture(70 if step < 12 else 400)
        ghost.hide()
        ghost.deleteLater()
        view.dropEvent(QDropEvent(QPointF(pos), *args))
        pump(env.app, 0.3)
        capture(950)

    operations = [(op.gate, op.qubits) for op in ctx.document.model.operations]
    if operations != [("h", (0,)), ("cx", (0, 1))]:
        raise RuntimeError(f"拖放的電路不符預期 {operations}")
    palette.search.clear()
    ctx.selection.set(set())
    button = next(
        b
        for b in window.toolbar.ribbon.findChildren(QAbstractButton)
        if b.isVisible() and b.property("commandId") == "sim.run"
    )
    button.setDown(True)
    capture(450)
    button.setDown(False)
    button.click()
    wait_until(env, lambda: ctx.result_state() == "valid", what="Bell 態取樣")
    pump(env.app, 0.8)
    capture(3400)
    OUT.mkdir(exist_ok=True, parents=True)
    frames[0].save(
        OUT / "bell-demo.gif",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        optimize=True,
        loop=0,
    )


if __name__ == "__main__":
    env = boot(empty=True)
    try:
        record(env)
    finally:
        env.window.files.prompt_unsaved = lambda: "discard"
        env.window.close()
