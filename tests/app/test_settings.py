import json
import os

import pytest

from qcs.app.registry import Registry
from qcs.app.settings import Settings, SettingSpec, validate_value, write_text


@pytest.mark.parametrize("code", [5, 32, 33])
def test_transient_windows_lock_retries_the_same_atomic_replacement(tmp_path, monkeypatch, code):
    path = tmp_path / "settings.json"
    path.write_text("old")
    replace = os.replace
    calls = []

    def locked_once(src, dst):
        calls.append(src)
        assert path.read_text() == "old"
        if len(calls) == 1:
            exc = PermissionError("locked")
            exc.winerror = code
            raise exc
        replace(src, dst)

    monkeypatch.setattr(os, "replace", locked_once)
    write_text(path, "new")
    assert len(calls) == 2 and calls[0] == calls[1]
    assert path.read_text() == "new"
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize(("code", "attempts"), [(5, 3), (123, 1)])
def test_persistent_or_other_write_error_keeps_original(tmp_path, monkeypatch, code, attempts):
    path = tmp_path / "settings.json"
    path.write_text("old")
    calls = []

    def denied(src, dst):
        calls.append(src)
        exc = PermissionError("denied")
        exc.winerror = code
        raise exc

    monkeypatch.setattr(os, "replace", denied)
    with pytest.raises(PermissionError, match="denied"):
        write_text(path, "new")
    assert len(calls) == attempts
    assert path.read_text() == "old"
    assert not list(tmp_path.glob("*.tmp"))


def make(path=None) -> Settings:
    specs: Registry[SettingSpec] = Registry("設定")
    specs.register(
        SettingSpec(
            id="n", type="int", default=5, title_key="t", section="s", minimum=1, maximum=10
        )
    )
    specs.register(SettingSpec(id="c", type="color", default="#112233", title_key="t", section="s"))
    specs.register(
        SettingSpec(
            id="e", type="enum", default="a", choices=("a", "b"), title_key="t", section="s"
        )
    )
    return Settings(path, specs)


def test_get_returns_default_until_set(tmp_path) -> None:
    s = make(tmp_path / "s.json")
    assert s.get("n") == 5
    s.set("n", 7)
    assert s.get("n") == 7
    s.reset("n")
    assert s.get("n") == 5


def test_is_customized_tells_a_chosen_value_from_the_default(tmp_path) -> None:
    s = make(tmp_path / "s.json")
    assert not s.is_customized("n")
    s.set("n", 7)
    s.set("n", 5)  # 選回和預設相同的值，仍是使用者選的
    assert s.is_customized("n")
    s.save()
    reloaded = make(tmp_path / "s.json")
    reloaded.load()
    assert reloaded.is_customized("n")
    s.reset("n")
    assert not s.is_customized("n")
    with pytest.raises(KeyError):
        s.is_customized("missing")


@pytest.mark.parametrize(
    ("key", "bad"),
    [("n", 0), ("n", 11), ("n", "7"), ("n", True), ("c", "red"), ("c", "#12"), ("e", "z")],
)
def test_set_rejects_invalid_values(tmp_path, key, bad) -> None:
    s = make(tmp_path / "s.json")
    with pytest.raises(ValueError):
        s.set(key, bad)


def test_unknown_key_raises(tmp_path) -> None:
    with pytest.raises(KeyError):
        make(tmp_path / "s.json").get("nope")


def test_empty_registry_is_not_replaced_by_a_new_one() -> None:
    """回歸測試：空的註冊表長度為 0，曾經被 `or` 誤判成 False 而被換掉。"""
    specs: Registry[SettingSpec] = Registry("設定")
    s = Settings(None, specs)
    assert s.specs is specs


def test_save_load_roundtrip(tmp_path) -> None:
    path = tmp_path / "s.json"
    a = make(path)
    a.set("n", 9)
    a.set("c", "#abcdef")
    a.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format_version"] == 1
    b = make(path)
    assert b.load() == []
    assert (b.get("n"), b.get("c")) == (9, "#abcdef")


def test_hand_edited_invalid_value_falls_back_with_warning(tmp_path) -> None:
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"values": {"n": 999, "c": "#00ff00"}}), encoding="utf-8")
    s = make(path)
    warnings = s.load()
    assert s.get("n") == 5
    assert s.get("c") == "#00ff00"
    assert len(warnings) == 1
    assert "n" in warnings[0]


def test_corrupt_file_does_not_crash(tmp_path) -> None:
    path = tmp_path / "s.json"
    path.write_text("{ 這不是 JSON", encoding="utf-8")
    s = make(path)
    assert len(s.load()) == 1
    assert s.get("n") == 5


@pytest.mark.parametrize("data", [b"{", b"\xff\xfe\xff", b'{"values": []}', b"null"])
def test_broken_settings_are_preserved_before_a_later_save(tmp_path, data) -> None:
    path = tmp_path / "settings.json"
    path.write_bytes(data)
    settings = make(path)
    warnings = settings.load()
    assert len(warnings) == 1 and "settings.bad.json" in warnings[0]
    assert not path.exists()
    settings.save()
    assert json.loads(path.read_text(encoding="utf-8"))["values"] == {}
    assert (tmp_path / "settings.bad.json").read_bytes() == data


def test_repeated_corruption_does_not_destroy_an_earlier_backup(tmp_path) -> None:
    path = tmp_path / "settings.json"
    old = tmp_path / "settings.bad.json"
    old.write_bytes(b"first")
    path.write_bytes(b"second")
    settings = make(path)
    (warning,) = settings.load()
    assert old.read_bytes() == b"first"
    assert "settings.bad-2.json" in warning
    assert (tmp_path / "settings.bad-2.json").read_bytes() == b"second"


def test_failed_backup_prevents_saving_over_original(tmp_path, monkeypatch) -> None:
    path = tmp_path / "settings.json"
    path.write_bytes(b"broken")

    def locked(*args):
        raise PermissionError("locked")

    settings = make(path)
    with monkeypatch.context() as patch:
        patch.setattr(type(path), "rename", locked)
        (warning,) = settings.load()
        assert "locked" in warning
        with pytest.raises(OSError):
            settings.save()
    assert path.read_bytes() == b"broken"
    path.write_text('{"values":{"n":7}}', encoding="utf-8")
    assert settings.load() == [] and settings.get("n") == 7
    settings.save()


def test_unknown_keys_survive_a_save(tmp_path) -> None:
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"values": {"plugin.x.opt": 3, "n": 4}}), encoding="utf-8")
    s = make(path)
    s.load()
    s.save()
    assert json.loads(path.read_text(encoding="utf-8"))["values"]["plugin.x.opt"] == 3


def test_changed_signal_fires_on_load_for_changed_keys(tmp_path) -> None:
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"values": {"n": 8}}), encoding="utf-8")
    s, seen = make(path), []
    s.changed.connect(seen.append)
    s.load()
    assert seen == ["n"]


def test_validate_value_float_accepts_int() -> None:
    spec = SettingSpec(id="f", type="float", default=0.5, title_key="t", section="s")
    assert validate_value(spec, 1)
    assert validate_value(spec, 0.25)
    assert not validate_value(spec, "1")


def test_builtin_settings_have_titles_and_tags_for_search(ctx) -> None:
    for spec in ctx.setting_specs:
        assert ctx.catalog.has(spec.title_key), spec.id
        if not spec.advanced:
            assert spec.tags, f"{spec.id} 沒有 tags，設定搜尋會找不到"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_float_setting_is_invalid(value):
    spec = SettingSpec(id="ratio", type="float", default=0.5, title_key="t", section="s")
    assert not validate_value(spec, value)


def test_setting_batch_validates_everything_before_changing_values() -> None:
    s = make()
    s.set("e", "b")
    notices = []
    s.committed.connect(notices.append)
    with pytest.raises(ValueError):
        s.set_many({"n": 8, "c": "red"}, {"e"})
    assert (s.get("n"), s.get("e")) == (5, "b")
    assert notices == []


def test_setting_batch_retains_per_key_notices_after_all_keys_are_available() -> None:
    s = make()
    s.set("e", "b")
    notices = []
    s.committed.connect(lambda keys: notices.append(("batch", *keys)))
    s.changed.connect(lambda key: notices.append((key, s.get("n"), s.get("e"))))
    assert s.set_many({"n": 8, "c": "#abcdef"}, {"e"}) == ("e", "n", "c")
    assert notices == [("batch", "e", "n", "c"), ("e", 8, "a"), ("n", 8, "a"), ("c", 8, "a")]
    assert s.set_many({"n": 8}, {"e"}) == ()
    assert len(notices) == 4
    assert s.set_many({"n": 9}, {"n"}) == ("n",)
    assert s.get("n") == 9
