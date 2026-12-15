# Qircuit Studio

[![CI](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml/badge.svg)](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml) ![License: MIT](https://img.shields.io/badge/license-MIT-blue) ![Python 3.12](https://img.shields.io/badge/python-3.12-blue)

Windows 桌面的量子電路編輯與模擬程式，類似 IBM Quantum Composer，但功能更完整，而且高度可自訂：可停靠的工作區、主題與樣式片段、外掛。模擬一律用 Qiskit 與 Aer，本專案只寫轉換、分析的包裝和介面。

![主視窗（淺色）](docs/screenshots/phase1-light.png)
![主視窗（深色）](docs/screenshots/phase1-dark.png)
![逐步檢視](docs/screenshots/step-inspector.png)

[English](#english)

## 主要功能

- **電路編輯**：拖放放置各種閘（單位元、雙位元、多位元、參數化、自訂閘）、Measure／Reset／Barrier／`if_test`、暫存器、Undo／Redo、專案檔（`.qcs`）。
- **匯入匯出**：OpenQASM 2／3、LaTeX、圖片與 CSV；Qiskit 程式碼檢視；範本庫（含 Bell 態）。
- **模擬與視覺化**：直方圖、狀態向量、布洛赫球、Q-sphere 等進階圖表、量子資訊（保真度、純度、concurrence…）、逐步檢視、參數掃描。
- **雜訊與實驗**：八種雜訊通道與規則、假後端（用 IBM 真機的校正資料）、讀取錯誤緩解、比較模式、轉譯檢視。
- **IBM Quantum 真機**（外掛）：API token 只存在 Windows 認證管理員，不寫進任何檔案。
- **個人化**：命令面板（`Ctrl+P`）、快捷鍵、工作區、主題、樣式片段、英文介面、外掛。
- **自動儲存與當機復原**：程式當掉或斷電後，下次開啟會問要不要復原沒存的電路。

每一項怎麼用，見 [使用說明](docs/使用說明.md)。

## 快速開始

### 從原始碼執行

桌面版正式支援 Windows 10/11。核心與大多數測試可在 Linux/macOS 上執行，這兩個平台尚未正式測試或支援。GUI 的字型相關測試需安裝 DM Sans 等字型，keyring 功能需使用系統的憑證管理服務。

需要 Python 3.12。在專案資料夾執行以下指令。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

套件版本都鎖定在 `requirements.txt`（上半是執行用，下半是開發與測試用）。日常啟動可以用 `tools\建立捷徑.bat` 在桌面建立捷徑。

### 使用打包版（Windows x64）

到 [Releases](https://github.com/SiYuChen1214/QircuitStudio/releases/latest) 下載 `QircuitStudio-…-Windows-x64.zip`（旁邊的 `SHA256SUMS.txt` 可用來核對檔案）。想自行打包時，先在 `.venv` 安裝 `requirements.txt` 的全部套件，再執行 `.venv\Scripts\python.exe tools\build_exe.py`。

1. 解壓縮，取得整個 `QircuitStudio` 資料夾（不要只複製 exe），放在任何位置。
2. 雙擊 `QircuitStudio.exe`。想要桌面捷徑，雙擊資料夾裡的 `建立桌面捷徑.bat`。
3. 你的設定、工作區、主題都放在資料夾旁的 `data\`（可攜模式）；整個資料夾複製到別台電腦，設定也會跟著走。

沒有簽章，Windows 第一次可能提示「未知的發行者」，選「其他資訊 → 仍要執行」。

## 開發

測試前請啟用 `.venv`，並用 `python -m pip install -r requirements.txt` 安裝全部套件（含測試工具）。

| 用途 | 指令 |
| --- | --- |
| 快速測試（約 2900 項、約 2 分鐘，不含 GUI） | `python -m pytest -m "not slow and not gui" -q` |
| GUI 測試（約 1705 項，需 Qt，以 PowerShell 離屏執行） | `$env:QT_QPA_PLATFORM="offscreen"; python -m pytest -m gui -q` |
| 全部測試（4642 項） | `python -m pytest` |
| Bell 態參考驗收測試（永遠不能壞） | `.venv\Scripts\python.exe -m pytest -m acceptance -v` |
| 格式化與檢查 | `.venv\Scripts\python.exe -m ruff format .`、`.venv\Scripts\python.exe -m ruff check .` |
| 打包成 exe（先關閉程式） | `.venv\Scripts\python.exe tools\build_exe.py` |
| 檢查打包版是否完整 | `dist\QircuitStudio\QircuitStudio.exe --smoke --smoke-out 結果.json` |

專案慣例、架構鐵則與工作流程在 [開發與測試指南](docs/CONVENTIONS.md)；架構與資料格式見 [ARCHITECTURE.md](docs/ARCHITECTURE.md)；各階段的內容與驗收標準見 [ROADMAP.md](docs/ROADMAP.md)；怎麼測、容許誤差見 [測試策略](docs/CONVENTIONS.md#測試策略)；每次修改見 [CHANGELOG.md](CHANGELOG.md)。

想寫外掛或調整外觀：[外掛開發指南](docs/外掛開發指南.md)、[樣式片段指南](docs/樣式片段指南.md)。

[參與開發 Contributing](.github/CONTRIBUTING.md) · [安全性 Security](.github/SECURITY.md) · [行為準則](.github/CODE_OF_CONDUCT.md)

## AI 輔助開發

本專案使用 Claude Code 與 Codex 輔助開發。作者審查程式碼變更，並以 4642 項自動化測試及 ruff 檢查驗證程式碼。

## 授權

本專案以 [MIT 授權](LICENSE)釋出，可自由使用、修改與散布，須保留版權與授權聲明。

專案使用的第三方套件各有自己的授權（清單見 [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md)），例如 Qiskit 與 Qiskit Aer 是 Apache-2.0，PySide6（Qt for Python）是 LGPL 等。打包版是資料夾形式（`_internal\` 裡的函式庫都是獨立的檔案）。完整的套件清單與版本見 `requirements.txt`。

---

## English

A Windows desktop quantum-circuit editor and simulator, similar to IBM Quantum Composer but more complete and highly customizable (dockable workspaces, themes, style snippets, plugins). All simulation is done by Qiskit and Aer; this project only adds conversion, analysis wrappers and the UI.

The UI is available in Traditional Chinese and English (switch in Settings). Long-form documentation is currently in Traditional Chinese: see [docs/使用說明.md](docs/使用說明.md).

### Features

- **Circuit editing**: drag-and-drop gates (single/multi-qubit, parameterized, custom), measure/reset/barrier/`if_test`, registers, undo/redo, project files (`.qcs`).
- **Import / export**: OpenQASM 2/3, LaTeX, images, CSV; Qiskit code view; template library.
- **Simulation & visualization**: histograms, statevector, Bloch sphere, Q-sphere, quantum-information metrics, step-by-step inspector, parameter sweeps.
- **Noise & experiments**: eight noise channels, fake backends, readout-error mitigation, comparison mode, transpile view.
- **IBM Quantum** (plugin): the API token is stored only in the Windows Credential Manager (keyring); never in files or logs.
- **Customization**: command palette (`Ctrl+P`), keybindings, workspaces, themes, style snippets, plugins.

### Run from source (Python 3.12)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

Run the tests with `.venv\Scripts\python.exe -m pytest -m "not slow"`.

### License

Released under the [MIT license](LICENSE). Third-party packages keep their own licenses: see [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md).
