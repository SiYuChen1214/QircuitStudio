# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 設定：把 Qircuit Studio 打包成「資料夾版」（onedir）。

不要直接執行這個檔案；用 `tools\\build_exe.py`（它還會把 plugins\\ 與 docs\\ 複製到 exe 旁邊）。

為什麼是這幾行：
- 資料檔（語言檔、訊息檔、品牌主題、樣式範本）是用「程式檔旁邊的路徑」讀的，PyInstaller 不會自己發現，
  要用 collect_data_files("qcs") 明白指定。
- 工作行程與外掛載入器是用「字串」匯入模組（例如 "qcs.core.sim.service:run_simulation"），
  PyInstaller 看不到，所以 collect_submodules("qcs") 把整個套件都收進去。
- Qiskit、Aer、IBM Runtime 有原生函式庫、資料檔與用 entry point 找外掛的機制，用 collect_all 整包收。
- openqasm3 的語法解析器在執行時才依 ANTLR 版本，直接讀磁碟上的 .py 原始檔，所以要連原始檔一起收，
  還要有 antlr4-python3-runtime 的套件資訊。少了任何一樣，打包版就不能匯入 OpenQASM 3。
- matplotlib 在存檔時才依副檔名載入 PDF、SVG 的輸出模組，少了它們打包版就只能匯出 PNG。
- keyring 的後端（Windows 認證管理員）是用 entry point 動態載入的，少了它 token 就存不進去。
- 外掛（plugins\\）與說明文件（docs\\）故意不打包進 _internal：使用者要能看到、複製、自己加外掛，
  所以建置腳本把它們放在 exe 旁邊（程式找外掛的位置就是 exe 旁邊的 plugins\\，見 qcs/app/paths.py）。
"""

from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821  SPECPATH 由 PyInstaller 提供

datas = collect_data_files("qcs", include_py_files=False)
binaries = []
hiddenimports = collect_submodules("qcs")

# 整包收進來的套件（原生函式庫、資料檔、動態匯入）
for package in (
    "qiskit",
    "qiskit_aer",
    "qiskit_ibm_runtime",
    "qiskit_qasm3_import",
    "qiskit_mitigation",
    "PySide6QtAds",
    "pylatexenc",
):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

# openqasm3：解析器是從磁碟上的原始檔載入的（只收進 PYZ 不夠）
pkg_datas, pkg_binaries, pkg_hidden = collect_all("openqasm3", include_py_files=True)
datas += pkg_datas + copy_metadata("antlr4-python3-runtime")
binaries += pkg_binaries
hiddenimports += pkg_hidden

# keyring：後端是 entry point，要有套件資訊與後端模組
hiddenimports += collect_submodules("keyring.backends")
for dist in ("keyring", "qiskit", "qiskit-aer", "qiskit-ibm-runtime", "qiskit-qasm3-import"):
    datas += copy_metadata(dist, recursive=True)

# matplotlib：匯出 PDF、SVG 時才動態載入的輸出模組
hiddenimports += ["matplotlib.backends.backend_pdf", "matplotlib.backends.backend_svg"]

# 外掛是從磁碟載入的 .py，它們匯入的套件要在打包版裡找得到
hiddenimports += ["psutil"]

block_cipher = None

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # 開發用的東西不要帶進使用者的版本
    excludes=["pytest", "hypothesis", "ruff", "tkinter", "IPython", "notebook", "PyQt5", "PyQt6"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # onedir：函式庫放在資料夾裡，不是包成一個大檔案
    name="QircuitStudio",
    debug=False,
    strip=False,
    upx=False,  # UPX 壓縮會讓防毒軟體誤報，也讓啟動變慢
    console=False,  # 不跳終端機視窗（和桌面捷徑用 pythonw 一樣）
    # 檔案總管與桌面捷徑看到的圖示；產生方式見 tools/make_icon.py。執行中視窗的圖示在 qcs/gui/app_icon.py
    icon=str(ROOT / "qcs" / "gui" / "assets" / "qircuit.ico"),
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="QircuitStudio",
)
