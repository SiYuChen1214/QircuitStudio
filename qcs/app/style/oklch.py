"""OKLCH 色彩空間與 sRGB 的轉換。

OKLCH 是「感知均勻」的色彩空間：同樣的 L（明度）在不同色相看起來一樣亮，
所以用它產生調色盤，各色相的配色會比較協調。公式來自 Björn Ottosson 的 OKLab 定義。
"""

from __future__ import annotations

import math

from qcs.core.messages import lmsg

RGB = tuple[float, float, float]  # 0..1
OKLCH = tuple[float, float, float]  # L 0..1、C >= 0、h 角度 0..360


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _from_linear(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def _cbrt(x: float) -> float:
    return math.copysign(abs(x) ** (1 / 3), x)


def srgb_to_oklch(rgb: RGB) -> OKLCH:
    r, g, b = (_to_linear(c) for c in rgb)
    l_ = _cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m_ = _cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s_ = _cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    lightness = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    chroma = math.hypot(a, bb)
    hue = math.degrees(math.atan2(bb, a)) % 360 if chroma > 1e-6 else 0.0
    return lightness, chroma, hue


def oklch_to_linear_srgb(lch: OKLCH) -> RGB:
    """回傳線性 sRGB，**可能超出 0..1**（超出色域）。"""
    lightness, chroma, hue = lch
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = lightness + 0.3963377774 * a + 0.2158037573 * b
    m_ = lightness - 0.1055613458 * a - 0.0638541728 * b
    s_ = lightness - 0.0894841775 * a - 1.2914855480 * b
    lc, mc, sc = l_**3, m_**3, s_**3  # 線性的 LMS 錐細胞響應
    return (
        4.0767416621 * lc - 3.3077115913 * mc + 0.2309699292 * sc,
        -1.2684380046 * lc + 2.6097574011 * mc - 0.3413193965 * sc,
        -0.0041960863 * lc - 0.7034186147 * mc + 1.7076147010 * sc,
    )


def _in_gamut(lin: RGB, eps: float = 1e-6) -> bool:
    return all(-eps <= c <= 1 + eps for c in lin)


def oklch_to_srgb(lch: OKLCH) -> RGB:
    """轉成 sRGB。超出色域時，保持 L 與 h，降低 C 直到落回色域內（二分搜尋）。"""
    lightness, chroma, hue = lch
    lightness = min(max(lightness, 0.0), 1.0)
    if not _in_gamut(oklch_to_linear_srgb((lightness, chroma, hue))):
        lo, hi = 0.0, chroma
        for _ in range(30):
            mid = (lo + hi) / 2
            if _in_gamut(oklch_to_linear_srgb((lightness, mid, hue))):
                lo = mid
            else:
                hi = mid
        chroma = lo
    lin = oklch_to_linear_srgb((lightness, chroma, hue))
    return tuple(min(max(_from_linear(min(max(c, 0.0), 1.0)), 0.0), 1.0) for c in lin)  # type: ignore[return-value]


def hex_to_rgb(value: str) -> RGB:
    v = value.lstrip("#")
    if len(v) != 6:
        raise ValueError(lmsg("app.style.oklch.01", value=value))
    return int(v[0:2], 16) / 255, int(v[2:4], 16) / 255, int(v[4:6], 16) / 255


def rgb_to_hex(rgb: RGB) -> str:
    r, g, b = (round(min(max(c, 0.0), 1.0) * 255) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def hex_to_oklch(value: str) -> OKLCH:
    return srgb_to_oklch(hex_to_rgb(value))


def oklch_to_hex(lch: OKLCH) -> str:
    return rgb_to_hex(oklch_to_srgb(lch))
