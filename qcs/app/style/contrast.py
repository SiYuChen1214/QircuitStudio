"""WCAG 對比度。文字與背景要 ≥ 4.5，元件邊界要 ≥ 3。"""

from __future__ import annotations

from qcs.app.style.oklch import OKLCH, hex_to_rgb, oklch_to_hex

TEXT_MIN = 4.5
NON_TEXT_MIN = 3.0
# 高對比主題用 WCAG 的 AAA 等級：文字 7:1；元件邊界也拉高到 4.5:1
HIGH_TEXT_MIN = 7.0
HIGH_NON_TEXT_MIN = 4.5
# 深色一般主題的停用字：3:1 時深底上的淡灰字要費力才認得出（第四份設計審查第 2 點），提高到 4:1。
# 淺色主題維持 3:1：Clay 淺色的次要文字只有 3.9:1，停用字再亮就和唯讀（次要文字色）分不出來
DARK_DISABLED_MIN = 4.0


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    r, g, b = (_lin(c) for c in hex_to_rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = relative_luminance(fg), relative_luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def ensure_contrast(color: OKLCH, backgrounds: list[str], minimum: float = TEXT_MIN) -> str:
    """調整明度 L，直到相對於「所有」背景的對比度都 ≥ minimum，回傳 #RRGGBB。

    背景偏亮就把顏色壓暗，背景偏暗就調亮。色相與彩度盡量保留
    （超出色域時，oklch_to_hex 會自動降低彩度）。
    """
    lightness, chroma, hue = color
    mean_lum = sum(relative_luminance(b) for b in backgrounds) / len(backgrounds)
    step = -0.01 if mean_lum > 0.4 else 0.01  # 亮背景往暗調，暗背景往亮調
    while True:
        candidate = oklch_to_hex((lightness, chroma, hue))
        if all(contrast_ratio(candidate, bg) >= minimum for bg in backgrounds):
            return candidate
        nxt = lightness + step
        if nxt < 0.0 or nxt > 1.0:
            # 調到極端值仍不夠（背景夾在中間亮度的罕見情況）：改用黑或白中對比較高者
            options = ["#000000", "#ffffff"]
            return max(options, key=lambda c: min(contrast_ratio(c, bg) for bg in backgrounds))
        lightness = nxt


def readable_on(background: str) -> str:
    """在某個底色上，黑或白哪個比較好讀。因為 sqrt(21) ≈ 4.58，必定 ≥ 4.5。"""
    return (
        "#ffffff"
        if contrast_ratio("#ffffff", background) >= contrast_ratio("#000000", background)
        else "#000000"
    )
