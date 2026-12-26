## 2026-12-26（唯讀內容與資料表的 `Ctrl+C` 複製行為）

### 修正

- 在主視窗層級統一放行唯讀 `QPlainTextEdit`／`QTextEdit`／`QLineEdit` 與可選取 `QLabel` 有選取文字時的 `Ctrl+C`，不再被「複製閘」快捷鍵接走；未選取文字時維持複製閘。
- 資料表（`DataTable`）有焦點且已選取列時，`Ctrl+C` 改為複製該列可見欄位為 Tab 分隔文字（TSV），未選列或焦點在畫布時維持複製閘。
