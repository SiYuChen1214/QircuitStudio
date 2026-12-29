## 2026-12-29（打包版匯入 OpenQASM 3）

### 修正

- Windows 打包版可以匯入 OpenQASM 3 檔案。以前會顯示「OpenQASM 3 讀不懂：No module named 'openqasm3._antlr'」。從原始碼啟動不受影響。
- 打包後的啟動檢查會實際匯入一次 OpenQASM 3，漏掉檔案時建置會失敗。
- 打包清單移除不存在的 SciPy 模組，並檢查手動列出的模組都找得到。
