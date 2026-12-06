"""錯誤的白話說明：每一種常見的例外都有自己的說明，而且說明的字串都存在。"""

from __future__ import annotations

import json

import pytest

from qcs.app.errors import MAX_MESSAGE, explain
from qcs.app.i18n import Catalog
from qcs.core.sim.worker import WorkerError


class QiskitError(Exception):
    """假的 Qiskit 例外：只看例外所屬的模組名稱，所以把模組設成 qiskit 開頭。"""


QiskitError.__module__ = "qiskit.exceptions"


def kind_of(info) -> str:
    return info.title_key.split(".")[1]


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (MemoryError(), "memory"),
        (WorkerError("工作行程意外結束（可能是記憶體不足）"), "memory"),
        (WorkerError("AerError: ... Insufficient memory to run circuit"), "memory"),
        (WorkerError("ValueError: 參數不對", "Traceback ..."), "worker"),
        (json.JSONDecodeError("Expecting value", "{x", 1), "format"),
        (FileNotFoundError(2, "No such file", "a.qcs"), "file_missing"),
        (PermissionError(13, "Permission denied", "a.qcs"), "file_denied"),
        (OSError(28, "No space left on device"), "file_io"),
        (IsADirectoryError(21, "Is a directory"), "file_io"),
        (RecursionError("maximum recursion depth exceeded"), "too_complex"),
        (TimeoutError(), "timeout"),
        (ValueError("至少要保留一個量子位元"), "invalid"),
        (QiskitError("The circuit has invalid parameters"), "qiskit"),
        (QiskitError("Insufficient memory to run circuit"), "memory"),
        (KeyError("x"), "unexpected"),
        (RuntimeError("boom"), "unexpected"),
    ],
)
def test_each_kind_of_exception_gets_its_own_explanation(exc, kind) -> None:
    assert kind_of(explain(exc)) == kind


def test_a_value_error_carries_its_plain_message_to_the_user() -> None:
    """我們自己丟的 ValueError 訊息是寫給人看的：要放在說明裡，不能只藏在詳細資料。"""
    info = explain(ValueError("電路裡還有用到「外掛」提供的閘（dcx）。請先刪除。"))
    assert info.message == "電路裡還有用到「外掛」提供的閘（dcx）。請先刪除。"
    assert info.message in info.detail  # 詳細資料裡也有
    assert "Traceback" not in info.message


def test_file_errors_show_the_message_which_names_the_file() -> None:
    info = explain(FileNotFoundError(2, "系統找不到指定的檔案。", "D:/x/demo.qcs"))
    assert "demo.qcs" in info.message


def test_a_very_long_message_is_cut_for_the_dialog_but_kept_in_the_details() -> None:
    long = "很長的說明。" * 500
    info = explain(ValueError(long))
    assert len(info.message) <= MAX_MESSAGE + 1 and info.message.endswith("…")
    assert long in info.detail


def test_the_background_tracebacks_end_up_in_the_details() -> None:
    info = explain(WorkerError("AerError: boom", "Traceback (most recent call last): remote"))
    assert "remote" in info.detail and "背景行程" in info.detail


def test_technical_exceptions_do_not_put_english_internals_in_the_message() -> None:
    for exc in (KeyError("secret_key"), RuntimeError("boom"), QiskitError("raw english")):
        assert explain(exc).message == ""  # 給使用者看的只有白話的標題、原因、解法


def test_every_explanation_has_all_three_strings_in_the_catalog() -> None:
    catalog = Catalog("zh_TW")
    kinds = {
        "memory", "worker", "format", "file_missing", "file_denied", "file_io", "too_complex",
        "timeout", "invalid", "qiskit", "unexpected",
    }  # fmt: skip
    for kind in kinds:
        for part in ("title", "cause", "fix"):
            key = f"error.{kind}.{part}"
            assert catalog.has(key), key
            text = catalog.tr(key)
            assert text and text != key
    # 沒有漏列：explain 實際會產生的每一種都在上面
    produced = {
        kind_of(explain(e))
        for e in (
            MemoryError(), WorkerError("x"), json.JSONDecodeError("a", "b", 0), FileNotFoundError(),
            PermissionError(), OSError(), RecursionError(), TimeoutError(), ValueError("x"),
            QiskitError("x"), KeyError("x"),
        )
    }  # fmt: skip
    assert produced == kinds


def test_no_catalog_string_contains_a_stray_control_character() -> None:
    """路徑裡的 \\b、\\n 這類跳脫字元寫錯時，字串會悄悄多出倒退鍵或換行；全部檢查一遍。"""
    catalog = Catalog("zh_TW")
    allowed = {"\n", "\t"}
    bad = [
        key
        for key, text in catalog._strings.items()
        if any(ord(ch) < 32 and ch not in allowed for ch in text)
    ]
    assert not bad, bad
