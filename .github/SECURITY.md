# 安全性政策

[English](#english)

## 支援版本

| Version | Supported |
| --- | --- |
| 1.0.x | ✅ |
| < 1.0 | ❌ |

## 回報問題

請**不要**把安全問題公開寫在 Issue。請到本倉庫的 **Security → Report a vulnerability**（GitHub 私下回報）。

## 本專案處理的敏感資料

- **IBM Quantum 的 API token** 只存在 Windows 認證管理員（keyring），不寫進任何檔案、日誌、專案檔或匯出的設定檔；日誌與錯誤訊息會洗掉祕密值。
- 參數算式只用白名單解析器，不使用 `eval`／`exec`。
- 外掛是**程式碼**，會以你的權限執行；新外掛預設停用，請只啟用你信任的外掛。

---

## English

### Supported versions

| Version | Supported |
| --- | --- |
| 1.0.x | ✅ |
| < 1.0 | ❌ |

### Reporting a vulnerability

Keep security reports private. In this repository, go to **Security → Report a vulnerability** to report privately through GitHub.

### Sensitive data handled by this project

- The **IBM Quantum API token** is stored only in Windows Credential Manager (keyring). It is never written to files, logs, project files, or exported settings. Logs and error messages redact secret values.
- Parameter expressions use an allowlist parser and avoid `eval` and `exec`.
- Plugins are **code** that runs with your permissions. New plugins are disabled by default. Enable only plugins you trust.
