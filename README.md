# Qircuit Studio

[![CI](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml/badge.svg)](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml) [![GUI](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/gui.yml/badge.svg)](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/gui.yml) [![Release](https://img.shields.io/github/v/release/SiYuChen1214/QircuitStudio)](https://github.com/SiYuChen1214/QircuitStudio/releases/latest) ![Windows 10/11 x64](https://img.shields.io/badge/Windows-10%2F11%20x64-blue) [![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

把量子閘拖到線上，就能做出量子電路，還能一步一步看每個閘做了什麼。適合剛學量子計算的人、老師和研究者。模擬直接在你的 Windows 電腦上跑（用的是 Qiskit 和 Aer），介面有繁體中文和英文。

**[下載 Windows x64 版](https://github.com/SiYuChen1214/QircuitStudio/releases/latest)** · [使用說明](docs/使用說明.md) · [開發與貢獻](#開發與貢獻) · [開發路線圖](docs/ROADMAP.md) · [English](#english)

## 快速開始

1. 打開 [最新發行版](https://github.com/SiYuChen1214/QircuitStudio/releases/latest)，在 **Assets** 下載檔名結尾是 `-Windows-x64.zip` 的壓縮檔。Windows 10／11 x64 可以直接用，不用裝 Python。
2. 把整包解壓縮到可以寫入檔案的地方，打開 `QircuitStudio.exe`。在自己電腦上模擬，不需要 IBM 帳號。
3. 按 `Ctrl+Shift+T` 打開範本，選 **Bell 態 |Φ⁺⟩**（兩個量子位元糾纏在一起的最常見例子），按 **載入**。它會蓋掉目前的電路，按 `Ctrl+Z` 可以復原。
4. 按 `F5` 開始模擬，在「機率直方圖」選 **Z** 和 **機率**。「理想」那組的 `00` 和 `11` 大約各一半。有雜訊的那組偶爾會冒出 `01`、`10`，這是正常的。

![入門模式的 Bell 電路。每個測量結果並排列出理想與含雜訊的機率，理想的 00 和 11 各接近一半。](docs/screenshots/beginner-bell.png)

![從空白畫布拖出 Bell 態的示範：拖入 H 和 CX，再執行模擬。](docs/screenshots/bell-demo.gif)

<details>
<summary>確認下載的檔案沒問題、搬移設定、打不開時怎麼辦</summary>

這個程式還沒有數位簽章，Windows 可能會跳出「未知的發行者」。請確認是從這裡下載的，也要遵守學校或單位的規定。想確認檔案沒被改過，就在下載資料夾開 PowerShell 執行下面的指令（檔名換成你下載的版本），結果和同一版附的 `SHA256SUMS.txt` 一樣，就代表拿到的是發佈的那個檔案。

```powershell
Get-FileHash .\QircuitStudio-v1.0.5-Windows-x64.zip -Algorithm SHA256
```

- `QircuitStudio.exe` 旁邊的檔案都要留著。設定通常存在 `data\`，那裡不能寫入時會改存到 `%APPDATA%\QCircuitStudio`。更新前先備份設定和專案檔。
- 打不開時，按住 `Shift` 再啟動，會先不載入外掛和樣式片段。還是不行的話，看資料目錄裡的紀錄檔 `logs\qcs.log`。
- 目前只支援 Windows 10／11 x64，macOS、Linux 和 Chromebook 還沒有正式版。

</details>

## 主要功能

- **畫電路**：把量子閘拖到線上，可以自訂閘、套用範本，也能讀寫 OpenQASM 2／3、查看 Qiskit 程式碼。
- **看懂每一步**：逐個閘查看量子態，有狀態向量、布洛赫球、Q-sphere 等圖。
- **試雜訊**：比較理想和有雜訊的結果、修正量測讀錯的情況、掃描參數。
- **存檔與匯出**：`.qcs` 專案、圖片、LaTeX、CSV、Qiskit 程式。
- **兩種模式**：入門模式只留常用功能，完整模式全部打開。
- **大電路**（驗證中）：[100 位元範例](docs/使用說明.md#大型自旋鏈的時間演化)。接 IBM 真實量子電腦需另裝外掛。

按 `Ctrl+P` 可以搜尋所有功能，詳細操作看[使用說明](docs/使用說明.md)。

### 介面一覽

**完整模式**　畫布、程式碼、雜訊設定與模擬結果都在同一個視窗。

![完整模式顯示 Bell 電路、OpenQASM 程式碼、雜訊與取樣計數](docs/screenshots/full-bell-light.png)

| 逐步檢視：每個閘作用前後的變化 | 讀取錯誤緩解：理想、含雜訊與緩解後並排 |
| --- | --- |
| ![逐步檢視 Bell 電路的 CNOT，並排顯示作用前後的布洛赫球與指標](docs/screenshots/step-inspector.png) | ![長條圖並排顯示理想、含雜訊與緩解後的計數，緩解後的 01 和 10 明顯變少](docs/screenshots/phase5-mitigation.png) |
| **Q-sphere：點的大小是機率，顏色是相位** | **參數掃描：雜訊變強時保真度如何下降** |
| ![Bell 態的 Q-sphere，00 和 11 兩點一樣大、相位相同](docs/screenshots/phase4-advanced.png) | ![雙位元閘去極化機率從 0 掃到 0.2，保真度沿直線下降](docs/screenshots/phase5-scan.png) |
| **匯出圖片：選圖、尺寸、字型與格式** | **更多畫面** |
| ![匯出視窗，左邊勾選要匯出的圖，右邊設定預設組、尺寸、字型與格式](docs/screenshots/export-figures.png) | [使用說明](docs/使用說明.md)另有雜訊設定、轉譯檢視與量子資訊等畫面 |

<details>
<summary>查看完整模式的深色畫面</summary>

![相同電路在深色主題下的完整模式](docs/screenshots/full-bell-dark.png)

</details>

## 版本

建議用[最新版](https://github.com/SiYuChen1214/QircuitStudio/releases/latest)。各版差異看[變更紀錄](CHANGELOG.md)，接下來要做什麼看[路線圖](docs/ROADMAP.md)。超過 16 位元的模型請用 v1.0.5 以上存檔，舊版可能存少位元（[說明](docs/使用說明.md#大型自旋鏈的時間演化)）。

## 開發與貢獻

想從原始碼執行：先在 Windows 裝好 Git 和 Python 3.12，再到 PowerShell 執行下面的指令。這樣拿到的最新程式可能有下載版還沒有的功能。

```powershell
git clone https://github.com/SiYuChen1214/QircuitStudio.git
cd QircuitStudio
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

- **參與開發**　[安裝、測試與打包](.github/CONTRIBUTING.md) · [專案慣例](docs/CONVENTIONS.md) · [架構](docs/ARCHITECTURE.md) · [路線圖](docs/ROADMAP.md)
- **擴充**　[擴充指南](docs/擴充指南.md)（樣式片段與外掛）
- **回報問題**　[錯誤與建議](https://github.com/SiYuChen1214/QircuitStudio/issues/new/choose) · [安全性通報](.github/SECURITY.md) · [行為準則](.github/CODE_OF_CONDUCT.md)

開發時有用 Claude Code 和 Codex 幫忙，改動以程式碼審查和自動化測試檢查。

## 授權

採用 [MIT 授權](LICENSE)，分享時請保留版權和授權聲明。另外有[第三方授權](docs/THIRD_PARTY_NOTICES.md)和[引用方式](CITATION.cff)。

## English

Drag quantum gates onto a wire to build a circuit, then step through it to see what each gate does. Qircuit Studio is a Windows app for students, teachers, and researchers. It simulates on your own computer with Qiskit and Aer, needs no account for that, and speaks Traditional Chinese and English.

1. **[Download the Windows x64 ZIP](https://github.com/SiYuChen1214/QircuitStudio/releases/latest)** (Windows 10 or 11). Unzip the whole folder and run `QircuitStudio.exe`. You don't need Python. The app isn't signed yet, so compare its SHA-256 with the matching `SHA256SUMS.txt`.
2. Press `Ctrl+Shift+T`, pick **Bell state |Φ⁺⟩**, and click **Load**. Press `F5` to run it.
3. Choose **Z** and **Probability**. The ideal results should be about half `00` and half `11`. With noise, you may also see a little `01` or `10`.

- **Build**: drag gates, make your own, use templates, read and write OpenQASM 2/3, view Qiskit code.
- **Understand**: step through gate by gate with state vectors, Bloch spheres, and Q-sphere.
- **Experiment**: compare ideal and noisy results, correct readout errors, sweep parameters.
- **Export**: `.qcs` projects, images, LaTeX, CSV, Qiskit scripts.

Use v1.0.5 or later to save models over 16 qubits. See the [screenshots](#介面一覽).

[Build and test with Python 3.12](.github/CONTRIBUTING.md) · [User guide (繁體中文)](docs/使用說明.md) · [Roadmap (繁體中文)](docs/ROADMAP.md) · [Report an issue](https://github.com/SiYuChen1214/QircuitStudio/issues/new/choose) · [MIT license](LICENSE)
