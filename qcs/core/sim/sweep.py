"""用 Aer 的 CPU 或 CUDA 掃描 .qcs 電路的單一角度，輸出精確狀態向量的摘要。"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from time import perf_counter, time

import numpy as np

from qcs.core.convert import to_qiskit
from qcs.core.io.project import from_dict
from qcs.core.messages import lmsg
from qcs.core.model import CircuitModel
from qcs.core.sim.device import wsl_python
from qcs.core.sim.service import MAX_STATEVECTOR_QUBITS

CACHE_TTL_SECONDS = 24 * 60 * 60
# 剛寫好的檔案，修改時間常比 time() 晚一點點（Windows 實測 2000 次有 331 次，最多約 2.4e-7 秒，
# 是浮點數的捨入）：容許這麼一點，否則剛量好的時間有時會被當成「未來的檔案」丟掉。
# 真的來自未來（例如時鐘被調回去）的快取仍然不用
CLOCK_SKEW_SECONDS = 1.0
GPU_MIN_SAVING = 0.10


def _cache_path(model: CircuitModel) -> Path:
    root = Path(
        os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    )
    key = [
        model.num_qubits,
        [(op.gate, op.qubits) for op in model.operations],
        model.definitions,
        sys.executable,
        version("qiskit-aer"),
        [
            os.environ.get(k)
            for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "CUDA_VISIBLE_DEVICES")
        ],
    ]
    digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    return root / "QCircuitStudio" / "sweep-v1" / f"{digest}.json"


def _load_timings(path: Path) -> dict:
    try:
        if -CLOCK_SKEW_SECONDS <= time() - path.stat().st_mtime < CACHE_TTL_SECONDS:
            data = json.loads(path.read_text(encoding="utf-8"))
            if set(data) == {"CPU", "GPU"} and all(
                len(pair) == 2
                and all(isinstance(v, (int, float)) and np.isfinite(v) and v >= 0 for v in pair)
                for pair in data.values()
            ):
                return data
    except (OSError, TypeError, ValueError, AttributeError):
        pass
    return {}


def _save_timings(path: Path, timings: dict) -> None:
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(timings, stream)
        temporary.replace(path)
    except OSError:
        if temporary is not None:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)


def _select_device(estimates: dict[str, float]) -> str:
    return (
        "GPU"
        if estimates.get("GPU", float("inf")) < estimates["CPU"] * (1 - GPU_MIN_SAVING)
        else "CPU"
    )


def states(model: CircuitModel, name: str, angles: np.ndarray, device: str):
    from qiskit import transpile
    from qiskit_aer import AerSimulator

    backend = AerSimulator(method="statevector", device=device, precision="double")
    if device not in backend.available_devices():
        raise RuntimeError(
            lmsg("core.sim.sweep.01", device=device, available_devices=backend.available_devices())
        )
    for angle in angles:
        model.set_variable(name, float(angle))
        # 每點重新求值，包含非線性算式與其他固定參數。
        circuit = to_qiskit(model, for_state=True)
        circuit.save_statevector()
        compiled = transpile(circuit, backend, optimization_level=0)
        result = backend.run(compiled, shots=1).result()
        if not result.success or result.results[0].metadata.get("device") != device:
            raise RuntimeError(lmsg("core.sim.sweep.02", device=device, status=result.status))
        yield np.asarray(result.get_statevector().data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", help=".qcs 專案路徑")
    parser.add_argument("parameter", help="電路使用的具名角度參數")
    parser.add_argument("--device", choices=["auto", "CPU", "GPU", "compare"], default="auto")
    parser.add_argument("--points", type=int, default=100)
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--stop", type=float, default=2 * np.pi, help="弧度，右端點不納入")
    args = parser.parse_args()
    if args.points < 1 or not np.isfinite([args.start, args.stop]).all():
        parser.error("點數須為正整數，角度須為有限值")
    data = sys.stdin.buffer.read() if args.project == "-" else Path(args.project).read_bytes()
    if args.device == "auto":
        model = from_dict(json.loads(data)).model
        if model.num_qubits < 18 or args.points < 16:
            args.device = "CPU"
        else:
            command = [
                sys.executable,
                "-m",
                "qcs.core.sim.sweep",
                "-",
                args.parameter,
                "--start",
                str(args.start),
                "--stop",
                str(args.stop),
            ]

            def batch(device, points):
                run = subprocess.run(
                    [*command, "--device", device, "--points", str(points)],
                    input=data,
                    capture_output=True,
                    check=True,
                )
                return json.loads(run.stdout)

            cache = _cache_path(model)
            timings = _load_timings(cache)
            cache_hit = bool(timings)
            pilot_points = min(8, args.points // 4)
            for device in ("CPU", "GPU"):
                if device in timings:
                    continue
                start = perf_counter()
                try:
                    pilot = batch(device, pilot_points)
                except subprocess.CalledProcessError as exc:
                    if device == "CPU":
                        parser.error(exc.stderr.decode(errors="replace"))
                    continue
                steady = (pilot["seconds"][device] - pilot["first_point_seconds"][device]) / (
                    pilot_points - 1
                )
                startup = max(0.0, perf_counter() - start - pilot_points * steady)
                timings[device] = [startup, steady]
            if not cache_hit and "GPU" in timings:
                _save_timings(cache, timings)
            estimates = {
                d: startup + args.points * steady for d, (startup, steady) in timings.items()
            }
            selected = _select_device(estimates)
            try:
                result = batch(selected, args.points)
            except subprocess.CalledProcessError:
                if selected == "CPU":
                    raise
                with contextlib.suppress(OSError):
                    cache.unlink(missing_ok=True)
                selected = "CPU"
                result = batch(selected, args.points)
            result.update(
                selected_device=selected, estimated_seconds=estimates, cache_hit=cache_hit
            )
            print(json.dumps(result))
            return 0
    if os.name == "nt" and args.device != "CPU":
        from qiskit_aer import AerSimulator

        if "GPU" not in AerSimulator().available_devices():
            # 單次啟動 WSL，整批角度都在同一行程內執行。
            command = [
                *wsl_python(),
                "-m",
                "qcs.core.sim.sweep",
                "-",
                args.parameter,
                "--device",
                args.device,
                "--points",
                str(args.points),
                "--start",
                str(args.start),
                "--stop",
                str(args.stop),
            ]
            return subprocess.run(command, input=data, check=False).returncode
    model = from_dict(json.loads(data)).model
    if args.parameter not in model.variables or not model.variable_in_use(args.parameter):
        parser.error("請指定電路中實際使用的參數")
    if model.num_qubits > MAX_STATEVECTOR_QUBITS or model.state_blocker() is not None:
        parser.error("此電路超出精確純態模擬範圍")
    angles = np.linspace(args.start, args.stop, args.points, endpoint=False)
    devices = ["CPU", "GPU"] if args.device == "compare" else [args.device]
    streams = {d: states(model, args.parameter, angles, d) for d in devices}
    seconds = dict.fromkeys(devices, 0.0)
    first_point_seconds = {}
    rows = []
    max_error = 0.0
    for angle in angles:
        vectors = {}
        for device, stream in streams.items():
            start = perf_counter()
            vector = next(stream)
            probability_one = float(np.vdot(vector[1::2], vector[1::2]).real)
            seconds[device] += perf_counter() - start
            if not rows:
                first_point_seconds[device] = seconds[device]
            vectors[device] = vector
        row = {"angle": float(angle), "p_q0_one": probability_one}
        if len(devices) == 2:
            error = float(np.max(np.abs(vectors["CPU"] - vectors["GPU"])))
            if not np.isfinite(error):
                raise ValueError(lmsg("core.sim.sweep.03"))
            row["max_abs_error"] = error
            max_error = max(max_error, error)
        rows.append(row)
    print(
        json.dumps(
            {
                "seconds": seconds,
                "first_point_seconds": first_point_seconds,
                "points": rows,
                "max_abs_error": max_error if len(devices) == 2 else None,
            }
        )
    )
    return int(max_error > 1e-10)


if __name__ == "__main__":
    raise SystemExit(main())
