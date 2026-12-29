"""論文等級圖表匯出預設組模型與驗證（純應用層，不依賴 Qt／GUI）。"""

from __future__ import annotations

import math
from dataclasses import dataclass

FONT_FAMILIES = ("sans", "serif", "mono")
CUSTOM_PREFIX = "custom:"


@dataclass(frozen=True)
class ExportPreset:
    key: str
    name: str
    width_in: float
    height_in: float
    font_family: str = "sans"
    font_size: int = 10
    line_width: float = 1.2
    dpi: int = 300
    builtin: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "width_in": round(float(self.width_in), 3),
            "height_in": round(float(self.height_in), 3),
            "font_family": self.font_family,
            "font_size": int(self.font_size),
            "line_width": round(float(self.line_width), 2),
            "dpi": int(self.dpi),
        }


BUILTIN_PRESETS: dict[str, ExportPreset] = {
    "journal_single": ExportPreset(
        key="journal_single",
        name="",
        width_in=3.375,
        height_in=2.4,
        font_family="sans",
        font_size=8,
        line_width=0.8,
        dpi=600,
        builtin=True,
    ),
    "journal_double": ExportPreset(
        key="journal_double",
        name="",
        width_in=7.0,
        height_in=3.5,
        font_family="sans",
        font_size=9,
        line_width=1.0,
        dpi=600,
        builtin=True,
    ),
    "a4": ExportPreset(
        key="a4",
        name="",
        width_in=6.0,
        height_in=4.0,
        font_family="sans",
        font_size=10,
        line_width=1.2,
        dpi=300,
        builtin=True,
    ),
    "slides": ExportPreset(
        key="slides",
        name="",
        width_in=11.0,
        height_in=6.2,
        font_family="sans",
        font_size=13,
        line_width=1.6,
        dpi=200,
        builtin=True,
    ),
}

PRESETS: dict[str, tuple[float, float]] = {
    k: (p.width_in, p.height_in) for k, p in BUILTIN_PRESETS.items()
}


def validate_preset_numbers(
    width_in: float,
    height_in: float,
    font_family: str,
    font_size: int,
    line_width: float,
    dpi: int,
    *,
    min_dpi: int = 72,
) -> None:
    for v in (width_in, height_in, line_width):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError("Invalid numeric value in export preset")
    if not (1.5 <= float(width_in) <= 20.0 and 1.5 <= float(height_in) <= 20.0):
        raise ValueError("Preset size out of range (1.5-20.0 in)")
    if font_family not in FONT_FAMILIES:
        raise ValueError(f"Unsupported font family: {font_family}")
    if isinstance(font_size, bool) or not isinstance(font_size, int) or not (6 <= font_size <= 24):
        raise ValueError("Preset font size out of range (6-24 pt)")
    if not (0.4 <= float(line_width) <= 4.0):
        raise ValueError("Preset line width out of range (0.4-4.0 pt)")
    if isinstance(dpi, bool) or not isinstance(dpi, int) or not (min_dpi <= dpi <= 1200):
        raise ValueError(f"Preset DPI out of range ({min_dpi}-1200)")


def custom_presets_from_list(raw: object) -> list[ExportPreset]:
    """把設定檔裡的自訂預設組清單轉成 ExportPreset；格式不合法就丟 ValueError。"""
    if not isinstance(raw, list):
        raise ValueError("Custom presets must be a list")
    out: list[ExportPreset] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Each custom preset must be a dict")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Custom preset name must be non-empty")
        name = name.strip()
        if name in seen:
            continue
        seen.add(name)
        width_in = item.get("width_in")
        height_in = item.get("height_in")
        font_family = item.get("font_family", "sans")
        font_size = item.get("font_size", 10)
        line_width = item.get("line_width", 1.2)
        dpi = item.get("dpi", 300)
        validate_preset_numbers(width_in, height_in, font_family, font_size, line_width, dpi)
        out.append(
            ExportPreset(
                key=f"{CUSTOM_PREFIX}{name}",
                name=name,
                width_in=round(float(width_in), 3),
                height_in=round(float(height_in), 3),
                font_family=str(font_family),
                font_size=int(font_size),
                line_width=round(float(line_width), 2),
                dpi=int(dpi),
                builtin=False,
            )
        )
    return out
