"""介面字型的候選清單與「找第一個系統有的」。

獨立成一個很輕的模組：啟動畫面在匯入 qiskit、matplotlib 之前就要用它，所以不能放在會連帶匯入
整個應用層的 engine.py 裡（engine 會重新匯入這些名稱，舊的 import 路徑照舊可用）。
"""

from __future__ import annotations

# 中文介面字型：偵測系統有沒有裝，沒有就依序退回。
# 授權：SF Mono 受 Apple 授權限制，不隨程式發佈，只偵測使用者系統是否已安裝。
UI_FONTS = [
    "Noto Sans TC",  # 所有主題的中文都以它為準
    "IBM Plex Sans TC",
    "Microsoft JhengHei UI",
    "Microsoft JhengHei",
    "LXGW WenKai TC",
    "Segoe UI",
]
# 為小字調過筆畫（hinting）的中文字型。縮放不到 125% 時，內文只有十幾個實際像素高：Noto Sans TC
# 沒有調過，一橫會攤成兩列灰色，看起來糊
CRISP_CJK_FONTS = ["Microsoft JhengHei UI", "Microsoft JhengHei"]
CRISP_BELOW_SCALE = 1.25
MONO_FONTS = [
    "SF Mono",
    "JetBrains Mono",
    "Cascadia Mono",
    "Cascadia Code",
    "Consolas",
    "Courier New",
]
# 數學符號（π θ ψ † ⊗ √ ⟨ ⟩）：主字型沒有的字，由這些補
SYMBOL_FONTS = ["Segoe UI Symbol", "Cambria Math", "Noto Sans Math", "DejaVu Sans"]


def resolve_family(candidates: list[str]) -> str:
    """候選字型裡第一個系統真的有的；都沒有就回傳第一個（交給 Qt 自己找替代）。"""
    from PySide6.QtGui import QFontDatabase

    installed = {f.casefold() for f in QFontDatabase.families()}
    for name in candidates:
        if name.casefold() in installed:
            return name
    return candidates[0]


def first_installed(spec: str) -> str | None:
    """「A, B, C」這種候選清單裡第一個系統真的有的字型；都沒有就是 None。

    主題用它表達「想用品牌字型」（例如 Studio 主題的 SF Pro Text）：有裝才用，沒裝就照外觀設定，
    不會硬塞一個不存在的字型（Qt 找不到字型時要掃描別名，會讓啟動多花約 0.1～0.2 秒）。"""
    from PySide6.QtGui import QFontDatabase

    installed = {f.casefold(): f for f in QFontDatabase.families()}
    for name in (part.strip() for part in str(spec).split(",")):
        if name and name.casefold() in installed:
            return installed[name.casefold()]
    return None
