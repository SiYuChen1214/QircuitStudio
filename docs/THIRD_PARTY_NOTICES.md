# 第三方軟體聲明（Third-party notices）

Qircuit Studio 本身以 [MIT 授權](../LICENSE) 發佈。它執行時使用下列第三方套件，各自有自己的授權。
版本鎖定在 `requirements.txt`。**以各套件自己附的授權文字為準**；這份清單只是方便查閱。

| 套件 | 授權 | 用途 |
| --- | --- | --- |
| Qiskit | Apache-2.0 | 電路、轉譯、`quantum_info` |
| Qiskit Aer | Apache-2.0 | 模擬器 |
| qiskit-qasm3-import | Apache-2.0 | OpenQASM 3 匯入 |
| qiskit-ibm-runtime | Apache-2.0 | 假後端、連 IBM Quantum |
| PySide6-Essentials（Qt for Python） | LGPL-3.0 / GPL / 商業授權（三選一） | 介面 |
| PySide6-QtAds（Qt Advanced Docking System） | LGPL-2.1 | 可停靠的工作區 |
| matplotlib | Matplotlib License（BSD 式） | 圖表 |
| SciPy | BSD-3-Clause | 讀取錯誤緩解的最小平方法 |
| pylatexenc | MIT | LaTeX 轉換 |
| psutil | BSD-3-Clause | 記憶體監看 |
| keyring | MIT | 把 IBM Quantum token 存進 Windows 認證管理員 |

## 關於 Qt（LGPL）

打包版（`QircuitStudio` 資料夾）是「資料夾形式」：Qt 與 PySide6 的函式庫都是 `_internal\` 裡獨立的檔案，
可以自行替換，符合 LGPL 對動態連結的要求。本專案沒有修改 Qt 或 PySide6。

## 字型

程式只「偵測」使用者電腦上有沒有某些字型（例如 SF Pro、Inter）並優先使用，**不隨程式發佈任何字型檔**。

## 商標

本專案與 IBM、Qiskit、Qt 或任何公司沒有關係，名稱僅用來說明相容性。
內建主題（Studio、Clay、Emerald、Mono、Orbit、Arcade）是自行訂定的配色，與任何公司或產品無關。
