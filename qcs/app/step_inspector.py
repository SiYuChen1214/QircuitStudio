"""電路檢視器的狀態（不含 Qt）：目前看哪一步、哪個模式、哪個位元，以及背景算好的時間軸。

- 時間軸（Timeline）由背景執行緒算，結果帶 revision；到達時文件已經改了就丟棄（鐵則 7）。
  步驟切換、播放都只是查表，不重新模擬。
- 游標（step）是「執行完幾個操作」：0＝初始態，N＝全部做完。畫布上點閘會把游標移到那個閘
  之後；點空白處移到那一欄之後。
- 播放（playing）只是狀態旗標，計時器在介面層；速度存在設定 inspect.speed。
- 三種比較模式：前／後（這個操作作用前後）、理想／雜訊（同一步）、固定基準（任意兩步：
  基準 base_step 對游標 step，例如第 3 步對第 15 步；階段 5f）。
- 糾纏曲線（階段 5f）：整條電路每一步對二分 A｜B 的子系統熵與對數負性，在背景算
  （gui/jobs/inspector_job.py 的 CurveJob），結果用（時間軸, 二分）當鍵，對不上就丟棄。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from qcs.app.edits import ApplyOptimization
from qcs.core.events import Signal
from qcs.core.inspector import (
    IDEAL,
    NOISY,
    StateDelta,
    StateSnapshot,
    Timeline,
    checks,
    execution_order,
    optimize,
)
from qcs.core.inspector.entanglement import (
    ENTROPY,
    MEASURES,
    EntanglementCurve,
    default_partition,
    valid_partition,
)
from qcs.core.messages import lmsg

if TYPE_CHECKING:
    from qcs.app.context import AppContext

MODE_BEFORE_AFTER = "before_after"
MODE_IDEAL_NOISY = "ideal_noisy"
MODE_PINNED = "pinned"  # 固定基準：任意兩步比較
MODES = (MODE_BEFORE_AFTER, MODE_IDEAL_NOISY, MODE_PINNED)
PINNED_KINDS = (IDEAL, NOISY)  # 固定基準比的是兩步的理想態，還是兩步的雜訊態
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
    left_label: str  # i18n 鍵（可以有 {step} 參數：固定基準模式的「基準 · 第 3 步」）
    right_label: str
    reason: str | None  # 缺資料的原因：condition / size / off / initial
    left_step: int | None = None  # 左右各是第幾步（標籤的 {step}）
    right_step: int | None = None


@dataclass(frozen=True)
class BreakHit:
    """播放在哪一步因為哪些斷點停下（面板的狀態列用；游標離開那一步就不顯示）。"""

    step: int
    ids: tuple[int, ...]


@dataclass(frozen=True)
class CurveData:
    """糾纏曲線的結果：理想一條，有雜訊態時再一條。"""

    subsystem: tuple[int, ...]
    ideal: EntanglementCurve
    noisy: EntanglementCurve | None


class StepInspector:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.timeline: Timeline | None = None
        self.status = EMPTY
        self.error: str | None = None
        self.step = 0
        self.mode = MODE_BEFORE_AFTER
        self.base_step = 0  # 固定基準模式的基準步驟
        self.pinned_kind = (
            IDEAL  # 使用者選的；這份時間軸沒有雜訊態時退回理想（見 pinned_effective_kind）
        )
        self.qubit = 0
        self.playing = False
        self._partition: tuple[int, ...] | None = None  # 糾纏曲線的 A；None＝預設
        self.curve: CurveData | None = None
        self.curve_error: str | None = None
        self._curve_key: tuple | None = None  # curve／curve_error 屬於哪個（時間軸, 二分）
        # 每份收下的時間軸一個流水號：曲線的鍵不能用 id()，舊的時間軸被回收後位址可能重複
        self._timeline_serial = 0
        self.curve_changed = Signal()  # 曲線算好了、或二分改了（要重算）
        # 檢查（階段 5f 第 2 批）：斷點與斷言存在專案檔裡（第 6 版），改它們不會動 revision
        self.breakpoints: list[checks.Breakpoint] = []
        self.assertions: list[checks.Assertion] = []
        self._next_check_id = 1
        self._checks_version = 0  # 斷點、斷言、電路任何一個變了就加 1：斷言結果的快取鍵
        self.base_pinned = False  # 使用者有沒有按過圖釘（沒按過就不存基準）
        self.break_hit: BreakHit | None = None
        self.checks_changed = Signal()
        self._hints_cache: tuple[int, list[optimize.Hint]] | None = None
        self.selected_hint: int | None = None
        self._assertion_cache: tuple[tuple[int, int], list] | None = None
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
        self._document_revision = -1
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

    def _on_document_changed(self, revision: int) -> None:
        if revision == self._document_revision:
            self._notify()  # 設定或存檔標記變更，不重設時間軸的狀態。
            return
        self._document_revision = revision
        model = self.ctx.document.model
        n = self.num_steps
        self.step = min(self.step, n)
        self.base_step = min(self.base_step, n)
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
            self._timeline_serial += 1
            self.step = min(self.step, timeline.last_step)
            self.base_step = min(self.base_step, timeline.last_step)
        self.timeline_changed.emit()
        self.curve_changed.emit()  # 新的時間軸：舊的曲線不再適用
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
        self.break_hit = None
        hits = self._breakpoint_hits()
        if hits:  # 條件第一次成立的那一步：停在這裡（不多走一步）
            self.playing = False
            self.break_hit = BreakHit(self.step, tuple(b.id for b in hits))
        elif self.step >= self.last_step:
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

    def pin_base(self, step: int | None = None) -> None:
        """把目前這一步（或指定的步）設成基準，並切到固定基準模式：之後移動游標都和它比。"""
        step = self.step if step is None else step
        step = max(0, min(int(step), self.last_step, self.num_steps))
        if self.base_pinned and self.base_step == step:
            self.set_mode(MODE_PINNED)
            return
        self.base_step = step
        self.base_pinned = True
        self.mode = MODE_PINNED
        self.ctx.document.touch_extras()

    @property
    def pinned_effective_kind(self) -> str:
        """固定基準實際用的態：選了雜訊、而且這份時間軸有雜訊態，才是雜訊；否則理想。"""
        tl = self.timeline
        if self.pinned_kind == NOISY and tl is not None and tl.has_noisy:
            return NOISY
        return IDEAL

    def set_pinned_kind(self, kind: str) -> None:
        """固定基準要比理想態還是雜訊態。順便切到固定基準模式：選了才看得到差別。"""
        if kind not in PINNED_KINDS:
            return
        if kind == self.pinned_kind:
            self.set_mode(MODE_PINNED)
            return
        self.pinned_kind = kind
        self.mode = MODE_PINNED
        self.ctx.document.touch_extras()

    # ── 最佳化提示（階段 5f 第 3 批）──────────────────
    def hints(self) -> list[optimize.Hint]:
        """目前電路裡可抵消、可合併的相鄰閘；同一個 revision 只找一次。"""
        revision = self.ctx.document.revision
        if self._hints_cache is None or self._hints_cache[0] != revision:
            self._hints_cache = (revision, optimize.find_hints(self.ctx.document.model))
        return self._hints_cache[1]

    def select_hint(self, index: int | None) -> None:
        """面板上點了第 index 筆提示：畫布上高亮那兩個閘（用一般的選取，沒有新的畫布程式）。"""
        hints = self.hints()
        self.selected_hint = index if index is not None and 0 <= index < len(hints) else None
        ids = set(hints[self.selected_hint].op_ids) if self.selected_hint is not None else set()
        self.ctx.selection.set(ids)

    def apply_hints(self, *, only_selected: bool) -> int:
        """套用提示（一次編輯，Undo 一次全部還原）；回傳套用了幾筆。"""
        hints = self.hints()
        if only_selected:
            hints = [hints[self.selected_hint]] if self.selected_hint is not None else []
        if not hints:
            raise ValueError(lmsg("core.inspector.optimize.01"))
        self.ctx.document.execute(ApplyOptimization(hints))
        self.selected_hint = None
        return len(hints)

    # ── 檢查：條件式斷點與量子態斷言 ──────────────────
    def _breakpoint_hits(self) -> list[checks.Breakpoint]:
        tl = self.timeline
        if tl is None or tl.revision != self.ctx.document.revision or not self.breakpoints:
            return []
        return checks.breakpoint_hits(self.breakpoints, tl, self.step, self.partition)

    def op_id_at(self, step: int) -> int | None:
        """第 step 步是哪個閘（0＝初始態，沒有閘；超出範圍也是 None）。"""
        model = self.ctx.document.model
        if not 1 <= step <= len(model.operations):
            return None
        return model.operations[execution_order(model)[step - 1]].id

    def step_of_op_id(self, op_id: int | None) -> int | None:
        """op_id 對應第幾步（None＝初始態＝0；閘不見了＝None）。"""
        if op_id is None:
            return 0
        model = self.ctx.document.model
        for position, index in enumerate(execution_order(model), start=1):
            if model.operations[index].id == op_id:
                return position
        return None

    def _touch_checks(self) -> None:
        """斷點或斷言改了：專案有未存變更（不動 revision，時間軸與結果都不用重算）。"""
        self._checks_version += 1
        self.break_hit = None
        self.ctx.document.touch_extras()
        self.checks_changed.emit()

    @staticmethod
    def _require_room(items: list) -> None:
        """斷點與斷言各有自己的上限：一份滿了不影響另一份。"""
        if len(items) >= checks.MAX_ITEMS:
            raise ValueError(lmsg("core.inspector.checks.12", limit=checks.MAX_ITEMS))

    def _new_check_id(self) -> int:
        self._next_check_id += 1
        return self._next_check_id - 1

    def add_condition(self, text: str, state: str = IDEAL) -> checks.Breakpoint:
        """新增條件式斷點；寫不通就丟 ValueError（白話訊息），清單不動。"""
        checks.parse_condition(text, self.ctx.document.model.num_qubits)
        self._require_room(self.breakpoints)
        bp = checks.Breakpoint(
            self._new_check_id(), checks.KIND_CONDITION, text.strip(), None, state
        )
        self.breakpoints.append(bp)
        self._touch_checks()
        return bp

    def toggle_gate_breakpoint(self, step: int | None = None) -> bool:
        """在游標（或指定）這一步之後設／取消「停在這個閘」的斷點。回傳 True＝新增、False＝取消。"""
        op_id = self.op_id_at(self.step if step is None else step)
        if op_id is None:
            raise ValueError(lmsg("app.step_inspector.01"))
        for bp in self.breakpoints:
            if bp.kind == checks.KIND_GATE and bp.op_id == op_id:
                self.breakpoints.remove(bp)
                self._touch_checks()
                return False
        self._require_room(self.breakpoints)
        self.breakpoints.append(
            checks.Breakpoint(self._new_check_id(), checks.KIND_GATE, "", op_id)
        )
        self._touch_checks()
        return True

    def _find(self, items: list, item_id: int):
        for item in items:
            if item.id == item_id:
                return item
        raise KeyError(item_id)

    def update_breakpoint(
        self, item_id: int, *, text: str | None = None, state: str | None = None,
        enabled: bool | None = None,
    ) -> None:  # fmt: skip
        bp = self._find(self.breakpoints, item_id)
        if text is not None and bp.kind == checks.KIND_CONDITION:
            checks.parse_condition(text, self.ctx.document.model.num_qubits)
            bp.text = text.strip()
        if state is not None:
            bp.state = state
        if enabled is not None:
            bp.enabled = enabled
        self._touch_checks()

    def remove_breakpoint(self, item_id: int) -> None:
        self.breakpoints.remove(self._find(self.breakpoints, item_id))
        self._touch_checks()

    def add_assertion(
        self, step: int, expected_kind: str, expected: str,
        threshold: float = checks.DEFAULT_THRESHOLD, state: str = IDEAL,
    ) -> checks.Assertion:  # fmt: skip
        """新增斷言（在第 step 步檢查）。預期的態寫不通就丟 ValueError，清單不動。"""
        self._require_room(self.assertions)
        item = checks.Assertion(
            0, self.op_id_at(step), expected_kind, expected.strip(), threshold, state
        )
        checks.expected_vector(item, self.ctx.document.model.num_qubits)  # 先驗證
        item.id = self._new_check_id()
        self.assertions.append(item)
        self._touch_checks()
        return item

    def update_assertion(self, item_id: int, **fields) -> None:
        """可改的欄位：step、expected_kind、expected、threshold、state、enabled。"""
        item = self._find(self.assertions, item_id)
        trial = checks.Assertion(**{**item.__dict__})
        if "step" in fields:
            trial.op_id = self.op_id_at(int(fields.pop("step")))
        for key, value in fields.items():
            setattr(trial, key, value)
        checks.expected_vector(trial, self.ctx.document.model.num_qubits)
        item.__dict__.update(trial.__dict__)
        self._touch_checks()

    def remove_assertion(self, item_id: int) -> None:
        self.assertions.remove(self._find(self.assertions, item_id))
        self._touch_checks()

    def assertion_results(self) -> list[tuple[checks.Assertion, checks.AssertionResult]]:
        """每個斷言現在的結果（時間軸還沒好就是空的）。同一份時間軸與同一組斷言只算一次。"""
        tl = self.timeline
        if tl is None or self.status != READY or tl.revision != self.ctx.document.revision:
            return []
        key = (self._timeline_serial, self._checks_version)
        cached = self._assertion_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        out = [(a, checks.check_assertion(a, tl)) for a in self.assertions if a.enabled]
        out += [
            (a, checks.AssertionResult(None, None, None, "disabled"))
            for a in self.assertions
            if not a.enabled
        ]
        out.sort(key=lambda pair: pair[0].id)
        self._assertion_cache = (key, out)
        return out

    def failed_assertions(self) -> list[tuple[checks.Assertion, checks.AssertionResult]]:
        return [(a, r) for a, r in self.assertion_results() if r.passed is False]

    def export_data(self) -> checks.InspectorData:
        """存進專案檔的內容（斷點、斷言、二分、基準）。基準用閘的編號記，電路編輯後仍指到同一個閘。"""
        data = checks.InspectorData(
            breakpoints=[checks.Breakpoint(**b.__dict__) for b in self.breakpoints],
            assertions=[checks.Assertion(**a.__dict__) for a in self.assertions],
            next_id=self._next_check_id,
            partition=list(self._partition) if self._partition is not None else None,
            base_pinned=self.base_pinned,
            base_op=self.op_id_at(self.base_step) if self.base_pinned else None,
            pinned_kind=self.pinned_kind,
        )
        return data

    def load_data(self, data: checks.InspectorData) -> None:
        """開檔、新增專案、還原復原檔時用。要在電路載入之後呼叫（基準要從電路找步驟）。"""
        self.breakpoints = [checks.Breakpoint(**b.__dict__) for b in data.breakpoints]
        self.assertions = [checks.Assertion(**a.__dict__) for a in data.assertions]
        self._next_check_id = max(data.next_id, 1)
        self._partition = tuple(sorted(data.partition)) if data.partition else None
        self.pinned_kind = data.pinned_kind
        self.base_pinned = data.base_pinned
        found = self.step_of_op_id(data.base_op) if data.base_pinned else 0
        self.base_step = found if found is not None else 0  # 基準的閘被刪了：回到初始態
        self.break_hit = None
        self._checks_version += 1
        self.checks_changed.emit()
        self.curve_changed.emit()
        self._notify()

    # ── 糾纏曲線 ───────────────────────────────────────
    @property
    def partition(self) -> tuple[int, ...]:
        """糾纏曲線的 A（位元編號由小到大）。使用者選的在位元數改變後不合法時，回到預設。"""
        n = self.ctx.document.model.num_qubits
        if self._partition is not None and valid_partition(self._partition, n):
            return self._partition
        return default_partition(n)

    def set_partition(self, qubits) -> bool:
        """改二分；不合法（空的、全部、不存在的位元）就不改並回傳 False。"""
        chosen = tuple(sorted(int(q) for q in qubits))
        if not valid_partition(chosen, self.ctx.document.model.num_qubits):
            return False
        previous = self.partition
        if chosen == self._partition or (self._partition is None and chosen == previous):
            return True
        self._partition = chosen
        self.ctx.document.touch_extras()
        if chosen != previous:
            self.curve_changed.emit()
        return True

    @property
    def curve_measure(self) -> str:
        value = self.ctx.settings.get("inspect.curve_measure")
        return value if value in MEASURES else ENTROPY

    def curve_key(self) -> tuple | None:
        """目前要的曲線屬於哪個（時間軸, 二分）；沒有可用的時間軸或沒有二分（1 個位元）是 None。"""
        tl = self.timeline
        if tl is None or self.status != READY or tl.revision != self.ctx.document.revision:
            return None
        part = self.partition
        if not part:
            return None
        return (self._timeline_serial, part)

    def curve_ready(self) -> bool:
        key = self.curve_key()
        return key is not None and key == self._curve_key and self.curve is not None

    def curve_failed(self) -> bool:
        key = self.curve_key()
        return key is not None and key == self._curve_key and self.curve_error is not None

    def accept_curve(self, key: tuple, data: CurveData | None, error: str | None = None) -> bool:
        """接受背景算好的曲線；（時間軸, 二分）已經不是目前的就丟棄。"""
        if key != self.curve_key():
            return False
        self._curve_key, self.curve, self.curve_error = key, data, error
        self.curve_changed.emit()
        return True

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
        key = (tl, self.step, self.mode, self.base_step, self.pinned_effective_kind)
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
        if self.mode == MODE_PINNED:
            base = min(self.base_step, tl.last_step)
            kind = self.pinned_effective_kind
            # 雜訊態可能只算到某一步（條件閘超過上限）：沒有的那一邊是 None，面板顯示 N/A
            suffix = "_noisy" if kind == NOISY else ""
            return PairView(
                self.mode,
                step,
                tl.snapshot(base, kind),
                tl.snapshot(step, kind),
                tl.compare_steps(base, step, kind),
                f"inspect.side.base{suffix}",
                f"inspect.side.cursor{suffix}",
                None,
                base,
                step,
            )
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
