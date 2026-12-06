r"""Qircuit Studio 程式進入點。雙擊 啟動.bat，或執行：.venv\Scripts\python.exe main.py"""

import os
import sys

# OpenBLAS 每多一個執行緒，就在 Windows 上多「提交」約 0.17 GB 的虛擬記憶體（16 核心 ≈ 3 GB，
# 實體記憶體只用幾十 MB）。要在 numpy 載入之前設定。數值運算以 Aer 的 OpenMP 為主，
# 不受影響；使用者自己設了環境變數就尊重它。
os.environ.setdefault("OPENBLAS_NUM_THREADS", "4")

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

    # 先做前半段（只匯入很輕的東西）：啟動畫面馬上出現；qiskit、matplotlib 等重的東西
    # 在 qcs.gui.app 裡才匯入（約 1.5～2 秒），那段時間使用者已經看得到畫面，不會以為沒反應
    from qcs.gui.early import begin, preload_modules

    early = begin()
    if early is None:  # 已經有另一個開著（同一個 data\）：它已經被叫到前面了
        sys.exit(0)
    preload_modules(early)  # 重的模組一個一個匯入，啟動畫面的進度與狀態每一步都是真的
    from qcs.gui.app import run

    sys.exit(run(early=early))
