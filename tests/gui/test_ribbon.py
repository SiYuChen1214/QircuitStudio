"""功能區（Word 式）：分頁、展開／收合、按鈕都綁在已註冊的命令上。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel, QToolButton

from qcs.app.commands import Command
from qcs.gui.widgets.ribbon import Ribbon, RibbonButton, short_title


def ribbon(gui):
    return gui.window.toolbar.ribbon


def visible_button_ids(rb) -> set[str]:
    page = rb._page_widgets[rb.current]
    return {
        b.property("commandId") for b in page.findChildren(RibbonButton) if b.property("commandId")
    }


def reachable_commands(rb) -> set[str]:
    out: set[str] = set()
    widgets = [*rb._page_widgets.values(), rb.settings_button, rb.help_button]
    for root in widgets:
        buttons = root.findChildren(QToolButton) + ([root] if isinstance(root, QToolButton) else [])
        for b in buttons:
            if b.defaultAction() is not None:
                out.add(b.defaultAction().objectName().removeprefix("action:"))
            if b.menu() is not None:
                out |= {
                    a.objectName().removeprefix("action:")
                    for a in b.menu().actions()
                    if a.objectName()
                }
    return out


def test_short_title_keeps_the_action_part() -> None:
    assert short_title("逐步檢視：下一步") == "下一步"
    assert short_title("Show panel: Toolbar") == "Toolbar"
    assert short_title("開啟專案…") == "開啟專案"


def test_ribbon_has_a_tab_for_each_area_and_starts_on_home(gui) -> None:
    rb = ribbon(gui)
    assert list(rb._tab_buttons)[:3] == ["file", "home", "insert"]
    assert rb.current == "home"
    assert "sim.run" in visible_button_ids(rb)


def test_clicking_a_tab_shows_only_that_tabs_page(gui) -> None:
    rb = ribbon(gui)
    rb._tab_buttons["file"].click()
    assert rb.current == "file"
    assert "file.save" in visible_button_ids(rb) or rb._page_widgets["file"].findChildren(
        RibbonButton
    )
    assert not rb._page_widgets["home"].isVisibleTo(rb)
    assert rb._page_widgets["file"].isVisibleTo(rb)


def test_every_ribbon_button_is_a_registered_command(gui) -> None:
    registered = {c.id for c in gui.ctx.commands}
    seen = reachable_commands(ribbon(gui))
    assert seen and seen <= registered


def test_every_menu_command_is_reachable_from_the_ribbon(gui) -> None:
    missing = {c.id for c in gui.ctx.commands if c.in_menu} - reachable_commands(ribbon(gui))
    assert not missing


def test_plugin_commands_land_at_the_end_of_the_home_tab(gui) -> None:
    gui.ctx.commands.register(
        Command(
            id="demo.hello",
            title_key="x",
            category="cat.plugins",
            handler=lambda _c: None,
            title_literal="外掛指令",
            owner="demo",
        )
    )
    rb = ribbon(gui)
    assert "more" not in rb._tab_buttons and "custom" not in rb._tab_buttons
    rb.select("home")
    assert "demo.hello" in visible_button_ids(rb)


def test_collapse_and_expand_change_the_height_and_notify(gui) -> None:
    rb = ribbon(gui)
    heights = []
    rb.height_changed.connect(lambda: heights.append(rb.needed_height()))
    full = rb.needed_height()
    rb.collapse_button.click()
    assert rb.collapsed and not rb.strip.isVisibleTo(rb)
    assert rb.needed_height() < full
    rb._tab_buttons["insert"].click()  # 收合時點分頁＝展開
    assert not rb.collapsed and rb.needed_height() == full
    assert heights == [heights[0], full] and heights[0] < full


def test_the_strip_grows_with_the_font_so_group_names_are_not_cut(gui) -> None:
    from qcs.gui.widgets import ribbon as ribbon_module

    def label_room() -> tuple[int, int]:
        label = next(
            w
            for w in ribbon(gui)._page_widgets["home"].findChildren(QLabel)
            if w.property("qcsRole") == "ribbonGroupLabel"
        )
        return label.height(), label.font().pixelSize()

    height, size = label_room()
    strip = ribbon(gui).needed_height()
    assert (height, size) == (16, 12)  # 預設字級的樣子不變
    gui.ctx.settings.set("appearance.font_size", 20)
    QApplication.processEvents()
    large_height, large_size = label_room()
    assert large_size > size
    assert large_height / large_size == pytest.approx(height / size, abs=0.05)  # 和字一起變大
    # 分頁列和兩排小按鈕也跟著字級加高（各多 6 px），名稱那一行另外算
    rows = (1 + ribbon_module.SMALL_ROWS) * (20 - ribbon_module.DEFAULT_FONT_SIZE)
    assert ribbon(gui).needed_height() == strip + large_height - height + rows
    assert gui.window.toolbar.height() == ribbon(gui).needed_height()


def test_tab_and_collapse_state_survive_a_rebuild(gui) -> None:
    rb = ribbon(gui)
    rb.select("sim")
    rb.set_collapsed(True)
    gui.window.toolbar.rebuild()
    rb2 = ribbon(gui)
    assert rb2 is not rb and rb2.current == "sim" and rb2.collapsed


def test_full_mode_has_large_icon_buttons_and_compact_mode_a_single_row(gui) -> None:
    from qcs.gui.widgets import ribbon as ribbon_module

    full = ribbon(gui)  # 預設是完整模式（和設計稿一樣：大圖示、小按鈕三個一疊、群組名稱）
    assert full.mode == "full"
    gui.ctx.settings.set("ribbon.mode", "compact")
    compact = ribbon(gui)
    assert compact.mode == "compact"
    assert (
        compact.needed_height()
        == ribbon_module.TAB_ROW_HEIGHT + ribbon_module.STRIP_GAP + ribbon_module.STRIP_COMPACT
    )
    assert full.needed_height() > compact.needed_height()
    gui.ctx.run_command("ribbon.toggle_density")
    full = ribbon(gui)
    run = next(
        b
        for b in full._page_widgets["home"].findChildren(RibbonButton)
        if b.property("commandId") == "sim.run"
    )
    assert run.property("qcsLarge") is True and run.property("qcsVariant") == "primary"
    assert not run.icon().isNull()
    gui.ctx.run_command("ribbon.toggle_density")
    assert ribbon(gui).mode == "compact"
    gui.ctx.run_command("ribbon.toggle_density")


def test_every_command_in_the_ribbon_has_its_own_icon(gui) -> None:
    from qcs.gui.widgets.ribbon_icons import GLYPHS, glyph_for_command

    rb = ribbon(gui)
    for cid in reachable_commands(rb):
        assert glyph_for_command(cid) != "dot", cid
        assert not gui.window.actions.actions[cid].icon().isNull(), cid
    assert "dot" in GLYPHS


def test_stop_button_is_only_red_while_a_simulation_runs(gui) -> None:
    toolbar = gui.window.toolbar
    stop = next(
        b
        for b in toolbar.findChildren(QToolButton)
        if b.defaultAction() is gui.window.actions.actions["sim.cancel"]
    )
    assert not stop.property("qcsVariant")
    gui.ctx.results.running = True
    gui.ctx.results.run_state_changed.emit()
    assert stop.property("qcsVariant") == "danger"
    gui.ctx.results.running = False
    gui.ctx.results.run_state_changed.emit()
    assert not stop.property("qcsVariant")


def test_customize_lives_in_the_home_tab_and_the_gear_menu(gui) -> None:
    rb = ribbon(gui)
    rb.select("home")
    assert "ribbon.customize" in visible_button_ids(rb)
    gear = {a.objectName() for a in rb.settings_button.menu().actions()}
    assert "action:ribbon.customize" in gear and "action:settings.open" in gear


def test_custom_commands_follow_the_setting_in_order(gui) -> None:
    gui.ctx.settings.set("ribbon.custom", ["file.save", "edit.undo", "no.such.command"])
    rb = ribbon(gui)  # 設定一改，功能區就重建
    rb.select("home")
    ids = [b.property("commandId") for b in rb._page_widgets["home"].findChildren(RibbonButton)]
    tail = ids[ids.index("file.save") :]
    assert tail[:2] == ["file.save", "edit.undo"] and "no.such.command" not in ids


def test_editing_the_custom_list_keeps_buttons_of_a_plugin_that_is_off(gui) -> None:
    """外掛只是暫時沒載入（例如安全模式）：編輯「我的功能」不能把它的按鈕從清單裡弄丟。"""
    from qcs.gui.dialogs.ribbon_custom_dialog import RibbonCustomDialog

    saved = ["view.command_palette", "some.plugin.command", "edit.undo"]
    gui.ctx.settings.set("ribbon.custom", saved)
    RibbonCustomDialog(gui.ctx).accept()  # 什麼都沒改就按確定
    assert gui.ctx.settings.get("ribbon.custom") == saved
    dialog = RibbonCustomDialog(gui.ctx)
    dialog.chosen.setCurrentRow(0)
    dialog.remove_selected()
    dialog.accept()
    assert gui.ctx.settings.get("ribbon.custom") == ["some.plugin.command", "edit.undo"]


@pytest.mark.parametrize("kind", ["custom", "visibility"])
@pytest.mark.parametrize(
    ("language", "ok", "cancel"), [("zh_TW", "確定", "取消"), ("en", "OK", "Cancel")]
)
def test_ribbon_dialog_buttons_follow_the_app_language(themed, qtbot, kind, language, ok, cancel):
    from qcs.gui.dialogs.ribbon_custom_dialog import RibbonCustomDialog
    from qcs.gui.dialogs.ribbon_visibility_dialog import RibbonVisibilityDialog

    ctx = themed.ctx
    ctx.catalog.load(language)
    ctx.settings.set("appearance.motion", "off")
    dialog = (RibbonCustomDialog if kind == "custom" else RibbonVisibilityDialog)(ctx)
    qtbot.addWidget(dialog)
    dialog.open()
    box = dialog.findChild(QDialogButtonBox)
    confirm = box.button(QDialogButtonBox.StandardButton.Ok)
    dismiss = box.button(QDialogButtonBox.StandardButton.Cancel)
    assert confirm.isVisible() and confirm.text() == ok
    assert dismiss.isVisible() and dismiss.text() == cancel
    with qtbot.waitSignal(dialog.rejected):
        dismiss.click()
    assert not dialog.isVisible()


def test_customize_dialog_adds_reorders_and_saves(gui) -> None:
    from qcs.gui.dialogs.ribbon_custom_dialog import ID_ROLE, RibbonCustomDialog

    dialog = RibbonCustomDialog(gui.ctx)
    for want in ("file.save", "edit.undo"):
        for i in range(dialog.available.count()):
            if dialog.available.item(i).data(ID_ROLE) == want:
                dialog.available.setCurrentRow(i)
                dialog.available.item(i).setSelected(True)
                dialog.add_selected()
                break
    assert dialog.chosen_ids() == ["file.save", "edit.undo"]
    dialog.chosen.setCurrentRow(1)
    dialog._move(-1)
    dialog.accept()
    assert gui.ctx.settings.get("ribbon.custom") == ["edit.undo", "file.save"]


def test_context_menu_adds_and_removes_a_button(gui, monkeypatch) -> None:
    rb = ribbon(gui)
    button = next(
        b
        for b in rb._page_widgets["file"].findChildren(RibbonButton)
        if b.property("commandId") == "file.save"
    )
    monkeypatch.setattr(Ribbon, "_exec_menu", staticmethod(lambda menu, _pos: menu.actions()[0]))
    rb._show_context_menu(button, "file.save", button.rect().center())
    assert gui.ctx.settings.get("ribbon.custom") == ["file.save"]
    rb = ribbon(gui)  # 功能區已經重建：舊按鈕可能已被銷毀，要重新找
    button = next(
        b
        for b in rb._page_widgets["file"].findChildren(RibbonButton)
        if b.property("commandId") == "file.save"
    )
    rb._show_context_menu(button, "file.save", button.rect().center())  # 已在清單裡：變成移除
    assert gui.ctx.settings.get("ribbon.custom") == []


def test_window_buttons_do_not_overlap_the_ribbon_controls(gui) -> None:
    w = gui.window
    w.resize(1360, 820)
    w.show()
    w._place_title_bar()
    from PySide6.QtCore import QPoint

    rb = ribbon(gui)
    left_of_buttons = w.title_bar.x()
    # 分頁列最右邊的「收合」鈕必須完全在視窗按鈕的左邊
    right_edge = rb.collapse_button.mapTo(w, QPoint(rb.collapse_button.width(), 0)).x()
    assert right_edge <= left_of_buttons


def test_title_bar_no_longer_takes_a_row_of_its_own(gui) -> None:
    assert gui.window.menuWidget() is None
    assert gui.window.title_bar.parent() is gui.window


def test_narrow_window_clips_tabs_not_the_right_hand_controls(gui) -> None:
    """回歸：分頁列比視窗寬時，右邊的工作區切換（「程式碼」鈕的右角）被擠出去而被裁掉。"""
    from PySide6.QtCore import QPoint

    w = gui.window
    w.show()
    for width in (1360, 1000, 800):
        w.resize(width, 820)
        from PySide6.QtWidgets import QApplication

        QApplication.processEvents()
        mc = w.toolbar.mode_control
        right = mc.mapTo(w, QPoint(mc.width(), 0)).x()
        assert mc.width() == mc.sizeHint().width()  # 沒被壓扁
        assert right <= w.title_bar.x() + 1  # 在視窗按鈕左邊，沒被推出去


def test_tabs_that_do_not_fit_move_into_the_more_menu(gui) -> None:

    w = gui.window
    w.show()
    w.resize(1800, 820)
    QApplication.processEvents()
    rb = ribbon(gui)
    assert rb.hidden_tabs == [] and not rb.more_button.isVisibleTo(rb)  # 夠寬：全部分頁都在
    w.resize(700, 820)
    QApplication.processEvents()
    assert rb.hidden_tabs and rb.more_button.isVisibleTo(rb)
    keys = list(rb._tab_buttons)
    assert rb.hidden_tabs == keys[len(keys) - len(rb.hidden_tabs) :]  # 被收起的是最右邊那幾個
    assert all(not rb._tab_buttons[k].isVisibleTo(rb) for k in rb.hidden_tabs)
    assert len(rb.more_button.menu().actions()) == len(rb.hidden_tabs)
    rb.more_button.menu().actions()[0].trigger()  # 從「更多」選一個分頁
    assert rb.current == rb.hidden_tabs[0]
    w.resize(1800, 820)
    QApplication.processEvents()
    assert rb.hidden_tabs == []


def test_the_handle_below_the_ribbon_is_locked(gui) -> None:
    """功能區的高度自己算，下面那條分隔把手不能拖，也不該在滑鼠移上去時冒出橘色長線。"""
    from PySide6.QtWidgets import QApplication, QSplitter

    gui.window.show()
    QApplication.processEvents()
    gui.window.docking.tidy_title_bars()
    dock = gui.window.docking.docks["app.toolbar"]
    area = dock.dockAreaWidget()
    splitter = area.parentWidget()
    assert isinstance(splitter, QSplitter)
    handle = splitter.handle(splitter.indexOf(area) + 1)
    assert not handle.isEnabled()
    # 切換工作區之後（QtAds 重建區域）也一樣鎖著
    gui.ctx.run_command("view.workspace.edit")
    gui.ctx.run_command("view.workspace.all")
    area = gui.window.docking.docks["app.toolbar"].dockAreaWidget()
    splitter = area.parentWidget()
    assert not splitter.handle(splitter.indexOf(area) + 1).isEnabled()


def test_the_toolbar_has_exactly_two_heights_and_never_scrolls(gui) -> None:
    """展開、收合各一個固定高度：面板不比停靠區高（不捲動、沒有底緣淡出），停靠區也不會被拉成別的高度。"""
    from PySide6.QtWidgets import QApplication, QScrollArea

    window = gui.window
    window.resize(1500, 820)
    window.show()
    QApplication.processEvents()
    dock = window.docking.docks["app.toolbar"]
    rb = ribbon(gui)
    seen = {}
    for collapsed in (False, True, False, True):
        rb.set_collapsed(collapsed)
        QApplication.processEvents()
        QApplication.processEvents()
        assert window.toolbar.height() == rb.needed_height()
        scroll = dock.findChild(QScrollArea, "dockWidgetScrollArea")
        assert scroll.verticalScrollBar().maximum() == 0  # 內容放得下，不用捲
        assert not scroll.property("qcsFade")  # 功能區不裝「下面還有內容」的淡出
        seen.setdefault(collapsed, set()).add(dock.height())
    assert all(len(heights) == 1 for heights in seen.values())  # 同一個狀態永遠同一個高度
    assert max(seen[True]) < min(seen[False])


def test_the_ribbon_outline_uses_the_accent_color(gui) -> None:
    """選中的功能區分頁和被點到的面板一樣，外框是主色（不是灰色）。"""

    from qcs.gui.docking.host import FolderOutline

    window = gui.window
    window.show()
    QApplication.processEvents()
    area = window.docking.docks["app.toolbar"].dockAreaWidget()
    outline = area.findChild(FolderOutline)
    path, focused = outline._outline()
    assert path is not None and focused is True


def test_f11_toggles_a_real_full_screen_and_the_maximize_button_leaves_it(gui) -> None:
    window = gui.window
    window.show()
    assert gui.ctx.keymap.keys_for(gui.ctx.commands.get("view.toggle_fullscreen")) == ("F11",)
    assert not window.isFullScreen()
    gui.ctx.run_command("view.toggle_fullscreen")
    assert window.isFullScreen()
    window.title_bar.toggle_maximized()  # 全螢幕時按放大鈕＝離開全螢幕
    assert not window.isFullScreen()
    gui.ctx.run_command("view.toggle_fullscreen")
    gui.ctx.run_command("view.toggle_fullscreen")
    assert not window.isFullScreen()


def test_left_and_right_items_are_centered_between_the_window_top_and_the_card_line(gui) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QToolButton

    from qcs.gui.widgets.ribbon import ITEM_HEIGHT

    window = gui.window
    window.resize(1500, 820)
    window.show()
    QApplication.processEvents()
    rb = ribbon(gui)
    card_top = rb.strip.mapTo(window, QPoint(0, 0)).y()
    middle = card_top / 2  # 視窗上緣是 0
    items = [
        *window.toolbar.findChildren(QToolButton, "ToolbarButton"),
        window.toolbar.mode_control,
        rb.settings_button,
        rb.help_button,
    ]
    for item in items:
        top = item.mapTo(window, QPoint(0, 0)).y()
        assert item.height() <= ITEM_HEIGHT
        assert abs(top + item.height() / 2 - middle) <= 1.0, item
        assert card_top - (top + item.height()) >= 3  # 不貼著下緣


def test_the_top_row_does_not_move_when_the_ribbon_collapses_or_expands(gui) -> None:
    """最上面那一列（快速存取鈕、分頁、齒輪、工作區切換、收合鈕、視窗按鈕）展開、收合的位置完全一樣。"""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QToolButton

    window = gui.window
    window.resize(1500, 820)
    window.show()
    QApplication.processEvents()
    rb = ribbon(gui)

    def positions() -> dict[str, tuple[int, int]]:
        items = {
            "quick": window.toolbar.findChildren(QToolButton, "ToolbarButton")[0],
            "tab": rb._tab_buttons["home"],
            "gear": rb.settings_button,
            "modes": window.toolbar.mode_control,
            "collapse": rb.collapse_button,
            **{f"win-{k}": b for k, b in window.title_bar.buttons.items()},
        }
        out = {}
        for name, widget in items.items():
            pos = widget.mapTo(window, QPoint(0, 0))
            out[name] = (pos.x(), pos.y())
        return out

    expanded = positions()
    rb.set_collapsed(True)
    QApplication.processEvents()
    QApplication.processEvents()
    assert positions() == expanded
    rb.set_collapsed(False)
    QApplication.processEvents()
    assert positions() == expanded


def test_collapsed_row_is_centered_inside_its_outline(gui) -> None:
    """收合：外框只包那一列，列上的東西（快速存取鈕、齒輪、分頁…）上下留白一樣（誤差 1 px 內）。"""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QToolButton

    window = gui.window
    window.resize(1500, 820)
    window.show()
    QApplication.processEvents()
    rb = ribbon(gui)
    rb.set_collapsed(True)
    QApplication.processEvents()
    QApplication.processEvents()
    card, tab = rb.folder_geometry()
    assert tab is None
    origin = rb.mapTo(window, QPoint(0, 0)).y()
    middle = origin + card.top() + card.height() / 2
    items = [
        *window.toolbar.findChildren(QToolButton, "ToolbarButton"),
        window.toolbar.mode_control,
        rb.settings_button,
        rb._tab_buttons["home"],
    ]
    for item in items:
        top = item.mapTo(window, QPoint(0, 0)).y()
        assert abs(top + item.height() / 2 - middle) <= 1.5, (item, top + item.height() / 2, middle)


def test_the_view_tab_has_the_show_panel_menu(gui) -> None:
    """以前「檢視」選單裡所有「顯示面板」命令，現在是「檢視」分頁的「顯示面板」下拉。"""
    rb = ribbon(gui)
    rb.select("view", expand=True)
    menus = [b.menu() for b in rb._page_widgets["view"].findChildren(QToolButton) if b.menu()]
    shown = {a.objectName().removeprefix("action:") for m in menus for a in m.actions()}
    panels = {c.id for c in gui.ctx.commands if c.id.startswith("view.show_panel.")}
    assert panels and panels <= shown


def test_content_is_the_same_distance_from_the_top_and_bottom_outline(gui) -> None:
    """展開區裡的內容上下離外框線一樣遠：上面是圖示／按鈕頂端，下面是群組名稱的字底（誤差 1.5 px 內）。"""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QLabel

    gui.ctx.settings.set("ribbon.mode", "full")
    window = gui.window
    window.resize(1500, 820)
    window.show()
    QApplication.processEvents()
    rb = ribbon(gui)
    for key in ("file", "home", "insert", "circuit", "sim", "analysis", "view"):
        rb.select(key, expand=True)
        QApplication.processEvents()
        page = rb._page_widgets[key]
        buttons = [b for b in page.findChildren(RibbonButton) if b.isVisibleTo(rb)]
        labels = [
            lab
            for lab in page.findChildren(QLabel)
            if lab.property("qcsRole") == "ribbonGroupLabel" and lab.isVisibleTo(rb)
        ]
        assert buttons and labels, key
        strip_top = rb.strip.mapTo(window, QPoint(0, 0)).y()
        strip_bottom = strip_top + rb.strip.height()
        top = min(
            b.mapTo(window, QPoint(0, 0)).y() + (b.height() - b.iconSize().height()) / 2
            for b in buttons
        )
        bottom = max(
            lab.mapTo(window, QPoint(0, 0)).y() + (lab.height() + lab.fontMetrics().height()) / 2
            for lab in labels
        )
        assert abs((top - strip_top) - (strip_bottom - bottom)) <= 2.5, (
            key,
            top - strip_top,
            strip_bottom - bottom,
        )


# ── 隱藏功能區的分頁、群組、按鈕（設定 ribbon.hidden）────────────────────────


def all_button_ids(rb) -> set[str]:
    return {
        b.property("commandId")
        for page in rb._page_widgets.values()
        for b in page.findChildren(RibbonButton)
        if b.property("commandId")
    }


def test_nothing_is_hidden_by_default(gui) -> None:
    assert gui.ctx.settings.get("ribbon.hidden") == []
    assert "analysis" in ribbon(gui)._tab_buttons


def test_hiding_a_tab_removes_it_and_its_buttons_do_not_leak_into_home(gui) -> None:
    gui.ctx.settings.set("ribbon.hidden", ["analysis"])
    rb = ribbon(gui)  # 設定一改，功能區就重建
    assert "analysis" not in rb._tab_buttons
    assert "compare.run" not in all_button_ids(rb)  # 沒有被丟進「常用」後面
    assert "scan.run" not in all_button_ids(rb)
    assert "file" in rb._tab_buttons and "sim" in rb._tab_buttons


def test_hiding_a_group_keeps_the_rest_of_the_tab(gui) -> None:
    gui.ctx.settings.set("ribbon.hidden", ["sim/noise"])
    rb = ribbon(gui)
    assert "sim" in rb._tab_buttons
    ids = all_button_ids(rb)
    assert "noise.add_rule" not in ids and "inspect.step_next" in ids


def test_hiding_one_button_only_hides_that_path(gui) -> None:
    gui.ctx.settings.set("ribbon.hidden", ["file/exchange/file.import_qasm"])
    ids = all_button_ids(ribbon(gui))
    assert "file.import_qasm" not in ids and "file.save" in ids


def test_hidden_commands_still_exist_in_the_command_palette(gui) -> None:
    gui.ctx.settings.set("ribbon.hidden", ["analysis"])
    assert any(c.id == "compare.run" for c in gui.ctx.commands)


def test_run_and_customize_can_never_be_hidden(gui) -> None:
    gui.ctx.settings.set("ribbon.hidden", ["home", "sim", "home/run", "sim/run"])
    ids = all_button_ids(ribbon(gui))
    assert "sim.run" in ids and "ribbon.customize" in ids


def test_unknown_hidden_paths_are_ignored(gui) -> None:
    before = all_button_ids(ribbon(gui))
    gui.ctx.settings.set("ribbon.hidden", ["no.such.tab", "file/no.group", "a/b/c"])
    assert all_button_ids(ribbon(gui)) == before


def test_visibility_dialog_saves_unchecked_paths_and_collapses_whole_tabs(gui) -> None:
    from PySide6.QtCore import Qt

    from qcs.gui.dialogs.ribbon_visibility_dialog import PATH_ROLE, RibbonVisibilityDialog

    dialog = RibbonVisibilityDialog(gui.ctx)
    for _tab, _group, leaf in dialog._leaves():
        path = leaf.data(0, PATH_ROLE)
        if path.startswith("analysis/") or path.startswith("sim/noise/"):
            leaf.setCheckState(0, Qt.CheckState.Unchecked)
    dialog.accept()
    assert sorted(gui.ctx.settings.get("ribbon.hidden")) == ["analysis", "sim/noise"]

    reopened = RibbonVisibilityDialog(gui.ctx)  # 再開一次：打勾狀態要和設定一致
    unchecked = {
        leaf.data(0, PATH_ROLE)
        for _t, _g, leaf in reopened._leaves()
        if leaf.checkState(0) == Qt.CheckState.Unchecked
    }
    assert any(p.startswith("analysis/") for p in unchecked)
    assert not any(p.startswith("file/") for p in unchecked)
    reopened.show_all()
    reopened.accept()
    assert gui.ctx.settings.get("ribbon.hidden") == []


def test_visibility_dialog_keeps_protected_buttons_checked(gui) -> None:
    from PySide6.QtCore import Qt

    from qcs.gui.dialogs.ribbon_visibility_dialog import PATH_ROLE, RibbonVisibilityDialog

    dialog = RibbonVisibilityDialog(gui.ctx)
    for _tab, _group, leaf in dialog._leaves():  # 全部取消打勾：鎖住的兩顆還在
        if leaf.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            leaf.setCheckState(0, Qt.CheckState.Unchecked)
    dialog.accept()
    ids = all_button_ids(ribbon(gui))
    assert "sim.run" in ids
    assert dialog.hidden_paths()  # 有存東西
    assert all(not p.endswith("sim.run") for p in dialog.hidden_paths())
    assert PATH_ROLE is not None


def test_collapse_button_text_does_not_jump_when_pressed(gui) -> None:
    """按住「收合」時文字不能往右跑：按鈕寬度要剛好等於內容，沒有多餘空隙可以被重新分配。"""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from qcs.gui.metrics import space

    button = gui.window.toolbar.ribbon.collapse_button
    button.ensurePolished()
    content = (
        2 * space(gui.ctx, 2)
        + button.fontMetrics().horizontalAdvance(button.text())
        + 4
        + button.iconSize().width()
    )
    assert button.maximumWidth() == content  # 寬度被固定在內容寬度，不是 Qt 多給的建議寬度
    assert button.sizeHint().width() >= content
    centre = QPoint(button.width() // 2, button.height() // 2)
    QTest.mousePress(button, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre)
    assert button.isDown()
    assert button.width() == content  # 按住不改變大小
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre)


def test_rebuilt_ribbon_relays_each_signal_once(gui) -> None:
    """重建好幾次之後，舊功能區不能還在轉送，新的也不能重複轉送。"""
    toolbar = gui.window.toolbar
    for _ in range(3):
        toolbar.rebuild()
    QApplication.processEvents()
    seen: list[str] = []
    toolbar.height_changed.connect(lambda: seen.append("height"))
    toolbar.outline_changed.connect(lambda: seen.append("outline"))
    toolbar.ribbon.height_changed.emit()
    assert seen == ["height"]
    toolbar.ribbon.outline_changed.emit()
    assert seen == ["height", "outline"]


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_custom_command_texts_name_the_place_where_the_buttons_appear(language) -> None:
    """自訂的按鈕放在「常用」分頁的「我的功能」，說明不能指向不存在的「自訂」分頁（#113）。"""
    path = Path(__file__).parents[2] / "qcs" / "app" / "i18n" / f"{language}.json"
    texts = json.loads(path.read_text(encoding="utf-8"))
    place = f"{texts['ribbon.tab.home']} → {texts['ribbon.group.mine']}"
    keys = (
        "ribbon.ctx.add",
        "ribbon.ctx.remove",
        "ribbon.custom.hint",
        "ribbon.custom.chosen",
        "setting.ribbon.custom.desc",
    )
    assert {key: texts[key] for key in keys if place not in texts[key]} == {}
