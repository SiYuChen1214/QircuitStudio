"""Corrupt persisted layout values must not prevent restoring valid state."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect

from qcs.gui.early import _screen_from_layout
from qcs.gui.workspaces import WorkspaceManager


@pytest.mark.parametrize(
    "fractions",
    [[1e308, 0.55, 0.2], [-float("inf"), 0.55, 0.2], [True, 0.55, 0.2], [0, 0, 0]],
)
def test_invalid_column_fractions_do_not_block_results_tab(fractions):
    sizes = []
    raised = []
    columns = SimpleNamespace(
        sizes=lambda: [400, 600, 200],
        width=lambda: 1200,
        setSizes=sizes.append,
    )
    docking = SimpleNamespace(
        manager=SimpleNamespace(rootSplitter=lambda: None),
        _find_column_splitter=lambda _: columns,
        is_panel_open=lambda _: True,
        docks={"results.bloch": SimpleNamespace(raise_=lambda: raised.append(True))},
    )
    manager = SimpleNamespace(docking=docking, ctx=SimpleNamespace(services={}))
    WorkspaceManager._apply_remembered(
        manager, {"columns": fractions, "results_tab": "results.bloch"}
    )
    assert raised == [True]
    assert sizes == []
    WorkspaceManager._apply_remembered(manager, {"columns": [0.25, 0.55, 0.2]})
    assert sizes == [[300, 660, 240]]


@pytest.mark.parametrize("invalid", [2**31, -(2**31) - 1, 2**80, True])
def test_out_of_range_center_is_ignored(invalid):
    screen = SimpleNamespace(name=lambda: "monitor", availableGeometry=lambda: QRect(0, 0, 20, 20))
    assert _screen_from_layout({"window_center": [invalid, 10]}, [screen]) is None
    assert _screen_from_layout({"window_center": [10, 10]}, [screen]) is screen
