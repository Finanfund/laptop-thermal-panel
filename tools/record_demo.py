"""Record the running Qt application with synthetic inputs; never touches the real driver or desktop.
Optional development dependencies: av, numpy, Pillow. From a checkout, run:
    python tools/record_demo.py
"""
import os, sys, time, math
from pathlib import Path
os.environ["QT_QPA_PLATFORM"]="offscreen"
if "QT_SCALE_FACTOR" not in os.environ: os.environ["QT_SCALE_FACTOR"]="1"
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"src"))
import av, numpy as np
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from PySide6.QtGui import QFontDatabase,QImage,QMouseEvent
from PySide6.QtCore import Qt,QPointF,QEvent,QCoreApplication
from PySide6.QtTest import QTest
from app import Desktop,Demo,dark_palette
from gpu_power_gui_view import ComparisonChart

def rgb(widget):
    im=widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
    a=np.frombuffer(im.constBits(),np.uint8).reshape(im.height(),im.bytesPerLine())
    return Image.fromarray(a[:,:im.width()*3].reshape(im.height(),im.width(),3).copy())

def system_fonts():
    win=Path(os.environ.get("SystemRoot","C:/Windows"))/"Fonts"
    for n in ("segoeui.ttf","seguisb.ttf","msyh.ttc","msyhbd.ttc"):
        if (win/n).exists():QFontDatabase.addApplicationFont(str(win/n))
    regular=win/"msyh.ttc";bold=win/"msyhbd.ttc"
    if not regular.is_file() or not bold.is_file():raise RuntimeError("Install a CJK font or edit the caption fonts before regenerating.")
    return ImageFont.truetype(str(bold),20),ImageFont.truetype(str(regular),16),ImageFont.truetype(str(bold),14)

def hover(widget,x=.54):
    axis=widget._plot_rect()
    p=QPointF(axis.left()+axis.width()*x,axis.center().y()); g=QPointF(widget.mapToGlobal(p.toPoint()))
    e=QMouseEvent(QEvent.Type.MouseMove,p,p,g,Qt.MouseButton.NoButton,Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier)
    QCoreApplication.sendEvent(widget,e)

def main():
    app=QApplication.instance() or QApplication(["thermal-panel-recording"]);app.setPalette(dark_palette())
    bold,reg,micro=system_fonts()
    dest=root/"docs"/"media";dest.mkdir(parents=True,exist_ok=True)
    desk=Desktop(Demo());w=desk.win;w.resize(1256,740);w.show()
    QTest.qWait(240)
    section=w.panel
    graphs=[i for i in w.findChildren(ComparisonChart) if i.isVisible()];assert graphs
    graph=graphs[0]
    output=dest/"thermal-panel-demo.mp4"
    width,height=1280,816;fps=15;nframes=330
    movie=av.open(str(output),mode="w",options={"movflags":"+faststart"})
    video=movie.add_stream("libx264",rate=fps);video.width=width;video.height=height;video.pix_fmt="yuv420p"
    video.codec_context.thread_count=1;video.options={"crf":"20","preset":"veryfast"}
    movie.metadata["title"]="Thermal Panel | Synthetic telemetry and UI walkthrough"
    labels=[
        (0,"01  遥测","温度与功耗共用时间轴；在曲线上移动，读出这一刻的 CPU 和 GPU 数据。"),
        (50,"02  GPU 策略","打开控制面板，选择 50 W 功耗目标；点击「应用」后，合成负载的核心频率上限随之改变。"),
        (123,"03  显存档位","这是演示器，不写显存：P4 为固定档，P0 则按 50 MHz 一档调节。"),
        (222,"04  恢复自动","回到 GPU 策略，释放本次模拟设置的频率上限。"),
        (266,"05  图表布局","在监控设置中切换为分图，单独查看每条曲线。"),
    ]
    def click(button):
        # Button.click() dispatches the real Qt clicked/toggled signals inside the private offscreen window.
        assert button.isEnabled() and button.isVisible(),button.text()
        button.click();app.processEvents()
    def choose_memory(value):
        idx=section.memory_box.findData(value);assert idx>=0;section.memory_box.setCurrentIndex(idx);app.processEvents()
    start=time.monotonic()
    try:
        for i in range(nframes):
            delay=start+i/fps-time.monotonic()
            if delay>0:QTest.qWait(round(delay*1000))
            app.processEvents()
            if i==12:rgb(w).save(dest/"overview.png",optimize=True)
            if 17<=i<=40:hover(graph,.28+(i-17)*.017)
            if i==43:QCoreApplication.sendEvent(graph,QEvent(QEvent.Type.Leave))
            if i==53 and not w._sidebar_toggle.isChecked():click(w._sidebar_toggle)
            if i==70:click(section.gpu.rows["power"])
            if i==83:click(section.gpu.presets.button(50))
            if i==94:
                click(section.apply);assert desk.gov.owned and desk.gov.policy.mode=="power" and desk.gov.policy.value==50
            if i==115:rgb(w).save(dest/"gpu-policy.png",optimize=True)
            if i==126:click(section.tabs["memory"])
            if i==140:
                choose_memory(6001);assert section.mem_value.text()=="6001 MHz" and not section.mem_slider.isEnabled()
            if i==162:
                choose_memory(8001);assert section.mem_slider.isEnabled()
            if 169<=i<=190 and i%2==1:section.mem_slider.setValue(20-(i-169)//2)
            if i==199:assert section.mem_value.text()=="7501 MHz"
            if i==225:click(section.tabs["gpu"])
            if i==237:
                click(section.restore);assert not desk.gov.owned and desk.gov.policy.mode=="auto"
            if i==250 and w._sidebar_toggle.isChecked():click(w._sidebar_toggle)
            if i==268:click(w._settings);assert desk.dialog is not None
            if i==284:
                cbo=desk.dialog._display_mode;cbo.setCurrentIndex(cbo.findData("separate_fans"))
            if i==297:
                b=desk.dialog.findChild(QDialogButtonBox)
                click(b.button(QDialogButtonBox.StandardButton.Save));assert desk.layout=="separate_fans"
            canvas=Image.new("RGB",(width,height),"#10151c");view=rgb(w)
            view.thumbnail((1256,740))
            px=(width-view.width)//2;py=7
            canvas.paste(view,(px,py))
            if desk.dialog is not None and desk.dialog.isVisible():
                dim=Image.new("RGB",view.size,"#080b12")
                canvas.paste(Image.blend(view,dim,.46),(px,py))
                dial=rgb(desk.dialog);pos=((width-dial.width)//2,py+(view.height-dial.height)//2)
                canvas.paste(dial,pos)
                ImageDraw.Draw(canvas).rectangle((pos[0]-1,pos[1]-1,pos[0]+dial.width,pos[1]+dial.height),outline="#4e637b",width=1)
            draw=ImageDraw.Draw(canvas);cap_top=754;draw.line((12,cap_top,1268,cap_top),fill="#344452",width=1)
            _,title,cap=next(x for x in reversed(labels) if i>=x[0])
            draw.rounded_rectangle((18,768,185,802),radius=6,fill="#1c2936")
            draw.text((30,771),title,font=bold,fill="#aed2ec",stroke_width=0)
            draw.text((202,774),cap,font=reg,fill="#e8eef5")
            draw.text((1180,777),"DEMO",font=micro,fill="#d6ab74")
            frame=av.VideoFrame.from_ndarray(np.asarray(canvas),format="rgb24")
            for pkt in video.encode(frame):movie.mux(pkt)
        for pkt in video.encode():movie.mux(pkt)
    finally:
        movie.close();desk.close();app.processEvents()
    print(output.name,nframes,"frames",str(fps)+"fps")
if __name__=="__main__":main()
