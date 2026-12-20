"""app.run() 啟動時，日誌要記下各階段花了多少秒（「有時候啟動很久」時才有線索可查）。"""

from __future__ import annotations

import logging

from tests.gui.test_autosave import DISCARD, run_startup


def test_run_logs_how_long_each_startup_phase_took(qapp, qtbot, paths, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO, logger="qcs")
    window, _asked = run_startup(qapp, qtbot, paths, monkeypatch, DISCARD)
    try:
        assert not [r for r in caplog.records if r.name == "qcs.app.commands" and r.exc_info]
        lines = [r.getMessage() for r in caplog.records if "啟動耗時" in r.getMessage()]
        assert len(lines) == 1, lines
        for label in ("匯入套件", "設定與主題", "外掛", "建立主視窗", "顯示視窗", "共"):
            assert label in lines[0], (label, lines[0])
    finally:
        window.close()
