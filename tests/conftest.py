"""共用的測試設定。

鐵則：**任何會碰設定、外掛、版面的測試，都要用暫存資料夾**，不可以寫到真正的 data 資料夾。
"""

from __future__ import annotations

import os
import zlib
from pathlib import Path

import pytest

# 測試行程也一樣：OpenBLAS 的每個執行緒在 Windows 上多提交約 0.17 GB（見 main.py）。要在 numpy 載入之前設定。
# 同樣記下這是預設值，測試裡開的工作行程才會和正式程式一樣用 1 個。
if "OPENBLAS_NUM_THREADS" not in os.environ:
    os.environ["OPENBLAS_NUM_THREADS"] = os.environ["QCS_OPENBLAS_DEFAULT"] = "2"

# 平行跑（pytest-xdist，CI 用 -n auto）時，每個行程用自己的暫存資料夾：
# 主題圖示快取在 %TEMP%\qcs-icons（qcs/gui/theme/engine.py），兩個行程同時寫同一張 PNG
# 可能讀到寫一半的檔案。沒有平行跑時不變。
if _worker := os.environ.get("PYTEST_XDIST_WORKER"):
    import tempfile

    _worker_tmp = Path(tempfile.gettempdir()) / f"qcs-pytest-{_worker}"
    _worker_tmp.mkdir(exist_ok=True)
    tempfile.tempdir = str(_worker_tmp)

from qcs.app.context import AppContext
from qcs.app.paths import AppPaths, resolve_paths


@pytest.fixture(autouse=True)
def reset_message_language():
    """錯誤訊息的語言是整個行程共用的（core.messages）。切到英文的測試結束後要還原，
    不然後面比對中文訊息的測試會失敗。"""
    from qcs.core import messages

    yield
    messages.set_language(messages.DEFAULT_LANGUAGE)
    os.environ.pop(messages.ENV_VAR, None)


@pytest.fixture
def paths(tmp_path: Path) -> AppPaths:
    """假的「程式資料夾」：data 和 plugins 都在暫存資料夾裡。"""
    (tmp_path / "plugins").mkdir()
    return resolve_paths(program=tmp_path)


@pytest.fixture
def ctx(paths: AppPaths) -> AppContext:
    """沒有 Qt 的完整 AppContext（內建設定與命令已註冊）。"""
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context

    context, _host = build_context(paths, gui=False)
    load_user_data(context)  # 和正式程式同一份接線
    return context


@pytest.fixture
def qasm3_parses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """openqasm3 解析過的每一份文字（照常解析，只多記一筆）。

    這個解析器很慢，又在介面執行緒上跑，多解析一次就看得出卡頓。
    數次數而不量時間，測試才不會隨機器的快慢時過時不過。"""
    from openqasm3 import parser

    parsed: list[str] = []
    stream = parser.InputStream

    def record(text: str):
        parsed.append(text)
        return stream(text)

    monkeypatch.setattr(parser, "InputStream", record)
    return parsed


# 依 pytest --durations=40 更新。註解秒數為當時的單機參考值，速度改善後要移回日常測試。
# 標成 slow：日常改程式用 `pytest -m "not slow"` 跳過它們，commit 前仍然跑全套（預設就是全套）。
# 用名單集中管理，而不是在每個測試上加 @pytest.mark.slow：它們散在很多檔案，
# 之後重新量測時只要改這裡。名稱是測試函式名（不含參數）。
SLOW_TESTS = frozenset(
    {
        "test_every_fake_backend_builds_a_noise_model",  # 127 s：把 67 個假後端的雜訊模型全部建一遍
        "test_stepping_many_times_does_not_leak_memory",  # 104 s：反覆逐步檢視，量記憶體有沒有漏
        "test_switching_workspaces_after_a_restored_layout_does_not_crash",  # 46 s
        "test_fez_bell_matches_aer_directly_with_a_cz_native_backend",  # 41 s
        "test_animation_objects_do_not_pile_up",  # 37 s
        "test_confirming_a_theme_card_changes_the_whole_ui",  # 35 s
        "test_switching_workspaces_repeatedly_with_the_inspector_open",  # 30 s
        "test_switching_with_the_event_loop_running_does_not_use_deleted_areas",  # 23 s
        "test_layout_survives_a_real_restart",  # 14 s：真的重新啟動一個行程
    }
)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--shard",
        default=None,
        metavar="K/N",
        help="把測試分成 N 份，只跑第 K 份（1 起算）。CI 用來把 GUI 測試分給好幾台機器同時跑。",
    )


def parse_shard(text: str) -> tuple[int, int]:
    """「K/N」→ (K, N)，1 <= K <= N。"""
    try:
        k, n = (int(part) for part in text.split("/"))
    except ValueError:
        raise pytest.UsageError(f"--shard 要寫成 K/N（例如 1/2）：{text!r}") from None
    if not 1 <= k <= n:
        raise pytest.UsageError(f"--shard 的 K 要在 1 到 N 之間：{text!r}")
    return k, n


def in_shard(nodeid: str, k: int, n: int) -> bool:
    """測試屬於哪一份只看它的 nodeid（不看收集順序），所以每台機器、每個 xdist 行程算出來都一樣，
    N 份合起來正好是全部、彼此不重複。"""
    return zlib.crc32(nodeid.encode("utf-8")) % n == k - 1


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """tests/gui 底下的測試自動加上 gui 標記（才能用 -m "not gui" 快速跳過）；
    SLOW_TESTS 裡的加上 slow 標記；有 --shard 時只留下這一份。"""
    for item in items:
        parts = Path(str(item.fspath)).parts
        if "gui" in parts and "tests" in parts:
            item.add_marker(pytest.mark.gui)
        if item.originalname in SLOW_TESTS:
            item.add_marker(pytest.mark.slow)
    if shard := config.getoption("--shard"):
        k, n = parse_shard(shard)
        keep = [item for item in items if in_shard(item.nodeid, k, n)]
        dropped = [item for item in items if not in_shard(item.nodeid, k, n)]
        if dropped:
            config.hook.pytest_deselected(items=dropped)
        items[:] = keep
