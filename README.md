# Qircuit Studio

[![CI](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml/badge.svg)](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml) [![Release](https://img.shields.io/github/v/release/SiYuChen1214/QircuitStudio)](https://github.com/SiYuChen1214/QircuitStudio/releases/latest) ![Windows 10/11](https://img.shields.io/badge/Windows-10%2F11-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-blue)

在 Windows 上拖放量子閘來畫電路，馬上模擬，用直方圖、布洛赫球和 Q-sphere 看量子態，也能加入雜訊、逐步檢視每一個閘的效果。類似 IBM Quantum Composer，但功能更完整，介面和外觀可以自己調整。

**[⬇ 下載 Windows 版](https://github.com/SiYuChen1214/QircuitStudio/releases/latest)**　解壓縮後雙擊 `QircuitStudio.exe`，不需要安裝 Python。　[English](#english)

| 淺色 | 深色 |
| --- | --- |
| ![主視窗（淺色）](docs/screenshots/phase1-light.png) | ![主視窗（深色）](docs/screenshots/phase1-dark.png) |

![逐步檢視](docs/screenshots/step-inspector.png)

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

### 使用打包版（Windows x64）

1. 到 [Releases](https://github.com/SiYuChen1214/QircuitStudio/releases/latest) 下載 `QircuitStudio-…-Windows-x64.zip`（旁邊的 `SHA256SUMS.txt` 可用來核對檔案）。
2. 解壓縮，取得整個 `QircuitStudio` 資料夾（不要只複製 exe），放在任何位置。
3. 雙擊 `QircuitStudio.exe`。想要桌面捷徑，雙擊資料夾裡的 `建立桌面捷徑.bat`。

你的設定、工作區、主題都放在資料夾旁的 `data\`（可攜模式），整個資料夾複製到別台電腦，設定也會跟著走。

程式沒有簽章，Windows 第一次可能提示「未知的發行者」，選「其他資訊 → 仍要執行」。

### 從原始碼執行

需要 Python 3.12。桌面版正式支援 Windows 10/11；核心與大多數測試可在 Linux/macOS 上執行，但這兩個平台尚未正式測試或支援。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

日常啟動可以用 `tools\建立捷徑.bat` 在桌面建立捷徑。

## 已知問題

### 程式可能突然關閉（mimalloc 執行緒錯誤，已避開）

- **現象**：使用中程式突然關閉，沒有錯誤訊息，Windows 結束代碼是 `0xC0000005`（access violation）。不是記憶體不夠，也不是量子模擬算錯。
- **原因**：Qiskit 2.6.2 內建的記憶體配置器 mimalloc 3.3.2 有錯誤。它把「第一個載入它的執行緒」當成主執行緒；那條執行緒結束時，會把其他執行緒還在用的資料一起清掉。Qircuit 啟動時在短命的背景執行緒載入 Qiskit，正好踩到這個條件。上游已在 mimalloc 3.4.0 修正（[microsoft/mimalloc#1287](https://github.com/microsoft/mimalloc/issues/1287)），但 Qiskit 2.6.3 仍是 3.3.2。
- **處理方式**：Qircuit 啟動時先在主執行緒載入 Qiskit 的原生元件（[`qcs/core/native_preload.py`](qcs/core/native_preload.py)，約 3～5 毫秒），避開觸發條件。這個修正之前打包的 exe 仍受影響，請改用新版。
- **影響**：當次沒存的改動可能遺失（下次開啟會詢問是否從自動儲存復原）。
- 等 Qiskit 改用 mimalloc 3.4.0 以上，這段處理就可以拿掉。

## 開發與外掛

- 測試、格式檢查、打包指令與送出前的檢查清單：[參與開發](.github/CONTRIBUTING.md)
- 專案慣例與架構：[開發與測試指南](docs/CONVENTIONS.md)、[ARCHITECTURE.md](docs/ARCHITECTURE.md)、[ROADMAP.md](docs/ROADMAP.md)
- 外掛與外觀：[外掛開發指南](docs/外掛開發指南.md)、[樣式片段指南](docs/樣式片段指南.md)
- 其他：[CHANGELOG.md](CHANGELOG.md) · [安全性](.github/SECURITY.md) · [行為準則](.github/CODE_OF_CONDUCT.md)

本專案使用 Claude Code 與 Codex 輔助開發，作者審查程式碼變更，並以自動化測試與 ruff 檢查驗證。

## 授權

以 [MIT 授權](LICENSE)釋出，可自由使用、修改與散布，須保留版權與授權聲明。使用的第三方套件各有自己的授權，清單見 [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md)。

---

## English

A Windows desktop editor and simulator for quantum circuits. Build circuits with drag-and-drop gates, simulate them instantly, and explore results with histograms, Bloch spheres, and Q-spheres. Add noise models, step through a circuit gate by gate, and customize the workspace, themes, and plugins. All simulation is done by Qiskit and Aer.

**[⬇ Download for Windows](https://github.com/SiYuChen1214/QircuitStudio/releases/latest)** — extract the ZIP and run `QircuitStudio.exe`. No Python installation needed. Windows may warn about an unknown publisher because the app is unsigned: choose **More info → Run anyway**.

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

See [Contributing](.github/CONTRIBUTING.md#english) for tests and development.

### Known issues

- **Random crash (`0xC0000005`), worked around.** Qiskit 2.6.2 bundles mimalloc 3.3.2, which treats the first thread that loads it as the main thread and frees shared state when that thread exits ([microsoft/mimalloc#1287](https://github.com/microsoft/mimalloc/issues/1287), fixed in mimalloc 3.4.0; Qiskit 2.6.3 still ships 3.3.2). Qircuit used to load Qiskit on a short-lived background thread, so later allocations could hit an access violation. The app now preloads Qiskit's native module on the main thread at startup ([`qcs/core/native_preload.py`](qcs/core/native_preload.py)). Executables built before this fix are still affected.

### License

Released under the [MIT license](LICENSE). Third-party packages keep their own licenses: see [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md).
