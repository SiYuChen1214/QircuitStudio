# Qircuit Studio 研究規格與候選功能

[回到目前路線圖](ROADMAP.md) · [模型與變分求解操作](使用說明.md#哈密頓量與變分求解) · [歷史里程碑](ROADMAP-archive.md)

## 研究功能的範圍

以下保留模型、數值門檻、演算法限制與參考文獻。**階段 8、9 與 10 已有實驗性實作**，優先驗證背景計算、效能與穩定性。下方的待辦清單包含原始設計目標，實際進度見[路線圖](ROADMAP.md)與[變更紀錄](../CHANGELOG.md)。

階段編號已於 2026-12-22 依執行順序重排（對照見[路線圖](ROADMAP.md#階段編號對照)）。Delta-VQE、Floquet 與淬火功統計（舊編號 9b、10、11）會依實驗需求評估，尚未排定版本，暫不給階段編號。若要新增 QuTiP 等交叉驗證依賴，先評估安裝成本與維護負擔，再和維護者確認。

> 想法來源：東海大學應用物理系黃靜瑜老師團隊的論文（書目資料 2026-12-09 已逐篇打開 DOI 頁面核對）：
>
> - [A] C.-Y. Huang、M.-F. Yang，〈Detecting quantum phase transitions via shallow variational quantum circuits〉，Phys. Rev. B 114, 254421（2026-11-24）。https://doi.org/10.1103/z8qv-yf7c
> - [B] F.-L. Lin、C.-Y. Huang，〈Subsystem Thermalization and Work Statistical Characterizations of Floquet Dynamics〉，arXiv:2607.00381（v1，尚未同行審查）。https://doi.org/10.48550/arxiv.2607.00381
> - [C] F.-L. Lin、J.-J. Hong、C.-Y. Huang，〈Subsystem thermalization hypothesis in quantum spin chains with conserved charges〉，Phys. Rev. E 112, 034107（2025-09-02）。https://doi.org/10.1103/kvn9-s63j
> - [D] F.-L. Lin、C.-Y. Huang，〈Work statistics for quantum spin chains: Characterizing quantum phase transitions, benchmarking time evolution, and examining passivity of quantum states〉，Phys. Rev. Research 6, 023169（2024-05-14，開放取用）。https://doi.org/10.1103/physrevresearch.6.023169

### 設計原則與評估

- **不新增必要套件**：Qiskit 2.6.2、Aer 0.18.4、scipy 1.18.1 都已鎖定在 `requirements.txt`。VQE 的最佳化用 `scipy.optimize.minimize`、精確對角化與時間演化用 `scipy.sparse.linalg`；**不引進 `qiskit-algorithms`**，自己寫迴圈才接得上現有的工作行程、取消與進度。只有 MPS 的基態求解可能需要新套件（見階段 10）。
- **可重用的現有零件**：Pauli 算式 `qcs/core/analysis/pauli_expr.py`（SparsePauliOp）、約化密度矩陣與熵 `qcs/core/analysis/info.py`（`reduced_state`、`von_neumann_entropy`、`entanglement_entropy`）、參數掃描 `qcs/core/sim/scan.py` 與掃描面板／曲線圖、參數變數 `qcs/core/expr.py`、工作行程與取消 `qcs/core/sim/worker.py`、電路範本 `qcs/core/templates/`、後端註冊表 `qcs/core/sim/backends.py`。
- **共用基礎（階段 8）**：哈密頓量定義、精確對角化、時間演化。階段 9 已沿用哈密頓量與精確基態求解，後續階段也可重用。
- **規模限制要老實寫在介面上**：完整表示量子態與求能譜時，位元數受記憶體限制。目前模型的稠密對角化上限 10 個位元、稀疏求解上限 16 個，理想模擬的狀態向量上限 22 個；論文裡 1024 格點的結果靠 MPS，對應階段 10 的 MPS 後端，並已超過電路畫布的上限。
- **這幾個階段的順序**：照使用者推薦的順序（變分 → Floquet → 淬火功），在最前面加共用基礎。論文 [B] 本身就同時含 Floquet 的子系統分析與功統計，所以淬火功統計會重用 Floquet 的演化；淬火功統計的「突然淬火」部分不需要 Floquet，時間吃緊時可以提前（優先順序見上方：階段 8 與 9 是發佈後優先項目，其餘依之後的實驗室方向再決定）和 Delta-VQE 並行。

### 階段 8：共用基礎——哈密頓量與時間演化（已實作，發佈後優先驗證；大小 M，2026-12-10 加了三項後從 S～M 調成 M）

#### 項目

- [x] `qcs/core/physics/hamiltonian.py`：用 SparsePauliOp 定義一維自旋鏈哈密頓量（開放與週期邊界）：橫場 Ising（−J ΣZZ − h ΣX）、加三自旋團簇交互作用的橫場 Ising（見論文 [A]）、非可積 Ising（加縱場，見論文 [B]）。
- [x] `qcs/core/physics/exact.py`：精確對角化（小系統稠密 `eigh`、較大的用 `eigsh`）、基態與能隙、Gibbs 態、期望值
- [x] `qcs/core/physics/evolution.py`：時間演化，兩種——精確（`expm_multiply`）與 Trotter 電路（`PauliEvolutionGate`＋一階、二階 Trotter）；Trotter 電路可轉成專案的電路模型，畫得出來、逐步檢視得了
- [x] 第 7 版專案檔存哈密頓量與模型參數；`qcs/core/io/migrations.py` 可遷移第 1～6 版舊檔
- [x] 「模型」面板：選模型、輸入位元數與係數、列出 Pauli 項、顯示基態能量與能隙
- [x] 自訂哈密頓量（2026-12-10 加入）：除了內建模型，也能自己輸入 Pauli 的和。接受 LaTeX（例如 `-Z_0 Z_1 - Z_1 Z_2 - 0.5\,X_0`）及純文字的 Pauli 字串（例如 `-1*ZZI - 1*IZZ - 0.5*XII`），輸入時顯示解析後的預覽；重用 `qcs/core/analysis/pauli_expr.py` 與 `qcs/core/expr.py` 的 LaTeX 轉換。目前未支援 `\sum_i` 求和寫法
- [x] 能階圖（2026-12-10 加入）：最低 k 個能階（k 可調）對一個模型參數（例如 h）作圖，看得出能隙在哪裡變小；小系統用稠密 `eigh`、較大的用 `eigsh`；沿用掃描面板的曲線圖，可以匯出 CSV
- [x] 子系統熵隨時間 S_A(t)（2026-12-10 加入）：使用者選一組位元當子系統 A，時間演化每個取樣時間點算 S_A。`qcs/core/physics/evolution.py` 的 `subsystem_entropy_curve` 重用 `qcs/core/analysis/info.py`，之後 Floquet 的逐週期熵也可沿用。純態時才叫「糾纏熵」；混態（含雜訊）的子系統熵含古典混合，不是糾纏量，介面上標成「子系統熵」

#### 驗收標準

以下已有自動測試（`tests/reference/test_physics_phase8.py`、`tests/gui/test_model_phase8_gui.py`），發佈後的實機驗證另列。

- [x] n = 2 橫場 Ising（開放邊界）的基態能量 = −√(J² + 4h²)，誤差 < 1e-10
- [x] 稀疏 `eigsh` 與稠密 `eigh` 在 2 ≤ n ≤ 10 的基態能量差 < 1e-9
- [x] 內建哈密頓量在開放與週期邊界都為 Hermitian（H − H† 的係數全為 0）
- [x] n = 4 的 Trotter 誤差：步數加倍時，一階誤差約減為 1/2、二階約減為 1/4（容許 ±30%）
- [x] 舊版專案檔照樣能開（有遷移測試）
- [x] 自訂哈密頓量：LaTeX 與純文字兩種寫法讀出來的，都和直接用 `SparsePauliOp` 建的相同；寫錯時用白話指出哪裡錯（不露出例外文字）
- [x] 能階圖的前 k 個能階和稠密對角化的結果一致，誤差 < 1e-9
- [x] S_A(t)：每個時間點都和直接對那個時間的態呼叫 `entanglement_entropy` 一致（< 1e-10）；初態是乘積態時 S_A(0) = 0

### 階段 9：變分電路與 VQE，以及未排程的 Delta-VQE（來源 [A]）

> 2026-12-09 拆成兩部分：**通用的變分電路範本與 VQE 最佳化器＝發佈後優先驗證**；**Delta-VQE 相變偵測＝依之後的實驗室方向再決定**（特定研究題目）。2026-12-22 重新編號後，原 9a 稱為階段 9，原 9b 改為未排程的 Delta-VQE，內容沿用下方。

#### 項目：變分電路與 VQE（主要功能已實作，發佈後優先驗證；大小 M）

- [x] 變分電路範本：硬體高效（RY＋CZ，深度可調）、哈密頓量變分（HVA，交替施加 ZZ 項與 X 項，深度 p）；用現有的「參數變數」，畫得出來、匯得出 QASM
- [x] VQE 引擎 `qcs/core/vqe/`：能量 = 電路狀態對 SparsePauliOp 的**精確期望值**（Statevector，不抽樣）；最佳化器用 `scipy.optimize.minimize`（L-BFGS-B、COBYLA 可選）；固定 seed 可重現；在工作行程裡跑，可取消，能量曲線即時更新；多組隨機初值取最好的（避免卡在局部極小）
- [x] 精確解與 VQE 並排（2026-12-10 加入）：能量收斂曲線上畫一條精確基態能量的水平線；數值卡片顯示 E_VQE、E_exact、能量誤差 ΔE = E_VQE − E_exact 與相對誤差。精確解用階段 8 的 `qcs/core/physics/exact.py`；位元數超過精確對角化的上限時只顯示 VQE，並說明為什麼沒有精確值
- [ ] 選用、之後再說：用 Aer 的 Estimator 加入抽樣雜訊與雜訊模型的 VQE

#### 項目：Delta-VQE 相變偵測（未排程，原 9b；大小 M；需要階段 9）

- [ ] Delta-VQE：給兩組參考態（相 A、相 B）與一個掃描參數（例如 h），各自最佳化得到 E_A(h)、E_B(h)，畫出兩條能量與差值 ΔE = E_A − E_B，**ΔE 變號的位置**（線性內插）就是臨界點估計；掃描時用前一點的最佳參數當起點（warm start）；沿用掃描面板與曲線圖，可匯出 CSV
- [ ] 內建示範：橫場 Ising（已知臨界點 h/J = 1），以及加三自旋團簇交互作用的版本——**對偶的 ansatz 只會找到自對偶點，依相量身打造的 ansatz 才找得到真正的臨界點**（論文 [A] 的結論）；選 ansatz 時介面要提醒「兩個 ansatz 必須分別能表示邊界兩側的相，否則找到的不是真臨界點」

#### 變分電路與 VQE 驗收標準

以下已有自動測試（`tests/core/test_vqe.py`、`tests/gui/test_vqe_panel.py`），發佈後的實機驗證另列。

- [x] 變分原理：測試 HEA 與 HVA 的隨機參數，確認 VQE 能量 ≥ 精確基態能量 − 1e-9
- [x] n = 4 橫場 Ising、HVA 深度 3 的測試案例，VQE 能量與精確基態能量的相對誤差 < 1e-3
- [x] 同 seed 兩次結果完全相同；取消後工作行程結束、不留殘留行程
- [x] 核心的 E_exact 與能量誤差和稠密對角化的基準一致（1e-10）；介面測試確認單位元案例的精確能量、誤差（< 1e-8）與收斂圖

#### Delta-VQE 驗收標準

- [ ] 橫場 Ising n = 8 的 Delta-VQE 臨界點，與精確對角化的結果相差 < 0.1 J（有限尺寸效應；容許值開工時實測再定）
- [ ] 團簇模型：對偶 ansatz 的結果落在自對偶點附近，量身打造的 ansatz 的結果離自對偶點明顯更遠、更接近真臨界點（定性＋數值門檻，對照論文 [A]）

#### 風險（主要是 Delta-VQE；VQE 目前上限 18 個位元）

- 結果取決於 ansatz 的選擇（論文自己的結論），介面要講清楚，否則使用者會把錯的點當成臨界點
- Delta-VQE 每個掃描點都要做非凸最佳化，掃描很費時；位元數先規劃限制在 ≤ 12，並顯示預估時間

### Floquet 電路產生器與子系統分析（未排程，原階段 10；大小 M；來源 [B]、[C]）

#### 項目

- [ ] Floquet 電路產生器：一個週期 U_F 由數層閘組成（例如 Trotter 化的 e^(−iH₁T₁)·e^(−iH₂T₂)；模型與參數照論文 [B]，開工前對照原文），重複 K 個週期；畫布只畫一個週期，輸出的電路才展開 K 次，避免畫布被塞滿；週期長度（驅動頻率）可以掃描
- [ ] 量測面板（每個週期結束時）：使用者選一組位元當子系統——約化密度矩陣（重用 `reduced_state`）、von Neumann 熵（重用 `von_neumann_entropy`）、對**參考系綜**的相對熵 S(ρ_A‖σ_A)（新）
- [ ] 參考系綜：無限溫度（I/d）、Gibbs 態（β 由能量匹配解出，`scipy.optimize.brentq`）；之後再加有守恆量的一般化 Gibbs 系綜（論文 [C]）
- [ ] 圖：熵與相對熵對週期數作圖；不同驅動頻率並排（低頻加熱到無限溫度、中頻預熱平台、高頻有限溫度，論文 [B] 的三個區間）

#### 驗收標準

- [ ] 相對熵：S(ρ‖ρ) = 0；對任意兩個態 S ≥ 0（用 hypothesis 做性質測試）；σ = I/d 時 S = log d − S_vN（解析式）
- [ ] 用能精確分解的週期，逐週期的態與直接用 `expm` 演化的差 < 1e-10；Trotter 化的週期誤差隨步長縮小
- [ ] 純態的全體熵為 0；子系統熵與 `entanglement_entropy` 一致
- [ ] n = 8～10 的非可積 Ising 低頻極限，長時間的子系統相對熵（對無限溫度）趨近 0（趨勢測試，門檻開工時實測再定）

#### 風險

- 逐週期的子系統熵先規劃走理想狀態向量路徑，位元數受理想模擬上限限制；介面要標明
- K 個週期展開成電路可能很長，逐步檢視與畫布要有上限與提示

### 淬火功統計（未排程，原階段 11；大小 M；來源 [D]、[B]）

#### 項目

- [ ] 雙點能量測量（TPM）：初始態（本徵態或 Gibbs 態）、最終哈密頓量 H_f、演化 U（精確、Trotter，或 Floquet 的 K 個週期）→ 功分布 P(W)，以及平均、變異數、三階與四階累積量；選用：不做第一次測量版本的特徵函數（論文 [B]）
- [ ] 突然淬火（U = 1，H_i → H_f）：對參數 h 掃描功的累積量（論文 [D] 觀察到累積量在有局域序參量的相變附近有特徵；本項只做展示，不保證每個模型都看得出相變）
- [ ] Jarzynski 等式檢查：⟨e^(−βW)⟩ 與 Z_f/Z_i 的相對誤差，當作「時間演化準確度」的指標，可用來比較 Trotter 步長或 Floquet 演化
- [ ] 面板與圖，可匯出 CSV；介面標明「這是對精確態的**分析**，不是電路能直接量到的東西（雙點測量在真機上需要相位估計）」

#### 驗收標準

- [ ] 一階累積量 = ⟨H_f⟩ − ⟨H_i⟩（對初始態取期望值），誤差 < 1e-10
- [ ] n = 2 橫場 Ising 突然淬火的功分布對手算的解析解；機率總和 = 1，誤差 < 1e-10
- [ ] 精確演化下的 Jarzynski 誤差 < 1e-9（n ≤ 10）；Trotter 演化的誤差隨步長縮小而單調遞減
- [ ] H_f = H_i 且 U 與 H 對易時，功分布只在 W = 0

#### 風險

- 需要完整的能譜（目前模型的稠密對角化上限為 10 個位元）；更大的系統可評估階段 10 的 MPS 後端（目前只支援時間演化與局域觀測量，沒有能譜）

### 階段 10：MPS 模擬後端（已實作，原階段 12；大小 L；來源 [D]）

2026-12-21 合併（PR #15）。用 Aer 內建的 `method="matrix_product_state"`，不新增套件。

#### 項目

- [x] 可行性與後端：`qcs/core/sim/backends.py` 的取樣註冊表加入 `aer_mps`，維持 `optimization_level=0` 與 Qiskit 原始計數；`qcs/core/physics/mps.py` 以 `save_expectation_value` 計算局域磁化、平均磁化、總能量與能量密度，不展開完整狀態向量。模型面板可調最大鍵維度 χ 與截斷門檻，取樣後端固定用預設值（64、1e-12）。現有的精確分析（狀態向量、密度矩陣、檢視器、子系統熵）仍需要完整的態
- [ ] 論文 [D] 的 1024 格點基態是用 MPS 方法（DMRG 類）求出來的，Aer 沒有基態求解；目前模型面板的初態是 0／1 組成的基底態。要不要引進 MPS 套件（例如 quimb、TeNPy，**新依賴**）由使用者決定
- [x] 大系統用「模型面板」＋Trotter 參數產生，省去畫布展開；電路畫布的位元上限維持 30（`qcs/core/model/circuit.py` 的 `MAX_QUBITS`）。選 MPS 時停用「轉成電路」、基態與能階掃描；其他方法超過 16 位元時停用計算，超過 30 位元另外提示畫布上限。限制標在面板與匯出的 CSV
- [ ] Windows 實際畫面驗收：模型面板的 MPS 選項、限制說明與停用的按鈕（淺色、深色、1280 × 720）

#### 驗收標準

以下已有自動測試（`tests/reference/test_physics_mps.py`、`tests/gui/test_model_mps_gui.py`），2026-12-22 在 Windows 本機重跑 15 項全數通過。

- [x] n ≤ 20：MPS 與狀態向量的能量、期望值相對誤差 < 1e-6（鍵維度夠大時）。測試取 n = 6、10、16、20，以絕對誤差 < 1e-6 檢查
- [x] n = 100 的橫場 Ising 淬火後的時間演化能算完（本機測試約 0.6 秒）。以 Jarzynski 誤差當 MPS 演化的基準指標，要等淬火功統計實作後再做

---

## 候選功能（發佈後）

> 這六項是 2026-12-14 提出的候選功能。2026-12-22 決定先做第 1 項與第 5 項，分別排為[階段 12](ROADMAP.md#階段-12)（已實作）與[階段 13](ROADMAP.md#接下來)，範圍以路線圖為準；其餘四項尚未承諾或排程，實際取捨與順序由作者依之後的實驗室方向決定。

1. **可重現性紀錄＋腳本匯出（階段 12，已實作）**：隨每筆結果保存軟體與套件版本、seed、shots、後端、雜訊參數及電路雜湊／QASM，並把目前的實驗匯出成可獨立執行、重現結果的 Python 腳本。大小 S～M，沿用現有專案檔、QASM 匯出與程式碼面板的腳本產生功能。
2. **無介面批次執行（headless batch CLI）**：從命令列批次執行已儲存的專案或參數掃描，輸出 JSON、CSV 與圖片。大小 M，沿用不匯入 Qt 的 `qcs/core/`，以現有可輸出 JSON 摘要的單參數掃描工具為起點。
3. **精確對角化比對（建議優先）**：對小系統，將電路結果與指定哈密頓量的精確對角化或精確時間演化結果比對，顯示能量與保真度差異。大小 M，沿用階段 8 的哈密頓量與精確求解功能，建議和階段 8 的後續工作一起做，或緊接著做。
4. **雜訊模型＋ZNE（零雜訊外插）**：沿用已有的振幅阻尼、相位阻尼與熱弛豫，擴充雜訊編輯器（例如加入串擾預設），並在讀取錯誤緩解之外，提供以閘折疊做零雜訊外插的選項。大小 M～L。
5. **論文等級圖表匯出（已排為階段 13）**：延伸現有圖表的 SVG／PDF 匯出，為電路、直方圖、布洛赫球與 Q-sphere 提供期刊常用的尺寸、字型、配色與一致標籤，並支援可重用的匯出預設組。大小 S～M，會把布洛赫球納入圖片匯出。
6. **OpenQASM 3**：現有 OpenQASM 2／3 匯入與匯出已可用，`requirements.txt` 也鎖定了 `qiskit_qasm3_import`，目前的條件閘限於單一古典位元控制單一閘。大小 M，擴充 OpenQASM 3 匯入與匯出的動態電路功能，範圍以模擬器能執行的構造為準。
