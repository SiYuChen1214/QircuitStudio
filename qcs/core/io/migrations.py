"""存檔格式的升級。

鐵則（CONVENTIONS.md 第 8 條）：所有存檔格式都帶 `format_version`。要改格式時：
1. 把 CURRENT_VERSION 加 1；
2. 在 MIGRATIONS 加一個「從舊版升到新版」的函式（輸入輸出都是 dict）；
3. 把舊版的範例檔放進 tests/data/projects/，並確認它還能開啟。

讀取時升到目前版本。存檔時，只有超過 16 個位元的模型需要第 9 版。
第 8 版另有選填的 `hamiltonian_full`，升級時以這個欄位的完整模型為準。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from qcs.core.messages import lmsg

# 一般專案保留第 8 版的相容性。只有大型哈密頓量需要第 9 版。
DEFAULT_WRITE_VERSION = 8
V8_MAX_MODEL_QUBITS = 16
CURRENT_VERSION = 9

Migration = Callable[[dict[str, Any]], dict[str, Any]]


def _v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    """第 2 版新增：電路的閘可以有 clbits（測量寫入的古典位元）與 if（條件）。

    舊檔案沒有這兩個欄位，意思就是「沒有」，所以內容不必改；升版的目的是讓舊版程式
    開到含測量的新檔案時，明確地說「請更新」，而不是默默讀錯。
    """
    return data


def _v2_to_v3(data: dict[str, Any]) -> dict[str, Any]:
    """第 3 版新增：閘可以有 col（最小欄位），讓使用者能在電路中留空欄。

    舊檔案沒有 col，意思是 0（純靠左排版），所以內容不必改。
    """
    return data


def _v3_to_v4(data: dict[str, Any]) -> dict[str, Any]:
    """第 4 版新增：電路可以有 definitions（自訂閘定義），閘代號可以是 custom:名稱。

    舊檔案沒有這個欄位，意思是「沒有自訂閘」，所以內容不必改。
    """
    return data


def _v4_to_v5(data: dict[str, Any]) -> dict[str, Any]:
    """第 5 版新增：實驗的雜訊（experiment.noise）可以有 rules（進階雜訊規則）、name、source。

    舊檔案沒有這些欄位，意思是「只有快速設定 p1、p2、readout」，所以內容不必改。
    """
    return data


def _v5_to_v6(data: dict[str, Any]) -> dict[str, Any]:
    """第 6 版新增：頂層可以有 inspector（逐步檢視：條件式斷點、量子態斷言、糾纏曲線的二分、
    固定基準的基準步與比理想態還是雜訊態）。

    舊檔案沒有這個欄位，意思是「沒有任何斷點與斷言，其他用預設」，所以內容不必改。
    """
    return data


def _v6_to_v7(data: dict[str, Any]) -> dict[str, Any]:
    """新增可選的哈密頓量欄位；舊專案仍預設沒有模型。"""
    return data


# 第 8 版：使用者寫的位元字串與 Pauli 字串改成最左邊是 q0（之前最右邊是 q0）
_PROB_BITS = re.compile(r"([Pp]\(\s*(?:\\ket\{\s*|\|?\s*))([01]+)")
_KET_BITS = re.compile(r"(\\ket\{\s*|\|\s*)([01]+)(?=\s*(?:\}|\\rangle|⟩|>))")
# 沒有下標的 Pauli 字串（例如 ZZI）；X_0 這種寫法跟順序無關，不用動
_PAULI_WORD = re.compile(r"(?<![A-Za-z_\\])[IXYZ]{2,}(?![A-Za-z_\d{])")


def _reverse_group(pattern: re.Pattern[str], text: str) -> str:
    return pattern.sub(lambda m: m.group(1) + m.group(2)[::-1], text)


def _v7_to_v8(data: dict[str, Any]) -> dict[str, Any]:
    """第 8 版：介面上的位元順序改成最左邊是 q0（qcs.core.bitorder）。

    舊檔案裡使用者自己打的字串是舊順序（最右邊是 q0），這裡把它們倒過來，意思才不會變：
    條件式斷點的 P(|…⟩)、量子態斷言的 |…⟩、自訂哈密頓量裡沒有下標的 Pauli 字串。
    電路、自訂閘的矩陣與其他資料本來就是 Qiskit 慣例，不必改。
    """
    inspector = data.get("inspector")
    if isinstance(inspector, dict):
        for item in inspector.get("breakpoints") or []:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                item["text"] = _reverse_group(_PROB_BITS, item["text"])
        for item in inspector.get("assertions") or []:
            if isinstance(item, dict) and isinstance(item.get("expected"), str):
                item["expected"] = _reverse_group(_KET_BITS, item["expected"])
    model = data.get("hamiltonian")
    if isinstance(model, dict) and isinstance(model.get("expression"), str):
        model["expression"] = _PAULI_WORD.sub(lambda m: m.group(0)[::-1], model["expression"])
    return data


def _v8_to_v9(data: dict[str, Any]) -> dict[str, Any]:
    """保留第 8 版的位元順序。舊檔可能另存了給早期程式看的 16 位元副本。"""
    if "hamiltonian_full" in data:
        data["hamiltonian"] = data.pop("hamiltonian_full")
        return data
    model = data.get("hamiltonian")
    if isinstance(model, dict):
        size = model.get("qubits")
        if isinstance(size, int) and size > V8_MAX_MODEL_QUBITS:
            raise FormatError(lmsg("physics.error.spec", limit=V8_MAX_MODEL_QUBITS))
    return data


# 鍵是「舊版本」：MIGRATIONS[1] 把 1 版升到 2 版，依此類推。
MIGRATIONS: dict[int, Migration] = {
    1: _v1_to_v2,
    2: _v2_to_v3,
    3: _v3_to_v4,
    4: _v4_to_v5,
    5: _v5_to_v6,
    6: _v6_to_v7,
    7: _v7_to_v8,
    8: _v8_to_v9,
}


class FormatError(ValueError):
    """檔案打不開。訊息是給使用者看的白話文。"""


def migrate(
    data: dict[str, Any],
    *,
    current: int = CURRENT_VERSION,
    migrations: Mapping[int, Migration] | None = None,
) -> dict[str, Any]:
    """把任何舊版的存檔 dict 升級到目前的格式。"""
    table = MIGRATIONS if migrations is None else migrations
    version = data.get("format_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise FormatError(lmsg("core.io.migrations.01"))
    if version > current:
        raise FormatError(lmsg("core.io.migrations.02", version=version, current=current))
    data = dict(data)
    while version < current:
        step = table.get(version)
        if step is None:
            raise FormatError(lmsg("core.io.migrations.03", version=version))
        data = step(data)
        version += 1
        data["format_version"] = version
    return data
