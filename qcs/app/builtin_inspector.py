"""電路檢視器的設定與命令（不需要 Qt）。介面上的每個動作都是命令，才能自訂快捷鍵。"""

from __future__ import annotations

from collections.abc import Callable

from qcs.app.commands import Command, CommandContext
from qcs.app.plugins import PluginAPI
from qcs.app.settings import SettingSpec
from qcs.app.step_inspector import (
    MODE_BEFORE_AFTER,
    MODE_IDEAL_NOISY,
    MODE_PINNED,
    SPEEDS,
    StepInspector,
    inspector_of,
)
from qcs.core.inspector import IDEAL, NOISY
from qcs.core.inspector.entanglement import ENTROPY, MEASURES, NEGATIVITY

PANEL_ID = "results.steps"
SECTION_RESULTS = "section.results"


def _show(ctx: CommandContext) -> StepInspector:
    """命令一律先把面板叫出來（沒開面板時看不到游標在哪）。"""
    show = ctx.app.services.get("show_panel")
    if show is not None:
        show(PANEL_ID)
    return inspector_of(ctx.app)


def _act(fn: Callable[[StepInspector], None]) -> Callable[[CommandContext], None]:
    def handler(ctx: CommandContext) -> None:
        fn(_show(ctx))

    return handler


def _step_speed(ctx: CommandContext, direction: int) -> None:
    current = str(ctx.app.settings.get("inspect.speed"))
    i = SPEEDS.index(current) if current in SPEEDS else 1
    ctx.app.settings.set("inspect.speed", SPEEDS[max(0, min(len(SPEEDS) - 1, i + direction))])


def _can_optimize(ctx: CommandContext, only_selected: bool) -> bool:
    insp = inspector_of(ctx.app)
    return insp.selected_hint is not None if only_selected else bool(insp.hints())


def register(api: PluginAPI) -> None:
    api.settings.register(SettingSpec(
        id="inspect.speed", type="enum", default="1", choices=SPEEDS,
        title_key="setting.inspect.speed", description_key="setting.inspect.speed.desc",
        section=SECTION_RESULTS, tags=("inspector", "playback", "speed", "檢視器", "播放", "速度"),
    ))  # fmt: skip

    api.settings.register(SettingSpec(
        id="inspect.sync_panels", type="bool", default=True,
        title_key="setting.inspect.sync_panels", description_key="setting.inspect.sync_panels.desc",
        section=SECTION_RESULTS,
        tags=("inspector", "sync", "檢視器", "同步", "狀態向量", "布洛赫球", "面板"),
    ))  # fmt: skip

    api.settings.register(SettingSpec(
        id="inspect.curve_measure", type="enum", default=ENTROPY, choices=MEASURES,
        title_key="setting.inspect.curve_measure",
        description_key="setting.inspect.curve_measure.desc", section=SECTION_RESULTS,
        tags=("inspector", "entanglement", "entropy", "negativity", "檢視器", "糾纏", "熵", "負性"),
    ))  # fmt: skip

    def ready(ctx: CommandContext) -> bool:
        return inspector_of(ctx.app).num_steps > 0

    c = api.commands
    for cid, fn, keys, words in (
        ("inspect.step_next", lambda s: s.next(), ("Alt+Right",), ("next", "下一步", "單步")),
        ("inspect.step_prev", lambda s: s.prev(), ("Alt+Left",), ("previous", "上一步", "單步")),
        ("inspect.step_reset", lambda s: s.reset(), ("Alt+Home",), ("reset", "初始", "回到開頭")),
        ("inspect.step_end", lambda s: s.end(), ("Alt+End",), ("end", "最後", "跳到結尾")),
        (
            "inspect.play_toggle",
            lambda s: s.toggle_play(),
            ("Ctrl+Alt+P",),
            ("play", "pause", "播放", "暫停"),
        ),
        (
            "inspect.mode_before_after",
            lambda s: s.set_mode(MODE_BEFORE_AFTER),
            (),
            ("before", "after", "前後", "比較"),
        ),
        (
            "inspect.mode_ideal_noisy",
            lambda s: s.set_mode(MODE_IDEAL_NOISY),
            (),
            ("ideal", "noisy", "理想", "雜訊", "比較"),
        ),
        (
            "inspect.mode_pinned",
            lambda s: s.set_mode(MODE_PINNED),
            (),
            ("pinned", "base", "compare", "two steps", "固定基準", "任意兩步", "比較"),
        ),
        (
            "inspect.pin_base",
            lambda s: s.pin_base(),
            ("Ctrl+Alt+B",),
            ("pin", "base", "baseline", "設為基準", "固定", "基準", "比較"),
        ),
    ):
        c.register(Command(
            id=cid, title_key=f"cmd.{cid}", category="cat.simulation", handler=_act(fn),
            default_keys=keys, when=ready,
            keywords=("inspector", "step", "檢視器", "逐步", *words),
        ))  # fmt: skip
    c.register(Command(
        id="inspect.release", title_key="cmd.inspect.release", category="cat.simulation",
        handler=lambda ctx: inspector_of(ctx.app).release(),
        when=lambda ctx: inspector_of(ctx.app).engaged,
        keywords=("inspector", "release", "last", "檢視器", "回到最後", "結果", "同步"),
    ))  # fmt: skip
    c.register(Command(
        id="inspect.toggle_sync", title_key="cmd.inspect.toggle_sync", category="cat.simulation",
        handler=lambda ctx: ctx.app.settings.set(
            "inspect.sync_panels", not ctx.app.settings.get("inspect.sync_panels")
        ),
        keywords=("inspector", "sync", "檢視器", "同步", "面板", "開關"),
    ))  # fmt: skip
    for cid, kind in (("inspect.pinned_ideal", IDEAL), ("inspect.pinned_noisy", NOISY)):
        c.register(Command(
            id=cid, title_key=f"cmd.{cid}", category="cat.simulation",
            handler=_act(lambda s, k=kind: s.set_pinned_kind(k)), when=ready,
            in_menu=False,  # 面板上固定基準旁的「理想｜雜訊」切換；只放命令面板
            keywords=("inspector", "pinned", "base", "ideal", "noisy", "檢視器", "固定基準",
                      "理想", "雜訊", "比較"),
        ))  # fmt: skip
    for cid, measure in (
        ("inspect.curve_entropy", ENTROPY),
        ("inspect.curve_negativity", NEGATIVITY),
    ):
        c.register(Command(
            id=cid, title_key=f"cmd.{cid}", category="cat.simulation",
            handler=lambda ctx, m=measure: ctx.app.settings.set("inspect.curve_measure", m),
            in_menu=False,  # 「糾纏」頁上的切換；和布洛赫球的顯示切換一樣只放命令面板
            keywords=("inspector", "entanglement", "curve", "檢視器", "糾纏", "曲線", "熵", "負性"),
        ))  # fmt: skip
    c.register(Command(
        id="inspect.toggle_gate_breakpoint", title_key="cmd.inspect.toggle_gate_breakpoint",
        category="cat.simulation",
        handler=_act(lambda s: s.toggle_gate_breakpoint()),
        when=lambda ctx: inspector_of(ctx.app).step >= 1,
        default_keys=("Ctrl+Alt+K",),
        in_menu=False,  # 「檢查」頁上的按鈕；游標在第 0 步（初始態）時沒有閘可以設
        keywords=("inspector", "breakpoint", "檢視器", "斷點", "停下", "逐步"),
    ))  # fmt: skip
    for cid, only_selected in (
        ("inspect.optimize_selected", True),
        ("inspect.optimize_all", False),
    ):
        c.register(Command(
            id=cid, title_key=f"cmd.{cid}", category="cat.simulation",
            handler=lambda ctx, o=only_selected: _show(ctx).apply_hints(only_selected=o),
            when=lambda ctx, o=only_selected: _can_optimize(ctx, o),
            in_menu=False,  # 「最佳化」頁上的按鈕；只放命令面板
            keywords=("inspector", "optimize", "cancel", "merge", "檢視器", "最佳化", "抵消", "合併"),
        ))  # fmt: skip
    for cid, direction in (("inspect.speed_up", 1), ("inspect.speed_down", -1)):
        c.register(Command(
            id=cid, title_key=f"cmd.{cid}", category="cat.simulation",
            handler=lambda ctx, d=direction: _step_speed(ctx, d),
            keywords=("inspector", "speed", "播放", "速度", "檢視器"),
        ))  # fmt: skip
