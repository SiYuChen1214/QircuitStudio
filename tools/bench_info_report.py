"""Benchmark the end-to-end pure-state information panel calculation."""

import cProfile
import pstats
import statistics
import time
import tracemalloc

import numpy as np

from qcs.app.info_report import build_report


def benchmark():
    rng = np.random.default_rng(123)
    state = rng.normal(size=256) + 1j * rng.normal(size=256)
    state /= np.linalg.norm(state)
    build_report(state, subsystem=[0, 3, 6])
    profile = cProfile.Profile()
    profile.runcall(build_report, state, subsystem=[0, 3, 6])
    pstats.Stats(profile).sort_stats("cumtime").print_stats(10)
    timings = []
    tracemalloc.start()
    for _ in range(7):
        start = time.perf_counter()
        report = build_report(state, subsystem=[0, 3, 6])
        timings.append(1000 * (time.perf_counter() - start))
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print("median_ms", statistics.median(timings), "peak_traced_bytes", peak)
    print(report.purity, report.entanglement_entropy, report.negativity, report.mutual_information)


if __name__ == "__main__":
    benchmark()
