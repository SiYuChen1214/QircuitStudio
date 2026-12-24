r"""Qircuit Studio 程式進入點。雙擊 tools\啟動.bat，或執行：.venv\Scripts\python.exe main.py"""

import os
import sys

# OpenBLAS 每多一個執行緒，就在 Windows 上多「提交」約 0.17 GB 的虛擬記憶體（16 核心 ≈ 3 GB，
# 實體記憶體只用幾十 MB）。要在 numpy 載入之前設定。數值運算以 Aer 的 OpenMP 為主，
# 不受影響；使用者自己設了環境變數就尊重它。
# 預設值另外記在 QCS_OPENBLAS_DEFAULT，工作行程才知道這不是使用者設的，可以再降（qcs/core/sim/worker.py）。
# 「重新啟動」開的新行程會繼承這裡設的 4，所以記號也要放在環境變數裡。
if "OPENBLAS_NUM_THREADS" not in os.environ:
    os.environ["OPENBLAS_NUM_THREADS"] = os.environ["QCS_OPENBLAS_DEFAULT"] = "4"

if __name__ == "__main__":
    # 打包成 .exe 後，工作行程（multiprocessing 的 spawn）會重新執行這個 .exe；
    # freeze_support() 讓「被當成工作行程開起來」的那一份直接去做工作，而不是再開一個主視窗。
    # 一定要是第一件事（沒打包時它什麼也不做）
    import multiprocessing

    multiprocessing.freeze_support()

    # 冒煙測試：不開視窗，檢查程式能不能正常跑（打包版驗收用，見 qcs/smoke.py）
    if "--smoke" in sys.argv:
        from pathlib import Path

        from qcs.smoke import run_smoke

        out = None
        if "--smoke-out" in sys.argv:
            out = Path(sys.argv[sys.argv.index("--smoke-out") + 1])
        sys.exit(run_smoke(out))

    # 先畫啟動畫面，在主執行緒載入 Qiskit，再讓 Aer 與介面並行載入。
    from qcs.gui.early import begin, prepare_application

    early = begin()
    if early is None:  # 已經有另一個開著（同一個 data\）：它已經被叫到前面了
        sys.exit(0)
    prepare_application(early)
    from qcs.gui.app import run

    sys.exit(run(early=early))
