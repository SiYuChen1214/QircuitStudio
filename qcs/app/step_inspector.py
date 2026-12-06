"""電路檢視器的狀態（不含 Qt）：目前看哪一步、哪個模式、哪個位元，以及背景算好的時間軸。

- 時間軸（Timeline）由背景執行緒算，結果帶 revision；到達時文件已經改了就丟棄（鐵則 7）。
  步驟切換、播放都只是查表，不重新模擬。
- 游標（step）是「執行完幾個操作」：0＝初始態，N＝全部做完。畫布上點閘會把游標移到那個閘
  之後；點空白處移到那一欄之後。
- 播放（playing）只是狀態旗標，計時器在介面層；速度存在設定 inspect.speed。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from qcs.core.events import Signal
from qcs.core.inspector import IDEAL, NOISY, StateDelta, StateSnapshot, Timeline

if TYPE_CHECKING:
    from qcs.app.context import AppContext

MODE_BEFORE_AFTER = "before_after"
MODE_IDEAL_NOISY = "ideal_noisy"
MODES = (MODE_BEFORE_AFTER, MODE_IDEAL_NOISY)
SPEEDS = ("0.5", "1", "2", "4")

# 狀態：empty（沒有操作）、loading（背景計算中）、ready、error（計算失敗，附原因）、
# toolarge（位元數超過上限）
EMPTY, LOADING, READY, ERROR, TOOLARGE = "empty", "loading", "ready", "error", "toolarge"


@dataclass(frozen=True)
class StepOverride:
    """其他分析面板要顯示的「游標那一步」的態（取代最後的結果）。

    ideal：純態是一維的狀態向量，測量／重置之後的整體態是二維的密度矩陣；
    noisy：同一步的雜訊態（密度矩陣），雜訊關閉或位元太多時是 None。"""

    step: int
    total: int
    ideal: np.ndarray
    noisy: np.ndarray | None


@dataclass(frozen=True)
class PairView:
    """目前畫面上的一對態：左（前／理想）與右（後／雜訊）。任何一邊沒有就是 None（顯示 N/A）。"""

    mode: str
    step: int
    left: StateSnapshot | None
    right: StateSnapshot | None
    delta: StateDelta | None
    left_label: str  # i18n 鍵
    right_label: str
    reason: str | None  # 缺資料的原因：condition / size / off / initial


class StepInspector:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.timeline: Timeline | None = None
        self.status = EMPTY
        self.error: str | None = None
        self.step = 0
        self.mode = MODE_BEFORE_AFTER
        self.qubit = 0
        self.playing = False
        self._override_key: tuple | None = None
        # 使用者動過游標之後為 True：就算切去看別的分頁（檢視器面板被蓋住），其他面板也繼續顯示游標那一步；
        # 按其他面板上的「回到最後結果」或關掉檢視器面板才解除
        self.engaged = False
        self.changed = Signal()  # 任何顯示會變的事
        self.timeline_changed = Signal()  # 新的時間軸（或狀態）到了
        self.active = False  # 檢視器面板開著時才會跟著選取、點畫布空白處移動游標
        self._pair: PairView | None = None  # 同一個（時間軸, 步驟, 模式）只組一次
        self._pair_key: tuple | None = None
        self._following = False
        ctx.document.changed.connect(self._on_document_changed)
        ctx.selection.changed.connect(self._on_selection_changed)
        self._on_document_changed(ctx.document.revision)

    def _notify(self) -> None:
        self.changed.emit()
        # 其他面板顯示的態變了（游標移動、開關同步、時間軸換新）：叫它們重畫
        ov = self.override()
        key = None if ov is None else (ov.step, id(self.timeline), ov.noisy is not None, self.mode)
        if key != self._override_key:
            self._override_key = key
            self.ctx.results.statevector_changed.emit()
            self.ctx.results.changed.emit()

    @property
    def listening(self) -> bool:
        """要不要回應畫布上的選取、空白處單擊：面板看得到，或使用者正在用它。"""
        return self.active or self.engaged

    def release(self) -> None:
        """回到「其他面板顯示最後結果」：游標移到最後一步並解除同步。"""
        self.engaged = False
        self.playing = False
        self.step = self.last_step
        self._notify()

    def set_active(self, on: bool) -> None:
        """檢視器面板顯示／隱藏：只有開著的時候，其他面板才跟著游標。"""
        if on != self.active:
            self.active = on
            self._notify()

    # ── 時間軸 ─────────────────────────────────────────
    @property
    def num_steps(self) -> int:
        return len(self.ctx.document.model.operations)

    @property
    def last_step(self) -> int:
        """游標可以走到的最後一步（被條件擋住時，只到最後一個有狀態的步驟）。"""
        return self.timeline.last_step if self.timeline is not None else self.num_steps

    def _on_document_changed(self, _revision: int) -> None:
        model = self.ctx.document.model
        n = self.num_steps
        self.step = min(self.step, n)
        self.qubit = min(self.qubit, max(model.num_qubits - 1, 0))
        if n == 0:
            self.timeline, self.status, self.playing, self.error = None, EMPTY, False, None
        elif self.timeline is not None and self.timeline.revision == self.ctx.document.revision:
            self.status = READY
        else:
            # 舊的時間軸已不對：保留它（畫面不閃），標示成計算中，等新的到
            self.status = LOADING
            self.error = None
        self._notify()

    def accept(self, revision: int, timeline: Timeline | None, error: str | None = None) -> bool:
        """接受背景算好的結果；revision 對不上目前文件就丟棄。"""
        if revision != self.ctx.document.revision:
            return False
        if self.num_steps == 0:
            self.timeline, self.status, self.error = None, EMPTY, None
        elif timeline is None:
            self.timeline, self.error = None, error
            self.status = TOOLARGE if error == "size" else ERROR
            self.playing = False
        else:
            self.timeline, self.status, self.error = timeline, READY, None
            self.step = min(self.step, timeline.last_step)
        self.timeline_changed.emit()
        self._notify()
        return True

    def invalidate(self) -> None:
        """雜訊設定改了：目前的時間軸不再適用，等重算。"""
        if self.num_steps > 0:
            self.status = LOADING
            self._notify()

    def needs_build(self) -> bool:
        return self.num_steps > 0 and self.status == LOADING

    # ── 游標 ───────────────────────────────────────────
    def set_step(self, step: int, *, stop_playing: bool = True) -> None:
        if stop_playing and self.playing:
            self.playing = False
        self.engaged = True
        self.step = max(0, min(int(step), self.last_step))
        self._notify()

    def next(self) -> None:
        self.set_step(self.step + 1)

    def prev(self) -> None:
        self.set_step(self.step - 1)

    def reset(self) -> None:
        self.set_step(0)

    def end(self) -> None:
        self.set_step(self.last_step)

    def tick(self) -> bool:
        """播放的一格：前進一步；到最後一步就停下並回傳 False。"""
        if self.step >= self.last_step:
            self.set_playing(False)
            return False
        self.engaged = True
        self.step += 1
        if self.step >= self.last_step:
            self.playing = False
        self._notify()
        return self.playing

    def set_playing(self, on: bool) -> None:
        if on and self.status != READY:
            return
        if on:
            self.engaged = True
        if on and self.step >= self.last_step:
            self.step = 0  # 在最後一步按播放：從頭來過
        if on != self.playing:
            self.playing = on
        self._notify()

    def toggle_play(self) -> None:
        self.set_playing(not self.playing)

    def set_mode(self, mode: str) -> None:
        if mode in MODES and mode != self.mode:
            self.mode = mode
            self._notify()

    def set_qubit(self, qubit: int) -> None:
        qubit = max(0, min(int(qubit), self.ctx.document.model.num_qubits - 1))
        if qubit != self.qubit:
            self.qubit = qubit
            self._notify()

    @property
    def speed(self) -> float:
        return float(self.ctx.settings.get("inspect.speed"))

    @property
    def interval_ms(self) -> int:
        """播放的間隔：1× 是每步 800 毫秒。"""
        return int(800 / self.speed)

    # ── 和畫布連動 ─────────────────────────────────────
    def _on_selection_changed(self) -> None:
        if not self.listening or self._following or self.timeline is None:
            return
        ids = self.ctx.selection.ids
        if len(ids) != 1 or self.timeline.revision != self.ctx.document.revision:
            return
        step = self.timeline.step_of_op(next(iter(ids)))
        if step is not None and step <= self.timeline.last_step:
            self.set_step(step)

    def go_to_column(self, column: int) -> None:
        """畫布空白處：執行完那一欄（含）之前的所有操作。"""
        if self.timeline is None or self.timeline.revision != self.ctx.document.revision:
            return
        self.set_step(self.timeline.step_after_column(column))

    def current_column(self) -> int | None:
        """游標所在的欄（畫布上畫標線用）：剛執行完的那個操作所在的欄；第 0 步是 −1。"""
        tl = self.timeline
        if tl is None or tl.revision != self.ctx.document.revision:
            return None
        if self.step == 0:
            return -1
        return tl.steps[min(self.step, tl.num_steps) - 1].column

    def marker_is_partial(self) -> bool:
        """游標停在一欄的中間（同一欄還有操作沒執行）：畫布上的標線不能暗示整欄都做完了。"""
        tl = self.timeline
        if tl is None or self.step == 0 or self.step >= tl.num_steps:
            return False
        return tl.steps[self.step].column == tl.steps[self.step - 1].column

    def current_op_id(self) -> int | None:
        tl = self.timeline
        if tl is None or self.step == 0 or tl.revision != self.ctx.document.revision:
            return None
        return tl.steps[self.step - 1].op_id

    # ── 其他面板同步 ───────────────────────────────────
    def sync_enabled(self) -> bool:
        return bool(self.ctx.settings.get("inspect.sync_panels"))

    def override(self) -> StepOverride | None:
        """使用者動過游標、算好了、而且游標不在最後一步時，其他面板改顯示游標那一步的態。

        在最後一步（或沒有算好、編輯後重算中）一律回傳 None：其他面板維持原本的行為，
        也就是「測量前的最後結果」與含雜訊的執行結果，不會和已有的行為衝突。"""
        tl = self.timeline
        if (
            not self.engaged
            or not self.sync_enabled()
            or tl is None
            or self.status != READY
            or tl.revision != self.ctx.document.revision
            or (self.step >= tl.num_steps and tl.blocked_reason is None)
            or not tl.available(self.step, IDEAL)
        ):
            return None
        noisy = tl.state(self.step, NOISY) if tl.available(self.step, NOISY) else None
        return StepOverride(self.step, tl.num_steps, tl.state(self.step, IDEAL), noisy)

    # ── 目前畫面的資料 ─────────────────────────────────
    def pair(self) -> PairView | None:
        tl = self.timeline
        if tl is None:
            return None
        key = (tl, self.step, self.mode)
        cached = self._pair_key
        if (
            self._pair is not None
            and cached is not None
            and cached[0] is tl
            and cached[1:] == key[1:]
        ):
            return self._pair
        self._pair = self._make_pair(tl)
        self._pair_key = key
        return self._pair

    def _make_pair(self, tl: Timeline) -> PairView:
        step = min(self.step, tl.last_step)
        if self.mode == MODE_IDEAL_NOISY:
            if not tl.has_noisy:
                return PairView(
                    self.mode,
                    step,
                    tl.snapshot(step, IDEAL),
                    None,
                    None,
                    "inspect.side.ideal",
                    "inspect.side.noisy",
                    tl.noisy_reason,
                )
            return PairView(
                self.mode,
                step,
                tl.snapshot(step, IDEAL),
                tl.snapshot(step, NOISY),
                tl.ideal_vs_noisy(step),
                "inspect.side.ideal",
                "inspect.side.noisy",
                None,
            )
        right = tl.snapshot(step, IDEAL)
        if step == 0:
            return PairView(
                self.mode,
                0,
                None,
                right,
                None,
                "inspect.side.before",
                "inspect.side.after",
                "initial",
            )
        return PairView(
            self.mode,
            step,
            tl.snapshot(step - 1, IDEAL),
            right,
            tl.before_after(step),
            "inspect.side.before",
            "inspect.side.after",
            None,
        )

    def stage(self, step: int | None = None) -> str:
        """游標這一步是什麼性質的態（面板上標示，避免把中間態、測量後的整體態和最終輸出混在一起）：

        initial（初始態）、intermediate（測量前的中間態，純態）、ensemble（做過測量或重置之後的
        「所有結果的平均」整體態）、final（做完所有操作、還沒測量的最終態；尚未取樣）。
        取樣得到的計數是另一回事：只出現在機率頁的最後一步，標明是 shots 的估計。"""
        tl = self.timeline
        step = self.step if step is None else step
        if tl is None or step <= 0:
            return "initial"
        done = tl.steps[: min(step, tl.num_steps)]
        if any(s.gate in ("measure", "reset") for s in done):
            return "ensemble"
        return "final" if step >= tl.num_steps else "intermediate"

    def blocked_reason(self) -> str | None:
        tl = self.timeline
        return tl.blocked_reason if tl is not None else None


def displayed_ideal(ctx: AppContext) -> np.ndarray | None:
    """各面板要顯示的理想態：逐步檢視同步中就是游標那一步，否則是最後的精確狀態向量。"""
    inspector = ctx.services.get("step_inspector")
    override = inspector.override() if inspector is not None else None
    return override.ideal if override is not None else ctx.results.statevector


def displayed_noisy(ctx: AppContext) -> np.ndarray | None:
    """各面板要顯示的雜訊態（密度矩陣）：同步中是游標那一步（可能沒有），否則是執行結果的 ρ。"""
    inspector = ctx.services.get("step_inspector")
    override = inspector.override() if inspector is not None else None
    if override is not None:
        return override.noisy
    result = ctx.results.result
    return result.density_matrix if result is not None else None


def inspector_of(ctx: AppContext) -> StepInspector:
    """每個 AppContext 一份（第一次要用時建立）。"""
    found = ctx.services.get("step_inspector")
    if found is None:
        found = StepInspector(ctx)
        ctx.services["step_inspector"] = found
    return found
