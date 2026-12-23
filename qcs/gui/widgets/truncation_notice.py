"""結果分頁上方的提示：這筆結果是用 MPS 取樣的，而且截斷到可能失真。"""

from __future__ import annotations

from qcs.app.context import AppContext
from qcs.core.sim.truncation import RELIABLE_FIDELITY
from qcs.gui.widgets.inline_notice import InlineNotice


class TruncationNotice(InlineNotice):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__("warning", object_name="MpsTruncationNotice")
        self.ctx = ctx
        self.setToolTip(ctx.tr("results.mps.tip", limit=RELIABLE_FIDELITY))
        self.hide()

    def refresh(self) -> None:
        """只看畫面上那筆結果，不看目前選的後端：換了後端但還沒重跑，計數仍然是失真的那一份。"""
        result = self.ctx.results.result
        fidelity = result.mps_fidelity if result is not None else None
        shown = fidelity is not None and fidelity.distorted
        if shown:
            self.set_message(
                "warning",
                self.ctx.tr("results.mps.title"),
                self.ctx.tr("results.mps.text", fidelity=fidelity.describe()),
            )
        self.setVisible(shown)
