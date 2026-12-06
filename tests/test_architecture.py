"""架構測試：qcs.core 與 qcs.app 絕對不能依賴 Qt（CONVENTIONS.md 架構鐵則 1）。"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = ("PySide6", "PySide2", "PyQt5", "PyQt6", "shiboken6", "PySide6QtAds")


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


@pytest.mark.parametrize("layer", ["core", "app"])
def test_layer_source_has_no_qt_imports(layer: str) -> None:
    offenders = []
    for py in (ROOT / "qcs" / layer).rglob("*.py"):
        for name in _imports(py):
            if name.split(".")[0] in FORBIDDEN:
                offenders.append(f"{py.relative_to(ROOT)}: import {name}")
    assert not offenders, "core/app 不可以 import Qt：\n" + "\n".join(offenders)


def test_layer_source_does_not_import_gui() -> None:
    """依賴方向只能是 gui → app → core，不能反過來。"""
    offenders = []
    for layer, banned in (("core", ("qcs.app", "qcs.gui")), ("app", ("qcs.gui",))):
        for py in (ROOT / "qcs" / layer).rglob("*.py"):
            for name in _imports(py):
                if any(name == b or name.startswith(b + ".") for b in banned):
                    offenders.append(f"{py.relative_to(ROOT)}: import {name}")
    assert not offenders, "\n".join(offenders)


def test_importing_core_and_app_does_not_load_qt(tmp_path: Path) -> None:
    """實際 import 一次，確認 Qt 沒有被（間接）載入。用新的行程，避免被其他測試污染。"""
    code = (
        f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"  # -I 會忽略 PYTHONPATH，所以手動加
        "import pkgutil, importlib, qcs.core, qcs.app\n"
        "for pkg in (qcs.core, qcs.app):\n"
        "    for m in pkgutil.walk_packages(pkg.__path__, pkg.__name__ + '.'):\n"
        "        importlib.import_module(m.name)\n"
        "bad = [n for n in sys.modules if n.split('.')[0] in %r]\n"
        "assert not bad, bad\n" % (FORBIDDEN,)
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],
        cwd=ROOT,
        env={
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "MPLCONFIGDIR": str(tmp_path),
            # 匯入 qiskit_aer 會用到暫存資料夾（dill）；清空環境變數後找不到可寫的資料夾會直接失敗
            "TEMP": str(tmp_path),
            "TMP": str(tmp_path),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
