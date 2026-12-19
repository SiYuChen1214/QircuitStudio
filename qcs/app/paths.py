"""各種資料夾的位置（可攜模式，D6）。

設定都放在「程式資料夾旁的 data\\」，整個資料夾複製到別台電腦，設定也會跟著走。
如果程式被放在無法寫入的位置（例如 Program Files），退回 %APPDATA%\\QCircuitStudio。
其他程式一律向這裡要路徑，不要自己寫死。
"""

from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


def program_dir() -> Path:
    """程式所在的資料夾：開發時是專案根目錄；打包成 .exe 後是 .exe 所在資料夾。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def desktop_dir() -> Path | None:
    """使用者的桌面資料夾；找不到就回傳 None。

    Windows 問系統的「桌面」資料夾（桌面被 OneDrive 搬走時，路徑不是 ~\\Desktop，所以不能用猜的）；
    其他系統退回家目錄底下的 Desktop。
    """
    found: Path | None = None
    if sys.platform == "win32":
        try:
            import ctypes

            buffer = ctypes.create_unicode_buffer(260)
            # CSIDL_DESKTOPDIRECTORY = 0x10：桌面實際放檔案的資料夾
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buffer) == 0:
                found = Path(buffer.value)
        except (OSError, AttributeError):
            found = None
    if found is None:
        found = Path.home() / "Desktop"
    return found if found.is_dir() else None


def free_path(path: Path) -> Path:
    """檔案已經存在就在檔名後面加編號（numbers-2.csv），不要蓋掉使用者桌面上的檔案。"""
    if not path.exists():
        return path
    n = 2
    while (candidate := path.with_name(f"{path.stem}-{n}{path.suffix}")).exists():
        n += 1
    return candidate


def is_writable(directory: Path) -> bool:
    """實際建立再刪除一個檔案來測試。

    不用 os.access：它在 Windows 上不可靠（唯讀屬性、ACL 都可能騙過它）。
    """
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".write-test-{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


@dataclass(frozen=True)
class AppPaths:
    program: Path
    data: Path
    used_fallback: bool  # True 表示 data\ 不能寫入，改用了 %APPDATA%
    # 匯出檔案預設放的資料夾（桌面）。None 就用 output\：測試和找不到桌面的時候，才不會把檔案丟到真正的桌面
    export_base: Path | None = None
    # 路徑探測本身就會建立資料夾；等到 GUI 啟動後才查存在與否已經太晚。
    first_run: bool = field(default=False, compare=False)

    @property
    def settings_file(self) -> Path:
        return self.data / "settings.json"

    @property
    def keymap_file(self) -> Path:
        return self.data / "keymap.json"

    @property
    def recent_commands_file(self) -> Path:
        return self.data / "recent_commands.json"

    @property
    def recent_files_file(self) -> Path:
        return self.data / "recent_files.json"

    @property
    def plugin_state_file(self) -> Path:
        return self.data / "plugin-state.json"

    @property
    def workspaces_dir(self) -> Path:
        return self.data / "workspaces"

    @property
    def noise_profiles_dir(self) -> Path:
        return self.data / "noise_profiles"

    @property
    def themes_dir(self) -> Path:
        return self.data / "themes"

    @property
    def templates_dir(self) -> Path:
        return self.data / "templates"

    @property
    def snippets_dir(self) -> Path:
        return self.data / "snippets"

    @property
    def user_plugins_dir(self) -> Path:
        return self.data / "plugins"

    @property
    def logs_dir(self) -> Path:
        return self.data / "logs"

    @property
    def recovery_dir(self) -> Path:
        """自動儲存的復原檔（qcs.app.recovery）。"""
        return self.data / "recovery"

    @property
    def matplotlib_cache_dir(self) -> Path:
        """打包版的 matplotlib 字型快取（qcs.app.mpl_cache）。"""
        return self.data / "cache" / "matplotlib"

    @property
    def builtin_plugins_dir(self) -> Path:
        return self.program / "plugins"

    @property
    def output_dir(self) -> Path:
        return self.program / "output"

    @property
    def export_dir(self) -> Path:
        """所有「匯出」（QASM、LaTeX、圖片、CSV、設定檔、外掛的匯出格式…）存檔視窗預設的資料夾：
        使用者的桌面；找不到桌面時退回 output\\。"""
        return self.export_base or self.output_dir

    def ensure_dirs(self) -> None:
        for d in (self.data, self.workspaces_dir, self.logs_dir, self.user_plugins_dir):
            d.mkdir(parents=True, exist_ok=True)


def appdata_fallback_dir() -> Path:
    base = os.environ.get("APPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Roaming"
    return root / "QCircuitStudio"


def resolve_paths(
    program: Path | None = None,
    *,
    fallback: Path | None = None,
    writable: Callable[[Path], bool] = is_writable,  # 可注入，方便測試「不能寫入」的情況
) -> AppPaths:
    prog = program or program_dir()
    preferred = prog / "data"
    # 只有正式啟動（沒有指定程式資料夾）才用真正的桌面；指定了（測試）就用 output 資料夾
    desktop = desktop_dir() if program is None else None
    existed = preferred.exists()
    if writable(preferred):
        paths = AppPaths(
            prog, preferred, used_fallback=False, export_base=desktop, first_run=not existed
        )
    else:
        target = fallback or appdata_fallback_dir()
        paths = AppPaths(
            prog, target, used_fallback=True, export_base=desktop, first_run=not target.exists()
        )
    paths.ensure_dirs()
    return paths
