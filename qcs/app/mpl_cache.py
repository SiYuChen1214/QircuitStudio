"""打包版的 matplotlib 快取資料夾（字型清單）。

為什麼需要：matplotlib 第一次載入時要掃描系統所有字型（這台機器約 700 個檔案）建一份字型清單，
存在「設定資料夾」裡，之後都讀這份快取。PyInstaller 的執行期掛鉤（`pyi_rth_mplconfig`）卻**每次啟動都把
設定資料夾指到一個全新的暫存資料夾，結束時刪掉**——那是為了「單一檔案（onefile）」模式（每次解壓到不同
位置，快取裡的路徑會指到已經刪除的地方）。我們用的是資料夾版（onedir），路徑固定，這個保護反而讓
**每次啟動都重新掃描一遍字型**：實測 exe 日誌每次都有 `generated new fontManager`，
暖機時多花約 1～3 秒，磁碟快取是冷的（剛開機、剛重新打包）時可以到十幾秒。開發版（用 python 跑）
沿用 `%LOCALAPPDATA%\\matplotlib`，沒有這個問題。

做法：打包版把 `MPLCONFIGDIR` 指到 `data\\cache\\matplotlib`（可攜模式：跟著資料夾走）。
**整個資料夾搬到別的位置時快取要作廢**：快取裡記著 matplotlib 自己附的字型（在 `_internal\\` 底下）的絕對路徑，
搬家之後那些路徑不存在，會丟 `Could not open facefile`。所以旁邊放一個記錄「建在哪裡」的標記檔，
位置不一樣就整個丟掉重建（只丟這個快取資料夾，不碰 data\\ 的其他東西）。
"""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import MutableMapping
from pathlib import Path

from qcs.app.paths import AppPaths, program_dir

log = logging.getLogger(__name__)

MARKER = "location.txt"


def prepare_matplotlib_cache(
    paths: AppPaths,
    *,
    frozen: bool,
    environ: MutableMapping[str, str] | None = None,
    install_dir: Path | None = None,
) -> Path | None:
    """打包版：準備好持久的 matplotlib 快取資料夾並設定 `MPLCONFIGDIR`，回傳資料夾。

    一定要在 matplotlib 第一次被匯入**之前**呼叫（它在匯入時就讀字型快取）。
    沒打包（開發版）、或資料夾建不起來（沒有寫入權限…）就什麼都不做、回傳 None：
    退回 PyInstaller 的暫存資料夾，只是啟動慢一點，不能因此打不開。
    """
    if not frozen:
        return None
    env = os.environ if environ is None else environ
    folder = paths.matplotlib_cache_dir
    here = str((install_dir or program_dir()).resolve())
    marker = folder / MARKER
    try:
        if folder.exists():
            try:
                same_place = marker.read_text(encoding="utf-8") == here
            except OSError:
                same_place = False
            if not same_place:
                shutil.rmtree(folder)  # 搬過家：裡面記的字型路徑已經失效
        folder.mkdir(parents=True, exist_ok=True)
        marker.write_text(here, encoding="utf-8")
    except OSError:
        log.warning(
            "matplotlib 快取資料夾不能用，這次每次啟動都會重掃字型：%s", folder, exc_info=True
        )
        return None
    env["MPLCONFIGDIR"] = str(folder)  # 蓋掉 PyInstaller 掛鉤剛設的暫存資料夾
    return folder
