"""設定檔中範本的檔名和內部名稱都要檢查。"""

from __future__ import annotations

import json

from qcs.app.paths import resolve_paths
from qcs.app.profile import TEMPLATES as TEMPLATE_CATEGORY
from qcs.app.profile import Profile, apply_profile
from qcs.core.model import CircuitModel
from qcs.core.templates import TEMPLATES
from qcs.core.templates.user import delete_user_template, save_user_template


def _text(name, n):
    return json.dumps(
        {"format_version": 1, "name": name, "circuit": CircuitModel(num_qubits=n).snapshot()}
    )


def test_profile_checks_existing_and_new_template_files_and_titles(tmp_path):
    from qcs.gui.app import build_context

    (tmp_path / "plugins").mkdir()
    ctx, _host = build_context(resolve_paths(program=tmp_path), gui=False)
    folder = ctx.paths.templates_dir
    original = save_user_template(folder, "AB", CircuitModel(num_qubits=2))
    before = original.read_bytes()
    profile = Profile(
        templates={
            "AB.qcs.json": _text("Different", 4),
            "AAA.qcs.json": _text("A:B", 5),
            "copy.qcs.json": _text("User", 3),
            "other.qcs.json": _text("user", 6),
            "long.qcs.json": _text("電" * 80 + "1", 7),
            "another.qcs.json": _text("電" * 80 + "2", 8),
        }
    )
    try:
        report = apply_profile(ctx, profile, {TEMPLATE_CATEGORY}, backup=False)
        assert report.applied[TEMPLATE_CATEGORY] == 2
        assert len(report.warnings) == 4
        assert original.read_bytes() == before
        assert TEMPLATES.get("user.AB").title_literal == "AB"
        assert TEMPLATES.get("user.User").num_qubits == 3
        delete_user_template(folder, "user.User")
        assert not (folder / "copy.qcs.json").exists()
        replacement = Profile(templates={"AB.qcs.json": _text("AB", 4)})
        report = apply_profile(ctx, replacement, {TEMPLATE_CATEGORY}, backup=False)
        assert report.applied[TEMPLATE_CATEGORY] == 1 and not report.warnings
        assert TEMPLATES.get("user.AB").num_qubits == 4
    finally:
        TEMPLATES.unregister_owner("user")
