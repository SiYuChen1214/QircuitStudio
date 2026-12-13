# Qircuit Studio 程式碼審查｜2026-12-12

<!-- qircuit-dot-audit-20261212 -->
**結果：原專案共修復 5 項。首輪凍結副本 Build 與打包冒煙通過，完整測試 3,990 通過、9 失敗；後續兩項修復的相關測試 235 通過。**

## A. 專案健康狀況

| 項目 | 評分 | 依據 |
| --- | --- | --- |
| 程式碼品質／可維護性 | 暫不評分 | 目前只驗證了修改範圍與相關模組，沒有全庫量化基準。Ruff 檢查和格式通過。 |
| 架構、穩定性、效能、測試完整度 | 暫不評分 | 已有針對性證據，但完整驗證仍在執行；不能用局部測試或微基準代替整體品質。 |

原始基準 HEAD：`0e859f6af15b7166250be4cf342f549631c1cdd7`。此輪掃描時已存在未提交及未追蹤內容。修改前比對目標檔案雜湊；只變更下列三個來源檔、新增兩個測試檔及本報告。沒有 commit、push 或部署。

## B. 首輪已重現並修復（後續兩項見 I 節）

| 優先級 | 已重現 | 已修復 |
|---|---:|---:|
| P0 | 1 | 1 |
| P1 | 0 | 0 |
| P2 | 2 | 2 |
| P3 | 0 | 0 |

計數只涵蓋本輪已復現並修復項目，不代表其餘模組無問題。

## C. 問題細節

1. **P0，QCS-NUM-01｜`qcs/core/analysis/pauli_expr.py`，`pauli_expectation`。** 用 `ρ=|+⟩⟨+|⊗I/2`，`O=1e16*XI+ZI`，變異數應為 1；現行基準實算 0。單項大係數的精確 Pauli 本徵態也可能誤報非零。原因是先組合大係數的置中矩陣會把小項捨去。現版以確切相等驗證 Pauli 作用是否在整個態支撐上等價於純量，若是，先從變異數移除該項；不改期望值，近本徵態不會因近似判斷而移除。17 項數值回歸通過。
2. **P2，QCS-UI-01｜`qcs/gui/workspaces.py`，`_apply_remembered`。** 欄寬比壞成 `1e308` 時，乘上視窗寬度溢位，分頁還原也被中斷。整組欄寬必須是 0–1 的數值、不得為布林且至少一項為正數；非法欄寬略過，其他還原仍執行。4 項回歸通過。
3. **P2，QCS-UI-02｜`qcs/gui/early.py`，`_screen_from_layout`。** 舊版面儲存的畫面中心座標超過 Qt 的有號 32 位整數範圍時，`QPoint` 建構溢位；影響是早期啟動畫面可能被略過，不是主程式必然無法啟動。超界座標略過並走現有備援。4 項回歸通過。

## D. 效能紀錄與待驗

獨立審查在 8 qubit 的特定密度矩陣探針上，觀察到新路徑的 Python 暫存峰值由約 1.07 MB 增至 2.12 MB；不代表整機記憶體或整體 GUI 變慢。後續可提早釋放中間陣列並重跑相同輸入。沒有聲稱整體加速；尚未做長時或 GPU 量測。

## E. 檔案

- `qcs/core/analysis/pauli_expr.py`
- `qcs/gui/workspaces.py`
- `qcs/gui/early.py`
- `tests/core/test_pauli_eigenspace_variance.py`
- `tests/gui/test_workspace_layout_invalid_values.py`

## F. 驗證

| 驗證 | 狀態 | 說明 |
| --- | --- | --- |
| Ruff lint／format | PASS | `ruff check --no-cache .`、`ruff format --check --no-cache .`，438 個檔案已符合格式 |
| 本次新增回歸 | PASS | 對兩個新增測試檔執行 `pytest -p no:cacheprovider --capture=sys --tb=short -q`，25 通過 |
| 五代理平行審查及第六位複核 | 已完成主要複核 | 第六位獨立審查最終五個檔案並做 64 項檢查；未發現新功能回歸，另量到上述記憶體成本 |
| 獨立數值比對 | PASS | 第一版 Pauli 修正另和 NumPy 稠密參考比對 200 組。這不等於 200 項完整產品測試。 |
| Windows 桌面 | PASS（啟動與第二次開啟） | 實際從原桌面捷徑開啟 D 槽的 `main.py`；第二次用同一捷徑，只看到同一主視窗，兩個未存 H 閘與 dirty 標記保留。復原移除兩個測試閘，未存檔；此次未測所有 DPI／動畫及更新後的版面溢位 GUI 路徑。 |
| Type Check | NOT RUN | 專案 CI 未配置獨立型別檢查工具。 |
| Build／Packaged Smoke | PASS | 以 556 個來源與測試檔的凍結副本執行 `python -B tools/build_exe.py --smoke`；不改原本 dist。 |
| 完整 pytest | FAIL（9 項） | 同一凍結副本已執行完整 `python -B -m pytest`，含 GUI 離屏與打包測試。較早針對舊快照啟動的測試已停止，不列入 final 結果。 |

## G. 仍待處理

- 近本徵但不是精確本徵的混合態，在係數尺度差極大時仍有限制；例如 `ρ=[[.5,.5−2⁻⁵⁴],[.5−2⁻⁵⁴,.5]]`、`1e8*X+Z`，獨立複核觀察約 3.98023，理論約 3.22045。本次修正不涵蓋此類情況。
- 以相同矩陣、程序及暖機設定，比較下一版 Pauli 路徑的 p50／p95、程序 RSS、暫存配置；確認結果正確前不追求加速。
- Build、冒煙與完整測試紀錄見 H 節；離屏測試不代表所有桌面操作皆已驗證。

## H. 完整驗證結果與下一輪優先項

2026-12-12 16:53（台灣時間）結束。使用 Windows 實機 Python 3.12.10、原專案的虛擬環境，以及修復後 556 個來源／測試檔的凍結副本。Build 與打包冒煙退出碼 0；冒煙報告 9 項通過。完整 pytest 退出碼 1，**3,990 通過、9 失敗、14 警告**，耗時 56 分 35 秒。

| 失敗分類 | 數量 | 證據 |
| --- | ---: | --- |
| 提示框圖示與第一行文字對齊 | 2 | `tests/gui/test_inline_notice.py`，實差 3 px、2 px，門檻 1 px。 |
| 雜訊面板在窄欄的寬度 | 6 | `tests/gui/test_noise_panel_layout.py`，中／英文、大字級及舒適密度組合，最小寬度最高量到 526 px。 |
| 樣式文件缺元件名稱 | 1 | `tests/gui/test_snippet_guide.py`，缺 `GateGroupHeading`。 |

這九項是在 Windows 離屏測試測得；尚未在完全相同環境以修復前快照逐項重跑，因此不能定性為既有問題、測試環境差異或本輪回歸。正式桌面捷徑的單一視窗測試另計，不以離屏結果取代它。

### 凍結之後另外確認（後續套用狀態見 I 節）

- **優先查：Pauli 項目換序改變變異數。** `qcs/core/analysis/pauli_expr.py`。對 `ρ=diag(.25,.25,0,0,0,0,.25,.25)`，`1e16*ZII + IIZ - 1e16*IZI` 回傳 0，等價重排回傳 1；正確應是 1。記憶體原型在寫入稀疏矩陣前用精確度較好的求和累加同座標係數，24 組排列／尺度／純混態均通過；原函式 16 組不過。原型未寫入原專案。
- **優先查：逐步檢視設定不觸發存檔。** `qcs/app/step_inspector.py`。只改固定基準、比較類型或二分時，序列化內容已變，但 dirty 與版本未變；控制器測試不提示、不自存，斷點對照組正常。這不是桌面手動重現，也不是既有逐步檢視功能缺失。
- **非法雜訊閘清單被當合法。** `qcs/core/noise/profile_io.py`。兩種匯入接受 `{"h":false}` 為 H 閘清單，實測套用設定雜訊；候選修正是在轉型前驗證類型。另有舊專案載入後遺失雜訊設定名稱、以及存檔與暫存清理同時失敗時提示遮蔽原錯誤；未觀察到後者誤標已儲存。
- **逐步檢視的記憶體預算可低估。** `qcs/core/inspector/timeline.py`。用隔離且刻意較低的 4 KiB 預算，測得兩種路徑實際保存約 10.4／13.0 KiB 的陣列；不是正式上限或實際 OOM。混態資訊重複矩陣分解的記憶體內原型，在單一 8 位案例由 20.06 降到 11.57 ms，200 組對照最大差約 4.44×10⁻¹⁶；不代表全程式加速，未套用。

## I. 後續修復：Pauli 換序與逐步檢視未存檔

本節為原本 556 檔凍結版本驗收**之後**的現行原始碼修補。沒有重寫、重建或重新標記先前的凍結產物。原先完整測試的 3,990 通過／9 失敗不能作為本節修補後的全套結果。

| 編號 | 優先級 | 重現與修復 | 結果 |
| --- | --- | --- | --- |
| QCS-NUM-02 | P0 | `qcs/core/analysis/pauli_expr.py`：同一 Pauli 算符換順序曾得到變異數 0 或 1。同一稀疏座標的實部／虛部各有至少三項相加時採 `math.fsum`，少項不碰撞的群維持原本 Qiskit 路徑；相同相位可重用。保留精確本徵態判定，並提早釋放臨時矩陣。 | 84 組排列回歸通過，涵蓋純／混態、X/Y 非對角重疊、極端及同量級相消。獨立複查曾確認僅按係數比值判斷會漏判 48 個案例中的 28 個，最後移除該門檻。 |
| QCS-SAVE-01 | P0（可丟失持久設定） | `qcs/app/step_inspector.py`、`qcs/gui/jobs/inspector_job.py`：固定基準、比較類型或二分真的改變時，標記專案未儲存並提升附加資料版本。只改附加資料時不重算時間軸，也不把錯誤／尚未更新的狀態誤轉成可用。 | 9 項回歸通過，涵蓋關閉前提示、自存去重、純 UI/no-op 不標髒，以及不重算、不覆蓋錯誤或舊噪聲狀態。 |

新增測試：`tests/core/test_pauli_term_order_variance.py`、`tests/app/test_inspector_persistence.py`。本輪定向套件最終結果：235 通過，耗時 119.41 秒（Pauli、逐步檢視、自動儲存、背景工作及版面相關測試）；Ruff 全專案 lint 與格式檢查通過（440 檔案）。

獨立測量（同機交錯）：一般 10 位元／40 項純態案例約 2.097 → 2.147 ms；特製 40 項共用座標純態約 1.655 → 4.041 ms。這是精度換取的局部成本，不是整體效能結論。修補只處理組裝稀疏矩陣時的同座標相消；後續矩陣運算仍受雙精度限制。 

獨立審查另以四種尺寸與相位快取邊界比對矩陣，並驗證 108 項公開 API 排列、84 項矩陣及 40 項資料型別檢查；一步步驗證 25 個逐步檢視狀態轉換。這些是獨立檢查，不與 pytest 數字相加。

## J. 第二輪 GUI 回歸：提示、雜訊停靠區、樣式指南

<!-- qircuit-dot-gui-followup-20261212 -->
- 同一台 Windows 與 Python 環境，修前工作樹三個原測試檔為 44 通過／9 失敗；隔離 Git HEAD 0e859f6 的相同測試為 45 通過／8 失敗。第九項是樣式表已有的 GateGroupHeading 未補進指南；不是本次五項修復引入。
- 原生 Qt 隱藏視窗與離屏結果有差異：離屏環境未載入系統字型，英文被以方塊字估寬；原生 175% 上測試一度把實體像素當成邏輯像素。字型載入只影響指定的測試模組，結束後還原；寬度與對齊標準沒有放寬。
- `qcs/gui/widgets/inline_notice.py`：保留標題和內文換行空間，大字或窄欄不裁切，額外高度放在文字下方，圖示對齊第一行。對應測試涵蓋 DPI 換算、動態字級、窄欄與加高容器。
- `qcs/gui/panels/noise_panel.py`：設定檔下拉框獨佔一行，動作依可用空間折行，全名可由提示讀取。原生 Windows 英文、寬鬆密度、20 px 下最小寬度由 380 降至 343 px，通過 365 px 停靠區；驗證載入、取消及刪除選定項目。
- `docs/樣式片段指南.md`：補上分組標題選擇器及可用範例，保留原介面及使用中圓點、雙處選取。
- 原生 Windows 隱藏視窗跑三組測試共 55 項通過。Ruff lint／format 通過。未在原本的日用視窗重新操作，也未覆蓋原本的 dist；完整打包、自檢與全套測試在 559 檔隔離副本中進行。

<!-- qircuit-dot-gui-smoke-20261212 -->
- 返看隔離副本：Windows Build 與 9 項打包自檢均通過。全套 pytest 仍在執行。新一輪獨立複查涵蓋 840 組面板狀態（含 16 種主題），未發現本輪引入的回歸。

### 本輪完整驗證結果

<!-- qircuit-dot-gui-full-20261212 -->
2026-12-12 22:12（台灣時間）完成。使用本輪含 559 檔的隔離副本重跑全套 pytest：**4,094 通過、0 失敗、14 則警告**，耗時 43 分 51 秒。Windows Build 與打包自檢 9/9 通過。此結果取代上方「仍在執行」的記載；前一輪 3,990 通過／9 失敗保留作為歷史紀錄。原專案程式碼已修正，既有 dist 未覆蓋。

## K. 2026-12-13 效能：桌面啟動與工作區切換

<!-- qircuit-perf-20261213 -->
- 啟動：主視窗建構前，把 Qiskit/Aer 與不依賴引擎的介面載入並行；等待引擎時仍處理啟動畫面事件。雜訊參數表不再為取得建構函式而提前匯入 Aer，完整程式碼等引擎就緒再生成；純電路程式碼仍即時顯示。實作保留單一執行個體、載入失敗提示、安全模式與重啟。
- 原生 Windows 的前後配對是同一 `pythonw.exe main.py` 入口、隔離資料、隱藏視窗、各五次交錯測量。第一次成功放置 H 的中位數 4.023→3.780 秒；模擬引擎就緒 3.993→3.762 秒。不是每次皆快，視窗顯示後的長停頓仍可能發生。本輪沒有直接開啟使用者的日用實體視窗。
- 工作區：關閉一疊結果時先關掉不可見分頁，避免切換過程短暫開啟並重畫；動畫保留位移、淡入和膠囊視覺，減少不必要的圖像分析、重畫與穩定等待。已有的減少動態和關閉動態選項不變。
- 1360×820、175% DPI、動畫開啟、同一台 Windows 原生 Qt 隱藏視窗：觸發「分析→程式碼」至動畫開始，配對中位數 863→106 ms；最長早期事件延遲 320→47 ms。「程式碼→分析」動畫開始 866→741 ms，開啟多個結果面板仍是主要瓶頸。這是動畫開始得更早，不宣稱動畫播放期間 FPS 普遍提升。
- 原始碼已修改，日常桌面捷徑重新開啟即可使用；不覆蓋既有打包檔。最新完整測試與打包在隔離副本中執行。


## L. 2026-12-13 首次版面切換與結果頁籤露出

<!-- qircuit-cold-tabs-20261213 -->
- 保存的版面原先一律視為非預設結構，第一次切換因此全開再關閉面板。現在比較分割方向與各停靠區成員，欄寬、分頁開關、選取和順序不影響結構判定；順序仍保留。分割位置真的改過或有浮動／自動隱藏面板，保留原本完整還原。
- 同一 Windows 原生 Qt 隱藏視窗 175% DPI，使用工具列命令，在每個獨立新行程第一次切換。使用者已存停靠結構（僅結構欄位，IBM 面板為測試替身）「全面→電路」兩組交錯配對約 2.22→0.24 秒至動畫開始。一般合成版面三組配對中位數：全面→電路 2.185→0.178 秒；電路→分析 1.981→0.672 秒；分析→程式碼 2.263→0.124 秒。進入分析仍需打開結果面板，時間較長。
- 選取「量子資訊」等結果頁籤時，保持選中頁籤完整可見並捲出右側最多兩個相鄰頁籤；手動捲輪與不足寬度行為仍保留。原生 Windows 隱藏視窗的實際滑鼠測試通過，同一測試在移除露出邏輯後重現舊行為。
- 本節未覆蓋既有打包檔；前一輪打包／全套測試副本早於本節修改。


<!-- qircuit-perf-full-20261213 -->
### Startup and layout optimization: frozen Windows verification (2026-12-13)

- Snapshot: 559 source/test files; excludes subsequent editor interaction, first-layout, and rounded-corner changes.
- Windows packaging exited 0. Packaged startup smoke: all 9 checks passed. The everyday source shortcut and installed packages were not overwritten.
- Full suite: **4,098 passed, 3 failed, 14 warnings** in 58m33s (exit 1). The three failures were the code-panel Copy feedback test, live script test, and plugin-gate script test. They exercised the loading placeholder because they construct a test window without starting the desktop engine loader. Follow-up tests now emulate the engine-ready notification before asserting steady-state content; the dedicated startup test still asserts the placeholder before readiness and script generation afterward. All four targeted follow-up cases passed; the entire updated checkout was not rerun in this follow-up.
- Paired timing on the earlier snapshot: median first editable H gate 4.023 to 3.780 seconds; warm analysis-to-code animation onset 863 to 106 ms, reverse 866 to 741 ms. These are onset/timing measurements, not frame-rate claims.
