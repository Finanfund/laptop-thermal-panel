import math, unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from backend import Demo, Governor, matches
from gpu_policy import ClockPolicy

class Fake(Demo):
    def __init__(self):
        super().__init__();self.writes=[]
    def lock(self,v):
        self.writes.append(("lock",v));super().lock(v)
    def reset(self):
        self.writes.append(("reset",));super().reset()

class Safety(unittest.TestCase):
    def test_model(self):
        args=["MECHREVO","Yilong15Pro Series GM5HG7A",17,"NVIDIA GeForce RTX 4070 Laptop GPU"]
        self.assertTrue(matches(*args))
        for i in range(4):
            x=args[:];x[i]="unknown";self.assertFalse(matches(*x))
    def test_readonly_and_foreign(self):
        for allowed,valid in ((False,True),(True,False),(False,False)):
            src=Fake();src.eligible=valid;g=Governor(src,allowed);g.observe(src.sample()[0],10)
            with self.assertRaises(PermissionError):g.choose("clock",900,11)
            g.release();self.assertEqual(src.writes,[])
    def test_clip_and_restore(self):
        s=Fake();s.max_clock=1900;g=Governor(s,True);g.observe(s.sample()[0],10)
        with self.assertRaises(ValueError):g.choose("clock",2000,11)
        self.assertEqual(s.writes,[]);g.choose("clock",1250,11)
        self.assertEqual(s.writes,[("lock",1250)]);g.release();g.release();self.assertEqual(s.writes[-1],("reset",))
        self.assertEqual(len(s.writes),2)
    def test_stale_and_missing(self):
        s=Fake();g=Governor(s,True);sample=s.sample()[0];g.observe(sample,10)
        with self.assertRaises(ValueError):g.choose("power",60,15)
        g.choose("clock",1000,11)
        with self.assertRaises(ValueError):g.observe(dict(sample,temperature_c=float("nan")),12)
        self.assertFalse(g.owned);self.assertEqual(s.writes[-1],("reset",))
    def test_reset_failure_stays_owned(self):
        s=Fake();g=Governor(s,True);g.observe(s.sample()[0],10);g.choose("clock",1250,10)
        def fail():raise RuntimeError("offline")
        s.reset=fail
        with self.assertRaises(RuntimeError):g.release()
        self.assertTrue(g.owned)
    def test_restore_when_not_owner(self):
        s=Fake();g=Governor(s,True);g.choose("auto",0,12);self.assertFalse(s.writes)
    def test_soft_power_and_auto(self):
        s=Fake();g=Governor(s,True);sample=s.sample()[0];g.observe(sample,10);g.choose("power",80,11)
        self.assertTrue(g.owned);self.assertEqual(g.policy.mode,"power")
        g.choose("power",140,12);self.assertFalse(g.owned)
    def test_readings_are_synthetic(self):
        s=Fake();x=s.sample(s.epoch+10);y=s.sample(s.epoch+10)
        self.assertEqual(x,y);self.assertFalse(s.writes)
    def test_native_adapter_requires_opt_in_and_owns_reset(self):
        from backend import NVML
        n=object.__new__(NVML);n.armed=False;n.eligible=True;n.max_clock=2025
        n.has_lock=False;n.handle=None;calls=[]
        n.fn=lambda name,sig: lambda *args:calls.append((name,*args[1:]))
        with self.assertRaises(ValueError):n.lock(1000)
        n.reset();self.assertEqual(calls,[])
        n.armed=True;n.eligible=False
        with self.assertRaises(ValueError):n.lock(1000)
        n.reset();self.assertEqual(calls,[])
        n.eligible=True;n.reset();self.assertEqual(calls,[])
        with self.assertRaises(ValueError):n.lock(2100)
        n.lock(1000);self.assertTrue(n.has_lock);n.reset();n.reset()
        self.assertEqual(calls,[("nvmlDeviceSetGpuLockedClocks",210,1000),("nvmlDeviceResetGpuLockedClocks",)])
    def test_all_bad_sensor_values_fall_back(self):
        for key,value in (("graphics_mhz",None),("temperature_c",float("inf")),("power_rolling_w",-10),("utilization_pct",255)):
            src=Fake();g=Governor(src,True);s=src.sample()[0]
            g.observe(s,0);g.choose("clock",960,1)
            with self.assertRaises(ValueError):g.observe(dict(s,**{key:value}),2)
            self.assertFalse(g.owned);self.assertEqual(g.policy.mode,"auto")
if __name__=="__main__":unittest.main()
