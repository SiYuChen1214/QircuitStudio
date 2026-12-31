r"""把 Qircuit Studio 打包成 dist\QircuitStudio\QircuitStudio.exe（資料夾版）。

用法（在專案資料夾）：

    .venv\Scripts\python.exe tools\build_exe.py            # 打包
    .venv\Scripts\python.exe tools\build_exe.py --smoke    # 打包後立刻跑冒煙測試

做了三件事：
1. 執行 PyInstaller（設定在 tools\qircuit.spec），輸出到 dist\QircuitStudio\。
2. 把 plugins\ 與 docs\ 複製到 exe 旁邊。外掛要讓使用者看得到、能加；程式找內建外掛的位置
   就是 exe 旁邊的 plugins\（見 qcs/app/paths.py 的 program_dir）。
3. 印出資料夾大小。

設定資料會放在 exe 旁邊的 data\（可攜模式），所以整個 dist\QircuitStudio\ 資料夾複製到別台電腦就能用。
"""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
APP = DIST / "QircuitStudio"
EXE = APP / "QircuitStudio.exe"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc")
SIDE_FOLDERS = ("plugins", "docs")
SIDE_FILES = ("README.md", "CHANGELOG.md", "LICENSE", "CITATION.cff")
# 打包前先把 data\ 搬到這裡：放在 dist\ 底下、但不在 dist\QircuitStudio 裡面。
# 不能放 build\：PyInstaller 的 --clean 會清空整個 build\
DATA_BACKUP = DIST / "_keep_data"


def source_ref() -> str:
    """可攜版的原始碼連結指向建置時的版本。從原始碼壓縮檔建置時改用主分支。"""
    if (ROOT / ".git").exists():
        try:
            ref = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, timeout=5
            ).strip()
        except (OSError, subprocess.SubprocessError):
            return "main"
        if re.fullmatch(r"[a-f0-9]{40}", ref):
            return ref
    return "main"


def stamp_commit(app: Path, ref: str) -> None:
    """非正式發佈的打包版記下 commit，執行紀錄才分得出來（見 qcs/build_info.py）。
    發佈流程設 QCS_OFFICIAL_BUILD=1，只顯示版本號；問不到 commit 時寫空的，一樣只顯示版本號。"""
    official = os.environ.get("QCS_OFFICIAL_BUILD") == "1"
    commit = "" if official or ref == "main" else ref[:7]
    folder = app / "_internal" / "qcs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "build_commit.txt").write_text(commit, encoding="utf-8")


def copy_side_files(app: Path) -> None:
    """放在 exe 旁邊的檔案：外掛、文件與授權。"""
    for name in SIDE_FOLDERS:
        target = app / name
        if target.exists():
            shutil.rmtree(target)  # 只刪建置產物（dist 底下），不碰專案的原始資料夾
        shutil.copytree(ROOT / name, target, ignore=IGNORE)
    for name in SIDE_FILES:
        shutil.copy2(ROOT / name, app / name)


def link_source_files(app: Path, ref: str) -> None:
    """只改打包副本。說明、截圖和授權保留相對路徑，未隨附的檔案連到 GitHub。"""
    base = f"https://github.com/SiYuChen1214/QircuitStudio/blob/{ref}/"

    def relink(folder: str, link: re.Match[str]) -> str:
        target = posixpath.normpath(posixpath.join(folder, link[1]))
        if re.split(r"[/#]", target, maxsplit=1)[0] in (*SIDE_FOLDERS, *SIDE_FILES):
            return link[0]
        return f"]({base}{target})"

    for page in (*app.glob("*.md"), *(app / "docs").rglob("*.md")):
        folder = page.parent.relative_to(app).as_posix()
        text = page.read_text(encoding="utf-8")
        # 只看相對路徑：同一頁的錨點、網址與 mailto: 不動
        linked = re.sub(r"\]\((?!#|[a-z]+:)([^)\s]+)\)", partial(relink, folder), text)
        if linked != text:
            page.write_text(linked, encoding="utf-8")


def running_instances(exe: Path) -> list[int]:
    """正在執行的 QircuitStudio.exe（這個路徑的）行程編號。"""
    import psutil

    found = []
    try:
        target = exe.resolve()
    except OSError:
        return found
    for proc in psutil.process_iter(["exe"]):
        path = proc.info.get("exe")
        if path and Path(path).resolve() == target:
            found.append(proc.pid)
    return found


@contextmanager
def keep_user_data(app: Path, backup: Path) -> Iterator[None]:
    """打包會把整個 dist\\QircuitStudio 刪掉重建（PyInstaller 的 --noconfirm），而使用者的設定在
    裡面的 data\\（可攜模式）。所以打包前先搬走、打包後（不管成功或失敗）搬回來。

    上次打包半途當掉、備份還留著而 data\\ 又出現了：兩份都是使用者的東西，不能擅自挑一份蓋掉另一份，停下來說明。
    """
    data = app / "data"
    if backup.exists() and data.exists():
        raise SystemExit(f"{backup} 和 {data} 同時存在：請先自己確認要保留哪一份，再重新打包。")
    if data.is_dir():
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(data), str(backup))
    try:
        yield
    finally:
        if backup.exists():
            app.mkdir(parents=True, exist_ok=True)
            if data.exists():
                raise SystemExit(f"打包後 {data} 意外出現，使用者的設定留在 {backup}，請手動處理。")
            shutil.move(str(backup), str(data))


def folder_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def build() -> None:
    pids = running_instances(EXE)
    if pids:  # 程式還開著：打包會刪掉它正在用的檔案，而且 Windows 會因為檔案被佔用而半途失敗
        raise SystemExit(f"Qircuit Studio 還在執行（行程 {pids}）。請先關閉它，再重新打包。")
    with keep_user_data(APP, DATA_BACKUP):
        _build()


def _build() -> None:
    start = time.perf_counter()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(DIST),
            "--workpath",
            str(ROOT / "build"),
            str(ROOT / "tools" / "qircuit.spec"),
        ],
        cwd=ROOT,
        check=True,
    )
    copy_side_files(APP)
    ref = source_ref()
    link_source_files(APP, ref)
    stamp_commit(APP, ref)
    # 別台電腦用：放在 exe 旁邊，雙擊就能在桌面建立捷徑
    shutil.copy2(ROOT / "tools" / "建立捷徑_打包版.bat", APP / "建立桌面捷徑.bat")
    size = folder_size(APP) / 1024**3
    print(f"\n完成：{EXE}（資料夾 {size:.2f} GB，建置 {time.perf_counter() - start:.0f} 秒）")


def smoke() -> int:
    out = ROOT / "build" / "smoke_packaged.json"
    out.parent.mkdir(exist_ok=True)
    out.unlink(missing_ok=True)
    code = subprocess.run([str(EXE), "--smoke", "--smoke-out", str(out)], cwd=APP).returncode
    print(f"冒煙測試結果檔：{out}（結束代碼 {code}）")
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--smoke", action="store_true", help="打包後執行冒煙測試")
    parser.add_argument("--skip-build", action="store_true", help="只跑冒煙測試，不重新打包")
    args = parser.parse_args()
    if not args.skip_build:
        build()
    sys.exit(smoke() if args.smoke else 0)
