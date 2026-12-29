"""Single-line telemetry. Layout depends on available space and fonts only."""
from math import ceil, isfinite
from string import Formatter

from PySide6.QtCore import Qt, QRect, QEvent
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget
from gpu_power_gui_theme import CPU_COLOR, GPU_COLOR, SECONDARY


_NEUTRAL = "#c7d6e7"
_FIELDS = (("CPU 占用", CPU_COLOR), ("GPU 占用", GPU_COLOR), ("GPU 频率", GPU_COLOR),
           ("显存频率", GPU_COLOR),
           ("内存", _NEUTRAL), ("Swap", _NEUTRAL), ("显存", GPU_COLOR), ("DIMM", _NEUTRAL),
           ("CPU 二极管", CPU_COLOR), ("GPU 二极管", GPU_COLOR), ("显存温度", GPU_COLOR))

# Widths include a decimal point where applicable. Each placeholder is a
# separate right-aligned numeric cell, even inside a composite memory reading.
_LOAD = ("CPU 占用  {0:3.0f} %", "GPU 占用  {0:3.0f} %", "GPU 频率  {0:4.0f} MHz",
         "显存频率  {0:4.0f} MHz")
_SHORT_LOAD = ("CPU {0:3.0f} %", "GPU {0:3.0f} %", "核心 {0:4.0f} MHz", "显存 {0:4.0f} MHz")
_TINY_LOAD = ("CPU {0:3.0f} %", "GPU {0:3.0f} %", "核 {0:4.0f}", "显频 {0:4.0f} MHz")
_CAPACITY = ("内存  {0:5.1f} / {1:5.1f} GiB  {2:3.0f}%",
             "Swap  {0:6.2f} / {1:5.1f} GiB  {2:3.0f}%",
             "显存  {0:5.2f} / {1:4.1f} GiB  {2:3.0f}%")
_SLIM = ("内存 {0:5.1f}/{1:5.1f} GiB {2:3.0f}%",
         "Swap {0:5.1f}/{1:5.1f} GiB {2:3.0f}%",
         "显存 {0:5.2f}/{1:4.1f} GiB {2:3.0f}%")
_MEDIUM = ("内存 {0:5.1f}/{1:5.1f} GiB", "Swap {0:5.1f}/{1:5.1f} GiB",
           "显存 {0:5.2f}/{1:4.1f} GiB")
_SHORT = ("内存 {2:3.0f}%", "Swap {0:5.1f}/{1:5.1f}G", "显存 {2:3.0f}%")
_TEMPS = ("DIMM  {0:5.1f} / {1:5.1f} °C", "CPU 二极管  {0:5.1f} °C",
          "GPU 二极管  {0:3.0f} °C", "显存温度  {0:3.0f} °C")
_COMPACT = ("DIMM {0:3.0f}/{1:3.0f}°", "CPU {0:3.0f}°", "GPU {0:3.0f}°", "显温 {0:3.0f}°")
_MINIMAL = ("内 {2:3.0f}%", "Swap {0:5.1f}G", "显 {2:3.0f}%",
            "D {0:3.0f}/{1:3.0f}°", "C {0:3.0f}°", "G {0:3.0f}°", "显温 {0:3.0f}°")
_LAYOUTS = (
    (_LOAD + _CAPACITY + _TEMPS, 13, 12),
    (_LOAD + _SLIM + _TEMPS, 13, 10),
    (tuple(p.replace("  ", " ") for p in _LOAD + _SLIM + _TEMPS), 13, 7),
    (_LOAD + _MEDIUM + _TEMPS, 13, 10),
    (_SHORT_LOAD + _SLIM + _TEMPS, 13, 9),
    (_SHORT_LOAD + _MEDIUM + _TEMPS, 13, 9),
    (_SHORT_LOAD + _SLIM + _COMPACT, 13, 8),
    (_SHORT_LOAD + _MEDIUM + _COMPACT, 13, 8),
    (_SHORT_LOAD + _MEDIUM + _COMPACT, 12, 7),
    (_SHORT_LOAD + _SHORT + _COMPACT, 13, 7),
    (_SHORT_LOAD + _SHORT + _COMPACT, 12, 5),
    (_SHORT_LOAD + _MINIMAL[:3] + _COMPACT, 12, 5),
    (_SHORT_LOAD + _MINIMAL, 12, 4),
    (_TINY_LOAD + _MINIMAL, 11, 3),
    (_TINY_LOAD + _MINIMAL, 10, 3),
)


def _cells(pattern, metrics):
    """Measure a static template once. The current value never enters the calculation."""
    result = []
    digit = max(metrics.horizontalAdvance(str(i)) for i in range(10))
    for literal, index, spec, _ in Formatter().parse(pattern):
        if literal:
            result.append((ceil(metrics.horizontalAdvance(literal)), literal, None))
        if index is not None:
            width, decimals = map(int, spec[:-1].split("."))
            space = digit * (width - bool(decimals))
            if decimals:
                space += metrics.horizontalAdvance(".")
            result.append((ceil(space) + 1, f".{decimals}f", int(index)))
    return result


def _usage(data, key):
    used, total = data.get(key + "_used"), data.get(key + "_total")
    if key == "swap" and used == total == 0:
        return (0, 0, 0), "未启用"
    if not (type(used) is int and type(total) is int and 0 <= used <= total and total):
        return (None, None, None), "—"
    values = used / 2**30, total / 2**30, 100 * used / total
    precision = 1 if key == "ram" else 2
    return values, f"{values[0]:.{precision}f} / {values[1]:.1f} GiB  {values[2]:.0f}%"


def _valid(value, maximum=150):
    return value if type(value) in (int, float) and 0 <= value <= maximum and isfinite(value) else None


class _Field(QLabel):
    def __init__(self, title, color, parent):
        super().__init__(parent)
        self.setAccessibleName(title)
        self.setTextFormat(Qt.PlainText)
        self.color = QColor(color)
        self.cells = ()
        self.parts = ()

    def configure(self, font, cells, x, height):
        self.cells = cells
        self.setFont(font)
        self.setGeometry(x, 0, sum(cell[0] for cell in cells), height)
        self.update()

    def display(self, values, tip):
        parts = []
        for _, text, index in self.cells:
            if index is None:
                parts.append(text)
            else:
                value = values[index]
                parts.append("—" if value is None else format(value, text))
        if parts != self.parts:
            self.parts = parts
            self.setText("".join(parts))
            self.update()
        if tip != self.toolTip():
            self.setToolTip(tip)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            x = 0
            for n, ((width, _, index), text) in enumerate(zip(self.cells, self.parts)):
                align = Qt.AlignRight if index is not None else Qt.AlignLeft
                painter.setPen(self.color if n == 0 or index is not None else QColor(SECONDARY))
                painter.drawText(QRect(x, 0, width, self.height()), Qt.AlignVCenter | align, text)
                x += width


class FooterReadings(QWidget):
    def __init__(self, feedback):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.fields = [_Field(title, color, self) for title, color in _FIELDS]
        self.labels = self.fields[4:]
        self.refresh = QLabel(self)
        self.refresh.setObjectName("footer")
        self.refresh.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.feedback = feedback
        self.feedback.setParent(self)
        self.feedback.hide()
        self.interval = 1000
        self.data, self.status, self.gpu = {}, {}, None
        self._layouts = []
        self._caption = False
        self._dividers = []
        self._message = ""
        self._layout()

    def _measure(self):
        self._layouts = []
        for patterns, size, gap in _LAYOUTS:
            font = QFont(self.font())
            font.setPixelSize(size)
            metrics = QFontMetricsF(font, self)
            cells = [_cells(pattern, metrics) for pattern in patterns]
            total = sum(width for items in cells for width, _, _ in items)
            self._layouts.append((font, cells, total, gap))

    def _layout(self):
        if not self._layouts:
            self._measure()
        margin = 14 if self.width() >= 990 else 7
        available = self.width() - 2 * margin
        gaps = len(self.fields) - 1
        for font, cells, total, gap in self._layouts:
            if total + gaps * gap <= available:
                break
        metrics = self.refresh.fontMetrics()
        caption_w = metrics.horizontalAdvance("最近 10 分钟  ·  0.5 秒刷新") + 5
        self._short_caption = total + gaps * gap + caption_w + 20 > available
        if self._short_caption:
            caption_w = metrics.horizontalAdvance("10 分钟 · 0.5 秒") + 5
        self._caption = total + gaps * gap + caption_w + 20 <= available
        free = available - total - (caption_w + 20 if self._caption else 0)
        gap = min(32, max(0, free / gaps))
        x = margin
        self._dividers.clear()
        for i, (field, parts) in enumerate(zip(self.fields, cells)):
            if i in (4, 7) and gap >= 12:
                self._dividers.append(round(x - gap / 2))
            field.configure(font, parts, round(x), self.height())
            x += field.width() + gap
        self.refresh.setGeometry(self.width() - margin - caption_w, 0, caption_w, self.height())
        self.render_readings()
        self._fit_feedback()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.DevicePixelRatioChange) and hasattr(self, "_layouts"):
            self._layouts.clear()
            self._layout()

    def paintEvent(self, event):
        if self._dividers:
            with QPainter(self) as painter:
                painter.setPen(QColor("#414853"))
                for x in self._dividers:
                    if not self._message or x < self.feedback.x():
                        painter.drawLine(x, self.height() // 2 - 7, x, self.height() // 2 + 7)

    def show_feedback(self, message):
        self._message = message
        self._fit_feedback()
        self.feedback.set_message(message)
        self.update()

    def _fit_feedback(self):
        right = self.width() - self.fields[0].x()
        width = min(right - self.labels[0].x(), self.feedback.fontMetrics().horizontalAdvance(self._message) + 12)
        left = right - max(0, width)
        self.feedback.setGeometry(left, 0, max(0, width), self.height())
        for field in self.labels:
            field.setVisible(not self._message or field.geometry().right() < left - 5)
        self.refresh.setVisible(self._caption and not self._message)

    def update_data(self, status, sensors, gpu):
        self.data, self.status, self.gpu = sensors, status, gpu
        self.render_readings()

    def render_readings(self):
        data, status = self.data, self.status
        cpu = _valid(data.get("cpu_utilization_pct"), 100)
        gpu = _valid(status.get("utilization_pct"), 100)
        clock = _valid(status.get("graphics_mhz"), 9999)
        limit = _valid(status.get("clock_ceiling_mhz"), 9999)
        self.fields[0].display((cpu,), "CPU 占用率")
        self.fields[1].display((gpu,), "GPU 占用率")
        self.fields[2].display((clock,), "GPU 核心频率" + (f" · 上限 {limit:.0f} MHz" if limit else ""))
        memory = _valid(status.get("memory_mhz"), 9999)
        cap = _valid(status.get("memory_ceiling_mhz"), 9999)
        tip = f"实测 {memory:.0f} MHz" if memory else "暂无读数"
        self.fields[3].display((memory,), f"显存频率 · {tip}" + (f" · 上限 {cap:.0f} MHz" if cap else ""))
        for field, key, title in zip(self.labels, ("ram", "swap", "vram"),
                                     ("Windows 物理内存", "Windows 分页文件 · 已用 / 当前总量", "NVIDIA 独立显存")):
            values, summary = _usage(data, key)
            field.display(values, title + "  " + summary)
        temps = tuple(_valid(t) for t in data.get("dimm_c", ()))
        names = data.get("dimm_labels", ())
        note = data.get("temp_note", "")
        tip = "    ".join(f"{names[i] if i < len(names) else f'DIMM {i+1}'}  {t:.1f} °C"
                          for i, t in enumerate(temps) if t is not None)
        self.labels[3].display((temps + (None, None))[:2], tip or note or "无内存条温度读数")
        for field, raw, title in zip(self.labels[4:], (data.get("cpu_diode_c"), self.gpu, data.get("vram_temperature_c")),
                                     ("AIDA64 · CPU Diode", "NVML · GPU 核心", "AIDA64 · GPU1 Memory")):
            value = _valid(raw)
            tip = f"{title}  {value:g} °C" if value is not None else f"{title} · {note or '暂无读数'}"
            field.display((value,), tip)
        interval = f"最近 10 分钟  ·  {self.interval / 1000:g} 秒刷新"
        caption = f"10 分钟 · {self.interval / 1000:g} 秒" if self._short_caption else interval
        if self.refresh.text() != caption:
            self.refresh.setText(caption)
            self.refresh.setToolTip(interval)
            self.setToolTip(interval)
