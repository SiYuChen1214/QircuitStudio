"""布洛赫箭頭的彈簧動畫：對照臨界阻尼的解析解，並檢查「可以隨時打斷、速度連續」。"""

from __future__ import annotations

import math

import numpy as np
import pytest

from qcs.app.spring import OMEGA, AngleSpring, ArrowSpring, critical_step

pytestmark = pytest.mark.reference


def run(spring: ArrowSpring, seconds: float, dt: float = 1 / 60) -> None:
    for _ in range(round(seconds / dt)):
        spring.step(dt)


def test_critical_step_matches_the_closed_form() -> None:
    """x(t) = (x0 + (v0 + ωx0) t) e^{−ωt}，不管 dt 切多細，結果都一樣（分析解，不是積分）。"""
    x0, v0, omega, t = 1.3, -0.4, 14.0, 0.21
    x, v = critical_step(x0, v0, t, omega)
    assert x == pytest.approx((x0 + (v0 + omega * x0) * t) * math.exp(-omega * t))
    a, b = x0, v0
    for _ in range(7):  # 同樣的 0.21 秒，切成七段
        a, b = critical_step(a, b, t / 7, omega)
    assert (a, b) == pytest.approx((x, v), abs=1e-12)


def test_arrow_travels_along_the_sphere_and_settles_exactly() -> None:
    spring = ArrowSpring((0, 0, 1))
    spring.retarget((1, 0, 0))  # |0⟩ → |+⟩
    for _ in range(120):
        spring.step(1 / 60)
        assert np.linalg.norm(spring.vector) == pytest.approx(1.0, abs=1e-9)  # 一直在球面上
    assert spring.settled
    assert spring.vector == pytest.approx((1, 0, 0), abs=1e-9)


def test_retargeting_mid_flight_keeps_the_motion_continuous() -> None:
    """走到一半換目標：位置不跳、速度不歸零（緩動曲線會從靜止重新起步，這裡不會）。"""
    spring = ArrowSpring((0, 0, 1))
    spring.retarget((1, 0, 0))
    run(spring, 0.12)
    before = np.array(spring.vector)
    speed_before = np.linalg.norm(spring.velocity)
    assert speed_before > 0.5  # 正在動
    spring.retarget((0, 1, 0))  # 打斷，改去 +y
    assert np.array(spring.vector) == pytest.approx(before, abs=1e-12)  # 位置沒跳
    spring.step(1 / 240)
    after = np.array(spring.vector)
    assert np.linalg.norm(after - before) > 1e-4  # 沒有停下來等
    run(spring, 2.0)
    assert spring.vector == pytest.approx((0, 1, 0), abs=1e-9)


def test_many_rapid_retargets_never_leave_the_sphere_or_blow_up() -> None:
    rng = np.random.default_rng(7)
    spring = ArrowSpring((0, 0, 1))
    for _ in range(300):
        target = rng.normal(size=3)
        spring.retarget(target / np.linalg.norm(target))
        run(spring, float(rng.uniform(0.005, 0.12)))
        assert np.linalg.norm(spring.vector) == pytest.approx(1.0, abs=1e-6)
        assert np.all(np.isfinite(spring.vector))
    run(spring, 2.0)
    assert spring.settled


def test_antipodal_target_picks_some_path_and_arrives() -> None:
    spring = ArrowSpring((0, 0, 1))
    spring.retarget((0, 0, -1))
    run(spring, 2.0)
    assert spring.vector == pytest.approx((0, 0, -1), abs=1e-9)


def test_shrinking_to_the_center_and_back_keeps_the_direction() -> None:
    """變成最大混合態（|r| = 0）時只縮短長度；回來時從原本的方向長出來。"""
    spring = ArrowSpring((0, 0, 1))
    spring.retarget((0, 0, 0))
    run(spring, 2.0)
    assert np.linalg.norm(spring.vector) < 1e-6
    spring.retarget((0, 0, 1))
    run(spring, 2.0)
    assert spring.vector == pytest.approx((0, 0, 1), abs=1e-9)


def test_entering_sphere_grows_from_the_center_and_fades_in() -> None:
    spring = ArrowSpring.entering((1, 0, 0))
    assert spring.fade == 0.0 and np.linalg.norm(spring.vector) == 0.0
    spring.step(0.05)
    assert 0.0 < spring.fade < 1.0 and 0.0 < np.linalg.norm(spring.vector) < 1.0
    direction = np.array(spring.vector) / np.linalg.norm(spring.vector)
    assert direction == pytest.approx((1, 0, 0), abs=1e-9)  # 一開始就對準目標，不會亂轉
    run(spring, 2.0)
    assert spring.fade == 1.0 and spring.vector == pytest.approx((1, 0, 0), abs=1e-9)


def test_response_time_is_about_half_a_second() -> None:
    """柔和但不拖：走完 99% 的時間 ≈ 6.6/ω ≈ 0.47 秒。"""
    spring = ArrowSpring((0, 0, 1))
    spring.retarget((1, 0, 0))
    spring.step(0.5)
    remaining = math.acos(float(np.clip(np.dot(spring.vector, (1, 0, 0)), -1, 1)))
    assert remaining < 0.02 * (math.pi / 2)
    assert 5.0 / OMEGA < 0.5


def test_snap_jumps_to_the_target() -> None:
    spring = ArrowSpring((0, 0, 1))
    spring.retarget((0.3, 0.4, 0.5))
    spring.snap()
    assert spring.vector == pytest.approx((0.3, 0.4, 0.5)) and spring.settled


# ── 相位轉盤的指針 ─────────────────────────────────────────────
def test_the_needle_turns_exactly_like_an_arrow_on_the_equator() -> None:
    """同一個角度差、同時起步：不管每一格多久，指針和箭頭永遠轉到同一個角度。"""
    arrow, needle = ArrowSpring((1, 0, 0)), AngleSpring(0.0)
    target = 2.0
    arrow.retarget((math.cos(target), math.sin(target), 0.0))
    needle.retarget(target)
    rng = np.random.default_rng(3)
    for dt in rng.uniform(0.002, 0.05, size=60):
        arrow.step(dt)
        needle.step(dt)
        x, y, _z = arrow.vector
        assert needle.angle == pytest.approx(math.atan2(y, x), abs=1e-4)
    assert arrow.settled and needle.settled
    assert needle.angle == target


def test_a_new_target_keeps_the_needles_angle_and_speed() -> None:
    needle = AngleSpring(0.0)
    needle.retarget(1.0)
    needle.step(0.08)
    angle, velocity = needle.angle, needle.velocity
    assert 0 < angle < 1 and velocity > 1
    needle.retarget(-1.0)
    assert (needle.angle, needle.velocity) == (angle, velocity)
    needle.step(1 / 240)
    assert needle.angle > angle  # 還帶著原本的速度


def test_the_needle_takes_the_shorter_way_round() -> None:
    """170° → −170°：往前轉 20°，不是倒轉 340°。"""
    needle = AngleSpring(math.radians(170))
    needle.retarget(math.radians(-170))
    seen = []
    while not needle.settled:
        needle.step(1 / 60)
        seen.append(math.degrees(needle.angle))
    assert min(seen) > 170 and seen[-1] == pytest.approx(190)
