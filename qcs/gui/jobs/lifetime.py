"""讓面板關閉時仍在執行的工作存活到完成通知送達。"""

from __future__ import annotations

from weakref import ref

from PySide6.QtCore import QThread


def keep_until_finished(job: QThread, active: set[QThread]) -> None:
    """執行中由集合持有。完成訊號若強參照自己的發送者，會連同舊電路一起留住。"""
    active.add(job)
    reference = ref(job)

    def release() -> None:
        finished = reference()
        if finished is not None:
            active.discard(finished)

    job.finished.connect(release)
