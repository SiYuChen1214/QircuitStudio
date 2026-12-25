# 參與開發 · Contributing

歡迎 Issue 與 Pull Request。動手前先讀[架構](../docs/ARCHITECTURE.md)（資料模型與分層）和[開發與測試指南](../docs/CONVENTIONS.md)（命名、i18n、測試、容許誤差）。

Issues and pull requests are welcome. Before you start, please read the [architecture](../docs/ARCHITECTURE.md) (data model and layers) and the [development and testing guide](../docs/CONVENTIONS.md) (naming, i18n, tests and tolerances). Both are in Traditional Chinese.

## 開發環境 · Setup

Windows、Python 3.12，在 PowerShell 執行。後兩行讓介面測試不開視窗，字型和 CI 一致。

Windows with Python 3.12, in PowerShell. The last two lines run GUI tests offscreen with the same fonts as CI.

```powershell
python -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "C:/Windows/Fonts"
```

| 用途 Purpose | 指令 Command |
| --- | --- |
| 格式與檢查 Format and lint | `& $python -m ruff format .`、`& $python -m ruff check .` |
| 快速測試，不含介面 Quick tests, no GUI | `& $python -m pytest -m "not slow and not gui" -q` |
| 介面測試 GUI tests | `& $python -m pytest -m "gui and not slow" -q` |
| Bell 態驗收，永遠不能壞 Bell-state acceptance, must never break | `& $python -m pytest -m acceptance -v` |
| 全部測試 All tests | `& $python -m pytest` |
| 打包 Build the exe | `& $python tools\build_exe.py` |
| 檢查打包版 Check the build | `& $python -m pytest -m packaged -v` |

先跑受影響的檔案，記憶體夠再加 `-n 2 --dist worksteal` 平行執行。其他指令、測試環境的選擇和長時間測試見[測試策略](../docs/CONVENTIONS.md#測試策略)。Linux 與 macOS 可以跑測試，正式支援的桌面平台是 Windows。

Start with the affected files, and add `-n 2 --dist worksteal` if memory allows. For more commands, see the [testing strategy](../docs/CONVENTIONS.md#測試策略). Tests also run on Linux and macOS, but Windows is the supported desktop platform.

## 送出前 · Before submitting

- `ruff format .` 與 `ruff check .` 都要通過。
  Both Ruff commands must pass.
- 新功能要附測試。和計算有關的，要和 Qiskit 原生的結果比對。
  Add tests for new features. Compare calculations with native Qiskit.
- 介面文字同時加進 `qcs/app/i18n/zh_TW.json` 和 `en.json`，鍵相同。
  Add UI strings to both files, using the same keys.
- `qcs/core` 與 `qcs/app` 不可以 import Qt。
  Keep Qt imports out of these two packages.
- commit 標題直接寫繁體中文摘要，不加類型或範圍前綴，例如「加入 Bell 範本與作業雜訊設定」。內文說明改動與原因。
  Write the commit title as a plain summary in Traditional Chinese, with no type or scope prefix. Explain the change and the reason in the body.

## 授權 · License

送出貢獻，即表示你同意以 [MIT 授權](../LICENSE)釋出該貢獻。

By submitting a contribution, you agree to release it under the [MIT license](../LICENSE).
