"""長時間 GUI 驗證。用法與欄位見 docs/CONVENTIONS.md，不加入日常 pytest。"""

from __future__ import annotations

import argparse
import csv
import logging
import math
import os
import sys
import time
from functools import lru_cache
from pathlib import Path

import psutil

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.step_inspector import READY
from tools.screenshot_docs import Env, boot


@lru_cache(maxsize=1)
def _waiter() -> tuple[QEventLoop, QTimer]:
    """整個測試共用一組事件迴圈與計時器。PySide6 在新物件上每 connect 一次就留下一塊不會釋放的
    配置；每次等待都新建的話，量到的記憶體成長有一部分是這支腳本自己的。"""
    loop = QEventLoop()
    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    return loop, timer


def process_events(ms: int) -> None:
    """用事件迴圈等待，讓計時器、繪圖和 deleteLater 都能完成。不可巢狀呼叫。"""
    loop, timer = _waiter()
    timer.start(ms)
    loop.exec()


def wait_for(condition, label: str) -> None:
    deadline = time.monotonic() + 120
    while not condition():
        if time.monotonic() >= deadline:
            raise TimeoutError(label)
        process_events(50)


def cycle(env: Env, number: int) -> tuple[float, float]:
    ctx, window = env.ctx, env.window

    def run(command: str) -> None:
        if not ctx.run_command(command):
            raise RuntimeError(command)

    def show(panel: str):
        window.docking.show_panel(panel)
        process_events(50)
        return window.docking.docks[panel].widget()

    ctx.settings.set("appearance.theme", "studio-dark" if number % 2 else "studio-light")
    window.workspaces.switch("builtin.edit")
    run("ui.mode.beginner")
    run("template.load.bell.phi_plus")
    ctx.document.execute(AddOperation("z", (0,)))
    run("edit.undo")
    previous = ctx.results.result
    run("sim.run")
    recovery = window.autosave.store.read()
    if recovery is None or recovery.project.model.snapshot() != ctx.document.model.snapshot():
        raise ValueError("模擬啟動前沒有最新的復原副本")
    wait_for(
        lambda: (
            ctx.results.result is not previous
            and ctx.result_state() == "valid"
            and ctx.results.statevector_revision == ctx.document.revision
        ),
        "Bell",
    )
    counts = ctx.results.result.bases["Z"].ideal_counts
    if sum(counts.values()) != ctx.results.result.shots or any(
        value for bits, value in counts.items() if bits not in ("00", "11")
    ):
        raise ValueError("Bell 態的理想 Z 取樣出現非預期結果")
    state = ctx.results.statevector
    if (
        len(state) != 4
        or not math.isclose(abs(state[0]) ** 2, 0.5, rel_tol=0, abs_tol=1e-12)
        or not abs(state[0] - state[3]) < 1e-12
        or not abs(state[1]) + abs(state[2]) < 1e-12
    ):
        raise ValueError("Bell 態的精確機率或相對相位錯誤")

    run("ui.mode.research")
    if window.workspaces.current != "builtin.edit":
        raise ValueError("工作區沒有還原")
    window.workspaces.switch("builtin.analysis")
    panel = show("results.steps")
    insp = panel.insp
    wait_for(
        lambda: insp.status == READY and insp.timeline.revision == ctx.document.revision,
        "timeline",
    )
    panel.page_control.set_value("phase")
    panel._page_changed("phase")
    insp.reset()
    run("inspect.play_toggle")
    wait_for(lambda: not insp.playing and insp.step == insp.last_step, "playback")

    scan = show("results.scan")
    scan.axis_box.setCurrentIndex(scan._axes.index(("noise", "p2")))
    scan.points.setValue(5)
    before = scan._result
    if not scan.run():
        raise RuntimeError(scan.note.text())
    wait_for(
        lambda: not scan.running and scan._result is not before and scan._result is not None, "scan"
    )
    result = scan._result
    expected = (1 - result.x) * (1 - 0.01 / 2) + result.x / 4
    if len(result.x) != 5:
        raise ValueError("掃描點數錯誤")
    scan_error = float(abs(result.series["fidelity"] - expected).max())
    if not scan_error < 1e-10:
        raise ValueError(f"掃描偏差 {scan_error}")

    vqe = show("results.vqe")
    vqe.kind.setCurrentIndex(vqe.kind.findData("hea"))
    vqe.qubits.setValue(1)
    vqe.depth.setValue(1)
    vqe.starts.setValue(1)
    vqe.operator.setText("Z")
    before_vqe = vqe.result
    vqe.run_button.click()
    if vqe.job is None:
        raise RuntimeError(vqe.note.text())
    wait_for(lambda: vqe.job is None, "VQE")
    if vqe.result is None or vqe.result is before_vqe or vqe.result.exact_energy != -1:
        raise ValueError(vqe.note.text())
    vqe_error = abs(vqe.result.energy + 1)
    if not vqe_error < 1e-8:
        raise ValueError(f"VQE 偏差 {vqe_error}")
    process_events(300)
    return scan_error, vqe_error


def run_stress(env: Env, minutes: float, interval: float, output: Path) -> None:
    ctx = env.ctx
    ctx.settings.set("inspect.speed", "4")
    ctx.settings.set("sim.noise_enabled", True)
    ctx.settings.set("sim.p1", 0.01)
    proc = psutil.Process()
    errors: list[str] = []

    class Errors(logging.Handler):
        def emit(self, record) -> None:
            errors.append(record.getMessage())

    handler = Errors(logging.ERROR)
    logger = logging.getLogger("qcs")
    logger.addHandler(handler)
    try:
        with output.open("x", encoding="utf-8", newline="") as f:
            rows = csv.writer(f)
            rows.writerow(
                (
                    "cycle",
                    "elapsed_s",
                    "busy_s",
                    "rss_mib",
                    "private_mib",
                    "children",
                    "child_rss_mib",
                    "threads",
                    "widgets",
                    "scan_error",
                    "vqe_error",
                )
            )
            start = time.monotonic()
            end = start + minutes * 60
            n = 0
            while time.monotonic() < end:
                tick = time.monotonic()
                n += 1
                scan_error, vqe_error = cycle(env, n)
                if errors:
                    raise RuntimeError(errors[0])
                mem = proc.memory_info()
                children = proc.children(recursive=True)
                child_rss = 0
                for child in children:
                    try:
                        child_rss += child.memory_info().rss
                    except psutil.NoSuchProcess:
                        continue
                now = time.monotonic()
                rows.writerow(
                    (
                        n,
                        round(now - start, 2),
                        round(now - tick, 2),
                        round(mem.rss / 2**20, 3),
                        round(getattr(mem, "private", mem.rss) / 2**20, 3),
                        len(children),
                        round(child_rss / 2**20, 3),
                        proc.num_threads(),
                        len(QApplication.allWidgets()),
                        scan_error,
                        vqe_error,
                    )
                )
                f.flush()
                print(f"{n}  {now - start:.1f} s  RSS {mem.rss / 2**20:.1f} MiB", flush=True)
                remaining = min(end, tick + interval) - time.monotonic()
                if remaining > 0:
                    process_events(math.ceil(remaining * 1000))
            if errors:
                raise RuntimeError(errors[0])
            print(f"已完成 {n} 輪，共 {time.monotonic() - start:.1f} 秒。", flush=True)
    finally:
        logger.removeHandler(handler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=float, default=240)
    parser.add_argument("--interval", type=float, default=60, help="兩輪開始時間的最短間隔（秒）")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (
        not math.isfinite(args.minutes)
        or args.minutes <= 0
        or not math.isfinite(args.interval)
        or args.interval < 0
    ):
        parser.error("請指定正的測試分鐘數與非負間隔")
    if args.output.exists():
        parser.error("輸出檔已存在，請換一個檔名")
    if sys.platform == "win32":
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    env = boot(empty=True)
    try:
        run_stress(env, args.minutes, args.interval, args.output)
    finally:
        env.window.files.prompt_unsaved = lambda: "discard"
        env.window.close()
        QTimer.singleShot(0, env.app.quit)
        env.app.exec()


if __name__ == "__main__":
    main()
