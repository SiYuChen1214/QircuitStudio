"""量子與古典暫存器：把一組位元綁成有名字的群組（例如 data[3]、ancilla[1]）。

暫存器只是「命名與分組」，位元的編號仍是全電路連續的 0、1、2…，閘照舊用編號。
模型裡存的是 `[(名稱, 大小), …]`；空的就是預設（量子 q、古典 c 各一組）。
存的清單和實際位元數對不上時（例如之後又新增了量子位元），由 `effective_*` 補齊或截掉，
所以介面永遠拿到「總和剛好等於位元數」的清單。
"""

from __future__ import annotations

import re

from qcs.core.messages import lmsg

Register = tuple[str, int]

DEFAULT_QNAME = "q"
DEFAULT_CNAME = "c"
MAX_REGISTER_SIZE = 64
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
# QASM 的關鍵字：當暫存器名稱會讓匯出的檔案壞掉
_RESERVED = frozenset(
    {"gate", "qubit", "bit", "measure", "reset", "barrier", "if", "else", "for", "while", "include",
     "U", "CX", "pi", "input", "output", "const", "def", "return", "qreg", "creg", "opaque", "OPENQASM",
     "float", "int", "uint", "angle", "bool", "complex", "duration", "stretch", "let", "break", "continue",
     "end", "switch", "case", "default", "delay", "box", "pragma", "extern", "gphase", "inv", "pow", "ctrl", "negctrl"}
)  # fmt: skip


def validate_register_name(name: str) -> None:
    if not _NAME.match(name):
        raise ValueError(lmsg("core.model.registers.01"))
    if name in _RESERVED:
        raise ValueError(lmsg("core.model.registers.02", name=name))


def effective(registers: list[Register], total: int, default_name: str) -> list[Register]:
    """讓清單的大小總和剛好等於 total：不夠就把差額補在最後（沒有任何暫存器時用預設名稱），
    太多就從最後面截掉。"""
    if total <= 0:
        return []
    if not registers:
        return [(default_name, total)]
    out: list[Register] = []
    remaining = total
    for name, size in registers:
        if remaining <= 0:
            break
        take = min(size, remaining)
        out.append((name, take))
        remaining -= take
    if remaining > 0:
        name = default_name
        taken = {n for n, _ in out}
        while name in taken:
            name += "_"
        out.append((name, remaining))
    return out


def locate(registers: list[Register], index: int) -> tuple[str, int]:
    """全電路編號 → (暫存器名稱, 暫存器內的編號)。"""
    base = 0
    for name, size in registers:
        if index < base + size:
            return name, index - base
        base += size
    raise IndexError(index)


def is_default(registers: list[Register], default_name: str) -> bool:
    return not registers or (len(registers) == 1 and registers[0][0] == default_name)
