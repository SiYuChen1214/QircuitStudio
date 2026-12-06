"""設定檔（.qcsprofile）：匯出、匯入、安全。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from qcs.app import profile as prof
from qcs.app.paths import resolve_paths
from qcs.app.profile import (
    ProfileError,
    apply_profile,
    build_profile,
    load_profile,
    parse_profile,
    save_profile,
)
from qcs.core.model import CircuitModel
from qcs.core.templates import TEMPLATES
from qcs.core.templates.user import save_user_template

DATA = Path(__file__).resolve().parents[1] / "data" / "profiles"

THEME = {"id": "my-theme", "title": "我的主題", "base": "dark", "tokens": {"gate.pauli": "#e05a47"}}
BASE = {"format": "qcsprofile", "format_version": 1}


@pytest.fixture(autouse=True)
def _clean_user_templates():
    yield
    TEMPLATES.unregister_owner("user")


def make_ctx(tmp_path: Path, name: str):
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context

    program = tmp_path / name
    (program / "plugins").mkdir(parents=True, exist_ok=True)
    ctx, _host = build_context(resolve_paths(program=program), gui=False)
    load_user_data(ctx)
    return ctx


def populate(ctx) -> None:
    """把每一類東西都放一點。"""
    ctx.settings.set("sim.shots", 2048)
    ctx.settings.set("sim.p2", 0.07)
    ctx.settings.set("appearance.radius", 8)
    ctx.settings.replace_values({**ctx.settings.export_values(), "com.example.plugin.depth": 5})
    ctx.keymap.set_keys("edit.undo", ["Ctrl+Alt+U"])
    ctx.keymap.save()
    ctx.workspaces.save(
        "我的版面",
        {"format_version": 1, "all_panels": ["circuit.canvas"], "dock_state": "AAAA"},
        {"appearance.theme": "paper"},
    )
    ctx.paths.themes_dir.mkdir(parents=True, exist_ok=True)
    (ctx.paths.themes_dir / "my-theme.json").write_text(json.dumps(THEME), encoding="utf-8")
    ctx.paths.snippets_dir.mkdir(parents=True, exist_ok=True)
    (ctx.paths.snippets_dir / "10-round.qss").write_text("QPushButton { color: red; }\n", "utf-8")
    (ctx.paths.snippets_dir / "20-gates.tokens.json").write_text(
        '{"gate.pauli": "#e05a47"}', "utf-8"
    )
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("h", (0,)))
    save_user_template(ctx.paths.templates_dir, "我的範本", model)


def wipe(ctx) -> None:
    """「刪掉設定資料夾」：把使用者資料都清掉（保留程式資料夾本身）。"""
    shutil.rmtree(ctx.paths.data)
    ctx.paths.ensure_dirs()


def state_of(ctx) -> dict:
    return {
        "settings": ctx.settings.export_values(),
        "keymap": dict(ctx.keymap.overrides),
        "workspaces": {w.name: (w.layout, w.overrides) for w in ctx.workspaces.list_user()[0]},
        "themes": {p.name: p.read_text("utf-8") for p in ctx.paths.themes_dir.glob("*.json")},
        "snippets": {p.name: p.read_text("utf-8") for p in ctx.paths.snippets_dir.glob("*")},
        "templates": {p.name: p.read_text("utf-8") for p in ctx.paths.templates_dir.glob("*.json")},
    }


# ── 驗收：匯出 → 刪掉設定資料夾 → 匯入，全部恢復 ──────────────
def test_export_then_wipe_then_import_restores_everything(tmp_path) -> None:
    ctx = make_ctx(tmp_path, "a")
    populate(ctx)
    before = state_of(ctx)
    assert all(before.values())  # 每一類都真的有東西，不是空的比空的

    file = save_profile(tmp_path / "mine", build_profile(ctx))
    assert file.name == "mine.qcsprofile"

    wipe(ctx)
    fresh = make_ctx(tmp_path, "a")  # 同一個位置、全新的程式實例（資料夾是空的）
    assert state_of(fresh) != before
    report = apply_profile(fresh, load_profile(file))
    assert report.warnings == []
    assert state_of(fresh) == before
    # 匯入的東西也真的存到檔案了（重新啟動後還在）
    reloaded = make_ctx(tmp_path, "a")
    assert state_of(reloaded) == before


def test_import_into_another_computer_gets_the_same_things(tmp_path) -> None:
    ctx = make_ctx(tmp_path, "a")
    populate(ctx)
    file = save_profile(tmp_path / "p.qcsprofile", build_profile(ctx))
    other = make_ctx(tmp_path, "b")
    apply_profile(other, load_profile(file))
    assert state_of(other) == state_of(ctx)


def test_plugin_settings_not_loaded_yet_survive_and_come_back(tmp_path) -> None:
    ctx = make_ctx(tmp_path, "a")
    populate(ctx)
    other = make_ctx(tmp_path, "b")
    apply_profile(other, load_profile(save_profile(tmp_path / "p", build_profile(ctx))))
    assert other.settings.export_values()["com.example.plugin.depth"] == 5


def test_the_file_has_exactly_the_documented_contents(tmp_path) -> None:
    ctx = make_ctx(tmp_path, "a")
    populate(ctx)
    # 這台電腦才有的東西：不能進設定檔
    ctx.paths.recent_files_file.write_text('["C:/secret/project.qcs"]', "utf-8")
    ctx.workspaces.folder.joinpath("last.json").write_text('{"x": 1}', "utf-8")
    data = json.loads(save_profile(tmp_path / "p", build_profile(ctx)).read_text("utf-8"))
    assert set(data) == {
        "format", "format_version", "app_version", "created", "enabled_plugins", *prof.CATEGORIES,
    }  # fmt: skip
    assert "secret" not in json.dumps(data) and "last" not in data["workspaces"]


# ── 取代與加入 ─────────────────────────────────────────
def test_settings_and_keymap_are_replaced_but_workspaces_are_added(tmp_path) -> None:
    source = make_ctx(tmp_path, "a")
    source.settings.set("sim.shots", 100)
    source.keymap.set_keys("edit.undo", ["Ctrl+Alt+U"])
    source.workspaces.save("來源的版面", {"all_panels": []})
    profile = build_profile(source)

    target = make_ctx(tmp_path, "b")
    target.settings.set("sim.seed", 7)  # 檔案裡沒有：匯入後回到預設
    target.keymap.set_keys("edit.redo", ["Ctrl+Alt+R"])
    target.workspaces.save("原本的版面", {"all_panels": []})
    apply_profile(target, profile)
    assert target.settings.get("sim.shots") == 100
    assert target.settings.get("sim.seed") == 42
    assert target.keymap.overrides == {"edit.undo": ["Ctrl+Alt+U"]}
    assert {w.name for w in target.workspaces.list_user()[0]} == {"來源的版面", "原本的版面"}


def test_a_backup_is_written_first_and_importing_it_brings_everything_back(tmp_path) -> None:
    ctx = make_ctx(tmp_path, "a")
    populate(ctx)
    before = state_of(ctx)
    report = apply_profile(ctx, prof.Profile(settings={"sim.shots": 5}), {prof.SETTINGS})
    assert ctx.settings.get("sim.shots") == 5
    assert report.backup is not None and report.backup.parent == ctx.paths.data / "backups"
    assert report.backup.name.startswith("before-import-")
    apply_profile(ctx, load_profile(report.backup), backup=False)
    assert state_of(ctx) == before


def test_only_the_chosen_categories_are_applied(tmp_path) -> None:
    source = make_ctx(tmp_path, "a")
    populate(source)
    profile = build_profile(source)
    target = make_ctx(tmp_path, "b")
    report = apply_profile(target, profile, {prof.KEYMAP, prof.THEMES})
    assert set(report.applied) == {prof.KEYMAP, prof.THEMES}
    state = state_of(target)
    assert state["keymap"] and state["themes"]
    assert not state["settings"] and not state["workspaces"] and not state["snippets"]


def test_importing_never_enables_a_plugin(tmp_path) -> None:
    ctx = make_ctx(tmp_path, "a")
    profile = prof.Profile(enabled_plugins=["com.qcircuitstudio.example-hello"])
    apply_profile(ctx, profile)
    assert not ctx.plugins.is_enabled("com.qcircuitstudio.example-hello")
    assert not ctx.paths.plugin_state_file.exists()


# ── 內容壞掉：只略過那一項 ─────────────────────────────
def test_invalid_pieces_are_skipped_with_a_warning_and_the_rest_still_applies(tmp_path) -> None:
    target = make_ctx(tmp_path, "t")
    bad_template = json.dumps({"name": "x"})  # 缺少電路內容
    ok_template = json.dumps(
        {
            "format_version": 1,
            "name": "ok",
            "circuit": {"num_qubits": 1, "operations": [], "next_id": 1, "variables": {}},
        }
    )
    profile = prof.Profile(
        settings={"sim.shots": -5, "sim.seed": 9},
        themes={"bad.json": "{not json", "ok.json": json.dumps({**THEME, "id": "ok"})},
        snippets={"bad.tokens.json": '{"gate.pauli": [1]}', "ok.qss": "QLabel {}\n"},
        templates={"bad.qcs.json": bad_template, "ok.qcs.json": ok_template},
        workspaces={"con": {"layout": {}, "overrides": {}}, "好": {"layout": {}, "overrides": {}}},
    )
    report = apply_profile(target, profile)
    assert target.settings.get("sim.shots") == 4096  # 不合法：回到預設
    assert target.settings.get("sim.seed") == 9
    names = " ".join(report.warnings)
    for piece in ("sim.shots", "bad.json", "bad.tokens.json", "bad.qcs.json", "con"):
        assert piece in names, piece
    assert [p.name for p in target.paths.themes_dir.glob("*")] == ["ok.json"]
    assert [p.name for p in target.paths.snippets_dir.glob("*")] == ["ok.qss"]
    assert [p.name for p in target.paths.templates_dir.glob("*")] == ["ok.qcs.json"]
    assert {w.name for w in target.workspaces.list_user()[0]} == {"好"}
    assert report.applied[prof.THEMES] == 1 and report.applied[prof.WORKSPACES] == 1


def test_a_theme_is_saved_under_its_own_id_not_the_name_in_the_file(tmp_path) -> None:
    target = make_ctx(tmp_path, "t")
    apply_profile(target, prof.Profile(themes={"whatever.json": json.dumps(THEME)}), {prof.THEMES})
    assert [p.name for p in target.paths.themes_dir.glob("*")] == ["my-theme.json"]


# ── 安全：設定檔可能來自別人 ───────────────────────────
UNSAFE_NAMES = [
    "..\\evil",
    "../evil",
    "C:\\x",
    "con",
    "a/b",
    ".hidden",
    "a..b",
    "",
    "nul",
    "x\x00y",
    " space",
    "trailing.",
    "x" * 200,
]


@pytest.mark.parametrize(
    ("category", "suffix"), [("themes", ".json"), ("snippets", ".qss"), ("templates", ".qcs.json")]
)
@pytest.mark.parametrize("stem", UNSAFE_NAMES)
def test_unsafe_file_names_are_refused_before_anything_is_written(category, suffix, stem) -> None:
    # 副檔名都是正確的：被擋下的原因只能是檔名本身不安全
    with pytest.raises(ProfileError, match="不安全"):
        parse_profile({**BASE, category: {stem + suffix: "x"}})


def test_a_name_with_the_wrong_extension_is_refused() -> None:
    for category, name in (("themes", "x.txt"), ("snippets", "x.exe"), ("templates", "x.json")):
        with pytest.raises(ProfileError, match="不安全或格式不對"):
            parse_profile({**BASE, category: {name: "x"}})


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "不是 Qircuit Studio"),
        ({"format": "other", "format_version": 1}, "不是 Qircuit Studio"),
        ({"format": "qcsprofile"}, "版本"),
        ({"format": "qcsprofile", "format_version": True}, "版本"),
        ({"format": "qcsprofile", "format_version": 0}, "版本"),
        ({"format": "qcsprofile", "format_version": 99}, "更新程式"),
        ({**BASE, "settings": []}, "設定"),
        ({**BASE, "keymap": {"a": "Ctrl+A"}}, "快捷鍵"),
        ({**BASE, "keymap": {"a": [1]}}, "快捷鍵"),
        ({**BASE, "workspaces": {"a": 1}}, "工作區"),
        ({**BASE, "workspaces": {"a": {"layout": 3}}}, "工作區"),
        ({**BASE, "themes": ["x"]}, "主題"),
        ({**BASE, "themes": {"a.json": 5}}, "不是文字"),
    ],
)
def test_malformed_profiles_are_refused_with_a_plain_message(data, message) -> None:
    with pytest.raises(ProfileError, match=message):
        parse_profile(data)


def test_size_limits(tmp_path) -> None:
    big = "x" * (prof.MAX_TEXT_BYTES + 1)
    with pytest.raises(ProfileError, match="1 MB"):
        parse_profile({**BASE, "themes": {"a.json": big}})
    many = {f"t{i}.json": "{}" for i in range(prof.MAX_ENTRIES + 1)}
    with pytest.raises(ProfileError, match="太多"):
        parse_profile({**BASE, "themes": many})
    huge = tmp_path / "huge.qcsprofile"
    with huge.open("wb") as fh:
        fh.truncate(prof.MAX_FILE_BYTES + 1)
    with pytest.raises(ProfileError, match="太大"):
        load_profile(huge)


def test_unreadable_files_get_plain_messages(tmp_path) -> None:
    with pytest.raises(ProfileError, match="讀不到"):
        load_profile(tmp_path / "missing.qcsprofile")
    broken = tmp_path / "broken.qcsprofile"
    broken.write_text("{not json", "utf-8")
    with pytest.raises(ProfileError, match="JSON"):
        load_profile(broken)
    binary = tmp_path / "binary.qcsprofile"
    binary.write_bytes(b"\xff\xfe\x00\x01" * 10)
    with pytest.raises(ProfileError, match="不是文字檔"):
        load_profile(binary)


# ── 舊版相容：版本 1 的範例檔永遠要能讀 ───────────────────
def test_the_version_1_sample_file_still_loads_and_applies(tmp_path) -> None:
    """格式有改動時，要在這裡加更新的範例檔，舊的這份必須繼續能讀。"""
    profile = load_profile(DATA / "profile_v1.qcsprofile")
    assert profile.counts() == {
        "settings": 4,
        "keymap": 1,
        "workspaces": 1,
        "themes": 1,
        "snippets": 2,
        "templates": 1,
    }
    ctx = make_ctx(tmp_path, "a")
    report = apply_profile(ctx, profile)
    assert report.warnings == []
    assert ctx.settings.get("sim.shots") == 2048
    assert ctx.keymap.overrides == {"edit.undo": ["Ctrl+Alt+U"]}
    assert ctx.workspaces.get("我的版面").overrides == {"appearance.theme": "paper"}
    assert [t.id for t in TEMPLATES if t.owner == "user"] == ["user.我的範本"]
    assert not ctx.plugins.is_enabled("com.qcircuitstudio.example-hello")


def test_apply_rechecks_file_names_even_for_a_profile_built_in_code(tmp_path) -> None:
    """不經過讀檔（parse_profile）直接組出來的 Profile，寫檔前也不能把檔案寫到資料夾外面。"""
    target = make_ctx(tmp_path, "t")
    evil = prof.Profile(
        snippets={"..\\evil.qss": "x", "..\\..\\evil2.qss": "x", "ok.qss": "QLabel {}\n"},
        templates={"..\\evil.qcs.json": "{}", "../evil3.qcs.json": "{}"},
    )
    report = apply_profile(target, evil, {prof.SNIPPETS, prof.TEMPLATES})
    assert len(report.warnings) == 4
    written = sorted(p.name for p in target.paths.data.rglob("*") if p.is_file())
    assert not any("evil" in name for name in written), written
    assert not list(tmp_path.rglob("*evil*"))
    assert [p.name for p in target.paths.snippets_dir.glob("*")] == ["ok.qss"]
