"""Regression tests for the original clock-policy logic. No driver access."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from gpu_policy import ClockPolicy,MAX_CLOCK,MIN_CLOCK

def sample(watts=50, temp=70, load=96, clock=2100):
    return {"power_w": 120, "power_rolling_w": watts, "temperature_c": temp,
            "utilization_pct": load, "graphics_mhz": clock}

class PolicyTest(unittest.TestCase):
    def test_power_adjusts_once_per_second_and_ignores_instantaneous_spike(self):
        policy = ClockPolicy("power", 50, now=0)
        self.assertEqual(policy.update(1, sample()), 1450)
        for tick in [1.2, 1.4, 1.6, 1.8]:
            self.assertEqual(policy.update(tick, sample(110)), 1450)
        down = policy.update(2, sample(110))
        self.assertTrue(1210 <= down < 1400)
        self.assertEqual(policy.update(2.8, sample(110)), down)
        self.assertEqual(policy.update(3, sample(49)), down)
        self.assertEqual(policy.update(4, sample(36)), down)
        self.assertTrue(down < policy.update(5, sample(36)) <= down + 45)

    def test_feedback_respects_idle_load_and_binding_cooling(self):
        policy = ClockPolicy("power", 50, now=0)
        for tick in range(1, 20):
            self.assertEqual(policy.update(tick, sample(30, load=20)), 1450)
        for tick in range(20, 40):
            self.assertEqual(policy.update(tick, sample(30), 800), 1450)
        for tick in range(40, 80):
            policy.update(tick, sample(130))
        self.assertEqual(policy.ceiling, MIN_CLOCK)

    def test_power_recovery_needs_clock_demand_and_stops_at_bound(self):
        for target, initial, bound in ((50, 1450, 1750), (80, 2200, 2500)):
            with self.subTest(target=target):
                policy = ClockPolicy("power", target, now=0)
                for tick in range(1, 20):
                    policy.update(tick, sample(32, clock=initial - 150))
                self.assertEqual(policy.ceiling, initial)
                for tick in range(20, 60):
                    before = policy.ceiling
                    policy.update(tick, sample(32, clock=before))
                    self.assertLessEqual(policy.ceiling - before, 15 if bound - before <= 150 else 45)
                self.assertEqual(policy.ceiling, bound)

    def test_thermal_trend_precedes_crossing_then_holds_until_cool(self):
        policy = ClockPolicy("temperature", 75, now=0)
        self.assertEqual(policy.update(1, sample(temp=70)), MAX_CLOCK)
        anticipatory = policy.update(2, sample(temp=74))
        self.assertLess(anticipatory, MAX_CLOCK)
        hot = policy.update(3, sample(temp=83))
        self.assertLess(hot, anticipatory)
        for tick, temp in enumerate((75, 74, 73, 72), 4):
            self.assertEqual(policy.update(tick, sample(temp=temp)), hot)
        self.assertGreater(policy.update(8, sample(temp=72)), hot)
