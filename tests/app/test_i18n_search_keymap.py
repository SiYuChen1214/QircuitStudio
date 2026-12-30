from qcs.app.i18n import Catalog
from qcs.app.keymap import Keymap
from qcs.app.search import best_score, fuzzy_score


def test_catalog_returns_key_when_missing() -> None:
    assert Catalog("zh_TW").tr("no.such.key") == "no.such.key"


def test_catalog_formats_params_and_survives_missing_param() -> None:
    c = Catalog("zh_TW", extra={"a": "共 {n} 個", "b": "缺 {x}"})
    assert c.tr("a", n=3) == "共 3 個"
    assert c.tr("b", n=3) == "缺 {x}"  # 參數不齊：回傳原文字，不當掉


def test_zh_tw_has_no_empty_values() -> None:
    c = Catalog("zh_TW")
    keys = c.keys()
    assert keys
    assert all(c.tr(k).strip() for k in keys)


def test_fuzzy_basics() -> None:
    assert fuzzy_score("主題", "切換淺色／深色主題") is not None
    assert fuzzy_score("zzz", "切換主題") is None
    assert fuzzy_score("", "任何") == 0


def test_fuzzy_prefers_contiguous_match() -> None:
    contiguous = fuzzy_score("theme", "toggle theme")
    scattered = fuzzy_score("theme", "t_h_e_m_e stuff")
    assert contiguous > scattered


def test_best_score_takes_max_over_texts() -> None:
    assert best_score("dark", ["切換主題", "view.toggle_theme", "dark"]) is not None
    assert best_score("qq", ["切換主題"]) is None


def test_keymap_override_and_conflict_detection(ctx) -> None:
    km = ctx.keymap
    assert km.keys_for(ctx.commands.get("edit.undo")) == ("Ctrl+Z",)
    km.set_keys("circuit.add_qubit", ["Ctrl+Z"])
    assert km.conflicts() == {"Ctrl+Z": ["edit.undo", "circuit.add_qubit"]}
    km.reset("circuit.add_qubit")
    assert km.conflicts() == {}


def test_keymap_persists_and_reloads(ctx) -> None:
    ctx.keymap.set_keys("view.toggle_theme", ["F9"])
    ctx.keymap.save()
    other = Keymap(ctx.paths.keymap_file, ctx.commands)
    other.load()
    assert other.keys_for(ctx.commands.get("view.toggle_theme")) == ("F9",)


def test_keymap_bad_file_falls_back_to_defaults(ctx) -> None:
    ctx.paths.keymap_file.write_text("不是 json", encoding="utf-8")
    ctx.keymap.load()
    assert ctx.keymap.overrides == {}


def test_prefix_conflicts_do_not_propagate_to_unrelated_sibling_shortcuts(ctx) -> None:
    km = ctx.keymap
    km.set_keys("edit.undo", ["Ctrl+K"])
    km.set_keys("edit.redo", ["Ctrl+K,Ctrl+T"])
    km.set_keys("circuit.add_qubit", ["Ctrl+K, Ctrl+Y"])
    conflicts = km.conflicts()
    assert set(conflicts["Ctrl+K"]) == {"edit.undo", "edit.redo", "circuit.add_qubit"}
    assert set(conflicts["Ctrl+K,Ctrl+T"]) == {"edit.undo", "edit.redo"}
    assert set(conflicts["Ctrl+K, Ctrl+Y"]) == {"edit.undo", "circuit.add_qubit"}
