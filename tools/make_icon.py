r"""用向量（SVG）畫出應用程式圖示，產生 qcs\gui\assets\qircuit.png、qircuit.ico 與 tools\icon.svg。

用法（在專案資料夾）：

    .venv\Scripts\python.exe tools\make_icon.py            # 產生檔案
    .venv\Scripts\python.exe tools\make_icon.py --preview 預覽.png   # 另外輸出各尺寸的預覽圖

設計：深紫色圓角方塊（上亮下暗的漸層、一圈很淡的亮邊，深色桌面上輪廓才不會消失）、
紫色的 Q，Q 裡面是 Bell 態電路：q0 做 H，再用 q0 控制、q1 為目標的 CNOT（和作業與「Bell 範本」一致）。

為什麼分兩種版本：電路裡的 H 方塊、細線與 ⊕，縮到 48 px 以下就糊成一團（實際放大看過，
32、48 px 放電路比只放 Q 還難看）。所以
- full（≥ 64 px）：Q＋H＋CNOT
- mini（≤ 48 px）：只有 Q（環畫粗一點）
每個尺寸直接用向量在那個大小渲染（比從大圖縮小清楚），.ico 裡每個尺寸放各自的那一張。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "qcs" / "gui" / "assets"
SVG_PATH = ROOT / "tools" / "icon.svg"
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
PNG_SIZE = 512

# 畫布 1024×1024
CX, CY = 512, 496  # Q 環的圓心（稍微往上，因為尾巴往右下拉長，整體視覺重心才會在中間）
LAVENDER = "#e6dcff"  # 電路的線與閘：淡薰衣草色（純白在紫色旁邊太刺眼）


def variant_for(size: int) -> str:
    return "full" if size >= 64 else "mini"


def build_svg(variant: str = "full") -> str:
    ring_w = 124 if variant == "mini" else 100  # 環的粗細
    r = 300  # 環的中心線半徑
    wire_w = 22
    y0, y1 = CY - 92, CY + 68  # 上下兩條線的高度（整體比圓心高一點點，右下角要留給 Q 的尾巴）
    xl, xr = CX - 260, CX + 260  # 線一直畫到環裡面（環畫在上面，蓋住線頭）

    parts: list[str] = []
    add = parts.append
    add(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">'
    )
    add(
        "<defs>"
        '<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#2a2257"/><stop offset="1" stop-color="#110e26"/>'
        "</linearGradient>"
        '<linearGradient id="q" gradientUnits="userSpaceOnUse" x1="250" y1="180" x2="800" y2="840">'
        '<stop offset="0" stop-color="#cdb0ff"/><stop offset="1" stop-color="#8d5cf6"/>'
        "</linearGradient>"
        "</defs>"
    )
    # 底：圓角方塊＋淡亮邊（邊框畫在裡面一點，才不會被圖示邊緣切掉）
    add('<rect x="16" y="16" width="992" height="992" rx="228" fill="url(#bg)"/>')
    add(
        '<rect x="22" y="22" width="980" height="980" rx="222" fill="none" '
        'stroke="#ffffff" stroke-opacity="0.13" stroke-width="6"/>'
    )

    if variant != "mini":
        stroke = f'stroke="{LAVENDER}" stroke-width="{wire_w}" stroke-linecap="round" fill="none"'
        hx, hw = CX - 104, 124  # H 方塊的中心 x 與邊長
        # 上面那條線在 H 方塊的位置斷開（方塊是空心的，不能讓線穿過去）
        add(f'<path d="M{xl} {y0} H{hx - hw / 2}" {stroke}/>')
        add(f'<path d="M{hx + hw / 2} {y0} H{xr}" {stroke}/>')
        add(
            f'<rect x="{hx - hw / 2}" y="{y0 - hw / 2}" width="{hw}" height="{hw}" rx="22" '
            f'stroke="{LAVENDER}" stroke-width="16" fill="none"/>'
        )
        k = 27  # H 字的半寬與半高（畫成線段，不依賴字型）
        add(
            f'<path d="M{hx - k} {y0 - 34} V{y0 + 34} M{hx + k} {y0 - 34} V{y0 + 34} '
            f'M{hx - k} {y0} H{hx + k}" stroke="{LAVENDER}" stroke-width="15" '
            'stroke-linecap="round" fill="none"/>'
        )
        add(f'<path d="M{xl} {y1} H{xr}" {stroke}/>')
        # CNOT：q0 上的控制點、q1 上的 ⊕、中間一條垂直線
        nx = CX + 80
        dot, tr, tw = 26, 50, 17  # 控制點半徑、⊕ 的半徑與線寬
        add(f'<path d="M{nx} {y0} V{y1}" {stroke}/>')
        add(f'<circle cx="{nx}" cy="{y0}" r="{dot}" fill="{LAVENDER}"/>')
        add(
            f'<circle cx="{nx}" cy="{y1}" r="{tr}" fill="none" stroke="{LAVENDER}" stroke-width="{tw}"/>'
            f'<path d="M{nx - tr} {y1} H{nx + tr}" stroke="{LAVENDER}" stroke-width="{tw}"/>'
        )

    # Q：環＋尾巴。尾巴是和環差不多寬的斜向粗線，起點稍微伸進環的內側（像 Q 的筆畫穿過環），
    # 往右下穿出去。起點只在色帶裡的話，看起來會像放大鏡的握把
    tail_w = ring_w * 0.9
    s = 0.70710678
    d0, d1 = r - ring_w * 0.78, r + 128  # 尾巴起點與終點離圓心的距離（圓頭會再多出半個線寬）
    start = (CX + d0 * s, CY + d0 * s)
    end = (CX + d1 * s, CY + d1 * s)
    add(
        f'<circle cx="{CX}" cy="{CY}" r="{r}" fill="none" stroke="url(#q)" stroke-width="{ring_w}"/>'
    )
    add(
        f'<path d="M{start[0]:.1f} {start[1]:.1f} L{end[0]:.1f} {end[1]:.1f}" stroke="url(#q)" '
        f'stroke-width="{tail_w:.1f}" stroke-linecap="round" fill="none"/>'
    )
    add("</svg>")
    return "".join(parts)


def render(svg: str, size: int) -> Image.Image:
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    image = QImage(size, size, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHints(
        QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
    )
    renderer.render(painter)
    painter.end()
    data = bytes(image.constBits())
    return Image.frombuffer(
        "RGBA", (size, size), data, "raw", "RGBA", image.bytesPerLine(), 1
    ).copy()


def render_variant_for(size: int) -> Image.Image:
    return render(build_svg(variant_for(size)), size)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--preview", type=Path, help="另外輸出各尺寸、各種底色的預覽圖")
    args = parser.parse_args()
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SVG_PATH.write_text(build_svg("full"), encoding="utf-8")
    render_variant_for(PNG_SIZE).save(OUT_DIR / "qircuit.png", optimize=True)
    frames = {size: render_variant_for(size) for size in ICO_SIZES}
    largest = frames[max(ICO_SIZES)]
    others = [frames[s] for s in ICO_SIZES if s != max(ICO_SIZES)]
    largest.save(
        OUT_DIR / "qircuit.ico",
        format="ICO",
        sizes=[(s, s) for s in ICO_SIZES],
        append_images=others,
    )
    print(f"完成：{SVG_PATH}、{OUT_DIR / 'qircuit.png'}、{OUT_DIR / 'qircuit.ico'}")

    if args.preview:
        make_preview(args.preview, frames)


def make_preview(path: Path, frames: dict[int, Image.Image]) -> None:
    backgrounds = [(255, 255, 255), (205, 205, 205), (32, 32, 32)]
    big = render_variant_for(512)
    sheet = Image.new("RGB", (3 * 330 + 10, 330 + 150), (255, 255, 255))
    for i, bg in enumerate(backgrounds):
        tile = Image.new("RGBA", (320, 320), (*bg, 255))
        tile.alpha_composite(big.resize((300, 300), Image.Resampling.LANCZOS), (10, 10))
        sheet.paste(tile.convert("RGB"), (10 + i * 330, 10))
    x = 10
    for size in ICO_SIZES:
        for bg in (backgrounds[0], backgrounds[2]):
            tile = Image.new("RGBA", (size, size), (*bg, 255))
            tile.alpha_composite(frames[size])
            sheet.paste(tile.convert("RGB"), (x, 345))
            x += size + 6
        # 放大 3 倍看小尺寸的像素細節
    x = 10
    for size in (16, 20, 24, 32, 48):
        tile = Image.new("RGBA", (size, size), (*backgrounds[2], 255))
        tile.alpha_composite(frames[size])
        sheet.paste(
            tile.convert("RGB").resize((size * 3, size * 3), Image.Resampling.NEAREST), (x, 420)
        )
        x += size * 3 + 8
    sheet.save(path)
    print(f"預覽：{path}")


if __name__ == "__main__":
    main()
