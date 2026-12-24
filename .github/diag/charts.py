"""暫時的：圖表文字在 100% 縮放時，各種 hinting 設定的清晰度。看完就移除，不併入 main。"""

import base64
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from matplotlib import font_manager as fm  # noqa: E402
from matplotlib import pyplot as plt  # noqa: E402
from PIL import Image  # noqa: E402

TEXT = (
    "Z 基底測量 · 4,096 次取樣 · 總變差距離 14.1%",
    "機率 計數 理想 含雜訊 0.125 750 1,000 00 01 10 11",
)
for family in ("Microsoft JhengHei", "Noto Sans TC", "Consolas"):
    try:
        print("字型", family, fm.findfont(family, fallback_to_default=False))
    except ValueError:
        print("沒有", family)
        continue
    parts = []
    for hint in ("no_hinting", "default", "force_autohint"):
        for dpr in (1.0, 1.25, 1.75):
            with plt.rc_context({"font.family": family, "text.hinting": hint}):
                fig = plt.figure(figsize=(4.2, 0.62), dpi=100 * dpr)
                fig.patch.set_facecolor("#f5f5f7")
                fig.text(0.02, 0.6, TEXT[0], fontsize=9, color="#3a3a3c")
                fig.text(0.02, 0.15, TEXT[1], fontsize=8.5, color="#3a3a3c")
                fig.canvas.draw()
                pixels = np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()
                plt.close(fig)
            grey = pixels.astype(float).mean(axis=2)
            ink = np.abs(grey - np.median(grey))
            steep = np.abs(np.diff(ink, axis=0)).sum() / ink.sum() * dpr
            print("清晰度", family, hint, dpr, f"{steep:.2f}")
            if dpr == 1.0:
                parts.append(Image.fromarray(pixels))
    sheet = Image.new("RGB", (parts[0].width, sum(p.height + 2 for p in parts)), "red")
    for i, part in enumerate(parts):
        sheet.paste(part, (0, i * (part.height + 2)))
    name = "chart-" + family.split()[-1].lower()
    path = Path(name + ".png")
    sheet.save(path)
    text = base64.b64encode(path.read_bytes()).decode()
    for i in range(0, len(text), 3000):
        print(f"@@IMG {name} {i // 3000} {text[i : i + 3000]}")
