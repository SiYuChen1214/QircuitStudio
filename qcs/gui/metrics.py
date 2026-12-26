"""版面數值的來源：間距與控制項尺寸讀設計權杖，內容尺寸是這裡的具名常數。

為什麼集中在這裡：版面數值散在各元件裡寫死（`setSpacing(8)`、`setFixedWidth(160)`），
改密度、換字級時就不會跟著變，也沒辦法一次檢查。現在分兩種：

- **間距、邊距、控制項尺寸**：用 `space(ctx, 倍數)`、`control_height(ctx, 尺寸)` 讀權杖。
  倍數是 4 px 格線的幾倍（`space(ctx, 2)` ＝ 8 px，`space(ctx, 2.5)` ＝ 10 px），會乘上間距密度；
  控制項尺寸不跟密度縮放。版面是在元件建立時設一次的，所以換密度要重開程式才會套用
  （樣式表是即時的）。沒有 ctx 的元件（單獨測試、沒有主題引擎）用標準權杖。
- **內容尺寸**（預覽圖的大小、清單的寬度、說明文字的最大寬度）：不是設計語言的一部分，
  不跟密度縮放、主題也不能改，下面一個一個具名。`tests/gui/test_no_hardcoded_metrics.py`
  會檢查其他地方不再有寫死的像素值。

≤ 3 px 的邊線與視覺微調（1 px 分隔線、2 px 的對齊補償）不在這個規則裡，可以直接寫。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from qcs.gui.widgets.anim import tokens_of


def _tokens(source: Any) -> Mapping[str, Any]:
    """source 可以是 AppContext、權杖字典，或 None（用標準權杖）。"""
    if isinstance(source, Mapping):
        return source
    return tokens_of(source)


def space(source: Any, steps: float) -> int:
    """間距（像素）：4 px 格線的 steps 倍，乘上目前的間距密度。steps 是整數或 1.25、1.5、1.75、
    2.25、2.5、2.75、3.5、4.5 這幾個半格與四分之一格（對應 `space.<倍數>` 權杖）。"""
    return int(_tokens(source)[f"space.{steps:g}"])


def control_height(source: Any, size: str) -> int:
    """控制項高度（像素）：size 是 xs（20）、sm（22）、md（24）、lg（28）。不跟密度縮放。"""
    return int(_tokens(source)[f"control.height.{size}"])


# ── 內容尺寸（像素）──────────────────────────────────────────────
# 外觀設定視窗
APPEARANCE_DIALOG_SIZE = (930, 744)  # 寬螢幕並排三組系列，小螢幕依工作區縮小
THEME_CARD_SIZE = (248, 74)  # 各組共用一種卡片尺寸，長標籤與大字級可放大
THEME_PREVIEW_WIDTH = 80  # 縮圖並排顯示實際標題字型與圖表三色
APPEARANCE_LABEL_MIN_WIDTH = 96  # 一般列的標籤欄，讓控制項對齊
APPEARANCE_GATE_LABEL_MIN_WIDTH = 160  # 閘顏色那幾列的標籤欄（名稱比較長）
APPEARANCE_RADIUS_LABEL_MIN_WIDTH = 40  # 圓角滑桿右邊的數字
# 其他對話框
PLUGINS_LIST_MAX_WIDTH = 300
RIBBON_CUSTOM_BUTTON_MIN_WIDTH = 72
SETTINGS_SWATCH_SIZE = 22  # 顏色設定旁邊的色塊
SETTINGS_WIDE_ROW = 560
SETTINGS_EDITOR_MAX = 280
SETTINGS_CHOICE_MAX = 340  # 大字級時也要容得下英文選項和下拉箭頭
SNIPPETS_DETAIL_MIN_HEIGHT = 48
TEMPLATE_LIST_MIN_WIDTH = 220
TEMPLATE_LIST_MAX_WIDTH = 360  # 再寬，右邊的說明與參數就太擠
HOLD_CONFIRM_MIN_HEIGHT = 40  # 長按確認按鈕
HOLD_CONFIRM_BODY_MIN_WIDTH = 360
# 主視窗與面板
STATUS_PROGRESS_WIDTH = 160
STATUS_GATES_MAX_WIDTH = 260  # 閘的種類很多時最多佔這麼寬，其餘縮略
COMPARE_LIST_MIN_HEIGHT = 70
COMPARE_NOTE_MAX_WIDTH = 210
COMPARE_NAME_CHARS = 12  # 要比較的設定，名稱最多顯示幾個中文字寬
INSPECTOR_SLIDER_MIN_WIDTH = 80
INSPECTOR_TABLE_MIN_WIDTH = 436  # 逐步檢視的數值表：三欄數字完整，名稱至少看得到大半
INSPECTOR_SPHERES_MIN_HEIGHT = 120  # 逐步檢視的兩顆球最矮多高：標題兩行、|r| 一行，球還有 50 px
INSPECTOR_SPHERES_GOOD_HEIGHT = 230  # 到這個高度才開始留位置給球下面的「↺」，再矮時先給球
INSPECTOR_PAGE_MIN_HEIGHT = 140  # 逐步檢視右邊的直方圖與表格最矮多高；看得到的更矮時往下捲
INSPECTOR_CURVE_MIN_HEIGHT = 100  # 糾纏曲線最矮多高：上面還有一排按鈕、下面還有說明
INSPECTOR_CURVE_GOOD_HEIGHT = 160  # 到這個高度才開始留位置給下面的說明，再矮時先給圖
NOISE_QUICK_SLIDER_MIN_WIDTH = 56
RESULTS_FIGURE_MIN_HEIGHT = 140
MODEL_FIGURE_MIN_HEIGHT = 170  # 「模型」的曲線：縱軸的名稱另外佔一列
SCAN_NOTE_MAX_WIDTH = 250
SCAN_RANGE_MIN_WIDTH = 96  # 「起點」「終點」：放得下 0.123*pi 這種算式
TRANSPILE_LEFT_WIDTH = 300
VQE_SETUP_WIDTH = 264  # 左右兩欄時，設定那一欄的寬度：放得下中文的變分電路名稱
VQE_PLOT_MIN_WIDTH = 220  # 圖分不到這麼寬就改成上下排
VQE_OPTION_ROWS = 4  # 上下排而且有圖時，高度夠的話設定至少看得到這麼多列
RIBBON_LARGE_BUTTON_MIN_WIDTH = 48
RIBBON_ICON_BUTTON_MIN_WIDTH = 36
GATE_TILE_MIN_SIZE = (44, 40)  # 閘清單的方塊
PHASE_DIAL_MIN_SIZE = 72
