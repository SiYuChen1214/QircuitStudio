# Qircuit Studio

[![CI](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml/badge.svg)](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml) [![GUI](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/gui.yml/badge.svg)](https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/gui.yml) [![Release](https://img.shields.io/github/v/release/SiYuChen1214/QircuitStudio)](https://github.com/SiYuChen1214/QircuitStudio/releases/latest) ![Windows 10/11 x64](https://img.shields.io/badge/Windows-10%2F11%20x64-blue) [![MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

用拖曳的方式畫量子電路，逐步觀察每個閘如何改變量子態。Qircuit Studio 是給量子計算初學者、授課教師與研究者的 Windows 桌面工具，使用 Qiskit 和 Aer 在本機模擬，提供繁體中文與英文介面。

**[下載 Windows x64 版](https://github.com/SiYuChen1214/QircuitStudio/releases/latest)** · [使用說明](docs/使用說明.md) · [開發路線圖](docs/ROADMAP.md) · [English](#english)

## 快速開始

1. 在 [最新發行版](https://github.com/SiYuChen1214/QircuitStudio/releases/latest) 的 **Assets** 下載檔名以 `-Windows-x64.zip` 結尾的壓縮檔。Windows 10／11 x64 可直接使用，免裝 Python。
2. 將整個資料夾解壓縮到可寫入的位置，開啟 `QircuitStudio.exe`。本機模擬不需要 IBM 帳號。
3. 按 `Ctrl+Shift+T`，選 **Bell 態 |Φ⁺⟩**，按 **載入**。範本會取代目前電路，可用 `Ctrl+Z` 復原。
4. 按 `F5`，在「機率直方圖」選 **Z** 和 **機率**。看「理想」這一組，`00` 與 `11` 應各接近一半。含雜訊時，另一組也可能出現 `01` 與 `10`。

> **版本提示**　最新公開打包版為 [v1.0.2](https://github.com/SiYuChen1214/QircuitStudio/releases/tag/v1.0.2)。下圖為 v1.0.2 之後、尚未發佈的原始碼版。入門模式會先顯示機率，完整模式可在同一份 `.qcs` 電路繼續分析。[查看變更](CHANGELOG.md)

![入門模式的 Bell 電路。藍色圓點是理想取樣的機率，橙色方塊是含雜訊的機率。](docs/screenshots/beginner-bell.png)

**自己畫一次**　從兩條空白線開始，把 H 放在 `q[0]`，再接一個 CX，控制位元選 `q[0]`、目標位元選 `q[1]`。理想狀態向量給出的精確機率是 0.5 和 0.5。直方圖來自有限次取樣，看到 0.49 和 0.51 也很正常。

<details>
<summary>看 10 秒示範，從空白畫布拖出 Bell 態</summary>

![搜尋 H 和 CX，依序拖到第一條線，再按執行模擬，比較理想與含雜訊的取樣。](docs/screenshots/bell-demo.gif)

</details>

<details>
<summary>核對下載檔案、搬移設定與排除啟動問題</summary>

Windows 版尚未簽章，系統可能顯示「未知的發行者」。請確認下載來源，並遵守學校或機構的執行政策。在下載資料夾開啟 PowerShell，將檔名換成實際版本，對照同一版附的 `SHA256SUMS.txt`。

```powershell
Get-FileHash .\QircuitStudio-v1.0.2-Windows-x64.zip -Algorithm SHA256
```

- 保留 `QircuitStudio.exe` 旁的所有檔案。設定通常在 `data\`，無法寫入時改存 `%APPDATA%\QCircuitStudio`。更新前先備份設定與專案檔。
- 按住 `Shift` 啟動可暫停載入外掛與樣式片段。若仍無法開啟，請查看資料目錄內的 `logs\qcs.log`。
- 目前只支援 Windows 10／11 x64。macOS、Linux 與 Chromebook 尚無正式桌面版。

</details>

## 主要功能

| 想做的事 | 從這裡開始 |
| --- | --- |
| 畫電路、檢查程式碼 | 拖放量子閘、建立自訂閘、讀寫 OpenQASM 2／3、檢視 Qiskit 程式碼 |
| 看懂每一步 | 逐步檢視、狀態向量、布洛赫球、Q-sphere、保真度與糾纏指標 |
| 比較實驗結果 | 雜訊模型、假後端、讀取錯誤緩解、參數掃描與轉譯檢視 |
| 分享與重現 | 儲存 `.qcs` 專案、匯出圖片、LaTeX、CSV 與可獨立重跑的 Qiskit 腳本，搭配工作區與主題 |
| 延伸到研究 | 哈密頓量、時間演化與 VQE 仍在驗證中。使用真機需另行設定 IBM Quantum 外掛 |

<details>
<summary>查看完整模式的淺色、深色畫面與逐步檢視</summary>

![完整模式顯示 Bell 電路、OpenQASM 程式碼、雜訊與取樣計數](docs/screenshots/full-bell-light.png)

![相同電路在深色主題下的完整模式](docs/screenshots/full-bell-dark.png)

![逐步檢視電路中每個閘的作用](docs/screenshots/step-inspector.png)

</details>

找不到功能時，按 `Ctrl+P` 搜尋命令。更多操作見[使用說明](docs/使用說明.md)。如果在課堂試用，歡迎透過 [Issues](https://github.com/SiYuChen1214/QircuitStudio/issues/new/choose) 分享在哪個步驟遇到困難。

## 開發與貢獻

在 Windows 安裝 Git 和 Python 3.12 後，於 PowerShell 執行以下指令。預設分支可能包含尚未打包的功能。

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

本專案使用 Claude Code 與 Codex 輔助開發，透過程式碼審查、自動化測試和 Ruff 檢查變更。

## 授權

採用 [MIT 授權](LICENSE)。散布時請保留版權與授權聲明。另見[第三方授權](docs/THIRD_PARTY_NOTICES.md)及[引用資訊](CITATION.cff)。

## English

Qircuit Studio is a bilingual Windows desktop app for learning and experimenting with quantum circuits. Drag gates onto the canvas, step through the circuit, and compare ideal and noisy results using Qiskit and Aer. Local simulation needs no account.

1. **[Download the Windows x64 ZIP](https://github.com/SiYuChen1214/QircuitStudio/releases/latest)** for Windows 10 or 11. The build is unsigned. Check its SHA-256 against the matching `SHA256SUMS.txt`, extract the entire folder, and run `QircuitStudio.exe`. No Python installation is required.
2. Press `Ctrl+Shift+T`, select **Bell state |Φ⁺⟩**, and click **Load**. Press `F5`.
3. Select **Z** and **Probability**. Ideal samples should be split roughly evenly between `00` and `11`. Noise can also produce `01` or `10`.

The screenshots show the unreleased source build after v1.0.2. Beginner and Full modes share the same circuit and project format. The latest packaged release is [v1.0.2](https://github.com/SiYuChen1214/QircuitStudio/releases/tag/v1.0.2).

[Build and test with Python 3.12](.github/CONTRIBUTING.md) · [User guide (繁體中文)](docs/使用說明.md) · [Roadmap (繁體中文)](docs/ROADMAP.md) · [Report an issue](https://github.com/SiYuChen1214/QircuitStudio/issues/new/choose) · [MIT license](LICENSE)
