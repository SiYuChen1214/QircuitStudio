r"""發佈前把 changelog.d\ 的紀錄併進 CHANGELOG.md，並標上版本號。

用法（在專案資料夾）：

    .venv\Scripts\python.exe tools\changelog.py 1.0.4      # 併入，再刪掉小檔案
    .venv\Scripts\python.exe tools\changelog.py --check    # 還有沒併的就失敗（發佈流程會跑）

紀錄怎麼寫見 changelog.d\README.md。
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("### 新增", "### 修改", "### 修正")
HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2})（(.+)）$", re.MULTILINE)
# 上一次發佈的標題，例如「（v1.0.3）」。「（v1.0.3 就有的問題，未發佈）」不算
RELEASE = re.compile(r"^## \d{4}-\d{2}-\d{2}（v\d+\.\d+\.\d+(?!.*未發佈)", re.MULTILINE)


def waiting(root: Path) -> list[Path]:
    """還沒併進去的紀錄，由舊到新。"""
    return sorted(p for p in (root / "changelog.d").glob("*.md") if p.name != "README.md")


def read_entry(path: Path) -> tuple[str, str, str]:
    """（日期, 標題, 內文）。寫法不對就停下來，說明是哪個檔、該怎麼寫。"""
    first, _, body = path.read_text(encoding="utf-8").strip().partition("\n")
    heading = HEADING.fullmatch(first)
    if heading is None or not path.name.startswith(heading[1]):
        raise SystemExit(f"{path.name}：第一行要寫成「## 日期（標題）」，日期和檔名相同")
    if "未發佈" in heading[2]:
        raise SystemExit(f"{path.name}：標題不用寫「未發佈」，併入時會標上版本號")
    kinds = re.findall(r"^#{2,3} .+$", body, re.MULTILINE)
    if not kinds or not set(kinds) <= set(KINDS):
        raise SystemExit(f"{path.name}：一個檔案寫一筆，小標題只用「新增」「修改」「修正」")
    return heading[1], heading[2], body.strip()


def merge(root: Path, version: str) -> list[Path]:
    """把紀錄併進 CHANGELOG.md 並刪掉小檔案，回傳併了哪些。"""
    page = root / "CHANGELOG.md"
    text = page.read_text(encoding="utf-8")
    # 改用小檔案之前就寫在 CHANGELOG.md 的，標題還是「未發佈」
    last = RELEASE.search(text)
    end = last.start() if last else len(text)
    recent = re.sub(r"^(## .*)，未發佈", rf"\1，v{version}", text[:end], flags=re.MULTILINE)
    text = recent + text[end:]
    entries = waiting(root)
    for path in entries:  # 由舊到新，各自插在第一筆不比它新的前面，合起來就是由新到舊
        date, title, body = read_entry(path)
        older = [h.start() for h in HEADING.finditer(text) if h[1] <= date]
        if not older:
            raise SystemExit(f"{path.name}：日期比 CHANGELOG.md 的每一筆都早，年份是不是打錯了")
        entry = f"## {date}（{title}，v{version}）\n\n{body}\n\n"
        text = text[: older[0]] + entry + text[older[0] :]
    page.write_text(text, encoding="utf-8", newline="\n")
    for path in entries:
        path.unlink()
    return entries


def _version(text: str) -> str:
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", text):
        raise argparse.ArgumentTypeError("版本號要像 1.0.4")
    return text.removeprefix("v")


def main() -> None:
    parser = argparse.ArgumentParser(description="把 changelog.d 的紀錄併進 CHANGELOG.md")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("version", nargs="?", type=_version, help="這次發佈的版本，例如 1.0.4")
    group.add_argument("--check", action="store_true", help="還有沒併的紀錄就失敗")
    args = parser.parse_args()
    if args.check:
        if names := "、".join(p.name for p in waiting(ROOT)):
            raise SystemExit(f"還沒併進 CHANGELOG.md：{names}。先執行 tools/changelog.py <版本號>")
        return
    print(f"併入 {len(merge(ROOT, args.version))} 筆，標上 v{args.version}")


if __name__ == "__main__":
    main()
