"""Native performance inspector. Only explicit commands leave this view."""

from PySide6.QtCore import Qt, Signal, QSize, QSignalBlocker, QTimer, QRegularExpression
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QRadioButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from gpu_power_gui_motion import CommandButton, Reveal, SelectionPanel, Transition, FAST
from gpu_power_gui_theme import CPU_COLOR, GPU_COLOR, Choice, INPUT_STYLE, command_icon, glyph


PAGES = {"gpu": "GPU", "cpu": "CPU", "cooling": "散热", "process": "进程"}
MODES = {
    "auto": ("自动调频", "不接管原厂调度", "settings"),
    "clock": ("最高频率", "限制上限，保留空闲降频", "power"),
    "power": ("目标功耗", "按平均功耗调节频率", "W"),
    "temperature": ("温度优先", "根据温度趋势调节频率", "°C"),
}
BOOST = ("关闭", "开启", "积极", "高效开启", "高效积极", "保证频率内积极", "保证频率内高效积极")

PANEL_STYLE = INPUT_STYLE + """
QFrame#inspector { background: #20242a; border-left: 1px solid #373e47; }
QLabel { font-size: 14px; color: #edf1f7; }
QLabel#description { font-size: 12px; color: #acb6c4; }
QLabel#metric { font-size: 21px; font-weight: 600; }
QLabel#rule { background: #393f48; }
QLabel#section { font-size: 15px; font-weight: 600; }
QLabel#active { font-size: 13px; color: #93ceff; font-weight: 600; }
QLabel#notice { font-size: 13px; color: #a3d1ff; }
QLabel#warning { font-size: 13px; color: #ffbb94; }
QPushButton#tab { border: none; background: transparent; font-size: 14px; font-weight: 600;
  color: #acb5c2; border-bottom: 3px solid transparent; border-radius: 0; padding: 2px; }
QPushButton#tab:checked { color: white; }
QPushButton#tab:focus { background: #2b3541; }
QPushButton#undo { background: transparent; color: #99ccff; padding: 0 4px; border: 0; font-size: 13px; }
QPushButton#undo:focus { border: 1px solid #80bfff; }
QPushButton#preset { background: #272c33; color: #d0d7df; font-size: 13px;
  padding: 0 1px; border: 1px solid #444b55; border-radius: 4px; }
QPushButton#preset:checked { background: #263c52; border-color: #72baff; color: #a9d6ff; }
QPushButton#preset:focus { border-color: #c8e5ff; }
QPushButton#apply { font-size: 14px; }
QPushButton#restore { font-size: 14px; }
QPushButton#powerControlsToggle { padding: 2px 0; font-size: 15px; }
QFrame#actions { background: #20242a; border-top: 1px solid #363d46; }
QWidget#fields { background: transparent; }
QRadioButton#mode { border: 1px solid transparent; border-radius: 5px; padding-right: 10px; }
QRadioButton#mode:focus { border-color: #80bfff; }
QRadioButton#mode:hover:!checked { background: #282f38; }
QRadioButton#mode QLabel {background: transparent;}
QRadioButton#mode::indicator { width: 15px; height: 15px; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: #4e5866; }
QSlider::sub-page:horizontal { background: #5facf8; border-radius: 2px; }
QSlider::handle:horizontal { width: 12px; margin: -6px 0; border-radius: 8px; border: 2px solid #d9eeff; background: #368ee0; }
QSlider::handle:horizontal:focus { background: #87ccff; border-color: white; }
QSlider::handle:horizontal:disabled { background: #545e6d; border-color: #8792a1; }
QSlider::sub-page:horizontal:disabled { background: #657382; }
"""


def label(text="", style="", *, wrap=False):
    result = QLabel(text)
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setObjectName(style)
    result.setWordWrap(wrap)
    if wrap:
        result.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return result


def rule():
    line = label("", "rule")
    line.setFixedHeight(1)
    return line


def note(text):
    return label(text, "description", wrap=True)


def row(*widgets):
    result = QHBoxLayout()
    result.setSpacing(8)
    for widget in widgets:
        if widget is None:
            result.addStretch()
        else:
            result.addWidget(widget)
    return result


def meter(value, unit, digits=0):
    if type(value) not in (int, float):
        return "—"
    return f"{value:.{digits}f} {unit}"


class _WheelFocus:
    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class Navigation(QWidget):
    def __init__(self):
        super().__init__()
        self.indicator = QFrame(self)
        self.indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.indicator.setStyleSheet("background:#66b7ff; border-radius:1px;")
        self.selected = None
        self.motion = Transition(self, self._place)

    def _place(self, x):
        self.indicator.setGeometry(round(x), self.height() - 3, self.selected.width(), 3)
        self.indicator.raise_()

    def select(self, button):
        initial = self.selected is None
        self.selected = button
        self.motion.run(self.indicator.x(), button.x(), 0 if initial else FAST)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.selected:
            self.motion.stop()
            self._place(self.selected.x())


class Spin(_WheelFocus, QSpinBox):
    pass


class Combo(_WheelFocus, QComboBox):
    pass


class Slider(_WheelFocus, QSlider):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            fraction = (event.position().x() - 8) / max(1, self.width() - 16)
            self.setValue(round(self.minimum() + fraction * (self.maximum() - self.minimum())))
        super().mousePressEvent(event)


class ModeRow(QRadioButton):
    def __init__(self, name, description, symbol):
        super().__init__()
        self.setAccessibleName(name)
        self.setAccessibleDescription(description)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setObjectName("mode")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(53)
        inner = QWidget(self)
        inner.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        inner.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        icon = label()
        icon.setPixmap(glyph(symbol, "#d1e2f4", 20))
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(label(name, "section"))
        text.addWidget(label(description, "description"))
        content = QHBoxLayout(inner)
        content.setContentsMargins(10, 4, 0, 4)
        content.setSpacing(11)
        content.addWidget(icon)
        content.addLayout(text, 1)
        self.inner = inner

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.inner.setGeometry(0, 0, self.width() - 36, self.height())

    def hitButton(self, pos):
        return self.rect().contains(pos)


class Setting(QWidget):
    """A keyboard-editable value paired with a bounded drag affordance."""
    edited = Signal()

    def __init__(self, name, unit, lo, hi, initial, *, step=1, optional=False, watts=False, slider=True):
        super().__init__()
        self.default = initial
        self.lo, self.hi = lo, hi
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.toggle = Choice(name) if optional else None
        heading = self.toggle if optional else label(name)
        if watts:
            self.input = QLineEdit(str(initial))
            self.input.setObjectName("customPower")
            self.input.setMaxLength(3)
            self.input.setFixedWidth(66)
            self.input.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]{0,3}"), self.input))
            self.input.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.input.textEdited.connect(self._typed)
            minus = CommandButton("−")
            plus = CommandButton("+")
            for button, delta in ((minus, -1), (plus, 1)):
                button.setObjectName("step")
                button.setFixedSize(28, 28)
                button.setAccessibleName("减少 1 W" if delta < 0 else "增加 1 W")
                button.clicked.connect(lambda _, d=delta: self._drag(max(lo, min(hi, self.value() + d))))
            layout.addLayout(row(heading, None, minus, self.input, label(unit), plus))
        else:
            self.input = Spin()
            self.input.setRange(lo, hi)
            self.input.setSuffix(" " + unit)
            self.input.setSingleStep(step)
            # Windows 11 uses two side-by-side spin buttons even at 150% DPI.
            self.input.setFixedWidth(148 if unit in ("MHz", "RPM") else 119)
            self.input.setKeyboardTracking(False)
            self.input.setValue(initial)
            self.input.valueChanged.connect(self._typed)
            layout.addLayout(row(heading, None, self.input))
        self.input.setAccessibleName(f"{name}（{unit}）")
        self.input.setToolTip(f"{lo}–{hi} {unit}")
        self.slider = None
        if slider:
            self.slider = Slider(Qt.Orientation.Horizontal)
            self.slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.slider.setRange(lo, hi)
            self.slider.setSingleStep(step)
            self.slider.setPageStep(max(step, (hi-lo)//10))
            self.slider.setFixedHeight(23)
            self.slider.setAccessibleName(name)
            self.slider.setValue(initial)
            self.slider.valueChanged.connect(self._drag)
            layout.addWidget(self.slider)
            ends = row(label(f"{lo} {unit}", "description"), None, label(f"{hi} {unit}", "description"))
            layout.addLayout(ends)
        if optional:
            self.toggle.toggled.connect(self._toggle)
            self._enable(False)

    def _enable(self, enabled):
        self.input.setEnabled(enabled)
        if self.slider:
            self.slider.setEnabled(enabled)

    def _toggle(self, checked):
        self._enable(checked)
        self.edited.emit()

    def _typed(self, value):
        if self.slider and value != "":
            with QSignalBlocker(self.slider):
                self.slider.setValue(int(value))
        self.edited.emit()

    def _drag(self, value):
        self.set_value(value)
        self.edited.emit()

    def value(self):
        if self.toggle and not self.toggle.isChecked():
            return 0
        if isinstance(self.input, QLineEdit):
            return int(self.input.text() or "0")
        return self.input.value()

    def set_value(self, value):
        if self.toggle:
            with QSignalBlocker(self.toggle):
                self.toggle.setChecked(bool(value))
            self._enable(bool(value))
            if not value:
                return
        with QSignalBlocker(self.input):
            if isinstance(self.input, QLineEdit):
                self.input.setText(str(value))
            else:
                self.input.setValue(value)
        if self.slider:
            with QSignalBlocker(self.slider):
                self.slider.setValue(value)


class Page(QWidget):
    edited = Signal()

    def __init__(self, left, right):
        super().__init__()
        self.setObjectName("fields")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 13, 16, 14)
        self.body.setSpacing(10)
        metrics = QHBoxLayout()
        self.readings = []
        for title in (left, right):
            col = QVBoxLayout()
            col.setSpacing(1)
            col.addWidget(label(title, "description"))
            value = label("—", "metric")
            col.addWidget(value)
            metrics.addLayout(col, 1)
            self.readings.append(value)
        self.body.addLayout(metrics)
        self.active = label("连接中…", "active", wrap=True)
        self.detail = label("", "description", wrap=True)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.body.addLayout(row(self.active, self.detail))
        self.body.addWidget(rule())
        self.fields = {}

    def metric(self, left, right, active, detail):
        for widget, text in zip((*self.readings, self.active, self.detail), (left, right, active, detail)):
            if widget.text() != text:
                widget.setText(text)

    def add(self, key, widget):
        self.fields[key] = widget
        if isinstance(widget, Setting):
            widget.edited.connect(self.edited)
        elif isinstance(widget, QCheckBox):
            widget.toggled.connect(self.edited)
        self.body.addWidget(widget)
        return widget

    def values(self):
        result = {}
        for key, widget in self.fields.items():
            if isinstance(widget, Setting):
                result[key] = widget.value()
            elif isinstance(widget, Combo):
                result[key] = widget.currentIndex()
            else:
                result[key] = widget.isChecked()
        return result

    def load(self, data):
        for key, widget in self.fields.items():
            if key not in data:
                continue
            value = data[key]
            if isinstance(widget, Setting):
                widget.set_value(value)
            else:
                with QSignalBlocker(widget):
                    if isinstance(widget, Combo):
                        widget.setCurrentIndex(value)
                    else:
                        widget.setChecked(value)

class GPUPage(Page):
    def __init__(self):
        super().__init__("当前功耗", "核心频率")
        self.disclose = CommandButton("控制模式")
        self.disclose.setObjectName("powerControlsToggle")
        self.disclose.setCheckable(True)
        self.body.addWidget(self.disclose)
        self.options = SelectionPanel()
        layout = QVBoxLayout(self.options)
        layout.setSpacing(2)
        layout.setContentsMargins(0, 0, 0, 0)
        self.modes = QButtonGroup(self)
        self.rows = {}
        for name, (title, desc, icon) in MODES.items():
            button = ModeRow(title, desc, icon)
            button.setObjectName("mode")
            layout.addWidget(button)
            self.modes.addButton(button)
            self.rows[name] = button
            button.clicked.connect(lambda checked, mode=name: self.choose(mode))
        self.reveal = Reveal(self.options)
        self.body.addWidget(self.reveal)
        self.disclose.toggled.connect(self._expand)
        self.disclose.setChecked(True)
        self.body.addWidget(rule())
        self.settings = {
            "clock": Setting("最高频率", "MHz", 210, 3105, 1500, step=15),
            "power": Setting("功耗目标", "W", 30, 140, 50, watts=True),
            "temperature": Setting("目标温度", "°C", 60, 87, 75),
        }
        for setting in self.settings.values():
            setting.edited.connect(self._edited)
            self.body.addWidget(setting)
        self.editor = self.settings["power"].input
        self.editor.setToolTip("30–140 W，按 Enter 应用，Esc 撤销编辑。140 W 恢复自动调频。")
        self.presets = QButtonGroup(self)
        self.presets.setExclusive(False)
        self.quick = QWidget()
        actions = QHBoxLayout(self.quick)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(5)
        for watts in (40, 50, 80, 100):
            button = CommandButton(f"{watts} W")
            button.setAccessibleName(f"预设 {watts} W")
            button.setFixedHeight(32)
            button.setCheckable(True)
            button.setObjectName("preset")
            actions.addWidget(button, 1)
            self.presets.addButton(button, watts)
        self.presets.idClicked.connect(self._preset)
        self.body.addWidget(self.quick)
        self.help = note("")
        self.body.addWidget(self.help)
        self.body.addStretch()
        self.choose("power", edit=False)

    def _expand(self, expanded):
        self.disclose.setIcon(command_icon("down" if expanded else "right"))
        self.disclose.setIconSize(QSize(16, 16))
        self.reveal.set_open(expanded)

    def _preset(self, watts):
        self.settings["power"].set_value(watts)
        self.choose("power")

    def _edited(self):
        self._highlight()
        self.edited.emit()

    def _highlight(self):
        watts = self.settings["power"].value()
        for button in self.presets.buttons():
            button.setChecked(self.mode == "power" and self.presets.id(button) == watts)

    def choose(self, mode, *, edit=True):
        self.mode = mode
        self.rows[mode].setChecked(True)
        self.options.select(self.rows[mode])
        for name, setting in self.settings.items():
            setting.setVisible(name == mode)
        self.quick.setVisible(mode in ("auto", "power"))
        self.help.setText({
            "auto": "释放本程序设置的上限；不修改原厂温控。",
            "power": "短时功耗可超过目标。选择 140 W 恢复自动调频。",
            "clock": "设定频率上限，实际频率随负载下降。功耗不固定。",
            "temperature": "通过核心频率上限逼近目标，不是风扇或固件温度设置。",
        }[mode])
        self._highlight()
        if edit:
            self.edited.emit()

    def load(self, data):
        mode = data["mode"]
        if mode in self.settings:
            self.settings[mode].set_value(data["value"])
        self.choose(mode, edit=False)

    def values(self):
        return {"mode": self.mode, "value": self.settings[self.mode].value() if self.mode in self.settings else 0}



class Inspector(QFrame):
    """Public inspector. Real hardware operations are gated by the host controller."""
    command = Signal(str, dict)

    def __init__(self):
        super().__init__()
        self.setObjectName("inspector")
        self.setStyleSheet(PANEL_STYLE)
        frame = QVBoxLayout(self)
        frame.setContentsMargins(8, 6, 8, 8)
        self.section = "gpu"
        self.dirty = set()
        self.saved = {"gpu":{"mode":"auto","value":0}}
        self.pending = None
        self.ready = False
        self.writable = False
        self.gpu = GPUPage()
        self.gpu.load(self.saved["gpu"])
        tabs = QHBoxLayout()
        self.tabs = {}
        self.pages = {"gpu": self.gpu}
        self.stack = QStackedWidget()
        self.scrolls = {}
        for key, name in (("gpu", "GPU 策略"), ("memory", "显存档位 · 演示")):
            b = CommandButton(name); b.setObjectName("tab"); b.setCheckable(True)
            b.clicked.connect(lambda _, k=key: self.select_page(k))
            tabs.addWidget(b); self.tabs[key]=b
        frame.addLayout(tabs)
        view = QScrollArea(); view.setWidgetResizable(True); view.setFrameShape(QFrame.Shape.NoFrame)
        view.setWidget(self.gpu); self.scrolls["gpu"]=view; self.stack.addWidget(view)
        mem=QWidget(); m=QVBoxLayout(mem)
        title=QLabel("显存时钟"); title.setObjectName("section"); m.addWidget(title)
        desc=note("这里只重放原机型的档位关系，不修改显存。P0 可微调；P3、P4 是独立固定档。")
        desc.setWordWrap(True); m.addWidget(desc)
        self.memory_box=QComboBox()
        for key,name in ((0,"自动调度"),(6001,"P4  ·  6001 MHz"),(7001,"P3  ·  7001 MHz"),(8001,"P0  ·  7001–8001 MHz")):
            self.memory_box.addItem(name,key)
        m.addWidget(self.memory_box)
        self.mem_slider=QSlider(Qt.Orientation.Horizontal); self.mem_slider.setRange(0,20); self.mem_slider.setValue(20); m.addWidget(self.mem_slider)
        self.mem_value=QLabel(); self.mem_value.setObjectName("metric"); m.addWidget(self.mem_value)
        self.mem_info=note("档位读数来自示例模型，不代表其他显卡的能力。"); self.mem_info.setWordWrap(True); m.addWidget(self.mem_info)
        m.addStretch()
        self.memory_box.currentIndexChanged.connect(self._memory_change)
        self.mem_slider.valueChanged.connect(self._memory_change)
        self.stack.addWidget(mem); self.pages["memory"]=mem
        self._memory_change()
        frame.addWidget(self.stack,1)
        self.notice=note(""); self.notice.setObjectName("notice"); self.notice.setWordWrap(True);frame.addWidget(self.notice)
        buttons=QHBoxLayout()
        self.apply=CommandButton("应用"); self.apply.clicked.connect(self.submit); buttons.addWidget(self.apply)
        self.restore=CommandButton("恢复自动"); self.restore.clicked.connect(lambda:self.command.emit("gpu",{"restore":True})); buttons.addWidget(self.restore)
        frame.addLayout(buttons)
        self.gpu.edited.connect(lambda:self.dirty.add("gpu"))
        self.select_page("gpu")
    def _memory_change(self,*_):
        k=self.memory_box.currentData()
        self.mem_slider.setEnabled(k==8001)
        self.mem_value.setText(f"{7001+50*self.mem_slider.value() if k==8001 else k} MHz" if k else "自动")
    def select_page(self,key):
        if key not in self.pages: return
        self.section=key
        for k,b in self.tabs.items(): b.setChecked(k==key)
        self.stack.setCurrentIndex(0 if key=="gpu" else 1)
        self.apply.setVisible(key=="gpu"); self.restore.setVisible(key=="gpu")
    def set_connection(self,state,text):
        self.ready=state=="ready"
        for b in (self.apply,self.restore): b.setEnabled(self.ready and self.writable)
    def _refresh_notice(self): self.notice.setText("")
    def message(self,text,error=False):
        self.notice.setText(text); self.pending=None
        if not error:self.dirty.discard("gpu")
    def revert_draft(self):
        self.gpu.load(self.saved["gpu"]);self.dirty.discard("gpu")
    def submit(self):
        if self.ready and self.writable and self.section=="gpu":
            self.command.emit("gpu",self.gpu.values())
    def update_readings(self,status,sensors,current):
        val={"mode":status.get("policy_mode","auto"),"value":status.get("policy_value",0)}
        if self.saved["gpu"]!=val:
            self.saved["gpu"]=val
            if "gpu" not in self.dirty:self.gpu.load(val)
        ceiling=status.get("clock_ceiling_mhz")
        active={"auto":"原厂自动","clock":"频率上限","power":"功耗目标","temperature":"温度目标"}.get(val["mode"],"")
        self.gpu.metric(meter(current.get("gpu_power_w"),"W",1),meter(status.get("graphics_mhz"),"MHz"),
                        active, f"频率上限 {ceiling} MHz" if ceiling else "无接管")
