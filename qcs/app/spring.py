"""布洛赫箭頭的彈簧動畫（沒有 Qt，可以直接測）。

為什麼用彈簧、不用「固定時間＋緩動曲線」：緩動曲線一開始的速度是 0。使用者連按下一步、
或動畫跑到一半又點別的步驟時，每一次都從「靜止」重新起步，箭頭會一頓一頓，像被卡住。
彈簧只記「現在的位置與速度」，目標換了就朝新目標繼續走，速度是連續的：
可以隨時打斷，而且打斷的瞬間看不出接縫（和 iOS 的動畫一樣）。

用臨界阻尼（阻尼比剛好 1）：最快到達、不來回震盪。分析解，所以不管畫面更新多快或多慢，
結果都一樣（不是一小步一小步積分）。

箭頭的狀態拆成三個獨立的量：
  - 方向：沿著大圓轉（軸固定在這一段動畫裡）。球上的箭頭走球面，不穿過球內縮短；
  - 長度 |r|：純量彈簧；
  - 透明度：球剛出現時從 0 淡入。
"""

from __future__ import annotations

import math

import numpy as np

OMEGA = 14.0  # 自然頻率（1/秒）：約 0.45 秒走完 99%。越大越快
EPS = 1e-9
SETTLE_ANGLE = 1e-4
SETTLE_SPEED = 1e-3


def critical_step(x: float, v: float, dt: float, omega: float) -> tuple[float, float]:
    """臨界阻尼彈簧往 0 走：位移 x、速度 v，經過 dt 秒後的（位移, 速度）。"""
    decay = math.exp(-omega * dt)
    b = v + omega * x
    return (x + b * dt) * decay, (v - omega * b * dt) * decay


def _unit(vec: np.ndarray) -> np.ndarray:
    return vec / np.linalg.norm(vec)


def _rotate(vec: np.ndarray, axis: np.ndarray, angle: float) -> np.ndarray:
    """繞單位軸 axis 轉 angle（右手定則）。Rodrigues 公式。"""
    c, s = math.cos(angle), math.sin(angle)
    return vec * c + np.cross(axis, vec) * s + axis * float(np.dot(axis, vec)) * (1 - c)


class ArrowSpring:
    """一根箭頭的動畫狀態。vector 是現在畫的向量；retarget() 換目標，step(dt) 前進。"""

    def __init__(self, vector=(0.0, 0.0, 1.0), *, fade: float = 1.0) -> None:
        v = np.asarray(vector, dtype=float)
        self.radius = float(np.linalg.norm(v))
        self.direction = v / self.radius if self.radius > EPS else np.array([0.0, 0.0, 1.0])
        self.radius_velocity = 0.0
        self.target_radius = self.radius
        self.target_direction = self.direction.copy()
        self.velocity = np.zeros(3)  # 方向的切線速度（弧度／秒）
        self._axis: np.ndarray | None = None
        self._remaining = 0.0  # 離目標方向還差幾個弧度（可以是負的：衝過頭）
        self._remaining_velocity = 0.0
        self.fade = fade
        self.fade_target = fade
        self.fade_velocity = 0.0

    @classmethod
    def entering(cls, vector) -> ArrowSpring:
        """剛出現的球：長度從 0 長出來、透明度從 0 淡入，方向一開始就對準目標。"""
        v = np.asarray(vector, dtype=float)
        spring = cls(v, fade=0.0)
        spring.radius = 0.0
        spring.retarget(v, fade=1.0)
        return spring

    @property
    def vector(self) -> tuple[float, float, float]:
        v = self.direction * self.radius
        return float(v[0]), float(v[1]), float(v[2])

    @property
    def settled(self) -> bool:
        return (
            self._axis is None
            and abs(self.radius - self.target_radius) < SETTLE_ANGLE
            and abs(self.radius_velocity) < SETTLE_SPEED
            and abs(self.fade - self.fade_target) < SETTLE_ANGLE
            and abs(self.fade_velocity) < SETTLE_SPEED
        )

    def retarget(self, vector, *, fade: float | None = None) -> None:
        """換目標。位置與速度都不動：從目前的狀態繼續走。"""
        target = np.asarray(vector, dtype=float)
        radius = float(np.linalg.norm(target))
        self.target_radius = radius
        if fade is not None:
            self.fade_target = fade
        # 目標是球心時方向留在原地，只縮短長度
        toward = target / radius if radius > EPS else self.direction.copy()
        if self.radius <= EPS:
            self.direction = toward.copy()  # 從球心長出來：不需要「轉」，直接對準
            self.velocity = np.zeros(3)
        self.target_direction = toward
        cos = float(np.clip(np.dot(self.direction, toward), -1.0, 1.0))
        theta = math.acos(cos)
        if theta < 1e-9:
            self._axis, self._remaining, self._remaining_velocity = None, 0.0, 0.0
            self.direction = toward.copy()
            self.velocity = np.zeros(3)
            return
        axis = np.cross(self.direction, toward)
        if np.linalg.norm(axis) < 1e-9:  # 剛好反向：隨便挑一條垂直的軸
            helper = (
                np.array([1.0, 0.0, 0.0])
                if abs(self.direction[0]) < 0.9
                else np.array([0.0, 1.0, 0.0])
            )
            axis = np.cross(self.direction, helper)
        axis = _unit(axis)
        heading = np.cross(axis, self.direction)  # 朝目標走的切線方向
        speed_toward = float(np.dot(self.velocity, heading))  # 目前速度在新方向上的分量
        self._axis = axis
        self._remaining = theta
        self._remaining_velocity = -speed_toward

    def step(self, dt: float, omega: float = OMEGA) -> None:
        dt = max(dt, 0.0)
        if self._axis is not None:
            self._remaining, self._remaining_velocity = critical_step(
                self._remaining, self._remaining_velocity, dt, omega
            )
            self.direction = _unit(_rotate(self.target_direction, self._axis, -self._remaining))
            self.velocity = -self._remaining_velocity * np.cross(self._axis, self.direction)
            if abs(self._remaining) < SETTLE_ANGLE and abs(self._remaining_velocity) < SETTLE_SPEED:
                self.direction = self.target_direction.copy()
                self._axis, self._remaining, self._remaining_velocity = None, 0.0, 0.0
                self.velocity = np.zeros(3)
        dr, self.radius_velocity = critical_step(
            self.radius - self.target_radius, self.radius_velocity, dt, omega
        )
        self.radius = self.target_radius + dr
        if abs(dr) < SETTLE_ANGLE and abs(self.radius_velocity) < SETTLE_SPEED:
            self.radius, self.radius_velocity = self.target_radius, 0.0
        df, self.fade_velocity = critical_step(
            self.fade - self.fade_target, self.fade_velocity, dt, omega
        )
        self.fade = self.fade_target + df
        if abs(df) < SETTLE_ANGLE and abs(self.fade_velocity) < SETTLE_SPEED:
            self.fade, self.fade_velocity = self.fade_target, 0.0
        self.radius = max(self.radius, 0.0)  # 衝過頭也不會變成負的長度

    def snap(self) -> None:
        """直接跳到目標（關閉動態時用）。"""
        self.direction = self.target_direction.copy()
        self.radius, self.radius_velocity = self.target_radius, 0.0
        self.fade, self.fade_velocity = self.fade_target, 0.0
        self._axis, self._remaining, self._remaining_velocity = None, 0.0, 0.0
        self.velocity = np.zeros(3)


class AngleSpring:
    """一個角度（弧度）的彈簧，相位轉盤的指針用。和箭頭同樣是臨界阻尼：同時起步就同時到位。

    換目標時位置與速度都不動，沿較短的那條弧轉過去。angle 不收在 ±π 以內，轉過一圈數值才連續。"""

    def __init__(self, angle: float) -> None:
        self.angle = angle
        self.target = angle
        self.velocity = 0.0

    @property
    def settled(self) -> bool:
        return abs(self.angle - self.target) < SETTLE_ANGLE and abs(self.velocity) < SETTLE_SPEED

    def retarget(self, angle: float) -> None:
        self.target = self.angle + math.remainder(angle - self.angle, math.tau)

    def step(self, dt: float, omega: float = OMEGA) -> None:
        left, self.velocity = critical_step(
            self.angle - self.target, self.velocity, max(dt, 0.0), omega
        )
        self.angle = self.target + left
        if self.settled:
            self.snap()

    def snap(self) -> None:
        self.angle, self.velocity = self.target, 0.0


# ── 介面切換用的一維彈簧（蘋果的「阻尼比＋響應時間」兩個參數）──────────────────────────
def spring_step(
    x: float, v: float, dt: float, *, damping: float, response: float
) -> tuple[float, float]:
    """一維彈簧往 0 走：位移 x、速度 v，經過 dt 秒後的（位移, 速度）。分析解，和畫面更新快慢無關。

    damping＝阻尼比：1.0 臨界阻尼（不過衝、最快到位），< 1.0 會過衝、來回震盪。
    response＝響應時間（秒，無阻尼時的週期）：越小越快。它不是「動畫長度」，彈簧沒有固定長度。"""
    omega = 2.0 * math.pi / max(response, 1e-6)
    if damping >= 1.0:
        return critical_step(x, v, dt, omega)
    a = damping * omega
    wd = omega * math.sqrt(1.0 - damping * damping)
    c, s, e = math.cos(wd * dt), math.sin(wd * dt), math.exp(-a * dt)
    b = (v + a * x) / wd
    nx = e * (x * c + b * s)
    nv = -a * nx + e * wd * (b * c - x * s)
    return nx, nv


class Spring1D:
    """一個純量的彈簧。換目標（retarget）時位置與速度都不動：可以隨時被打斷、從畫面上的值接著走。"""

    def __init__(
        self, value: float, *, damping: float = 1.0, response: float = 0.35, eps: float = 1e-3
    ) -> None:
        self.value = value
        self.target = value
        self.velocity = 0.0
        self.damping = damping
        self.response = response
        self.eps = eps

    @property
    def settled(self) -> bool:
        return abs(self.value - self.target) < self.eps and abs(self.velocity) < self.eps * 10

    def retarget(self, target: float) -> None:
        self.target = target

    def jump(self, value: float) -> None:
        """直接放到某個值、速度歸零（起點用）。"""
        self.value, self.velocity = value, 0.0

    def snap(self) -> None:
        self.value, self.velocity = self.target, 0.0

    def step(self, dt: float) -> None:
        dx, self.velocity = spring_step(
            self.value - self.target,
            self.velocity,
            max(dt, 0.0),
            damping=self.damping,
            response=self.response,
        )
        self.value = self.target + dx
        if self.settled:
            self.snap()
