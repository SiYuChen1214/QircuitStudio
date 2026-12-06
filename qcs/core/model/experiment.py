"""實驗設定：測量基底、shots、seed 與雜訊。和電路分開，因為同一個電路可以做很多種實驗。"""

from __future__ import annotations

from dataclasses import dataclass, field

from qcs.core.messages import lmsg

ALL_1Q = "all_1q"  # 所有單位元閘
ALL_2Q = "all_2q"  # 所有雙位元閘


@dataclass(frozen=True)
class NoiseRule:
    """一條雜訊規則：「某種通道，套用在哪些閘、哪些量子位元上」。

    - channel：通道代號，見 `qcs.core.noise.channels.NOISE_CHANNELS`（去極化、振幅阻尼…、讀取錯誤）。
    - gates：`"all_1q"`、`"all_2q"`，或 Qiskit 指令名稱的清單（例如 `("h", "cx")`）。讀取錯誤不看閘。
    - qubits：None＝所有量子位元；否則只套用在這些位元上（雙位元閘：兩個位元都要在清單裡）。
    - params：通道的參數，存成「（名稱, 數值）」的排序元組，這樣整條規則才能雜湊（frozen）。
    """

    channel: str
    params: tuple[tuple[str, float], ...] = ()
    gates: str | tuple[str, ...] = ALL_1Q
    qubits: tuple[int, ...] | None = None
    enabled: bool = True

    def __post_init__(self) -> None:
        from qcs.core.noise.channels import validate_rule  # 延遲載入：noise 套件也會用到這個檔案

        validate_rule(self)

    @classmethod
    def make(
        cls,
        channel: str,
        *,
        gates: str | tuple[str, ...] | list[str] = ALL_1Q,
        qubits: tuple[int, ...] | list[int] | None = None,
        enabled: bool = True,
        **params: float,
    ) -> NoiseRule:
        return cls(
            channel,
            tuple(sorted((k, float(v)) for k, v in params.items())),
            gates if isinstance(gates, str) else tuple(gates),
            None if qubits is None else tuple(int(q) for q in qubits),
            enabled,
        )

    @property
    def param_dict(self) -> dict[str, float]:
        return dict(self.params)


@dataclass(frozen=True)
class NoiseProfile:
    """一份雜訊設定。

    p1、p2、readout 是「快速設定」（作業用）：單位元閘去極化、雙位元閘去極化、每個位元讀錯的機率。
    rules 是進階規則，疊加在快速設定之後；規則怎麼組成見 `qcs.core.noise.plan`。
    """

    enabled: bool = True
    p1: float = 0.01  # 單位元閘的去極化機率
    p2: float = 0.05  # 雙位元閘的去極化機率
    readout: float = 0.03  # 每個位元讀錯的機率
    rules: tuple[NoiseRule, ...] = ()
    name: str = ""  # 存成檔案時的名稱
    source: str | None = None  # 保留給假後端，例如 "fake_backend:FakeManilaV2"（5b）

    def __post_init__(self) -> None:
        for name in ("p1", "p2", "readout"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(lmsg("core.model.experiment.01", name=name, value=value))


@dataclass(frozen=True)
class Experiment:
    bases: tuple[str, ...] = ("Z", "X")  # 要測量的基底；X 基底在測量前對每個位元加 H
    shots: int = 4096
    seed: int = 42
    noise: NoiseProfile = field(default_factory=NoiseProfile)
    # 取樣用的後端代號（外掛可以加）。不存進專案檔：它是這台電腦裝了哪些外掛的事，不是實驗本身
    backend: str = "aer"

    def __post_init__(self) -> None:
        if self.shots < 1:
            raise ValueError(lmsg("core.model.experiment.02"))
        if not self.bases or any(b not in ("Z", "X") for b in self.bases):
            raise ValueError(lmsg("core.model.experiment.03"))


def homework_experiment() -> Experiment:
    """作業「Bell 雜訊」預設：p1=0.01、p2=0.05、e=0.03、4096 shots、seed 42。"""
    return Experiment(
        bases=("Z", "X"), shots=4096, seed=42, noise=NoiseProfile(True, 0.01, 0.05, 0.03)
    )
