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

| 用途 | 指令 |
| --- | --- |
| 快速測試（約 2 分鐘，不含 GUI） | `python -m pytest -m "not slow and not gui" -q` |
| GUI 測試（需 Qt，以 PowerShell 離屏執行） | `$env:QT_QPA_PLATFORM="offscreen"; python -m pytest -m gui -q` |
| 全部測試 | `python -m pytest` |
| Bell 態參考驗收測試（永遠不能壞） | `python -m pytest -m acceptance -v` |
| 格式化與檢查 | `python -m ruff format .`、`python -m ruff check .` |
| 打包成 exe（先關閉程式） | `python tools\build_exe.py` |
| 檢查打包版是否完整 | `dist\QircuitStudio\QircuitStudio.exe --smoke --smoke-out 結果.json` |

在 Linux/macOS 上，離屏 GUI 指令為 `QT_QPA_PLATFORM=offscreen python -m pytest -m gui -q`。`-m "not slow"` 仍包含所有 GUI 測試，依序跑要 1～2 小時；CI 用 pytest-xdist（`-n auto`）平行跑。

## 送出前

- `ruff format .` 與 `ruff check .` 都要通過。
- 新功能要附測試；和計算有關的，要有「本程式 vs Qiskit 原生」的對照。
- 介面文字加進 `qcs/app/i18n/zh_TW.json` **和** `en.json`（鍵一樣）。
- `qcs/core` 與 `qcs/app` 不可以 import Qt。
- commit 訊息格式：`<類型>(<範圍>): <摘要>`（feat／fix／docs／test／refactor／chore）。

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

| Purpose | Command |
| --- | --- |
| Quick tests (about 2 minutes, no GUI) | `python -m pytest -m "not slow and not gui" -q` |
| GUI tests (requires Qt, offscreen in PowerShell) | `$env:QT_QPA_PLATFORM="offscreen"; python -m pytest -m gui -q` |
| All tests | `python -m pytest` |
| Bell-state acceptance tests (must never break) | `python -m pytest -m acceptance -v` |
| Format and lint | `python -m ruff format .`, `python -m ruff check .` |
| Build the exe (close the app first) | `python tools\build_exe.py` |
| Check the packaged build | `dist\QircuitStudio\QircuitStudio.exe --smoke --smoke-out result.json` |

On Linux and macOS, run offscreen GUI tests with `QT_QPA_PLATFORM=offscreen python -m pytest -m gui -q`. The `-m "not slow"` selection still includes all GUI tests and takes 1–2 hours in a single process; CI runs it in parallel with pytest-xdist (`-n auto`).

### Before submitting

- Make sure `ruff format .` and `ruff check .` both pass.
- Add tests for new features. For changes involving calculations, compare the results with native Qiskit.
- Add UI strings to both `qcs/app/i18n/zh_TW.json` and `en.json` using the same keys.
- Keep Qt imports out of `qcs/core` and `qcs/app`.
- Use `<type>(<scope>): <summary>` for commit messages (feat, fix, docs, test, refactor, chore).

### License

By submitting a contribution, you agree to release it under the [MIT license](../LICENSE).
