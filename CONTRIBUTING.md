# 參與開發

歡迎 Issue 與 Pull Request。動手前請先讀：

1. [ARCHITECTURE.md](docs/ARCHITECTURE.md)：架構、資料模型、架構鐵則。專案慣例見 [CONVENTIONS.md](docs/CONVENTIONS.md)。
2. [TESTING.md](TESTING.md)：怎麼測、容許誤差
3. [CLAUDE.md](CLAUDE.md)：專案慣例（命名、i18n、commit 訊息格式）

## 開發環境（Windows）

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -m "not slow"
```

## 送出前

- `ruff format .` 與 `ruff check .` 都要通過。
- 新功能要附測試；和計算有關的，要有「本程式 vs Qiskit 原生」的對照。
- 介面文字加進 `qcs/app/i18n/zh_TW.json` **和** `en.json`（鍵一樣）。
- `qcs/core` 與 `qcs/app` 不可以 import Qt。
- commit 訊息格式：`<類型>(<範圍>): <摘要>`（feat／fix／docs／test／refactor／chore）。

## 授權

送出貢獻即表示你同意以 [MIT 授權](LICENSE) 釋出。
