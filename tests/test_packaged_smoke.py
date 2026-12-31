"""打包版（dist\\QircuitStudio\\QircuitStudio.exe）的冒煙測試。

沒打包過就整個跳過（一般的 pytest 不會被拖慢）。打包後執行：

    .venv\\Scripts\\python.exe -m pytest -m packaged -v

重點是「環境盡量乾淨」：PATH 拿掉所有 Python，PYTHON* 環境變數清掉，工作資料夾放在別處。
這只能近似「沒有安裝 Python 的電腦」，不能取代真的拿到另一台電腦上測；那一步要人來做。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "dist" / "QircuitStudio"
EXE = APP / "QircuitStudio.exe"

pytestmark = [
    pytest.mark.packaged,
    pytest.mark.slow,
    pytest.mark.skipif(not EXE.is_file(), reason="還沒打包（先執行 tools\\build_exe.py）"),
]


def _scrubbed_env() -> dict[str, str]:
    """沒有 Python 的環境：PATH 只留 Windows 系統資料夾。"""
    system = os.environ.get("SYSTEMROOT", r"C:\Windows")
    return {
        "SYSTEMROOT": system,
        "PATH": rf"{system}\System32;{system}",
        "TEMP": os.environ.get("TEMP", ""),
        "TMP": os.environ.get("TMP", ""),
        "USERPROFILE": os.environ.get("USERPROFILE", ""),
        "APPDATA": os.environ.get("APPDATA", ""),
        "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", ""),
    }


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> dict:
    out = tmp_path_factory.mktemp("packaged") / "report.json"
    # 使用者可能正在用這份 exe：dist\QircuitStudio\data 是他的設定，測試不能假設它不存在、更不能刪它
    data_existed_before = (APP / "data").exists()
    done = subprocess.run(
        [str(EXE), "--smoke", "--smoke-out", str(out)],
        cwd=str(tmp_path_factory.getbasetemp()),  # 工作資料夾不是程式資料夾
        env=_scrubbed_env(),
        timeout=900,
    )
    assert out.is_file(), "打包版沒有產生結果檔：可能一開始就當掉了"
    result = json.loads(out.read_text(encoding="utf-8"))
    assert done.returncode == 0, (done.returncode, result.get("failed"))
    result["_data_existed_before"] = data_existed_before
    return result


def test_runs_frozen_without_python(report: dict) -> None:
    assert report["frozen"] is True
    assert Path(report["executable"]).resolve() == EXE.resolve()


def test_every_check_passes(report: dict) -> None:
    failed = {c["name"]: c["detail"] for c in report["checks"] if not c["ok"]}
    assert not failed, failed
    formats = next(c["detail"] for c in report["checks"] if c["name"] == "圖片匯出格式")
    assert "LaTeX" in formats
    assert report["ok"] is True
    assert [c["name"] for c in report["checks"]][:2] == ["版本", "啟動與引擎載入"]
    detail = next(c["detail"] for c in report["checks"] if c["name"] == "主視窗與面板")
    assert all(step in detail for step in ("Bell", ".qcs 第 8／9 版", "MPS", "PNG"))
    assert "機率與計數長條圖" in detail
    assert "執行紀錄與腳本" in detail


def test_plugins_and_docs_are_beside_the_exe() -> None:
    assert (APP / "plugins" / "ibm_quantum" / "plugin.toml").is_file()
    assert (APP / "plugins" / "examples" / "hello" / "plugin.toml").is_file()
    assert (APP / "docs").is_dir()
    for name in ("LICENSE", "CITATION.cff"):
        assert (APP / name).read_bytes() == (ROOT / name).read_bytes()
    assert not list((APP / "plugins").rglob("__pycache__"))


def test_release_notes_are_bundled_with_both_translations() -> None:
    files = list(APP.rglob("whats_new.json"))
    assert len(files) == 1
    notes = json.loads(files[0].read_text(encoding="utf-8"))
    source = ROOT / "qcs" / "app" / "whats_new.json"
    assert notes == json.loads(source.read_text(encoding="utf-8"))
    assert notes and all(
        note[lang].get("new") or note[lang].get("fixed")
        for note in notes
        for lang in ("zh_TW", "en")
    )


@pytest.mark.parametrize(
    "name",
    [
        "README.md",
        "CHANGELOG.md",
        *(p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "docs").rglob("*.md"))),
    ],
)
def test_portable_docs_have_no_broken_local_links(name: str) -> None:
    page = APP / name
    assert page.is_file()
    links = re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8"))
    local = [
        unquote(link) for link in links if "://" not in link and not link.startswith("mailto:")
    ]
    if name in {"README.md", "docs/ROADMAP.md"}:
        assert local
    for link in local:
        target = (page.parent / link).resolve()
        assert target.is_relative_to(APP.resolve()) and target.exists(), link


def test_smoke_did_not_create_data_folder_beside_exe(report: dict) -> None:
    """冒煙測試用暫存資料夾；不能在安裝資料夾裡留下 data\\（那會是使用者真正的設定）。
    只在測試前本來就沒有 data\\ 時才檢查：有的話是使用者自己在用，不是這個測試造成的。"""
    if report["_data_existed_before"]:
        pytest.skip("dist 裡已經有使用者的 data\\（正在使用中），無法判斷是不是冒煙測試建立的")
    assert not (APP / "data").exists()
