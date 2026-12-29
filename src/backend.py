"""Local-only sources. No server, network client, credentials or kernel driver."""
from __future__ import annotations
import ctypes as C
import math, os, time
from pathlib import Path
from gpu_policy import ClockPolicy, validate_policy

PRODUCT="yilong15pro series gm5hg7a"
DEVICE="nvidia geforce rtx 4070 laptop gpu"

def matches(manufacturer,product,target,device):
    norm=lambda s:str(s).strip().casefold()
    return (norm(manufacturer)=="mechrevo" and norm(product)==PRODUCT
            and type(target) is int and target==17 and norm(device)==DEVICE)

def host_model():
    """Read non-unique compatibility fields only. No UUIDs, serial numbers or accounts."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\BIOS") as k:
            brand=winreg.QueryValueEx(k,"SystemManufacturer")[0]
            model=winreg.QueryValueEx(k,"SystemProductName")[0]
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\OEM\GamingCenter2",0,
                            winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as k:
            target=winreg.QueryValueEx(k,"CustomizeTarget")[0]
        return brand,model,target
    except (ImportError,OSError): return "", "", None

class NVML:
    """NVIDIA's installed, documented user-mode library. Single-device systems only."""
    def __init__(self,*,arm=False):
        self.armed=bool(arm);self.has_lock=False
        if os.name!="nt": raise RuntimeError("实时采集仅支持 Windows。")
        # GetSystemDirectoryW is independent of the project working directory and PATH.
        buf=C.create_unicode_buffer(32768)
        size=C.windll.kernel32.GetSystemDirectoryW(buf,len(buf))
        if not 0<size<len(buf): raise RuntimeError("无法定位系统驱动目录。")
        self.lib=C.CDLL(str(Path(buf.value)/"nvml.dll")); self.active=False
        self.fn("nvmlInit_v2",[])(); self.active=True
        try:
            n=C.c_uint();self.fn("nvmlDeviceGetCount_v2",[C.POINTER(C.c_uint)])(C.byref(n))
            if n.value!=1: raise RuntimeError("公开版只自动选择唯一的 NVIDIA GPU。")
            self.handle=C.c_void_p()
            self.fn("nvmlDeviceGetHandleByIndex_v2",[C.c_uint,C.POINTER(C.c_void_p)])(0,C.byref(self.handle))
            name=C.create_string_buffer(128)
            self.fn("nvmlDeviceGetName",[C.c_void_p,C.POINTER(C.c_char),C.c_uint])(self.handle,name,len(name))
            self.name=name.value.decode("utf-8","replace")
            self.max_clock=self.uint("nvmlDeviceGetMaxClockInfo",0)
            self.eligible=self.armed and matches(*host_model(),self.name) and self.max_clock is not None and self.max_clock>=210
        except BaseException:
            self.close();raise
    def fn(self,name,signature):
        native=getattr(self.lib,name);native.argtypes=signature;native.restype=C.c_int
        def call(*args):
            code=native(*args)
            if code:raise RuntimeError(f"{name}: NVIDIA 驱动返回 {code}。")
        return call
    def uint(self,name,*args):
        out=C.c_uint()
        try:self.fn(name,[C.c_void_p,*([C.c_uint]*len(args)),C.POINTER(C.c_uint)])(self.handle,*args,C.byref(out))
        except (RuntimeError,AttributeError):return None
        return out.value
    def sample(self):
        class Util(C.Structure): _fields_=[("gpu",C.c_uint),("memory",C.c_uint)]
        u=Util(); load=None
        try:self.fn("nvmlDeviceGetUtilizationRates",[C.c_void_p,C.POINTER(Util)])(self.handle,C.byref(u));load=u.gpu
        except (RuntimeError,AttributeError):pass
        power=self.uint("nvmlDeviceGetPowerUsage"); mw=self.uint("nvmlDeviceGetEnforcedPowerLimit")
        return dict(utilization_pct=load, temperature_c=self.uint("nvmlDeviceGetTemperature",0),
                    power_rolling_w=power/1000 if power is not None else None,
                    graphics_mhz=self.uint("nvmlDeviceGetClockInfo",0),
                    memory_mhz=self.uint("nvmlDeviceGetClockInfo",2),enforced_w=mw/1000 if mw is not None else None),{}
    def lock(self,ceiling):
        if not self.armed or not self.eligible or type(ceiling) is not int or not 210<=ceiling<=min(3105,self.max_clock):
            raise ValueError("型号或频率超出已知范围；未写入。")
        self.fn("nvmlDeviceSetGpuLockedClocks",[C.c_void_p,C.c_uint,C.c_uint])(self.handle,210,ceiling)
        self.has_lock=True
    def reset(self):
        if not self.armed or not self.eligible or not self.has_lock:return
        self.fn("nvmlDeviceResetGpuLockedClocks",[C.c_void_p])(self.handle)
        self.has_lock=False
    def close(self):
        if self.active:self.active=False;self.fn("nvmlShutdown",[])()

def wave(t,p):return (1+math.sin(t/p+0.31*math.sin(t/17)))/2

class Demo:
    """Deterministic synthetic load trace, never touches hardware or configuration."""
    name="示例 GPU";eligible=True;max_clock=3105
    def __init__(self):self.epoch=time.monotonic();self.cap=None;self.mem=0
    def sample(self,now=None):
        t=(time.monotonic() if now is None else now)-self.epoch+600
        a,b,c=wave(t,29),wave(t,6.3),wave(t,81)
        u=.18+.59*a+.18*b
        mhz=round(min(240+2280*u,self.cap or 3105)); power=12+90*u*(mhz/2400)**.7
        return dict(utilization_pct=round(u*100),temperature_c=49+19*wave(t-7,29)+4*c,
                    graphics_mhz=mhz,memory_mhz=self.mem or 8001,power_rolling_w=power,enforced_w=140),dict(
                    cpu_temperature_c=43+11*wave(t+7,35)+3*b,cpu_power_w=12+11*wave(t+7,35)+4*b,
                    cpu_utilization_pct=23+17*wave(t+7,35),cpu_fan_rpm=round(1580+720*c),
                    gpu_fan_rpm=round(1740+950*wave(t-12,29)),fan_note="合成演示数据")
    def lock(self,ceiling):self.cap=ceiling
    def reset(self):self.cap=None
    def close(self):pass

class Governor:
    """Only an explicit command can acquire a lock. No startup writes or saved policies."""
    def __init__(self,source,allow=False):
        self.src=source;self.allowed=bool(allow and source.eligible); self.policy=ClockPolicy()
        self.owned=False;self.applied=None;self.last=None;self.seen=0
    def release(self):
        self.policy=ClockPolicy()
        if self.owned:
            self.src.reset();self.owned=False;self.applied=None
    def observe(self,sample,now):
        self.last=sample;self.seen=now
        if self.policy.mode=="auto":return
        try:
            self.validate_sample(sample)
            value=min(self.src.max_clock,round(self.policy.update(now,sample)))
            if value!=self.applied:self.src.lock(value);self.owned=True;self.applied=value
        except Exception:
            self.release();raise
    @staticmethod
    def validate_sample(sample):
        for k,hi in (("utilization_pct",100),("temperature_c",125),("power_rolling_w",400),("graphics_mhz",5000)):
            x=sample.get(k)
            if type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=hi:
                raise ValueError("实时传感器不可用；不继续调节。")
    def choose(self,mode,value,now):
        if not self.allowed:raise PermissionError("当前为只读。")
        if mode=="power" and value==140: mode,value="auto",0
        validate_policy(mode,value)
        if mode=="auto":self.release();return
        if self.last is None or not 0<=now-self.seen<=3:raise ValueError("数据过期，不下发。")
        self.validate_sample(self.last)
        if mode=="clock" and value>self.src.max_clock:raise ValueError("高于驱动报告的原厂频率上限。")
        self.policy=ClockPolicy(mode,value,now=now)
        self.observe(self.last,now)
