"""外掛重載要讀到最新的程式碼：同一秒內改了、檔案大小又相同的子模組也一樣。

Python 的位元組碼快取（__pycache__）用「原始檔修改時間（整數秒）＋大小」判斷過期；開發外掛時
很容易剛好同一秒改了同樣長度的內容（例如 "aaaa" 改成 "bbbb"），重新啟用卻還是舊的行為。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from qcs.gui.app import build_context

PLUGIN_ID = "dev.reload-test"
INIT = """
from qcs.app.settings import SettingSpec
from . import helper


def register(api):
    api.settings.register(
        SettingSpec(id="reload.value", type="str", default=helper.VALUE, title_key="reload.value", section="section.general")
    )
"""


def write_plugin(folder: Path, value: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.toml").write_text(
        f'id = "{PLUGIN_ID}"\nname = "reload"\nversion = "1"\napi_version = "1"\n', encoding="utf-8"
    )
    (folder / "__init__.py").write_text(INIT, encoding="utf-8")
    (folder / "helper.py").write_text(f'VALUE = "{value}"\n', encoding="utf-8")


def value_seen_by_the_plugin(ctx) -> str:
    return ctx.settings.get("reload.value")


def test_reload_picks_up_a_same_second_same_size_edit_of_a_submodule(paths, monkeypatch) -> None:
    monkeypatch.setattr(sys, "dont_write_bytecode", False)  # 測試環境預設不寫快取，這個測試要它寫
    folder = paths.user_plugins_dir / "reload-test"
    write_plugin(folder, "aaaa")
    ctx, host = build_context(paths, gui=False)
    host.discover()
    host.enable(PLUGIN_ID)
    assert value_seen_by_the_plugin(ctx) == "aaaa"
    assert any((folder / "__pycache__").glob("helper*.pyc"))  # 第一次載入留下了快取

    stat = (folder / "helper.py").stat()
    (folder / "helper.py").write_text('VALUE = "bbbb"\n', encoding="utf-8")  # 大小相同
    os.utime(folder / "helper.py", ns=(stat.st_atime_ns, stat.st_mtime_ns))  # 修改時間也一樣
    host.disable(PLUGIN_ID)
    host.enable(PLUGIN_ID)
    assert value_seen_by_the_plugin(ctx) == "bbbb"


def test_reload_picks_up_a_brand_new_submodule(paths) -> None:
    folder = paths.user_plugins_dir / "reload-test"
    write_plugin(folder, "aaaa")
    _ctx, host = build_context(paths, gui=False)
    host.discover()
    host.enable(PLUGIN_ID)
    (folder / "extra.py").write_text("OTHER = 1\n", encoding="utf-8")
    (folder / "__init__.py").write_text(
        INIT.replace(
            "from . import helper", "from . import helper, extra\nassert extra.OTHER == 1"
        ),
        encoding="utf-8",
    )
    host.disable(PLUGIN_ID)
    host.enable(PLUGIN_ID)
    assert host.plugins[PLUGIN_ID].status == "enabled", host.plugins[PLUGIN_ID].error


def test_unwritable_bytecode_folder_does_not_break_loading(paths, monkeypatch) -> None:
    folder = paths.user_plugins_dir / "reload-test"
    write_plugin(folder, "aaaa")
    _ctx, host = build_context(paths, gui=False)
    host.discover()
    import shutil

    def refuse(*_a, **_k):
        raise PermissionError("唯讀")

    monkeypatch.setattr(shutil, "rmtree", refuse)  # 清不掉快取：照樣要能載入
    host.enable(PLUGIN_ID)
    assert host.plugins[PLUGIN_ID].status == "enabled"
