"""Public desktop runner, with separate demo, read-only and explicitly armed modes."""
import argparse
from collections import deque
import os, sys, time
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
from gpu_power_gui_settings import AXIS_DEFAULTS, SettingsDialog
from gpu_power_gui_view import DashboardWindow
from gpu_power_gui_theme import dark_palette
from backend import Demo, Governor, NVML

def tracepoint(st,se,t):
    return {"at":t, "gpu_power_w":st.get("power_rolling_w"),"gpu_temperature_c":st.get("temperature_c"),
            **{k:se.get(k) for k in ("cpu_power_w","cpu_temperature_c","cpu_fan_rpm","gpu_fan_rpm")}}

class Desktop:
    def __init__(self,src,*,allow=False):
        self.src=src;self.demo=isinstance(src,Demo)
        self.gov=Governor(src,allow=self.demo or allow)
        self.confirmed=self.demo
        self.win=w=DashboardWindow(device_name=src.name)
        self.mode=("DEMO · 合成数据" if self.demo else "实机 · 可申请限频" if self.gov.allowed else "实机 · 只读")
        w.setWindowTitle("Thermal Panel  |  "+self.mode)
        self.axes={k:(v,True) for k,v in AXIS_DEFAULTS.items()}
        self.visibility={k:(self.demo or k in ("gpu_temperature_c","gpu_power_w")) for k in AXIS_DEFAULTS}
        self.layout="overlay_fans" if self.demo else "separate"
        self.interval=1000
        self.points=deque(maxlen=1250); self.next_paint=0
        self.timer=QTimer(w);self.timer.setInterval(1000);self.timer.timeout.connect(self.tick)
        self.last_problem=None;self.dialog=None;self.closing=False
        if self.demo:
            epoch=time.monotonic()
            for t in range(599,0,-1):
                st,se=src.sample(epoch-t);self.points.append(tracepoint(st,se,epoch-t))
        w.panel.writable=self.gov.allowed
        w.panel.tabs["memory"].setVisible(self.demo)
        w.settings_requested.connect(self.settings)
        w.exit_requested.connect(self.close)
        w.apply_requested.connect(lambda n:self.apply("gpu",{"mode":"power","value":n}))
        w.policy_requested.connect(self.apply)
        w.restore_requested.connect(lambda:self.apply("gpu",{"restore":True}))
        self.configure();self.tick(force=True);self.timer.start()
        self.initial_message()
    def initial_message(self):
        if self.demo:self.win.panel.message("DEMO：调节仅作用于合成负载。")
        elif self.gov.allowed:self.win.panel.message("未接管。首次应用前须确认。")
        else:self.win.panel.message("只读监控。未启用硬件控制。")
    def configure(self):
        self.win.configure_charts(self.axes,self.interval,self.visibility,self.layout)
    def settings(self):
        if self.dialog is not None:
            self.dialog.raise_();return
        self.dialog=SettingsDialog(self.win,self.axes,self.interval,self.visibility,self.layout)
        def done(result):
            d=self.dialog
            if result and d:
                self.axes,self.interval,self.visibility,self.layout=d.values();self.configure()
            self.dialog=None
            if d:d.deleteLater()
        self.dialog.finished.connect(done)
        self.dialog.open()
    def tick(self,*,force=False):
        now=time.monotonic()
        try:
            if self.demo:
                x=self.win.panel; v=x.memory_box.currentData()
                self.src.mem=(7001+50*x.mem_slider.value() if v==8001 else v or 0)
            st,se=self.src.sample();self.gov.observe(st,now)
            self.points.append(tracepoint(st,se,now))
            if force or now>=self.next_paint:
                self.next_paint=now+self.interval/1000-.05
                st.update(policy_version=2,policy_mode=self.gov.policy.mode,policy_value=self.gov.policy.value,
                          enabled=self.gov.policy.mode!="auto",device_name=self.src.name,clock_ceiling_mhz=self.gov.applied)
                self.win.set_connection("ready");self.win.update_telemetry(st,se,list(self.points))
            if self.last_problem:
                self.initial_message();self.last_problem=None
        except Exception as e:
            self.gov.last=None
            try:self.gov.release()
            except Exception as err: e=RuntimeError(f"{e}；恢复失败：{err}")
            self.last_problem=str(e)
            self.points.append(tracepoint({}, {}, now))
            self.win.update_telemetry({}, {}, list(self.points));self.win.set_connection("disconnected",str(e))
            self.win.panel.message(str(e),True)
    def apply(self,section,data):
        if section!="gpu":return
        mode,value=("auto",0) if data.get("restore") else (data.get("mode"),data.get("value"))
        if not self.confirmed and mode!="auto" and not (mode=="power" and value==140):
            if not self.gov.allowed:
                self.win.panel.message("只读模式，不会应用。",True);self.win.set_connection("ready");return
            response=QMessageBox.question(self.win,"接管 GPU 核心上限？",
                "仅在已退出其他调节工具、没有现有自定义锁频时继续。它会修改系统范围的 GPU 核心频率上限；关闭本程序时恢复驱动默认值。不会修改风扇、显存、CPU 或电压。",
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if response!=QMessageBox.StandardButton.Yes:
                self.win.set_connection("ready");self.win.panel.message("已取消；未修改硬件。");return
            self.confirmed=True
        try:
            self.gov.choose(mode,value,time.monotonic())
        except Exception as e:
            self.win.set_connection("ready");self.win.panel.message(str(e),True);return
        self.win.panel.message("已应用到模拟负载。" if self.demo else "已完成请求。")
        self.tick(force=True)
    def close(self):
        if self.closing:return
        self.closing=True;self.timer.stop()
        try:self.gov.release()
        except Exception as e:
            # Do not silently lose the fact that a driver-level lock may remain.
            QMessageBox.warning(self.win,"恢复失败",f"未确认恢复驱动默认时钟。请检查 NVIDIA 工具，必要时重启。\n{e}")
        try:self.src.close()
        finally:QTimer.singleShot(0,self.win.finish_exit)

def main(argv=None):
    p=argparse.ArgumentParser(description="Thermal Panel • local Windows dashboard")
    g=p.add_mutually_exclusive_group()
    g.add_argument("--monitor",action="store_true",help="read-only NVIDIA monitoring")
    g.add_argument("--allow-gpu-control",action="store_true",help="opt-in, model-gated GPU-only control")
    g.add_argument("--demo",action="store_true",help="offline synthetic demo (default)")
    opts=p.parse_args(argv)
    app=QApplication.instance() or QApplication(sys.argv[:1]);app.setPalette(dark_palette())
    try:src=NVML(arm=opts.allow_gpu_control) if opts.monitor or opts.allow_gpu_control else Demo()
    except Exception as e:
        QMessageBox.critical(None,"无法读取显卡",str(e)+"\n可不加参数启动离线演示。");return 2
    try:desk=Desktop(src,allow=opts.allow_gpu_control)
    except BaseException:src.close();raise
    desk.win.show();return app.exec()

if __name__=="__main__":raise SystemExit(main())
