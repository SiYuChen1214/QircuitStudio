import os

import pytest

from qcs.core.sim import sweep


@pytest.mark.parametrize(("gpu_seconds", "winner"), [(8.9, "GPU"), (9.0, "CPU"), (10.1, "CPU")])
def test_auto_requires_a_clear_gpu_speedup(gpu_seconds, winner):
    assert sweep._select_device({"CPU": 10.0, "GPU": gpu_seconds}) == winner


def test_auto_reuses_recent_timings_and_ignores_expired_cache(tmp_path):
    cache = tmp_path / "cache.json"
    timings = {"CPU": [0.5, 0.2], "GPU": [3.0, 0.1]}
    sweep._save_timings(cache, timings)
    assert sweep._load_timings(cache) == timings
    expired = sweep.time() - sweep.CACHE_TTL_SECONDS - 60
    os.utime(cache, (expired, expired))
    assert not sweep._load_timings(cache)
    cache.write_text("{broken", encoding="utf-8")
    assert not sweep._load_timings(cache)
