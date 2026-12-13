"""產生內建的風格主題，並逐項驗證對比度。

用法（在專案資料夾）：
    .venv\\Scripts\\python.exe -m tools.make_themes            # 只檢查、印報告
    .venv\\Scripts\\python.exe -m tools.make_themes --write    # 寫到 qcs\\app\\style\\brand_themes\\

資料來源：色碼、圓角尺度與字型是參考常見的產品設計語言後自行訂定的；這些主題和任何公司、產品都沒有關係。
本程式是桌面的科學工具，所以只取「顏色、圓角、字型與字距、平面的色塊層次」。

設計原則（apple-design 技能，WWDC 設計演講）：
- 克制：每個主題只有一個強調色，其餘是中性色。
- 層次靠色塊與髮絲線，不靠陰影與漸層→ 一律平面（不透明）面板。
- 圓角用各家自己的尺度。Qt 的樣式表不會把過大的圓角夾到高度一半（會變成方的），所以「全圓」
  （9999px）不能直接用：pill 取 14，搭配控制項至少 28 px 高，剛好是完整的半圓端。
- 所有文字與元件邊界都通過對比度檢查（文字 ≥ 4.5、邊界 ≥ 3）：品牌色如果不夠，
  用專案的 ensure_contrast 往「最近的合格色」微調，報告會列出調了哪些。

只輸出「主題要蓋過」的權杖；字級、間距、密度、動態仍由使用者的外觀設定決定。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from qcs.app.style.contrast import contrast_ratio, ensure_contrast, readable_on
from qcs.app.style.oklch import hex_to_oklch
from qcs.app.style.tokens import (
    GATE_HUES,
    build_tokens,
    contrast_pairs,
    disabled_minimum,
    disabled_text_backgrounds,
)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "qcs" / "app" / "style" / "brand_themes"
SURFACES = ("bg", "surface", "card", "surface-raised")


def apple_gates(dark: bool) -> dict[str, str]:
    """Studio 用的系統色。深色模式用較亮、較柔的版本。"""
    if dark:
        return dict(
            pauli="#ff453a", clifford="#0a84ff", phase="#30d158", rotation="#bf5af2",
            multi="#ff9f0a", measure="#98989d", custom="#40c8e0",
        )  # fmt: skip
    return dict(
        pauli="#ff3b30", clifford="#007aff", phase="#34c759", rotation="#af52de",
        multi="#ff9500", measure="#8e8e93", custom="#30b0c7",
    )  # fmt: skip


THEMES: dict[str, dict[str, Any]] = {
    # ── Studio─────────────────────────────
    "studio-light": {
        "mode": "light",
        "accent": "#0066cc",  # Action Blue（唯一的互動色）
        "focus": "#0071e3",  # Focus Blue（鍵盤焦點環）
        "link": "#0066cc",
        "neutral": {
            "color.bg": "#f5f5f7",  # parchment
            "color.surface": "#fafafc",  # pearl
            "color.card": "#ffffff",  # canvas
            "color.surface-raised": "#ffffff",
            "color.border": "#e0e0e0",  # hairline
            "color.border-strong": "#7a7a7a",  # ink-muted-48
            "color.text": "#1d1d1f",  # ink
            "color.text-muted": "#595959",
            "color.text-disabled": "#89898e",
        },
        "hover": "#f0f0f2",
        "edge": "#d2d2d7",
        "container": "#e5f0fb",
        "on_container": "#003d7a",
        "gates": apple_gates(False),
        "radii": dict(xs=5, sm=8, md=11, lg=18, xl=18, tab=10, pill=14),
        "font_prefer": "SF Pro Text",
        "tracking": -0.12,
        "note": "Studio：藍色強調 #0066cc、parchment 與白卡片、髮絲線、圓角 5/8/11/18、SF Pro 字距收緊",
    },
    "studio-dark": {
        "mode": "dark",
        "accent": "#0066cc",
        "focus": "#2997ff",  # Sky Link Blue
        "link": "#2997ff",
        "neutral": {
            "color.bg": "#161618",  # 深灰底（不是純黑：用明度分層，不靠亮框線）
            "color.surface": "#1d1d1f",
            "color.card": "#212123",
            "color.surface-raised": "#2a2a2c",
            "color.border": "#2c2c2e",
            "color.border-strong": "#8e8e93",
            "color.text": "#ffffff",
            "color.text-muted": "#cccccc",  # body-muted
            "color.text-disabled": "#8e8e92",
        },
        "hover": "#2f2f31",
        "edge": "#3a3a3c",
        "container": "#0a2f57",
        "on_container": "#cfe5ff",
        "gates": apple_gates(True),
        "radii": dict(xs=5, sm=8, md=11, lg=18, xl=18, tab=10, pill=14),
        "font_prefer": "SF Pro Text",
        "tracking": -0.12,
        "note": "Studio 深色：深灰分層底、淡邊框、天藍色連結",
    },
    # ── Emerald：2px 直角、唯一的強調色（綠） ─────────
    "emerald-light": {
        "mode": "light",
        "accent": "#76b900",  # 綠色（黑字）
        "focus": "#5a8d00",  # primary-dark
        "link": "#0046a4",  # 內文連結專用的藍
        "neutral": {
            "color.bg": "#f7f7f7",  # surface-soft
            "color.surface": "#f7f7f7",
            "color.card": "#ffffff",  # canvas
            "color.surface-raised": "#ffffff",
            "color.border": "#cccccc",  # hairline
            "color.border-strong": "#5e5e5e",  # hairline-strong
            "color.text": "#000000",  # ink
            "color.text-muted": "#757575",  # mute
            "color.text-disabled": "#878787",  # ash
        },
        "hover": "#ebebeb",
        "edge": "#cccccc",
        "container": "#eef6d8",
        "on_container": "#2e4400",
        "gates": dict(
            pauli="#e52020",
            clifford="#0046a4",
            phase="#76b900",
            rotation="#952fc6",
            multi="#ef9100",
            measure="#898989",
            custom="#bff230",
        ),
        "radii": dict(xs=1, sm=2, md=2, lg=2, xl=2, tab=2, pill=2),  # 「不要圓角」：每個表面 2px
        "font_prefer": "Inter",
        "tracking": 0.0,
        "note": "Emerald：2px 直角、黑／白／灰加 #76b900、沒有漸層與陰影",
    },
    "emerald-dark": {
        "mode": "dark",
        "accent": "#76b900",
        "focus": "#76b900",
        "link": "#76b900",
        "neutral": {
            "color.bg": "#000000",  # surface-dark
            "color.surface": "#111111",
            "color.card": "#1a1a1a",  # surface-elevated
            "color.surface-raised": "#262626",
            "color.border": "#333333",
            "color.border-strong": "#898989",  # stone
            "color.text": "#ffffff",
            "color.text-muted": "#b3b3b3",  # on-dark-mute（70% 白）
            "color.text-disabled": "#888888",
        },
        "hover": "#2a2a2a",
        "edge": "#5e5e5e",
        "container": "#233300",
        "on_container": "#d9f08f",
        "gates": dict(
            pauli="#e52020",
            clifford="#4d8fe6",
            phase="#76b900",
            rotation="#b45fe0",
            multi="#ef9100",
            measure="#898989",
            custom="#bff230",
        ),
        "radii": dict(xs=1, sm=2, md=2, lg=2, xl=2, tab=2, pill=2),
        "font_prefer": "Inter",
        "tracking": 0.0,
        "note": "Emerald 深色：純黑底",
    },
    # ── Mono：只有深色；白色是強調色；8px 卡片、全圓按鈕 ───────────
    "mono-dark": {
        "mode": "dark",
        "accent": "#ffffff",  # 唯一填色的按鈕是白色（黑字）
        "focus": "#ffffff",
        "link": "#ffffff",
        "neutral": {
            "color.bg": "#0a0a0a",  # canvas
            "color.surface": "#141414",
            "color.card": "#191919",  # canvas-card
            "color.surface-raised": "#1a1c20",  # canvas-soft
            "color.border": "#212327",  # hairline
            "color.border-strong": "#7d8187",
            "color.text": "#ffffff",
            "color.text-muted": "#9a9ea5",  # body 與 mute 之間（卡片上要 ≥ 4.5）
            "color.text-disabled": "#85878b",
        },
        "hover": "#26292e",
        "edge": "#363a3f",  # canvas-mid
        "container": "#26292e",
        "on_container": "#ffffff",
        "gates": dict(
            pauli="#ff7a17",
            clifford="#a0c3ec",
            phase="#8fd694",
            rotation="#7c3aed",
            multi="#ffc285",
            measure="#7d8187",
            custom="#c4b5fd",
        ),  # sunset、breeze、dusk、twilight 來自文件；綠色是為了讓七類可以分辨而補的
        "radii": dict(xs=4, sm=8, md=8, lg=8, xl=8, tab=8, pill=14),
        "font_prefer": "universalSans, Inter",
        "tracking": 0.0,
        "note": "Mono：近黑底、白色強調、8px 卡片、全圓按鈕、髮絲線",
    },
    # ── Clay：羊皮紙米色底、只有一個 clay 強調色 ──────
    "clay-light": {
        "mode": "light",
        "accent": "#d97757",  # Clay（唯一的彩色；本程式要求填色上的文字 ≥ 4.5，所以字是深色）
        "focus": "#c6613f",  # Clay Deep
        "link": "#c6613f",
        "neutral": {
            "color.bg": "#f0eee6",  # Ivory Medium：頁面底（羊皮紙）
            "color.surface": "#faf9f5",  # Ivory Light
            "color.card": "#faf9f5",  # 卡片比底高一階，不靠陰影
            "color.surface-raised": "#faf9f5",
            "color.border": "#cccbc8",  # Stone：髮絲線
            "color.border-strong": "#87867f",  # Cloud Dark
            "color.text": "#141413",  # Slate Dark（不是純黑）
            "color.text-muted": "#6b6a64",  # Cloud Medium 的對比不夠，取較深的暖灰
            "color.phase0": "",  # 保留已發佈的相位色環設定
            "color.text-disabled": "#7d7b75",  # Cloud Medium
        },
        "hover": "#e3dacc",  # Oat Warm
        "edge": "#cccbc8",
        "container": "#f5e3c7",  # Manilla
        "on_container": "#4a2315",
        "gates": dict(
            pauli="#c64545",
            clifford="#5db8a6",
            phase="#5db872",
            rotation="#a56fd0",
            multi="#e8a55a",
            measure="#87867f",
            custom="#d97757",
        ),
        "radii": dict(xs=4, sm=8, md=12, lg=16, xl=24, tab=8, pill=14),  # 卡片 24、按鈕 8／12
        "font_prefer": "Inter",
        "display_prefer": "Source Serif Pro, Charter, Georgia",
        "headline_prefer": "Source Serif Pro, Charter, Georgia",
        "cjk_prefer": "Noto Sans TC",
        "cjk_serif_prefer": "Noto Sans TC",
        "mono_prefer": "JetBrains Mono",
        "tracking": -0.08,
        "note": "Clay：羊皮紙米色底、Clay 強調、卡片 24 圓角、標題用襯線字",
    },
    "clay-dark": {
        "mode": "dark",
        "accent": "#d97757",
        "focus": "#d97757",
        "link": "#e8957a",
        "neutral": {
            "color.bg": "#141413",  # Slate Dark：文件裡唯一的反轉面（頁尾）
            "color.surface": "#1c1c1a",
            "color.card": "#222220",
            "color.surface-raised": "#2a2a27",
            "color.border": "#3d3d3a",  # Slate Medium
            "color.border-strong": "#87867f",
            "color.text": "#faf9f5",
            "color.text-muted": "#b0aea5",  # Cloud Medium
            "color.phase0": "",  # 保留已發佈的相位色環設定
            "color.text-disabled": "#8e8d87",
        },
        "hover": "#302f2c",
        "edge": "#4a4944",
        "container": "#4a2a1f",
        "on_container": "#f5e3c7",
        "gates": dict(
            pauli="#e06a6a",
            clifford="#5db8a6",
            phase="#5db872",
            rotation="#b98ae0",
            multi="#e8a55a",
            measure="#b0aea5",
            custom="#e8957a",
        ),
        "radii": dict(xs=4, sm=8, md=12, lg=16, xl=24, tab=8, pill=14),
        "font_prefer": "Inter",
        "display_prefer": "Source Serif Pro, Charter, Georgia",
        "headline_prefer": "Source Serif Pro, Charter, Georgia",
        "cjk_prefer": "Noto Sans TC",
        "cjk_serif_prefer": "Noto Sans TC",
        "mono_prefer": "JetBrains Mono",
        "tracking": -0.08,
        "note": "Clay 深色：以 Slate Dark 為底",
    },
    # ── Orbit：沒有強調色，只有黑與白──────────
    # 閘的顏色：品牌本身沒有色彩，但電路上七類閘必須分得出來，所以用低彩度的色相（不是品牌色）
    "orbit-dark": {
        "mode": "dark",
        "accent": "#ffffff",  # 沒有強調色：填色的按鈕是白底黑字
        "focus": "#ffffff",
        "link": "#ffffff",
        "neutral": {
            "color.bg": "#000000",  # canvas-night
            "color.surface": "#0a0a0a",  # canvas-night-soft
            "color.card": "#101012",
            "color.surface-raised": "#1a1a1d",
            "color.border": "#3a3a3f",  # hairline-on-dark
            "color.border-strong": "#8a8a90",
            "color.text": "#ffffff",
            "color.text-muted": "#a8a8b0",
            "color.text-disabled": "#858589",
        },
        "hover": "#26262a",
        "edge": "#3a3a3f",
        "container": "#26262a",
        "on_container": "#ffffff",
        "gates": dict(
            pauli="#d8827a",
            clifford="#8fb2d9",
            phase="#8cc79a",
            rotation="#b79ad6",
            multi="#d6b377",
            measure="#8a8a90",
            custom="#86c3c8",
        ),
        "radii": dict(xs=4, sm=8, md=16, lg=16, xl=16, tab=8, pill=14),
        "font_prefer": "D-DIN, Arial",
        "tracking": 0.25,  # 文件的內文字距是正的（16 px 字 0.32 px）
        "note": "Orbit：純黑底、黑白兩色、字距略放寬、膠囊按鈕（全大寫字樣 Qt 做不到，沒有套用）",
    },
    "orbit-light": {
        "mode": "light",
        "accent": "#000000",  # 黑色按鈕、白字
        "focus": "#000000",
        "link": "#000000",
        "neutral": {
            "color.bg": "#f0f0fa",  # canvas-cool
            "color.surface": "#f7f7fc",
            "color.card": "#ffffff",  # canvas-light
            "color.surface-raised": "#ffffff",
            "color.border": "#e0e0e8",  # hairline-on-light
            "color.border-strong": "#5a5a5f",  # ink-mute
            "color.text": "#000000",
            "color.text-muted": "#5a5a5f",
            "color.text-disabled": "#84848a",
        },
        "hover": "#e6e6f2",
        "edge": "#e0e0e8",
        "container": "#e6e6f2",
        "on_container": "#000000",
        "gates": dict(
            pauli="#c4574f",
            clifford="#4f7fb0",
            phase="#4f9a68",
            rotation="#8a63b3",
            multi="#b58a3c",
            measure="#8a8a90",
            custom="#4a9ca2",
        ),
        "radii": dict(xs=4, sm=8, md=16, lg=16, xl=16, tab=8, pill=14),
        "font_prefer": "D-DIN, Arial",
        "tracking": 0.25,
        "note": "Orbit 淺色：白卡片放在淡冷灰上",
    },
    # ── Arcade：藍色是主色，橘色只給購買 ───────────
    "arcade-light": {
        "mode": "light",
        "accent": "#0070d1",  # 主色藍
        "focus": "#0070d1",
        "link": "#0064b7",  # link-light / primary-pressed
        "neutral": {
            "color.bg": "#f3f3f3",  # surface-soft
            "color.surface": "#f5f7fa",  # surface-card
            "color.card": "#ffffff",  # canvas-light
            "color.surface-raised": "#ffffff",
            "color.border": "#e0e0e0",
            "color.border-strong": "#6b6b6b",  # mute-light
            "color.text": "#000000",  # ink
            "color.text-muted": "#6b6b6b",
            "color.text-disabled": "#898989",  # ash-light
        },
        "hover": "#ebeef2",
        "edge": "#e0e0e0",
        "container": "#e1eefa",
        "on_container": "#00305c",
        "gates": dict(
            pauli="#c81b3a",
            clifford="#0064b7",
            phase="#2e8b57",
            rotation="#7a4fd1",
            multi="#d53b00",
            measure="#6b6b6b",
            custom="#00859b",
        ),  # warning 紅（#c81b3a）與購買橘（#d53b00）取自文件
        "radii": dict(xs=4, sm=4, md=8, lg=16, xl=16, tab=8, pill=14),
        "font_prefer": "Roboto",
        "tracking": 0.0,
        "note": "Arcade：#0070d1 主色、白與淺灰、圓角 4/8/16、膠囊按鈕",
    },
    "arcade-dark": {
        "mode": "dark",
        "accent": "#0070d1",
        "focus": "#53b1ff",  # link-dark
        "link": "#53b1ff",
        "neutral": {
            "color.bg": "#000000",  # canvas-dark
            "color.surface": "#121314",  # ink-deep
            "color.card": "#181818",  # ink-elevated
            "color.surface-raised": "#1f2024",  # charcoal
            "color.border": "#33353a",
            "color.border-strong": "#8a8c91",
            "color.text": "#ffffff",  # on-dark
            "color.text-muted": "#b8b8bc",
            "color.text-disabled": "#888a8d",
        },
        "hover": "#2a2b30",
        "edge": "#43454b",
        "container": "#0b2a4a",
        "on_container": "#d6e9ff",
        "gates": dict(
            pauli="#ff5a73",
            clifford="#53b1ff",
            phase="#3fbf7f",
            rotation="#a98bff",
            multi="#f5a623",
            measure="#8a8c91",
            custom="#2fc4c4",
        ),  # multi 取自 PS Plus 金色的中段 #f5a623
        "radii": dict(xs=4, sm=4, md=8, lg=16, xl=16, tab=8, pill=14),
        "font_prefer": "Roboto",
        "tracking": 0.0,
        "note": "Arcade 深色：純黑底、近黑卡片、連結用 #53b1ff",
    },
    # 車系靈感：保留緊湊的面板圓角，互動控制項沿用膠囊。
    "aurum-dark": {
        "mode": "dark",
        "accent": "#ffc000",
        "focus": "#ffce3e",
        "link": "#ffce3e",
        "neutral": {
            "color.bg": "#000000",
            "color.surface": "#181818",
            "color.card": "#202020",
            "color.surface-raised": "#282828",
            "color.border": "#363636",
            "color.border-strong": "#969696",
            "color.text": "#ffffff",
            "color.text-muted": "#c9c9c9",
            "color.text-disabled": "#828282",
        },
        "hover": "#2c2c2c",
        "edge": "#454545",
        "container": "#3e310e",
        "on_container": "#ffe7a3",
        "gates": dict(
            pauli="#ef5b5b",
            clifford="#29abe2",
            phase="#70c787",
            rotation="#bc94f6",
            multi="#ff8249",
            measure="#a7a7a7",
            custom="#46d5ca",
        ),
        "radii": dict(xs=2, sm=4, md=6, lg=8, xl=12, tab=5, pill=14),
        "font_prefer": "Open Sans, Segoe UI",
        "tracking": 0.15,
        "note": "Aurum 曜金：純黑底配琥珀金，炭灰面板和俐落小圓角。",
    },
    "sable-dark": {
        "mode": "dark",
        "accent": "#ffffff",
        "focus": "#c3d9f3",
        "link": "#c3d9f3",
        "neutral": {
            "color.bg": "#000000",
            "color.surface": "#0d0d0d",
            "color.card": "#141414",
            "color.surface-raised": "#1f1f1f",
            "color.border": "#262626",
            "color.border-strong": "#999999",
            "color.text": "#ffffff",
            "color.text-muted": "#cccccc",
            "color.text-disabled": "#7c7c7c",
        },
        "hover": "#252525",
        "edge": "#3a3a3a",
        "container": "#202d3e",
        "on_container": "#dceaf8",
        "gates": dict(
            pauli="#e89192",
            clifford="#a3c6ea",
            phase="#75bf88",
            rotation="#b79ddb",
            multi="#d4a017",
            measure="#999999",
            custom="#70c2c3",
        ),
        "radii": dict(xs=2, sm=4, md=6, lg=6, xl=8, tab=4, pill=14),
        "font_prefer": "Inter, Segoe UI",
        "tracking": 0.2,
        "note": "Sable 夜幕：黑底白色膠囊，搭配冰藍連結與細灰邊線。",
    },
    "rosso-dark": {
        "mode": "dark",
        "accent": "#da291c",
        "focus": "#ff7765",
        "link": "#ff8679",
        "neutral": {
            "color.bg": "#181818",
            "color.surface": "#202020",
            "color.card": "#262626",
            "color.surface-raised": "#303030",
            "color.border": "#3d3d3d",
            "color.border-strong": "#a7a7a7",
            "color.text": "#ffffff",
            "color.text-muted": "#c2bdbc",
            "color.text-disabled": "#909090",
        },
        "hover": "#343434",
        "edge": "#4b4747",
        "container": "#461f1d",
        "on_container": "#ffd5ca",
        "gates": dict(
            pauli="#ff7270",
            clifford="#56a1ce",
            phase="#53c787",
            rotation="#c59bea",
            multi="#f6e500",
            measure="#a5a5a5",
            custom="#50c6c6",
        ),
        "radii": dict(xs=2, sm=4, md=6, lg=8, xl=12, tab=6, pill=14),
        "font_prefer": "Inter, Segoe UI",
        "tracking": 0.05,
        "note": "Rosso 烈紅：石墨灰底配賽車紅，多位元閘用亮黃標示。",
    },
    "apex-dark": {
        "mode": "dark",
        "accent": "#1c69d4",
        "focus": "#65b9ff",
        "link": "#83c3ff",
        "neutral": {
            "color.bg": "#000000",
            "color.surface": "#0d0d0d",
            "color.card": "#1a1a1a",
            "color.surface-raised": "#262626",
            "color.border": "#3c3c3c",
            "color.border-strong": "#9ea7b5",
            "color.text": "#ffffff",
            "color.text-muted": "#bbbbbb",
            "color.text-disabled": "#787e88",
        },
        "hover": "#2b2b2b",
        "edge": "#454b56",
        "container": "#0f2c4c",
        "on_container": "#c9e5ff",
        "gates": dict(
            pauli="#e84839",
            clifford="#56abef",
            phase="#4dc577",
            rotation="#a488eb",
            multi="#f4b400",
            measure="#8fa1b4",
            custom="#3fcac9",
        ),
        "radii": dict(xs=2, sm=3, md=4, lg=6, xl=8, tab=4, pill=14),
        "font_prefer": "Roboto, Segoe UI",
        "tracking": 0.1,
        "note": "Apex 競速藍：碳黑面板與競速藍，紅、淺藍兩色區分常用閘。",
    },
    # 閱讀介面靈感：保留淺底、文字色與各自的圓角尺度。
    "cove-light": {
        "mode": "light",
        "accent": "#016a71",
        "focus": "#016a71",
        "link": "#016a71",
        "neutral": {
            "color.bg": "#fbfbfb",
            "color.surface": "#f3f3f3",
            "color.card": "#ffffff",
            "color.surface-raised": "#ffffff",
            "color.border": "#d7dbdd",
            "color.border-strong": "#657c82",
            "color.text": "#0b2833",
            "color.text-muted": "#475d65",
            "color.text-disabled": "#839297",
        },
        "hover": "#eef1f1",
        "edge": "#d7dbdd",
        "container": "#dbeaea",
        "on_container": "#0b3b40",
        "gates": dict(
            pauli="#a23544",
            clifford="#326193",
            phase="#287341",
            rotation="#8157a2",
            multi="#bb6b21",
            measure="#647477",
            custom="#32b8c6",
        ),
        "radii": dict(xs=4, sm=6, md=8, lg=12, xl=16, tab=8, pill=14),
        "font_prefer": "Inter, Segoe UI",
        "headline_prefer": "Source Serif Pro, Georgia",
        "tracking": -0.05,
        "note": "Cove 青灣：墨青文字、白色卡片和淺青選取底，標題用襯線字。",
    },
    "folio-light": {
        "mode": "light",
        "accent": "#000000",
        "focus": "#3b82f6",
        "link": "#333333",
        "neutral": {
            "color.bg": "#ffffff",
            "color.surface": "#f1f1f1",
            "color.card": "#ffffff",
            "color.surface-raised": "#fafafa",
            "color.border": "#e5e7eb",
            "color.border-strong": "#707070",
            "color.text": "#000000",
            "color.text-muted": "#47484f",
            "color.text-disabled": "#767881",
        },
        "hover": "#eeeeee",
        "edge": "#d9dce1",
        "container": "#ecedef",
        "on_container": "#151515",
        "gates": dict(
            pauli="#c93b00",
            clifford="#3b82f6",
            phase="#32714c",
            rotation="#8a3a6f",
            multi="#c08514",
            measure="#707070",
            custom="#1b8692",
        ),
        "radii": dict(xs=4, sm=6, md=12, lg=20, xl=24, tab=10, pill=14),
        "font_prefer": "Inter, Segoe UI",
        "tracking": -0.1,
        "note": "Folio 紙墨：白紙黑墨、霧灰層次與藍色鍵盤焦點框。",
    },
    # 原始天空藍留給選取底；用於細框和圖表時加深，使它與白底對比至少 3:1。
    "halo-light": {
        "mode": "light",
        "accent": "#3a8fd2",
        "focus": "#0b57d0",
        "link": "#0b57d0",
        "neutral": {
            "color.bg": "#faf9f9",
            "color.surface": "#f2f0f0",
            "color.card": "#ffffff",
            "color.surface-raised": "#ffffff",
            "color.border": "#dedde2",
            "color.border-strong": "#737373",
            "color.text": "#1f1f1f",
            "color.text-muted": "#444746",
            "color.text-disabled": "#868b90",
        },
        "hover": "#ecf1f9",
        "edge": "#c2e2fd",
        "container": "#9dd2ff",
        "on_container": "#123d62",
        "gates": dict(
            pauli="#ce5360",
            clifford="#0b57d0",
            phase="#2a8051",
            rotation="#8e57c7",
            multi="#c77622",
            measure="#727676",
            custom="#187f8a",
        ),
        "radii": dict(xs=6, sm=10, md=14, lg=24, xl=28, tab=10, pill=14),
        "font_prefer": "Roboto, Segoe UI",
        "tracking": 0,
        "note": "Halo 天光：天空藍搭配淡藍底與大圓角，選取線加深以利辨識。",
    },
    "tide-light": {
        "mode": "light",
        "accent": "#4176e6",
        "focus": "#315eb9",
        "link": "#285aba",
        "neutral": {
            "color.bg": "#f9f8f8",
            "color.surface": "#ebf2f9",
            "color.card": "#ffffff",
            "color.surface-raised": "#ffffff",
            "color.border": "#c3ccd9",
            "color.border-strong": "#687a97",
            "color.text": "#152443",
            "color.text-muted": "#575757",
            "color.text-disabled": "#81858c",
        },
        "hover": "#e9eef7",
        "edge": "#bac5d6",
        "container": "#c0d0ee",
        "on_container": "#152443",
        "gates": dict(
            pauli="#bf4255",
            clifford="#295bc1",
            phase="#1e805d",
            rotation="#805bbc",
            multi="#c4732d",
            measure="#61718c",
            custom="#1a8797",
        ),
        "radii": dict(xs=4, sm=10, md=12, lg=16, xl=24, tab=9, pill=14),
        "font_prefer": "DM Sans, Segoe UI",
        "headline_prefer": "Montserrat, Segoe UI",
        "tracking": 0,
        "note": "Tide 藍潮：海軍藍標題、霧藍面板與鈷藍按鈕。",
    },
    # Harness 是設計文件中另有整套配色的產品頁：近黑底、白色主按鈕，非淺色首頁反相。
    "tide-dark": {
        "mode": "dark",
        "accent": "#ffffff",
        "focus": "#becfea",
        "link": "#c0d0ee",
        "neutral": {
            "color.bg": "#0a0a0a",
            "color.surface": "#0f0f0f",
            "color.card": "#0f0f0f",
            "color.surface-raised": "#1d1d1d",
            "color.border": "#1d1d1d",
            "color.border-strong": "#858585",
            "color.text": "#ffffff",
            "color.text-muted": "#b2b8c1",
            "color.text-disabled": "#858585",
        },
        "hover": "#1e293a",
        "edge": "#254163",
        "container": "#254163",
        "on_container": "#ffffff",
        "gates": dict(
            pauli="#e57c77",
            clifford="#4176e6",
            phase="#61c390",
            rotation="#b999e3",
            multi="#eca657",
            measure="#9298a2",
            custom="#64c6cf",
        ),
        "radii": dict(xs=4, sm=10, md=12, lg=16, xl=24, tab=9, pill=14),
        "font_prefer": "DM Sans, Segoe UI",
        "headline_prefer": "Montserrat, Segoe UI",
        "tracking": 0.0,
        "note": "Tide 藍潮（Harness 深色）：近黑卡片、白色主要按鈕與深藍色膠囊。",
    },
}


def build(theme_id: str) -> tuple[dict, dict, list[str]]:
    """（完整權杖, 要寫進主題檔的覆寫, 被微調過的項目）。"""
    spec = THEMES[theme_id]
    mode = spec["mode"]
    adjusted: list[str] = []
    tokens = build_tokens(mode, spec["accent"], gate_colors=spec["gates"])
    tokens.update(spec["neutral"])

    # 平面：沒有漸層（背景兩端同色）、「玻璃」換成不透明的色
    tokens["color.bg-top"] = tokens["color.bg-bottom"] = tokens["color.bg"]
    tokens["glass.fill"] = tokens["color.card"]
    tokens["glass.fill-strong"] = tokens["color.surface-raised"]
    tokens["glass.hover"] = spec["hover"]
    tokens["glass.border"] = tokens["color.border"]
    tokens["glass.edge"] = spec["edge"]
    tokens["color.frame"] = tokens["color.border"]  # 圖表框用髮絲線

    surfaces = [tokens[f"color.{n}"] for n in SURFACES]

    def fix(name: str, minimum: float, backgrounds: list[str]) -> None:
        """把 name 這個顏色微調到對所有 backgrounds 都 ≥ minimum；有調就記下來。"""
        before = tokens[name]
        if all(contrast_ratio(before, bg) >= minimum for bg in backgrounds):
            return
        tokens[name] = ensure_contrast(hex_to_oklch(before), backgrounds, minimum)
        adjusted.append(f"{name}: {before} → {tokens[name]}")

    fix("color.text", 4.5, surfaces)
    fix("color.text-muted", 4.5, surfaces)
    fix(
        "color.text-disabled", disabled_minimum(mode, "standard"), disabled_text_backgrounds(tokens)
    )
    fix("color.border-strong", 3.0, [tokens["color.card"], tokens["color.bg"]])

    # 強調色：填色是品牌色；填色上的字挑黑或白中對比較高的（保證 ≥ 4.5）
    accent = spec["accent"]
    tokens["color.accent"] = accent
    tokens["color.on-accent"] = readable_on(accent)
    tokens["color.accent-text"] = spec["link"]
    fix("color.accent-text", 4.5, surfaces)
    tokens["color.focus-ring"] = spec["focus"]
    fix("color.focus-ring", 3.0, [tokens["color.card"], tokens["color.bg"]])
    tokens["color.accent-container"] = spec["container"]
    tokens["color.on-accent-container"] = spec["on_container"]
    for name in ("success", "warning", "error"):
        fix(f"color.{name}", 4.5, [tokens["color.bg"], tokens["color.card"]])
        tokens[f"color.on-{name}"] = readable_on(tokens[f"color.{name}"])

    radii = spec["radii"]
    for key, value in radii.items():
        tokens[f"radius.{key}"] = value
    tokens["font.ui.prefer"] = spec["font_prefer"]
    tokens["font.tracking"] = spec["tracking"]
    tokens["font.display.prefer"] = spec.get("display_prefer", "")
    tokens["font.mono.prefer"] = spec.get("mono_prefer", "")
    tokens["font.cjk.prefer"] = spec.get("cjk_prefer", "")
    tokens["font.cjk.serif.prefer"] = spec.get("cjk_serif_prefer", "")
    tokens["font.headline.prefer"] = spec.get("headline_prefer", "")

    # 只輸出設計者指定的權杖。按下、輸入框等衍生色要由最終底色計算，
    # 不能把第一輪 build_tokens 的預設值寫死，否則使用者換色、套用片段時不會跟著變。
    keep = (
        "color.bg",
        "color.surface",
        "color.card",
        "color.surface-raised",
        "color.border",
        "color.bg-top",
        "color.bg-bottom",
        "color.text",
        "color.text-muted",
        "color.text-disabled",
        "color.frame",
        *(("color.phase0",) if "color.phase0" in spec["neutral"] else ()),
        "color.border-strong",
        "glass.fill",
        "glass.fill-strong",
        "glass.hover",
        "glass.border",
        "glass.edge",
        "color.accent",
        "color.on-accent",
        "color.accent-text",
        "color.accent-container",
        "color.on-accent-container",
        "color.focus-ring",
        "color.success",
        "color.on-success",
        "color.warning",
        "color.on-warning",
        "color.error",
        "color.on-error",
    )
    overrides = {k: tokens[k] for k in keep}
    overrides.update(
        {
            k: v
            for k, v in tokens.items()
            if k.startswith(("gate.", "radius."))
            or k == "font.tracking"
            or (k.endswith(".prefer") and v)
        }
    )
    tokens = build_tokens(mode, surface="flat", overrides=overrides)
    return tokens, overrides, adjusted


def check(tokens: dict) -> list[str]:
    problems = []
    for fg, bg, minimum in contrast_pairs("standard"):
        ratio = contrast_ratio(tokens[fg], tokens[bg])
        if ratio < minimum:
            problems.append(f"{fg} on {bg}: {ratio:.2f} < {minimum}")
    assert set(GATE_HUES) == set(THEMES["studio-light"]["gates"]), "閘的類別變了：更新 gates"
    return problems


def main(write: bool) -> int:
    failed = 0
    for theme_id, spec in THEMES.items():
        tokens, overrides, adjusted = build(theme_id)
        problems = check(tokens)
        data = {
            "id": theme_id,
            "mode": spec["mode"],
            "surface": "flat",
            "title_key": "theme." + theme_id.replace("-", "_"),
            "source": spec["note"],
            "tokens": overrides,
        }
        status = "全部通過對比度檢查" if not problems else "有問題"
        print(f"{theme_id}: {len(overrides)} 個權杖，{status}")
        for line in adjusted:
            print("   ~ 微調", line)
        for line in problems:
            print("   ✗", line)
        failed += len(problems)
        if write:
            OUT.mkdir(parents=True, exist_ok=True)
            text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            path = OUT / f"{theme_id}.json"
            payload = text.encode("utf-8")
            if not path.exists() or path.read_bytes() != payload:
                path.write_bytes(payload)
    if write:
        print(f"已寫入 {OUT}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main("--write" in sys.argv))
