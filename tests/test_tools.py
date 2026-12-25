"""tools/ 的腳本平常不會被測試執行到，設定或命令改名時容易漏改，等到要重拍截圖才發現。

這裡只比對腳本裡直接寫出來的代號，不開視窗。畫面對不對仍要執行工具、人工檢查。
"""

from __future__ import annotations

import ast
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

from qcs.app.context import AppContext
from qcs.app.paths import AppPaths

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def _ids_passed_to(*methods: str) -> Iterator[tuple[str, str]]:
    """呼叫這些方法時，寫成字串的第一個引數（字典就看每個鍵）：（代號, 檔名:行號）。"""
    for path in sorted(TOOLS.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            if not ast.unparse(node.func).endswith(methods):
                continue
            first = node.args[0]
            for arg in first.keys if isinstance(first, ast.Dict) else [first]:
                if isinstance(arg, ast.Constant):
                    yield arg.value, f"{path.name}:{node.lineno}"


def test_tools_only_use_registered_settings(ctx: AppContext) -> None:
    used = list(_ids_passed_to(".settings.get", ".settings.set", ".settings.set_many"))
    assert used  # 一個都沒掃到，代表掃描方式過時了，不能當成通過
    unknown = [f"{where} {key}" for key, where in used if key not in ctx.settings.specs]
    assert not unknown, unknown


def test_tools_only_use_registered_commands(paths: AppPaths) -> None:
    """命令不存在時 run_command 只回傳 False，工具會少做一步卻不報錯。"""
    from qcs.gui.app import build_context

    ctx, _host = build_context(paths, gui=True)
    used = list(_ids_passed_to(".run_command"))
    assert used
    unknown = [f"{where} {command}" for command, where in used if command not in ctx.commands]
    assert not unknown, unknown


def test_screenshot_tool_finds_the_project_when_run_directly() -> None:
    """照說明執行 python tools/screenshot.py 時，Python 只會到 tools/ 找模組。

    -I 讓目前資料夾與 PYTHONPATH 都不算數；run_path 只載入腳本，不會真的截圖。
    """
    code = f"import runpy; runpy.run_path({str(TOOLS / 'screenshot.py')!r})"
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
