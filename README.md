# Qircuit Studio

在 Windows 上拖放量子閘、模擬電路，並用直方圖、布洛赫球和 Q-sphere 觀察量子態。支援 OpenQASM 2／3、逐步檢視與雜訊模擬。

**[下載 Windows x64 可攜版 · v1.0.1](https://github.com/SiYuChen1214/QircuitStudio/releases/download/v1.0.1/QircuitStudio-v1.0.1-Windows-x64.zip)** · [所有版本與校驗檔](https://github.com/SiYuChen1214/QircuitStudio/releases) · [更新紀錄](CHANGELOG.md) · [English](#english)

![Bell 電路與量測結果](screenshots/results.png)

## 開始使用

1. 下載 Windows x64 ZIP，將整個資料夾解壓縮。
2. 開啟 `QircuitStudio.exe`，無需另外安裝 Python。
3. 在第一個量子位元放置 H 閘，再以它為控制位元、第二個位元為目標放置 CX 閘。量測兩個位元並執行模擬，觀察 00 和 11 的出現次數。

![Q-sphere 中的 Bell 態](screenshots/quantum-state.png)

## 問題回報

請在 [Issues](https://github.com/SiYuChen1214/QircuitStudio/issues) 附上軟體版本、Windows 版本、重現步驟及預期與實際結果。

## 授權

v1.0.1 適用壓縮檔內的 MIT 授權。採用新版[專有授權](LICENSE)的發行版允許下載、安裝與使用官方打包版。各版本以隨附條款為準。

## English

Qircuit Studio is a Windows desktop editor and simulator for quantum circuits. Build circuits with drag-and-drop gates, step through operations, and explore results with histograms, Bloch spheres, and Q-spheres.

[Download the Windows x64 ZIP](https://github.com/SiYuChen1214/QircuitStudio/releases/latest), extract the entire folder, and run `QircuitStudio.exe`. No separate Python installation is required. Version 1.0.1 retains its bundled MIT license.
