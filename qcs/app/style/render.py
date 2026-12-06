"""把設計權杖代入 QSS 樣板。純文字處理，所以放在 app 層，可以不開視窗就測試。"""

from __future__ import annotations

import re

from qcs.app.style.tokens import Tokens
from qcs.core.messages import lmsg

_PLACEHOLDER = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}")
# 找出「用作文字色」的權杖：`color: {{...}}`，不包含 background-color、selection-color 等
TEXT_COLOR_USE = re.compile(r"(?<![\w-])color:\s*\{\{\s*([\w.\-]+)\s*\}\}")


def render_qss(template: str, tokens: Tokens) -> str:
    """樣板裡引用了不存在的權杖就丟出 KeyError，不要默默產生壞掉的樣式。"""

    def substitute(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in tokens:
            raise KeyError(lmsg("app.style.render.01", key=key))
        return str(tokens[key])

    return _PLACEHOLDER.sub(substitute, template)


def text_color_tokens(template: str) -> set[str]:
    """樣板裡被當成文字色使用的權杖名稱集合。"""
    return set(TEXT_COLOR_USE.findall(template))
