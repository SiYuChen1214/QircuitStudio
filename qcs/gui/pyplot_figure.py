"""關掉 Qiskit 透過 pyplot 開出來的圖。"""

from __future__ import annotations

from typing import Any


def close_figure(fig: Any) -> None:
    """`plt.close` 只把圖背後的 Qt 視窗藏起來，不會刪掉：每畫一次就多一個，記憶體一直漲。

    不改成自己開 Figure 再傳 `ax` 給 Qiskit：那條路徑依座標軸大小另外縮放字級和線寬，圖會變樣。
    """
    import matplotlib.pyplot as plt
    from matplotlib._pylab_helpers import Gcf

    # 不能用 fig.canvas.manager：匯出存檔時會換掉 canvas，要向 pyplot 的登記表查原本那一個
    manager = Gcf.figs.get(fig.number)
    window = getattr(manager, "window", None)  # 非 Qt 後端沒有視窗
    plt.close(fig)
    if window is not None:
        window.deleteLater()
