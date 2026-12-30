"""計算結果的存放處（Qt-free）。面板都從這裡讀，不直接碰計算執行緒。

規則（CONVENTIONS.md 鐵則 7）：結果帶 revision，過期的結果直接丟棄。
- 精確狀態向量：到達時 revision 不等於目前文件 revision → 丟棄。
- 取樣結果：同樣丟棄；已經顯示的舊結果會被標示為「已過期」，直到重新執行。
"""

from __future__ import annotations

import numpy as np

from qcs.core.events import Signal
from qcs.core.mitigation import MitigationOutcome
from qcs.core.sim import SimResult


class ResultsStore:
    def __init__(self) -> None:
        self.result: SimResult | None = None
        self.statevector: np.ndarray | None = None
        self.statevector_revision: int = -1
        self.running = False
        self.progress = 0.0
        self.progress_stage = ""
        self.message_key: str | None = None  # 狀態列提示，例如「結果已丟棄」
        self.changed = Signal()  # 結果或狀態向量更新
        self.sample_result_changed = Signal()
        self.statevector_changed = Signal()
        self.run_state_changed = Signal()  # 開始、結束、進度
        # 讀取錯誤緩解：另外算（背景），算好放這裡；對不上目前結果（stamp 不同）就不顯示
        self.mitigation: MitigationOutcome | None = None
        self.mitigation_running = False
        self.mitigation_error: tuple[str, str] | None = None  # （代碼, 白話說明）
        self.mitigation_changed = Signal()

    def is_stale(self, current_hash: str) -> bool:
        """目前的「電路＋模擬設定」雜湊和結果執行時的不一樣，就是過期。"""
        return self.result is not None and self.result.config_hash != current_hash

    def accept_result(self, result: SimResult, document_revision: int) -> bool:
        """接受結果。revision 已過期就丟棄並回傳 False。"""
        self.running = False
        if result.revision != document_revision:
            self.message_key = "status.result_discarded"
            self.run_state_changed.emit()
            return False
        self.result = result
        self.message_key = None
        self.mitigation, self.mitigation_error = None, None  # 新結果：舊的緩解不再適用
        self.run_state_changed.emit()
        self.sample_result_changed.emit()
        self.changed.emit()
        return True

    def accept_statevector(
        self, revision: int, vector: np.ndarray | None, document_revision: int
    ) -> bool:
        if revision != document_revision:
            return False
        self.statevector, self.statevector_revision = vector, revision
        self.statevector_changed.emit()
        self.changed.emit()
        return True

    def current_mitigation(self) -> MitigationOutcome | None:
        """和目前結果配成一組的緩解（對不上就是 None）。"""
        m, r = self.mitigation, self.result
        return m if m is not None and r is not None and m.result_stamp == r.finished_at else None

    def set_mitigation(
        self,
        outcome: MitigationOutcome | None,
        error: tuple[str, str] | None = None,
        running: bool = False,
    ) -> None:
        self.mitigation, self.mitigation_error = outcome, error
        self.mitigation_running = running
        self.mitigation_changed.emit()
        self.sample_result_changed.emit()  # 直方圖、數值要跟著重畫

    def set_running(self, running: bool) -> None:
        self.running = running
        self.progress = 0.0 if running else self.progress
        self.progress_stage = ""
        self.run_state_changed.emit()

    def set_progress(self, fraction: float, stage: str) -> None:
        self.progress, self.progress_stage = fraction, stage
        self.run_state_changed.emit()

    def clear_sample_result(self) -> None:
        """新增專案或開啟其他專案檔時清空上次的取樣結果（直方圖、數值面板回到空白）。"""
        if self.result is None and self.mitigation is None and self.mitigation_error is None:
            return
        self.result = None
        self.message_key = None
        self.mitigation = None
        self.mitigation_error = None
        self.mitigation_running = False
        self.run_state_changed.emit()
        self.mitigation_changed.emit()
        self.sample_result_changed.emit()
        self.changed.emit()

    def set_message(self, key: str | None) -> None:
        self.message_key = key
        self.run_state_changed.emit()
