"""內建的（不需要 Qt 的）設定與命令。

走和外掛一模一樣的 `PluginAPI`，owner = "builtin"。
"""

from __future__ import annotations

from qcs.app.commands import Command, CommandContext
from qcs.app.edits import AddQubit, RemoveLastQubit
from qcs.app.plugins import PluginAPI
from qcs.app.settings import SettingSpec
from qcs.app.style.themes import (
    BUILTIN_THEMES,
    DEFAULT_ACCENT,
    DEFAULT_THEME,
    is_valid_theme_id,
    opposite_theme,
    system_variant,
)
from qcs.app.style.tokens import GATE_HUES
from qcs.core.model.circuit import MAX_QUBITS

DEFAULT_RADIUS = 16
SECTION_APPEARANCE = "section.appearance"
SECTION_GENERAL = "section.general"
SECTION_RESULTS = "section.results"
# 布洛赫球要顯示哪些東西（名稱、顯示開關）。預設都開；詳細數字另外在滑鼠懸停時顯示
BLOCH_TOGGLES = ("grid", "axes", "labels", "values")
# 入門模式功能區預設藏起來的項目（路徑：分頁、分頁/群組、分頁/群組/按鈕；格式見 gui/ribbon_layout.py）。
# 留下：開檔存檔、復原重做、剪貼、範本、加減位元、刪除與整理欄、縮放、執行、逐步檢視、切換工作區。
# 藏起來的只是功能區上的入口，命令面板與快捷鍵照常可用；「執行」永遠不會被藏
BEGINNER_RIBBON_HIDDEN = (
    "file/exchange/file.import_qasm",
    "file/app/app.restart",
    "home/code",
    "insert/template/template.save_current",
    "insert/gate",
    "insert/register",
    "circuit/edit/circuit.swap_control_target",
    "circuit/edit/circuit.select_all",
    "circuit/edit/gate.assign_qubits",
    "circuit/column/circuit.compact_columns",
    "sim/noise",
    "sim/step/ribbon.menu.step_more",
    "home/cat.model",  # 沒排進分頁、被自動放進「常用」的模型命令（基態、能階掃描…）
    "home/cat.view",  # 沒排進分頁、被自動放進「常用」的外掛檢視命令
    "analysis",
    "view/layout",
    "view/panels",
    "view/workspace",
    "view/look/ribbon.toggle_density",
)


def _register_settings(api: PluginAPI) -> None:
    s = api.settings
    # 主題用 id 字串，不用固定的選項清單：使用者匯入的主題也要能被選。
    # 找不到的主題（例如檔案被刪了）由主題引擎退回預設，並告訴使用者
    s.register(SettingSpec(
        id="appearance.theme", type="str", default=DEFAULT_THEME, validator=is_valid_theme_id,
        title_key="setting.appearance.theme", description_key="setting.appearance.theme.desc",
        section=SECTION_APPEARANCE, page="settings.appearance",
        tags=("theme", "dark", "light", "paper", "contrast", "主題", "深色", "淺色", "夜間",
              "高對比", "紙本"),
    ))  # fmt: skip
    # 由外觀視窗和主題代號一起確認；舊設定預設固定在原本的版本。
    s.register(SettingSpec(
        id="appearance.follow_system", type="bool", default=False,
        title_key="setting.appearance.follow_system", section=SECTION_APPEARANCE, hidden=True,
        tags=("system", "light", "dark", "系統", "淺色", "深色"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="appearance.scale", type="int", default=100, minimum=75, maximum=200,
        title_key="setting.appearance.scale", description_key="setting.appearance.scale.desc",
        section=SECTION_APPEARANCE, requires_restart=True,
        tags=("scale", "zoom", "dpi", "縮放", "介面縮放", "放大", "大小"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="appearance.motion", type="enum", default="on", choices=("on", "reduced", "off"),
        title_key="setting.appearance.motion", description_key="setting.appearance.motion.desc",
        section=SECTION_APPEARANCE, tags=("motion", "animation", "動態", "動畫", "減少動態"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="appearance.phase_colors", type="enum", default="theme", choices=("theme", "fixed"),
        title_key="setting.appearance.phase_colors",
        description_key="setting.appearance.phase_colors.desc",
        section=SECTION_APPEARANCE,
        tags=("phase", "color", "相位", "顏色", "色環", "固定", "主題"),
    ))  # fmt: skip
    # 空字串＝自動（依系統裝了哪些字型，依序退回）
    s.register(SettingSpec(
        id="appearance.font_ui", type="str", default="",
        title_key="setting.appearance.font_ui", description_key="setting.appearance.font_ui.desc",
        section=SECTION_APPEARANCE, tags=("font", "字型", "介面字型", "中文"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="appearance.font_mono", type="str", default="",
        title_key="setting.appearance.font_mono",
        description_key="setting.appearance.font_mono.desc",
        section=SECTION_APPEARANCE, tags=("font", "mono", "字型", "等寬", "程式碼"),
    ))  # fmt: skip
    for name in BLOCH_TOGGLES:
        s.register(SettingSpec(
            id=f"bloch.show_{name}", type="bool", default=True,
            title_key=f"setting.bloch.show_{name}",
            description_key=f"setting.bloch.show_{name}.desc",
            section=SECTION_RESULTS, tags=("bloch", "sphere", "布洛赫球", "球", name),
        ))  # fmt: skip
    # 哪些樣式片段是開的（檔名清單）。新放進資料夾的片段預設是關的
    s.register(SettingSpec(
        id="style.snippets_enabled", type="list", default=[],
        validator=lambda v: all(isinstance(name, str) for name in v),
        title_key="setting.style.snippets_enabled",
        description_key="setting.style.snippets_enabled.desc",
        section=SECTION_APPEARANCE, advanced=True, hidden=True,
        tags=("snippet", "css", "qss", "片段", "樣式片段", "樣式"),
    ))  # fmt: skip
    # 功能區的密度：完整（大圖示、有群組名稱）或精簡（一排單行，把空間讓給電路畫布）
    s.register(SettingSpec(
        id="ribbon.mode", type="enum", default="full", choices=("full", "compact"),
        title_key="setting.ribbon.mode", description_key="setting.ribbon.mode.desc",
        section=SECTION_APPEARANCE,
        tags=("ribbon", "toolbar", "compact", "功能區", "工具列", "精簡", "完整", "密度"),
    ))  # fmt: skip
    # 功能區「常用 → 我的功能」放哪些命令（命令 ID 清單，順序就是顯示順序）
    s.register(SettingSpec(
        id="ribbon.custom", type="list", default=[],
        validator=lambda v: all(isinstance(cid, str) for cid in v),
        title_key="setting.ribbon.custom", description_key="setting.ribbon.custom.desc",
        section=SECTION_GENERAL, hidden=True,
        tags=("ribbon", "custom", "toolbar", "功能區", "自訂", "工具列"),
    ))  # fmt: skip
    # 功能區上藏起來的分頁、群組、按鈕（路徑清單，見 gui/ribbon_layout.py 的「隱藏」一節）。
    # 預設是空清單：全部顯示，既有使用者的功能區不變
    s.register(SettingSpec(
        id="ribbon.hidden", type="list", default=[],
        validator=lambda v: all(isinstance(path, str) for path in v),
        title_key="setting.ribbon.hidden", description_key="setting.ribbon.hidden.desc",
        section=SECTION_GENERAL, hidden=True,
        tags=("ribbon", "hidden", "toolbar", "功能區", "隱藏", "顯示", "工具列"),
    ))  # fmt: skip
    # 啟動時檢查核心套件（qiskit 等）有沒有新版：每天最多查一次，只提醒、不自動升級。
    # 要連 PyPI（只送一個公開的 GET，不帶使用者資料）；不想連網就關掉。見 app/update_check.py
    s.register(SettingSpec(
        id="updates.check", type="bool", default=True,
        title_key="setting.updates.check", description_key="setting.updates.check.desc",
        section=SECTION_GENERAL,
        tags=("update", "version", "pypi", "qiskit", "更新", "版本", "新版", "檢查", "套件"),
    ))  # fmt: skip
    # 上次成功查完的日期（YYYY-MM-DD）；網路失敗不更新，下次開程式再試
    s.register(SettingSpec(
        id="updates.last_check", type="str", default="",
        title_key="setting.updates.last_check", section=SECTION_GENERAL, hidden=True,
        tags=("update", "更新"),
    ))  # fmt: skip
    # 上次看過「更新內容」的版本：不一樣（升級後）就在狀態列提醒一次，點開看過就記下來
    s.register(SettingSpec(
        id="whatsnew.seen", type="str", default="",
        title_key="setting.whatsnew.seen", section=SECTION_GENERAL, hidden=True,
        tags=("update", "更新"),
    ))  # fmt: skip
    # 介面模式：入門（新手只看到基本功能）或完整（研究）。兩種模式共用同一個電路、同一份專案檔，
    # 差別只在預設顯示什麼：入門收起研究面板、套用入門版功能區。預設「完整」：既有使用者不被打擾
    s.register(SettingSpec(
        id="ui.mode", type="enum", default="research", choices=("beginner", "research"),
        title_key="setting.ui.mode", description_key="setting.ui.mode.desc",
        section=SECTION_GENERAL,
        tags=("mode", "beginner", "research", "learn", "模式", "入門", "完整", "研究", "學習"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="ui.beginner_amplitudes", type="bool", default=False,
        title_key="setting.ui.beginner_amplitudes", description_key="setting.ui.beginner_amplitudes.desc",
        section=SECTION_GENERAL, advanced=True,
        tags=("beginner", "amplitude", "complex", "statevector", "入門", "振幅", "複數", "態向量"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="ui.beginner_record", type="bool", default=False,
        title_key="setting.ui.beginner_record", description_key="setting.ui.beginner_record.desc",
        section=SECTION_GENERAL, advanced=True,
        tags=("beginner", "record", "version", "seed", "reproduce", "入門", "執行紀錄", "版本", "種子", "重現"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="ui.beginner_matrices", type="bool", default=False,
        title_key="setting.ui.beginner_matrices", description_key="setting.ui.beginner_matrices.desc",
        section=SECTION_GENERAL, advanced=True,
        tags=("beginner", "gate", "matrix", "matrices", "入門", "閘", "矩陣"),
    ))  # fmt: skip
    # 入門模式的功能區要藏什麼（和 ribbon.hidden 同格式，各模式各記一份自訂，互不覆蓋）。
    # 預設值是路徑字串；gui/ribbon_layout.py 有測試確認每一條都對得上真的分頁、群組、按鈕
    s.register(SettingSpec(
        id="ribbon.hidden.beginner", type="list", default=list(BEGINNER_RIBBON_HIDDEN),
        validator=lambda v: all(isinstance(path, str) for path in v),
        title_key="setting.ribbon.hidden.beginner",
        description_key="setting.ribbon.hidden.beginner.desc",
        section=SECTION_GENERAL, hidden=True,
        tags=("ribbon", "hidden", "beginner", "功能區", "隱藏", "入門"),
    ))  # fmt: skip
    # 閘類別色：沒設定（reset）＝依主題自動產生
    for category in GATE_HUES:
        s.register(SettingSpec(
            id=f"appearance.gate.{category}", type="color", default="",
            title_key=f"setting.appearance.gate.{category}",
            description_key="setting.appearance.gate.desc",
            section=SECTION_APPEARANCE, advanced=True,
            tags=("gate", "color", "閘", "顏色", "類別色", category),
        ))  # fmt: skip
    s.register(SettingSpec(
        id="appearance.accent", type="color", default=DEFAULT_ACCENT,
        title_key="setting.appearance.accent", description_key="setting.appearance.accent.desc",
        section=SECTION_APPEARANCE, tags=("accent", "color", "強調色", "顏色", "配色"),
    ))  # fmt: skip
    # 舊設定保留原先的配色與可編輯狀態，明確選色後才區分手動藍色和主題預設色。
    s.register(SettingSpec(
        id="appearance.accent_mode", type="enum", default="legacy", choices=("legacy", "theme", "manual"),
        title_key="appearance.accent.follow", section=SECTION_APPEARANCE, hidden=True,
        tags=("accent", "theme", "強調色", "主題"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="appearance.font_size", type="int", default=14, minimum=11, maximum=20,
        title_key="setting.appearance.font_size", description_key="setting.appearance.font_size.desc",
        section=SECTION_APPEARANCE, tags=("font", "size", "字型", "字級", "大小"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="appearance.radius", type="int", default=DEFAULT_RADIUS, minimum=0, maximum=24,
        title_key="setting.appearance.radius", description_key="setting.appearance.radius.desc",
        section=SECTION_APPEARANCE, page="settings.appearance",
        tags=("radius", "corner", "圓角", "卡片", "頁籤"),
    ))  # fmt: skip
    # 舊檔沒有模式時沿用原本的圓角選擇；明確切換後才保存 theme 或 manual。
    s.register(SettingSpec(
        id="appearance.radius_mode", type="enum", default="legacy", choices=("legacy", "theme", "manual"),
        title_key="appearance.radius.follow", section=SECTION_APPEARANCE, hidden=True,
        tags=("radius", "corner", "theme", "manual", "圓角", "跟隨主題", "手動"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="appearance.density", type="enum", default="standard",
        choices=("compact", "standard", "comfortable"),
        title_key="setting.appearance.density", description_key="setting.appearance.density.desc",
        section=SECTION_APPEARANCE, tags=("density", "spacing", "密度", "間距", "緊湊", "寬鬆"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="edit.angle_unit", type="enum", default="rad", choices=("rad", "deg"),
        title_key="setting.edit.angle_unit", description_key="setting.edit.angle_unit.desc",
        section=SECTION_GENERAL, tags=("angle", "unit", "degree", "radian", "角度", "單位", "弧度", "度"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="ui.language", type="enum", default="zh_TW", choices=("zh_TW", "en"),
        title_key="setting.ui.language", description_key="setting.ui.language.desc",
        section=SECTION_GENERAL, tags=("language", "語言"), requires_restart=True,
    ))  # fmt: skip
    s.register(SettingSpec(
        id="window.start_filled", type="bool", default=True,
        title_key="setting.window.start_filled", description_key="setting.window.start_filled.desc",
        section=SECTION_GENERAL, tags=("fullscreen", "maximize", "start", "全螢幕", "最大化", "啟動", "視窗"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="files.autosave", type="bool", default=True,
        title_key="setting.files.autosave", description_key="setting.files.autosave.desc",
        section=SECTION_GENERAL, tags=("autosave", "recovery", "自動儲存", "復原", "當機"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="files.autosave_interval", type="int", default=30, minimum=5, maximum=600,
        title_key="setting.files.autosave_interval",
        description_key="setting.files.autosave_interval.desc",
        section=SECTION_GENERAL, tags=("autosave", "interval", "自動儲存", "間隔", "秒"),
    ))  # fmt: skip


def _undo(ctx: CommandContext) -> None:
    ctx.app.document.undo()


def _redo(ctx: CommandContext) -> None:
    ctx.app.document.redo()


def _add_qubit(ctx: CommandContext) -> None:
    ctx.app.document.execute(AddQubit())


def _remove_qubit(ctx: CommandContext) -> None:
    ctx.app.document.execute(RemoveLastQubit())


def _set_theme(theme_id: str):
    def handler(ctx: CommandContext) -> None:
        ctx.app.settings.set_many({"appearance.theme": theme_id, "appearance.follow_system": False})

    return handler


def _toggle_setting(key: str):
    def handler(ctx: CommandContext) -> None:
        ctx.app.settings.set(key, not ctx.app.settings.get(key))

    return handler


def _toggle_density(ctx: CommandContext) -> None:
    s = ctx.app.settings
    s.set("ribbon.mode", "full" if s.get("ribbon.mode") == "compact" else "compact")


def _toggle_theme(ctx: CommandContext) -> None:
    s = ctx.app.settings
    user_themes = ctx.app.services.get("user_themes", {})  # 由主題引擎登記（GUI 才有）
    current = s.get("appearance.theme")
    if s.get("appearance.follow_system"):
        current = system_variant(current, ctx.app.services.get("system_theme_mode"))
    s.set_many(
        {
            "appearance.theme": opposite_theme(current, user_themes),
            "appearance.follow_system": False,
        }
    )


def _reload_settings(ctx: CommandContext) -> None:
    warnings = ctx.app.settings.load() + ctx.app.keymap.load()
    for warning in warnings:
        ctx.app.report_error("settings.reload", ValueError(warning))
    notify = ctx.app.services.get("notify_status")
    if notify is not None and not warnings:
        notify("status.settings_reloaded")


def _register_commands(api: PluginAPI) -> None:
    c = api.commands
    c.register(Command(
        id="view.toggle_amplitudes", title_key="cmd.view.toggle_amplitudes", category="cat.view",
        handler=_toggle_setting("ui.beginner_amplitudes"), in_menu=False,
        when=lambda ctx: ctx.app.settings.get("ui.mode") == "beginner",
        keywords=("statevector", "amplitude", "complex", "振幅", "複數", "入門"),
    ))  # fmt: skip
    c.register(Command(
        id="view.toggle_run_record", title_key="cmd.view.toggle_run_record", category="cat.view",
        handler=_toggle_setting("ui.beginner_record"), in_menu=False,
        when=lambda ctx: ctx.app.settings.get("ui.mode") == "beginner",
        keywords=("record", "version", "seed", "執行紀錄", "版本", "種子", "入門"),
    ))  # fmt: skip
    c.register(Command(
        id="view.toggle_gate_matrices", title_key="cmd.view.toggle_gate_matrices", category="cat.view",
        handler=_toggle_setting("ui.beginner_matrices"), in_menu=False,
        when=lambda ctx: ctx.app.settings.get("ui.mode") == "beginner",
        keywords=("gate", "matrix", "matrices", "閘", "矩陣", "入門"),
    ))  # fmt: skip
    c.register(Command(
        id="edit.undo", title_key="cmd.edit.undo", category="cat.edit", handler=_undo,
        default_keys=("Ctrl+Z",), when=lambda ctx: ctx.app.document.can_undo,
        keywords=("undo", "復原", "上一步", "撤銷"),
    ))  # fmt: skip
    c.register(Command(
        id="edit.redo", title_key="cmd.edit.redo", category="cat.edit", handler=_redo,
        default_keys=("Ctrl+Y", "Ctrl+Shift+Z"), when=lambda ctx: ctx.app.document.can_redo,
        keywords=("redo", "重做", "下一步"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.add_qubit", title_key="cmd.circuit.add_qubit", category="cat.circuit",
        handler=_add_qubit, keywords=("qubit", "量子位元", "新增", "add"),
        when=lambda c: c.app.document.model.num_qubits < MAX_QUBITS,  # 滿了就停用
    ))  # fmt: skip
    c.register(Command(
        id="circuit.remove_qubit", title_key="cmd.circuit.remove_qubit", category="cat.circuit",
        handler=_remove_qubit, when=lambda ctx: ctx.app.document.model.num_qubits > 1,
        keywords=("qubit", "量子位元", "移除", "刪除", "remove"),
    ))  # fmt: skip
    c.register(Command(
        id="ribbon.toggle_density", title_key="cmd.ribbon.toggle_density", category="cat.view",
        handler=_toggle_density,
        keywords=("ribbon", "compact", "toolbar", "功能區", "精簡", "完整", "工具列"),
    ))  # fmt: skip
    c.register(Command(
        id="view.toggle_theme", title_key="cmd.view.toggle_theme", category="cat.view",
        handler=_toggle_theme, default_keys=("Ctrl+Alt+T",),
        keywords=("theme", "dark", "light", "主題", "深色", "淺色", "夜間模式"),
    ))  # fmt: skip
    # 每個內建主題一個命令（命令面板搜「主題」「高對比」「紙本」都找得到）；使用者匯入的主題從外觀設定選
    theme_keywords = {
        "light": ("light", "淺色", "白天"),
        "dark": ("dark", "深色", "夜間"),
        "high-contrast-light": ("high contrast", "高對比", "淺色", "弱視"),
        "high-contrast-dark": ("high contrast", "高對比", "深色", "弱視"),
        "paper": ("paper", "紙本", "報告", "列印", "白底"),
        "studio-light": ("studio", "工作室", "淺色", "light", "預設"),
        "studio-dark": ("studio", "工作室", "深色", "dark"),
        "clay-light": ("clay", "陶土", "淺色", "light", "米色"),
        "clay-dark": ("clay", "陶土", "深色", "dark"),
        "emerald-light": ("emerald", "翡翠", "淺色", "light", "綠色"),
        "emerald-dark": ("emerald", "翡翠", "深色", "dark", "綠色"),
        "mono-dark": ("mono", "單色", "深色", "dark"),
        "orbit-light": ("orbit", "太空", "淺色", "light"),
        "orbit-dark": ("orbit", "太空", "深色", "dark"),
        "arcade-light": ("arcade", "遊戲", "淺色", "light"),
        "arcade-dark": ("arcade", "遊戲", "深色", "dark"),
        "aurum-dark": ("aurum", "曜金", "lamborghini", "藍寶堅尼", "深色", "dark"),
        "sable-dark": ("sable", "夜幕", "bugatti", "布加迪", "深色", "dark"),
        "rosso-dark": ("rosso", "烈紅", "ferrari", "法拉利", "深色", "dark"),
        "apex-dark": ("apex", "競速藍", "bmw m", "寶馬", "深色", "dark", "bmw", "bmw-m"),
        "cove-light": ("cove", "青灣", "perplexity", "孔雀綠", "淺色", "light"),
        "folio-light": ("folio", "紙墨", "openai", "黑白", "淺色", "light"),
        "halo-light": ("halo", "天光", "gemini", "雙子星", "淺色", "light"),
        "tide-light": ("tide", "藍潮", "deepseek", "深度求索", "淺色", "light"),
        # 只搜 DeepSeek 時優先顯示首頁的淺色款；輸入 Harness 仍可直達產品頁的深色款。
        "tide-dark": (
            "tide",
            "藍潮",
            "tide deepseek harness",
            "harness",
            "深度求索",
            "深色",
            "dark",
        ),
    }
    for theme_id in BUILTIN_THEMES:
        c.register(Command(
            id=f"view.theme_{theme_id.replace('-', '_')}",
            title_key=f"cmd.view.theme_{theme_id.replace('-', '_')}", category="cat.view",
            handler=_set_theme(theme_id), in_menu=False,
            keywords=("theme", "主題", *theme_keywords[theme_id]),
        ))  # fmt: skip
    bloch_keywords = {
        "grid": ("經緯線", "格線", "grid"),
        "axes": ("座標軸", "軸", "axes"),
        "labels": ("標籤", "label", "|0>", "|1>"),
        "values": ("數值", "θ", "φ", "純度", "purity"),
    }
    for name in BLOCH_TOGGLES:
        c.register(Command(
            id=f"bloch.toggle_{name}", title_key=f"cmd.bloch.toggle_{name}", category="cat.view",
            handler=_toggle_setting(f"bloch.show_{name}"), in_menu=False,
            keywords=("bloch", "sphere", "布洛赫球", "球", "顯示", "隱藏", *bloch_keywords[name]),
        ))  # fmt: skip
    c.register(Command(
        id="settings.reload", title_key="cmd.settings.reload", category="cat.settings",
        handler=_reload_settings, keywords=("reload", "refresh", "強調色", "重新整理", "設定檔"),
    ))  # fmt: skip


def register(api: PluginAPI) -> None:
    from qcs.app import builtin_circuit, builtin_inspector

    _register_settings(api)
    _register_commands(api)
    builtin_circuit.register(api)
    builtin_inspector.register(api)
