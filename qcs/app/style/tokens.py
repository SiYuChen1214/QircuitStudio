"""設計權杖（design tokens）。

所有顏色、字級、圓角、間距都從這裡算出來，QSS、電路畫布、matplotlib 都讀同一份。
**程式碼裡不要寫死顏色。**
"""

from __future__ import annotations

import math
from typing import Any, Literal

from qcs.app.style.contrast import (
    DARK_DISABLED_MIN,
    HIGH_NON_TEXT_MIN,
    HIGH_TEXT_MIN,
    NON_TEXT_MIN,
    TEXT_MIN,
    contrast_ratio,
    ensure_contrast,
    readable_on,
)
from qcs.app.style.oklch import OKLCH, hex_to_oklch, hex_to_rgb, oklch_to_hex, rgb_to_hex
from qcs.app.style.palette import NEUTRAL_CHROMA as NEUTRAL_C
from qcs.app.style.palette import neutral

Mode = Literal["light", "dark"]
Tokens = dict[str, Any]

DENSITY_FACTOR = {"compact": 0.75, "standard": 1.0, "comfortable": 1.25}
# 4 px 格線之間的間距（格數）。版面裡有不少 5、6、7、10、11、14、18 px 的間距，不在整數格上；
# 補成權杖，這些地方才讀得到權杖，標準密度下的像素和以前一樣（同樣乘上間距密度）
SPACE_FRACTIONS = (1.25, 1.5, 1.75, 2.25, 2.5, 2.75, 3.5, 4.5)
# 動態效果（毫秒）：開／減少／關。關＝0，讓動畫立刻結束
MOTION_MS = {"on": (120, 220), "reduced": (60, 110), "off": (0, 0)}
# 介面切換的彈簧（阻尼比, 響應時間秒）。阻尼比 1.0＝不過衝：只有「帶著動量的手勢」才該有彈跳，切換分頁沒有手勢
MOTION_SPRING = {"on": (1.0, 0.55), "reduced": (1.0, 0.35)}

# 閘類別色：色相固定（同類同色），明度與彩度跟著主題調整
# 「固定色環」的相位 0 顏色：所有主題一樣，同一個相位在哪個主題都是同一個顏色
FIXED_PHASE0 = "#0a84ff"

GATE_HUES: dict[str, float] = {
    "pauli": 25.0,
    "clifford": 255.0,
    "phase": 150.0,
    "rotation": 305.0,
    "multi": 70.0,
    "measure": 0.0,  # 彩度為 0 的灰色
    "custom": 200.0,
}

# ── 對比度檢查清單 ────────────────────────────────────
# （前景權杖, 背景權杖, 最低對比度）。**唯一的一份**：
# 測試逐項檢查，也檢查 QSS 樣板裡用作文字色的權杖都在這張表裡。
_TEXT_BGS = ("color.bg", "color.surface", "color.card", "color.surface-raised")

# 行內提示（qcs/gui/widgets/inline_notice.py）的五種語氣：提示、成功、警告、錯誤、中性
NOTICE_TONES = ("info", "success", "warning", "error", "neutral")

CONTRAST_PAIRS: tuple[tuple[str, str, float], ...] = (
    *(
        (fg, bg, TEXT_MIN)
        for fg in ("color.text", "color.text-muted", "color.accent-text")
        for bg in _TEXT_BGS
    ),
    ("color.on-accent", "color.accent", TEXT_MIN),
    ("color.on-accent", "color.accent-pressed", TEXT_MIN),  # 主要按鈕按下時
    ("color.on-error", "color.error", TEXT_MIN),
    ("color.on-accent-container", "color.accent-container", TEXT_MIN),
    ("color.text", "color.accent-container", TEXT_MIN),
    *(
        (fg, bg, TEXT_MIN)
        for fg in ("color.success", "color.warning", "color.error")
        for bg in ("color.bg", "color.card")
    ),
    *(
        (f"gate.{name}.on", f"gate.{name}{end}", TEXT_MIN)
        for name in GATE_HUES
        for end in ("", ".hi", ".lo")
    ),
    ("color.border-strong", "color.card", NON_TEXT_MIN),
    ("color.border-strong", "color.bg", NON_TEXT_MIN),
    ("color.focus-ring", "color.card", NON_TEXT_MIN),
    ("color.focus-ring", "color.bg", NON_TEXT_MIN),
    # 停用的字：WCAG 不要求，但「不能操作」不等於「不能讀」（例如用假後端時的 p₁、p₂ 仍有參考價值）。
    # 用「大字／介面元件」的門檻 3:1（深色一般主題 4:1、高對比 4.5:1，見 disabled_minimum），
    # 仍明顯比一般文字淡。
    # 輸入框與按鈕的底色（液態玻璃主題是半透明的）另外由 disabled_text_backgrounds 檢查
    *(("color.text-disabled", bg, NON_TEXT_MIN) for bg in _TEXT_BGS),
    # 輸入框的狀態：唯讀的字（次要文字色）、滑過時清楚的外框、不合法的紅框與驚嘆號、數字框的上下箭頭。
    # 一般狀態的外框（color.input-border）刻意不檢查：深色主題故意淡（1.5～1.7），靠底色認出輸入框
    ("color.text-muted", "color.input-readonly", TEXT_MIN),
    ("color.input-border-hover", "color.input-hover", NON_TEXT_MIN),
    ("color.error", "color.input-hover", NON_TEXT_MIN),
    ("color.text", "color.stepper", NON_TEXT_MIN),
    # 行內提示：字對底色要能讀（4.5:1），圖示要看得出形狀（3:1）
    *((f"notice.{tone}.text", f"notice.{tone}.bg", TEXT_MIN) for tone in NOTICE_TONES),
    *((f"notice.{tone}.icon", f"notice.{tone}.bg", NON_TEXT_MIN) for tone in NOTICE_TONES),
)


def contrast_pairs(contrast: str = "standard") -> tuple[tuple[str, str, float], ...]:
    """某個對比等級要通過的檢查清單：高對比把 4.5 拉到 7、3 拉到 4.5。"""
    if contrast != "high":
        return CONTRAST_PAIRS
    scale = {TEXT_MIN: HIGH_TEXT_MIN, NON_TEXT_MIN: HIGH_NON_TEXT_MIN}
    return tuple((fg, bg, scale[minimum]) for fg, bg, minimum in CONTRAST_PAIRS)


def _mix_hex(a: str, b: str, amount: float) -> str:
    """把不透明的顏色 a 往 b 混 amount（0～1），在 sRGB 上線性內插。"""
    ra, rb = hex_to_rgb(a), hex_to_rgb(b)
    return rgb_to_hex(tuple(x + (y - x) * amount for x, y in zip(ra, rb, strict=True)))  # type: ignore[arg-type]


def _is_hex(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("#") and len(value) == 7


def _pressed_fill(t: Tokens) -> str:
    """按下時的底色：比滑過（glass.hover）再往文字色靠 8%，按下去的那一下才看得出來。

    液態玻璃主題的 glass.hover 是半透明的 rgba，沒辦法混色：淺色疊一層淡淡的深色，深色疊更亮的白。"""
    hover, text = t.get("glass.hover"), t.get("color.text")
    if _is_hex(hover) and _is_hex(text):
        return _mix_hex(hover, text, 0.08)
    return "rgba(30, 40, 70, 10%)" if t.get("mode") == "light" else "rgba(255, 255, 255, 24%)"


def _accent_pressed(t: Tokens) -> str:
    """主要按鈕（執行模擬等）按下時的底色：強調色往「離上面文字更遠」的方向混色。

    上面是白字就變暗、黑字就變亮，所以按下時文字的對比度只會變高，不會變低。很亮（或很暗）的
    強調色推 15% 看不出來（純紅配黑字，推完和原色的對比只有 1.06），就推多一點，直到兩色的對比
    到 1.1。強調色本身就是純白或純黑（Mono、Orbit）時往外推不動，才改往文字色推 15%：
    會走到這一步，強調色和文字的對比都接近 21，推完仍遠高於門檻（CONTRAST_PAIRS 的測試會驗）。
    不能一開始就往文字色推：純紅配黑字往黑推 15%，對比會從 5.25 掉到 3.95。"""
    accent, on_accent = t.get("color.accent"), t.get("color.on-accent")
    if not (_is_hex(accent) and _is_hex(on_accent)):
        return str(accent)
    away = "#000000" if contrast_ratio(on_accent, "#000000") > 4.5 else "#ffffff"
    for amount in (0.15, 0.3, 0.5):
        pressed = _mix_hex(accent, away, amount)
        if contrast_ratio(pressed, accent) >= 1.1:  # 兩色對比不到 1.1，眼睛幾乎分不出來
            return pressed
    return _mix_hex(accent, on_accent, 0.15)


def solid_color(t: Tokens, key: str) -> str:
    """權杖的實際顏色：液態玻璃主題的 rgba 疊在卡片上算（輸入框、按鈕都在面板裡）。"""
    value = str(t[key])
    if _is_hex(value):
        return value
    inside = value[value.index("(") + 1 : value.index(")")].split(",")
    alpha_text = inside[3].strip()
    alpha = float(alpha_text[:-1]) / 100 if alpha_text.endswith("%") else float(alpha_text)
    top = tuple(int(v) / 255 for v in inside[:3])
    base = hex_to_rgb(str(t["color.card"]))
    return rgb_to_hex(tuple(a * alpha + b * (1 - alpha) for a, b in zip(top, base, strict=True)))  # type: ignore[arg-type]


def disabled_text_backgrounds(t: Tokens) -> list[str]:
    """停用的字會出現在哪些底色上：面板四層、輸入框（glass.hover）、一般按鈕（glass.fill-strong）。

    已選但停用的分段按鈕（glass.pressed）不在內：那裡的字改用次要文字色。若連它也要求 3:1，
    Clay、Emerald 淺色的停用字會深到和次要文字差不多，反而看不出哪些是停用的。"""
    return [
        *(str(t[k]) for k in _TEXT_BGS),
        solid_color(t, "glass.hover"),
        solid_color(t, "glass.fill-strong"),
    ]


def _mix_until(start: str, toward: str, backgrounds: list[str], minimum: float) -> str:
    """從 start 往 toward 推（每次 1%），直到在所有底色上都達到 minimum。保留主題原本的色調；
    原本就夠的不動。顏色不是 #rrggbb（片段改成 rgba）就不動。"""
    if not (_is_hex(start) and _is_hex(toward)):
        return start
    for step in range(101):
        candidate = _mix_hex(start, toward, step / 100)
        if all(contrast_ratio(candidate, bg) >= minimum for bg in backgrounds):
            return candidate
    return toward


def disabled_minimum(mode: str, contrast: str) -> float:
    """停用字至少要多少對比：高對比 4.5、深色一般主題 4、淺色一般主題 3。"""
    if contrast == "high":
        return HIGH_NON_TEXT_MIN
    return NON_TEXT_MIN if mode == "light" else DARK_DISABLED_MIN


def _notice_tokens(
    t: Tokens, overrides: dict[str, Any], *, text_min: float, non_text_min: float
) -> None:
    """行內提示五種語氣的底色、字色、圖示色（notice.<語氣>.bg／text／icon），依「最後的」權杖推出來。

    提示（info）用強調色的容器色，和舊的說明框（qcsRole="notice"）一樣；成功、警告、錯誤取狀態色的
    色相，做成很淡（淺色主題）或很暗（深色主題）的底，圖示用狀態色本身；中性用卡片色往文字色靠一點。
    字至少 text_min、圖示至少 non_text_min（高對比 7:1、4.5:1）。主題或片段自己指定了就用它的。"""
    light = t["mode"] == "light"
    high = t["theme.contrast"] == "high"

    def put(key: str, value: str) -> None:
        if key not in overrides:
            t[key] = value

    def finish(tone: str, bg: str, text: OKLCH, icon: str) -> None:
        put(f"notice.{tone}.bg", bg)
        bg = str(t[f"notice.{tone}.bg"])
        put(f"notice.{tone}.text", ensure_contrast(text, [bg], text_min))
        put(f"notice.{tone}.icon", ensure_contrast(hex_to_oklch(icon), [bg], non_text_min))

    container = str(t["color.accent-container"])
    finish(
        "info", container, hex_to_oklch(str(t["color.on-accent-container"])), t["color.accent-text"]
    )
    if light:
        lightness, chroma = (0.975, 0.03) if high else (0.955, 0.035)
    else:
        lightness, chroma = (0.24, 0.05) if high else (0.30, 0.055)
    for tone in ("success", "warning", "error"):
        hue = hex_to_oklch(str(t[f"color.{tone}"]))[2]
        bg = oklch_to_hex((lightness, chroma, hue))
        finish(tone, bg, (0.30 if light else 0.92, 0.06, hue), str(t[f"color.{tone}"]))
    card, text = str(t["color.card"]), str(t["color.text"])
    neutral_bg = _mix_hex(card, text, 0.06 if light else 0.08) if _is_hex(card) else card
    finish("neutral", neutral_bg, hex_to_oklch(text), str(t["color.text-muted"]))


def _readable_disabled(t: Tokens, minimum: float) -> str:
    """停用字：從原本的淡灰往文字色推，直到在所有會出現的底色上都達到 minimum。"""
    return _mix_until(
        str(t["color.text-disabled"]), str(t["color.text"]), disabled_text_backgrounds(t), minimum
    )


def _input_tokens(t: Tokens, *, high: bool, non_text_min: float) -> None:
    """輸入框（文字框、數字框、下拉選單）的外框、底色與內距，依「最後的」權杖推出來。

    深色的一般主題：平常的外框只比輸入框底色亮一點（一個面板二十個輸入框時，一圈一圈亮灰色的
    外框很累眼，設計審查第 3 點），滑過才換成 border-strong、有焦點才是焦點環。外框淡了以後，
    認得出「這是輸入框」靠的是比面板亮的底色。淺色主題的 border-strong 本來就不刺眼、高對比主題的
    外框要清楚，兩者照舊。滑過的外框對滑過的底色至少 3:1（高對比 4.5:1），不夠就往文字色推
    （液態玻璃深色主題的輸入框底色比較亮，border-strong 只有 2.8）。主題或片段自己指定了就用它的
    （setdefault）。
    """
    field = solid_color(t, "glass.hover")
    text, strong = str(t["color.text"]), str(t["color.border-strong"])
    soft = t.get("mode") == "dark" and not high

    def mix(a: str, b: str, amount: float) -> str:
        # 片段可能把顏色改成 rgba：沒辦法混色就退回 a
        return _mix_hex(a, b, amount) if _is_hex(a) and _is_hex(b) else a

    t.setdefault("color.input-border", mix(field, strong, 0.35) if soft else strong)
    t.setdefault("color.input-hover", mix(field, text, 0.03))
    hover_border = strong if soft else str(t["color.text-muted"])
    t.setdefault(
        "color.input-border-hover",
        _mix_until(hover_border, text, [str(t["color.input-hover"])], non_text_min),
    )
    readonly = mix(solid_color(t, "color.card"), field, 0.4)  # 比輸入框暗（淺色主題是亮）一點
    t.setdefault("color.input-readonly", readonly)
    t.setdefault(
        "color.input-readonly-border",
        strong if high else mix(readonly, str(t["color.input-border"]), 0.6),
    )
    t.setdefault("color.stepper", mix(field, text, 0.12))  # 數字框右邊那顆小膠囊的底色
    # 焦點環 2 px、平常 1 px：有焦點時內距少 1 px，字才不會往內跳一格
    t.setdefault("input.pad-y", 4)
    t.setdefault("input.pad-icon", 32)  # 右邊有鎖頭或驚嘆號時，右內距留給圖示
    # 數字框的上下箭頭小膠囊：寬、半高（上下各一半）、離外框右邊的距離、箭頭大小。
    # 數字框的右內距就是 stepper.inset（字的區域剛好停在小膠囊左邊）
    t.setdefault("stepper.width", 18)
    t.setdefault("stepper.half", 10)
    t.setdefault("stepper.inset", 8)
    t.setdefault("stepper.arrow", 9)
    # 錯誤的數字框滑過或有焦點時，驚嘆號移到小膠囊左邊（兩個都在，正在改錯的時候最需要看到錯誤）：
    # stepper.gap 是兩者的間距。數字框的字排在裡面那個輸入區裡（右邊停在小膠囊左邊，再空出文字邊距
    # space.3）；錯誤時右邊的文字邊距改成 stepper.alert-pad＝驚嘆號 14 px＋間距，字和驚嘆號之間也
    # 差不多隔一個間距（輸入區自己還有幾 px 的邊）。只有錯誤時才改，平常的數字框不受影響
    t.setdefault("stepper.gap", 6)
    t.setdefault("stepper.alert-pad", 14 + int(t["stepper.gap"]))
    for key in ("space.2", "space.3", "space.4", "input.pad-y", "input.pad-icon", "stepper.inset"):
        t[f"{key}.ring"] = max(int(t[key]) - 1, 0)


def _metric_tokens(t: Tokens) -> None:
    """控制項、指示器、滑桿與捲軸的尺寸（像素）。

    這些尺寸**不跟間距密度縮放**（緊湊、寬鬆下按鈕高度和以前一樣）；要讓它跟著變，改這裡的算法就好。
    用 setdefault：主題與使用者片段指定了就用它的，依它推出來的圓角、邊距也會一起變。
    """
    # 控制項的高度。膠囊形按鈕、工具列按鈕、輸入框、下拉選單的最小高度
    t.setdefault("control.height.xs", 20)
    t.setdefault("control.height.sm", 22)
    t.setdefault("control.height.md", 24)
    t.setdefault("control.height.lg", 28)
    # 按鈕的上下內距：和 control.height 一起決定按鈕的高度，所以也不跟密度縮放
    t.setdefault("control.pad-y", 4)
    # 完整半圓端的圓角＝高度的一半。Qt 的 QSS 圓角超過高度一半會退回方角，所以不能比這個大
    for size in ("xs", "sm", "md"):
        t.setdefault(f"control.radius.{size}", int(t[f"control.height.{size}"]) // 2)
    # 指示器（勾選框、下拉箭頭、分頁關閉鈕、滑桿圓鈕）的邊長與圓角
    t.setdefault("indicator.size.sm", 12)
    t.setdefault("indicator.size.md", 16)
    t.setdefault("indicator.size.lg", 18)
    t.setdefault("indicator.radius.md", int(t["indicator.size.md"]) // 2)
    t.setdefault("indicator.radius.lg", int(t["indicator.size.lg"]) // 2)
    # 滑桿與進度條的軌道粗細；圓鈕比軌道大，上下（左右）各凸出一半的差，邊距是負的
    t.setdefault("slider.track", 4)
    t.setdefault(
        "slider.handle-margin", (int(t["slider.track"]) - int(t["indicator.size.md"])) // 2
    )
    # 捲軸：粗細（一般／程式碼編輯框的細版）、把手最短長度、把手圓角
    t.setdefault("scrollbar.width", 10)
    t.setdefault("scrollbar.width-thin", 8)
    t.setdefault("scrollbar.handle-min", 28)
    t.setdefault("scrollbar.handle-radius", 3)
    # 功能區帶選單的按鈕：右內距留給自己畫的 V 形箭頭（RibbonButton.paintEvent）；標題列按鈕的最小寬度
    t.setdefault("ribbon.menu-pad", 22)
    t.setdefault("title.button-width", 34)
    # 下拉選單右邊箭頭區的寬度；帶選單的按鈕（箭頭自己畫在右邊）右內距＝箭頭＋離邊距離＋和字的間距
    t.setdefault("combo.arrow-width", 28)
    # 資料表。這三個跟著字級與密度走：列高固定的話，字級調大後上下會擠在一起。
    # 表頭的內距多 3 px，因為 Qt 在格子的文字兩旁另外留了 3 px，加起來表頭才會和內容切齊
    t.setdefault("table.row", round(int(t["font.size.base"]) * 1.45) + int(t["space.2"]))
    t.setdefault("table.pad", round(int(t["space.2"]) * 0.75))
    t.setdefault("table.head-pad", int(t["table.pad"]) + 3)
    t.setdefault(
        "button.menu-pad",
        int(t["indicator.size.sm"]) + int(t["space.2.5"]) + int(t["space.2"]),
    )


def _neutral(lightness: float, hue: float) -> str:
    """中性色。純白與純黑不帶色調，否則「最高對比」會變成帶一點色的灰。"""
    return neutral(lightness, hue, 0.0 if lightness in (0.0, 1.0) else NEUTRAL_C)


def _gate_set(base: OKLCH, text_min: float, on: str | None = None) -> dict[str, str]:
    """一類閘的顏色：本體、上淺（.hi）、下深（.lo）與文字色（.on）。

    文字色挑黑或白中，對三個色都比較清楚的那個；仍不夠（例如使用者指定了中間亮度的顏色）
    就微調明度，直到每一個都達到 text_min。
    """
    lightness, chroma, hue = base
    variants: dict[str, OKLCH] = {
        "": (lightness, chroma, hue),
        ".hi": (min(lightness + 0.17, 0.95), chroma * 0.4, hue),
        ".lo": (max(lightness - 0.03, 0.0), chroma * 1.1, hue),
    }
    hexes = {k: oklch_to_hex(v) for k, v in variants.items()}
    if on is None:
        on = max(
            ("#000000", "#ffffff"),
            key=lambda c: min(contrast_ratio(c, h) for h in hexes.values()),
        )
    out = {}
    for key, value in variants.items():
        color = hexes[key]
        if contrast_ratio(on, color) < text_min:
            color = ensure_contrast(value, [on], text_min)
        out[key] = color
    out["on"] = on
    return out


def _accent_background(accent: str, *, light: bool, high: bool) -> str:
    lightness, chroma, hue = hex_to_oklch(accent)
    if high:
        return ensure_contrast(
            (lightness, chroma, hue), ["#ffffff" if light else "#000000"], HIGH_TEXT_MIN
        )
    lo, hi = (0.40, 0.72) if light else (0.50, 0.80)
    return oklch_to_hex((min(max(lightness, lo), hi), chroma, hue))


def build_tokens(
    mode: Mode = "light",
    accent: str = "#0066cc",
    *,
    font_size: int = 14,
    radius: int = 16,
    density: str = "standard",
    font_ui: str = "IBM Plex Sans TC",
    font_mono: str = "SF Mono",
    contrast: str = "standard",
    surface: str = "glass",
    motion: str = "on",
    gate_colors: dict[str, str] | None = None,
    overrides: dict[str, Any] | None = None,
) -> Tokens:
    """產生完整的權杖字典。

    contrast：standard（文字 ≥ 4.5）或 high（文字 ≥ 7）。
    surface：glass（半透明玻璃＋漸層背景）或 flat（不透明、無漸層：紙本與高對比用）。
    gate_colors：使用者指定的閘類別色 {類別: #rrggbb}，會為了文字清楚而微調明度。
    overrides：使用者／外掛的權杖片段，最後覆蓋上去。
    """
    accent_l, accent_c, hue = hex_to_oklch(accent)
    light = mode == "light"
    high = contrast == "high"
    flat = surface == "flat" or high  # 高對比一律用不透明的面板
    text_min = HIGH_TEXT_MIN if high else TEXT_MIN
    non_text_min = HIGH_NON_TEXT_MIN if high else NON_TEXT_MIN
    t: Tokens = {"mode": mode, "theme.contrast": contrast, "theme.surface": surface}

    # ── 中性色（背景、表面、卡片）──────────────────────
    if light and high:
        levels = {"bg": 1.0, "surface": 0.97, "card": 1.0, "surface-raised": 1.0}
        border_l, text_l, muted_l = 0.45, 0.0, 0.28
    elif light and flat:  # 紙本
        levels = {"bg": 1.0, "surface": 0.985, "card": 1.0, "surface-raised": 1.0}
        border_l, text_l, muted_l = 0.84, 0.18, 0.40
    elif light:
        levels = {"bg": 0.955, "surface": 0.975, "card": 0.992, "surface-raised": 0.997}
        border_l, text_l, muted_l = 0.90, 0.22, 0.42
    elif high:
        levels = {"bg": 0.0, "surface": 0.10, "card": 0.08, "surface-raised": 0.14}
        border_l, text_l, muted_l = 0.75, 1.0, 0.90
    elif flat:
        levels = {"bg": 0.0, "surface": 0.15, "card": 0.18, "surface-raised": 0.22}
        border_l, text_l, muted_l = 0.34, 0.92, 0.76
    else:
        # AMOLED：底色純黑，卡片只比黑亮一點（仿 Anuppuccin 的 Extend + AMOLED）
        levels = {"bg": 0.0, "surface": 0.15, "card": 0.18, "surface-raised": 0.22}
        border_l, text_l, muted_l = 0.30, 0.90, 0.74
    for name, lightness in levels.items():
        t[f"color.{name}"] = _neutral(lightness, hue)
    # 裝飾用的細分隔線，標準主題不要求對比度；高對比主題下要看得清楚，所以拉到邊框等級
    t["color.border"] = _neutral(border_l, hue)
    if flat:
        # 平面：沒有漸層，兩端和底色相同
        t["color.bg-top"] = t["color.bg-bottom"] = t["color.bg"]
    else:
        # 視窗底色是兩端帶一點主色的斜向漸層（液態玻璃的「背景光」）。
        # 兩端也要納入文字對比度的檢查，因為半透明面板底下就是這片漸層。
        if light:
            top, bottom = (0.972, 0.022, hue), (0.925, 0.038, (hue + 28.0) % 360.0)
        else:
            top, bottom = (0.0, 0.0, hue), (0.07, 0.030, (hue + 28.0) % 360.0)
        t["color.bg-top"] = oklch_to_hex(top)
        t["color.bg-bottom"] = oklch_to_hex(bottom)
    backgrounds = [t[f"color.{n}"] for n in ("bg", "surface", "card", "surface-raised")]
    backgrounds += [t["color.bg-top"], t["color.bg-bottom"]]

    # ── 文字 ──────────────────────────────────────────
    t["color.text"] = ensure_contrast((text_l, NEUTRAL_C, hue), backgrounds, text_min)
    t["color.text-muted"] = ensure_contrast((muted_l, NEUTRAL_C, hue), backgrounds, text_min)
    t["color.text-disabled"] = _neutral(0.62 if light else 0.5, hue)
    t["color.phase0"] = (
        ""  # 相位 0 的顏色；空字串＝沿用強調色（設定「相位配色」選固定色環時才有值）
    )
    t["color.border-strong"] = ensure_contrast(
        (0.45 if high else 0.6, 0.015, hue), [t["color.card"], t["color.bg"]], non_text_min
    )
    if high:
        t["color.border"] = t["color.border-strong"]
    # 圖表框（直方圖、狀態向量、布洛赫球外面那圈細框）：一般主題用和面板邊框一樣淡的髮絲線
    # （以前和文字同色，深色主題下是一圈刺眼的白框，比圖表本身還搶眼）；
    # 高對比主題仍用文字色，框線要清楚
    t["color.frame"] = t["color.text"] if high else t["color.border"]

    # ── 玻璃（半透明疊在漸層背景上）────────────────────
    # 文字色在 bg／card 上已通過對比度；填色是白（淺色）或亮灰（深色）的半透明層，
    # 疊上去之後亮度落在 bg 與 card 之間，所以不會比已檢查過的組合更差。
    if flat:
        # 平面主題把「玻璃」換成不透明的色：和面板底色相同，滑過時換成稍深（淺）或稍亮（深）
        t["glass.fill"] = t["color.card"]
        t["glass.fill-strong"] = t["color.surface-raised"]
        t["glass.hover"] = _neutral((0.90 if high else 0.94) if light else 0.24, hue)
        t["glass.border"] = t["color.border"]
        t["glass.edge"] = t["color.border-strong"]
    elif light:
        t["glass.fill"] = "rgba(255, 255, 255, 58%)"
        t["glass.fill-strong"] = "rgba(255, 255, 255, 78%)"
        t["glass.hover"] = "rgba(255, 255, 255, 90%)"
        t["glass.border"] = "rgba(255, 255, 255, 85%)"
        t["glass.edge"] = "rgba(30, 40, 70, 12%)"
    else:
        t["glass.fill"] = "rgba(255, 255, 255, 5%)"
        t["glass.fill-strong"] = "rgba(255, 255, 255, 9%)"
        t["glass.hover"] = "rgba(255, 255, 255, 16%)"
        t["glass.border"] = "rgba(255, 255, 255, 11%)"
        t["glass.edge"] = "rgba(0, 0, 0, 35%)"

    # ── 強調色 ────────────────────────────────────────
    accent_fill = _accent_background(accent, light=light, high=high)
    on_accent = ("#ffffff" if light else "#000000") if high else readable_on(accent_fill)
    t["color.accent"] = accent_fill
    t["color.on-accent"] = on_accent
    t["color.accent-text"] = ensure_contrast((accent_l, accent_c, hue), backgrounds, text_min)
    container_l = 0.92 if light else (0.25 if high else 0.32)
    container = oklch_to_hex((container_l, min(accent_c, 0.07), hue))
    t["color.accent-container"] = container
    t["color.on-accent-container"] = ensure_contrast(
        (0.25 if light else 0.92, min(accent_c, 0.08), hue), [container], text_min
    )
    t["color.focus-ring"] = ensure_contrast(
        (accent_l, max(accent_c, 0.1), hue), [t["color.card"], t["color.bg"]], non_text_min
    )

    # ── 狀態色（色相固定）─────────────────────────────
    for name, h in (("success", 150.0), ("warning", 75.0), ("error", 25.0)):
        base = (0.55 if light else 0.78, 0.15, h)
        t[f"color.{name}"] = ensure_contrast(base, [t["color.bg"], t["color.card"]], text_min)
        # 填滿狀態色的按鈕上的圖示／文字。高對比固定用純白／純黑，才保證 7:1
        t[f"color.on-{name}"] = (
            ("#ffffff" if light else "#000000") if high else readable_on(t[f"color.{name}"])
        )

    # ── 閘類別色 ──────────────────────────────────────
    custom_colors = gate_colors or {}
    for name, h in GATE_HUES.items():
        if name in custom_colors:
            base_color = hex_to_oklch(custom_colors[name])
        else:
            base_color = ((0.68 if light else 0.76), 0.0 if name == "measure" else 0.13, h)
        # 高對比一律黑字（填色提亮到 7:1）；標準主題由 _gate_set 挑黑或白
        parts = _gate_set(base_color, text_min, on="#000000" if high else None)
        t[f"gate.{name}"] = parts[""]
        t[f"gate.{name}.hi"] = parts[".hi"]
        t[f"gate.{name}.lo"] = parts[".lo"]
        t[f"gate.{name}.on"] = parts["on"]

    # 資料色保留各主題的初始配色；使用者改強調色或閘色，圖例和歷次結果仍然能對上。
    t["chart.ideal"] = _accent_background("#0066cc", light=light, high=high)
    for slot, gate in (("noisy", "multi"), ("mitigated", "phase"), ("reference", "rotation")):
        base_color = (0.68 if light else 0.76, 0.13, GATE_HUES[gate])
        t[f"chart.{slot}"] = _gate_set(base_color, text_min, on="#000000" if high else None)[""]

    # ── 字型 ──────────────────────────────────────────
    t["font.ui"] = font_ui
    t["font.mono"] = font_mono
    t["font.ui.prefer"] = ""  # 主題想用的字型候選清單（「A, B」），有裝才用；空字串 = 不指定
    t["font.sans"] = font_ui  # 實際用的無襯線字（主題偏好的字型有裝就用它；視窗層填入）
    t["font.figures"] = font_ui  # 會變動的數字用的字型（要等寬；視窗層填入）
    t["font.headline.prefer"] = (
        ""  # 大標題（標題、小標、大數字）用的 Display 版字型候選；空字串 = 同內文襯線字
    )
    t["font.headline"] = font_ui  # 實際用的大標題字型（視窗層填入）
    t["font.cjk.prefer"] = (
        ""  # 中文字（介面）的候選；英文字型沒有中文時由它補。空字串 = 用外觀設定的字型
    )
    t["font.cjk.serif.prefer"] = ""  # 中文字（內文與標題）的襯線候選
    t["font.cjk"] = font_ui  # 實際用的中文介面字型（視窗層填入）
    t["font.cjk.serif"] = font_ui  # 實際用的中文襯線字型（視窗層填入）
    t["font.mono.prefer"] = ""  # 主題想用的等寬字型候選；有裝才用，空字串 = 照外觀設定
    t["font.display.prefer"] = ""  # 標題用的字型候選（襯線體）；空字串 = 和內文同一個字型
    t["font.display"] = font_ui  # 實際用的標題字型：視窗層依 prefer 挑有裝的，沒有就用內文字型
    t["font.tracking"] = 0.0  # 字距（像素），負數收緊
    t["icon.chevron-down"] = (
        ""  # 下拉選單的小箭頭圖檔路徑；由視窗層（gui/theme/engine.py）畫好後填入
    )
    t["icon.chevron-down-disabled"] = ""  # 停用時的小箭頭（停用文字色）；同樣由視窗層填入
    # 圖例與一般勾選框不能共用同一個圖案：強調色與資料色可能明暗相反。
    for key in (
        "icon.check",
        "icon.check-ideal",
        "icon.check-noisy",
        "icon.check-mitigated",
        "icon.check-disabled",
    ):
        t[key] = ""
    # 輸入框右邊的鎖頭（唯讀）、驚嘆號（不合法；數字框滑過或有焦點時另一張，畫在小膠囊左邊），
    # 數字框小膠囊裡的上下箭頭；同樣由視窗層畫好後填入
    for key in (
        "icon.lock",
        "icon.alert",
        "icon.alert-stepper",
        "icon.stepper-up",
        "icon.stepper-down",
        # 行內提示的圖示（五種語氣各一張，顏色是 notice.<語氣>.icon）
        *(f"icon.notice-{tone}" for tone in NOTICE_TONES),
    ):
        t[key] = ""
    t["notice.icon-size"] = round(font_size * 1.15)  # 行內提示的圖示邊長（預設字級 14 時是 16）
    t["font.size.base"] = font_size
    for step, power in (("xs", -2), ("sm", -1), ("base", 0), ("lg", 1), ("xl", 2), ("2xl", 3)):
        t[f"font.size.{step}"] = round(font_size * 1.125**power)

    # ── 圓角 ──────────────────────────────────────────
    t["radius.xs"] = round(radius * 0.3)  # 勾選框等很小的元件（預設 16 時是 5）
    t["radius.sm"] = round(radius * 0.4)
    t["radius.md"] = round(radius * 0.7)
    t["radius.lg"] = radius
    t["radius.xl"] = round(radius * 1.4)
    # 「膠囊」：Qt 的 QSS 不會把過大的圓角夾到高度一半（會直接變方形），所以不能用 999。
    # 控制項用 min-height 固定在 28 px 以上，圓角取 14～20 就是完整的半圓端。
    # 分頁只有約 24 px 高；Qt 的圓角超過高度一半會退回方角，所以分頁圓角最多 10
    t["radius.tab"] = round(radius * 0.625)  # 預設 16 → 10；手動調大仍對頁籤有效
    t["radius.pill"] = min(max(round(radius * 0.9), 0), 20) if radius > 0 else 0

    # ── 間距（4 px 格線 × 密度）─────────────────────
    factor = DENSITY_FACTOR.get(density, 1.0)
    for i in range(1, 9):
        t[f"space.{i}"] = round(4 * i * factor)
    for i in SPACE_FRACTIONS:
        t[f"space.{i}"] = round(4 * i * factor)
    t["density"] = density

    # ── 動態 ──────────────────────────────────────────
    t["slider.thumb"] = ("#104aaa" if high else "#397dea") if light else "#64a5ff"
    t["slider.thumb-glow"] = "#2e79ee" if light else "#428cf5"
    t["motion"] = motion
    t["motion.fast"], t["motion.normal"] = MOTION_MS.get(motion, MOTION_MS["on"])

    if overrides:
        t.update(overrides)
    # 由最終填色選黑或白，避免使用者改資料色、圓鈕色後，看不到勾或逐步檢視的基準圈。
    for key in ("chart.ideal", "chart.noisy", "chart.mitigated", "slider.thumb"):
        if f"{key}.on" not in t:
            try:
                t[f"{key}.on"] = readable_on(str(t[key]))
            except ValueError:  # 片段提供命名色或非十六進位值時，不要讓整個主題套用失敗
                t[f"{key}.on"] = t["color.text"]
    # 按下的底色依「最後的」權杖推出來：主題與使用者片段可能改了 glass.hover 或強調色，
    # 推出來的才會跟著變。主題或片段自己指定了就用它的
    if "glass.pressed" not in t:
        t["glass.pressed"] = _pressed_fill(t)
    if "color.accent-pressed" not in t:
        t["color.accent-pressed"] = _accent_pressed(t)
    # 停用字依「最後的」底色調到讀得到（片段可能改了 glass.hover）。主題或片段自己指定了就用它的
    # （內建品牌主題的值是照同一個規則算好寫進檔案的，測試會驗）
    if "color.text-disabled" not in (overrides or {}):
        t["color.text-disabled"] = _readable_disabled(t, disabled_minimum(mode, contrast))
    _notice_tokens(t, overrides or {}, text_min=text_min, non_text_min=non_text_min)
    # 方形內容放進圓角框時要往內縮多少：圓弧在 45° 離邊 r × (1 − cos45°) ≈ 0.29 r，縮進這麼多，
    # 內容的方角就剛好不超出圓弧。依「最後的」圓角算（主題與使用者片段可能改了 radius.*），
    # 所以換主題、改圓角時表格與文字框的內縮會一起變，不用一個一個元件去調
    t["inset.lg"] = math.ceil(float(t["radius.lg"]) * 0.3)
    t["inset.md"] = math.ceil(float(t["radius.md"]) * 0.3)
    _input_tokens(t, high=high, non_text_min=non_text_min)
    _metric_tokens(t)
    return t
