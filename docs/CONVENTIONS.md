# 開發與測試指南

Qircuit Studio 的架構鐵則、程式風格、測試與 commit 慣例。程式碼註解裡的「鐵則 N」指的是下面「架構鐵則」的第 N 條。

## 架構鐵則

1. **`qcs/core` 和 `qcs/app` 絕不 import Qt**（PySide6、shiboken6、QtAds）。有架構測試會檢查。
2. **不自己寫模擬器**。模擬一律用 Qiskit、Aer 或 `qiskit.quantum_info`；本專案只寫轉換、分析的包裝和介面。
3. **電路的唯一真實來源是 `CircuitModel`**。畫布、程式碼、QASM、結果都由它衍生。所有修改都必須經過 `Document.execute(編輯命令)`，才能 Undo。
4. **一切皆註冊**：新的閘、面板、命令、設定、匯出格式、後端，都透過註冊表加入。內建功能和外掛用同一套 API。
5. **一切皆命令**：介面上的每個動作，都必須是有 ID 的 `Command`，才會出現在命令面板，也才能自訂快捷鍵。
6. **不寫死顏色、字級、圓角、間距**。一律讀設計權杖（tokens）。QSS 元件要設定穩定的 `objectName` 和 `qcsRole` 屬性（這是公開的樣式片段 API，改名要記進 CHANGELOG）。
7. **計算一律在背景執行**，結果要帶 revision，過期的結果直接丟棄。介面執行緒不可以呼叫 Aer。Aer 計算時會鎖住整個行程，放在執行緒裡一樣會讓介面停住；單次可能超過 0.1 秒的要放到工作行程（`qcs/core/sim/dispatch.py`）。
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
- 量子位元順序分兩層（`qcs/core/bitorder.py`）：
  - **內部**（模擬、計數、狀態向量、讀取錯誤修正、IBM 結果、外掛的取樣後端）依照 Qiskit 慣例（little-endian）：計數字串 `"q1q0"` 的最右邊是 q0。
  - **介面**（圖表、表格、ket、Pauli 字串、斷點、斷言、匯出的 CSV）一律將 q0 放在最左邊（`|q0 q1 …⟩`）。只在顯示與讀取使用者輸入的地方用 `bitorder` 轉換，不要把介面順序存進內部資料。
  - 介面上顯示位元字串的地方，都要標明順序。
- 錯誤訊息透過 `app.errors.explain()` 轉成白話（標題、原因、解法、技術細節收起）。

### 介面程式

- 要監聽整個程式的事件時，用 `qcs.gui.app_events.listen_app_events` 登記，不要自己裝到 `QApplication`。每多一個 Python 過濾器，每個 Qt 事件都要多進一次 Python。
- 對話框繼承 `qcs.gui.motion.MotionDialog`，訊息視窗用 `release_when_closed`，臨時選單用完呼叫 `deleteLater()`。有父物件的視窗關掉後不會自己釋放，之後每次換主題都要替它重新套樣式。
- 對話框不要固定高度，`MotionDialog` 會依換行後的文字加高。內容再多，最小高度也要在 640 px 以內，1280 × 720 的螢幕才看得到最下面的按鈕。新的對話框加進 `tests/gui/test_dialog_sizes.py` 的清單，由它檢查。
- 面板不能比停靠區寬，超出的部分在畫面外，那裡沒有看得見的捲軸。長度不固定的文字（使用者取的名稱、筆數說明）用 `ElidedLabel` 縮略，一排按鈕用 `FlowRow` 換行，下拉選單設定最少字數。`tests/gui/test_panel_widths.py` 會用兩種語言在 1280 × 720 檢查所有面板。
- 表格一律用 `qcs.gui.widgets.data_table.DataTable`，不直接用 `QTableWidget`（有測試檢查）。字型、對齊、欄寬、列高與鍵盤操作的規則都在那裡，各面板只填內容。數字欄填鍵盤上的 `-`，由繪製器換成等寬的 −。
- 面板裡的圖要設最小高度（`metrics.RESULTS_FIGURE_MIN_HEIGHT`），否則矮的版面會把它壓到只剩刻度。旁邊的欄位比看得到的範圍高時，用 `qcs.gui.widgets.visible_height.VisibleHeight` 限制圖的高度，否則圖會跟著變高，橫軸就在畫面外。第一次有結果時，結果區會依面板的 `wanted_heights()` 決定拉多高（回傳「整張圖看得到的高度」和「有空間時想要的高度」）；沒有這個方法就用最小高度。
- 自己畫的直線要對齊實際像素，否則一條線會攤成一深一淡兩列，100% 縮放時看起來糊。線寬用 `qcs.gui.corners.device_width()`，位置用 `align_line()`；畫布上的閘由 `scene._to_pixels()` 處理。SVG、PDF 沒有像素，不要對齊。橫線、方框、叉這類圖形用畫的，不要用 — ▢ ✕ 等字元：字元由備用字型決定，對不齊像素（視窗按鈕見 `title_bar._glyph()`）。
- 依螢幕縮放畫好、存起來重複用的圖，要在 `QEvent.Type.DevicePixelRatioChange` 重畫，否則視窗搬到縮放不同的螢幕後會糊。中文字型也跟著縮放選（`fonts.CRISP_CJK_FONTS`），由主視窗更新。
- 循環垃圾只在介面執行緒回收（`qcs/gui/garbage.py`）。背景執行緒刪到 Qt 物件會讓程式當掉，所以不要自己呼叫 `gc.enable()`。完整回收會停幾十毫秒，等動畫播完才做，動畫裡也不要自己呼叫 `gc.collect()`。它靠「間隔 50 毫秒以內、還在跑的計時器」認出動畫，所以動畫的計時器要掛在元件底下，到位就停。

## 測試

新功能要附測試，修正缺陷要盡量附能重現原問題的回歸案例。計算相關功能須與 Qiskit 原生結果比對，方法與適用條件見[測試策略](#測試策略)。介面自動測試以 pytest-qt 驗證行為，實際畫面另行驗收。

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
| `docs/ROADMAP.md` | 每完成一個項目就打勾；階段狀態改變時更新 |
| `changelog.d/` | 每次 commit 都要有紀錄：一個 PR 一個檔案，分「新增」「修改」「修正」，[寫法](../changelog.d/README.md) |
| `CHANGELOG.md` | 平常不直接改，免得同時進行的 PR 互相衝突。發佈前執行 `tools/changelog.py` 併入 `changelog.d/` 並標上版本號 |
| `docs/使用說明.md` | 每個面向使用者的功能：怎麼用＋截圖位置 |
| `docs/ARCHITECTURE.md`、`docs/ARCHITECTURE-details.md` | 架構或資料格式有變動時 |
| `docs/擴充指南.md` | 樣式選擇器、設計權杖或外掛 API 有變動時 |

---

## 測試策略

> 核心原則：**本程式的每一個數字，都要能和「直接用 Qiskit 寫」的結果對上。** 我們不自己寫模擬器，所以測試的重點在檢查「轉換和膠水」沒有出錯。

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

在專案根目錄用 PowerShell 執行。採用 Python 3.12，執行與開發相依套件合併在 `requirements.txt`。僅在首次建置或套件需要同步時安裝。已存在的虛擬環境不需重建。

```powershell
if (-not (Test-Path -LiteralPath '.\.venv\Scripts\python.exe')) { py -3.12 -m venv .venv }
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
```

下表沿用上面的 `$python`。測試標記見 [pyproject.toml](../pyproject.toml)，慢測試與分片設定見 [tests/conftest.py](../tests/conftest.py)。在專用測試終端設定離屏環境，避免影響正常啟動的視窗。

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

在 PowerShell 跑介面或整套測試前，請先套用上方的離屏與字型設定，與 CI 相同。
Qt 的 offscreen 外掛透過 FreeType 載入字型。長時間測試累積許多字型後，可能用完 Windows C 執行階段預設的 512 條檔案串流；此時後備字型載入失敗，pytest-qt 會保留每一筆警告。「逐步檢視」反覆量表格欄寬時，這些記錄也會計入記憶體成長。

`tests/gui/conftest.py` 僅在 Windows 的 offscreen 測試行程內把串流容量調至至少 2048。這不改系統設定、正式程式或 Windows 原生畫面測試，也不關閉警告擷取。記憶體測試仍逐項檢查 8 MiB、1,500 個物件、圖表座標軸和時間軸快取上限。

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

固定本機 Aer 版本、模擬方法、電路與測量順序、雜訊模型、shots、種子和轉譯設定。在這些條件一致的原生比對中要求計數完全相同。參考電路同樣使用 `optimization_level=0`。有差異時檢查上述條件、電路轉換和位元順序。真機取樣和不同隨機條件的實驗依統計容差驗證。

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

另外加一組**不靠取樣**的精確檢查：用密度矩陣法加上讀取錯誤的混淆矩陣算出精確機率，要和上表的理論值吻合到 1e-4。這樣即使換了 seed，也能確認公式和雜訊模型是對的。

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

參考 [QASM 與專案檔測試](../tests/core/test_qasm_and_project.py) 和 [編輯操作測試](../tests/app/test_edits.py)。下表列出設計測試時可檢查的性質。涉及 Operator 等價的案例限於可表示為么正算符的電路。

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

不做「像素比對」（字型和縮放不同就會失敗，維護成本太高），改測**行為**：

| 測試 | 怎麼測 |
| --- | --- |
| 拖放閘 | 模擬拖放事件到畫布座標 → 模型多了一個操作，位置正確 |
| 刪除與 Undo | 選取後按 Delete → Ctrl+Z → 模型恢復 |
| 命令面板 | 按 Ctrl+P，輸入「深色」→ 第一個結果是切換主題，按 Enter 後樣式表改變 |
| 背景計算 | 送出一個慢工作（用示範用的「延遲後端」）→ 按取消 → 2 秒內回到閒置狀態，介面全程可以回應 |
| 過期結果 | 連續編輯 5 次 → 只有最後一個 revision 的結果被顯示 |
| 工作區 | 存檔、切換、還原 → 面板清單和狀態相同 |
| 記憶體警告 | 設成 30 個量子位元並要求密度矩陣 → 跳出警告，預設按鈕是「取消」 |

截圖不當成測試，而是用 `tools/screenshot.py` 產生 `docs/screenshots/` 裡的說明圖片，人工檢查。

---

### 8. 什麼時候跑

依照變更風險選擇測試，涉及多個範圍時合併驗證。作業驗收標準須持續維持，不能為了讓測試通過而刪減案例或放寬容差。

| 變更或時機 | 驗證內容 |
| --- | --- |
| 文件、註解 | 檢查相對連結、指令、檔名和相關文件測試 |
| 小型修正 | 重現案例、相關單元測試與回歸測試 |
| UI、主題、工作區 | 相關 GUI 行為測試與實際畫面驗收，記錄視窗尺寸、主題及模式 |
| 核心運算、轉譯、位元順序 | 單元測試、原生參考比對、Bell 驗收及必要的非對稱電路 |
| 效能、記憶體 | 同環境、同輸入的前後量測，註明樣本、單位、波動及功能回歸結果 |
| 大型重構、階段交付、關鍵相依套件升級或發佈 | Ruff、完整 pytest 與相關手動驗收。大型重構或發佈另驗證打包產物，階段交付依路線圖示範 |
| 程式碼提交前 | 核對暫存差異，跑 Ruff 及完整 pytest。純文件提交依文件列驗證 |

**結果紀錄**　分開列出通過、失敗、跳過、未執行及中斷的項目。沒有打包產物時冒煙測試可能跳過，此時不得宣稱已驗證打包版。CI 只涵蓋 `not slow`，不可等同完整測試。

#### 全套測試要跑多久

測試數量與執行時間以當次實測為準。數量隨參數化與外掛變動，可用 `& $python -m pytest --collect-only -q` 查目前清單。要比較改動前後的耗時，兩次都固定 Python 版本、檔案清單、字型與行程數，記下測試數和 `--durations=40` 的輸出。單檔速度不能直接推算整條 CI。

- **同一台機器上一次只跑一組全套測試。** 同時跑好幾組，每組都會慢好幾倍，還會吃掉 Windows 的「提交記憶體」上限（RAM 加分頁檔；每個 Qiskit＋Qt 的行程都要預訂不少），嚴重時整個工作階段會當掉。
- CI 分成兩個檔。`ci.yml` 每次都跑：Ruff 與不含介面的測試，另外加上會讀文件的 GUI 測試。`gui.yml` 跑介面測試，分給四台機器（`--shard K/N`，依測試名稱的雜湊分，合起來涵蓋全部非慢速的 GUI 測試），只改文件時略過。要再快就在 `gui.yml` 的 `shard` 多加一個數字。新的 GUI 測試若會讀 `docs/`，也要加進 `ci.yml`（`tests/test_ci_workflows.py` 會檢查）。
- 平行跑（pytest-xdist）：**CI 有啟用**（`-n auto`，由 CI 執行環境決定行程數）。**本機預設不平行**；要用就加 `-n 2` 之類，先看「提交記憶體」還剩多少。平行時每個行程用自己的暫存資料夾（`tests/conftest.py`）。
- 要找出現在最慢的測試：`& $python -m pytest --durations=40`。

#### 選擇 GUI 測試環境

- 純設定、搜尋和命令邏輯先用 `ctx`。只需要真實字型、樣式、對話框或單一元件時用 `themed`，以 `qtbot.addWidget` 登記自建視窗。避免讓單一元件測試為每個主題重建整個主視窗。
- 跨面板、快捷鍵、儲存版面、切換模式與模擬流程用 `gui`。需要驗證升級時，用相同的暫存資料目錄重開。分別檢查畫面、儲存資料及結果的版本。
- 主題相容性逐個參數化，讓 pytest-xdist 可以分配工作，找出是哪個主題失敗。保留完整的主題集合，字型不支援時只標示受影響的個案。
- `qtbot.addWidget` 登記的對話框在測試結束時已經刪除，fixture 收尾不要再呼叫它的方法。
- 取樣和精確態可依任何順序完成。兩者都需要時，等 `ctx.result_state() == "valid"` 且 `ctx.results.statevector_revision == ctx.document.revision`。只有畫面的第一個欄位正確仍可能漏掉事件處理的例外，測試可用 `caplog` 檢查。

#### 冷啟動與原生模組

正式啟動、離屏工具和打包版自測都用 `qcs.gui.early.prepare_application()`。先顯示啟動畫面，再由主執行緒第一次載入 Qiskit 與 `qiskit._accelerate`，之後才並行載入 Aer 與介面。Qiskit 2.6.2 在 Windows 若由短命的執行緒先載入，該執行緒退出後，後續模擬可能發生 `0xC0000005`。相關背景見 [mimalloc 的上游修正](https://github.com/microsoft/mimalloc/commit/b92c116b67d0)。

GUI 測試也由主執行緒先載入 Qiskit（`tests/gui/conftest.py`），並只在介面執行緒回收循環垃圾，和正式程式相同。

修改啟動順序或套件版本後，跑 `& $python -m pytest tests/gui/test_early_start.py tests/app/test_smoke.py`。其中一項會在全新的行程追蹤原生模組第一次載入的位置，避免已經載入的模組讓錯誤通過。不能只靠固定輪數判斷有沒有重現。

#### 長時間穩定性與操作示範

以下命令從專案根目錄執行，沿用上面的 `$python`。壓力測試預設跑 4 小時，每分鐘開始一輪，使用暫存設定與本機模擬。輸出檔必須尚未存在，可先用 `--minutes 2 --interval 5` 試跑。

```powershell
& $python -m tools.stress_gui --minutes 240 --interval 60 --output gui-stress.csv
& $python tools/screenshot_docs.py beginner
& $python -m tools.record_bell
```

每輪會切換主題與工作區、編輯並復原 Bell 電路、模擬、逐步播放、掃描雙位元雜訊與執行單位元 Z 的 VQE。測試核對復原副本、Bell 振幅與相對相位、取樣總數、掃描保真度與基態能量。發生例外或逾時就停止，保留先前的 CSV。

每輪結束後記錄主程式常駐與私人記憶體、子行程數與常駐記憶體、執行緒、Qt 元件數和誤差。比較暖機後各時段的中位數與趨勢，檢查元件與子行程是否持續增加。這些樣本不含運算中的瞬時峰值。確認結尾有完整時長的完成訊息且程序結束碼為 0，再判定長測完成。

#### 測試要穩定

測試裡等背景計算（精確態、模擬結果、掃描…）一律用 `qtbot.waitUntil(條件)`，不要「結果一出來就立刻讀畫面」：背景工作的完成順序在機器忙的時候會變，沒等的測試就會時過時不過。（`test_quantum_info_panel.py` 就因此不穩定過：精確態比模擬結果晚到，面板還是空的。）

完整的垃圾回收只在兩個 GUI 測試之間做，由 `tests/gui/conftest.py` 負責。測試行程會累積上百萬個前面測試留下的物件，走一遍要停半秒到一秒多；落在測試途中的話，看時間的測試就會偶爾失敗。所以每個測試開始時會先凍結既有的物件，`gui` 建好視窗後再凍結一次。要驗證物件有沒有被釋放，就在測試裡自己建立它：凍結的物件，`gc.collect()` 收不到。
