# 開發與測試指南

程式註解裡的「鐵則 N」指下面「架構鐵則」第 N 條。

## 架構鐵則

1. **`qcs/core` 和 `qcs/app` 絕不 import Qt**（PySide6、shiboken6、QtAds）。有架構測試會檢查。
2. **不自己寫模擬器**。模擬用 Qiskit、Aer 或 `qiskit.quantum_info`。
3. **電路的唯一真實來源是 `CircuitModel`**。所有修改經 `Document.execute(編輯命令)`，才能 Undo。
4. **一切皆註冊**：閘、面板、命令、設定、匯出格式、後端都走註冊表，內建與外掛同一套 API。
5. **一切皆命令**：每個介面動作都是有 ID 的 `Command`，才能進命令面板、自訂快捷鍵。
6. **不寫死顏色、字級、圓角、間距**，讀設計權杖。QSS 元件設穩定的 `objectName` 和 `qcsRole`（公開 API，改名記進 CHANGELOG）。
7. **計算一律在背景執行**，結果帶 revision，過期丟棄。介面執行緒不呼叫 Aer；Aer 會鎖住整個行程，單次可能超過 0.1 秒的放工作行程（`qcs/core/sim/dispatch.py`）。
8. **所有存檔格式帶 `format_version`**。改格式要在 `core/io/migrations.py` 加升級函式和舊版測試檔。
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
- 量子位元順序分兩層（`qcs/core/bitorder.py`）：
  - **內部**（模擬、計數、狀態向量、讀取錯誤修正、IBM 結果、外掛的取樣後端）依照 Qiskit 慣例（little-endian）：計數字串 `"q1q0"` 的最右邊是 q0。
  - **介面**（圖表、表格、ket、Pauli 字串、斷點、斷言、匯出的 CSV）一律將 q0 放在最左邊（`|q0 q1 …⟩`）。只在顯示與讀取使用者輸入的地方用 `bitorder` 轉換，不要把介面順序存進內部資料。
  - 介面上顯示位元字串的地方，都要標明順序。
- 錯誤訊息透過 `app.errors.explain()` 轉成白話（標題、原因、解法、技術細節收起）。

### 介面程式

- 監聽全程式事件用 `qcs.gui.app_events.listen_app_events`，不要自己裝到 `QApplication`（每多一個 Python 過濾器，每個事件都多進一次 Python）。
- 對話框繼承 `qcs.gui.motion.MotionDialog`；訊息視窗用 `release_when_closed`，臨時選單用完 `deleteLater()`（否則不會釋放）。
- 對話框不固定高度；最小高度 640 px 以內（1280 × 720 看得到按鈕）。新對話框加進 `tests/gui/test_dialog_sizes.py`。
- 面板不能比停靠區寬：長文字用 `ElidedLabel`，按鈕排用 `FlowRow`，下拉選單設最少字數。`tests/gui/test_panel_widths.py` 檢查兩種語言、1280 × 720。
- 表格一律用 `qcs.gui.widgets.data_table.DataTable`，不用 `QTableWidget`（有測試）。數字欄填鍵盤的 `-`，繪製時換成 −。
- 面板裡的圖設最小高度（`metrics.RESULTS_FIGURE_MIN_HEIGHT`）；旁邊欄位比可見範圍高時用 `qcs.gui.widgets.visible_height.VisibleHeight` 限高。首次有結果時，結果區依面板 `wanted_heights()`（整張圖可見高度、有空間時想要的高度）決定高度。
- 自畫直線要對齊實際像素（否則 100% 縮放會糊）：線寬 `qcs.gui.corners.device_width()`，位置 `align_line()`，畫布上的閘由 `scene._to_pixels()` 處理；SVG、PDF 不用。橫線、方框、叉用畫的，不用 — ▢ ✕ 字元（見 `title_bar._glyph()`）。
- 依縮放預先畫好的圖，要在 `QEvent.Type.DevicePixelRatioChange` 重畫；中文字型也隨縮放選（`fonts.CRISP_CJK_FONTS`）。
- 循環垃圾只在介面執行緒回收（`qcs/gui/garbage.py`），背景執行緒刪 Qt 物件會當掉。不要呼叫 `gc.enable()`，動畫中不要 `gc.collect()`。它靠間隔 50 毫秒內的計時器認出動畫，動畫計時器要掛在元件底下、到位就停。

## 測試

新功能附測試，修 bug 附能重現的回歸案例。計算功能和 Qiskit 原生比對，見[測試策略](#測試策略)。介面用 pytest-qt 測行為，畫面另外驗收。

## Git

- 主要分支為 `main`。修改前檢查分支、工作目錄與相關差異。保留其他人的未提交變更，僅暫存此次授權範圍內的內容。
- 已獲提交授權時，提交前說明範圍並檢查暫存差異。標題直接寫繁體中文摘要，不加類型或範圍前綴。內文說明改動與原因，舊紀錄不重寫。

```text
加入 Bell 範本與作業雜訊設定

讓使用者能用相同的電路和雜訊參數重現驗收結果。
```

- 不提交 `.venv/`、`data/`、`output/`、`__pycache__/`、`build/`、`dist/`、私人設定、權杖或本機的 `CLAUDE.md`。推送和發佈需另有相應授權。

## 文件維護

| 檔案 | 什麼時候更新 |
| --- | --- |
| `docs/ROADMAP.md` | 每完成一個項目就打勾，細節寫進 `ROADMAP-details.md`；階段狀態改變時更新 |
| `changelog.d/` | 每次 commit 都要有紀錄：一個 PR 一個檔案，分「新增」「修改」「修正」，[寫法](../changelog.d/README.md) |
| `CHANGELOG.md` | 平常不直接改，免得同時進行的 PR 互相衝突。發佈前執行 `tools/changelog.py` 併入 `changelog.d/` 並標上版本號 |
| `docs/使用說明.md` | 每個面向使用者的功能：怎麼用＋截圖位置 |
| `docs/ARCHITECTURE.md`、`docs/ARCHITECTURE-details.md` | 架構或資料格式有變動時 |
| `docs/擴充指南.md` | 樣式選擇器、設計權杖或外掛 API 有變動時 |

---

## 測試策略

> **每一個數字都要能和「直接用 Qiskit 寫」的結果對上。** 測試重點是轉換和膠水。

---

### 1. 測試分層

| 層 | 資料夾 | 測什麼 | 需要 Qt？ | 速度 |
| --- | --- | --- | --- | --- |
| 單元測試 | `tests/core/`、`tests/app/` | 資料模型、算式解析、欄位排版、序列化、設定、命令、調色盤 | 否 | 快 |
| **參考比對** | `tests/reference/` | 本程式 vs Qiskit 原生：狀態向量、Operator、計數、雜訊 | 否 | 中 |
| **驗收測試** | `tests/acceptance/` | 作業的 Bell 數值標準（ROADMAP 階段 1） | 否 | 中 |
| 性質測試 | `tests/core/test_qasm_and_project.py`、`tests/app/test_edits.py` 等 | 用 hypothesis 隨機產生電路，檢查轉換往返 | 否 | 中～慢 |
| 架構測試 | `tests/test_architecture.py` | core 和 app 不 import Qt；註冊表的一致性 | 否 | 快 |
| 介面測試 | `tests/gui/` | pytest-qt，無視窗模式：拖放、命令面板、Undo、主題切換、工作區還原 | 是 | 中 |

#### 環境與常用指令

專案根目錄，PowerShell，Python 3.12（相依套件都在 `requirements.txt`）：

```powershell
if (-not (Test-Path -LiteralPath '.\.venv\Scripts\python.exe')) { py -3.12 -m venv .venv }
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
```

沿用上面的 `$python`。標記見 [pyproject.toml](../pyproject.toml)，慢測試與分片見 [tests/conftest.py](../tests/conftest.py)。測試終端先設離屏環境：

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_QPA_FONTDIR = 'C:/Windows/Fonts'
$env:PYTHONIOENCODING = 'utf-8'
```

| 用途 | 指令 |
| --- | --- |
| 格式檢查（不改檔） | `& $python -m ruff format --check .` |
| 靜態檢查 | `& $python -m ruff check .` |
| 快速測試 | `& $python -m pytest -m "not slow and not gui" -q` |
| 入門模式與升級 | `& $python -m pytest -q tests/gui/test_ui_mode.py tests/gui/test_first_run.py tests/gui/test_gate_guidance.py tests/gui/test_beginner_results.py` |
| GUI 常規測試 | `& $python -m pytest -m "gui and not slow" -q --durations=15` |
| GUI 測試（含記憶體長測） | `& $python -m pytest -m gui -q` |
| 參考比對與作業驗收 | `& $python -m pytest -m "reference or acceptance" -q` |
| 完整測試（包含慢測試） | `& $python -m pytest` |
| 上次失敗項目 | `& $python -m pytest --lf --lfnf=none` |
| 打包後冒煙測試 | `& $python -m pytest -m packaged -v` |

手動啟動請在未設定離屏的終端執行 `.\.venv\Scripts\python.exe main.py`，或使用 `tools\啟動.bat`。

#### Windows 離屏測試的字型

跑介面或整套測試前套用上面的離屏與字型設定（同 CI）。offscreen 用 FreeType 載字型，長測可能用完 Windows C 執行階段的 512 條檔案串流，造成警告堆積、記憶體成長。
Qt 的 offscreen 外掛透過 FreeType 載入字型。長時間測試累積許多字型後，可能用完 Windows C 執行階段預設的 512 條檔案串流；此時後備字型載入失敗，pytest-qt 會保留每一筆警告。「逐步檢視」反覆量表格欄寬時，這些記錄也會計入記憶體成長。

`tests/gui/conftest.py` 只在 Windows offscreen 測試行程把上限調到至少 2048，不影響正式程式。記憶體測試仍檢查 8 MiB、1,500 個物件、座標軸與時間軸快取上限。

---

### 2. 比對的方法與容許誤差

| 比對對象 | 方法 | 容許誤差 |
| --- | --- | --- |
| 狀態向量 | `np.allclose(ours.data, ref.data, atol=1e-10)`；必要時用 `Statevector.equiv()` 忽略全域相位 | 1e-10 |
| 么正矩陣 | `Operator(ours).equiv(Operator(ref))`（忽略全域相位） | 1e-10 |
| 精確機率 | `probabilities_dict()` 逐項比對 | 1e-10 |
| 密度矩陣 | `np.allclose(ρ_ours, ρ_ref, atol=1e-10)` | 1e-10 |
| **計數**（同 seed） | **完全相等**。同一個電路、同一個 seed、同樣的轉譯設定，Aer 必須給出同樣的計數 | 0 |
| 取樣 vs 解析理論值 | 機率差的絕對值 | ±0.02（作業規定）|
| 保真度（作業） | 依驗收測試使用十進位 `ROUND_HALF_UP`，四位小數為 0.9578 | 定值 |

**計數完全相等的條件**

固定 Aer 版本、模擬方法、電路與測量順序、雜訊模型、shots、種子、轉譯設定（`optimization_level=0`）時，計數要完全相同。不同時檢查這些條件與位元順序。真機與不同隨機條件用統計容差。

### 3. 可執行的參考案例

- [原生比對](../tests/reference/test_vs_native_qiskit.py) 的 `test_bell_counts_match_native_qiskit_exactly` 手寫 Bell 電路與雜訊模型，分別對照 Z、X 基底的理想與含雜訊計數。避免兩邊共用待驗證的轉換函式。
- [位元順序](../tests/core/test_bitorder.py) 驗證內部索引、顯示標籤和輸入的轉換。只看對稱 Bell 態可能漏掉順序錯誤。
- [作業驗收](../tests/acceptance/test_bell_homework.py) 另驗證解析值、取樣誤差與四捨五入。

```powershell
& $python -m pytest tests/reference/test_vs_native_qiskit.py tests/core/test_bitorder.py tests/acceptance/test_bell_homework.py -q
```

---

### 4. 必測的三組電路

#### 4.1 Bell 態

| 測試 | 內容 | 期望 |
| --- | --- | --- |
| 四種 Bell 態的狀態向量 | \|Φ⁺⟩、\|Φ⁻⟩、\|Ψ⁺⟩、\|Ψ⁻⟩ 範本 vs 手寫 Qiskit | 狀態向量相等（1e-10） |
| 理想計數 | Z、X 兩種基底 | 和原生 Qiskit 完全相同；\|Φ⁺⟩ 只出現 00、11 |
| 含雜訊計數 | 作業雜訊，Z、X 兩種基底 | 和原生 Qiskit 完全相同 |
| **作業驗收** | 見下表 | 見下表 |
| 程式碼產生器 | 執行程式碼分頁產生的 Python | 印出的計數和本程式相同 |

**作業驗收**（`tests/acceptance/test_bell_homework.py`，標記 `acceptance`）：

條件：p₁ = 0.01、p₂ = 0.05、e = 0.03、4096 shots、seed = 42。X 基底的 H 也套用雜訊。狀態向量和保真度取測量前、換基底前的狀態。

| 量 | 期望值 | 容許誤差 | 理論依據 |
| --- | --- | --- | --- |
| 狀態向量 | [1, 0, 0, 1] / √2 | 1e-10 | H、CNOT |
| 理想 P(00)、P(11)（Z、X 基底） | 0.5 | ±0.02 | |
| 理想 P(01)、P(10) | 0 | 必須完全沒出現 | |
| 雜訊 Z 基底 P(00) = P(11) | 0.45985 | ±0.02 | 密度矩陣解析解 |
| 雜訊 Z 基底 P(01) = P(10) | 0.04014 | ±0.02 | 同上 |
| 保真度 F | 0.9578 | 四捨五入到 4 位相等 | F = (1−p₂)(1−p₁/2) + p₂/4 = 0.95775 |
| ⟨ZZ⟩ | 0.8394 | ±0.02 | (1−p₂)(1−2e)² |
| ⟨XX⟩ | 0.8145 | ±0.02 | (1−p₁)³(1−p₂)(1−2e)² |

另有**不靠取樣**的精確檢查：密度矩陣加讀取錯誤混淆矩陣，和理論值吻合到 1e-4。

#### 4.2 GHZ 態

| 測試 | 內容 | 期望 |
| --- | --- | --- |
| 狀態向量 | n = 3、4、5：H(0) 再串接 CX(0,1)、CX(1,2)… | 只有 \|0…0⟩ 和 \|1…1⟩ 的振幅是 1/√2，其餘為 0（1e-10） |
| 和原生比對 | 理想、含雜訊各一次 | 計數完全相同 |
| 理想計數 | 4096 shots | 只出現全 0 和全 1 |
| 關聯值 | 由精確狀態計算 | ⟨X⊗ⁿ⟩ = 1；任兩位元的 ⟨ZᵢZⱼ⟩ = 1；⟨Z⊗ⁿ⟩ 在 n 偶數時為 1、奇數時為 0 |
| 範本參數 | 範本的位元數設定 3～8 | 位元數正確，電路深度 = n |
| 糾纏（第 4 階段） | 任一位元對其餘位元的二分法 | 糾纏熵 = 1 |

#### 4.3 參數化旋轉閘

測試角度：θ ∈ {0, π/7, π/4, π/2, 2π/3, π, 3π/2, 2π, −π/3}，再加上 hypothesis 隨機產生的角度。

| 測試 | 內容 | 期望 |
| --- | --- | --- |
| 單閘 Operator | RX、RY、RZ、P、U(θ,φ,λ) 本程式 vs `RXGate(θ)` 等 | Operator 相等（1e-10） |
| 解析機率 | RX(θ)\|0⟩、RY(θ)\|0⟩ | P(1) = sin²(θ/2) |
| 相位類 | H 之後接 RZ(θ) | ⟨X⟩ = cos θ |
| U 閘 | U(θ,φ,λ)\|0⟩ | 振幅 = [cos(θ/2), e^{iφ} sin(θ/2)] |
| 算式 | 參數填 `"pi/4"`、`"2*pi/3"`、`"-pi/3"` | 和直接填數值的結果相同 |
| 具名參數 | 宣告 θ，閘填 `"theta"`、`"2*theta"`，綁定數值 | 和直接填數值相同；匯出的程式碼與 QASM 保留符號 θ |
| 參數掃描 | θ 掃 0～2π 共 33 點 | 每點的 P(1) 和 sin²(θ/2) 誤差 < 1e-10（精確法） |
| 受控旋轉（第 2 階段） | CRX、CRY、CRZ、CP、RXX、RYY、RZZ | Operator 和 Qiskit 相等 |
| 不安全的算式 | `"__import__('os')"`、`"open('x')"`、`"a.b"` | 全部被拒絕，並有白話錯誤訊息 |

---

### 5. 性質測試（Hypothesis）

見 [QASM 與專案檔測試](../tests/core/test_qasm_and_project.py)、[編輯操作測試](../tests/app/test_edits.py)。Operator 等價只適用么正電路。

| 性質 | 內容 |
| --- | --- |
| 模型 ⇄ QuantumCircuit 往返 | Operator 不變 |
| QASM 2、3 往返 | 匯出再匯入，Operator 不變 |
| 專案檔往返 | 存檔再讀檔，模型完全相同 |
| Undo/Redo | 隨機做 N 個編輯，全部復原後回到初始模型；再全部重做，回到最終模型 |
| 欄位規則 | 任何編輯之後，同一欄的操作列範圍都不重疊 |
| 對齊命令 | 對齊前後的 Operator 不變 |

---

### 6. 架構與註冊表測試

- **Qt 隔離**：
  - 靜態檢查：用 `ast` 掃描 `qcs/core/**` 和 `qcs/app/**`，不能出現 `PySide6`、`shiboken6`、`PySide6QtAds`。
  - 動態檢查：在子行程裡 `import qcs.core, qcs.app`，確認 `sys.modules` 裡沒有任何 Qt 模組。
- **命令完整性**：選單和工具列上的每個項目，都對應到命令註冊表裡的 ID（第 3 階段）。
- **i18n 完整性**：所有 `title_key` 和 `doc_key` 在 zh_TW 與 en 都有字串，兩邊的鍵與參數一致。
- **閘註冊表**：每個 GateSpec 都能建出電路、產生程式碼、匯出 QASM（不支援 QASM 的閘要明確標示）。
- **外掛隔離**：載入一個故意在 `register()` 拋出例外的外掛，主程式照常啟動，該外掛顯示「載入失敗」。
- **調色盤對比度**：隨機 50 個強調色 × 淺深兩種模式，所有「文字／背景」組合的 WCAG 對比度 ≥ 4.5。

---

### 7. 介面測試（pytest-qt）

不做像素比對，改測**行為**：

| 測試 | 怎麼測 |
| --- | --- |
| 拖放閘 | 模擬拖放事件到畫布座標 → 模型多了一個操作，位置正確 |
| 刪除與 Undo | 選取後按 Delete → Ctrl+Z → 模型恢復 |
| 命令面板 | 按 Ctrl+P，輸入「深色」→ 第一個結果是切換主題，按 Enter 後樣式表改變 |
| 背景計算 | 送出一個慢工作（用示範用的「延遲後端」）→ 按取消 → 2 秒內回到閒置狀態，介面全程可以回應 |
| 過期結果 | 連續編輯 5 次 → 只有最後一個 revision 的結果被顯示 |
| 工作區 | 存檔、切換、還原 → 面板清單和狀態相同 |
| 記憶體警告 | 設成 30 個量子位元並要求密度矩陣 → 跳出警告，預設按鈕是「取消」 |

截圖不當測試，用 `tools/screenshot.py` 產生 `docs/screenshots/`，人工檢查。

---

### 8. 什麼時候跑

依風險選測試。作業驗收要一直通過，不能刪案例或放寬容差。

| 變更或時機 | 驗證內容 |
| --- | --- |
| 文件、註解 | 檢查相對連結、指令、檔名和相關文件測試 |
| 小型修正 | 重現案例、相關單元測試與回歸測試 |
| UI、主題、工作區 | 相關 GUI 行為測試與實際畫面驗收，記錄視窗尺寸、主題及模式 |
| 核心運算、轉譯、位元順序 | 單元測試、原生參考比對、Bell 驗收及必要的非對稱電路 |
| 效能、記憶體 | 同環境、同輸入的前後量測，註明樣本、單位、波動及功能回歸結果 |
| 大型重構、階段交付、關鍵相依套件升級或發佈 | Ruff、完整 pytest 與相關手動驗收。大型重構或發佈另驗證打包產物，階段交付依路線圖示範 |
| 程式碼提交前 | 核對暫存差異，跑 Ruff 及完整 pytest。純文件提交依文件列驗證 |

**結果紀錄**　通過、失敗、跳過、未執行、中斷分開列。沒有打包產物時冒煙測試會跳過，不能說已驗證打包版。CI 只跑 `not slow`，不等於完整測試。

#### 全套測試要跑多久

以當次實測為準（`& $python -m pytest --collect-only -q` 看數量）。比較耗時時固定 Python 版本、檔案清單、字型、行程數，記下測試數與 `--durations=40`。

- **一台機器一次只跑一組全套測試**，否則會慢好幾倍、吃光「提交記憶體」，嚴重時整個工作階段當掉。
- `ci.yml` 每次跑 Ruff、非介面測試、會讀文件的 GUI 測試。`gui.yml` 分四台跑介面測試（`--shard K/N`），只改文件時略過；要更快就加 `shard`。新 GUI 測試若讀 `docs/`，也要加進 `ci.yml`（`tests/test_ci_workflows.py` 檢查）。
- pytest-xdist：CI 開（`-n auto`），本機預設不開，要用加 `-n 2`，先看提交記憶體。每個行程有自己的暫存資料夾。
- 找最慢的測試：`& $python -m pytest --durations=40`。

#### 選擇 GUI 測試環境

- 設定、搜尋、命令邏輯用 `ctx`；需要字型、樣式、對話框、單一元件用 `themed`（`qtbot.addWidget` 登記），不要為每個主題重建主視窗。
- 跨面板、快捷鍵、版面、切換模式、模擬流程用 `gui`。驗升級用同一暫存資料目錄重開。
- 主題相容性逐個參數化（好分工、好找錯），字型不支援只標那個案例。
- `qtbot.addWidget` 的對話框測試結束時已刪除，fixture 收尾不要再呼叫。
- 取樣和精確態完成順序不定。兩者都要時，等 `ctx.result_state() == "valid"` 且 `ctx.results.statevector_revision == ctx.document.revision`；用 `caplog` 抓漏掉的例外。

#### 冷啟動與原生模組

啟動、離屏工具、打包自測都用 `qcs.gui.early.prepare_application()`：先顯示啟動畫面，**主執行緒先載入 Qiskit 與 `qiskit._accelerate`**，再並行載入其他。Qiskit 2.6.2 在 Windows 若由短命執行緒先載入，之後模擬可能 `0xC0000005`（[mimalloc 上游修正](https://github.com/microsoft/mimalloc/commit/b92c116b67d0)）。

GUI 測試也一樣（`tests/gui/conftest.py`），並只在介面執行緒回收循環垃圾。

改啟動順序或套件版本後跑 `& $python -m pytest tests/gui/test_early_start.py tests/app/test_smoke.py`（有一項在新行程追蹤原生模組首次載入位置）。不能只靠固定輪數判斷能否重現。

#### 長時間穩定性與操作示範

壓力測試預設 4 小時、每分鐘一輪，用暫存設定與本機模擬；輸出檔須不存在。先用 `--minutes 2 --interval 5` 試跑。

```powershell
& $python -m tools.stress_gui --minutes 240 --interval 60 --output gui-stress.csv
& $python tools/screenshot_docs.py beginner
& $python -m tools.record_bell
```

每輪切換主題與工作區、編輯復原 Bell 電路、模擬、逐步播放、掃描、VQE，核對復原副本、振幅與相位、取樣總數、保真度、基態能量。出錯或逾時就停，保留 CSV。

每輪記錄記憶體（常駐、私人、子行程）、子行程數、執行緒、Qt 元件數、誤差。看暖機後各時段中位數與趨勢。有完整時長的完成訊息且結束碼 0 才算完成（樣本不含瞬時峰值）。

#### 測試要穩定

等背景計算一律用 `qtbot.waitUntil(條件)`，不要結果一出來就讀畫面（`test_quantum_info_panel.py` 曾因此不穩）。

完整垃圾回收只在兩個 GUI 測試之間做（`tests/gui/conftest.py`），測試開始與 `gui` 建好視窗後凍結既有物件。要驗證物件釋放，就在測試裡自己建（凍結的物件 `gc.collect()` 收不到）。
