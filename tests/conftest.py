"""共用的測試設定。

鐵則：**任何會碰設定、外掛、版面的測試，都要用暫存資料夾**，不可以寫到真正的 data 資料夾。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# 測試行程也一樣：OpenBLAS 的每個執行緒在 Windows 上多提交約 0.17 GB（見 main.py）。要在 numpy 載入之前設定
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")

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


# 實測最慢的幾個測試（2026-11-26，`pytest --durations=40`：全套 2990 個測試共 2711 秒，
# 這 10 個合計約 480 秒，佔 18%；那次機器同時在跑好幾組測試，數字比空閒時大，但排名可信）。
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
        "test_a_good_stylesheet_has_no_error_for_every_builtin_theme",  # 25 s：每個內建主題都套一次
        "test_switching_with_the_event_loop_running_does_not_use_deleted_areas",  # 23 s
        "test_layout_survives_a_real_restart",  # 14 s：真的重新啟動一個行程
    }
)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """tests/gui 底下的測試自動加上 gui 標記（才能用 -m "not gui" 快速跳過）；
    SLOW_TESTS 裡的加上 slow 標記。"""
    for item in items:
        parts = Path(str(item.fspath)).parts
        if "gui" in parts and "tests" in parts:
            item.add_marker(pytest.mark.gui)
        if item.originalname in SLOW_TESTS:
            item.add_marker(pytest.mark.slow)
