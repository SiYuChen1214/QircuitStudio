from qcs.core.gates import standard  # noqa: F401  載入時註冊內建閘
from qcs.core.gates.registry import GATES, GateSpec

__all__ = ["GATES", "GateSpec"]
