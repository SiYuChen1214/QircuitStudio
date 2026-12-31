"""計算用到的套件版本，由執行計算的那一端取得，執行紀錄才說得出結果是用什麼算出來的。"""

from __future__ import annotations

import platform
from importlib.metadata import version

from qcs.core.model.experiment import Experiment
from qcs.core.noise.fake import fake_backend_name


def runtime_versions(experiment: Experiment) -> dict[str, str]:
    """{名稱: 版本}。套件用 pip 的名稱，才能直接寫成 `pip install 名稱==版本`。"""
    import qiskit
    import qiskit_aer

    from qcs.build_info import display_version

    versions = {
        "Qircuit Studio": display_version(),
        "Python": platform.python_version(),
        "qiskit": qiskit.__version__,
        "qiskit-aer": qiskit_aer.__version__,
    }
    if experiment.noise.enabled and fake_backend_name(experiment.noise.source) is not None:
        # 假後端的校正資料跟著這個套件走，版本不同雜訊就可能不同。只查安裝資料：載入整個套件要 1～2 秒
        versions["qiskit-ibm-runtime"] = version("qiskit-ibm-runtime")
    return versions
