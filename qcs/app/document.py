"""Document：持有電路模型，並提供 Undo/Redo。

鐵則：**所有對模型的修改都必須經過 `Document.execute(edit)`**。
這樣才能保證 Undo/Redo 完整、`revision` 正確遞增（背景計算靠 revision 丟棄過期結果）。
"""

from __future__ import annotations

from typing import Protocol

from qcs.core.events import Signal
from qcs.core.model import CircuitModel

MAX_HISTORY = 200


class Edit(Protocol):
    """一個可以復原的編輯。apply 之後再 revert，模型必須完全回到原狀。"""

    label_key: str  # i18n 鍵，例如「新增量子位元」，顯示在「復原：…」

    def apply(self, model: CircuitModel) -> None: ...

    def revert(self, model: CircuitModel) -> None: ...


class Document:
    def __init__(self, model: CircuitModel | None = None) -> None:
        self.model = model or CircuitModel()
        self.revision = 0
        self.saved_revision = 0
        # 不是電路、但存在專案檔裡的東西（逐步檢視的斷點與斷言）改了就加 1。
        # 不能動 revision：revision 一變，時間軸、結果都會被當成過期而重算
        self.extras_revision = 0
        self._undo: list[Edit] = []
        self._redo: list[Edit] = []
        self.changed = Signal()  # emit(revision)

    # ── 狀態 ───────────────────────────────────────────
    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_label_key(self) -> str | None:
        return self._undo[-1].label_key if self._undo else None

    @property
    def redo_label_key(self) -> str | None:
        return self._redo[-1].label_key if self._redo else None

    @property
    def dirty(self) -> bool:
        return self.revision != self.saved_revision

    # ── 操作 ───────────────────────────────────────────
    def execute(self, edit: Edit) -> None:
        # apply 若丟出例外，編輯不會進入歷史，模型也不應該被改到（edit 自己負責先檢查再動手）
        edit.apply(self.model)
        self._undo.append(edit)
        if len(self._undo) > MAX_HISTORY:
            del self._undo[0]
        self._redo.clear()  # 做了新編輯，舊的「重做」就失效
        self._bump()

    def undo(self) -> bool:
        if not self._undo:
            return False
        edit = self._undo.pop()
        edit.revert(self.model)
        self._redo.append(edit)
        self._bump()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        edit = self._redo.pop()
        edit.apply(self.model)
        self._undo.append(edit)
        self._bump()
        return True

    def load(self, snapshot: dict) -> None:
        """整份換掉（新增、開啟檔案）：清空復原歷史，並視為「已存檔」的乾淨狀態。"""
        self.model.restore(snapshot)
        self._undo.clear()
        self._redo.clear()
        self.revision += 1
        self.saved_revision = self.revision
        self.changed.emit(self.revision)

    def clear_history(self) -> None:
        """清空復原與重做（電路不動）。外掛被停用、它的閘消失時用：舊的快照裡還有那些閘，
        復原回去會得到畫不出來的電路。"""
        self._undo.clear()
        self._redo.clear()
        self.changed.emit(self.revision)

    def mark_dirty(self) -> None:
        """標成「有未存變更」。從復原檔還原的電路用：內容是載入的，但沒有存進任何檔案。"""
        self.saved_revision = -1  # revision 只會往上加，永遠不會等於 -1
        self.changed.emit(self.revision)

    def touch_extras(self) -> None:
        """專案檔裡電路以外的內容（斷點、斷言…）改了：標成「有未存變更」，自動儲存也會再寫一次。"""
        self.extras_revision += 1
        self.saved_revision = -1
        self.changed.emit(self.revision)

    @property
    def version_key(self) -> tuple[int, int]:
        """自動儲存用來判斷「這個版本寫過了沒」：電路與專案檔其他內容都算。"""
        return (self.revision, self.extras_revision)

    def mark_saved(self) -> None:
        self.saved_revision = self.revision
        self.changed.emit(self.revision)

    def _bump(self) -> None:
        self.revision += 1
        self.changed.emit(self.revision)
