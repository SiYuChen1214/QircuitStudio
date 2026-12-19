"""主執行緒預先載入 Qiskit 原生元件，避開 mimalloc 3.3.x 的當機（qcs.core.native_preload）。

都在子行程跑：這個測試行程早就 import 過 qiskit，無法重現「第一次載入」的情境，
而且真的當掉時只會掉子行程，不會拖垮整個 pytest。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(code: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    prelude = f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
    return subprocess.run(
        [sys.executable, "-c", prelude + code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},  # 日誌是中文，子行程預設用 cp950 輸出
    )


def test_preload_loads_native_module_without_importing_qiskit() -> None:
    proc = _run(
        "from qcs.core.native_preload import find_accelerate, preload_qiskit_native\n"
        "path = find_accelerate()\n"
        "assert path is not None and path.name.startswith('_accelerate'), path\n"
        "assert preload_qiskit_native() is True\n"
        "assert 'qiskit' not in sys.modules  # 只載 DLL，不跑要 1～3 秒的 qiskit/__init__\n"
        "print('ok')\n"
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "ok"


def test_preload_is_skipped_off_the_main_thread() -> None:
    proc = _run(
        "import threading\n"
        "from qcs.core.native_preload import preload_qiskit_native\n"
        "out = []\n"
        "t = threading.Thread(target=lambda: out.append(preload_qiskit_native()))\n"
        "t.start(); t.join()\n"
        "assert out == [False], out\n"
        "print('ok')\n"
    )
    assert proc.returncode == 0, proc.stderr


# 模仿 qcs.gui.early.prepare_application：在短命執行緒 import qiskit，之後別的執行緒反覆用 Qiskit。
# 沒有預先載入時，Qiskit 2.6.2（mimalloc 3.3.2）在這台機器每次都在第 30 輪左右 0xC0000005。
_SHORT_LIVED_LOADER = """
import threading
from qcs.core.native_preload import preload_qiskit_native
assert preload_qiskit_native()

def load():
    import qiskit  # noqa: F401
    import qiskit.quantum_info  # noqa: F401

t = threading.Thread(target=load); t.start(); t.join()

from qiskit import QuantumCircuit
from qiskit.quantum_info import SparsePauliOp, Statevector

def work():
    for _ in range(20):
        qc = QuantumCircuit(6)
        qc.h(0)
        for i in range(5):
            qc.cx(i, i + 1)
        Statevector.from_instruction(qc).probabilities_dict()
        SparsePauliOp.from_list([("XZIIYZ", 1.0), ("ZZZZZZ", 0.5)]).simplify()

for _ in range(40):
    ts = [threading.Thread(target=work) for _ in range(8)]
    for x in ts: x.start()
    for x in ts: x.join()
print("ok")
"""


def test_qiskit_loaded_on_short_lived_thread_does_not_crash_after_preload() -> None:
    proc = _run(_SHORT_LIVED_LOADER, timeout=300)
    # 當掉時 Windows 的結束代碼是 0xC0000005（3221225477）
    assert proc.returncode == 0, f"returncode={proc.returncode:#x}\n{proc.stderr[-2000:]}"
    assert proc.stdout.strip() == "ok"
