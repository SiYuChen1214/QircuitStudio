from qcs.core.events import Signal


def test_emit_calls_all_slots_in_order() -> None:
    sig, calls = Signal(), []
    sig.connect(lambda x: calls.append(("a", x)))
    sig.connect(lambda x: calls.append(("b", x)))
    sig.emit(7)
    assert calls == [("a", 7), ("b", 7)]


def test_disconnect_stops_delivery() -> None:
    sig, calls = Signal(), []
    off = sig.connect(lambda: calls.append(1))
    sig.emit()
    off()
    sig.emit()
    assert calls == [1]


def test_failing_slot_does_not_break_others() -> None:
    sig, calls = Signal(), []

    def bad() -> None:
        raise RuntimeError("接收者壞掉了")

    sig.connect(bad)
    sig.connect(lambda: calls.append("ok"))
    sig.emit()  # 不可以丟出例外
    assert calls == ["ok"]


def test_slot_can_disconnect_itself_during_emit() -> None:
    sig, calls = Signal(), []
    off = None

    def once() -> None:
        calls.append(1)
        off()

    off = sig.connect(once)
    sig.connect(lambda: calls.append(2))
    sig.emit()
    sig.emit()
    assert calls == [1, 2, 2]
