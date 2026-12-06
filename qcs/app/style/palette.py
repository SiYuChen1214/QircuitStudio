"""由一個強調色產生調色盤（純數學，可測試）。"""

from __future__ import annotations

from qcs.app.style.oklch import hex_to_oklch, oklch_to_hex

# 13 階色階的明度（L），由亮到暗。名稱沿用 Material／One UI 慣例：50 最亮、950 最暗。
TONE_L: dict[int, float] = {
    50: 0.99,
    100: 0.96,
    200: 0.92,
    300: 0.86,
    400: 0.78,
    500: 0.70,
    600: 0.60,
    700: 0.50,
    800: 0.40,
    850: 0.33,
    900: 0.27,
    950: 0.19,
    980: 0.12,
}

NEUTRAL_CHROMA = 0.012  # 中性色帶一點點強調色的色調（One UI 的做法）


def accent_hue_chroma(accent_hex: str) -> tuple[float, float, float]:
    """回傳強調色的 (L, C, h)。"""
    return hex_to_oklch(accent_hex)


def tonal_palette(hue: float, chroma: float) -> dict[int, str]:
    """固定色相與彩度，沿著明度產生 13 階色階。超出色域時會自動降低彩度。"""
    return {step: oklch_to_hex((lightness, chroma, hue)) for step, lightness in TONE_L.items()}


def neutral(lightness: float, hue: float, chroma: float = NEUTRAL_CHROMA) -> str:
    return oklch_to_hex((lightness, chroma, hue))
