"""範本名稱、檔名與註冊 ID 不一定相同；不能拿別人的範本當成同名。"""

from __future__ import annotations

import json

import pytest

from qcs.core.model import CircuitModel
from qcs.core.templates import TEMPLATES
from qcs.core.templates.user import (
    TemplateExists,
    delete_user_template,
    refresh_user_templates,
    save_user_template,
)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    TEMPLATES.unregister_owner("user")


@pytest.mark.parametrize(
    ("saved", "other"),
    [
        ("AB", "A:B"),
        ("User", "user"),
        ("電路甲", "電:路甲"),
        ("基" * 80 + "1", "基" * 80 + "2"),
        ("É", "E\u0301"),
        ("Straße", "STRASSE"),
    ],
)
def test_colliding_names_never_overwrite_another_template(tmp_path, saved, other):
    path = save_user_template(tmp_path, saved, CircuitModel(num_qubits=2))
    original = path.read_bytes()
    with pytest.raises(ValueError):
        save_user_template(tmp_path, other, CircuitModel(num_qubits=5))
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == original


def test_exact_name_overwrite_and_delete_follow_a_manually_renamed_file(tmp_path):
    model = CircuitModel(num_qubits=2)
    path = save_user_template(tmp_path, "A:B", model).rename(tmp_path / "renamed.qcs.json")
    with pytest.raises(TemplateExists):
        save_user_template(tmp_path, "A:B", model, overwrite=False)
    with pytest.raises(ValueError):
        save_user_template(tmp_path, "AB", model)
    assert save_user_template(tmp_path, "A:B", CircuitModel(num_qubits=4)) == path
    assert list(tmp_path.iterdir()) == [path]
    assert not refresh_user_templates(tmp_path)
    assert TEMPLATES.get("user.AB").num_qubits == 4
    delete_user_template(tmp_path, "user.AB")
    assert not path.exists()


def test_ambiguous_or_stale_template_cannot_delete_another_file(tmp_path):
    path = save_user_template(tmp_path, "AB", CircuitModel(num_qubits=2))
    other = tmp_path / "AAA.qcs.json"
    other.write_text(path.read_text(encoding="utf8").replace('"AB"', '"A:B"'), encoding="utf8")
    assert refresh_user_templates(tmp_path)
    with pytest.raises(ValueError):
        delete_user_template(tmp_path, "user.AB")
    assert path.exists() and other.exists()
    other.unlink()
    assert not refresh_user_templates(tmp_path)
    save_user_template(tmp_path, "AB", CircuitModel(num_qubits=4))
    with pytest.raises(ValueError):
        delete_user_template(tmp_path, "user.AB")
    assert json.loads(path.read_text(encoding="utf8"))["circuit"]["num_qubits"] == 4


@pytest.mark.parametrize(
    "raw", ["{bad", '{"format_version": 9}', '{"name":"AB","circuit":{"num_qubits":0}}']
)
def test_unreadable_template_file_is_not_an_invitation_to_overwrite(tmp_path, raw):
    path = tmp_path / "AB.qcs.json"
    path.write_text(raw, encoding="utf8")
    with pytest.raises(ValueError):
        save_user_template(tmp_path, "AB", CircuitModel())
    assert path.read_text(encoding="utf8") == raw
