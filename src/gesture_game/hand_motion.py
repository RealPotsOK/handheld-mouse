"""Hand translation from the controller accelerometer.

The accelerometer reads gravity plus the hand's own acceleration. Gravity is tracked in the sensor
frame: the gyro rotates the estimate every frame, and it is pulled slowly toward the measured
acceleration so gyro drift cannot build up. What remains is the hand's linear acceleration. It is
integrated into a velocity with three guards against drift and overshoot:

* a deadband ignores sensor noise and small tilt errors,
* the velocity leaks back to zero, so a constant error cannot run away,
* when a stroke ends (the velocity crosses zero), it stops at zero and briefly ignores the
  opposite push, so stopping the hand does not throw the pointer backwards.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

G = 9.80665  # m/s^2 per g


@dataclass
class TranslationSettings:
    deadband_g: float = 0.05     # Ignore linear acceleration smaller than this.
    leak_s: float = 0.25         # Velocity decays to 1/e in this time without acceleration.
    rebound_s: float = 0.2       # After a stroke stops, ignore the opposite push this long.
    gravity_tau_s: float = 1.0   # How fast the gravity estimate follows the accelerometer.
    rest_tau_s: float = 0.15     # Faster correction while the hand is clearly at rest.


class HandTranslation:
    def __init__(self, settings: TranslationSettings | None = None) -> None:
        self.settings = settings or TranslationSettings()
        self.gravity: list[float] | None = None  # In g, sensor frame.
        self.velocity = [0.0, 0.0, 0.0]          # In m/s, sensor frame.
        self._blocked = [0.0, 0.0, 0.0]          # Seconds of rebound block left, per axis.
        self._blocked_sign = [0.0, 0.0, 0.0]

    def reset(self) -> None:
        self.gravity = None
        self.stop()

    def stop(self) -> None:
        self.velocity = [0.0, 0.0, 0.0]
        self._blocked = [0.0, 0.0, 0.0]

    def linear(self, accel_g: tuple[float, float, float]) -> list[float]:
        if self.gravity is None:
            return [0.0, 0.0, 0.0]
        return [a - g for a, g in zip(accel_g, self.gravity, strict=True)]

    def update(
        self,
        accel_mg: tuple[int, int, int],
        rates_dps: tuple[float, float, float] | None,
        dt: float,
        still: bool,
    ) -> list[float]:
        """Advance by one frame and return the hand velocity (m/s, sensor frame)."""
        settings = self.settings
        accel = tuple(value / 1000 for value in accel_mg)
        if self.gravity is None:
            self.gravity = list(accel)
            return self.velocity
        if rates_dps is not None:
            # A world-fixed vector seen from the rotating sensor turns by -omega x g.
            wx, wy, wz = (math.radians(rate) for rate in rates_dps)
            gx, gy, gz = self.gravity
            self.gravity = [
                gx - (wy * gz - wz * gy) * dt,
                gy - (wz * gx - wx * gz) * dt,
                gz - (wx * gy - wy * gx) * dt,
            ]
        at_rest = still and abs(math.hypot(*accel) - 1.0) < 0.02
        tau = settings.rest_tau_s if at_rest else settings.gravity_tau_s
        blend = min(1.0, dt / tau)
        self.gravity = [g + (a - g) * blend for g, a in zip(self.gravity, accel, strict=True)]

        leak = math.exp(-dt / settings.leak_s)
        for axis, linear in enumerate(self.linear(accel)):
            if abs(linear) <= settings.deadband_g:
                linear = 0.0
            else:
                linear -= math.copysign(settings.deadband_g, linear)
            if self._blocked[axis] > 0:
                self._blocked[axis] = max(0.0, self._blocked[axis] - dt)
                if linear * self._blocked_sign[axis] > 0:
                    linear = 0.0
            previous = self.velocity[axis]
            velocity = (previous + linear * G * dt) * leak
            if previous * velocity < 0:
                # The stroke ended: stop here and ignore the rest of the braking push.
                velocity = 0.0
                self._blocked[axis] = settings.rebound_s
                self._blocked_sign[axis] = -math.copysign(1.0, previous)
            self.velocity[axis] = velocity
        return self.velocity
