"""完整腳本與執行紀錄用哪一份設定（不依賴 Qt）。

畫面上的結果仍對得上目前的電路與設定時，用那次實際執行的設定：開著隨機種子的話，真正的種子只記在
結果裡，拿設定裡的種子寫腳本就重現不了畫面上的數字。結果過期或還沒執行，才用目前的設定。
"""

from __future__ import annotations

from qcs.app.context import AppContext
from qcs.app.experiment import experiment_from_settings
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.io.run_record import Rows, RunRecord, record_rows, script_with_record
from qcs.core.model.experiment import Experiment
from qcs.core.sim.backends import SAMPLING_BACKENDS


def _current_record(ctx: AppContext) -> RunRecord | None:
    """結果仍有效時，那次執行的紀錄；過期或沒有結果是 None。執行中也看舊結果：它還擺在畫面上。"""
    result = ctx.results.result
    if result is None or ctx.results.is_stale(ctx.current_config_hash()):
        return None
    return RunRecord.from_result(result)


def _backend_title(ctx: AppContext, experiment: Experiment) -> str | None:
    backend = SAMPLING_BACKENDS.get(experiment.backend)  # 結果還在、外掛已停用時是 None
    return ctx.backend_title(backend) if backend is not None else None


def _script(ctx: AppContext, experiment: Experiment) -> str:
    title = _backend_title(ctx, experiment)
    return generate_qiskit_code(ctx.document.model, experiment, backend_title=title)


def script_text(ctx: AppContext) -> str:
    """程式碼面板與「複製 Qiskit 程式碼」用的完整腳本。"""
    record = _current_record(ctx)
    return _script(ctx, record.experiment if record else experiment_from_settings(ctx.settings))


def script_file_text(ctx: AppContext) -> str:
    """另存成 .py 的內容：同一份腳本，開頭加上執行紀錄。還沒執行過也可以存，紀錄會註明。"""
    record = _current_record(ctx) or RunRecord.planned(
        ctx.document.model, experiment_from_settings(ctx.settings)
    )
    title = _backend_title(ctx, record.experiment)
    return script_with_record(_script(ctx, record.experiment), record, backend_title=title)


def result_rows(ctx: AppContext) -> Rows:
    """畫面上那筆結果的紀錄。結果過期了也照樣是它自己的；沒有結果是空的。"""
    result = ctx.results.result
    record = RunRecord.from_result(result) if result is not None else None
    if record is None:
        return []
    return record_rows(record, backend_title=_backend_title(ctx, record.experiment))
