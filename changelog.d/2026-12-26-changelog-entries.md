## 2026-12-26（變更紀錄改成一個 PR 一個檔案）

### 新增

- `tools/changelog.py`：發佈前執行，依日期把 `changelog.d/` 的紀錄併進 `CHANGELOG.md` 並標上版本號，還寫著「未發佈」的標題也一起改。

### 修改

- 新的變更紀錄寫成 `changelog.d/` 裡的小檔案，不再直接改 `CHANGELOG.md`，寫法見 `changelog.d/README.md`。以前每個 PR 都寫在同一個位置，有一個先合併，其他的就會衝突：重播專案的 89 次分支合併，有 27 次只因為這樣而不能合併，改用小檔案後是 0 次。已經寫在 `CHANGELOG.md` 的紀錄不用搬。
- 還有紀錄沒併進 `CHANGELOG.md` 時，自動發佈流程會在打包之前停下來。
