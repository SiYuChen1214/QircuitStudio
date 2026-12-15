# 專案慣例（Conventions）

Qircuit Studio 的架構鐵則、程式風格、測試與 commit 慣例。程式碼註解裡的「鐵則 N」指的是下面「架構鐵則」的第 N 條。

## 架構鐵則

1. **`qcs/core` 和 `qcs/app` 絕不 import Qt**（PySide6、shiboken6、QtAds）。有架構測試會檢查。
2. **不自己寫模擬器**。模擬一律用 Qiskit、Aer 或 `qiskit.quantum_info`；本專案只寫轉換、分析的包裝和介面。
3. **電路的唯一真實來源是 `CircuitModel`**。畫布、程式碼、QASM、結果都由它衍生。所有修改都必須經過 `Document.execute(編輯命令)`，才能 Undo。
4. **一切皆註冊**：新的閘、面板、命令、設定、匯出格式、後端，都透過註冊表加入。內建功能和外掛用同一套 API。
5. **一切皆命令**：介面上的每個動作，都必須是有 ID 的 `Command`，才會出現在命令面板，也才能自訂快捷鍵。
6. **不寫死顏色、字級、圓角、間距**。一律讀設計權杖（tokens）。QSS 元件要設定穩定的 `objectName` 和 `qcsRole` 屬性（這是公開的樣式片段 API，改名要記進 CHANGELOG）。
7. **計算一律在背景執行**，結果要帶 revision，過期的結果直接丟棄。介面執行緒不可以呼叫 Aer。
8. **所有存檔格式都帶 `format_version`**。改格式時，要在 `core/io/migrations.py` 加升級函式，並加入舊版測試檔。
9. 轉譯一律用 `optimization_level=0`，以免改變雜訊套用的位置（轉譯檢視面板除外）。
10. 參數算式只能用 `core.expr` 的白名單解析，**絕不使用 `eval`、`exec`**。
11. IBM Quantum token 只存在 Windows 認證管理員（keyring），不寫進任何檔案、日誌或匯出的設定檔。

## 程式風格

- Python 3.12。全面使用型別註記（type hints）；資料結構用 `@dataclass`（不需要變動的就加 `frozen=True`）。
- 格式與檢查用 `ruff`（行寬 100）。
- 命名：
  - 識別字用英文：模組和函式用 `snake_case`，類別用 `PascalCase`，常數用 `UPPER_CASE`。
  - 介面文字一律透過 i18n 鍵，不在程式裡寫死中文。
  - 程式產生的說明文字（錯誤訊息、提醒、匯出欄位、圖表標籤）用 `lmsg("鍵", 參數=…)`（`qcs/core/messages/`，兩個語言檔都要加，在函式裡呼叫、不要在模組載入時呼叫）。
  - **介面文字一律加進每個語言檔**（`qcs/app/i18n/zh_TW.json` 和 `en.json`，鍵一模一樣、`{參數}` 一樣）；`tests/app/test_i18n_complete.py` 會檢查。英文檔裡不能有中文。
  - 單元測試的名稱用英文，例如 `test_bell_counts_match_native_qiskit`。
- 註解和 docstring 用**繁體中文**，說明「為什麼」，不要重複程式碼本身已經說了的事。
- 量子位元順序依照 Qiskit 慣例（little-endian）。計數字串 `"q1q0"` 的最右邊是 q0。介面上顯示位元字串的地方，都要標明順序。
- 錯誤訊息透過 `app.errors.explain()` 轉成白話（標題、原因、解法、技術細節收起）。

## 測試

- 詳見 [TESTING.md](TESTING.md)。新功能一律附測試。和計算有關的功能，必須有「本程式 vs Qiskit 原生」的參考比對。
- 計數比對：同電路、同 seed、同轉譯設定時，要求**完全相等**。
- 介面測試用 pytest-qt，在無視窗模式（offscreen）執行；只測行為，不做像素比對。

## Git

- 主要分支：`main`。每個階段完成時 commit，訊息格式如下：

  ```
  <類型>(<範圍>): <繁體中文摘要>

  <細節：做了什麼、為什麼>
  ```

  類型：`feat`（新功能）、`fix`（修正）、`docs`（文件）、`test`（測試）、`refactor`（重構）、`chore`（雜項）。
  範例：`feat(core): 加入 Bell 範本與雜訊設定`
- 不要 commit：`.venv/`、`output/`、`__pycache__/`、`build/`、`dist/`、任何 token。

## 文件維護

| 檔案 | 什麼時候更新 |
| --- | --- |
| `docs/ROADMAP.md` | 每完成一個項目就打勾；階段狀態改變時更新 |
| `CHANGELOG.md` | 每次 commit 都加一筆（依日期，分「新增」「修改」「修正」） |
| `docs/使用說明.md` | 每個面向使用者的功能：怎麼用＋截圖位置 |
| `docs/ARCHITECTURE.md` | 架構或資料格式有變動時 |
| `docs/樣式片段指南.md`、`docs/外掛開發指南.md` | 選擇器約定或外掛 API 有變動時 |
