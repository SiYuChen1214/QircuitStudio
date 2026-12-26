# 還沒發佈的變更

一個 PR 寫一個檔案，發佈前再併進 [CHANGELOG.md](../CHANGELOG.md)。這樣同時進行的 PR 不會改到同一個地方而衝突。

檔名是日期加英文短名，例如 `2026-12-26-gphase-parameter.md`：

```markdown
## 2026-12-26（`gphase` 用到參數的 OpenQASM 匯入）

### 修正

- OpenQASM 3 的 `gphase` 用到具名參數時可以匯入。以前會跳出「程式遇到預期之外的錯誤」。
```

- 第一行的日期和檔名相同。不用寫「未發佈」，併入時會標上版本號。
- 小標題只用「新增」「修改」「修正」，沒有的就不寫。
- 同一個 PR 後來又有修改，就補在同一個檔案。
- 連結從專案根目錄寫起，例如 `docs/使用說明.md`，併入後才會對。

發佈前執行，版本號換成這次的：

```powershell
.venv\Scripts\python.exe tools\changelog.py 1.0.4
```
