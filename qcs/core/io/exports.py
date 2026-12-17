"""結果匯出：數值表（CSV）。"""

from __future__ import annotations

import csv
from pathlib import Path

from qcs.core import bitorder
from qcs.core.messages import lmsg
from qcs.core.sim.service import SimResult


def numbers_rows(result: SimResult) -> list[list[str]]:
    """「項目, 值, 說明」三欄的表格。數字只來自實際計算的結果。"""
    rows: list[list[str]] = [
        [lmsg("core.io.exports.01"), lmsg("core.io.exports.02"), lmsg("core.io.exports.03")]
    ]
    rows.append(["shots", str(result.shots), lmsg("core.io.exports.04")])
    rows.append(["seed", str(result.seed), lmsg("core.io.exports.05")])
    rows.append(
        [
            lmsg("core.io.exports.06"),
            lmsg("core.io.exports.07") if result.noise_enabled else lmsg("core.io.exports.08"),
            "",
        ]
    )
    if result.fidelity is not None:
        rows.append(["F", f"{result.fidelity:.6f}", lmsg("core.io.exports.09")])
    for basis, br in result.bases.items():
        rows.append(
            [
                lmsg("core.io.exports.10", basis=basis),
                f"{br.ideal_parity:+.4f}",
                lmsg("core.io.exports.11", basis=basis),
            ]
        )
        if br.noisy_parity is not None:
            rows.append(
                [
                    lmsg("core.io.exports.12", basis=basis),
                    f"{br.noisy_parity:+.4f}",
                    lmsg("core.io.exports.13", basis=basis),
                ]
            )
        if basis == "Z" and br.noisy_odd_probability is not None:
            rows.append(
                [
                    lmsg("core.io.exports.14"),
                    f"{br.noisy_odd_probability:.5f}",
                    lmsg("core.io.exports.15"),
                ]
            )
        for label, counts in (
            (lmsg("core.io.exports.19"), br.ideal_counts),
            (lmsg("core.io.exports.20"), br.noisy_counts),
        ):
            if counts is None:
                continue
            # 位元字串依介面順序（最左邊是 q0／c0），和直方圖一致
            for state, n in sorted(bitorder.display_counts(counts).items()):
                rows.append(
                    [
                        lmsg("core.io.exports.16", label=label, basis=basis, state=state),
                        str(n),
                        lmsg(
                            "core.io.exports.17",
                            v="c0" if result.measure_bits else "q0",
                            shots=n / result.shots,
                        ),
                    ]
                )
    return rows


def write_csv(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig：Excel 開啟中文 CSV 才不會亂碼
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        csv.writer(fh).writerows(rows)
