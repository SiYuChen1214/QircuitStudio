"""範本註冊表。每個範本的原理說明放在字串表（鍵：template.<id>.desc），core 不含語言。

範本有兩種：
- 固定範本：`operations` 直接列出每個閘（Bell、使用者自存的範本）。
- 參數範本：`builder(values)` 依參數（位元數、目標…）產生閘；`params` 描述要問使用者什麼。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel
from qcs.core.registry import Registry

# 一個閘：(閘, 位元) 或 (閘, 位元, 參數算式) 或再加 {"clbits": …, "condition": …}
OpSpec = tuple


@dataclass(frozen=True)
class TemplateParam:
    id: str  # 對應字串表 template.param.<id>
    default: int
    minimum: int = 0
    maximum: int = 63
    choices: tuple[
        int, ...
    ] = ()  # 非空時是「選項」，值是 choices 之一（顯示字串鍵 template.param.<id>.<值>）


@dataclass(frozen=True)
class Template:
    id: str
    num_qubits: int = 2
    operations: tuple[OpSpec, ...] = ()  # 固定範本用
    owner: str = "builtin"
    group: str = "basic"  # 對話框分類：basic／algorithm／user
    params: tuple[TemplateParam, ...] = ()
    builder: Callable[[Mapping[str, int]], tuple[int, list[OpSpec]]] | None = None
    title_literal: str = ""  # 使用者自存的範本直接用名稱，不查字串表
    # 建議看哪個測量基底（"Z"／"X"；空字串＝沒有特別建議）。只影響直方圖「顯示哪一頁」，
    # 不改實驗設定，也不會讓已有的結果過期
    basis: str = ""
    extra: dict[str, Any] = field(default_factory=dict, compare=False)

    def defaults(self) -> dict[str, int]:
        return {p.id: p.default for p in self.params}

    def resolve(self, values: Mapping[str, int] | None = None) -> dict[str, int]:
        """補上預設值並檢查範圍；不合理就丟 ValueError（白話訊息）。"""
        merged = self.defaults()
        merged.update(values or {})
        for p in self.params:
            v = int(merged[p.id])
            if p.choices:
                if v not in p.choices:
                    raise ValueError(lmsg("core.templates.registry.01", id=p.id, v=v))
            elif not p.minimum <= v <= p.maximum:
                raise ValueError(
                    lmsg(
                        "core.templates.registry.02", id=p.id, minimum=p.minimum, maximum=p.maximum
                    )
                )
            merged[p.id] = v
        return merged

    def build(self, values: Mapping[str, int] | None = None) -> CircuitModel:
        if "snapshot" in self.extra:  # 使用者自存的範本：原樣還原（含具名參數、留空欄）
            return CircuitModel.from_snapshot(self.extra["snapshot"])
        if self.builder is not None:
            n, ops = self.builder(self.resolve(values))
        else:
            n, ops = self.num_qubits, list(self.operations)
        model = CircuitModel(num_qubits=n)
        for spec in ops:
            gate, qubits = spec[0], tuple(spec[1])
            params = tuple(spec[2]) if len(spec) > 2 and spec[2] else None
            extra = spec[3] if len(spec) > 3 else {}
            model.operations.append(
                model.new_operation(
                    gate,
                    qubits,
                    params,
                    clbits=extra.get("clbits"),
                    condition=extra.get("condition"),
                )
            )
        return model


class TemplateRegistry(Registry[Template]):
    def __init__(self) -> None:
        super().__init__("kind.template")


TEMPLATES = TemplateRegistry()
