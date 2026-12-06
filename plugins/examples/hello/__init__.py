"""最小的外掛範例。

一個外掛就是一個資料夾：plugin.toml（中繼資料）＋ __init__.py（提供 register(api)）。
外掛註冊的東西會被系統蓋上「擁有者」章；停用外掛時，這些東西會一次全部移除。
"""

from qcs.app.commands import Command, CommandContext
from qcs.app.settings import SettingSpec

PREFIX = "com.qcircuitstudio.example-hello"


def say_hello(ctx: CommandContext) -> None:
    name = ctx.app.settings.get(f"{PREFIX}.name")
    ctx.app.services.get("notify", print)(ctx.app.tr(f"{PREFIX}.greeting", name=name))


def register(api) -> None:
    # 雙語：每種語言各呼叫一次 add_strings（language 指定的只在介面是那個語言時使用）
    api.add_strings(
        {
            f"{PREFIX}.cmd": "範例：打招呼",
            f"{PREFIX}.setting": "打招呼的對象",
            f"{PREFIX}.greeting": "哈囉，{name}！",
            "cat.example": "範例",
        },
        language="zh_TW",
    )
    api.add_strings(
        {
            f"{PREFIX}.cmd": "Example: say hello",
            f"{PREFIX}.setting": "Who to greet",
            f"{PREFIX}.greeting": "Hello, {name}!",
            "cat.example": "Example",
        },
        language="en",
    )
    api.settings.register(
        SettingSpec(
            id=f"{PREFIX}.name",
            type="str",
            default="量子世界" if api.language == "zh_TW" else "quantum world",
            title_key=f"{PREFIX}.setting",
            section="section.general",
            tags=("hello", "打招呼", "範例"),
        )
    )
    api.commands.register(
        Command(
            id="example.hello",
            title_key=f"{PREFIX}.cmd",
            category="cat.example",
            handler=say_hello,
            keywords=("hello", "打招呼", "範例", "example"),
        )
    )
