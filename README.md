# Qircuit Studio

<p align="center">
  <img src="qcs/gui/assets/qircuit.png" alt="Qircuit Studio icon" width="96">
</p>

<p align="center">
  <strong>A desktop quantum-circuit editor, with the simulator underneath.</strong><br>
  Draw a circuit, run it with Qiskit and Aer, and read the state off the screen.
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <a href="https://github.com/SiYuChen1214/QircuitStudio/releases"><img alt="GitHub release" src="https://img.shields.io/github/v/release/SiYuChen1214/QircuitStudio?label=release"></a>
  <a href="https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/SiYuChen1214/QircuitStudio/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-blue">
  <img alt="Platform: Windows 10 and 11" src="https://img.shields.io/badge/platform-Windows%2010%2F11-lightgrey">
</p>

<p align="center">
  <a href="#overview">Overview</a>
  &nbsp;·&nbsp;
  <a href="#features">Features</a>
  &nbsp;·&nbsp;
  <a href="#quick-start">Quick start</a>
  &nbsp;·&nbsp;
  <a href="#a-first-circuit">First circuit</a>
  &nbsp;·&nbsp;
  <a href="#development">Development</a>
  &nbsp;·&nbsp;
  <a href="#繁體中文">繁體中文</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/theme-studio-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/theme-studio-light.png">
    <img alt="Qircuit Studio editing a Bell circuit in the Studio theme. GitHub shows the light or dark screenshot to match the site theme." src="docs/screenshots/theme-studio-light.png" width="880">
  </picture>
  <br>
  <sub>Studio light and Studio dark, the default Apple-style pair. The accent color follows the active theme.</sub>
</p>

## Overview

Qircuit Studio is a Windows desktop program for editing and simulating quantum circuits. The window is built with PySide6. Every simulation result comes from [Qiskit](https://github.com/Qiskit/qiskit) and [Qiskit Aer](https://github.com/Qiskit/qiskit-aer). This repository is the editor, the analysis wrappers, and the interface around them.

The supported desktop is **Windows 10/11**. The circuit core and most tests can run on Linux and macOS. Those platforms are not a supported desktop, and the GUI is not officially tested there. The interface is in **English** and **Traditional Chinese** (switch it in Settings). The long user manual is in Traditional Chinese: [docs/使用說明.md](docs/使用說明.md).

This source tree is version **1.0.2** (`qcs/__init__.py`, `pyproject.toml`). The current GitHub Release is **[v1.0.1](https://github.com/SiYuChen1214/QircuitStudio/releases/tag/v1.0.1)** (15 December 2026), a Windows x64 portable zip. The changelog records v1.0.0 (14 December 2026) as the first public source release. It did not include a packaged executable.

## Features

- **Circuit editing.** Drag gates onto a canvas: single-qubit, multi-qubit, parameterized, and custom gates, plus measure, reset, barrier, and a single-bit `if`. Undo and redo, registers, and `.qcs` project files with versioned migrations.
- **Import and export.** OpenQASM 2 and 3, LaTeX (Qiskit's `latex_source`), circuit and result figures as PNG, SVG, or PDF, and CSV. A live code panel shows a Qiskit script and OpenQASM.
- **Templates.** Four Bell states, plus GHZ, W, superdense coding, teleportation, Deutsch–Jozsa, Bernstein–Vazirani, Simon, QFT, phase estimation, Grover, a quantum adder, and HEA / HVA ansatzes. Save your own under `data/templates/`.
- **Results.** Histograms, state vector, Bloch spheres, and advanced charts (Q-sphere, city and Hinton plots, Pauli vector, unitary). Quantum-information values include fidelity, purity, von Neumann entropy, concurrence, and negativity.
- **Step through a circuit.** The step inspector shows the state before and after each step, entanglement along the way, conditional breakpoints, state assertions, and hints for gates that cancel or combine. Hints do not edit the circuit until you apply them.
- **Noise and experiments.** Seven gate channels (depolarizing, amplitude damping, phase damping, thermal relaxation, bit flip, phase flip, Pauli) plus readout error. Fake backends from `qiskit_ibm_runtime.fake_provider`, readout-error mitigation, a comparison view, parameter scans, and a transpile view.
- **Models and VQE.** Pauli Hamiltonians, an exact ground state, energy scans, exact and Trotter time evolution, subsystem entropy, and a cancellable VQE run against HEA / HVA templates.
- **IBM Quantum, as a plugin.** Send the circuit to an Open Plan device, or use a local demo that needs no account. The API token is stored only in Windows Credential Manager (keyring), never in a file, log, project, or exported profile.
- **Make the workspace yours.** Dockable panels, saved workspaces, a command palette (`Ctrl+P`), custom key bindings, 25 built-in themes, style snippets, and plugins that register through the same API as the built-in features. The default theme is **Studio (Light)**, an Apple-style parchment surface with blue as the only accent. **Studio (Dark)** is the matching black theme. Changing theme changes the accent with it.
- **Autosave.** If the process dies or the power goes out, the next launch offers to restore the unsaved circuit.

<details>
<summary>Built-in gates, templates, and themes</summary>

The palette registers 37 operations in `qcs/core/gates/standard.py`:

| Group | Gates |
| --- | --- |
| Pauli and Clifford | I, X, Y, Z, H, S, S†, √X, √X† |
| Phase | T, T†, P, CP |
| Rotations | RX, RY, RZ, U, CRX, CRY, CRZ, RXX, RYY, RZZ |
| Multi-qubit | CX, CY, CZ, CH, SWAP, iSWAP, ECR, CCX, CSWAP, C³X, MCX |
| Non-unitary | Measure, Reset, Barrier |

Parameters accept a whitelisted expression (`pi/4`, `2*pi/3`, or a LaTeX fraction). The parser does not call `eval`. Named parameters (for example `theta`) can be driven from the gate-properties panel.

| Templates | Where |
| --- | --- |
| `bell.phi_plus`, `bell.phi_minus`, `bell.psi_plus`, `bell.psi_minus` | `qcs/core/templates/bell.py` |
| GHZ, W, superdense coding, teleportation, Deutsch–Jozsa, Bernstein–Vazirani, Simon, QFT, inverse QFT, phase estimation, Grover, adder | `qcs/core/templates/library.py` |
| `vqe.hea`, `vqe.hva` | `qcs/core/templates/variational.py` |

Open the library from the Templates menu (`Ctrl+Shift+T`). Loading a template replaces the circuit and can be undone. It does not change the experiment settings.

Themes live in `qcs/app/style/brand_themes/` and the basic set in `qcs/app/builtin.py`: Studio, Clay, Emerald, Orbit, Arcade, and Tide in light and dark; Mono, Aurum, Sable, Rosso, and Apex in dark only; Cove, Folio, and Halo in light only; plus Light, Dark, high-contrast light and dark, and Paper. Studio light is the default.

</details>

## Quick start

Use **Python 3.12**. That is the version CI installs. `pyproject.toml` declares `requires-python = ">=3.11"`. Dependencies are pinned in [requirements.txt](requirements.txt). This project is not installed with `pip install .`: `pyproject.toml` does not list runtime dependencies, and there is no console script. The entry point is [main.py](main.py).

### Run from source on Windows

From the repository root:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

`tools\啟動.bat` starts the same `main.py` with `pythonw`, so no console window stays open. `tools\建立捷徑.bat` puts a **Qircuit Studio** shortcut on the desktop. The shortcut stores a full path, so run it again if you move the folder. Hold Shift while launching to skip plugins and style snippets.

If the window never appears, read the end of `data\logs\qcs.log`.

### Same entry point on Linux or macOS

The GUI is not an officially supported desktop outside Windows. The core imports the same way:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

### Windows portable build

Download **[QircuitStudio-v1.0.1-Windows-x64.zip](https://github.com/SiYuChen1214/QircuitStudio/releases/download/v1.0.1/QircuitStudio-v1.0.1-Windows-x64.zip)** from the [v1.0.1 release](https://github.com/SiYuChen1214/QircuitStudio/releases/tag/v1.0.1). Check it against `SHA256SUMS.txt` in that release, unzip the whole archive, and run `QircuitStudio.exe`.

Settings, workspaces, and themes are stored in a `data` folder beside the program (portable mode). Copy the folder to another PC and the settings go with it. If the program directory is not writable, storage falls back to `%APPDATA%\QCircuitStudio`.

That zip is the v1.0.1 build. Running `main.py` from this tree is version 1.0.2.

### Build the executable yourself

Install the dev pins, then package. Close the app first. The script writes `dist\QircuitStudio\QircuitStudio.exe` and keeps an existing `data` folder.

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.venv\Scripts\python.exe tools\build_exe.py
dist\QircuitStudio\QircuitStudio.exe --smoke --smoke-out smoke.json
```

`tools\建立捷徑_打包版.bat` creates a desktop shortcut named **Qircuit Studio (exe)**. `main.py --smoke` runs the same windowless check from a source checkout.

## A first circuit

1. Start the app. The splash screen tracks real startup work (loading Qiskit, loading Aer, creating the window).
2. Open the template library (`Ctrl+Shift+T`) and load **Φ⁺**, or search for the Bell template in the command palette (`Ctrl+P`). That circuit is H on q0, then CX with q0 controlling q1.
3. Press Run. The histogram, state vector, numbers, and Bloch sphere update when the job finishes. The Bell homework checks are `pytest -m acceptance`. Counts for the same circuit, seed, and transpile settings must match a native Qiskit run exactly; that check is marked `reference`.

The code panel shows this OpenQASM 3. `to_qasm3` on the Φ⁺ template prints the same text:

```qasm
OPENQASM 3.0;
include "stdgates.inc";
qubit[2] q;
h q[0];
cx q[0], q[1];
```

`qcs.core` and `qcs.app` do not import Qt, so the same circuit can be built from the repository root after `requirements.txt` is installed:

```python
import qcs.core.templates  # registers the built-in templates
from qcs.core.convert import to_qiskit
from qcs.core.io.qasm import to_qasm3
from qcs.core.templates import TEMPLATES

bell = TEMPLATES.get("bell.phi_plus")
assert bell is not None
model = bell.build()  # (|00> + |11>) / sqrt(2); q0 is the control
print(to_qasm3(model))
print(to_qiskit(model).draw("text"))
```

## Screenshots

The pair at the top follows GitHub's light and dark theme. A few more views from `docs/screenshots/`:

<details>
<summary>Bloch spheres, the step inspector, and the noise panel</summary>

![Bloch spheres for three qubits, with the Bloch vector and purity of q0](docs/screenshots/phase3b-bloch.png)

![Step inspector on a Bell circuit, with the state after the current step](docs/screenshots/step-inspector.png)

![Noise panel: quick settings and per-rule channels](docs/screenshots/phase5-noise-panel.png)

The user manual embeds the rest, including export, advanced charts, comparison, scans, transpile, plugins, and the IBM Quantum demo.

</details>

## Project layout

```text
QircuitStudio/
├── main.py                  # entry point (and --smoke)
├── pyproject.toml           # version, pytest, Ruff
├── requirements.txt         # pinned runtime packages
├── requirements-dev.txt     # pytest, hypothesis, Ruff, PyInstaller
├── qcs/
│   ├── core/                # Qt-free model, gates, Qiskit conversion, noise, analysis
│   ├── app/                 # Qt-free commands, settings, themes, plugins, i18n
│   └── gui/                 # PySide6 window, canvas, panels, docking
├── plugins/
│   ├── ibm_quantum/         # real-device plugin
│   └── examples/            # hello, gate_and_panel, quirk_export, basic_sampler
├── docs/                    # user manual, architecture, roadmap, screenshots
├── tests/                   # core, reference-vs-Qiskit, and offscreen GUI tests
└── tools/                   # launch and shortcut scripts, build_exe.py
```

Dependency direction is `gui → app → core → Qiskit`. Plugins use the same registries as the built-in features. The design notes are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Day-to-day rules are in [docs/CONVENTIONS.md](docs/CONVENTIONS.md).

## Development

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
```

CI runs on `windows-latest` with Python 3.12: `ruff format --check`, `ruff check`, and `pytest -m "not slow"`. Markers are declared in `pyproject.toml` (`acceptance`, `reference`, `slow`, `gui`, `packaged`).

| Purpose | Command |
| --- | --- |
| What CI runs | `python -m pytest -m "not slow" -q` |
| Fast, no GUI | `python -m pytest -m "not slow and not gui" -q` |
| GUI, offscreen (PowerShell) | `$env:QT_QPA_PLATFORM="offscreen"; python -m pytest -m gui -q` |
| GUI, offscreen (Unix) | `QT_QPA_PLATFORM=offscreen python -m pytest -m gui -q` |
| Bell acceptance tests | `python -m pytest -m acceptance -v` |
| Full suite | `python -m pytest` |
| Format and lint | `python -m ruff format --check .` and `python -m ruff check .` |

On Windows, call the `.venv\Scripts\python.exe` of this checkout. GUI font tests expect fonts such as DM Sans. Keyring tests need the system credential store.

Numerical results that matter are checked against native Qiskit. UI strings go in both `qcs/app/i18n/en.json` and `qcs/app/i18n/zh_TW.json`.

## Roadmap

Stages 0 through 7 are marked accepted in [docs/ROADMAP.md](docs/ROADMAP.md): the editor, workspaces, visualization, noise, teaching tools, IBM Quantum, and packaging. The Model and VQE panels are already in the tree. Later items, and the order they were planned in, are tracked in that file and in [CHANGELOG.md](CHANGELOG.md).

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](.github/CONTRIBUTING.md) before you start, and the [code of conduct](.github/CODE_OF_CONDUCT.md) if you participate. Report security issues privately, as described in [SECURITY.md](.github/SECURITY.md).

Plugin authors: [docs/外掛開發指南.md](docs/外掛開發指南.md). Style snippets: [docs/樣式片段指南.md](docs/樣式片段指南.md).

## License

[MIT](LICENSE). Copyright (c) 2026 SiYu Chen.

You can use, modify, and distribute this project under that license. Keep the copyright and permission notice.

Bundled packages keep their own licenses. Qiskit and Qiskit Aer are Apache-2.0. PySide6 (Qt for Python) is LGPL. The list is in [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md), and the pinned versions are in [requirements.txt](requirements.txt).

If you use Qircuit Studio in your work, cite it with [CITATION.cff](CITATION.cff).

---

## 繁體中文

Windows 桌面的量子電路編輯與模擬程式。電路在畫布上編，模擬結果一律來自 Qiskit 與 Qiskit Aer；本專案負責編輯、分析包裝與介面。正式支援的桌面是 **Windows 10/11**。核心與大多數測試可以在 Linux／macOS 上跑，這兩個平台的介面尚未正式測試或支援。介面有繁體中文與英文，在設定裡切換。完整操作說明見 [使用說明](docs/使用說明.md)。

此原始碼樹的版本是 **1.0.2**。GitHub 上目前的發行是 **[v1.0.1](https://github.com/SiYuChen1214/QircuitStudio/releases/tag/v1.0.1)**（2026-12-15，Windows x64 可攜版 zip）。變更紀錄裡的 v1.0.0（2026-12-14）是第一次公開的原始碼發行，當時沒有附打包檔。

## 主要功能

- **電路編輯**：拖放閘（單位元、多位元、含參數、自訂閘）、Measure／Reset／Barrier／單一位元 `if`、暫存器、Undo／Redo、專案檔（`.qcs`，帶版本升級）。
- **匯入匯出**：OpenQASM 2／3、LaTeX、PNG／SVG／PDF、CSV；程式碼面板即時產生 Qiskit 腳本與 OpenQASM。
- **範本**：四種 Bell 態，以及 GHZ、W、超密編碼、量子遙傳、Deutsch–Jozsa、Bernstein–Vazirani、Simon、QFT、相位估計、Grover、量子加法器、HEA／HVA。自己的範本存在 `data/templates/`。
- **結果**：直方圖、狀態向量、布洛赫球、進階圖（Q-sphere、city、Hinton、Pauli 向量、么正矩陣）。量子資訊含保真度、純度、馮紐曼熵、concurrence、負性。
- **逐步檢視**：每一步前後的狀態、糾纏變化、條件式斷點、量子態斷言、可抵消或可合併的閘。提示不會自動改電路，套用才算一次編輯。
- **雜訊與實驗**：七種閘通道（去極化、振幅阻尼、相位阻尼、熱弛豫、位元翻轉、相位翻轉、Pauli）加上讀取錯誤；`qiskit_ibm_runtime.fake_provider` 假後端、讀取錯誤緩解、比較、參數掃描、轉譯檢視。
- **模型與 VQE**：Pauli 哈密頓量、精確基態、能階掃描、精確／Trotter 時間演化、子系統熵，以及可取消的 VQE。
- **IBM Quantum（外掛）**：送到 Open Plan 真機，或用不需要帳號的本機示範。API token 只存在 Windows 認證管理員，不寫進檔案、日誌、專案或匯出的設定檔。
- **工作區**：可停靠面板、工作區、命令面板（`Ctrl+P`）、快捷鍵、25 款內建主題、樣式片段、外掛。預設主題是 **Studio（淺色）**（Apple 風格，羊皮紙灰底，藍色是唯一強調色），搭配 **Studio（深色）**。強調色跟著目前的主題走。
- **自動儲存**：程式異常結束後，下次開啟會詢問要不要復原沒存的電路。

## 快速開始

請用 **Python 3.12**（CI 用的版本）。`pyproject.toml` 的 `requires-python` 是 `>=3.11`。執行用的版本鎖定在 [requirements.txt](requirements.txt)。不要用 `pip install .`：`pyproject.toml` 沒有列出執行依賴，也沒有 console script。進入點是 [main.py](main.py)。

在專案根目錄：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

`tools\啟動.bat` 用 `pythonw` 開同一個 `main.py`，不會留下終端機視窗。`tools\建立捷徑.bat` 在桌面建立「Qircuit Studio」捷徑；資料夾搬家後要再執行一次。按住 Shift 再啟動會略過外掛與樣式片段。視窗沒出現時，看 `data\logs\qcs.log` 的結尾。

Linux／macOS 不是正式支援的桌面，進入點相同：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

可攜版請下載 [v1.0.1](https://github.com/SiYuChen1214/QircuitStudio/releases/tag/v1.0.1) 的 `QircuitStudio-v1.0.1-Windows-x64.zip`，用同頁的 `SHA256SUMS.txt` 核對，完整解壓縮後執行 `QircuitStudio.exe`。設定在程式旁邊的 `data\`（可攜模式）；資料夾不能寫時，改放 `%APPDATA%\QCircuitStudio`。這個 zip 是 v1.0.1；從這份原始碼執行 `main.py` 是 1.0.2。

自己打包（先關掉程式）：

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.venv\Scripts\python.exe tools\build_exe.py
dist\QircuitStudio\QircuitStudio.exe --smoke --smoke-out smoke.json
```

`tools\建立捷徑_打包版.bat` 會建立名為「Qircuit Studio (exe)」的桌面捷徑。

第一條電路：範本庫（`Ctrl+Shift+T`）載入 Φ⁺，或在命令面板（`Ctrl+P`）找 Bell 範本，然後按執行。Bell 作業的驗收是 `pytest -m acceptance`。同一電路、同一個 seed、同一轉譯設定的計數必須和直接用 Qiskit 跑的結果完全相同，這項檢查的標記是 `reference`。

## 開發

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
```

CI 在 `windows-latest`、Python 3.12 上執行 `ruff format --check`、`ruff check`，以及 `pytest -m "not slow"`。標記定義在 `pyproject.toml`。

| 用途 | 指令 |
| --- | --- |
| 與 CI 相同 | `python -m pytest -m "not slow" -q` |
| 快速、不含 GUI | `python -m pytest -m "not slow and not gui" -q` |
| GUI、離屏（PowerShell） | `$env:QT_QPA_PLATFORM="offscreen"; python -m pytest -m gui -q` |
| GUI、離屏（Unix） | `QT_QPA_PLATFORM=offscreen python -m pytest -m gui -q` |
| Bell 驗收 | `python -m pytest -m acceptance -v` |
| 全部 | `python -m pytest` |
| 格式與檢查 | `python -m ruff format --check .`、`python -m ruff check .` |

Windows 上請用這份環境的 `.venv\Scripts\python.exe`。字型相關的 GUI 測試需要 DM Sans 等字型；keyring 測試需要系統的憑證庫。和計算有關的結果會對照 Qiskit 原生輸出。介面字串要同時加進 `qcs/app/i18n/zh_TW.json` 與 `en.json`。

階段 0 到 7 在 [ROADMAP.md](docs/ROADMAP.md) 標為已驗收。模型與 VQE 面板已經在這份樹裡。之後的項目見該檔與 [CHANGELOG.md](CHANGELOG.md)。架構見 [ARCHITECTURE.md](docs/ARCHITECTURE.md)，慣例見 [CONVENTIONS.md](docs/CONVENTIONS.md)。

參與開發請先讀 [CONTRIBUTING.md](.github/CONTRIBUTING.md)，並遵守 [行為準則](.github/CODE_OF_CONDUCT.md)。安全性問題依 [SECURITY.md](.github/SECURITY.md) 私下回報。外掛見 [外掛開發指南](docs/外掛開發指南.md)，樣式片段見 [樣式片段指南](docs/樣式片段指南.md)。

## 授權

本專案以 [MIT 授權](LICENSE)釋出。Copyright (c) 2026 SiYu Chen。可以自由使用、修改與散布，須保留版權與授權聲明。

第三方套件各自保留授權（Qiskit 與 Qiskit Aer 為 Apache-2.0，PySide6 為 LGPL）。清單見 [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md)，版本見 [requirements.txt](requirements.txt)。引用請用 [CITATION.cff](CITATION.cff)。
