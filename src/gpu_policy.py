"""Pure GPU clock policies. All times are monotonic seconds, all ceilings MHz."""
import math


MIN_CLOCK = 210
MAX_CLOCK = 3105
LIMITS = {"auto": (0, 0), "clock": (MIN_CLOCK, MAX_CLOCK),
          "power": (30, 139), "temperature": (60, 87)}


def validate_policy(mode, value):
    if type(mode) is not str or mode not in LIMITS:
        raise ValueError("Expected mode auto, clock, power or temperature")
    low, high = LIMITS[mode]
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Expected integer {mode} value in {low}..{high}")


def _reading(sample, key):
    value = sample.get(key)
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"Invalid GPU reading: {key}")
    return value


class ClockPolicy:
    """One base policy, independent of the extra ceiling imposed by cooling."""

    def __init__(self, mode="auto", value=0, *, now=None):
        validate_policy(mode, value)
        self.mode, self.value = mode, value
        self.ceiling = MAX_CLOCK
        if mode == "clock":
            self.ceiling = value
        elif mode == "power":
            # Preserve the original feed-forward estimate until fresh feedback.
            self.ceiling = min(MAX_CLOCK, 25 * value + 200)
        self._last = now
        self._watts = self._temperature = None
        self._trend = 0
        self._headroom = 0

    def update(self, now, sample, cooling_ceiling=None):
        if self.mode in ("auto", "clock"):
            return self.ceiling
        # Allow one second between control steps, even on a faster input stream.
        # Never integrate the same window five times or replay ticks after a stall.
        elapsed = 1 if self._last is None else now - self._last
        if elapsed < 1:
            return self.ceiling
        if elapsed > 3:
            self._watts = self._temperature = None
            self._trend = self._headroom = 0
        self._last = now
        if self.mode == "power":
            delta = self._power_step(_reading(sample, "power_rolling_w"))
        else:
            delta = self._thermal_step(_reading(sample, "temperature_c"), elapsed)

        # Require sustained demand and two consecutive cool/low readings to
        # increase. Never wind up the base while a lower fan limit is binding.
        if delta > 0 and self.mode == "power":
            # A busy memory-bound GPU may draw few watts and still be well
            # below the requested clock. Do not bank extra boost for the next
            # compute burst. Approach the recovery bound in small steps.
            if _reading(sample, "graphics_mhz") < self.ceiling - 90:
                delta = 0
            # Heuristic, not an OEM limit: allow up to 300 MHz over the
            # initial estimate (1750 MHz at 50 W, 2500 MHz at 80 W).
            room = 25 * self.value + 200 + 300 - self.ceiling
            delta = min(delta, 15 if room <= 150 else 45, max(0, room))
        if delta > 0 and _reading(sample, "utilization_pct") >= 75 and (
                cooling_ceiling is None or cooling_ceiling > self.ceiling):
            self._headroom += 1
            if self._headroom >= 2:
                room = (cooling_ceiling or MAX_CLOCK) - self.ceiling
                self.ceiling += min(delta, max(0, room))
        else:
            self._headroom = 0
            self.ceiling = max(MIN_CLOCK, self.ceiling + min(0, delta))
        return self.ceiling

    def _power_step(self, watts):
        self._watts = watts if self._watts is None else 0.6 * watts + 0.4 * self._watts
        band = max(2, self.value * 0.035)
        # Ignore a stale EMA after the live reading crosses the target.
        if self._watts > self.value + band and watts > self.value:
            correction = self.ceiling * (1 - math.sqrt(self.value / self._watts))
            return -min(240, max(15, round(correction * 0.8 / 15) * 15))
        if 10 < watts < self.value - band and self._watts < self.value - band:
            return 45 if self._watts < self.value * 0.85 else 15
        return 0

    def _thermal_step(self, temperature, elapsed):
        if self._temperature is not None:
            slope = (temperature - self._temperature) / elapsed
            self._trend = 0.5 * self._trend + 0.5 * slope
        self._temperature = temperature
        # Look two seconds ahead, limiting the influence of quantized readings.
        error = temperature - self.value
        forecast = error + max(-2, min(3, 2 * self._trend))
        if error >= 1 or forecast >= 1:
            if forecast <= 0 and error <= 2:
                return 0
            return -min(240, 30 * max(1, round(forecast)))
        if error <= -3 and self._trend <= 0.25:
            return 45 if error <= -6 else 15
        return 0
