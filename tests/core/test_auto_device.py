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


def test_a_cache_written_a_moment_ago_is_used_even_if_its_time_rounds_ahead(tmp_path):
    """Windows 上剛寫好的檔案，修改時間常比 time() 晚一點點（浮點數捨入），不能因此丟掉快取；
    真的來自未來的快取（時鐘被調回去）仍然不用。"""
    cache = tmp_path / "cache.json"
    timings = {"CPU": [0.5, 0.2], "GPU": [3.0, 0.1]}
    sweep._save_timings(cache, timings)
    ahead = sweep.time() + 0.001
    os.utime(cache, (ahead, ahead))
    assert sweep._load_timings(cache) == timings
    future = sweep.time() + 3600
    os.utime(cache, (future, future))
    assert not sweep._load_timings(cache)
