"""批次掃描使用的 WSL Aer 環境。"""

from pathlib import Path


def wsl_python() -> list[str]:
    return [
        "wsl.exe",
        "-d",
        "Ubuntu-24.04",
        "--cd",
        str(Path(__file__).resolve().parents[3]),
        "--",
        "/opt/qcs-aer/bin/python",
    ]
