# 參與開發

[English](#english)

歡迎 Issue 與 Pull Request。動手前請先讀：

1. [ARCHITECTURE.md](../docs/ARCHITECTURE.md)：架構、資料模型、架構鐵則
2. [測試策略](../docs/CONVENTIONS.md#測試策略)：怎麼測、容許誤差
3. [CONVENTIONS.md](../docs/CONVENTIONS.md)：專案慣例（命名、i18n、commit 訊息格式）

## 開發環境（Windows）

使用 Python 3.12。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

啟用 `.venv` 後，可用以下指令執行測試。

先在 PowerShell 設定離屏介面與字型目錄，與 Windows CI 一致。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "C:/Windows/Fonts"
```

| 用途 | 指令 |
| --- | --- |
| 快速測試（不含 GUI） | `python -m pytest -m "not slow and not gui" -q` |
| 入門模式、升級和匯出 | `python -m pytest -q tests/gui/test_ui_mode.py tests/gui/test_first_run.py tests/gui/test_gate_guidance.py tests/gui/test_beginner_results.py` |
| 日常 GUI 測試 | `python -m pytest -m "gui and not slow" -q --durations=15` |
| 全部 GUI 測試（含長測） | `python -m pytest -m gui -q` |
| 全部測試 | `python -m pytest` |
| Bell 態參考驗收測試（永遠不能壞） | `python -m pytest -m acceptance -v` |
| 格式化與檢查 | `python -m ruff format .`、`python -m ruff check .` |
| 打包成 exe（先關閉程式） | `python tools\build_exe.py` |
| 檢查打包版是否完整 | `dist\QircuitStudio\QircuitStudio.exe --smoke --smoke-out 結果.json` |

CI 用 pytest-xdist 與兩組分片執行日常 GUI 測試。建議先在本機跑受影響的檔案，再視可用記憶體加上 `-n 2 --dist worksteal`。打包後用 `python -m pytest -m packaged -v` 驗證。測試環境的選擇和獨立長測見[測試指南](../docs/CONVENTIONS.md#選擇-gui-測試環境)。

Linux/macOS 上可試用 `QT_QPA_PLATFORM=offscreen python -m pytest -m gui -q`，正式桌面版支援 Windows。

## 送出前

- `ruff format .` 與 `ruff check .` 都要通過。
- 新功能要附測試；和計算有關的，要有「本程式 vs Qiskit 原生」的對照。
- 介面文字加進 `qcs/app/i18n/zh_TW.json` **和** `en.json`（鍵一樣）。
- `qcs/core` 與 `qcs/app` 不可以 import Qt。
- commit 標題直接寫繁體中文摘要，不加類型或範圍前綴（例如「加入 Bell 範本與作業雜訊設定」）。內文說明改動與原因。

## 授權

送出貢獻，即表示你同意以 [MIT 授權](../LICENSE)釋出該貢獻。

---

## English

Issues and pull requests are welcome. Before you start, please read these documents.

1. [ARCHITECTURE.md](../docs/ARCHITECTURE.md) covers the architecture, data model, and architectural rules.
2. [Testing strategy](../docs/CONVENTIONS.md#測試策略) explains how to run tests and what tolerances to use.
3. [CONVENTIONS.md](../docs/CONVENTIONS.md) covers naming, i18n, and commit message format.

### Development environment (Windows)

Use Python 3.12.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Activate `.venv` before running these test commands.

Prepare the same offscreen Qt environment as Windows CI in PowerShell.

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "C:/Windows/Fonts"
```

| Purpose | Command |
| --- | --- |
| Quick tests without the GUI | `python -m pytest -m "not slow and not gui" -q` |
| Beginner mode, upgrades and exports | `python -m pytest -q tests/gui/test_ui_mode.py tests/gui/test_first_run.py tests/gui/test_gate_guidance.py tests/gui/test_beginner_results.py` |
| Routine GUI tests | `python -m pytest -m "gui and not slow" -q --durations=15` |
| All GUI tests, including slow tests | `python -m pytest -m gui -q` |
| All tests | `python -m pytest` |
| Bell-state acceptance tests (must never break) | `python -m pytest -m acceptance -v` |
| Format and lint | `python -m ruff format .`, `python -m ruff check .` |
| Build the exe (close the app first) | `python tools\build_exe.py` |
| Check the packaged build | `dist\QircuitStudio\QircuitStudio.exe --smoke --smoke-out result.json` |

CI uses pytest-xdist across two GUI shards. Start with affected files locally and add `-n 2 --dist worksteal` if memory allows. After packaging, run `python -m pytest -m packaged -v`. On Linux and macOS, try `QT_QPA_PLATFORM=offscreen python -m pytest -m gui -q`. Windows is the supported desktop platform.

### Before submitting

- Make sure `ruff format .` and `ruff check .` both pass.
- Add tests for new features. For changes involving calculations, compare the results with native Qiskit.
- Add UI strings to both `qcs/app/i18n/zh_TW.json` and `en.json` using the same keys.
- Keep Qt imports out of `qcs/core` and `qcs/app`.
- Write the commit title as a plain summary in Traditional Chinese, with no type or scope prefix. Explain the change and the reason in the body.

### License

By submitting a contribution, you agree to release it under the [MIT license](../LICENSE).
