# Qircuit Studio 架構設計

> 狀態：隨程式維護的架構文件。階段 P～7 已完成，現行版本以 `pyproject.toml` 為準。本檔原為 2026-11-19 的規劃稿；第 12 節保留當時的取捨紀錄。
> 標記「⚖」的地方是取捨，D1～D7 已全部決定，結果整理在 [第 12 節](#12--取捨與決定)。
> 開發階段與驗收標準見 [ROADMAP.md](ROADMAP.md)，測試方法見 [測試策略](CONVENTIONS.md#測試策略)。

---

## 0. 一句話說明

這是一套本機桌面的量子電路編輯與模擬程式。**所有量子計算都交給 Qiskit、Qiskit Aer 與 `qiskit.quantum_info`**，本專案只負責「編輯、管理、呈現、匯出」。架構層級從一開始就內建兩套能力：

- **Obsidian 式的工作區與擴充性**：面板、工作區、命令面板、快捷鍵、樣式片段、外掛。
- **One UI 式的視覺與個人化**：卡片、強調色調色盤、字型、圓角、間距密度。

---

## 1. 設計原則

| # | 原則 | 具體做法 |
| --- | --- | --- |
| P1 | **核心與介面完全分離** | `qcs.core` 與 `qcs.app` 不 import 任何 Qt，可以直接在 Jupyter、腳本或測試裡使用。由自動測試強制檢查（見[測試策略](CONVENTIONS.md#測試策略)）。 |
| P2 | **單一真實來源**（single source of truth） | 電路只存在 `CircuitModel` 裡。畫布、Qiskit 程式碼、QASM、模擬結果，全都是它的「視圖」或「衍生物」。 |
| P3 | **一切皆註冊**（registry） | 閘、範本、模擬後端、分析、匯出格式、面板、命令、設定、主題都透過註冊表加入。**內建功能和外掛用的是同一套 API**，外掛能做的事，就等於內建能做的事。 |
| P4 | **一切皆命令**（command） | 每個使用者操作都是一個有 ID 的命令。命令面板（Ctrl+P）、快捷鍵、選單、工具列、外掛共用同一套命令。 |
| P5 | **外觀由設計權杖產生**（design tokens） | 顏色、字級、圓角、間距都是權杖。QSS 樣式表、電路畫布的繪圖、matplotlib 圖表都讀同一組權杖，所以換主題時三者會一起變。 |
| P6 | **介面永遠不卡住** | 計算一律在背景執行。每個結果都帶有模型的版本號（revision），過期的結果直接丟掉。 |
| P7 | **檔案格式有版本號** | 專案檔、設定檔、雜訊設定檔、工作區檔都帶 `format_version`，並附上逐版升級函式（migration）。 |
| P8 | **不自己寫模擬器** | 模擬結果一律來自 Qiskit 或 Aer。本專案只寫轉換與分析的「膠水」。 |

---

## 2. GUI 框架評估

### 2.1 候選比較

| 框架 | 可停靠／分割／浮動面板 | 主題與外觀 | 嵌入 matplotlib | High-DPI | 授權 | 打包成 .exe | 評語 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **PySide6**（Qt 6 官方綁定） | ◎（加 QtAds 可做到 Visual Studio 等級） | ◎ QSS＋自繪 | ◎ 官方 `backend_qtagg` | ◎ | LGPL，可自由使用 | ○ PyInstaller 支援良好 | **推薦** |
| PyQt6 | 同上 | 同上 | ◎ | ◎ | **GPL**，散布時程式也得 GPL，否則要買商業授權 | ○ | 功能和 PySide6 幾乎一樣，授權比較麻煩 |
| Tkinter／CustomTkinter | ✕ 幾乎沒有停靠功能 | △ | ○ | △ 縮放常糊 | 自由 | ◎ | 太陽春，做不出需求的工作區 |
| Dear PyGui | ○ 有 docking | ○ 遊戲工具風格 | ✕ 要自己轉圖片 | ○ | MIT | ○ | 中文字型與 matplotlib 整合差 |
| Flet（Flutter） | △ | ◎ 很漂亮 | ✕ 只能轉成圖片 | ◎ | Apache | △ | 沒有原生停靠，互動圖表困難 |
| Electron／Tauri＋Python 後端 | ◎（用網頁套件） | ◎ | ✕ 要改用網頁圖表 | ◎ | 自由 | △ 要包兩套執行環境 | 本質是網頁，不符合需求 |
| wxPython | ○ AUI | △ 原生外觀，很難客製 | ○ | ○ | 自由 | ○ | 很難做出 One UI 風格 |

### 2.2 推薦：PySide6（Qt Widgets）＋ Qt Advanced Docking System

理由：

1. **工作區需求只有 Qt 做得完整。** [Qt Advanced Docking System](https://github.com/githubuser0xFFFF/Qt-Advanced-Docking-System)（簡稱 QtAds，LGPL，有 PySide6 綁定 `PySide6-QtAds`）支援以下功能：
   - 任意分割、拖曳、分頁、浮動視窗
   - 自動隱藏側邊欄
   - **「透視圖」（perspective）的儲存與切換**

   透視圖可以直接對應到 Obsidian 式的「工作區配置」。
2. **matplotlib 和 Qiskit 視覺化可以原生嵌入。** 對象包括 `qiskit.visualization` 的 Bloch 球、Q-sphere、city plot 等。
3. **QSS 樣式表加上自繪**，足以做出圓角卡片和設計權杖驅動的主題。樣式表也正好提供「使用者 CSS 片段」的機制。
4. LGPL 授權，High-DPI 支援成熟，PyInstaller 有現成的 hook。

**為什麼選 Widgets 而不是 QML（Qt Quick）：** QML 做動畫和模糊效果比較強，但 QtAds 和 matplotlib 嵌入都建立在 Widgets 上。兩者混用會讓架構複雜很多。One UI 的層次感，改用「色階分層＋圓角＋留白」來達成（見第 8 節）。

⚖ **D1**：要不要用 QtAds（見第 12 節）。

---

## 3. 分層與模組

```
┌──────────────────── qcs.gui（PySide6：只負責顯示與操作）────────────────────┐
│ MainWindow · DockHost(QtAds) · 面板（閘清單／電路畫布／直方圖／狀態向量／…）  │
│ CommandPalette · KeymapEditor · SettingsDialog · ThemeEngine(QSS) · JobRunner │
│ Bridge：把 app 層的事件轉成 Qt signal（確保在主執行緒處理）                    │
└─────────────▲───────────────────────────────────────────────▲────────────────┘
              │ 呼叫命令／讀取狀態                               │ 結果（帶 revision）
┌─────────────┴──────────── qcs.app（Qt-free 應用層）─────────────┴────────────────┐
│ Document（模型＋Undo/Redo）· CommandRegistry · SettingsRegistry/Store          │
│ WorkspaceStore · PluginHost · i18n · style（調色盤與權杖的純數學計算）         │
└─────────────▲─────────────────────────────────────────────────────────────────┘
              │
┌─────────────┴──────────── qcs.core（純 Python：量子相關）───────────────────────┐
│ model · gates · expr · convert(↔QuantumCircuit) · sim · analysis · noise · io  │
│ templates · inspector · mitigation · viz · physics · vqe · resources · events  │
└─────────────▲─────────────────────────────────────────────────────────────────┘
              │
      Qiskit · Qiskit Aer · qiskit.quantum_info · qiskit-ibm-runtime（假後端；IBM 外掛連真機也用它）
```

**相依規則**：只能 `gui → app → core → Qiskit`，絕不反向。外掛可以碰這三層，但必須透過 `PluginAPI`。

### 3.1 模組職責

| 模組 | 職責 | 可以 import Qt？ |
| --- | --- | --- |
| `core.model` | 電路資料結構：暫存器、操作、參數、自訂閘定義、實驗設定、專案 | 否 |
| `core.gates` | 閘的註冊表（GateSpec）與標準閘定義 | 否 |
| `core.expr` | 安全的參數算式解析，例如 `pi/4`、`2*theta`。**不使用 `eval`** | 否 |
| `core.convert` | `CircuitModel ⇄ QuantumCircuit`，以及欄位排版（layout） | 否 |
| `core.sim` | 模擬請求與結果的型別、後端協定、內建後端（quantum_info 與 Aer） | 否 |
| `core.analysis` | 期望值、約化密度矩陣、熵、concurrence、negativity、保真度等。全部是 `quantum_info` 的薄包裝 | 否 |
| `core.noise` | 雜訊設定（NoiseProfile）⇄ Aer `NoiseModel`、假後端、讀取錯誤緩解 | 否 |
| `core.io` | 專案檔（含版本升級）、QASM 2/3、Qiskit 程式碼產生器、匯出器註冊表（PNG/SVG/PDF/LaTeX/CSV） | 否 |
| `core.templates` | 範本庫（Bell、GHZ、Grover…），每個範本附原理說明 | 否 |
| `core.inspector` | 逐步檢視的時間軸、指標、分支、糾纏、條件式斷點與最佳化提示 | 否 |
| `core.mitigation` | 讀取錯誤緩解（非負最小平方法） | 否 |
| `core.viz` | 圖表的繪製函式（matplotlib Figure，不依賴 Qt） | 否 |
| `core.physics` | 量子模型：自旋鏈／Pauli 哈密頓量、精確光譜與時間演化（Trotter 電路） | 否 |
| `core.vqe` | 變分電路（ansatz）與 VQE 求解 | 否 |
| `core.resources` | 記憶體需求估算：狀態向量 2ⁿ、密度矩陣 4ⁿ、MPS 看鍵維度上限 | 否 |
| `core.events` | 極簡的事件（Signal）類別，讓 core 和 app 能發通知，又不依賴 Qt | 否 |
| `app.document` | `Document`：持有模型、Undo/Redo 堆疊、存檔狀態、revision | 否 |
| `app.commands` | 命令註冊表（ID、標題、分類、預設快捷鍵、處理函式、啟用條件） | 否 |
| `app.settings` | 設定綱要（schema）註冊表、讀寫、匯入匯出 | 否 |
| `app.workspaces` | 工作區的資料（面板清單、各面板狀態、版面資料） | 否 |
| `app.plugins` | 外掛探索、驗證、啟用與停用、錯誤隔離 | 否 |
| `app.style` | 由強調色產生調色盤、權杖計算、對比度檢查（純數學） | 否 |
| `app.*`（其餘） | `info_report`（量子資訊面板的數字）、`physics_model`、`noise_profiles`、`step_inspector`、`builtin_*`（內建命令與設定）、`search`／`settings_search`、`recent`、`recovery`（當機復原）、`secrets`（祕密值洗除）、`scale`、`qubit_slots` 等 | 否 |
| `app.i18n` | 介面字串（zh_TW、en）的讀取與查詢 | 否 |
| `gui.*` | 所有視窗、面板、繪圖、Qt 的執行緒與行程管理 | **是** |

> 為什麼多一層 `app`：命令、設定、Undo、外掛管理都和量子無關，但也不需要 Qt。放在 Qt-free 的層，就能用一般 pytest 測試，也能在沒有視窗的情況下運作（例如批次腳本）。

---

## 4. 電路資料模型

### 4.1 為什麼不直接用 `QuantumCircuit` 當模型

`QuantumCircuit` 很適合拿來計算，但缺少編輯器需要的資訊：

- 閘放在第幾欄（畫布上的位置）
- 複合閘目前是展開還是收合
- 參數的原始算式（使用者打的 `pi/4`，而不是 0.785398…）
- 具名參數的滑桿範圍
- 每個操作的穩定 ID（Undo/Redo 和選取需要）

所以本專案用自己的 `CircuitModel` 存這些資訊，再透過 `core.convert` 和 `QuantumCircuit` 互相轉換。

### 4.2 資料結構

```python
# 示意，實際程式以 dataclass 實作，全部可以序列化成 JSON
@dataclass
class Register:
    name: str                 # 例如 "q"、"c"、"anc"
    size: int

@dataclass
class ParamDef:               # 具名參數，例如 θ
    name: str                 # "theta"
    value: float              # 目前值（滑桿位置）
    min: float = 0.0
    max: float = 2 * pi
    step: float = pi / 64

@dataclass
class Condition:              # 古典條件控制，轉換成 if_test
    target: str | int         # 古典暫存器名稱，或單一古典位元的索引
    value: int

@dataclass
class Operation:
    id: str                   # 穩定 ID（Undo、選取、外掛參照用）
    gate: str                 # GateSpec 的 key，例如 "h"、"cx"、"rx"，或自訂閘名稱
    qubits: tuple[int, ...]   # 量子位元的全域索引；受控閘依 Qiskit 慣例，控制位元在前、目標在後
    clbits: tuple[int, ...] = ()
    params: tuple[str, ...] = ()        # 參數「算式字串」，例如 "pi/4"、"theta"、"2*theta+0.1"
    column: int = 0                     # 畫布上的欄位（時間步）
    condition: Condition | None = None
    label: str | None = None
    collapsed: bool = True              # 只對複合閘有意義

@dataclass
class CompositeDef:           # 自訂閘方式 1：把一段電路包成閘
    name: str
    num_qubits: int
    body: "CircuitModel"
    params: tuple[str, ...] = ()

@dataclass
class MatrixDef:              # 自訂閘方式 2：直接輸入矩陣
    name: str
    matrix: list[list[complex]] # 存檔時以 [實部, 虛部] 成對儲存
    # 建立時檢查 U†U ≈ I（容許誤差 1e-10）；不是么正就拒絕，並用白話說明

@dataclass
class CircuitModel:
    qregs: list[Register]
    cregs: list[Register]
    ops: list[Operation]
    params: dict[str, ParamDef]
    definitions: dict[str, CompositeDef | MatrixDef]
    metadata: dict            # 名稱、描述、建立時間等

@dataclass
class Experiment:             # 「怎麼跑」與「電路長什麼樣」分開存
    measure_basis: dict[int, Literal["Z", "X", "Y"]] | Literal["Z", "X", "Y"] = "Z"
    auto_measure: bool = True # 電路裡沒有測量時，在最後自動測量全部位元
    shots: int = 4096
    seed: int | None = 42
    method: str = "automatic" # Aer 的模擬方法
    noise_profile: str | None = None   # NoiseProfile 的 ID；None 表示理想
    readout_mitigation: bool = False

@dataclass
class Project:
    format_version: int
    circuits: dict[str, CircuitModel]
    experiments: dict[str, Experiment]
    noise_profiles: dict[str, "NoiseProfile"]
    active_circuit: str
    ui_state: dict            # 選用：上次的工作區名稱、縮放等。不影響計算
```

> **實作現況**：`Operation` 目前是簡化版：`clbits`（只有 measure 用，預設與量子位元同編號）與 `condition: tuple[int, int] | None`（古典位元、值；單一位元、作用在單一閘）。`column` 是「最小欄位」：預設 0＝純靠左排版，只有使用者把閘拖到比自動排出來更靠右的欄（刻意留空欄）時才 >0，存檔寫成 `col`。有可變位元數的元件（隔板、MCX）用 `GateSpec.variable`。專案檔的 `format_version` 目前是 8，各版的差異與升級函式在 `core/io/migrations.py`：2 新增 `clbits`／`if`；3 新增 `col`；4 新增電路的 `definitions`（自訂閘定義，閘代號 `custom:名稱`）；5 新增進階雜訊規則；6 新增逐步檢視的斷點與斷言；7 新增哈密頓量；8 把使用者寫的位元字串與 Pauli 字串改成最左邊是 q0。自訂閘的實作：定義是純資料 dict（`composite`：內部閘列表、位元以 0 起算；`matrix`：[實部, 虛部] 矩陣），放在 `CircuitModel.definitions`；`CircuitModel.spec(gate)` 統一查規格；`core/gates/custom.py` 負責驗證與轉成 Qiskit Gate。和上面「CompositeDef／MatrixDef」的規劃相比：簡化為純資料、不支援參數與巢狀。測量放在「結尾」才不影響純態（`CircuitModel.terminal_measure_ids`）。

### 4.3 欄位（column）規則

- 畫布是「列 = 量子位元，欄 = 時間步」的格線。
- 每個操作佔用一欄，以及從最小到最大量子位元的**整段列**。例如 q0 控制、q2 目標的 CX，也會佔用 q1。
- 同一欄裡，任兩個操作的列範圍不能重疊。放置時若發生衝突，有兩種處理方式，由設定決定：
  - 「插入新欄」（預設）
  - 「找下一個空欄」
- 「對齊」命令會依 ASAP 排程（as soon as possible）把所有操作往左擠。
- 欄位只影響**顯示與順序**。轉成 `QuantumCircuit` 時，依「欄位 → 最上面的列」的順序加入；同一欄內的操作互不重疊，所以先後順序不影響結果。

### 4.4 參數與算式

- 每個參數都存成**字串算式**，由 `core.expr` 用 Python 的 `ast` 解析，只允許白名單內的語法：
  - 數字
  - `pi`、`tau`，也可以寫成 `π`、`τ`。電路裡有參數叫 `τ` 時，`τ` 指那個參數
  - `+ - * / **`、括號、一元負號
  - `sin cos tan sqrt exp log`
  - 已宣告的具名參數

  其他語法一律拒絕。**絕不使用 `eval`。**
- 轉換到 Qiskit 時，具名參數變成 `qiskit.circuit.Parameter`，算式變成 `ParameterExpression`。這樣產生的程式碼和 QASM 都能保留符號。
- 模擬時才用 `assign_parameters` 綁定目前值。參數掃描就是對同一個參數化電路綁定一連串的值。

### 4.5 和 Qiskit 的轉換

**`to_qiskit(model, experiment=None, *, bind=True, measure=True) -> QuantumCircuit`**

1. 依 `qregs`、`cregs` 建立 `QuantumRegister` 和 `ClassicalRegister`。
2. 建立 `Parameter` 物件，再把每個算式轉成 `ParameterExpression`。
3. 自訂閘：
   - `CompositeDef` → 遞迴轉成子電路，再 `.to_gate(label=name)`。
   - `MatrixDef` → `UnitaryGate(matrix, label=name)`。
4. 依（欄位、最上列）的順序，對每個操作呼叫 `GateSpec.build(qc, qubits, params)`。有條件的操作用 `with qc.if_test(...)` 包起來。
5. 如果傳入 `experiment` 而且 `measure=True`：
   - 依基底在測量前加換基底的閘：X 加 `h`；Y 加 `sdg` 再加 `h`。
   - 再測量全部位元。
   - **這些閘是真正的閘，所以會套用雜訊**（符合作業驗收標準）。
6. `bind=True` 時，綁定具名參數的目前值。

**`from_qiskit(qc) -> CircuitModel`**（給 QASM 匯入、程式碼同步使用）

1. 暫存器原樣對應。
2. 依序讀取 `qc.data`：
   - 依 `operation.name` 查 GateSpec。
   - 查不到時：有 `definition` 的變成 `CompositeDef`，否則轉成 `UnitaryGate`，變成 `MatrixDef`。
3. 控制流程：
   - `IfElseOp`（只有 true 分支）→ 每個操作加上 `Condition`。
   - 有 else 分支，或是 `while`、`for`、`switch` → 本階段不支援，匯入時以白話提示「這個電路含有 ○○，目前無法編輯」，並拒絕匯入。
4. 參數算式由 `ParameterExpression` 轉回字串。
5. 欄位用 ASAP 排程重新計算。

**往返保證**（round-trip，會寫成測試）：

- `Operator(to_qiskit(from_qiskit(qc)))` 和 `Operator(qc)` 相等（不含測量時）。
- `from_qiskit(to_qiskit(m))` 的操作序列和 `m` 相同，欄位可能會被重新壓縮。

### 4.6 閘的註冊表

```python
@dataclass(frozen=True)
class GateSpec:
    key: str                  # "cx"
    label: str                # 畫布上顯示的字，例如 "H"、"√X"、"RX"
    category: str             # "pauli" | "clifford" | "phase" | "rotation" | "multi" | "controlled" | "nonunitary" | "custom" | 外掛自訂
    num_qubits: int
    num_controls: int = 0     # 繪圖用：前幾個 qubit 畫成控制點
    params: tuple[ParamSpec, ...] = ()
    draw: str = "box"         # "box" | "control_target" | "swap" | "measure" | "barrier" | 外掛自訂繪製器的 ID
    builder: Callable         # (qc, qubits, params) -> None
    codegen: str              # 產生程式碼的樣板，例如 "qc.cx({q0}, {q1})"
    qasm_name: str | None     # 對應的 QASM 閘名
    doc_key: str              # i18n 說明文字的鍵（滑鼠停留時顯示）
    owner: str = "builtin"    # 註冊來源。外掛停用時，依這個欄位移除
```

閘的矩陣（滑鼠停留時顯示）一律由 `Operator(單閘電路)` 計算，不在程式裡手寫矩陣。

---

## 5. 模擬核心

### 5.1 請求與結果

```python
@dataclass(frozen=True)
class SimRequest:
    circuit: dict             # CircuitModel 的 JSON 快照（不可變、可序列化，才能送到另一個行程）
    experiment: dict
    noise: dict | None        # NoiseProfile 的 JSON 快照
    tasks: tuple[Task, ...]   # 要算什麼
    revision: int             # 發出請求時文件的版本號
    request_id: str

# Task 種類（可以由外掛擴充）
StatevectorTask(include_basis_change=False)     # 測量前、換基底前的狀態
DensityMatrixTask(noisy=True)                   # 給保真度、純度、熵用
CountsTask(variant="ideal"|"noisy", basis="Z"|"X"|"Y"|per-qubit)
UnitaryTask()
ExpectationTask(observable="0.5*XX + YY")       # SparsePauliOp 字串
SweepTask(param="theta", values=[...], inner=Task)
StepTask(upto_column=k)                         # 逐步執行：只跑到第 k 欄

@dataclass
class SimResult:
    request_id: str
    revision: int
    outputs: dict[str, Any]   # 依 Task 的 key 存放：Statevector、counts、DensityMatrix…
    timings: dict[str, float]
    warnings: list[str]
```

### 5.2 後端協定

```python
class SimBackend(Protocol):
    id: str                   # "qi.statevector"、"aer.automatic"、"aer.density_matrix"…
    title: str
    capabilities: set[str]    # {"statevector", "density_matrix", "counts", "noise", "unitary", …}
    def estimate(self, req: SimRequest) -> ResourceEstimate: ...
    def run(self, req: SimRequest, progress: ProgressFn, cancelled: CancelFn) -> SimResult: ...
```

- **內建後端**：
  - `qiskit.quantum_info.Statevector`，精確模擬。
  - `AerSimulator` 的六種方法：automatic、statevector、density_matrix、stabilizer、matrix_product_state、unitary。
- **外掛後端**：例如 IBM Quantum 真機（第 7 階段）。只要實作同一個協定，介面不必修改。
- 轉譯：統一用 `transpile(qc, backend, optimization_level=0)`。不用 Qiskit 預設的最佳化等級 2，因為最佳化會刪掉或合併閘，**讓雜訊套用的位置和使用者畫的不一樣**。轉譯檢視面板另外提供 0 到 3 級的比較。
- 可重現性：同樣的模型、同樣的 seed、同樣的雜訊設定，一定得到同樣的計數。

### 5.3 記憶體估算

`core.resources.estimate_bytes(n, method, bond_dimension=None)` 用每個複數 16 bytes 算出量子態的大小，再乘 2 當作 Aer 計算時的暫存空間：

| 方法 | 估算（bytes） |
| --- | --- |
| 狀態向量 | 2 × 16 × 2ⁿ |
| 密度矩陣、unitary | 2 × 16 × 4ⁿ |
| MPS，鍵維度上限 χ | 2 × 16 × 2χ² × n ×（邏輯處理器數＋1），但不超過狀態向量的估算 |

MPS 每個位元的張量最多 2χ² 個複數。Aer 的每個執行緒各用一份 MPS（含雜訊時各跑一條軌跡，沒有雜訊時各自取樣），同時進行的截斷檢查另外用一份。χ 很大或沒有上限時，最壞情況比狀態向量還大，這時照狀態向量估，才不會比只看 2ⁿ 更嚴格。

`JobRunner.run_experiment` 在執行前挑最耗記憶體的一步來估，由上往下取第一個符合的條件：

| 條件 | 估算方法 | 原因 |
| --- | --- | --- |
| 雜訊開啟，n ≤ 10 | 密度矩陣 | 保真度用密度矩陣計算，和取樣後端無關 |
| n ≤ 22 | 狀態向量 | 精確狀態向量也和取樣後端無關 |
| 取樣後端公布 MPS 方法與鍵維度上限（`SamplingBackend.max_bond_dimension`） | MPS | 只剩取樣。內建 Aer MPS 的上限是 64 |
| 其他：預設 Aer、沒有公布參數或上限的外掛 | 狀態向量 | 沒有更準的依據，保守估算 |

`check_memory` 再和 `psutil.virtual_memory().available` 比較：

| 估算值占可用記憶體 | 處理方式 |
| --- | --- |
| > 40% | 先詢問要不要繼續 |
| > 100% | 擋下來，建議減少位元數 |

**MPS 係數的依據**　30 位元的隨機電路（18 層，鍵維度撐滿 64）加上雜訊，量整個執行的記憶體：主程式、取樣、截斷檢查三個行程的 RSS 峰值，各減去開始前的值再相加。同一個電路把上限改成 2 再量一次，相減就是張量占的部分。每個設定跑 3 次。環境是 Linux、4 核心、16 GB、qiskit-aer 0.18.4，執行緒數用 `OMP_NUM_THREADS` 指定。Windows 還沒有量過。

| 執行緒 | 1 | 2 | 4 | 8 | 16 | 32 |
| --- | --- | --- | --- | --- | --- | --- |
| 實測，整個執行（MB） | 20～22 | 26～27 | 37～38 | 61～62 | 105～108 | 197～199 |
| 實測，其中張量最多（MB） | 10 | 15 | 24 | 42 | 79 | 154 |
| 估算（MB） | 15 | 23 | 38 | 68 | 128 | 248 |

上限 128、4 個執行緒（20 層）實測 104 MB，其中張量 90 MB，估算 150 MB。估算是張量實測值的 1.5～1.7 倍。換成 RXX、CRX（4 個執行緒，18 與 30 層），張量是 22～25 MB，同樣在估算內。電路物件等和鍵維度無關的用量沒有算進去（上表的電路是 12～46 MB，閘越多越大），所以執行緒少或閘很多時，估算會低於整個執行的實測值。另外也沒有算工作行程本身（取樣與檢查各一個，每個約 0.18 GB；預先開好的已經從可用記憶體扣掉）和 shots 很多時的計數（100 萬次約 0.3～0.7 GB），預設 Aer 的估算同樣沒有算這些。

**Aer 自己的記憶體檢查**　Aer 執行時另有一道檢查，而且不看鍵維度上限：RXX、RYY、RZX 與多位元矩陣閘每套用一次，它就假設鍵維度可能加倍。30 個位元最多估到 983,047 MB，實際只要幾十 MB。所以有鍵維度上限時，`mps_options()` 把 `max_memory_mb` 設成 10⁹，讓這道檢查擋不下畫布上的電路，改由上面的估算把關。沒有上限時用量沒有保證，保留 Aer 的檢查。這個值在 Aer 0.18.4 有兩個限制，改動前要先測：

- 不能用官方的關閉方式 `-1`。平行跑雜訊軌跡時，Aer 仍會拿系統記憶體來比，照樣拒絕，或一次都不取樣。
- 不能到 2³²。Aer 把 `max_memory_mb` 除以兩倍的估算值，再存成 32 位元整數。溢位時小電路會出錯，或一次都不取樣。

模型面板最多 256 個位元，Aer 的估算會超過 10⁹ MB。它每次只跑一個 shot，不會平行跑軌跡，所以執行時改用 `-1`。面板沒有執行前的記憶體估算：鍵維度上限調到最大的 1024 時，100 個位元的張量最多約 3.4 GB。計算在自己的行程裡，可以隨時取消。

外掛公布的參數照原樣使用。用 MPS 的外掛可以直接拿 `mps_options()` 產生參數。

### 5.4 雜訊

```python
@dataclass(frozen=True)
class NoiseRule:
    channel: str                      # 通道代號，註冊在 NOISE_CHANNELS（core/noise/channels.py）
    params: tuple[tuple[str, float], ...]   # 排序過的（名稱, 數值），這樣整條規則才能雜湊
    gates: str | tuple[str, ...]      # "all_1q"、"all_2q"，或 Qiskit 指令名稱的清單
    qubits: tuple[int, ...] | None    # None＝全部位元
    enabled: bool = True

@dataclass(frozen=True)
class NoiseProfile:
    enabled: bool = True
    p1: float; p2: float; readout: float   # 快速設定（作業用）：去極化 p1、p2 與對稱的讀取錯誤
    rules: tuple[NoiseRule, ...] = ()      # 進階規則，疊加在快速設定之後
    name: str = ""
    source: str | None = None              # 例如 "fake_backend:FakeManilaV2"
```

- **通道註冊表**（`NOISE_CHANNELS`）：去極化、振幅阻尼、相位阻尼、熱弛豫（T1、T2、閘時間，單位秒，T2 ≤ 2·T1）、位元翻轉、相位翻轉、Pauli（px、py、pz）、讀取錯誤（p01 = P(1|0)、p10 = P(0|1)）。每個通道有參數範圍、檢查、`build`（Aer 的 `QuantumError`）與 `source`（同一個誤差的程式碼文字）；介面依參數表產生欄位，外掛之後也走同一個註冊表（`api.noise_channels`）。
- `core.noise.plan`：把 `NoiseProfile` 排成「要加進 Aer 的誤差清單」。**Aer 的陷阱**：對某些位元單獨指定的誤差會取代同一個閘的「全部位元」誤差。所以自己合併：每個（閘, 位元）依規則順序把所有符合的規則 `compose`；單位元通道用在雙位元閘上，對兩個位元各作用一份（張量積）；相同的誤差合併成一次呼叫。沒有進階規則時，建出來的 NoiseModel 和作業的（直接用 Aer 的去極化）完全相同。
- 讀取錯誤另外處理：沒指定位元的規則取代快速設定的讀取錯誤，指定位元的只改那幾個位元，同一個位元以後面的規則為準。
- `core.noise.build.build_noise_model(profile) -> NoiseModel | None`：只用 Aer 的官方函式（`depolarizing_error`、`thermal_relaxation_error`、`pauli_error`、`ReadoutError`…）。
- **存檔**：專案檔 `experiment.noise` 帶 rules、name、source（專案檔格式第 5 版）；獨立的雜訊設定檔放在 `data\noise_profiles\*.json`，帶 `format_version` 與 `kind`（`core/noise/profile_io.py`、`app/noise_profiles.py`）。設定值：`sim.noise_rules`（規則清單）、`sim.noise_source`；兩者都算進 `config_hash`，改了結果就過期。
- 「Qiskit 程式碼」分頁與匯出的 .py：沒有進階規則時維持 P1、P2、P_RO 三個常數的寫法；有進階規則時，把合併好的每一次 `add_*_quantum_error` 寫出來（測試確認獨立執行的結果和程式內的計數完全相同）。
- **假後端**（`core/noise/fake.py`，5b）：`source = "fake_backend:FakeXxx"` 時，`build_noise_model` 直接回傳官方的 `NoiseModel.from_backend(FakeXxx())`（建一次要 1～4 秒，快取起來）；**快速設定與進階規則這時不套用**（面板鎖住規則表，規則還在，清除來源就回來）。不把後端雜訊轉成規則，是因為真機的雙位元閘在兩個位元上用不同的 T1、T2，一條規則只有一組參數，轉出來會和 `from_backend` 不同。
  - 為什麼不用改模擬服務：服務一向 `transpile(電路, AerSimulator(noise_model=…), optimization_level=0)`，NoiseModel 的基底閘是後端的（cx 或 cz 或 ecr、rz、sx、x），電路就自動拆成它們，和真機一樣；「每個閘雜訊正好套一次」在這裡變成「每個基底閘套一次」。
  - 位元對應：電路的 qi 對應真機的實體位元 i，不做排線（routing）。後端沒有校正資料的地方（超出的位元、沒有連線的位元對）沒有雜訊；`backend_warnings` 把這些白話列在面板上。
  - 驗證：本程式的密度矩陣與計數，和直接用 Aer 官方寫法（自己轉譯成基底閘＋`NoiseModel.from_backend`）逐項比對（FakeManilaV2 的 cx、FakeFez 的 cz），誤差 < 1e-12、計數完全相等；名單上全部 67 個後端都測過能建出 NoiseModel。
  - 名單：`fake_backend_names()` 列舉 `fake_provider` 裡的 `FakeBackendV2` 子類別（排除用分數閘的 `FakeFractionalBackend`）；概況（位元數、基底閘、T1／T2、誤差的中位數）都從後端的 `target` 算，不寫死。
  - 產生的 Qiskit 程式碼：寫 `NoiseModel.from_backend(FakeXxx())`（需要 `pip install qiskit-ibm-runtime`）。
- **讀取錯誤緩解**（`core/mitigation/`，5c）：
  - 校正：跑兩個電路（全部位元 |0…0⟩、全部位元 |1…1⟩），各量測 shots 次，每個位元得到 2×2 矩陣 A_q[量到的][實際]；各位元獨立，整體 A = A_{n−1} ⊗ … ⊗ A_0（小端序，向量索引就是計數字串的二進位數）。
  - 校正電路用「只有讀取錯誤」的雜訊模型：自訂雜訊取快速設定的 e 與讀取錯誤規則，假後端取 `basic_device_readout_errors`（見 `fake_readout_model`）。模擬可以把讀取錯誤和閘的誤差分開，所以校正出來的是純讀取錯誤；真機的校正電路用的 X 閘本身也有誤差，會混進去（階段 7 處理）。
  - 還原：量到的機率 p_meas = A·p_true，用非負最小平方法（`scipy.optimize.nnls`）解 min‖A·x − p_meas‖、x ≥ 0，再除以總和。直接反矩陣在取樣雜訊下可能出現負機率，`quasi_negative` 記下被 NNLS 擋掉的負機率總量。最多 10 個位元（2ⁿ×2ⁿ 矩陣）；電路有測量元件時不做（需要知道哪個位元寫進哪個古典位元）。
  - 不改 `SimResult`：緩解是結果的後處理，由 `gui/jobs/runner.py` 的 `MitigationJob` 在背景算，結果放在 `ResultsStore.mitigation`（帶 `result_stamp`＝對應結果的 `finished_at`，對不上就不顯示）。算得久的改在自己的工作行程算（見 [5.5](#55-背景執行與取消)）。設定 `sim.mitigate_readout` 開關不改變模擬、也不算進 `config_hash`；開了之後直方圖多一組「緩解後」、數值卡片多一行。
- **比較模式**（`core/sim/compare.py`，5c）：同一個電路，在「理想」與最多 3 種雜訊設定（目前設定、雜訊設定檔、假後端）下各跑一次完整的 `run_simulation`（同樣的 shots、seed、基底），所以每一列和「單獨用那個設定執行」的結果完全相同（測試確認）。「比較」面板在背景執行緒算，結果帶 revision；電路改了就丟棄、shots／seed／基底改了就標示過期。最多 3 種是因為圖表的系列色只有 4 種（含理想）。
- **參數掃描**（`core/sim/scan.py`，5d）：掃一個電路參數（角度）或一個雜訊強度（p₁、p₂、讀取錯誤 e、某條規則的某個參數），畫出保真度、機率、Pauli 期望值的曲線。
  - 全部是**精確值**（沒有取樣雜訊）：理想用精確狀態向量，含雜訊用密度矩陣法（和 `run_simulation` 算保真度同一條路，最多 10 個位元）。所以曲線可以和解析式比到 1e-10。
  - 電路參數沿用使用者的 `sweep.states`（每個點重新求值整個電路，非線性算式與其他固定參數都正確）；GPU 與 WSL 的路徑仍在 `sweep.py` 的命令列工具裡，面板用 CPU。雜訊強度的掃描，理想的態只算一次，當成參考線。
  - **讀取錯誤**不改變量子態，所以保真度不含它；機率與 Pauli 期望值含它：機率 = A·p（A 是各位元 2×2 矩陣的張量積），Pauli σ → βσ + αI（β = 1 − p01 − p10、α = p10 − p01；σ 在量測前被轉到 Z 基底，讀取錯誤作用在 Z 上，轉回來形式不變）。這和「數值」面板用計數算的 ⟨ZZ⟩ 是同一個量，只是沒有取樣雜訊（作業雜訊：精確值 0.8394，計數 0.840）。假後端的讀取錯誤取自它的校正資料。
  - 「掃描」面板在工作行程裡算（`run_scan` 也回報進度；取消＝結束行程）；結果帶 revision，電路改了就丟棄。起點、終點可以寫算式（`pi/2`、`2*pi`）。**掃的是變數本身的值，不做單位換算**；單位由電路決定（`variable_unit`）：閘裡寫 `(theta)*pi/180`（在「度」模式下輸入 theta 就會存成這樣）→ 度，直接寫 `theta` → 弧度，兩種都有 → mixed（提醒）。預設範圍、橫軸標籤（`theta (deg)`）、CSV 第一欄的欄名都跟著。CSV 用 utf-8-sig（Excel 直接開得起來）。
- **工作行程與記憶體**（5d 後補）：「比較」「掃描」面板，以及會讓介面停住的執行與讀取錯誤緩解（見 [5.5](#55-背景執行與取消)），都用常駐的 `WorkerProcess`（`spawn`）。行程一開好就先算一次 Bell 態，把 Qiskit 第一次轉譯才載入的一千多個模組載完，使用者的第一次執行就不必等；代價是閒置時就佔約 0.18 GB（Linux 實測；不先載完是 0.10 GB，跑過一次一樣會到 0.18 GB）。注意 Windows 的**提交上限**（實體記憶體＋分頁檔）而不是實體記憶體：OpenBLAS 每個執行緒預訂約 0.17 GB，預設每核心一個，載入 Qiskit 的行程就預訂約 3 GB。所以工作行程的 `OPENBLAS_NUM_THREADS = 1`（緩解讀取錯誤的例外，見下面）、主程式 4（`main.py`）、測試 2；面板被銷毀時要結束自己的行程（`destroyed` 訊號）；測試預設不開行程。新增會開行程的功能時，要在測試裡避免「每個測試開一個、沒人關」。主程式意外結束時怎麼收掉工作行程，也見 5.5。
  - 4 和 2 是程式設的預設值，設定時另外記在環境變數 `QCS_OPENBLAS_DEFAULT`。`WorkerProcess.start()` 靠它分辨：沒設或還是預設值才改成 1，使用者自己設的數字照用（剛好也是 4 時一樣照用）。記號要放在環境變數，因為「重新啟動」開的新行程會繼承舊行程的 4，不能把它當成使用者設的。
  - 子行程繼承啟動當下的環境變數，所以只在 `start()` 期間改，之後還原。環境變數是整個行程共用的，介面執行緒和背景工作可能同時開行程，所以用鎖排隊；不排隊的話，後開的會把暫時的 1 當成原來的值還原。
  - 執行緒數不同時，NumPy 與 SciPy 線性代數（解方程組、求特徵值）的最後一、兩位可能不同。計數、保真度與掃描曲線逐位元比對過，不受影響；量子模型的能量會。
  - **緩解讀取錯誤的行程和主程式用一樣多的執行緒**（`WorkerProcess(keep_blas_threads=True)`）。它有時在執行緒、有時在行程裡算，兩邊的數字要盡量一樣；改成 1 個的話，`quasi_negative`（用 `np.linalg.solve` 算）在 7～10 個位元時有些會差最後一位，其他欄位不變。
  - 執行緒數相同，緩解的結果仍**不保證逐位元相同**：每個行程載入 OpenBLAS 時各自挑選處理器的核心程式，挑得不同時（例如一邊用 AVX2、一邊用 AVX-512）最後幾位會不同。所以要求是：校正矩陣（由計數算出）完全相同，機率、⟨σ⊗…⊗σ⟩、`quasi_negative`、`residual` 最多差 1e-12，計數最多差 1e-12 × shots（`tests/gui/test_mitigation_in_process.py`）。用絕對誤差，因為有些數字接近 0，相對誤差沒有上限。Linux 上比較過 5 種核心、315 組分布，最多差 5e-16。不用 `OPENBLAS_CORETYPE` 指定核心：它同時影響 numpy 和 scipy 各自的 OpenBLAS，而主程式的兩份不一定用同一種。
- **測試用的 Bell 雜訊參考設定**（正式版已移除「作業預設」命令；只在 `tests/preset.py` 與驗收測試使用）：
  - 單位元閘去極化 p₁ = 0.01
  - CNOT 去極化 p₂ = 0.05
  - 讀取錯誤 e = 0.03

### 5.5 背景執行與取消

**載入與回收**　主執行緒先載入 Qiskit 的原生模組，才把工作交給短期執行緒。[取樣與緩解](../qcs/gui/jobs/runner.py)透過 Qt 槽接收完成訊號，核對發送者後才更新目前的工作。比較、掃描及分析面板使用[弱參照](../qcs/gui/jobs/lifetime.py)移除完成的工作。面板即使先關閉，執行中的工作仍由集合持有。[回歸測試](../tests/gui/test_job_lifetime.py)

⚖ **D2**：見第 12 節。

```
GUI 主執行緒 ── JobRunner(QObject) ─┬─ SimJob(QThread) ────────┬── 很快就算完：就在這個執行緒裡算
                                    └─ MitigationJob(QThread) ─┴── 其他：各自交給常駐的工作行程（WorkerProcess）
                                                               ├─ 事先載入 qiskit 與 qiskit_aer
                                                               ├─ 透過 multiprocessing.Queue 收送請求、進度、結果
                                                               └─ 按「取消」→ 直接終止這個行程，再補一個新的常駐行程
```

為什麼要用行程：
- Aer 開始計算後，**同一個行程裡沒有辦法中途停止**。用執行緒只能在「步驟之間」取消；要讓「取消」按鈕真正立刻生效，必須把計算放在另一個行程裡，才能直接終止它。
- Aer 從開始算到結束都**握著 Python 的全域鎖（GIL）**。放在執行緒裡算，介面一樣會停住：12 個位元、90 個閘、開雜訊，4 核心實測停 3.3 秒，改到工作行程後最長 0.02 秒。
- 有些由多組 Bell 態排列成的電路，會讓 Aer 的 MPS 當掉或永遠算不完。在工作行程裡，主程式不受影響。

怎麼分（`core/sim/dispatch.py`，不依賴 Qt）：
- `takes_long`：估計**最久的那一次 Aer 呼叫**要更新幾個振幅，超過約 0.1 秒就送去工作行程。看單次而不是總時間，因為兩次呼叫之間介面與「取消」都有反應。MPS 的時間看糾纏多強、估不準，假後端要用 Python 建 1～4 秒的雜訊模型，這兩種一律送去。
- 位元數達到設定 `sim.process_over_qubits`（預設 18）時，不看估計，一律用工作行程。
- `worker_can_run`：用到外掛的閘或取樣後端時只能留在執行緒（見「行程邊界」）。這種電路算得久時，介面仍然會停住。
- `mitigation_takes_long`：讀取錯誤緩解也看最久的那一次呼叫。兩個校正電路是同一次 Aer 呼叫，時間看取樣次數和位元數。還原分布用 SciPy 的 `nnls`，**它計算時同樣一直握著 GIL**，時間只看位元數：9 個位元最多約 0.07 秒，10 個要 0.15～0.5 秒，所以 10 個位元不管取樣幾次都送去。緩解不執行原本的電路，用到外掛的閘時也能送。上面的 `sim.process_over_qubits` 只管模擬。
- 係數是 4 核心 Linux 的實測值，寧可高估：多送一個小電路，只多花幾十毫秒。改動 `run_simulation` 或 `mitigate_result` 的計算步驟時要一起檢查。

模擬（`worker`）、檢查 MPS 截斷（`checker`）、緩解（`mitigator`）各用一個行程，因為它們可能同時進行：取樣和檢查本來就一起跑，緩解還在算時使用者也可能又按了執行。**一個 `WorkerProcess` 一次只能做一件工作**，`run_blocking` 會丟掉別的工作的訊息，共用的話其中一邊會永遠等不到結果。同一種工作不會同時有兩件：新的結果出來時，上一筆的緩解還沒算完，就等它算完再算新的。

「取消」只管模擬和它的檢查。緩解不擋下一次執行，過期的結果會丟棄，所以沒有取消；關閉視窗時直接結束它的行程，不等它算完。

行程什麼時候開：電路編輯停下來、或 `sim.*` 設定改變後，下一次執行用得到才預先開好；緩解用的還要打開 `sim.mitigate_readout` 才開。作業大小的電路用不到，不會多開行程。開不了行程時退回執行緒：結果一樣，但是介面會停住，取消和關閉視窗要等目前那一次呼叫算完。

錯誤說明：工作行程把原本的例外一起送回來（`WorkerError.original`），`explain()` 依它分類，說明和在主程式裡出錯時一樣。行程自己結束時沒有例外，依結束代碼分辨是當掉還是可能記憶體不足。

**主程式被強制結束或當掉時**（`core/sim/orphan.py`）：正常關閉視窗會呼叫 `WorkerProcess.stop()`，意外結束時來不及。工作行程自己也拿著請求佇列的寫入端，`requests.get()` 等不到結尾，所以要另外得知主程式消失了：

| 工作行程正在做什麼 | 怎麼結束 |
| --- | --- |
| 啟動中、閒置、送出結果 | 一條執行緒等 `multiprocessing.parent_process()` 結束，等到就 `os._exit` |
| 計算中（Linux） | 收到工作時，在 `parent_process().sentinel`（管線的讀取端，寫入端只有主程式拿著）設定 `O_ASYNC` 與 `F_SETSIG = SIGKILL`。主程式一消失，核心就關閉寫入端並送出訊號 |
| 計算中（Windows） | 主程式開好工作行程後，把它放進設了 `KILL_ON_JOB_CLOSE` 的 Job Object（所有工作行程共用一個）。主程式一消失，Windows 就關閉控制代碼並結束裡面的行程 |
| 計算中（上面的機制失效，或其他平台） | 算完目前這件工作，那條執行緒就結束行程 |

計算中要靠作業系統，是因為 Aer 和 `nnls` 一直握著 GIL，工作行程裡的那條執行緒也輪不到執行（實測 22 位元的電路算了 35 秒，它就停了 35 秒）。直接結束不會弄壞資料：工作行程只做計算，不寫使用者的檔案。

評估過、沒有採用的做法：

- **`PR_SET_PDEATHSIG`**：它看的是「開行程的執行緒」，不是主程式。面板在 `QThread` 裡開行程，那條執行緒一結束，還要重複使用的工作行程就會被誤殺。
- **用 `multiprocessing.connection.wait` 同時等請求與主程式，等到就 `return`**：要用到 `Queue` 的私有屬性。而且 Python 正常結束前會等佇列把結果送完，這時已經沒有人收，結果比管線的緩衝區大就永遠卡住。
- **只等目前這件工作算完**：最簡單，但大電路可能要算好幾分鐘，有些 MPS 電路還永遠算不完，這段時間照樣占著 CPU 與記憶體，所以只當成底線。

Linux 上有自動測試，也離屏執行主視窗驗證過，還沒有人工驗收。Windows 的部分在 Linux 的 Wine 相容層上檢查過（Qiskit 換成空殼，沒有真的跑 Aer），CI 也會在 Windows 上跑 `tests/core/test_worker_orphan.py`。2026-12-24 在 GitHub 的 Windows Server 2025 上操作打包版，取樣到一半強制結束主程式，工作行程 0.1 秒內消失。

---

## 6. 資料流與事件流

### 6.1 編輯 → 模型 → 模擬 → 視覺化

```
使用者在畫布上拖放一個 H 閘
  │
  ▼
gui.canvas 把手勢翻譯成「編輯命令」      AddOperation(gate="h", qubits=(0,), column=0)
  │                                        （命令物件在 app 層，不含 Qt）
  ▼
app.Document.execute(cmd)
  ├─ cmd.do(model)                         修改 CircuitModel
  ├─ 推入 Undo 堆疊（連續拖滑桿會合併成一筆）
  ├─ revision += 1、標記未存檔
  └─ 發出 changed(ChangeSet{revision, 受影響的 op id、欄位、是否改變結構})
        │
        ▼ （Bridge 把事件轉成 Qt signal，排進主執行緒）
  ┌─────┼──────────────────────────────┬──────────────────────────────┐
  ▼     ▼                              ▼                              ▼
畫布：只重畫受影響的項目     程式碼面板：防抖 150 ms 後      狀態列：深度、閘數、位元數
                             重新產生 Qiskit 程式碼與 QASM
        │
        ▼
SimulationService.schedule(revision)     （依「即時更新」策略 ⚖ D4）
  ├─ 防抖 250 ms；期間有新的編輯就重新計時
  ├─ 組出 SimRequest（模型快照＋實驗＋雜訊＋各面板需要的 Task）
  ├─ 快取：key = hash(快照 JSON)。命中就直接回傳
  ├─ 記憶體估算 → 必要時警告
  └─ JobRunner.submit(request)  →  進度條／取消按鈕
        │
        ▼
後端執行，回傳 SimResult(revision=r)
  │
  ├─ 如果 r < 目前的 revision → 丟棄（過期）
  └─ ResultStore.update(result) → 發出 results_changed(keys)
        │
        ▼
有訂閱這些 key 的面板（直方圖、狀態向量、Bloch 球…）各自重繪
```

### 6.2 反向流程：QASM 編輯 → 電路

```
程式碼面板的 QASM 編輯器有變動 → 防抖 500 ms（存檔、匯出、執行、關閉視窗時不等）
  → qiskit.qasm2.loads，或 openqasm3.parse ＋ qiskit_qasm3_import.convert
      ├─ 失敗：在對應行號顯示白話錯誤，模型不動
      └─ 成功：from_qiskit → 產生 ReplaceCircuit(new_model) 命令 → Document.execute（可以復原）
```

匯出時改寫過的參數與暫存器名稱（例如 `t` 寫成 `t_0`），照「寫出這份文字的電路」換回來。套用使用者的編輯後文字不會重新產生，所以面板沿用同一份電路，直到文字重新產生為止。

Qiskit Python 程式碼是否也要能反向編輯：⚖ **D3**。

### 6.3 錯誤流程

所有例外都經過 `app.errors.explain(exc) -> FriendlyError(標題, 白話原因, 建議解法, 技術細節)`。介面顯示前三項，「技術細節」預設收起來。常見錯誤會有對照表，例如：

- 缺少 pylatexenc
- 記憶體不足
- 矩陣不是么正
- QASM 語法錯誤
- 參數未綁定

---

## 7. 工作區與擴充性（Obsidian 式）

### 7.1 面板（Panel）

```python
@dataclass
class PanelSpec:
    id: str                   # "results.histogram"
    title_key: str            # i18n 鍵
    icon: str
    factory: Callable[[AppContext], QWidget]
    default_area: Literal["left", "right", "bottom", "center"]
    multi_instance: bool = False   # 例如可以開兩個直方圖，各自綁不同的雜訊設定來比較
    wants: tuple[str, ...] = ()    # 需要哪些模擬 Task（例如 "counts.noisy.Z"），SimulationService 據此決定要算什麼
    owner: str = "builtin"
```

- 每個面板都是一個 QtAds 的 `CDockWidget`。它可以分割、拖曳、停靠到任何邊，也可以浮動成獨立視窗、和其他面板疊成分頁，或自動隱藏到側邊欄。
- 面板可以把自己的狀態存進工作區，例如直方圖目前顯示「計數」還是「機率」。介面是 `save_state() -> dict` 和 `restore_state(dict)`。
- 開窗時先把所有空的停靠元件排進版面，再放內容（`docking/host.py` 的 `_make_dock`、`_fill_dock`）。先放內容的話，每次分割都要替整個面板重新套樣式。
- 圖表畫布（`widgets/mpl_view.py`）的動畫用 `draw_moving()`：第一格完整重畫並留下底圖，之後只畫會動的部分。其他改變照常用 `draw_idle()`，底圖會跟著作廢。
- 面板滑動時（`docking/splitter_glide.py`），分割器帶著 `GLIDING` 標記。圖表整張重畫一次約 50 毫秒，看到標記就先沿用原本的圖，停下來才照最後的大小重畫。
- **空白狀態**：每個面板都要提供 `EmptyState(圖示, 標題, 說明, 動作按鈕)`，例如畫布顯示「拖一個閘到這裡開始」。

### 7.2 工作區配置（Workspace）

- 一個工作區包含：
  - QtAds 的 perspective 版面資料
  - 開了哪些面板（含多開的實例）
  - 每個面板的狀態
  - 選用：主題覆寫，例如「報告截圖模式」固定用淺色主題、加大字級
- 內建六組（`app/workspaces.py` 的 `BUILTINS`，`Ctrl+Alt+1`～`6` 依這個順序）：
  - **編輯模式**：閘清單、閘屬性、畫布、實驗設定、雜訊
  - **分析模式**：畫布、實驗設定、雜訊與各種結果面板，結果區占六成高
  - **報告截圖模式**：只留畫布、直方圖、狀態向量，使用淺色的「紙本」主題
  - **程式碼模式**：畫布與程式碼
  - **全面模式**：全部面板，也是預設版面
  - **入門模式**：閘清單、閘屬性、畫布、直方圖、布洛赫球
- 切換方式：工具列的下拉選單、命令面板「工作區：切換到…」，或快捷鍵 `Ctrl+Alt+1`～`9`。
- 存放位置：`<設定資料夾>/workspaces/<名稱>.json`。關閉程式時，會自動存成「上次的版面」。

### 7.3 命令系統與命令面板

```python
@dataclass
class Command:
    id: str                   # "circuit.add_qubit"、"sim.run"、"view.toggle_theme"
    title_key: str
    category: str             # 「電路」「模擬」「檢視」…（命令面板分組用）
    handler: Callable[[CommandContext], None]
    default_keys: tuple[str, ...] = ()       # 例如 ("Ctrl+Shift+Q",)，支援組合鍵（例如 "Ctrl+K, Ctrl+S"）
    when: Callable[[CommandContext], bool] | None = None   # 啟用條件，例如「有選取閘」
    keywords: tuple[str, ...] = ()           # 額外搜尋詞（中英文同義詞）
    owner: str = "builtin"
```

- 選單、工具列、右鍵選單、命令面板、快捷鍵，全部都從命令 ID 產生。**介面上不允許出現不屬於命令的動作。**
- 命令面板（Ctrl+P）：
  - 模糊搜尋中文標題、英文標題、命令 ID 和 keywords。
  - 最近用過的命令排在前面。
  - 每列右邊顯示目前綁定的快捷鍵。
- 外掛註冊的命令，會自動出現在命令面板和快捷鍵設定裡。

### 7.4 快捷鍵（Keymap）

- 預設值來自各命令的 `default_keys`。使用者的覆寫存在 `keymap.json`，例如 `{"sim.run": ["F5"], "circuit.delete": []}`。
- 快捷鍵設定頁：
  - 可以搜尋，按下按鍵就能錄製。
  - 即時偵測衝突，並列出衝突的命令。
  - 可以一鍵恢復預設。
- 同一組按鍵在不同情境可以綁不同命令，靠 `when` 條件區分，例如焦點在畫布或在程式碼編輯器時。

### 7.5 設定（Settings）

```python
@dataclass
class SettingSpec:
    key: str                  # "sim.default_shots"
    type: type | Literal["color", "font", "path", "enum", "keys"]
    default: Any
    title_key: str
    description_key: str
    section: str              # 「模擬」「外觀」「匯出」…
    tags: tuple[str, ...]     # 搜尋用，例如 ("shots", "取樣", "次數")
    choices: list | None = None
    validator: Callable | None = None
    requires_restart: bool = False
    advanced: bool = False    # 進階選項預設收起來
    owner: str = "builtin"
```

- **設定視窗由 schema 自動產生**，所以每一項設定都能搜尋。搜尋範圍包括標題、說明、tags、key。外掛加的設定也會自動出現。
- 每項設定旁邊都有「恢復預設」。改動即時生效；需要重新啟動的設定，會在旁邊標示。
- **可攜帶的設定檔**（`app/profile.py`）：「匯出設定檔」把設定的值、自訂快捷鍵、使用者工作區、主題、樣式片段、使用者範本打包成一個 `.qcsprofile` 檔（一個 JSON 檔，`format_version`＝1）。**不含**外掛的開關狀態（匯入別人的設定檔不能順手啟用會執行程式的外掛，D7）、最近開啟、上次版面、IBM token。「匯入設定檔」先預覽、可以只匯入其中幾類、先自動備份到 `data\backups\`；設定與快捷鍵取代，其餘加進來；每項先驗證，檔名防路徑穿越。
- 存放位置：可攜模式，放在程式資料夾旁的 `data\`（D6 = B，見第 11 節）。

### 7.6 外掛系統

**外掛的樣子**：

```
plugins/
└─ my_gates/                    # 一個外掛＝一個資料夾（單一 .py 檔也可以）
   ├─ plugin.toml               # 中繼資料
   └─ __init__.py               # 提供 register(api)
```

```toml
# plugin.toml
id = "com.example.my-gates"
name = "我的自訂閘"
version = "1.0.0"
api_version = "1"             # 和主程式的外掛 API 主版本相符才會載入
description = "新增 √SWAP 閘和一個 W 態範本"
gui = false                   # true 表示會用到 Qt（可以註冊面板）
```

```python
def register(api: PluginAPI) -> None:
    api.gates.register(GateSpec(key="sqrt_swap", ...))
    api.templates.register(Template(id="w3", ...))
    api.commands.register(Command(id="my.hello", ...))
    if api.gui:                               # 在沒有介面的環境（腳本或測試）中，這個值是 None
        api.gui.panels.register(PanelSpec(id="my.panel", ...))
        api.gui.styles.add_qss("my_gates.qss")
```

**擴充點**：

| 擴充點 | 註冊的東西 | 所在層 |
| --- | --- | --- |
| `api.gates` | 新的閘（GateSpec），可以附自訂繪製器 | core |
| `api.templates` | 電路範本 | core |
| `api.backends` | 模擬後端（SimBackend），例如真機或其他模擬器 | core |
| `api.analyses` | 分析計算（輸入 Statevector 或 DensityMatrix，輸出數值或表格） | core |
| `api.exporters` | 匯出格式（例如 Quirk JSON、TikZ） | core |
| `api.noise_channels` | 新的雜訊通道 | core |
| `api.commands` | 命令 | app |
| `api.settings` | 設定項目（自動出現在設定頁） | app |
| `api.gui.panels` | 視覺化或分析面板 | gui |
| `api.gui.styles` | QSS 片段、設計權杖覆寫 | gui |
| `api.gui.gate_painters` | 閘在畫布上的自訂畫法 | gui |

**生命週期**：

```
探索（掃描資料夾）→ 讀取 plugin.toml → 檢查 api_version → 依開關狀態決定是否載入
  → 呼叫 register(api)（包在 try/except 裡）
      ├─ 成功：記錄這個外掛註冊了哪些東西（owner = 外掛 id）
      └─ 失敗：標記「載入失敗」，在外掛管理頁顯示白話錯誤；主程式照常啟動
停用 → 依 owner 移除它註冊的閘、命令、面板、設定、樣式 → 即時生效
       （少數情況需要重新啟動，例如已有電路正在使用它的閘，會提示）
```

- **內建功能也是「外掛」**，只是 owner 為 `builtin`，不能停用。這確保外掛 API 一直是完整可用的。
- 範例外掛放在 `plugins/examples/`（階段 6c，全部雙語）：
  - `hello`：命令與設定
  - `gate_and_panel`：DCX 閘與「閘統計」面板
  - `quirk_export`：匯出 Quirk Circuit JSON（`api.exporters`）
  - `basic_sampler`：用 Qiskit 的 BasicSimulator 取樣（`api.backends`）
- 安全性：⚖ **D7**。

**目前實作的範圍（API 版本 1）**：`api.commands`、`api.settings`、`api.gates`（core 層的 `GATES`，外掛註冊的閘和內建的閘用同一套 `GateSpec`）、`api.gui.panels`、`api.add_strings`（可指定語言）、`api.language`、`api.exporters`（階段 6c，見下）、`api.backends`（階段 6c，只換取樣，見下）。其餘擴充點（範本、完整的模擬後端、分析、雜訊通道、樣式、閘的畫法）尚未提供，見《擴充指南》最後一節。

**匯出格式與取樣後端（階段 6c）**：
- 匯出：`core/exporters.py` 的 `EXPORTERS`（`ExportFormat(id, title_key, extension, build)`）。`PluginAPI.exporters` 註冊時順便替它加命令 `export.format.<id>`（owner 也是外掛，停用時一起移除）；命令的處理函式在 app 層、不碰 Qt，透過 gui 層提供的服務 `export_format`（`FileController.export_format`：先呼叫 `build`、轉不了就先說明，再跳存檔視窗、寫 UTF-8、通知）。
- 取樣後端：`core/sim/backends.py` 的 `SAMPLING_BACKENDS`（內建 `aer` 與 `aer_mps`）。合約：收到已加好測量的 Qiskit 電路，回傳原始計數；位元順序、`marginal_counts`、空格由 `service._counts` 統一處理；轉譯用 `optimization_level=0`（鐵則 9）。`Experiment.backend` 帶代號進 `run_simulation`；不存進專案檔（那是這台電腦裝了哪些外掛的事）；`sim.backend` 在 `_SIM_KEYS` 裡，換後端會讓結果過期。
- Aer 走測量取樣時，同一個古典位元寫入幾次就套幾次讀取錯誤。`recount_rewrites` 只在這種情況把較早的寫入移到暫存位元後重新取樣；逐次模擬的結果本來就對，不改寫。「Qiskit 完整腳本」帶同一段程式。
- `SamplingBackend.aer_options` 是這個後端建立 `AerSimulator` 時用的參數，實際取樣、含雜訊時要換成矩陣閘的清單（`aer_method`）、執行前的記憶體估算（`max_bond_dimension`，見 5.3）、「Qiskit 完整腳本」與執行紀錄都讀這一份，不各自維護。`None` 代表不是用 `AerSimulator` 跑的（外掛的預設值），腳本無法重現，改用 Aer 並說明原因。
- MPS 截斷檢查：`SamplingBackend.may_truncate(n)` 比較公布的鍵維度上限和 2^⌊n/2⌋，判斷會不會截斷。會的話，`SimJob` 在工作行程取樣的同時，用另一個工作行程執行 `core/sim/truncation.py` 的 `estimate_mps_fidelity`，兩者都完成才交出結果（`SimResult.mps_fidelity`）。檢查用的電路和取樣用的都來自 `service.sampled_circuit`。截斷量取自 Aer 的 `mps_log_data`：這份記錄整個行程共用而且沒有上鎖，同一行程有別的 MPS 模擬在跑就會當掉，所以檢查和取樣各用一個行程。檢查失敗或取消時計數照樣有效，`mps_fidelity` 是 `None`。
- 執行紀錄：`run_simulation` 把實際用的 `Experiment` 與套件版本（`core/sim/versions.py`）放進 `SimResult.experiment`、`SimResult.versions`。`core/io/run_record.py` 只把它們排成文字；`app/run_record.py` 決定腳本用哪一份設定：結果仍有效就用那次執行的（含隨機抽到的種子），過期或還沒執行才用目前的設定。紀錄不存進專案檔，所以沒有動 `format_version`。
- **行程邊界**：外掛模組用合成名稱載入、在 spawn 出來的工作行程裡不存在，所以：選了外掛後端、或電路用到外掛的閘時，`runner` 一律用執行緒；`run_comparison` 固定把後端換成 `aer`；工作行程裡用到不認得的後端代號會得到白話的 `BackendError`。後端不支援雜訊、位元超過上限，由 `check_supported` 在工作開始前拒絕（不要等到工作裡才爆）。
- `effective_backend_id`：設定存的後端現在不能用（外掛停用）就當作 `aer`，設定的值不動，重新啟用後自動回來。
- 外掛字串雙語：`Catalog.add(strings, language=None)`；指定語言的只在那個語言時使用，優先於沒指定的。

**執行中啟用與停用**：
- `PluginHost.disable()` 依 owner 移除命令、面板、設定、閘。外掛的閘還在電路裡（包括自訂閘的定義）時丟 `PluginInUseError`，什麼都不動；成功停用有閘的外掛時清空復原歷史與剪貼簿裡的那些閘（舊快照裡還有已消失的閘，復原回去會畫不出來）。
- 面板：`DockingHost` 監看 `ctx.panels.changed`，`sync_panels()` 讓停靠區和註冊表一致（`add_panel`／`remove_panel`，每次向 QtAds 要目標區域，不存參照；見「QtAds 失效包裝物件」的防護）。外掛面板自動得到 `view.show_panel.<id>` 命令（owner 是外掛，停用時一起移除）。
- 閘：`GATES.changed` 讓閘清單重建（面板被銷毀時一定要取消連接，因為 `GATES` 是整個程式共用的）。含雜訊模擬時，Aer 沒有內建的 1、2 位元閘（內建的 CH、iSWAP，或外掛的 DCX）由 `aer_unsupported_gates(method)` 動態判斷，換成「帶標籤的矩陣閘」，每個閘只套一次去極化。
- 停用時連子模組一起從 `sys.modules` 移掉，重新啟用就會重新讀檔（開發用的「重新載入」）。
- 外掛停用時，使用者為它設過的設定值保留在 `settings.json`（`Settings` 的 `_values`／`_unknown`），重新啟用或重新啟動後自動回來。
- 安全模式（啟動時按住 Shift）整次不載入外掛，管理頁不能啟用。

---

## 8. 外觀系統（One UI 式）

### 8.1 設計權杖（tokens）

| 類別 | 權杖 | 說明 |
| --- | --- | --- |
| 顏色角色 | `bg`、`surface`、`surface-raised`、`card`、`border`、`text`、`text-muted`、`accent`、`on-accent`、`accent-container`、`success`、`warning`、`error`、`focus-ring` | 全部由「強調色＋明暗模式」計算出來 |
| 閘類別色 | `gate.pauli`、`gate.clifford`、`gate.phase`、`gate.rotation`、`gate.multi`、`gate.measure`、`gate.custom`… | 色相固定，以維持「同類同色」的一致性。明度與彩度跟著主題調和，使用者也可以個別覆寫 |
| 字型 | `font.ui`（預設 Noto Sans TC，備援微軟正黑體；螢幕縮放低於 125% 時相反，因為 Noto 沒有為小字調過筆畫）、`font.mono`（Cascadia Mono，備援 Consolas）、`font.size.base`（預設 14 px） | 字級階梯：xs、sm、base、lg、xl、2xl，以 1.125 倍等比 |
| 圓角 | `radius.sm`、`radius.md`、`radius.lg`、`radius.xl` | 由「圓角大小」滑桿（0～24 px）推算 |
| 間距 | `space.1`～`space.8` | 4 px 格線乘上密度係數：緊湊 0.75、標準 1.0、寬鬆 1.25 |
| 間距的半格 | `space.1.25`、`space.1.5`… `space.4.5` | 4 px 格線之間的值（5、6、7、9、10、11、14、18 px），一樣乘上密度係數 |
| 控制項尺寸 | `control.height.*`、`control.radius.*`、`control.pad-y`、`indicator.*`、`slider.*`、`scrollbar.*` | **不跟密度縮放**（緊湊、寬鬆的按鈕一樣高）；圓角＝高度的一半。Python 版面用 `qcs/gui/metrics.py` 的 `space()`、`control_height()` 讀，內容尺寸（預覽圖、清單寬度）是同一個檔案裡的具名常數；`tests/app/test_no_hardcoded_metrics.py` 擋住新的寫死值（≤ 3 px 的邊線除外） |
| 層次 | `elevation.0`～`elevation.3` | 用「表面色明度差＋細邊框」表現。陰影為選用 |
| 動態 | `motion.fast`、`motion.normal` | 面板切換、卡片展開的動畫時間，可以設為 0（減少動態效果） |

### 8.2 由強調色產生調色盤

純數學計算，放在 `app.style`，可以測試：

1. 使用者選一個強調色（sRGB）→ 轉成 **OKLCH**（感知均勻的色彩空間，同樣的明度在不同色相看起來一樣亮）。
2. 固定色相 h、調整明度 L，產生 13 階的色階（tonal palette，L 從 0.99 到 0.12）。
3. 中性色（背景、表面、文字）用同一個色相、極低彩度（C ≈ 0.01～0.02）產生，讓整體略帶強調色的色調。這是 One UI 的做法。
4. 依明暗模式把色階對應到各個角色。例如淺色模式的 `card` 是中性色 L 0.99，深色模式是 L 0.22。
5. **自動檢查對比度**：文字和背景的 WCAG 對比度要 ≥ 4.5，元件邊界 ≥ 3。不夠時，自動調整明度直到合格。
6. 超出 sRGB 色域的顏色，先降低彩度直到落回色域內。

### 8.3 套用流程（即時生效）

```
tokens = 主題檔（themes/*.json）→ 套上使用者調整（強調色、字型、圓角、密度）→ 套上外掛和使用者的權杖片段（*.tokens.json）
   │
   ├─→ QSS 樣板（gui/theme/base.qss.tpl，實作時改用自己的雙大括號替換，不引入 Jinja2）代入權杖 → 加上外掛 QSS → 加上啟用中的使用者片段（snippets/*.qss）
   │       → QApplication.setStyleSheet(...)
   ├─→ 電路畫布（QGraphicsView 自繪）：讀權杖畫閘、線、格線、選取框
   └─→ matplotlib：由權杖產生 rcParams（背景、文字、格線、類別色），所有圖表套用
```

- **換樣式的順序**（`gui/theme/engine.py`）：設字型、設配色、清空樣式表、把兩種通知送完、套新樣式表。原地替換時，每個元件會隨每一層父元件各重套一次；先清空就固定兩次，停頓減半。通知若在新樣式套上後才送達，Qt 會再重套一輪，並弄丟套樣式前的字型。
- 使用者片段資料夾由 `QFileSystemWatcher` 監看。**存檔後 300 ms 內自動重新套用。**
- 片段可以個別開關，和 Obsidian 的 CSS snippets 一樣。
- 片段有語法錯誤時，Qt 不會報錯，只會讓樣式無效。所以片段管理頁提供「停用全部片段」的安全按鈕，啟動時也可以按住 Shift 進入「安全模式」，不載入片段和外掛。

### 8.3a 樣式片段（3-2b 實作）

- **檔案**：`data\snippets\*.qss`、`*.tokens.json`（`app/style/snippets.py`，純邏輯）。依檔名排序，後面的蓋過前面的。開關存在設定 `style.snippets_enabled`（檔名清單），**新放進資料夾的預設是關的**。
- **套用**（`ThemeEngine.apply()`）：每次先重新掃描資料夾 → 合併啟用中的權杖片段（最優先，蓋過主題檔）→ 產生基底 QSS → 逐一驗證並接上啟用中的 QSS 片段。QSS 片段內可用 `{{權杖}}`（用 `render_qss` 代入，用了不存在的權杖就略過該片段）。
- **為什麼每個片段要單獨驗證**：Qt 遇到壞掉的樣式表只會印警告，並把「壞處之後」的規則全部丟掉；若直接串在一起，一個壞片段會拖累後面所有好片段。`gui/theme/qss_check.py` 在暫時的元件上套用片段、攔下 Qt 的警告（語法錯誤→略過；拼錯的屬性→提醒但仍套用）。暫時元件也會繼承整個應用程式的樣式表，所以先量一次「沒有片段」的基準，用計數相減，否則別的片段拼錯的屬性會被算到每個片段頭上。
- **存檔即時套用**（`gui/theme/snippet_watcher.py`）：`QFileSystemWatcher` 同時監看資料夾與每個片段檔（原地改內容不會觸發資料夾事件）；事件停下來 300 ms 才重新載入（去抖動）；每次重新載入後重新登記路徑（很多編輯器存檔是「寫暫存檔、改名蓋掉」，原檔的監看會消失）。
- **跳過多餘的重新套用**：Qt 即使收到完全相同的樣式表，也會把所有元件重新套用一遍（約 0.4 秒，這也是單次套用的主要成本）。樣式表與權杖都和上一次相同時，只更新片段清單狀態，不重畫介面。
- **安全模式**：啟動時按住 Shift（在建立主題引擎之前判斷）。不載入片段、不監看資料夾，設定本身不被改動；管理頁顯示橫幅與「安全模式，未載入」。
- **提醒方式**：已開啟的片段新出現問題時，用 `snippet_problem` 訊號通知狀態列（不跳對話框，存檔時每次都跳會很煩）；同一個問題不重複提醒，修好再壞才會再提醒。沒開的片段不驗證、不打擾。
- **外掛的 QSS**（`api.gui.styles`）尚未提供，見《擴充指南》最後一節。

### 8.4 樣式選擇器約定（selector contract）

為了讓片段能覆寫任何元件，所有元件都設定穩定的 `objectName` 和動態屬性。這份清單寫在[擴充指南](擴充指南.md#選擇器)，並視為公開 API（改名要寫進 CHANGELOG）。

```css
/* 範例：把所有卡片圓角改大、閘清單背景改色 */
QFrame[qcsRole="card"]            { border-radius: 20px; }
#GatePalette                      { background: #fff8f0; }
QPushButton[qcsVariant="primary"] { font-weight: 600; }
QWidget[qcsDensity="compact"] QLabel { padding: 2px; }
```

電路畫布的外觀（閘的顏色、圓角、字級）不是 QSS 能控制的，所以提供**權杖片段**：

```json
// snippets/my-gates.tokens.json
{ "gate.pauli": "#e05a47", "radius.md": 12 }
```

### 8.5 One UI 視覺語言

- **卡片**：每個面板的內容區塊都是圓角卡片（`radius.lg`），卡片之間留 `space.3`。卡片標題用 `font.size.lg`，搭配次要說明文字（`text-muted`）。
- **層次**：背景 → 表面 → 卡片，明度依序遞增（淺色模式）或遞減（深色模式），以細邊框代替重陰影。
- **閱讀區與操作區分離**：工具列和常用按鈕放在面板下方或上方的固定列，內容區留白。
- **元件組**：`Card`、`SectionHeader`、`SegmentedControl`（例如 Z／X 基底切換）、`Toggle`、`Chip`、`Stepper`、`EmptyState`、`InlineHelp`、`ColorWell`。全部讀權杖，不寫死顏色。
- **進階選項預設收起**：每張卡片可以有「顯示進階」的展開區。

### 8.6 可調整項目

| 項目 | 範圍 | 生效方式 |
| --- | --- | --- |
| 主題 | 五個基本款與二十個風格款；也可以匯入第三方主題 | 即時 |
| 強調色 | 任意顏色（色輪＋十六進位色碼），內建 8 個建議色 | 即時 |
| 字型、字級 | 介面字型、等寬字型、基準字級 11～20 px | 即時 |
| 介面縮放 | 75%～200% | **需要重新啟動**（Qt 的限制，見第 13 節） |
| 圓角大小 | 0～24 px | 即時 |
| 間距密度 | 緊湊、標準、寬鬆 | 即時 |
| 動態效果 | 開、減少、關 | 即時 |
| 閘類別色 | 每一類可以個別指定 | 即時 |

### 8.6a 主題的資料模型（3-2a 實作）

一個主題由三件事決定，不是一整包寫死的顏色：

| 欄位 | 值 | 效果 |
| --- | --- | --- |
| `mode` | `light`／`dark` | 明暗基底 |
| `contrast` | `standard`／`high` | 文字對比 4.5／7，邊界 3／4.5；高對比的裝飾線也拉到邊框等級 |
| `surface` | `glass`／`flat` | 半透明玻璃＋漸層背景，或不透明、無漸層（紙本與高對比） |

基本款共五個：`light`、`dark`、`high-contrast-light`、`high-contrast-dark`、`paper`（見 `app/style/themes.py`）。風格款由 `BRAND_ORDER` 定義順序，`brand_themes/*.json` 儲存權杖覆寫；預設為 `studio-light`。`build_tokens()` 依這三個欄位產生權杖；QSS 樣板只讀權杖，所以新主題不需要改樣板。

- **設定**：`appearance.theme` 是主題 id 字串（不是固定選項，使用者匯入的主題也能選）。找不到主題（例如檔案被刪）退回 `studio-light` 並警告。舊的 `appearance.mode` 載入時由 `Settings.LEGACY_KEYS` 自動搬成 `appearance.theme`。
- **使用者主題**：`themes\*.json`，格式 `{ "format_version": 1, "id": "…", "title": "…", "base": "<基本款主題 id>", "tokens": { … } }`。明暗、對比、質感繼承 `base`；`tokens` 最後才覆蓋（優先於強調色、閘顏色等所有設定）。壞檔略過並警告，不影響其他主題。
- **閘類別色**：`appearance.gate.<類別>`（空字串＝自動）。為了閘上的字清楚，程式會微調明度，所以指定的顏色不一定逐位元相同。
- **介面縮放**：`appearance.scale`（75～200，%）。Qt 只能在建立 `QApplication` 前決定，所以啟動時由 `startup.read_ui_scale()` 直接讀設定檔、設定 `QT_SCALE_FACTOR`，改了要重新啟動。
- **已知陷阱**：換主題時 QtAds 會把自己的預設樣式表裝回 `CDockManager`，蓋過我們的樣式（面板底殘留舊主題的灰）。`DockingHost` 在管理員上裝了事件篩選器，樣式表一變非空就清掉（有回歸測試）。

### 8.7 匯出用的主題和介面主題分開

報告和投影片通常需要白底的圖，但你可能平常用深色介面。所以圖片匯出時有一個獨立的「匯出主題」設定，預設是「紙本」主題。不管介面是深是淺，匯出的圖都適合列印。投影片若要深色圖，可以改成「跟隨介面」或「深色」。

---

## 9. 匯出與報告

| 匯出物 | 格式 | 說明 |
| --- | --- | --- |
| 電路圖 | PNG、SVG、PDF | 兩種畫法：①本程式的畫布樣式；②Qiskit 原生的 `qc.draw("mpl")`（作業要求「Qiskit 生成的電路圖」時用這個） |
| 電路圖原始碼 | LaTeX | `qc.draw("latex_source")` |
| 結果圖 | PNG、SVG、PDF | 直方圖、狀態向量、Bloch 球、Q-sphere、city plot… |
| 數值 | CSV | 計數、機率、期望值、掃描結果 |
| 電路 | OpenQASM 2、3 | `qiskit.qasm2`、`qiskit.qasm3` |
| 程式碼 | `.py` | 可以獨立執行，包含雜訊設定 |
| 專案 | `.qcs`（JSON） | 範本使用 `.qcs.json`。讀取時按 `format_version` [逐版升級](../qcs/core/io/migrations.py)。寫入格式由[專案序列化](../qcs/core/io/project.py)依模型決定，見下方相容性說明。電路、範本及 IBM 紀錄經 `CircuitModel.file_snapshot()` 將 `2pi/3` 存為舊程式可讀的 `2*pi/3` |

**專案檔相容性**

- 沒有模型或模型最多 16 位元時寫第 8 版，與畫布大小、模擬後端無關。保留 `hamiltonian_full` 給 v1.0.3 無法解析的自訂式子。包括展開後超過 2,000 字、LaTeX 轉成 Python 後超過 200 字、舊版無法辨識的省略乘號（如 `3.\pi`）。這類檔案在舊版只能開啟電路，另存可能丟失該模型。
- 17～256 位元的模型寫第 9 版，只寫一份完整的 `hamiltonian`。舊版在讀取模型前就會提示更新。若讀入早期第 8 版的雙欄位檔案，以 `hamiltonian_full` 為準。完整模型損壞時報錯，避免誤用縮成 16 位元的副本。回存縮小後的模型時會重新選擇格式。[相容性測試](../tests/core/test_qasm_and_project.py)

- **匯出預設組（preset）**：
  - 「A4 報告（寬 16 cm、300 DPI）」
  - 「投影片 16:9（寬 25 cm、200 DPI）」
  - 「自訂」

  預設組決定圖的實際尺寸，字級會換算成 pt，所以放進 Word 或 PowerPoint 時不必再縮放，字也不會糊。
- 預設存到**上次匯出的資料夾**（還在的話），否則使用者的**桌面**（找不到桌面才退回 `output/`）；檔名用圖的名稱，同名檔案已經存在就整批加 `-2`、`-3`（一批圖是同一次模擬，用同一個編號，`gui/export.py: unique_batch_paths`）。**檔名樣板（例如 `{circuit}_{figure}_{date}`）還沒有實作**。
- 「一鍵匯出報告素材」：依目前的工作區，把所有開著的圖表用同一個預設組一次匯出。

---

## 9a. 電路檢視器（逐步檢視，階段 5e）

**目的**：選電路上任一步，看執行到那裡的量子態；比較一個操作的作用前後，以及同一步的理想態與雜訊態。

**資料流**：`CircuitModel` 的快照 → `core.inspector.build_timeline`（背景執行緒，`gui/jobs/inspector_job.py`，帶 revision）→ `StepInspector`（app 層，Qt-free：游標、模式、位元、狀態；revision 對不上就丟棄）→ `StepInspectorPanel`（`results.steps`）。切換步驟與播放只是查表，不重新模擬。

**步驟的定義**
- 執行順序＝操作依（畫布欄位, 在 `operations` 裡的順序）排序。`layout.compute_columns` 讓共用任何一條線（量子位元的範圍或古典位元）的兩個操作，後面的一定在比較右邊的欄，所以同一欄的操作互相對易，欄位前綴就是合法的執行前綴。
- 第 0 步＝初始態 |0…0⟩；第 k 步＝執行完第 k 個操作之後（隔板也是一步，但不改變態）。點閘＝那個閘的步驟；點畫布空白處＝執行完那一欄（含）之前的步驟。
- 最後一步的態必須等於 `compute_statevector`（連全域相位；有測試）。

**兩條計算路徑（不自己寫模擬器）**
- 理想：`to_qiskit` 單一操作的電路 → `Statevector.evolve`（測量、重置之後改用 `DensityMatrix.evolve` 與 Kraus 通道）。
- 雜訊：把每個操作 `lower_for_noise` 後串成一個電路，每個操作後 `save_density_matrix(label)`，Aer 密度矩陣法一次執行取得每一步的 ρ；使用和 `run_simulation` 相同的 `build_noise_model`、`optimization_level=0`，所以最後一步的 ρ 與保真度和一般執行完全一樣（有測試）。

**語意**
- 測量＝不記錄結果的 Z 測量（Kraus P₀、P₁）；測量之後顯示「所有結果的平均」（整體態，ensemble），不是某一次測量。重置是 Kraus 通道。測量不套閘的雜訊（讀取錯誤不在態裡）。
- 條件閘（`if_test`）取決於測量結果，所以依古典位元的值**分支**（`core/inspector/branching.py`）：每個分支是（古典位元的值 → 未正規化的 ρ，跡＝機率）；測量把每個分支依結果 0／1 分成兩個並寫入古典位元（值相同的合併）、條件閘只作用在條件成立的分支、其他閘作用在每個分支，每一步顯示所有分支的和。理想用 `DensityMatrix.evolve`；雜訊用 Aer 密度矩陣法**一次一個閘**（`set_density_matrix` → 閘 → `save_density_matrix`，再乘回分支機率），雜訊套法和整條電路的路徑相同。限制：量子位元 ≤ 8、用到的古典位元 ≤ 6，超過就退回「那一步起沒有狀態」。
- 雜訊態的 TVD 是**解析**機率（由 ρ 的對角線）之間的距離，和「比較」面板的取樣 TVD、讀取錯誤無關。

**分析量（`metrics.py`）**
- 單位元布洛赫向量 r = Tr(ρ_q σ) 由約化密度矩陣算，不正規化（純態 |r| = 1，糾纏或雜訊時 < 1）。
- 相對相位：以振幅最大的基底態為參考（並列取索引最小），振幅 < 1e-9 的基底態是 N/A（不是 0）；混合態沒有相位。
- 前後的相位差：以「兩邊都有振幅、min(|b|,|a|) 最大」的共同基底態為參考，全域相位互相抵消；沒有共同基底態（X|0⟩=|1⟩）就是 N/A。折回 (−π, π]。
- 其餘：機率、純度、保真度、跡距離、TVD、方位角差、布洛赫向量位移 |Δr|。

**記憶體與上限**：理想最多 16 個位元（Aer 大電路核心 18 位元起，那時逐步與完整執行不再是同一個計算）。每步 2ⁿ·16 位元組；總量超過 256 MiB 只存檢查點（每 stride 步一個），其餘從最近的檢查點往前重算（另有 8 筆重算快取）。雜訊態需要 4ⁿ 的密度矩陣：最多 8 個位元，且總量 > 512 MiB 就不算。快照（機率、布洛赫、純度、相位）另有 64 筆 LRU，只在顯示那一步時才算。

**其他面板同步**：`StepInspector.override()` 在「使用者動過游標（engaged）、同步開著、時間軸已是目前版本、游標不在最後一步」時回傳游標那一步的理想態（純態一維、測量後二維）與雜訊態；狀態向量、布洛赫球、進階圖表、量子資訊面板改讀 `displayed_ideal(ctx)`／`displayed_noisy(ctx)`（沒有 override 就是原本的 `results.statevector`／執行結果的 ρ），並在上方放 `StepBanner`。override 的內容改變時，StepInspector 發出 `results.statevector_changed`，各面板走原本的重畫路徑。`engaged` 讓檢視器面板被別的分頁蓋住時仍然同步；面板真的被關掉（停靠系統的 `closed`，由 `on_dock_closed` 接）或按「回到最後結果」才放開。

**任意兩步比較（階段 5f）**：第三種模式「固定基準」（`MODE_PINNED`）。`inspect.pin_base` 把目前的游標記成基準 `base_step`，之後左邊永遠是基準、右邊是游標；`Timeline.compare_steps(a, b, kind)` 用和「前／後」同一套 `metrics`（保真度、跡距離、TVD、相位差），結果有自己的快取。`pinned_kind` 選比理想態或雜訊態（兩步的 ρ）；時間軸沒有雜訊態時 `pinned_effective_kind` 退回理想，使用者的選擇保留，雜訊開了就回來。電路變短時基準會夾到最後一步以內。基準存在 `StepInspector`，存檔時用閘的編號（op id）記，開檔後再轉回步驟（見下面「檢查」）。步驟條上用空心圓圈標出基準。

**檢查：條件式斷點與量子態斷言（階段 5f 第 2 批）**：核心 `core/inspector/checks.py`（不依賴 Qt、不用 eval）；狀態在 `StepInspector`（`breakpoints`、`assertions`、`break_hit`），畫面在 `gui/panels/inspector_checks.py`（`ChecksPage`）。
- 條件是一行文字，手寫解析成 `Condition(kind, op, value)`；量一律用 `Timeline.snapshot()` 的解析值（機率、布洛赫向量）或 `measure_state()`（S、E_N），不取樣。斷點**邊緣觸發**：`breakpoint_hits(step)` 只在「step − 1 不成立、step 成立」時回報，`StepInspector.tick()` 播放時前進一步就檢查，有命中就停在那一步（不多走）；手動切步驟不檢查。閘斷點用 op id 當錨（`Timeline.step_of_op`），電路改了仍指到同一個閘。
- 預期的態：把每個 `|…⟩` 代成 1（其他代成 0）用 `core.expr.evaluate_complex` 各算一次，得到各基底態的振幅；再用「全部代成 0＝0」「代成 2＝2 倍」「全部代成 1＝振幅總和」確認算式對 `|…⟩` 是線性的，擋掉 `|0⟩|1⟩`、`1+|0⟩`、`|00⟩*|00⟩`。斷言的保真度用 `qiskit.quantum_info.state_fidelity`，雜訊態用 `DensityMatrix`；斷言結果以（時間軸序號，斷言版本）當快取鍵。
- 存檔：專案檔第 6 版的 `inspector` 欄位（`InspectorData`；`to_dict` 沒內容就不寫，`from_dict` 逐欄驗證型別、列舉、id 唯一、門檻 0～1、數量上限，壞了拋 `ValueError`，`project.from_dict` 轉成 `FormatError`）。斷點、斷言、基準都用 op id 記，不用步驟編號。`StepInspector.export_data()`／`load_data()` 由 `current_project`、`open_project_from`、`new_project`、當機復原 `restore_into` 呼叫（`load_data` 要在電路載入之後，基準才找得到步驟）。
- 「改了斷點但電路沒動」時，`Document.touch_extras()` 會遞增 `extras_revision` 並標成未存變更，保留 `revision` 讓時間軸與模擬結果繼續有效。自動儲存同時比對 `Document.version_key = (revision, extras_revision)` 與實驗設定。

**電路最佳化提示（階段 5f 第 3 批）**：`core/inspector/optimize.py`（不依賴 Qt）。`find_hints(model)` 依 `execution_order` 掃過操作，用「每條線上最後碰到它的操作」判斷緊鄰：一個操作的所有位元，最後碰到它們的必須是同一個操作、而且位元集合一樣，才拿來比對（所以隔板、測量、其他閘都會擋住；帶條件的閘與自訂閘不碰）。比對規則是資料表：`SELF_INVERSE`、`INVERSE_OF`、`MERGEABLE`（角度相加）、`SYMMETRIC`（CZ、SWAP、CP、RXX/RYY/RZZ 位元可對調）。已經配成一組的操作不再配第二次，所以提示互不重疊，而且每一筆各自成立。為什麼不判斷交換：寧可少標、不能錯，保證套用前後 Operator 完全相同（測試用 Qiskit 與 hypothesis 驗證）。套用走 `ApplyOptimization`（`SnapshotEdit`，所以可以 Undo）：`apply_hints` 先對**原本的電路**驗證整組提示、再依序套用，不能每套一筆就重新找（前一筆套用後會出現新的相鄰組合，讓後面的提示被重新分組而失效）。`StepInspector.hints()` 以 revision 快取；`select_hint()` 用一般的 `ctx.selection` 高亮畫布上的兩個閘，沒有新的畫布繪圖程式。

**糾纏曲線（階段 5f）**：`core/inspector/entanglement.py` 是「一串態 → 一條曲線」的通用函式，不綁電路（階段 8 的時間演化可以直接用）。對二分 A｜B 算兩種量，一次都算好，介面切換只重畫：
- 子系統熵 S(ρ_A)（位元）：純態用 Schmidt 係數（SVD），s 是奇異值，S = −Σ s² log₂ s²；混態用部分跡（`einsum`）後的 von Neumann 熵。**混態時 S 也包含古典混合**（測量後的整體態、雜訊態），不是純粹的糾纏，介面上會註明；每一點帶 `pure` 旗標，圖上混態的點是空心的。
- 對數負性 E_N = log₂‖ρ^(T_A)‖₁：純態有閉式 2 log₂(Σ s)（等於 ½ 階 Rényi 熵，一般**不等於** S）；混態用部分轉置後的特徵值。E_N 是糾纏單調量，古典混合不會讓它變大。
- 理想曲線用 `Timeline.iter_states(IDEAL)`：只讀建好後就不再改的檢查點，從檢查點往前推，**不碰**介面執行緒在用的重算快取，所以可以放在背景執行緒（`gui/jobs/inspector_job.py` 的 `CurveJob`）；雜訊曲線直接讀每一步的 ρ。結果帶 `(時間軸序號, 二分)` 的鍵，時間軸換了或二分改了就取消、丟掉舊的。二分預設 A＝編號較小的 ⌊n/2⌋ 個位元，可在面板上改。
- 驗證：每一點和 `info.entanglement_entropy`、`logarithmic_negativity`、`von_neumann_entropy(reduced_state)` 比對；Bell 曲線 [0, 0, 1]、GHZ 任意切法都是 1；純態 S_A = S_B（hypothesis）。

**介面**：雙布洛赫球在同一張 matplotlib 圖裡，所以視角、縮放永遠同步（`set_bloch_view` 對所有 3D 軸生效）；結構不變時用 `update_bloch_figure` 原地更新。縮放：滾輪／右鍵拖曳由 `FigureView` 自己處理，對圖裡所有 3D 軸套同一個倍率（`set_bloch_zoom`），並停用 matplotlib 各軸各做各的縮放與平移；換圖時倍率會帶到新的圖。播放時的重繪有節流（最多約 30 fps，手動單步不節流）。動畫（`appearance.motion` 為 on 才有）只改箭頭（沿球面內插）與相位轉盤指針，數字永遠是快照的值。

## 9b. 轉譯檢視（階段 6a）

純檢視：同一個電路在不同的「基底閘組＋連線」下，用最佳化等級 0～3 轉譯，比較深度與閘數。和模擬隔離（鐵則 9）：模擬永遠是 `optimization_level=0`，這裡的結果不回頭影響任何模擬或存檔。

- **核心**（`core/sim/transpile_view.py`，不需要 Qt）：`TranspileSetup`（基底閘、連線方式、裝置位元數、種子）→ `run_transpile_view(TranspileRequest)` → `TranspileResult`（原電路統計＋每個等級一個 `LevelResult`：深度、閘數、雙位元閘數、各種閘個數、初始與最後的排線、是否等價、轉譯後的電路）。電路是 `CircuitModel.snapshot()`，沿用 `to_qiskit` 轉出來的（含使用者畫的測量）。
- **固定 `seed_transpiler`**（預設 1234）：排線與插 SWAP 的 Sabre 演算法是隨機的，不固定的話深度與閘數每次都不一樣，無法重現也無法測試。測試用同種子和 Qiskit 原生 `transpile` 比，要求深度、閘數、各種閘的個數**完全相等**。
- **連線方式**：直線、環、二維格子、星形（都是雙向的）、全連接（不限制），或從假後端取得真機的基底閘與連線（`setup_from_backend`）。裝置位元數比電路少會直接用白話訊息拒絕（不讓 Qiskit 的例外冒出來）；比電路多時，Qiskit 會補 ancilla，轉譯後的電路寬度＝裝置寬度。
- **等價檢查**：轉譯後的電路拿掉結尾測量（`remove_final_measurements` 會保留排線資訊）後用 `Operator.from_circuit` 還原——它會把初始與最後的排線造成的置換考慮進去——再和「補上閒置位元到同寬度」的原電路（`to_qiskit(for_state=True)`）比 `Operator.equiv`（忽略全域相位，因為轉譯可能改變它）。有中途測量、重置、條件（沒有單一么正矩陣）或轉譯後超過 10 個位元（么正矩陣大小 4ⁿ）就跳過並說明原因（`equivalence_note`）。
- **Clifford＋T**：基底閘組只有 Clifford＋T 時，Qiskit 會用 Solovay–Kitaev 近似任意角度的旋轉，閘數暴增（實測 Rz(0.3) 約 300 個閘）；這是 Qiskit 的行為，面板照實顯示。
- **面板**（`gui/panels/transpile_panel.py`）：選項在左（捲動區，面板矮的時候也放得下）、比較表與電路在右；轉譯在背景執行緒（實測 6 位元、160 個閘、四個等級共約 0.4 秒，介面最長卡頓 < 30 ms，所以不需要工作行程；127 位元的假後端也只要 0.1 秒），改電路或選項後 250 ms 自動重算；結果帶 revision，過期丟棄並重算。文字版電路用 Qiskit 的 `draw("text", fold=-1, idle_wires=False)`（不折行、127 位元的後端只畫用到的線）；圖形版用 `draw("mpl")` 畫成透明背景的圖片（文字顏色取自主題權杖），超過 150 個閘就請使用者看文字。

## 9c. 介面語言（階段 6b）

- **介面語言**（階段 6b）：字串表是 `app/i18n/<語言代碼>.json`（`zh_TW`、`en`），`Catalog.load(language)` 載入；`available_languages()` 列出有檔案的語言，設定 `ui.language` 的選項與它一致。語言在啟動時依設定決定（`load_user_data`），所以改語言要重新啟動（不做即時切換：每個控制項都要支援重新翻譯，風險大，而且會出現一半中文一半英文的畫面）。**新增介面文字時每個語言檔都要加**，`tests/app/test_i18n_complete.py` 檢查鍵一致、`{參數}` 一致、英文檔沒有中文；`tests/gui/test_english_ui.py` 用英文啟動掃過所有面板與對話框。外掛用 `add_strings` 加的字串在換語言時保留。
- **Qt 內建的文字**（是／否、確定／取消、輸入框的右鍵選單、選色視窗）不在字串表裡。`gui/qt_language.py` 在啟動的前半段載入 Qt 附的 `qtbase_<語言>.qm`；沒有載入時不會有錯誤，只是一律顯示英文。新增介面語言時也要有對應的檔案，`tests/gui/test_qt_language.py` 會檢查，打包版由冒煙測試確認。

- **說明文字的多語言**（階段 6b 第 2 批）：程式產生的文字（錯誤訊息、提醒、匯出欄位名稱、圖表標籤、產生的程式碼註解）用 `core/messages`：`lmsg("<模組>.<編號>", 參數=…)`，文字在 `core/messages/<語言>.json`。為什麼不放進介面字串表：core 不能依賴 app，這些文字又常在沒有 `ctx` 的地方產生（核心函式丟的 `ValueError`、背景行程）。語言是整個行程共用的（`set_language`），由 `load_user_data` 設定並寫進環境變數 `QCS_LANGUAGE`（工作行程用 spawn，沒有共用記憶體）。**要在函式裡呼叫、不要在模組載入時呼叫**（那時語言還沒設定）；需要延後翻譯的常數（`Registry` 的種類名稱、樣式片段的範例內容）存成鍵或函式。文字內容要和原本的中文完全相同（現有測試用中文訊息比對），英文檔另外翻。

## 9d. 打包成 .exe（階段 7b）

用 PyInstaller 的 **onedir**（資料夾版）：`tools\build_exe.py` 執行 `tools\qircuit.spec`，輸出 `dist\QircuitStudio\QircuitStudio.exe`，再把 `plugins\`、`docs\` 和一份「建立桌面捷徑」的批次檔複製到 exe 旁邊。`dist\`、`build\` 不進 git；spec 檔進 git（`.gitignore` 的 `!tools/*.spec`）。

- **為什麼不是單一檔案（onefile）**：onefile 每次啟動都要解壓縮到暫存資料夾（Qiskit＋Qt 要好幾秒），而且 `multiprocessing` 的工作行程每個都會再解壓一次。
- **`freeze_support()`**：`main.py` 的第一件事。工作行程（`mp.get_context("spawn")`）在打包版是重新執行同一個 exe，沒有它每個工作行程都會再開一個主視窗。
- **資料檔**：語言檔、訊息檔、品牌主題、樣式範本是用「`Path(__file__)` 旁邊」讀的，spec 用 `collect_data_files("qcs")` 收。工作行程與外掛是用字串匯入，所以 `collect_submodules("qcs")` 收整個套件。Qiskit、Aer、IBM Runtime、qasm3-import、mitigation、QtAds 用 `collect_all`（原生函式庫、資料檔、entry point）；keyring 要後端模組與套件資訊（metadata），不然 Windows 認證管理員後端找不到。
- **matplotlib 的字型快取要持久**（`app/mpl_cache.py`）：PyInstaller 的執行期掛鉤 `pyi_rth_mplconfig` 每次啟動都把 `MPLCONFIGDIR` 指到全新的暫存資料夾、結束時刪掉（為 onefile 模式設計：每次解壓到不同位置，快取會指到已刪除的路徑）。我們是 onedir、路徑固定，結果是**每次啟動都重掃系統所有字型**（exe 日誌每次都有 `generated new fontManager`；暖機時多 1～3 秒，磁碟快取冷的時候可到十幾秒）。`early.begin()` 在匯入 matplotlib 之前呼叫 `prepare_matplotlib_cache()`，把 `MPLCONFIGDIR` 改到 `data\cache\matplotlib`；旁邊的 `location.txt` 記著建在哪個安裝位置，搬家之後（快取裡 matplotlib 自帶字型的絕對路徑失效，會丟 `Could not open facefile`）就整個丟掉重建。資料夾建不起來就退回掛鉤的暫存資料夾（慢但能用）。開發版沿用 `%LOCALAPPDATA%\matplotlib`，不受影響。
- **外掛與文件在 exe 旁邊，不在 `_internal\`**：使用者要看得到、能加外掛；`program_dir()` 在打包版是 exe 所在的資料夾，所以 `plugins\` 與 `data\` 的位置和開發時的規則一樣（見第 11 節）。
- **不碰使用者設定的冒煙測試**。執行 `main.py --smoke [--smoke-out 檔案.json]`（`qcs/smoke.py`）時使用暫存的 `data\` 和離屏 Qt，外掛仍從程式資料夾找。一項失敗會繼續檢查其他項目，並把結果寫成 JSON，結束代碼 0 表示全部通過。
  - 先檢查套件版本，走正式的引擎預載流程，再核對 Bell 計數與解析保真度 `(1-p2)(1-p1/2)+p2/4`。工作行程（spawn）與主行程使用相同種子，計數必須完全相等。
  - 確認語言、主題、樣式檔、假後端與雜訊模擬、轉譯檢視、外掛探索與啟用，以及 keyring 後端（只載入，不讀寫憑證）。
  - 建立主視窗與全部面板，切到入門模式，儲存並重開含中文檔名的 Bell 專案，執行模擬並讀回兩張匯出圖。切回完整模式後電路應保持不變。
- **測試**：`tests/app/test_smoke.py` 從原始碼跑一次；`tests/test_packaged_smoke.py`（標記 `packaged`）在 `dist\` 有打包才跑，用「PATH 只剩 Windows 系統資料夾」的環境執行 exe。這只是近似「沒裝 Python 的電腦」，不能取代真的在另一台電腦上試。
- **啟動耗時記錄**：`EarlyStart.mark()` 在各階段記累計秒數（啟動畫面、匯入套件、設定與主題、外掛、建立主視窗、顯示視窗），`run()` 在視窗顯示後寫一行日誌「啟動耗時（秒）：…」（`timeline_text()` 把累計值換成每段自己的秒數）。使用者回報「有時候啟動很久」時，看日誌就知道慢在哪一段，不用重新量測。
- **圖示**：用向量畫（`tools/make_icon.py` 產生 SVG，用 Qt 的 `QSvgRenderer` 渲染），不是點陣圖修出來的。設計：深紫色圓角方塊（上亮下暗漸層＋一圈淡亮邊，深色桌面上輪廓才不會消失）、紫色漸層的 Q、Q 裡面是作業的 Bell 態電路（q0 做 H，再 CNOT）。**每個尺寸各自渲染**：≥ 64 px 是完整版（Q＋H＋CNOT）；≤ 48 px 只放 Q（電路縮到那個大小會糊成一團，實際放大看過，放電路比只放 Q 更難看）。輸出 `tools/icon.svg`（完整版，用瀏覽器就能看）、`qcs/gui/assets/qircuit.png`（512 px）與多尺寸 `qircuit.ico`（16～256 px 共 9 張，每張各自渲染）。`.ico` 由 spec 的 `icon=` 嵌進 exe（檔案總管、桌面捷徑看到的）；執行中視窗與工作列的圖示由 `qcs/gui/app_icon.py` 設給 `QApplication`。開發模式（pythonw）另外設 AppUserModelID，工作列才不會顯示 Python 的圖示；**打包版不設**（設了，釘到工作列的捷徑和執行中的視窗會分成兩個圖示）。

## 10. 資料夾結構

```
QircuitStudio/
├─ qcs/                          # 主套件（用 qcs 當前綴，避免和其他套件的 core、gui 撞名）
│  ├─ smoke.py                   # 打包版冒煙測試（main.py --smoke）
│  ├─ core/                      # 純 Python、量子相關，禁止 import Qt
│  │  ├─ model/                  #   circuit.py、experiment.py、layout.py、registers.py
│  │  ├─ gates/                  #   registry.py、standard.py、custom.py、matrix.py
│  │  ├─ expr.py                 #   安全算式解析
│  │  ├─ traced_text.py          #   改寫文字，並記得每個字原本的位置（錯誤訊息用）
│  │  ├─ convert/                #   to_qiskit.py、from_qiskit.py
│  │  ├─ sim/                    #   backends.py、service.py、dispatch.py、truncation.py、versions.py、worker.py、orphan.py、device.py、scan.py、sweep.py、compare.py、channel.py、transpile_view.py
│  │  ├─ analysis/               #   basic.py、bloch.py、info.py、pauli_expr.py、reference.py
│  │  ├─ inspector/              #   timeline.py（逐步時間軸）、metrics.py、branching.py、entanglement.py、checks.py、optimize.py
│  │  ├─ physics/                #   hamiltonian.py、exact.py、evolution.py、mps.py（量子模型）
│  │  ├─ vqe/                    #   ansatz.py、energy.py（能量與解析梯度）、solver.py
│  │  ├─ noise/                  #   build.py、channels.py、fake.py、plan.py、profile_io.py
│  │  ├─ mitigation/             #   readout.py、service.py
│  │  ├─ io/                     #   project.py、migrations.py、qasm.py、codegen.py、run_record.py、exports.py、latex.py
│  │  ├─ exporters.py            #   匯出格式註冊
│  │  ├─ templates/              #   bell.py、library.py、registry.py、user.py、variational.py
│  │  ├─ viz/                    #   figures.py、quantum_plots.py、scan_plot.py、entanglement_plot.py
│  │  ├─ messages/               #   zh_TW.json、en.json（程式產生的說明文字）
│  │  ├─ resources.py            #   記憶體估算
│  │  ├─ registry.py
│  │  └─ events.py               #   極簡 Signal
│  ├─ app/                       # Qt-free 應用層
│  │  ├─ document.py、edits.py、commands.py、settings.py、workspaces.py
│  │  ├─ plugins.py、paths.py、errors.py、recovery.py、spring.py（Spring1D 彈簧）
│  │  ├─ style/                  #   oklch.py、palette.py、tokens.py、contrast.py、themes.py、snippets.py、render.py
│  │  │                          #   brand_themes/：內建風格主題，由 tools/make_themes.py 產生，順序見 BRAND_ORDER
│  │  ├─ i18n/                   #   catalog.py、zh_TW.json、en.json
│  │  └─ （其餘：angles、builtin、context、experiment、keymap、profile、project、results、run_record、selection、startup、step_inspector 等）
│  └─ gui/                       # PySide6 + QtAds
│     ├─ app.py、early.py、main_window.py、motion.py、splash.py、title_bar.py
│     ├─ ribbon_layout.py、autosave.py、restart.py、workspaces.py、single_instance.py
│     ├─ app_events.py（全域事件）、garbage.py（循環垃圾回收）、qt_language.py（Qt 內建文字的翻譯）
│     ├─ docking/                #   host.py、splitter_glide.py（QtAds 包裝）
│     ├─ canvas/                 #   scene.py、view.py、animation.py、snap_glide.py
│     ├─ commands/               #   actions.py、palette.py
│     ├─ theme/                  #   engine.py、base.qss.tpl、fonts.py、qss_check.py、snippet_watcher.py
│     ├─ jobs/                   #   runner.py、inspector_job.py
│     ├─ panels/                 #   gate_palette、inspector、results、code_panel、experiment_card、
│     │                          #   advanced_figures、quantum_info、noise_panel、scan_panel、
│     │                          #   compare_panel、step_inspector、transpile_panel、toolbar_panel、vqe、model_panel
│     ├─ dialogs/                #   settings、appearance、keymap、snippets、plugins、profile、export、
│     │                          #   template、matrix_gate、assign_qubits、ribbon_custom
│     ├─ widgets/                #   ribbon、apple_slider、switch、hold_confirm、progress_ring、copy_feedback、
│     │                          #   notch_slider、odometer、hue_orbit、step_track、scroll_fade、
│     │                          #   view_glide、mpl_view、cards、controls、data_table（所有表格）等
│     └─ assets/                 #   qircuit.ico、qircuit.png（應用程式圖示；已進 git）
├─ plugins/                      # examples/（hello、gate_and_panel、quirk_export、basic_sampler）與 ibm_quantum/
├─ tests/                        # core、app、reference（和 Qiskit 原生比對）、acceptance（作業驗收）、gui（pytest-qt，offscreen），以及根目錄的架構／環境／打包測試
├─ docs/                         # 使用說明.md、擴充指南.md、screenshots/、ARCHITECTURE.md、CONVENTIONS.md、ROADMAP.md、THIRD_PARTY_NOTICES.md
├─ tools/                        # build_exe.py、qircuit.spec、changelog.py、make_themes.py、make_icon.py、screenshot.py、screenshot_docs.py、record_bell.py、stress_gui.py、bench_info_report.py、啟動.bat、建立捷徑.bat、建立捷徑_打包版.bat
├─ .github/                      # CI（workflows/：ci.yml 檢查與快速測試、gui.yml 介面測試）、Issue 與 PR 樣板、CONTRIBUTING、SECURITY、CODE_OF_CONDUCT
├─ changelog.d/                  # 還沒發佈的變更，一個 PR 一個檔案；發佈前由 tools/changelog.py 併進 CHANGELOG.md
├─ main.py、pyproject.toml、requirements.txt
└─ LICENSE、CITATION.cff、CHANGELOG.md、README.md
```

另有兩個不進 git 的資料夾：`output/`（匯出的備用位置，預設是桌面）與 `data/`（可攜模式的個人設定，見第 11 節）。

---

## 11. 使用者資料存放位置（可攜模式，D6 = B）

所有個人設定都放在**程式資料夾旁邊的 `data\`**。整個 `QircuitStudio` 資料夾複製到別台電腦，設定也會跟著走。

- 開發時：`<專案資料夾>\data\`
- 打包成 .exe 之後：`<.exe 所在資料夾>\data\`
- 位置由 `app.paths.data_dir()` 統一決定，其他程式一律不寫死路徑。
- **只允許開一個**（`gui/single_instance.py`）：同一個 `data\` 同時只能有一個執行個體，否則設定、版面、最近檔案會互相覆蓋。互斥用 `QLockFile`（`data\qcs.lock`；當掉留下的鎖依行程編號判斷失效）；第二次啟動時透過 `QLocalServer`（名稱由 `data\` 的路徑決定）通知第一個把視窗叫到最前面，然後自己結束。要在讀寫任何設定之前決定。
- **自動儲存與當機復原**（`app/recovery.py`、`gui/autosave.py`）將有未存變更的電路另存到 `data\recovery\autosave.json`。啟動時若有副本，就詢問使用者要不要復原。
  - **絕不改使用者自己的 `.qcs`**：復原檔是另一個檔案；使用者按「儲存」才寫回原檔。
  - 格式：外層 `{format_version, kind: "autosave", saved_at, project_path, project}`，`project` 就是專案檔（`core.io.project.to_dict`），驗證與版本升級重用 `from_dict`。外層版本目前只有 1；改格式時在 `RecoveryStore.read` 加升級函式。寫入用「先寫暫存檔再 `os.replace`」，寫到一半當機不會弄壞上一份。
  - `Document.dirty` 為真時，編輯與 `sim.*` 設定變更會在計時器閒置時啟動單次 `QTimer`。`files.autosave_interval` 預設 30 秒，修改間隔或重新啟用時會重新計時。停用 `files.autosave` 時停止計時，也跳過手動模擬前的寫入。
  - 通過後端與記憶體檢查後，`JobRunner.experiment_starting` 在啟動模擬工作前同步觸發 `flush()`。與定時寫入共用相同邏輯，比對 `(document.version_key, experiment_from_settings(settings))` 去重。寫入失敗會記錄並安排重試，不中斷模擬。文件回到已儲存狀態就刪除副本。
  - `AutosaveController` 建立時若有副本，會暫停寫入與清除。`app.run()` 顯示主視窗後呼叫 `offer_restore()`。只有明確選擇「捨棄」會刪除副本，Esc 或關閉提示視窗會走復原流程。`Document.load` 與 `Document.mark_dirty()` 會將復原內容放回編輯器，原檔仍在時接回 `project_path`。無法讀取時呼叫 `quarantine()` 與 `report_error`。
  - 正常結束：`MainWindow.closeEvent` 在 `confirm_discard()` 通過之後呼叫 `finish()` 刪檔；使用者按「取消」（還在編輯）就保留。
- **寫入權限的保護**：啟動時先測試 `data\` 能不能寫入。如果程式被放在 Program Files 這類受保護的位置而無法寫入，就改用 `%APPDATA%\QCircuitStudio\`，並在狀態列提示一次。
- `data\` 不進 git，你的個人設定不會被 commit。如果想把設定納入版本控制，可以用「匯出設定檔」另存一份。
- 「匯出／匯入設定檔」（`.qcsprofile`）照樣提供，方便只搬部分設定，或分享主題和快捷鍵。

```
QircuitStudio\data\
├─ settings.json                 # 所有設定（依 schema）
├─ keymap.json                   # 快捷鍵覆寫
├─ workspaces\*.json             # 工作區配置
├─ themes\*.json                 # 使用者匯入或自製的主題
├─ snippets\*.qss、*.tokens.json  # 樣式片段
├─ plugins\                      # 使用者外掛（和專案內的 plugins/ 一起掃描）
├─ plugin-state.json             # 外掛開關
├─ noise_profiles\*.json         # 存檔的雜訊設定
├─ templates\*.qcs.json          # 使用者自存的範本
├─ recent_files.json             # 最近開啟的檔案
└─ recent_commands.json          # 命令面板的最近使用（不放進 settings.json，避免觸發設定存檔）
```

IBM Quantum 的 API token **只存在 Windows 認證管理員**（透過 `keyring`），不寫進以上任何檔案，也不會被「匯出設定」帶出去。

**IBM Quantum 外掛與祕密值的處理（階段 7a）**：
- `plugins/ibm_quantum`：`client.py`（`TokenStore`、`RuntimeClient`、`LocalClient`，不碰 Qt）、`store.py`（`data\ibm_jobs.json`）、`compare.py`（和模擬比較）、`panel.py`（Qt 面板）、`texts.py`（不在介面上的雙語文字）。
- token 的路徑：使用者輸入 → `keyring`（Windows 認證管理員）→ 需要時讀出、直接傳給 `QiskitRuntimeService(token=…)`。**絕不呼叫 `save_account`**（它會寫 `~/.qiskit/qiskit-ibm.json`）；不放進設定、環境變數、`ctx.services`、工作行程。
- 洗除：`qcs.app.secrets.register(token)` 之後，日誌的 `ScrubFilter`、`app.errors.explain`、excepthook 都會把它換成 `***`；用戶端丟出的例外先洗過、用 `from None` 切斷原例外。
- 驗收測試掃描程式資料夾、設定資料夾（含日誌）與使用者家目錄，不能有 token（見 `tests/app/test_ibm_plugin.py`）。
- 網路都在背景執行緒（含建立服務，它會驗證 token）；`qiskit_ibm_runtime` 的第一次匯入要走 `import_ibm_runtime()`（鎖），避免兩個執行緒同時匯入。
- 硬體只認 ISA 電路：送出前用 `generate_preset_pass_manager`（固定 `seed_transpiler`）轉譯，最佳化等級記在工作紀錄；這不違反鐵則 9（那是模擬時保護雜訊套用的位置）。
- 示範模式（`LocalClient`）用假後端在本機跑 `SamplerV2`，是不需要帳號就能走完整流程與測試的路徑。

---

## 12. ⚖ 取捨與決定

### 決定結果（2026-11-19，使用者選定）

| 編號 | 主題 | 決定 |
| --- | --- | --- |
| D1 | 面板停靠系統 | **A. PySide6＋QtAds** |
| D2 | 背景計算與取消 | **A. 小工作用執行緒，大工作用常駐工作行程** |
| D3 | 程式碼雙向同步 | **A. Qiskit 程式碼單向顯示＋QASM 雙向** |
| D4 | 即時更新策略 | **A. 精確狀態向量自動更新；取樣與雜訊手動執行** |
| D5 | 個人化完整版的階段 | **A. 第 3 階段** |
| D6 | 設定存放位置 | **B. 可攜模式**（程式資料夾旁的 `data\`；無法寫入時退回 `%APPDATA%`，見第 11 節） |
| D7 | 外掛安全性 | **A. 新外掛預設停用，按「啟用」才載入** |

以下保留當時的選項分析（第一個是當時的推薦），供日後參考。

### D1　面板停靠系統

| 選項 | 優點 | 缺點 |
| --- | --- | --- |
| **A. PySide6＋QtAds（推薦）** | 任意分割、分頁、浮動、自動隱藏；內建 perspective，可以直接做「工作區配置」；最接近 Obsidian 和 VS Code 的體驗 | 多一個第三方套件，版本要和 PySide6 對齊（打包時要一起鎖定版本） |
| B. 只用 Qt 內建的 QDockWidget | 不用額外套件 | 中央區域不能分割；分頁只能用 tabify，拖曳體驗差；做不到完整的 Obsidian 式版面 |
| C. 自己寫分割與分頁系統 | 完全掌控 | 工程量大（估計 2～3 週），容易出 bug |

### D2　背景計算與「取消」

| 選項 | 優點 | 缺點 |
| --- | --- | --- |
| **A. 小工作用執行緒，大工作用常駐工作行程（推薦）** | 「取消」立即生效；計算當機或記憶體爆掉也不會拖垮主程式 | 架構比較複雜；資料要能序列化（本設計已經滿足）；打包時要處理 `freeze_support` |
| B. 全部用 QThread | 簡單 | **Aer 開始算之後就停不下來**，「取消」只能在步驟之間生效 |
| C. 每個工作都開一個新行程 | 取消容易 | 每次要重新 import qiskit，多等 1～3 秒，「即時更新」會很卡 |

### D3　程式碼和電路的雙向同步

| 選項 | 優點 | 缺點 |
| --- | --- | --- |
| **A. Qiskit 程式碼單向顯示＋QASM 雙向（推薦）** | QASM 是正式規格，可以可靠地解析；不需要執行任意程式碼 | 在 Python 程式碼面板裡打字不會改到電路 |
| B. Python 也雙向：在隔離的子行程執行你編輯的程式碼，取出 `qc` 再轉回來 | 可以直接改 Python | 會執行任意程式碼；註解、迴圈、自訂寫法在轉回時都會被「攤平」，下次重新產生時就不見了 |
| C. Python 只接受受限的子集（例如只能寫 `qc.h(0)` 這類單行），用 AST 解析 | 安全，格式可以預期 | 寫迴圈或函式就無法同步，規則需要學習 |

### D4　「編輯完即時更新結果」的策略

| 選項 | 優點 | 缺點 |
| --- | --- | --- |
| **A. 精確狀態向量自動更新；取樣與雜訊模擬手動按「執行」（推薦）** | 教學最需要的「改了閘就看到狀態變化」立刻有；重的計算不會在你拖閘時一直跑 | 直方圖要按 F5 才會更新 |
| B. 全部自動（防抖後執行），超過位元數門檻就自動改成手動 | 最即時 | 雜訊模擬和 4096 shots 在拖曳時頻繁執行，耗電、風扇會轉 |
| C. 全部手動 | 最省資源 | 和需求的「即時更新」不符 |

（不論選哪一個，「自動更新的位元數上限」和「是否自動執行取樣」都會做成設定，之後可以改。）

### D5　個人化與工作區的完整版要排在哪個階段

不論選哪個，架構骨架（命令系統、設定 schema、權杖、QtAds、外掛註冊）都在第 0 階段就做好。這裡決定的是**完整的設定介面**排在哪裡，包括快捷鍵編輯器、片段管理、主題編輯器、外掛管理頁、工作區管理。

| 選項 | 說明 |
| --- | --- |
| **A. 第 3 階段，緊接在編輯器完整化之後（推薦）** | 核心需求提早完成；後面加的每個新面板都能直接驗證「可停靠、可換主題、有命令」 |
| B. 放到最後 | 先把量子功能做齊，介面個人化最後一起處理 |

### D6　設定存放位置

| 選項 | 優點 | 缺點 |
| --- | --- | --- |
| **A. `%APPDATA%\QCircuitStudio`＋「匯出／匯入設定檔」（推薦）** | Windows 標準做法；換版本或重新安裝都不會掉設定 | 要搬到別台電腦時，需要手動匯出再匯入 |
| B. 可攜模式：設定放在程式資料夾旁 | 整個資料夾複製走就能用 | 程式放在受保護的位置（例如 Program Files）時無法寫入 |
| C. Obsidian 式「保存庫」（vault）：每個專案資料夾有自己的 `.qcs/` 設定 | 不同專題可以有不同版面和外掛 | 概念比較複雜；共用設定要另外同步 |

（A 和 C 可以並存：全域設定放 `%APPDATA%`，專案資料夾裡如果有 `.qcs/`，就覆寫部分設定。如果選 A，之後要加 C 也不必改架構。）

### D7　外掛的安全性

外掛就是 Python 程式，載入後擁有和本程式一樣的權限（可以讀寫檔案、連網）。

| 選項 | 說明 |
| --- | --- |
| **A. 新發現的外掛預設停用，在外掛管理頁按「啟用」才載入（推薦）** | 和 Obsidian 的「受限模式」一樣。範例外掛和你自己放進去的外掛，按一次啟用就好 |
| B. 啟動時自動載入 `plugins/` 裡的所有外掛 | 最方便，這是最初的需求寫法；但來路不明的外掛也會自動執行 |
| C. 外掛在隔離的子行程執行 | 最安全，但面板類外掛無法在隔離行程裡畫 Qt 介面，等於只能做計算類外掛 |

---

## 13. 已知限制與風險

| 項目 | 說明 | 對策 |
| --- | --- | --- |
| 介面縮放需重新啟動 | Qt 的整體縮放（`QT_SCALE_FACTOR`）只能在程式啟動前設定 | 字級、圓角、間距都可以即時調整；整體縮放改了之後，提示「重新啟動後生效」 |
| QSS 沒有陰影與轉場 | Qt 樣式表不支援 `box-shadow` 和 `transition` | 層次改用明度差和細邊框；需要陰影的少數元件用 `QGraphicsDropShadowEffect`；介面轉場與互動動畫由 `qcs/gui/motion.py` 與 `qcs/app/spring.py`（`Spring1D` 彈簧）驅動，不靠 QSS；簡單的屬性動畫才用 `QPropertyAnimation` |
| 啟動速度與穩定性 | Qiskit 與 Aer 匯入耗時，原生配置器的初始化執行緒也必須長期存活 | 先顯示啟動畫面，再由主執行緒載入 Qiskit，接著讓 Aer 與介面並行載入。模擬工作仍在背景執行 |
| 打包體積 | PySide6、Qiskit、Aer、SciPy、matplotlib 加起來，.exe 資料夾解壓後約 360 MB（v1.0.1 的 ZIP 約 145 MB） | 用 PyInstaller 的 onedir 模式，排除用不到的 Qt 模組；只裝 `PySide6-Essentials`，不裝 Addons |
| QtAds 版本相依 | QtAds 的 Python 綁定要和 PySide6 版本相容 | `requirements.txt` 鎖定兩者版本；升級時先跑 GUI 測試 |
| QASM 3 匯入 | 需要額外的 `qiskit-qasm3-import` 套件，且不支援所有語法 | 匯入失敗時，白話說明是哪一行、哪種語法不支援 |
| 大量位元 | 密度矩陣在 14 位元時就要 4 GB | 記憶體估算加警告；建議改用 MPS 或 stabilizer |
| 控制流程 | 只支援 `if_test`（沒有 else） | while、for、switch 在匯入時明確拒絕，不會默默出錯 |
