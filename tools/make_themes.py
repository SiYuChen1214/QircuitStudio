"""產生內建的主題（Studio、Emerald、Mono、Clay、Orbit、Arcade），並逐項驗證對比度。

用法（在專案資料夾）：
    .venv\\Scripts\\python.exe tools\\make_themes.py            # 只檢查、印報告
    .venv\\Scripts\\python.exe tools\\make_themes.py --write    # 寫到 qcs\\app\\style\\brand_themes\\

資料來源：色碼、圓角尺度與字型是參考常見的產品設計語言後自行訂定的；這些主題和任何公司、產品都沒有關係。
本程式是桌面的科學工具，所以只取「顏色、圓角、字型與字距、平面的色塊層次」。

設計原則（apple-design 技能，WWDC 設計演講）：
- 克制：每個主題只有一個強調色，其餘是中性色。
- 層次靠色塊與髮絲線，不靠陰影與漸層（各家文件都明說沒有裝飾性漸層）→ 一律平面（不透明）面板。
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
from qcs.app.style.tokens import GATE_HUES, build_tokens, contrast_pairs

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
            "color.text-muted": "#6e6e73",
            "color.text-disabled": "#a1a1a6",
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
            "color.bg": "#000000",  # surface-black
            "color.surface": "#252527",  # tile-3
            "color.card": "#272729",  # tile-1
            "color.surface-raised": "#2a2a2c",  # tile-2
            "color.border": "#3a3a3c",
            "color.border-strong": "#8e8e93",
            "color.text": "#ffffff",
            "color.text-muted": "#cccccc",  # body-muted
            "color.text-disabled": "#6e6e73",
        },
        "hover": "#343436",
        "edge": "#48484a",
        "container": "#0a2f57",
        "on_container": "#cfe5ff",
        "gates": apple_gates(True),
        "radii": dict(xs=5, sm=8, md=11, lg=18, xl=18, tab=10, pill=14),
        "font_prefer": "SF Pro Text",
        "tracking": -0.12,
        "note": "Studio 深色：純黑底、近黑的 tile、天藍色連結",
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
            "color.text-disabled": "#a7a7a7",  # ash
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
            "color.text-disabled": "#5e5e5e",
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
            "color.text-disabled": "#4a4d52",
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
            "color.text-disabled": "#b0aea5",  # Cloud Medium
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
            "color.text-disabled": "#6b6a64",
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
            "color.text-disabled": "#5a5a5f",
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
            "color.text-disabled": "#b0b0b8",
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
            "color.text-disabled": "#cccccc",  # ash-light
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
            "color.text-disabled": "#5c5e63",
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

    keep = (
        "color.",
        "glass.",
        "gate.",
        "radius.",
        "font.ui.prefer",
        "font.display.prefer",
        "font.mono.prefer",
        "font.headline.prefer",
        "font.cjk.prefer",
        "font.cjk.serif.prefer",
        "font.tracking",
    )
    overrides = {k: v for k, v in tokens.items() if k.startswith(keep)}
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
            (OUT / f"{theme_id}.json").write_text(text, encoding="utf-8")
    if write:
        print(f"已寫入 {OUT}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main("--write" in sys.argv))
