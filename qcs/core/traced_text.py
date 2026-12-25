"""改寫文字，並記得改寫後的每個字是從哪裡來的。

自訂 Pauli 和在解析之前要改寫好幾次（`Z_0 Z_1` 展開成 `ZZII`、LaTeX 換成一般算式），解析器數到的是
改寫後的位置。錯誤訊息要指回使用者打的字，就靠這裡一步步往回查。平常只記下每一段的來源，出錯才查。
"""

from __future__ import annotations

import re
from collections.abc import Callable


class TracedText:
    """內容不會變：每次改寫都傳回新的一份，並記住前一份。`strip`、`replace`、`sub` 的結果和
    `str`、`re` 的同名函式一樣。"""

    __slots__ = ("_before", "_pieces", "text")

    def __init__(self, text: str) -> None:
        self.text = text
        self._before: TracedText | None = None
        self._pieces: list[tuple[str, int]] = []

    def rebuild(self, pieces: list[tuple[str, int]]) -> TracedText:
        """由左到右接成新的文字。每一段是（文字, 它來自現在的第幾個字）。"""
        new = TracedText("".join([piece for piece, _start in pieces]))
        new._before, new._pieces = self, pieces
        return new

    def strip(self) -> TracedText:
        return self.rebuild([(self.text.strip(), len(self.text) - len(self.text.lstrip()))])

    def replace(self, old: str, new: str) -> TracedText:
        return self.sub(re.escape(old), new) if old in self.text else self

    def sub(
        self, pattern: str | re.Pattern[str], new: str | Callable[[re.Match[str]], str]
    ) -> TracedText:
        pieces: list[tuple[str, int]] = []
        done = 0
        for m in re.finditer(pattern, self.text):
            pieces.append((self.text[done : m.start()], done))
            pieces.append((new if isinstance(new, str) else new(m), m.start()))
            done = m.end()
        return self.rebuild([*pieces, (self.text[done:], done)])

    def source(self, index: int) -> int:
        """第 index 個字，在最早的文字裡是第幾個（都從 0 數）。

        照抄的字各自對應。換過的字都算在被換掉的那一段的開頭，憑空補上的字算在它後面那個字。
        """
        text = self
        while text._before is not None:
            if not 0 <= index < len(text.text):
                raise IndexError(index)
            for piece, start in text._pieces:
                if index < len(piece):
                    copied = text._before.text.startswith(piece, start)
                    index = start + index if copied else start
                    break
                index -= len(piece)
            text = text._before
        return index
