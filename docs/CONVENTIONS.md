# 開發與測試指南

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
- 量子位元順序分兩層（`qcs/core/bitorder.py`）：
  - **內部**（模擬、計數、狀態向量、讀取錯誤修正、IBM 結果、外掛的取樣後端）依照 Qiskit 慣例（little-endian）：計數字串 `"q1q0"` 的最右邊是 q0。
  - **介面**（圖表、表格、ket、Pauli 字串、斷點、斷言、匯出的 CSV）一律是最左邊是 q0（`|q0 q1 …⟩`）。只在顯示與讀取使用者輸入的地方用 `bitorder` 轉換，不要把介面順序存進內部資料。
  - 介面上顯示位元字串的地方，都要標明順序。
- 錯誤訊息透過 `app.errors.explain()` 轉成白話（標題、原因、解法、技術細節收起）。

## 測試

- 詳見 [下方的測試策略](#測試策略)。新功能一律附測試。和計算有關的功能，必須有「本程式 vs Qiskit 原生」的參考比對。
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

---

## 測試策略

> 狀態：規劃稿 v0.1（2026-11-19）。
> 核心原則：**本程式的每一個數字，都要能和「直接用 Qiskit 寫」的結果對上。** 我們不自己寫模擬器，所以測試的重點在檢查「轉換和膠水」沒有出錯。

---

### 1. 測試分層

| 層 | 資料夾 | 測什麼 | 需要 Qt？ | 速度 |
| --- | --- | --- | --- | --- |
| 單元測試 | `tests/core/`、`tests/app/` | 資料模型、算式解析、欄位排版、序列化、設定、命令、調色盤 | 否 | 快（全部 < 10 秒） |
| **參考比對** | `tests/reference/` | 本程式 vs Qiskit 原生：狀態向量、Operator、計數、雜訊 | 否 | 中 |
| **驗收測試** | `tests/acceptance/` | 作業的 Bell 數值標準（ROADMAP 階段 1） | 否 | 中 |
| 性質測試 | `tests/reference/test_roundtrip_*.py` | 用 hypothesis 隨機產生電路，檢查轉換往返 | 否 | 中～慢 |
| 架構測試 | `tests/test_architecture.py` | core 和 app 不 import Qt；註冊表的一致性 | 否 | 快 |
| 介面測試 | `tests/gui/` | pytest-qt，無視窗模式：拖放、命令面板、Undo、主題切換、工作區還原 | 是 | 中 |

#### pytest 標記（marker）

```toml
# pyproject.toml
[tool.pytest.ini_options]
testpaths = ["tests"]
markers = [
  "reference: 和 Qiskit 原生結果比對",
  "acceptance: 作業驗收標準",
  "slow: 執行較久的測試",
  "gui: 需要 Qt 的測試",
]
```

#### 常用指令

請先啟用 Python 3.12 的虛擬環境。

| 用途 | 指令 |
| --- | --- |
| 快速測試（不含 GUI） | `python -m pytest -m "not slow and not gui" -q` |
| 入門模式與升級 | `python -m pytest -q tests/gui/test_ui_mode.py tests/gui/test_first_run.py tests/gui/test_gate_guidance.py tests/gui/test_beginner_results.py` |
| 日常 GUI 測試（需 Qt） | `python -m pytest -m "gui and not slow" -q --durations=15` |
| GUI 測試含記憶體長測 | `python -m pytest -m gui -q` |
| 全部測試 | `python -m pytest` |
| 只跑作業驗收 | `pytest -m acceptance -v` |
| 只跑上次失敗的 | `pytest --lf` |

#### Windows 離屏測試的字型

在 PowerShell 跑介面或整套測試前，先用與 CI 相同的設定。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "C:/Windows/Fonts"
```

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
| 保真度（作業） | `round(F, 4) == 0.9578` | 定值 |

**為什麼計數可以要求完全相等**：只要轉換正確，本程式送進 Aer 的電路就會和「手寫的 Qiskit 電路」一模一樣，加上 seed 也相同，取樣結果就該一字不差。只要有任何一個計數不同，就代表轉換多了、少了或換了某個閘，所以這是最嚴格、也最能抓錯的檢查。

> 注意：參考電路必須用和本程式相同的 `transpile(..., optimization_level=0)`。否則 Qiskit 的最佳化可能改變閘的組成，計數就會不同，但那不是本程式的錯。

---

### 3. 參考比對的寫法（範例）

```python
# tests/reference/test_bell_reference.py（示意）
import numpy as np
import pytest
from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import Statevector
from qiskit_aer import AerSimulator

from qcs.core.templates import bell
from qcs.core.convert import to_qiskit
from qcs.core.sim import run_counts
from qcs.core.noise import homework_profile, build

@pytest.mark.reference
@pytest.mark.parametrize("basis", ["Z", "X"])
@pytest.mark.parametrize("noisy", [False, True])
def test_bell_counts_match_native_qiskit(basis, noisy):
    model, exp = bell.phi_plus(), bell.default_experiment(basis=basis)
    profile = homework_profile() if noisy else None

    # 本程式
    ours = run_counts(model, exp, profile)

    # Qiskit 原生，手寫同一個電路
    ref = QuantumCircuit(2)
    ref.h(0); ref.cx(0, 1)
    if basis == "X":
        ref.h([0, 1])
    ref.measure_all()
    sim = AerSimulator(noise_model=build(profile, model) if noisy else None)
    native = sim.run(transpile(ref, sim, optimization_level=0),
                     shots=4096, seed_simulator=42).result().get_counts()

    assert ours == native               # 完全相同
```

---

### 4. 必測的三組電路

#### 4.1 Bell 態

| 測試 | 內容 | 期望 |
| --- | --- | --- |
| 四種 Bell 態的狀態向量 | |Φ⁺⟩、|Φ⁻⟩、|Ψ⁺⟩、|Ψ⁻⟩ 範本 vs 手寫 Qiskit | 狀態向量相等（1e-10） |
| 理想計數 | Z、X 兩種基底 | 和原生 Qiskit 完全相同；\|Φ⁺⟩ 只出現 00、11 |
| 含雜訊計數 | 作業雜訊，Z、X 兩種基底 | 和原生 Qiskit 完全相同 |
| **作業驗收** | 見下表 | 見下表 |
| 程式碼產生器 | 執行程式碼分頁產生的 Python | 印出的計數和本程式相同 |

**作業驗收**（`tests/acceptance/test_homework_bell.py`，標記 `acceptance`）：

條件：p₁ = 0.01、p₂ = 0.05、e = 0.03、4096 shots、seed = 42。X 基底的 H 也套用雜訊。狀態向量和保真度取測量前、換基底前的狀態。

| 量 | 期望值 | 容許誤差 | 理論依據 |
| --- | --- | --- | --- |
| 狀態向量 | [0.7071, 0, 0, 0.7071] | 1e-10 | H、CNOT |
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

### 5. 性質測試（hypothesis）

```python
@given(random_circuit_models(max_qubits=4, max_ops=20))
def test_model_qiskit_roundtrip(model):
    qc = to_qiskit(model, measure=False)
    back = from_qiskit(qc)
    assert Operator(to_qiskit(back, measure=False)).equiv(Operator(qc))
```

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
- **i18n 完整性**：所有 `title_key` 和 `doc_key` 在 zh_TW 都有字串；第 6 階段加上 en。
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

| 時機 | 跑什麼 |
| --- | --- |
| 開發中，每次改完一小段 | `python -m pytest -m "not slow and not gui" -q` |
| 每次 commit 前 | `python -m pytest`（全部） |
| 每個階段完成時 | `python -m pytest` 全部通過＋手動驗收清單（ROADMAP）＋截圖 |
| 升級 Qiskit、Aer、PySide6、QtAds 之後 | `python -m pytest` 全部，特別看 `reference` 與 `gui` 有沒有失敗 |

**驗收測試從第 1 階段開始，之後每個階段都必須一直維持通過。**

#### 全套測試要跑多久

測試數量隨參數化與外掛變動，可用 `python -m pytest --collect-only -q` 查目前清單。要比較改動前後的耗時，兩次都固定 Python 版本、檔案清單、字型與行程數，記下測試數和 `--durations=40` 的輸出。單檔速度不能直接推算整條 CI。

- **同一台機器上一次只跑一組全套測試。** 同時跑好幾組，每組都會慢好幾倍，還會吃掉 Windows 的「提交記憶體」上限（RAM 加分頁檔；每個 Qiskit＋Qt 的行程都要預訂不少），嚴重時整個工作階段會當掉。
- 平行跑（pytest-xdist）：**CI 有啟用**（`-n auto`，CI 機器是全新的虛擬機，沒有本機的提交記憶體問題），GUI 測試用 `--shard 1/2`、`--shard 2/2` 分給兩台機器同時跑（`tests/conftest.py`，依測試名稱的雜湊分，兩份合起來正好是全部），不含 GUI 的測試只在第 1 台跑。**本機預設不平行**；要用就加 `-n 2` 之類，先看「提交記憶體」還剩多少。平行時每個行程用自己的暫存資料夾（`tests/conftest.py`）。
- 要找出現在最慢的測試：`pytest --durations=40`。

#### 選擇 GUI 測試環境

- 純設定、搜尋和命令邏輯先用 `ctx`。只需要真實字型、樣式、對話框或單一元件時用 `themed`，以 `qtbot.addWidget` 登記自建視窗。避免讓單一元件測試為每個主題重建整個主視窗。
- 跨面板、快捷鍵、儲存版面、切換模式與模擬流程用 `gui`。需要驗證升級時，用相同的暫存資料目錄重開。分別檢查畫面、儲存資料及結果的版本。
- 主題相容性逐個參數化，讓 pytest-xdist 可以分配工作，找出是哪個主題失敗。保留完整的主題集合，字型不支援時只標示受影響的個案。
- 取樣和精確態可依任何順序完成。兩者都需要時，等 `ctx.result_state() == "valid"` 且 `ctx.results.statevector_revision == ctx.document.revision`。只有畫面的第一個欄位正確仍可能漏掉事件處理的例外，測試可用 `caplog` 檢查。

#### 冷啟動與原生模組

正式啟動、離屏工具和打包版自測都用 `qcs.gui.early.prepare_application()`。先顯示啟動畫面，再由主執行緒第一次載入 Qiskit 與 `qiskit._accelerate`，之後才並行載入 Aer 與介面。Qiskit 2.6.2 在 Windows 若由短命的執行緒先載入，該執行緒退出後，後續模擬可能發生 `0xC0000005`。相關背景見 [mimalloc 的上游修正](https://github.com/microsoft/mimalloc/commit/b92c116b67d0)。

修改啟動順序或套件版本後，跑 `python -m pytest tests/gui/test_early_start.py tests/app/test_smoke.py`。其中一項會在全新的行程追蹤原生模組第一次載入的位置，避免已經載入的模組讓錯誤通過。不能只靠固定輪數判斷有沒有重現。

#### 長時間穩定性與操作示範

以下命令從專案根目錄執行。壓力測試預設跑 4 小時，每分鐘開始一輪，使用暫存設定與本機模擬。輸出檔必須尚未存在，可先用 `--minutes 2 --interval 5` 試跑。

```powershell
python -m tools.stress_gui --minutes 240 --interval 60 --output gui-stress.csv
python tools/screenshot_docs.py beginner
python -m tools.record_bell
```

每輪會切換主題與工作區、編輯並復原 Bell 電路、模擬、逐步播放、掃描雙位元雜訊與執行單位元 Z 的 VQE。測試核對復原副本、Bell 振幅與相對相位、取樣總數、掃描保真度與基態能量。發生例外或逾時就停止，保留先前的 CSV。

每輪結束後記錄主程式常駐與私人記憶體、子行程數與常駐記憶體、執行緒、Qt 元件數和誤差。比較暖機後各時段的中位數與趨勢，檢查元件與子行程是否持續增加。這些樣本不含運算中的瞬時峰值。確認結尾有完整時長的完成訊息且程序結束碼為 0，再判定長測完成。

#### 測試要穩定

測試裡等背景計算（精確態、模擬結果、掃描…）一律用 `qtbot.waitUntil(條件)`，不要「結果一出來就立刻讀畫面」：背景工作的完成順序在機器忙的時候會變，沒等的測試就會時過時不過。（`test_quantum_info_panel.py` 就因此不穩定過：精確態比模擬結果晚到，面板還是空的。）
