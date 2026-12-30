"""功能區（Ribbon）的內容：哪些命令放在哪個分頁、哪個群組。

只放命令 ID，不放動作本身——按鈕的文字、快捷鍵、啟用狀態都由命令產生，和選單一致（架構鐵則 5）。
設定與說明不佔分頁，各是分頁列右邊的一顆圖示（齒輪、問號），按下去展開選單。
沒列在這裡的選單命令（例如外掛新增的）會自動放進「常用」分頁最後面，不會憑空消失。
"""

from __future__ import annotations

import fnmatch
from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace

from qcs.app.commands import Command


@dataclass(frozen=True)
class Item:
    """一個按鈕。large=True 是上圖下字的大按鈕（完整模式；精簡模式一律單行）。"""

    command: str
    large: bool = False


@dataclass(frozen=True)
class MenuItem:
    """一個下拉按鈕，展開後是一串命令。命令 ID 結尾是 * 時，比對所有符合的命令（含外掛的）。"""

    label_key: str
    commands: tuple[str, ...]
    glyph: str = "dot"  # ribbon_icons.GLYPHS 的名稱
    large: bool = False


@dataclass(frozen=True)
class Group:
    key: str  # i18n 鍵：ribbon.group.<key>
    items: tuple[Item | MenuItem, ...]


@dataclass(frozen=True)
class Tab:
    key: str  # i18n 鍵：ribbon.tab.<key>
    groups: tuple[Group, ...]


def _items(*ids: str) -> tuple[Item, ...]:
    return tuple(Item(i) for i in ids)


def _large(*ids: str) -> tuple[Item, ...]:
    return tuple(Item(i, large=True) for i in ids)


RIBBON_TABS: tuple[Tab, ...] = (
    Tab(
        "file",
        (
            Group(
                "project",
                (
                    *_large("file.new", "file.open", "file.save"),
                    *_items("file.open_recent", "file.save_as"),
                ),
            ),
            Group(
                "exchange",
                (
                    Item("file.import_qasm", large=True),
                    MenuItem(
                        "ribbon.menu.export",
                        (
                            "file.export_qasm3",
                            "file.export_qasm2",
                            "file.export_latex",
                            "file.export_script",
                            "export.figures",
                            "export.csv",
                            "transpile.export_csv",
                            "scan.export_csv",
                            "export.format.*",  # 外掛用 api.exporters 登錄的匯出格式
                        ),
                        glyph="export",
                        large=True,
                    ),
                ),
            ),
            Group("app", _large("app.restart", "file.quit")),
        ),
    ),
    Tab(
        "home",
        (
            Group("history", _large("edit.undo", "edit.redo")),
            Group(
                "clipboard",
                (
                    Item("circuit.paste", large=True),
                    *_items("circuit.cut", "circuit.copy", "circuit.duplicate"),
                ),
            ),
            Group("code", _items("code.copy_qiskit", "code.copy_qasm", "numbers.copy")),
            Group("run", _large("sim.run", "sim.cancel")),
        ),
    ),
    Tab(
        "insert",
        (
            Group(
                "template",
                (
                    Item("template.browse", large=True),
                    MenuItem(
                        "ribbon.menu.bell",
                        (
                            "template.load.bell.phi_plus",
                            "template.load.bell.phi_minus",
                            "template.load.bell.psi_plus",
                            "template.load.bell.psi_minus",
                        ),
                        glyph="bell",
                        large=True,
                    ),
                    Item("template.save_current", large=True),
                ),
            ),
            Group(
                "gate",
                (
                    Item("gate.new_matrix", large=True),
                    *_items("gate.make_custom", "gate.expand_custom", "gate.delete_custom"),
                ),
            ),
            Group(
                "register",
                _large("register.add_q", "register.add_c", "register.rename", "register.delete"),
            ),
            Group("qubit", _large("circuit.add_qubit", "circuit.remove_qubit")),
        ),
    ),
    Tab(
        "circuit",
        (
            Group(
                "edit",
                (
                    *_large(
                        "circuit.delete_selection", "circuit.swap_control_target", "circuit.clear"
                    ),
                    *_items("circuit.select_all", "gate.assign_qubits"),
                ),
            ),
            Group(
                "column",
                _large("circuit.insert_column", "circuit.delete_column", "circuit.compact_columns"),
            ),
            Group("zoom", _large("view.zoom_in", "view.zoom_out", "view.zoom_reset")),
        ),
    ),
    Tab(
        "sim",
        (
            Group("run", _large("sim.run", "sim.cancel")),
            Group(
                "step",
                (
                    *_items(
                        "inspect.step_prev",
                        "inspect.step_next",
                        "inspect.step_reset",
                        "inspect.step_end",
                        "inspect.play_toggle",
                    ),
                    MenuItem(
                        "ribbon.menu.step_more",
                        (
                            "inspect.release",
                            "inspect.toggle_sync",
                            "inspect.speed_up",
                            "inspect.speed_down",
                            "inspect.mode_before_after",
                            "inspect.mode_ideal_noisy",
                            "inspect.mode_pinned",
                            "inspect.pin_base",
                        ),
                        glyph="more",
                    ),
                ),
            ),
            Group(
                "noise",
                (
                    *_items(
                        "noise.add_rule",
                        "noise.pick_backend",
                        "noise.clear_source",
                        "noise.toggle_mitigation",
                    ),
                    MenuItem(
                        "ribbon.menu.noise_profile",
                        (
                            "noise.save_profile",
                            "noise.load_profile",
                            "noise.import_profile",
                            "noise.export_profile",
                        ),
                        glyph="profile",
                    ),
                ),
            ),
        ),
    ),
    Tab(
        "analysis",
        (
            Group("experiment", _large("compare.run", "scan.run", "transpile.run")),
            Group(
                "results",
                (
                    MenuItem(
                        "ribbon.menu.panels", ("view.show_panel.*",), glyph="panels", large=True
                    ),
                    *_large("export.figures", "export.csv"),
                ),
            ),
            Group(
                "exports",
                _items("transpile.export_csv", "scan.export_csv", "numbers.copy", "record.copy"),
            ),
        ),
    ),
    Tab(
        "view",
        (
            Group(
                "mode",
                _items(
                    "view.workspace.all",
                    "view.workspace.beginner",
                    "view.workspace.edit",
                    "view.workspace.analysis",
                    "view.workspace.code",
                    "view.workspace.report",
                ),
            ),
            Group(
                "layout",
                _items(
                    "view.layout_circuit",
                    "view.layout_balanced",
                    "view.layout_results",
                    "view.reset_layout",
                    "view.toggle_canvas_max",
                    "view.toggle_results_max",
                    "view.toggle_code_max",
                ),
            ),
            Group(
                "panels",
                (
                    MenuItem(
                        "ribbon.menu.panels", ("view.show_panel.*",), glyph="panels", large=True
                    ),
                ),
            ),
            Group("workspace", _large("workspace.save", "workspace.switch", "workspace.manage")),
            Group(
                "look",
                _large(
                    "view.toggle_theme",
                    "settings.appearance",
                    "ribbon.toggle_density",
                    "view.toggle_fullscreen",
                ),
            ),
            Group("find", _large("view.command_palette")),
        ),
    ),
)

# 分頁列右邊的齒輪與問號：展開的選單（None 是分隔線）
SETTINGS_MENU: tuple[str | None, ...] = (
    "settings.open",
    "ribbon.customize",
    "ribbon.visibility",
    "ribbon.toggle_density",
    "settings.keymap",
    "settings.plugins",
    None,
    "settings.snippets",
    "settings.snippets_reload",
    "settings.snippets_disable_all",
    None,
    "settings.profile_export",
    "settings.profile_import",
    None,
    "settings.reload",
    "settings.open_folder",
)
HELP_MENU: tuple[str | None, ...] = ("help.whats_new", "help.about")

MINE_GROUP_KEY = "mine"  # 使用者自己挑的命令（設定 ribbon.custom），接在「常用」分頁最後面

# ── 隱藏哪些按鈕（設定 ribbon.hidden）────────────────────────
# 隱藏項目用路徑記：「分頁」「分頁/群組」「分頁/群組/按鈕」。群組名稱在不同分頁會重複
# （例如「執行」同時在常用與模擬），所以一定要帶分頁；按鈕是命令 ID，下拉選單是它的 label_key。
# 藏起來的只是功能區上的入口：命令還在，命令面板與快捷鍵照常能用（架構鐵則 5）。
HIDDEN_SEPARATOR = "/"

# 永遠不會被藏起來的命令，避免使用者把自己鎖在外面（執行不了、改不回來）
PROTECTED_COMMANDS: frozenset[str] = frozenset({"sim.run", "ribbon.customize"})


def hidden_setting_key(mode: str) -> str:
    """這個介面模式（ui.mode）的隱藏清單存在哪個設定：完整模式沿用 ribbon.hidden，其他各有自己的。
    各模式各記一份，切換模式時不會互相覆蓋使用者的自訂。"""
    return "ribbon.hidden.beginner" if mode == "beginner" else "ribbon.hidden"


def item_key(item: Item | MenuItem) -> str:
    """按鈕在隱藏路徑裡的名字：一般按鈕是命令 ID，下拉選單是它的 label_key。"""
    return item.command if isinstance(item, Item) else item.label_key


def hidden_path(*parts: str) -> str:
    return HIDDEN_SEPARATOR.join(parts)


def is_item_hidden(hidden: frozenset[str], tab: str, group: str, item: Item | MenuItem) -> bool:
    """這顆按鈕要不要藏：它自己、所在群組、所在分頁，任何一層被列進清單就藏。"""
    if isinstance(item, Item) and item.command in PROTECTED_COMMANDS:
        return False
    return bool(
        hidden
        and (
            tab in hidden
            or hidden_path(tab, group) in hidden
            or hidden_path(tab, group, item_key(item)) in hidden
        )
    )


def resolved_tabs(
    commands: Iterable[Command],
    action_ids: Collection[str],
    custom_ids: Iterable[str],
    hidden: frozenset[str] = frozenset(),
) -> list[Tab]:
    """功能區與顯示設定共用的分頁。先分配命令再篩選，藏起來的項目才不會跑到常用分頁。"""
    placed = {c for c in (*SETTINGS_MENU, *HELP_MENU) if c}
    tabs = []
    for tab in RIBBON_TABS:
        groups = []
        for group in tab.groups:
            items: list[Item | MenuItem] = []
            for item in group.items:
                if isinstance(item, Item):
                    if item.command not in action_ids:
                        continue
                    placed.add(item.command)
                else:
                    ids = []
                    for pattern in item.commands:
                        if pattern.endswith("*"):
                            ids.extend(c for c in action_ids if fnmatch.fnmatchcase(c, pattern))
                        elif pattern in action_ids:
                            ids.append(pattern)
                    if not ids:
                        continue
                    placed.update(ids)
                    item = replace(item, commands=tuple(ids))
                if not is_item_hidden(hidden, tab.key, group.key, item):
                    items.append(item)
            if items:
                groups.append(Group(group.key, tuple(items)))
        if groups or tab.key == "home":
            tabs.append(Tab(tab.key, tuple(groups)))

    # 「我的功能」由獨立的自訂視窗管理，並支援在功能區顯示清單隱藏（自訂功能區受保護不會被藏）。
    extra = []
    mine = [cid for cid in custom_ids if cid in action_ids]
    placed.update(mine)
    if "ribbon.customize" in action_ids:
        mine.append("ribbon.customize")
    mine_items = tuple(
        item for item in _items(*mine) if not is_item_hidden(hidden, "home", MINE_GROUP_KEY, item)
    )
    if mine_items:
        extra.append(Group(MINE_GROUP_KEY, mine_items))
    by_category: dict[str, list[Item]] = {}
    for cmd in commands:
        if cmd.in_menu and cmd.id in action_ids and cmd.id not in placed:
            item = Item(cmd.id)
            if not is_item_hidden(hidden, "home", cmd.category, item):
                by_category.setdefault(cmd.category, []).append(item)
    extra.extend(Group(key, tuple(items)) for key, items in by_category.items())
    return [
        Tab("home", (*tab.groups, *extra)) if tab.key == "home" else tab
        for tab in tabs
        if tab.groups or (tab.key == "home" and extra)
    ]
