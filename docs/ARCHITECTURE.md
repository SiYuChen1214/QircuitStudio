# Qircuit Studio 架構設計

> 這裡只寫看程式碼不容易看出來的事：分層、資料怎麼流動、相容與安全規則、已知陷阱。欄位和函式的細節以連結的原始碼為準。
> 開發規則見[開發與測試指南](CONVENTIONS.md)，外掛與樣式片段見[擴充指南](擴充指南.md)，進度見[路線圖](ROADMAP.md)。

## 0. 一句話說明

本機桌面的量子電路編輯與模擬程式。量子計算都交給 Qiskit、Qiskit Aer 與 `qiskit.quantum_info`，本專案負責編輯、管理、呈現和匯出。

## 1. 設計原則

核心與介面分離、電路只存在 `CircuitModel`、一切皆註冊與命令、計算在背景執行、外觀由設計權杖產生。完整規則見[架構鐵則](CONVENTIONS.md#架構鐵則)。

## 2. GUI 框架評估

選用 **PySide6（Qt Widgets）＋ Qt Advanced Docking System（QtAds）**。QtAds 支援分割、分頁、浮動與版面儲存，matplotlib 可以原生嵌入，PySide6 採 LGPL 授權（PyQt6 是 GPL）。不用 QML，因為 QtAds 和 matplotlib 嵌入都建立在 Widgets 上，混用會複雜很多。

## 3. 分層與模組

```
qcs.gui   PySide6：視窗、面板、畫布、主題引擎、執行緒與行程管理
   │ 呼叫命令、讀取狀態            ▲ 事件、結果（帶 revision）
   ▼                               │
qcs.app   不含 Qt：文件與 Undo、命令、設定、工作區、外掛、樣式計算、介面字串
   ▼
qcs.core  純 Python：模型、閘、轉換、模擬、分析、雜訊、檔案格式
   ▼
Qiskit · Qiskit Aer · qiskit-ibm-runtime（假後端與 IBM 外掛）
```

**相依規則**：只能 `gui → app → core → Qiskit`，不可反向。外掛經由 `PluginAPI` 註冊功能。`app` 自成一層，是因為命令、設定、Undo 和外掛管理不屬於量子計算，也不需要 Qt。這樣沒有視窗也能執行和測試。

### 3.1 模組職責

| 模組 | 職責 |
| --- | --- |
| `core.model`、`core.gates`、`core.expr`、`core.convert` | 電路與實驗、閘的註冊表、參數算式、和 Qiskit 互轉 |
| `core.sim`、`core.noise`、`core.mitigation` | 模擬與工作行程、比較、掃描、轉譯檢視；雜訊與假後端；讀取錯誤緩解 |
| `core.analysis`、`core.inspector`、`core.viz` | 量子資訊的數值；逐步檢視、糾纏曲線、最佳化提示；matplotlib 圖表 |
| `core.physics`、`core.vqe`、`core.templates` | 哈密頓量、光譜與時間演化；VQE；範本 |
| `core.io`、`core.exporters`、`core.messages` | 專案檔、QASM、程式碼產生；匯出格式；程式產生的說明文字 |
| `app.document`、`app.edits` | 模型、Undo／Redo、`revision`；所有電路編輯 |
| `app.commands`、`app.settings`、`app.workspaces`、`app.plugins` | 命令、設定、工作區、外掛 |
| `app.style`、`app.i18n`、`app.recovery`、`app.secrets` | 調色盤與權杖、介面字串、當機復原、洗除祕密值 |
| `gui.jobs` | 背景執行緒與工作行程的調度 |
| `gui.*`（其餘） | 停靠系統、畫布、主題套用、面板、對話框、共用元件 |

## 4. 電路資料模型

### 4.1 為什麼不直接用 `QuantumCircuit` 當模型

編輯器需要 `QuantumCircuit` 沒有的資訊：畫布上的欄位、參數的原始算式（`pi/4` 而不是 0.785…）、具名參數的目前值，以及每個操作的穩定 ID。

### 4.2 資料結構

定義在 [circuit.py](../qcs/core/model/circuit.py) 與 [experiment.py](../qcs/core/model/experiment.py)。
- `Operation.id` 不隨刪除或排序改變，選取、Undo、斷點都用它指到閘。`qubits` 的順序是控制位元在前、目標在後。
- `condition` 是（古典位元, 值），只支援單一位元、作用在單一操作。
- 自訂閘的定義放在 `CircuitModel.definitions`，閘代號是 `custom:名稱`。分成複合閘和矩陣閘，最多 5 個位元，不支援具名參數與巢狀，見 [custom.py](../qcs/core/gates/custom.py)。矩陣閘檢查 U†U ≈ I，容許誤差 1e-10。
- 「怎麼跑」（`Experiment`）和「電路長什麼樣」（`CircuitModel`）分開存。取樣後端的代號不存進專案檔，因為它取決於這台電腦裝了哪些外掛。

### 4.3 欄位（column）規則

規則在 [layout.py](../qcs/core/model/layout.py)，畫布與匯出共用。
- 一個操作佔用從最小到最大位元的整段列，中間跨過的線也算。
- 欄位由操作順序算出，盡量靠左。`Operation.column` 只是最小欄位，使用者刻意留空欄時才大於 0。
- 古典位元也算相依，條件閘一定排在寫入該位元的測量右邊。

### 4.4 參數與算式

參數存成字串，由 [expr.py](../qcs/core/expr.py) 用 `ast` 解析白名單內的語法，**絕不使用 `eval`**。`τ` 平常是 2π；電路裡有參數叫 `τ` 時，指那個參數。

### 4.5 和 Qiskit 的轉換

**`to_qiskit`** 依操作順序建立電路，具名參數預設代入目前值。
- `for_state=True` 拿掉結尾的測量，供精確狀態向量使用。有中途測量、重置或條件時沒有單一的純態，會丟 `StateUnavailable`。
- 測量 X 基底時加上的 H 是真正的閘，會套用雜訊。
- 模擬用單一古典暫存器。保留多個暫存器會讓計數字串多出空格，所以只有 QASM 匯出才保留。

**`from_qiskit`** 供 QASM 匯入與程式碼編輯使用。
- 認不得的閘、`else`、迴圈和 `switch` 會明確拒絕，不默默丟掉。`if` 只支援單一古典位元、裡面一個操作。
- 檔案可以用內建閘的名稱定義別的內容，所以 6 個位元以內會比對矩陣，不同就拒絕。

### 4.6 閘的註冊表

內建閘和外掛閘都用 [GateSpec](../qcs/core/gates/registry.py)。矩陣一律由 Qiskit 計算，不手寫。查規格用 `CircuitModel.spec(gate)`，它也認得這份電路的自訂閘。

## 5. 模擬核心

### 5.1 請求與結果

`SimRequest`（電路快照、實驗、`revision`）經 `run_simulation` 得到 `SimResult`，見 [service.py](../qcs/core/sim/service.py)。精確狀態向量最多 22 個位元，含雜訊的密度矩陣與保真度最多 10 個。`SimResult.config_hash` 和目前設定不同就標示過期。

### 5.2 後端協定

取樣後端是 `SAMPLING_BACKENDS` 裡的 [SamplingBackend](../qcs/core/sim/backends.py)，內建 `aer` 與 `aer_mps`。它只換取樣這一步，精確狀態與密度矩陣仍由核心計算。設定的後端不能用時改用 `aer`，設定值不變。`aer_options` 是模擬器、記憶體估算、匯出腳本與執行紀錄的共同來源，不要各自維護。
- 後端收到已加好測量的電路，回傳原始計數。位元順序與空格由 `service._counts` 統一處理。
- 模擬的轉譯固定用 `optimization_level=0`，否則最佳化會改變雜訊套用的位置。
- **重複測量**：Aer 走測量取樣時，同一個古典位元寫入幾次就套幾次讀取錯誤。`recount_rewrites` 只在這種情況重新取樣。
- **MPS 截斷檢查**：可能截斷時，另一個行程同時估計保真度。它讀的 `mps_log_data` 由整個行程共用而且沒有上鎖，和其他 MPS 模擬放在同一個行程會當掉。檢查失敗時計數仍然有效。

### 5.3 記憶體估算

`core.resources.estimate_bytes` 以每個複數 16 bytes 計算，再乘 2 當作暫存空間：
- 狀態向量：2 × 16 × 2ⁿ。密度矩陣、unitary：2 × 16 × 4ⁿ。
- MPS（鍵維度上限 χ）：2 × 16 × 2χ² × n ×（邏輯處理器數＋1），不超過狀態向量的估算。Aer 的每個執行緒各用一份，多的一份給截斷檢查。

執行前取第一個符合的條件來估：
1. 雜訊開啟且 n ≤ 10：密度矩陣。
2. n > 22，而且後端公布了鍵維度上限：MPS（內建 `aer_mps` 的上限是 64）。
3. 其他：狀態向量。

超過可用記憶體的 40% 先詢問，超過 100% 就擋下。估算不含工作行程本身（每個約 0.18 GB）、電路物件，以及取樣次數很多時的計數。

**量測方式**：用 30 位元、鍵維度撐滿 64 的含雜訊電路，加總主程式、取樣、檢查三個行程的 RSS 峰值增量，再減去上限改成 2 時的用量，得到張量占的部分。每個設定跑 3 次取最大。在 Linux、qiskit-aer 0.18.4 上，估算是張量實測值的 1.5～1.7 倍。Windows 沒有量過。

**`max_memory_mb` 的限制**：Aer 自己的檢查不看鍵維度上限，會誤擋只需幾十 MB 的電路，所以有上限時 `mps_options()` 設成 10⁹。改動前要先測：
- 不能用 `-1` 關閉。平行跑雜訊軌跡時，Aer 仍會拒絕，或一次都不取樣。
- 不能到 2³²。Aer 內部的 32 位元整數會溢位，小電路會出錯，或一次都不取樣。
- 例外是模型面板：它可到 256 個位元，但每次只跑一個 shot，所以可以用 `-1`。這個面板沒有執行前的記憶體估算。

### 5.4 雜訊

`NoiseProfile` 由快速設定（p1、p2、讀取錯誤）加上進階規則 `NoiseRule` 組成。通道註冊在 [NOISE_CHANNELS](../qcs/core/noise/channels.py)，誤差只用 Aer 的官方函式建立。

**合併規則**（[plan.py](../qcs/core/noise/plan.py)）
- Aer 對某些位元單獨指定的誤差，會**取代**同一個閘的「全部位元」誤差。所以本專案先依規則順序把每個（閘, 位元）的誤差合併，再加進 `NoiseModel`。單位元通道用在雙位元閘上時，兩個位元各作用一次。
- 讀取錯誤不疊加：沒指定位元的規則取代快速設定，指定位元的只改那幾個，後面的優先。
- Aer 不認得的 1、2 位元閘會換成帶標籤的矩陣閘，每個閘只套一次雜訊。

**假後端**（[fake.py](../qcs/core/noise/fake.py)）
- 直接用 `NoiseModel.from_backend`，這時快速設定與進階規則都不套用。不轉成規則，是因為真機雙位元閘的兩個位元用不同的 T1、T2，一條規則表示不了。
- 電路會拆成後端的基底閘，每個基底閘套一次雜訊。qi 對應實體位元 i，不做排線。沒有校正資料的位元或連線沒有雜訊，由 `backend_warnings` 說明。

**讀取錯誤緩解**（[mitigation](../qcs/core/mitigation/)）
- 用全 0 與全 1 兩個電路校正，各位元獨立，再以非負最小平方法還原。直接反矩陣可能得到負機率。最多 10 個位元，電路有測量元件時不做。
- 這是結果的後處理，不改 `SimResult`，也不算進 `config_hash`。模擬的校正只含讀取錯誤；真機校正用的 X 閘本身也有誤差，會混進去。
- 在執行緒與行程裡算的結果不保證逐位元相同，因為 OpenBLAS 會各自挑選處理器核心程式。校正矩陣必須完全相同，機率類的數值最多差 1e-12。

**比較與掃描**
- 比較（[compare.py](../qcs/core/sim/compare.py)）的每一列，和單獨用那份設定執行的結果相同。最多 3 種雜訊，取樣後端固定為 `aer`。
- 掃描（[scan.py](../qcs/core/sim/scan.py)）是精確值，沒有取樣雜訊。讀取錯誤不影響保真度，但會影響機率與 Pauli 期望值。掃的是變數本身的值，不換算單位。

### 5.5 背景執行與取消

短工作在 `QThread` 裡算，久的交給常駐的 `WorkerProcess`（`spawn`）。

**為什麼要用行程**
- Aer 開始計算後無法中途停止，只有結束行程才能立刻取消。Aer 和 SciPy 的 `nnls` 計算時一直握著 GIL（Python 的全域鎖），放在執行緒裡介面一樣會停住。
- 有些 MPS 電路會讓 Aer 當掉或永遠算不完，放在行程裡不影響主程式。

**怎麼分**（[dispatch.py](../qcs/core/sim/dispatch.py)）
- 估計最久的一次 Aer 呼叫超過約 0.1 秒，就送去工作行程。MPS、假後端，以及位元數達到 `sim.process_over_qubits`（預設 18）的一律送。改動模擬或緩解的計算步驟時，要一起檢查這裡的係數。
- 用到外掛的閘或取樣後端時只能留在執行緒，因為工作行程裡沒有外掛模組。

**行程管理**
- 模擬、截斷檢查、緩解各用一個行程。一個 `WorkerProcess` 一次只能做一件工作，共用會讓其中一邊永遠等不到結果。
- 編輯停下來後預先開好下次會用到的行程；面板關閉時要結束自己開的行程。開不了就退回執行緒：結果一樣，但介面會停住。
- 「取消」只管模擬和它的檢查。緩解過期時丟棄結果。
- 主執行緒先載入 Qiskit 的原生模組，才能把工作交給短期執行緒。執行中的工作由[集合](../qcs/gui/jobs/lifetime.py)持有，面板先關閉也不會被回收。

**OpenBLAS 執行緒數**
- Windows 會為每個 OpenBLAS 執行緒預訂約 0.17 GB，所以工作行程設 1、主程式設 4。
- 緩解用的行程例外，和主程式一樣多，數字才會盡量一致。
- `QCS_OPENBLAS_DEFAULT` 記住哪個值是程式設的，使用者自己設的不會被改掉。子行程繼承啟動當下的環境變數，所以 `start()` 期間要上鎖，結束後還原。

**主程式意外結束時**（[orphan.py](../qcs/core/sim/orphan.py)）
- 閒置的工作行程由一條執行緒等主程式消失，再自行結束。
- 計算中 GIL 被握住，那條執行緒輪不到，所以靠作業系統：Linux 用管線的 `F_SETSIG = SIGKILL`，Windows 用 `KILL_ON_JOB_CLOSE` 的 Job Object。
- 不用 `PR_SET_PDEATHSIG`：它看的是開行程的執行緒，`QThread` 結束就會誤殺還要用的行程。
- 不讓工作行程用一般的 `return` 結束：Python 會等佇列送完，沒有人收時可能永遠卡住。

## 6. 資料流與事件流

### 6.1 編輯 → 模型 → 模擬 → 視覺化

```
使用者操作 → 命令 → Document.execute(編輯)
  → 修改 CircuitModel、記入 Undo、revision += 1、發出 changed
      ├─ 畫布與程式碼面板更新
      ├─ 停 120 ms 後，在背景重算精確狀態向量
      └─ 取樣與雜訊結果標示過期

使用者按「執行」→ 檢查後端與記憶體 → JobRunner → 執行緒或工作行程
  → SimResult → ResultsStore → 各面板重畫
```

斷點等不影響電路的資料，用 `Document.touch_extras()` 標成未存變更。它不動 `revision`，結果才不會跟著過期。

### 6.2 反向流程：QASM 編輯 → 電路

停止輸入 500 ms 後解析；存檔、匯出、執行、關閉視窗時不等。失敗就在對應的行號說明，模型不動。成功則以 `ReplaceCircuit` 套用，可以復原。匯出時改寫過的參數與暫存器名稱（例如 `t` 寫成 `t_0`），讀回時依原電路換回來。Qiskit Python 程式碼只供顯示，不反向編輯（D3）。

### 6.3 錯誤流程

例外經過 [app.errors.explain](../qcs/app/errors.py) 轉成標題、原因、解法和收起的技術細節，並先洗掉祕密值。工作行程會把原本的例外送回來，說明和在主程式裡出錯時一樣。

## 7. 工作區與擴充性（Obsidian 式）

### 7.1 面板（Panel）

[PanelSpec](../qcs/app/panels.py) 只描述面板，`QWidget` 由 gui 層建立，所以 app 層不需要 Qt。
- 開窗時先排好所有空的停靠元件，再放內容。先放內容的話，每次分割都要替整個面板重新套樣式。
- 圖表動畫用 `draw_moving()` 只畫會動的部分；分割器滑動時（`GLIDING` 標記）等停下來才重畫。

### 7.2 工作區配置（Workspace）

工作區記錄版面、開啟的面板、面板狀態與設定覆寫。內建清單是 [workspaces.py](../qcs/app/workspaces.py) 的 `BUILTINS`。`Ctrl+Alt+數字` 依清單順序對應，新增時放在最後，既有編號才不會變。

### 7.3 命令系統與命令面板

選單、工具列、右鍵選單、命令面板和快捷鍵都從 [Command](../qcs/app/commands.py) 的 ID 產生，外掛的命令也一樣。

### 7.4 快捷鍵（Keymap）

預設值來自 `default_keys`，使用者的覆寫存在 `keymap.json`。同一組按鍵可以靠 `when` 條件在不同情境綁不同命令。

### 7.5 設定（Settings）

設定視窗由 [SettingSpec](../qcs/app/settings.py) 自動產生，外掛的設定也會出現。「匯出設定檔」（`.qcsprofile`）**不含**外掛開關、最近開啟、上次版面和 IBM token。匯入別人的設定檔不能順便啟用會執行程式的外掛。匯入前先預覽並備份到 `data\backups\`，檔名要防路徑穿越。

### 7.6 外掛系統

外掛的寫法、可用的 API 與尚未提供的擴充點見[擴充指南](擴充指南.md#外掛)。實作在 [plugins.py](../qcs/app/plugins.py)。
- **擁有者**：每個註冊項目都帶 `owner`。停用或載入失敗時依它移除。
- **停用**：電路（含自訂閘的定義）還在用外掛的閘時，丟 `PluginInUseError`，什麼都不動。成功停用有閘的外掛時，清掉復原歷史與剪貼簿裡的那些閘，否則復原後會畫不出來。外掛的設定值保留，重新啟用就回來。
- **行程邊界**：外掛模組在 `spawn` 的工作行程裡不存在，相關工作留在執行緒。
- **面板**：`DockingHost.sync_panels()` 讓停靠區和註冊表一致。每次都向 QtAds 要目標區域，不保存參照，因為包裝物件可能已經失效。
- **`GATES` 是整個程式共用的**：接上 `GATES.changed` 的面板被銷毀時，一定要取消連接。
- **安全模式**：啟動時按住 Shift，不載入外掛與樣式片段。

## 8. 外觀系統（One UI 式）

### 8.1 設計權杖（tokens）

權杖涵蓋顏色、閘類別色、字型、圓角、間距、控制項尺寸與動態，清單見[可用的權杖](擴充指南.md#可用的權杖)。控制項高度不隨密度縮放。Python 版面用 [metrics.py](../qcs/gui/metrics.py) 讀取，新的寫死值會被測試擋下。

### 8.2 由強調色產生調色盤

強調色轉成 OKLCH，固定色相、調整明度產生色階，中性色也帶一點同樣的色相。超出 sRGB 時先降彩度。文字與邊界的對比不足時，自動調整明度。計算在 [app/style](../qcs/app/style/)，不依賴 Qt。

### 8.3 套用流程（即時生效）

```
主題 → 使用者調整 → 權杖片段 → 權杖 ─┬→ QSS 樣板＋使用者的 QSS 片段
                                     ├→ 電路畫布
                                     └→ matplotlib
```

**換樣式的順序不能改**（[engine.py](../qcs/gui/theme/engine.py)）：設字型、設配色、清空樣式表、送完通知，再套新樣式表。
- 先清空，停頓約減半。原地替換時，元件會隨每一層父元件各重套一次。
- 通知若在新樣式之後才送達，Qt 會再重套一輪，還會弄丟字型。
- 內容和上次相同就跳過。Qt 收到相同的樣式表也會全部重套，約 0.4 秒。

### 8.3a 樣式片段（3-2b 實作）

用法見[擴充指南](擴充指南.md#樣式片段)。新放進資料夾的片段預設停用。
- **每個 QSS 片段要單獨驗證**：Qt 遇到錯誤會丟掉後面所有規則，串在一起會拖累其他片段。驗證用的暫時元件會繼承整個程式的樣式，要先扣掉沒有片段時的警告數。
- 很多編輯器存檔時會換掉原檔，監看會消失，所以每次重新載入後要重新登記路徑。

### 8.4 樣式選擇器約定（selector contract）

`objectName` 與 `qcs*` 動態屬性是公開 API，清單見[選擇器](擴充指南.md#選擇器)，改名要寫進變更紀錄。畫布與圖表不受 QSS 控制，要用權杖片段。

### 8.5 One UI 視覺語言

圓角卡片，以明度差和細邊框表現層次，不用重陰影。進階選項預設收起。

### 8.6 可調整項目

主題、強調色、字型、字級、圓角、密度、動態效果與閘類別色即時生效。介面縮放要重新啟動，因為 `QT_SCALE_FACTOR` 只能在建立 `QApplication` 前設定。

### 8.6a 主題的資料模型（3-2a 實作）

基本款由 `mode`（明暗）、`contrast`（對比）、`surface`（玻璃或平面）決定，見 [themes.py](../qcs/app/style/themes.py)。風格款是基本款加上權杖覆寫，存在 `brand_themes/`。
- 使用者主題放在 `themes\*.json`，以 `base` 繼承基本款，`tokens` 最後覆蓋。壞檔略過並警告，找不到主題就退回 `studio-light`。舊設定 `appearance.mode` 由 `Settings.LEGACY_KEYS` 轉成 `appearance.theme`。
- **陷阱**：換主題時 QtAds 會把自己的樣式表裝回 `CDockManager`，蓋過我們的樣式。`DockingHost` 用事件篩選器清掉它。

### 8.7 匯出用的主題和介面主題分開

匯出圖片預設用白底的「紙本」主題，適合放進報告，也可以改成跟隨介面。

## 9. 匯出與報告

支援電路圖、結果圖、LaTeX、CSV、OpenQASM 2／3、可獨立執行的 `.py` 與專案檔，用法見[使用說明](使用說明.md)。預設存到上次匯出的資料夾，其次是桌面。同名時整批加編號，不覆蓋。外掛的匯出格式（[exporters.py](../qcs/core/exporters.py)）註冊時，會自動加上命令 `export.format.<id>`。

**專案檔相容性**

專案檔 `.qcs` 是 JSON，讀取時依 `format_version` [逐版升級](../qcs/core/io/migrations.py)，寫入在 [project.py](../qcs/core/io/project.py)。
- 沒有模型，或模型最多 16 位元時寫**第 8 版**，讓舊版程式也能開啟。
- 第 8 版遇到 v1.0.3 無法解析的自訂式子時，另存完整的 `hamiltonian_full`。這類檔案在舊版只能開啟電路，另存可能丟失模型。
- 17～256 位元的模型寫**第 9 版**，舊版會提示更新。讀到有兩個欄位的第 8 版檔案時，以 `hamiltonian_full` 為準。完整模型損壞就報錯，不改用縮小的副本。
- `CircuitModel.file_snapshot()` 把 `2pi/3` 存成舊版也讀得懂的 `2*pi/3`。
- 第 8 版起，使用者輸入的位元字串與 Pauli 字串以最左邊為 q0，升級時會反轉舊字串。電路與矩陣仍是 Qiskit 慣例。

## 9a. 電路檢視器（逐步檢視，階段 5e）

`build_timeline` 在背景算好每一步的狀態，`StepInspector` 保存游標、斷點與基準，面板只查表，見 [timeline.py](../qcs/core/inspector/timeline.py)。

**步驟的定義**
- 執行順序依（畫布欄位, 在 `operations` 裡的順序）排序。
- 第 0 步是 |0…0⟩，第 k 步是執行完第 k 個操作之後。隔板也算一步。點閘就到那個閘的步驟，點空白處就到那一欄執行完的步驟。
- 最後一步必須和 `compute_statevector` 相同，連全域相位都一樣。

**狀態的意思**
- 測量不記錄結果，之後顯示所有結果的平均，不是某一次的結果。
- 條件閘依古典位元的值分支計算，再把各分支加總。
- 雜訊態沿用一般執行的雜訊模型，最後一步和一般執行相同。讀取錯誤不在態裡。
- 混合態沒有相對相位。它的熵包含古典混合，不是純粹的糾纏。對數負性不會因古典混合而變大。

**上限**：理想態 16 個位元，密度矩陣與雜訊態 8 個，條件分支另限 6 個古典位元。狀態太大時只存檢查點，其餘重算。

**其他規則**
- 斷點、斷言與基準用操作 ID 記錄，不用步驟編號。開檔時要先載入電路，才能載入它們。其他面板經 `displayed_ideal`、`displayed_noisy` 跟著游標顯示。
- 斷點只在條件由不成立變成立時觸發，手動切換步驟不檢查。
- 最佳化提示只比對緊鄰的閘，不判斷交換：寧可少標，不能標錯。一次套用多筆時，先對原電路驗證整組，再依序套用。

## 9b. 轉譯檢視（階段 6a）

比較最佳化等級 0～3 在不同基底閘與連線下的深度與閘數，見 [transpile_view.py](../qcs/core/sim/transpile_view.py)。這裡只供檢視，不影響模擬或存檔。
- 固定 `seed_transpiler`，否則排線是隨機的，結果無法重現。
- 等價檢查會還原排線造成的置換，並忽略全域相位。有中途測量、重置、條件，或轉譯後超過 10 個位元時跳過。

## 9c. 介面語言（階段 6b）

- 介面文字在 `app/i18n/`，程式產生的說明在 `core/messages/`。分成兩套，是因為 core 不能依賴 app。
- 語言在啟動時決定，改了要重新啟動。工作行程從環境變數 `QCS_LANGUAGE` 得知語言。`lmsg()` 要在函式裡呼叫，模組載入時語言還沒設定。
- Qt 內建的文字另外載入 `.qm` 檔。少了它不會報錯，只會顯示英文，由測試檢查。

## 9d. 打包成 .exe（階段 7b）

[build_exe.py](../tools/build_exe.py) 用 PyInstaller 的資料夾版（onedir）打包，`plugins\` 與 `docs\` 放在 exe 旁邊，讓使用者看得到、改得了。
- 不用單一檔案（onefile）：每次啟動、每個工作行程都要重新解壓縮。
- `main.py` 要先呼叫 `freeze_support()`，否則每個工作行程都會再開一個主視窗。
- PyInstaller 每次啟動都會換掉 matplotlib 的快取位置，導致重掃字型。[mpl_cache.py](../qcs/app/mpl_cache.py) 把它固定在 `data\cache\`，程式搬家後重建。
- 開發版要設 AppUserModelID，工作列才會顯示正確的圖示。打包版不能設，否則釘選的捷徑和視窗會分成兩個圖示。
- `main.py --smoke` 用暫存的 `data\` 檢查打包結果，不碰使用者設定。

## 10. 資料夾結構

```
QircuitStudio/
├─ main.py         進入點
├─ qcs/            主套件：core/、app/（都不含 Qt）、gui/
├─ plugins/        examples/（範例）與 ibm_quantum/
├─ tests/          core、app、gui、reference（和 Qiskit 比對）、acceptance（驗收）
├─ docs/、tools/   說明文件；打包、截圖、變更紀錄等工具
├─ changelog.d/    還沒發佈的變更
└─ data/、output/  個人設定、匯出的備用位置，都不進 git
```

## 11. 使用者資料存放位置（可攜模式，D6 = B）

設定放在程式資料夾旁的 `data\`，整個資料夾搬走就能用。無法寫入時退回 `%APPDATA%\QCircuitStudio\` 並提示。路徑一律由 [paths.py](../qcs/app/paths.py) 提供，不要寫死。

```
data\
├─ settings.json、keymap.json、plugin-state.json、recent_files.json、recent_commands.json
├─ workspaces\、themes\、snippets\、noise_profiles\、templates\
├─ plugins\、recovery\、backups\    使用者外掛、當機復原、匯入設定檔前的備份
└─ ibm_jobs.json                  IBM 工作紀錄（不含 token）
```

**只允許開一個**：同一個 `data\` 只能有一個執行個體，否則設定會互相覆蓋。第二個會叫出第一個的視窗，然後結束。要在讀寫任何設定之前判斷，見 [single_instance.py](../qcs/gui/single_instance.py)。

**當機復原**（[recovery.py](../qcs/app/recovery.py)、[autosave.py](../qcs/gui/autosave.py)）
- 未存的變更另存到 `data\recovery\autosave.json`，**絕不改使用者的 `.qcs`**。
- 啟動模擬前也會先寫一次。先寫暫存檔再取代，中途當機不會弄壞上一份。
- 啟動時的復原提示中，只有選「捨棄」才會刪除副本，按 Esc 或關閉都會復原；決定之前暫停寫入與清除。文件回到已儲存狀態或正常結束時，也會刪除副本。

**IBM Quantum token**
- 只存在 Windows 認證管理員（`keyring`）。不寫進檔案、設定、環境變數或匯出物，也不傳給工作行程。
- **絕不呼叫 `save_account`**，它會把 token 寫進使用者的家目錄。
- 讀出後先向 `qcs.app.secrets` 登記，日誌與錯誤訊息才會把它換成 `***`。用戶端的例外用 `from None` 切斷。
- 第一次匯入 `qiskit_ibm_runtime` 要走 `import_ibm_runtime()`，避免兩個執行緒同時匯入。
- 送往真機的電路必須先轉譯，最佳化等級記在工作紀錄。`optimization_level=0` 的規則只適用於模擬。

## 12. ⚖ 取捨與決定

| 編號 | 主題 | 決定（2026-11-19 選定） | 理由 |
| --- | --- | --- | --- |
| D1 | 面板停靠系統 | PySide6＋QtAds | Qt 內建的停靠做不到完整的分割與版面切換 |
| D2 | 背景計算與取消 | 小工作用執行緒，大工作用常駐工作行程 | 只有結束行程才能立刻取消；每次開新行程要多等 1～3 秒 |
| D3 | 程式碼雙向同步 | Qiskit 程式碼單向顯示，QASM 雙向 | 反向編輯 Python 得執行任意程式碼 |
| D4 | 即時更新策略 | 精確狀態向量自動更新，取樣與雜訊手動執行 | 改閘就看得到狀態，又不會在拖曳時反覆做重的計算 |
| D5 | 個人化完整版的階段 | 第 3 階段 | 之後的新面板可以直接驗證停靠、主題與命令 |
| D6 | 設定存放位置 | 可攜模式（`data\`） | 整個資料夾複製走就能用 |
| D7 | 外掛安全性 | 新外掛預設停用 | 外掛和主程式有相同權限，不能自動執行來路不明的程式 |

## 13. 已知限制與風險

| 項目 | 說明與對策 |
| --- | --- |
| QSS | 不支援陰影與轉場。層次用明度差，動畫由 `motion.py` 與 `spring.py` 處理 |
| 啟動 | Qiskit 與 Aer 載入慢，先顯示啟動畫面。Qiskit 必須由主執行緒載入，因為原生配置器的初始化執行緒要長期存活 |
| 打包體積 | 解壓後約 360 MB。只裝 `PySide6-Essentials`，並排除用不到的 Qt 模組 |
| QtAds | 版本要和 PySide6 相容，兩者在 `requirements.txt` 鎖定。升級時先跑 GUI 測試 |
| QASM 3 匯入 | 依賴 `qiskit-qasm3-import`，不支援所有語法 |
| 外掛的長時間計算 | 只能在執行緒裡算，介面可能停住 |
