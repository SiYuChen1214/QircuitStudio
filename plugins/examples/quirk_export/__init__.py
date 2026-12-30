"""範例外掛：匯出 Quirk JSON。

示範「匯出格式」這個擴充點：`api.exporters.register(ExportFormat(...))`。
你只要寫 `build(model) -> str`（把電路轉成檔案內容）；系統會自動加一個命令「匯出：<格式>…」
（在「檔案 → 匯出」選單與命令面板），按下去跳出存檔視窗、寫檔、顯示結果。不用碰 Qt。

Quirk（https://algassert.com/quirk）是網頁量子電路模擬器。它的 Circuit JSON 是
`{"cols": [[…], […]]}`：每個元素是一欄，欄裡每個位置對應一條線（第一個位置是最上面那條線，
也就是 q0），`1` 表示這條線這一欄沒有閘。閘用它的代號字串：`"H"`、`"X"`、`"Z^½"`（S）、
`"T"`、`"•"`（控制點）、`"Swap"`、`"Measure"`…（代號對照 Quirk 的原始碼 `src/gates/`）。

⚠ Quirk 的規則：同一欄裡的「控制點」會控制那一欄**所有**其他的閘。所以這裡把有控制點的閘和 Swap
各自放在自己的一欄，只有沒有控制的單位元閘才共用一欄；不然 CX(0,1) 旁邊的 H(2) 會變成受控 H。

只支援常見的閘；用到其他閘（旋轉角、自訂閘…）或測量結果的條件，會用白話說明哪些不支援。
"""

from __future__ import annotations

import json

from qcs.core.exporters import ExportFormat

PREFIX = "com.qcircuitstudio.example-quirk-export"

# 單位元閘：我們的代號 → Quirk 的代號（Quirk 的 S、T 都是 Z 的冪次）
SINGLE = {
    "h": "H",
    "x": "X",
    "y": "Y",
    "z": "Z",
    "s": "Z^½",
    "sdg": "Z^-½",
    "t": "T",
    "tdg": "T^-1",
    "sx": "X^½",
    "sxdg": "X^-½",
}
# 受控閘：我們的代號 → 被控制的 Quirk 閘（控制位元的個數看電路上的位元數）
CONTROLLED = {"cx": "X", "cy": "Y", "cz": "Z", "ch": "H", "ccx": "X", "c3x": "X", "mcx": "X"}
CONTROL = "•"
IGNORED = {"id", "barrier"}  # 不影響結果：直接略過

TEXT = {
    "zh_TW": {
        "title": "Quirk JSON",
        "condition": "Quirk 沒有「依測量結果決定要不要做」的閘，所以含條件（if）的電路沒辦法匯出。",
        "unsupported": "這些閘這個範例還不會轉成 Quirk：{gates}。（支援：{supported}）",
        "supported_note": "H、X、Y、Z、S、S†、T、T†、√X、√X†、CX、CY、CZ、CH、CCX、SWAP、CSWAP、測量",
    },
    "en": {
        "title": "Quirk JSON",
        "condition": "Quirk has no gate that depends on a measurement result, so a circuit with a condition (if) cannot be exported.",
        "unsupported": "This example cannot convert these gates to Quirk yet: {gates}. (Supported: {supported})",
        "supported_note": "H, X, Y, Z, S, S†, T, T†, √X, √X†, CX, CY, CZ, CH, CCX, SWAP, CSWAP, measure",
    },
}


def build_quirk_json(model, text: dict[str, str] | None = None) -> str:
    """把電路轉成 Quirk 的 Circuit JSON（文字）。轉不了就丟 ValueError，訊息是白話。"""
    text = text or TEXT["zh_TW"]
    n = model.num_qubits
    cols: list[list] = []
    plain: dict[int, str] = {}  # 目前這一欄裡「沒有控制的單位元閘」：位元 → Quirk 代號
    unsupported: list[str] = []

    def flush() -> None:
        if plain:
            col: list = [1] * n
            for q, gate in plain.items():
                col[q] = gate
            cols.append(col)
            plain.clear()

    def alone(entries: dict[int, str]) -> None:
        flush()
        col: list = [1] * n
        for q, gate in entries.items():
            col[q] = gate
        cols.append(col)

    for op in model.operations:
        if op.condition is not None:
            raise ValueError(text["condition"])
        gate, qubits = op.gate, op.qubits
        if gate in IGNORED:
            continue
        if gate in SINGLE:
            if qubits[0] in plain:  # 同一條線已經有閘了：先結束這一欄，順序才不會錯
                flush()
            plain[qubits[0]] = SINGLE[gate]
        elif gate == "measure":
            if qubits[0] in plain:
                flush()
            plain[qubits[0]] = "Measure"
        elif gate in CONTROLLED:
            *controls, target = qubits  # 我們的模型：控制位元在前、目標在最後
            alone({**{q: CONTROL for q in controls}, target: CONTROLLED[gate]})
        elif gate == "swap":
            alone({q: "Swap" for q in qubits})
        elif gate == "cswap":
            control, a, b = qubits
            alone({control: CONTROL, a: "Swap", b: "Swap"})
        else:
            unsupported.append(gate)
    if unsupported:
        raise ValueError(
            text["unsupported"].format(
                gates=", ".join(sorted(set(unsupported))), supported=text["supported_note"]
            )
        )
    flush()
    return json.dumps({"cols": cols}, ensure_ascii=False, separators=(",", ":")) + "\n"


def register(api) -> None:
    api.add_strings({f"{PREFIX}.title": TEXT["zh_TW"]["title"]}, language="zh_TW")
    api.add_strings({f"{PREFIX}.title": TEXT["en"]["title"]}, language="en")
    # 錯誤訊息的語言：外掛啟用時依目前的介面語言決定（語言只有重新啟動才會換）
    text = TEXT.get(api.language, TEXT["zh_TW"])
    api.exporters.register(
        ExportFormat(
            id="quirk-json",
            title_key=f"{PREFIX}.title",
            extension=".json",
            build=lambda model: build_quirk_json(model, text),
            keywords=("quirk", "json", "algassert"),
        )
    )
