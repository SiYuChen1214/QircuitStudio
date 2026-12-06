"""介面切換用的一維彈簧：不過衝、過衝、可打斷（速度連續）、和步長無關。"""

from __future__ import annotations

import pytest

from qcs.app.spring import Spring1D, spring_step


def run(spring: Spring1D, seconds: float, dt: float = 1 / 120) -> list[float]:
    out = []
    for _ in range(int(seconds / dt)):
        spring.step(dt)
        out.append(spring.value)
    return out


def test_critically_damped_never_overshoots() -> None:
    s = Spring1D(0.0, damping=1.0, response=0.35)
    s.retarget(1.0)
    assert max(run(s, 1.5)) <= 1.0 + 1e-9
    assert s.value == 1.0 and s.settled


def test_underdamped_overshoots_then_settles() -> None:
    s = Spring1D(0.0, damping=0.5, response=0.35)
    s.retarget(1.0)
    values = run(s, 2.5)
    assert max(values) > 1.05  # 有彈跳
    assert s.value == 1.0 and s.settled


@pytest.mark.parametrize("damping", [1.0, 0.8])
def test_step_does_not_depend_on_frame_rate(damping: float) -> None:
    # 分析解：一步走 0.1 秒＝ 10 步各 0.01 秒（畫面更新快或慢，結果一樣）
    a = spring_step(1.0, 2.0, 0.1, damping=damping, response=0.35)
    x, v = 1.0, 2.0
    for _ in range(10):
        x, v = spring_step(x, v, 0.01, damping=damping, response=0.35)
    assert a == pytest.approx((x, v), abs=1e-9)


def test_retarget_keeps_position_and_velocity() -> None:
    s = Spring1D(0.0, damping=1.0, response=0.35)
    s.retarget(1.0)
    for _ in range(10):
        s.step(1 / 120)
    value, velocity = s.value, s.velocity
    s.retarget(0.0)  # 使用者中途反悔：不跳、不停，從現在的速度接著走
    assert (s.value, s.velocity) == (value, velocity)
    s.step(1 / 240)
    moved = s.value - value
    assert 0 < moved <= velocity / 240 * 1.1  # 位置連續：順著原本的動量走一小步，沒有跳
    assert 0 < s.velocity < velocity  # 速度連續地減下來（沒有被硬切成 0 或反向）
