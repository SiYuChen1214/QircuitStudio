import pytest

from qcs.app.document import Document
from qcs.app.edits import AddQubit, RemoveLastQubit
from qcs.core.model import CircuitModel


def test_undo_redo_restores_identical_state() -> None:
    doc = Document(CircuitModel(num_qubits=2))
    states = [doc.model.snapshot()]
    for _ in range(3):
        doc.execute(AddQubit())
        states.append(doc.model.snapshot())
    for expected in reversed(states[:-1]):
        assert doc.undo()
        assert doc.model.snapshot() == expected
    for expected in states[1:]:
        assert doc.redo()
        assert doc.model.snapshot() == expected


def test_new_edit_clears_redo_stack() -> None:
    doc = Document()
    doc.execute(AddQubit())
    doc.undo()
    assert doc.can_redo
    doc.execute(AddQubit())
    assert not doc.can_redo


def test_revision_increases_on_every_change_and_signal_fires() -> None:
    doc, seen = Document(), []
    doc.changed.connect(seen.append)
    doc.execute(AddQubit())
    doc.undo()
    doc.redo()
    assert seen == [1, 2, 3]
    assert doc.revision == 3


def test_failed_edit_leaves_document_untouched() -> None:
    doc = Document(CircuitModel(num_qubits=1))
    before = doc.model.snapshot()
    with pytest.raises(ValueError):
        doc.execute(RemoveLastQubit())
    assert doc.model.snapshot() == before
    assert not doc.can_undo
    assert doc.revision == 0


def test_remove_qubit_undo_restores_gates_in_original_positions() -> None:
    model = CircuitModel(num_qubits=3)
    for gate, qubits in (("h", (0,)), ("x", (2,)), ("cx", (0, 1)), ("cx", (1, 2))):
        model.operations.append(model.new_operation(gate, qubits))
    doc = Document(model)
    before = model.snapshot()
    doc.execute(RemoveLastQubit())
    assert doc.model.num_qubits == 2
    assert [op.gate for op in doc.model.operations] == ["h", "cx"]
    doc.undo()
    assert doc.model.snapshot() == before


def test_dirty_flag_tracks_saved_revision() -> None:
    doc = Document()
    assert not doc.dirty
    doc.execute(AddQubit())
    assert doc.dirty
    doc.mark_saved()
    assert not doc.dirty
    doc.undo()
    assert doc.dirty


def test_history_is_bounded() -> None:
    from qcs.app.document import MAX_HISTORY

    doc = Document(CircuitModel(num_qubits=1))
    # 只加到上限內；用 add/undo 交替會讓堆疊不增長，所以直接塞滿
    for _ in range(MAX_HISTORY + 5):
        doc.model.num_qubits = 1  # 保持在 MAX_QUBITS 以內
        doc.execute(AddQubit())
    assert len(doc._undo) == MAX_HISTORY
