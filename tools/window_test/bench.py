"""用法：bench.py <程式根目錄> [次數]

同一份校正，輪流在主程式與工作行程裡算，比較時間與數字。沒有視窗。
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "4")  # 和 main.py 相同
sys.path.insert(0, sys.argv[1])
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 3


def main() -> None:
    from qcs.core.io.project import load_project
    from qcs.core.mitigation import mitigate_result
    from qcs.core.sim import SimRequest, run_simulation
    from qcs.core.sim.worker import WorkerProcess

    project = load_project(Path(__file__).with_name("ghz10.qcs"))
    circuit, experiment = project.model.snapshot(), project.experiment
    start = time.perf_counter()
    result = run_simulation(SimRequest(circuit, experiment, 1))
    print(f"取樣 {time.perf_counter() - start:.2f} 秒", flush=True)
    result = replace(result, statevector=None, density_matrix=None)
    args = (circuit, experiment, result)
    worker = WorkerProcess()
    worker.run_blocking("time:sleep", (0.01,))
    took: dict[str, list[float]] = {"主程式": [], "工作行程": []}
    values = {}
    for i in range(ROUNDS):
        for where in sorted(took, reverse=bool(i % 2)):
            start = time.perf_counter()
            if where == "主程式":
                values[where] = mitigate_result(*args)
            else:
                values[where] = worker.run_blocking("qcs.core.mitigation:mitigate_result", args)
            took[where].append(time.perf_counter() - start)
    for where, times in took.items():
        print(f"{where}：{'、'.join(f'{t:.2f}' for t in times)} 秒", flush=True)
    print("數字完全相同：", repr(values["主程式"]) == repr(values["工作行程"]), flush=True)
    worker.stop()


if __name__ == "__main__":
    main()
