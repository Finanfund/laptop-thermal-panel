"""Qt Widgets view for the laptop thermal panel."""

from bisect import bisect_left
from collections.abc import Sequence
import ctypes
from ctypes import wintypes
from math import ceil, floor, isfinite, log10
import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QSignalBlocker, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel,
    QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QMainWindow, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from gpu_power_gui_hover import HoverReadout
from gpu_power_gui_panel import Inspector
from panel_footer import FooterReadings
from panel_diagnostics import (CloseTrace, SC_RESTORE, WM_CLOSE, WM_ENDSESSION, WM_NCLBUTTONDOWN,
                               WM_QUERYENDSESSION, WM_SYSCOMMAND, WM_SYSKEYDOWN)
from gpu_power_gui_motion import CommandButton, Reveal, Transition, ENTER, FAST
from gpu_power_gui_theme import CPU_COLOR, GPU_COLOR, SECONDARY, STYLE, SURFACE, command_icon, dark_palette, glyph
from gpu_power_gui_trace import HISTORY_SECONDS, draw_series

WM_NCHITTEST = 0x0084
HTCLIENT = 1
HTCAPTION = 2


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if isfinite(result) else None


def _reading(value, unit, decimals=0):
    value = _number(value)
    return "—" if value is None else f"{value:.{decimals}f} {unit}"


def _label(text="", name="", parent=None):
    label = QLabel(text, parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        label.setObjectName(name)
    return label


def _property(widget, name, value):
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class _LiveReading(QLabel):
    """Keep the accessible reading intact while drawing the unit at a quieter size."""

    def __init__(self, title, unit, color):
        super().__init__("—")
        self.unit = unit
        self.color = QColor(color)
        self.title = title
        self.setAccessibleName(f"{title}  —")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(40)
        self.setMinimumWidth(104)

    def setText(self, value):
        if value != self.text():
            super().setText(value)
            self.setAccessibleName(f"{self.title}  {value}")

    def paintEvent(self, event):
        number = self.text().removesuffix(" " + self.unit)
        with QPainter(self) as painter:
            font = QFont(self.font())
            font.setPixelSize(15)
            painter.setFont(font)
            unit_x = self.width() - painter.fontMetrics().horizontalAdvance(self.unit)
            font.setWeight(QFont.Weight.DemiBold)
            for size in (30, 26, 22, 18):
                font.setPixelSize(size)
                metrics = QFontMetrics(font, self)
                x = unit_x - 6 - metrics.horizontalAdvance(number)
                if x >= 0:
                    break
            baseline = (self.height() + metrics.capHeight()) // 2
            painter.setPen(QColor(SECONDARY))
            painter.drawText(unit_x, baseline, self.unit)
            painter.setFont(font)
            painter.setPen(self.color)
            painter.drawText(x, baseline, number)




class _FanFeedback(QLabel):
    """Use only the free space in the footer, including for long feedback messages."""

    def __init__(self):
        super().__init__()
        self.setObjectName("fanFeedback")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)
        self.fade = QGraphicsOpacityEffect(self)
        self.fade.setOpacity(1)
        self.setGraphicsEffect(self.fade)
        self.motion = Transition(self, self.fade.setOpacity)
        self.hide()

    def set_message(self, message):
        self.setToolTip(message)
        self.setAccessibleName(message)
        self._fit_text()
        self.setVisible(bool(message))
        if message:
            self.motion.run(0.35, 1.0, FAST, ENTER)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_text()

    def _fit_text(self):
        text = " ".join(self.toolTip().splitlines())
        self.setText(self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, self.width()))


class _CaptionButton(QAbstractButton):
    """Client-side caption button. Qt dispatches a click only on release inside."""

    def __init__(self, action, name):
        super().__init__()
        self.action = action
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, event):
        p = QPainter(self)
        if self.underMouse() or self.isDown():
            hover, pressed = ("#c42b1c", "#a62519") if self.action == "close" else ("#30353d", "#252a31")
            p.fillRect(self.rect(), QColor(pressed if self.isDown() else hover))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        p.setPen(QPen(QColor("#f2f4f7"), 1.0))
        if self.action == "minimize":
            p.drawLine(-5, 0, 5, 0)
        elif self.action == "close":
            p.drawLine(-5, -5, 5, 5)
            p.drawLine(-5, 5, 5, -5)
        elif self.window().isMaximized():
            p.drawRect(-5, -3, 8, 8)
            p.drawPolyline([QPointF(-3, -3), QPointF(-3, -5), QPointF(5, -5),
                            QPointF(5, 3), QPointF(3, 3)])
        else:
            p.drawRect(-5, -5, 10, 10)
        p.end()


class _WindowsCaption:
    def __init__(self):
        user = ctypes.WinDLL("user32", use_last_error=True)
        self.in_send = user.InSendMessageEx
        self.in_send.argtypes = (ctypes.c_void_p,)
        self.in_send.restype = wintypes.DWORD
        self.dpi_for_window = user.GetDpiForWindow
        self.dpi_for_window.argtypes = (wintypes.HWND,)
        self.dpi_for_window.restype = wintypes.UINT
        self.system_metric = user.GetSystemMetricsForDpi
        self.system_metric.argtypes = (ctypes.c_int, wintypes.UINT)
        self.system_metric.restype = ctypes.c_int
        self.screen_to_client = user.ScreenToClient
        self.screen_to_client.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        self.screen_to_client.restype = wintypes.BOOL
        self.user = user
        user.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
        user.GetSystemMenu.argtypes = (wintypes.HWND, wintypes.BOOL)
        user.GetSystemMenu.restype = wintypes.HMENU
        user.EnableMenuItem.argtypes = (wintypes.HMENU, wintypes.UINT, wintypes.UINT)

    def enable_system_commands(self, hwnd):
        # Keep taskbar, keyboard and system-menu commands when Qt's overlay
        # buttons are omitted. These are Win32 styles, not Qt window flags.
        style = self.user.GetWindowLongW(hwnd, -16)  # GWL_STYLE
        boxes = 0x00030000  # WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        if style & boxes != boxes:
            self.user.SetWindowLongW(hwnd, -16, style | boxes)
        menu = self.user.GetSystemMenu(hwnd, False)
        if menu:
            self.user.EnableMenuItem(menu, 0xF060, 0)  # SC_CLOSE, MF_ENABLED

    def dimensions(self, hwnd, scale):
        dpi = self.dpi_for_window(hwnd) or round(96 * scale)
        border = self.system_metric(32, dpi) + self.system_metric(92, dpi)  # Size frame and padding.
        height = border + self.system_metric(4, dpi)  # Caption height above the border.
        # Preserve the previous button width at the current display's DPI.
        buttons = ceil(3 * int(height * 1.5) / scale)
        return ceil(height / scale), buttons, ceil(border / scale)

    def hit_position(self, message, scale):
        packed = message.lParam
        point = wintypes.POINT(ctypes.c_short(packed & 0xFFFF).value,
                              ctypes.c_short((packed >> 16) & 0xFFFF).value)
        if self.screen_to_client(message.hWnd, ctypes.byref(point)):
            return QPointF(point.x / scale, point.y / scale).toPoint()
        return None


def _chip_icon():
    pixmap = QPixmap(48, 48)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#edf0f2"), 1.3))
    painter.drawRoundedRect(QRectF(5.5, 5.5, 13, 13), 2, 2)
    painter.drawRoundedRect(QRectF(8.5, 8.5, 7, 7), 1, 1)
    for position in (8, 12, 16):
        painter.drawLine(position, 2, position, 5)
        painter.drawLine(position, 19, position, 22)
        painter.drawLine(2, position, 5, position)
        painter.drawLine(19, position, 22, position)
    painter.end()
    return pixmap


class _HistoryPlot(QWidget):
    def __init__(self, unit, parent=None):
        super().__init__(parent)
        self.unit = unit
        self.now = time.monotonic()
        self.wall_time = time.time()
        self._y_axis_cache = None
        self._trace = None
        self._hover_base = None
        self._hover_position = None
        self._hover = HoverReadout(self)
        self._hover.hide()
        self.setMouseTracking(True)
        self.setMinimumHeight(88)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def _set_time(self, now, wall_time):
        self._trace = None
        self._hover_base = None
        self.now = now
        self.wall_time = wall_time
        self._refresh_hover()
        self.update()

    def _plot_rect(self):
        height = self.height() - 35
        _, _, label_width = self._y_axis_labels(height)
        left = 8 + label_width
        return QRectF(left, 9, self.width() - left - 20, height)

    def mouseMoveEvent(self, event):
        previous = self._hover_position
        self._hover_position = event.position()
        if previous is None or previous.x() != self._hover_position.x() or (
                self._plot_rect().contains(previous) != self._plot_rect().contains(self._hover_position)):
            self._refresh_hover()
            self._repaint_guide(previous)
            self._repaint_guide(self._hover_position)
        super().mouseMoveEvent(event)

    def _repaint_guide(self, position):
        if position is not None:
            self.update(round(position.x()) - 2, 0, 5, self.height())

    def leaveEvent(self, event):
        self._repaint_guide(self._hover_position)
        self._hover_position = None
        self._hover_base = None
        self._hover.hide()
        super().leaveEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._hover_base = None
        if not self._hover.isHidden():
            self._hover.adjustSize()
        self._refresh_hover()

    def _refresh_hover(self):
        position = self._hover_position
        if position is None:
            self._hover.hide()
            return
        axis = self._plot_rect()
        if axis.width() < 30 or axis.height() < 25 or not axis.contains(position):
            self._hover.hide()
            return
        seconds_per_pixel = HISTORY_SECONDS / axis.width()
        target = self.now - HISTORY_SECONDS + (position.x() - axis.left()) * seconds_per_pixel
        text = self._hover_text(target, seconds_per_pixel / 2)
        if text is None:
            self._hover.hide()
            return
        if self._hover.text() != text:
            self._hover.setText(text)
            self._hover.adjustSize()
        x = axis.left() + 6 if position.x() > axis.center().x() else axis.right() - self._hover.width() - 6
        self._hover.move(max(0, min(int(x), self.width() - self._hover.width() - 2)), int(axis.top()) + 3)
        if self._hover.isHidden():
            self._hover.show()

    def _sample_time(self, at):
        return time.strftime("%H:%M:%S", time.localtime(self.wall_time - (self.now - at)))

    def paintEvent(self, _event):
        axis = self._plot_rect()
        if axis.width() < 30 or axis.height() < 25:
            return
        with QPainter(self) as painter:
            if self._hover_position is None:
                self._paint_plot(painter, axis)
                return
            # Keep a composite only for the plot under the pointer. Moving
            # across it now copies two thin strips instead of redrawing axes.
            ratio = self.devicePixelRatioF()
            if self._trace is None or self._hover_base is None or self._hover_base.devicePixelRatio() != ratio:
                self._hover_base = QPixmap(ceil(self.width() * ratio), ceil(self.height() * ratio))
                self._hover_base.setDevicePixelRatio(ratio)
                self._hover_base.fill(QColor(SURFACE))
                with QPainter(self._hover_base) as base:
                    self._paint_plot(base, axis)
            painter.drawPixmap(0, 0, self._hover_base)
            if not self._hover.isHidden():
                x = self._hover_position.x()
                painter.setPen(QPen(QColor("#acbac9"), 1, Qt.PenStyle.DashLine))
                painter.drawLine(QPointF(x, axis.top()), QPointF(x, axis.bottom()))

    def _paint_plot(self, painter, axis):
        font = QFont(self.font())
        font.setPixelSize(12)
        painter.setFont(font)
        self._draw_grid(painter, axis)
        # During a width transition only the time-to-pixel mapping changes.
        # Reuse the trace for that sample, keeping text and grid at native DPI.
        bounds = axis.adjusted(-4, -4, 4, 4)
        ratio = self.devicePixelRatioF()
        if self._trace is None or self._trace.devicePixelRatio() != ratio:
            self._trace = QPixmap(ceil(bounds.width() * ratio), ceil(bounds.height() * ratio))
            self._trace.setDevicePixelRatio(ratio)
            self._trace.fill(Qt.GlobalColor.transparent)
            with QPainter(self._trace) as layer:
                layer.setRenderHint(QPainter.RenderHint.Antialiasing)
                layer.translate(-bounds.topLeft())
                layer.setClipRect(axis.adjusted(-1, -1, 5, 1))
                self._draw_samples(layer, axis)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(bounds, self._trace, QRectF(self._trace.rect()))

    def _y_tick_count(self, height, maximum):
        target = min(12, max(2, int(height / 25)))
        divisors = [count for count in range(target, max(2, target // 2) - 1, -1)
                    if maximum % count == 0]
        for count in divisors:
            step = maximum / count
            if step / (10 ** floor(log10(step))) in (1, 2, 2.5, 5):
                return count
        if divisors:
            return divisors[0]
        return 10 if target >= 10 else min(5, target)

    def _y_axis_labels(self, height):
        maximum = self.maximum
        font = QFont(self.font())
        key = (height, maximum, font.key())
        if self._y_axis_cache is None or self._y_axis_cache[0] != key:
            intervals = self._y_tick_count(height, maximum)
            captions = [(f"{maximum * tick / intervals:.1f}".rstrip("0").rstrip(".") if maximum / intervals < 50 else str(round(maximum * tick / intervals))) for tick in range(intervals + 1)]
            font.setPixelSize(12)
            metrics = QFontMetrics(font)
            label_width = max(30, max(metrics.horizontalAdvance(caption) for caption in captions))
            self._y_axis_cache = (key, (captions, font, label_width))
        return self._y_axis_cache[1]

    def _draw_grid(self, painter, axis):
        middle = Qt.AlignmentFlag.AlignCenter
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        captions, font, label_width = self._y_axis_labels(axis.height())
        intervals = len(captions) - 1
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setFont(font)
        text = QColor(SECONDARY)
        for tick, caption in enumerate(captions):
            y = axis.bottom() - tick / intervals * axis.height()
            painter.setPen(QPen(QColor("#343a43" if tick else "#56606c"), 1))
            painter.drawLine(QPointF(axis.left(), y), QPointF(axis.right(), y))
            painter.setPen(text)
            painter.drawText(QRectF(0, y - 9, label_width, 18), right, caption)

        intervals = 10 if axis.width() >= 440 else 5 if axis.width() >= 220 else 2
        guide = QPen(QColor("#383f49"), 1)
        guide.setDashPattern([2, 4])
        for tick in range(intervals + 1):
            fraction = tick / intervals
            x = axis.left() + fraction * axis.width()
            painter.setPen(guide)
            painter.drawLine(QPointF(x, axis.top()), QPointF(x, axis.bottom()))
            timestamp = self.wall_time - HISTORY_SECONDS * (1 - fraction)
            caption = time.strftime("%H:%M", time.localtime(timestamp))
            painter.setPen(text)
            painter.drawText(QRectF(x - 20, axis.bottom() + 5, 40, 18), middle, caption)
        painter.restore()


class HistoryChart(_HistoryPlot):
    def __init__(self, field, unit, maximum, color, parent=None):
        super().__init__(unit, parent)
        self.field = field
        self.color = QColor(color)
        self._manual_maximum = maximum
        self._automatic_maximum = False
        self._peak = None
        self._segments = []
        self._tail = None

    @property
    def maximum(self):
        if self._automatic_maximum and self._peak is not None:
            return self._peak * 1.2 if self._peak else 1
        return self._manual_maximum

    def set_scale(self, maximum: int, automatic: bool):
        self._trace = None
        self._manual_maximum = maximum
        self._automatic_maximum = automatic
        self.update()

    def set_history(self, samples, now, wall_time):
        start = now - HISTORY_SECONDS
        # Worker snapshots share immutable sample dictionaries. Only append
        # when continuity is known; new sources and skipped frames rebuild.
        if (self._tail is not None and len(samples) >= 2 and samples[-2] is self._tail
                and self.now <= now and start <= samples[-1]["at"] <= now):
            self._append_sample(samples[-1], max(start, samples[0]["at"]))
            self._tail = samples[-1]
            self._set_time(now, wall_time)
            return
        self._tail = samples[-1] if samples and samples[-1]["at"] <= now else None
        self._segments = []
        self._peak = None
        previous_interval = 1.0
        points = []
        for sample in samples:
            at = sample["at"]
            if not start <= at <= now:
                continue
            value = _number(sample.get(self.field))
            interval = (_number(sample.get("interval_ms")) or 1000) / 1000
            valid = value is not None and value >= 0
            if points and (
                not valid or at - points[-1][0] > 2.5 * max(previous_interval, interval)
            ):
                self._segments.append(points)
                points = []
            if valid:
                points.append((at, value))
                previous_interval = interval
                self._peak = max(self._peak, value) if self._peak is not None else value
        if points:
            self._segments.append(points)
        self._set_time(now, wall_time)

    def _append_sample(self, sample, start):
        expired_peak = False
        while self._segments and self._segments[0][0][0] < start:
            first = self._segments[0]
            _, value = first.pop(0)
            expired_peak |= value == self._peak
            if not first:
                self._segments.pop(0)
        if expired_peak:
            self._peak = max((v for segment in self._segments for _, v in segment), default=None)
        value = _number(sample.get(self.field))
        if value is None or value < 0:
            return
        gap = sample["at"] - self._tail["at"]
        interval_ms = max(_number(entry.get("interval_ms")) or 1000 for entry in (self._tail, sample))
        allowance = 2.5 * interval_ms / 1000
        if not self._segments or self._segments[-1][-1][0] != self._tail["at"] or gap > allowance:
            self._segments.append([])
        self._segments[-1].append((sample["at"], value))
        self._peak = max(self._peak, value) if self._peak is not None else value

    def _nearest_sample(self, target, tolerance):
        closest = None
        distance = float("inf")
        for points in self._segments:
            # A half pixel still hits the rendered point at either end of the segment.
            if not points[0][0] - tolerance <= target <= points[-1][0] + tolerance:
                continue
            index = bisect_left(points, (target,))
            for point in points[max(0, index - 1):index + 1]:
                offset = abs(point[0] - target)
                if offset < distance:
                    closest, distance = point, offset
        return closest

    def _hover_text(self, target, tolerance):
        sample = self._nearest_sample(target, tolerance)
        if sample is not None:
            at, value = sample
            return f"{self._sample_time(at)}  {value:.1f} {self.unit}"

    def _draw_samples(self, painter, axis):
        strong = QColor(self.color)
        strong.setAlpha(75)
        weak = QColor(self.color)
        weak.setAlpha(5)
        fill = QLinearGradient(axis.topLeft(), axis.bottomLeft())
        fill.setColorAt(0, strong)
        fill.setColorAt(1, weak)
        self._draw_series(painter, axis, self.now, self.maximum, fill=fill)

    def _draw_series(self, painter, axis, now, maximum, *, fill=None, style=Qt.PenStyle.SolidLine):
        draw_series(painter, axis, self._segments, self.color, now, maximum, fill=fill, style=style)


class ComparisonChart(_HistoryPlot):
    def __init__(self, cpu_chart: HistoryChart, gpu_chart: HistoryChart, parent=None):
        super().__init__(cpu_chart.unit, parent)
        self.cpu_chart = cpu_chart
        self.gpu_chart = gpu_chart

    @property
    def maximum(self):
        return max(self.cpu_chart.maximum, self.gpu_chart.maximum)

    def set_history(self, samples, now, wall_time):
        # Both source charts already processed this batch.
        self._set_time(now, wall_time)

    def _hover_text(self, target, tolerance):
        cpu = self.cpu_chart._nearest_sample(target, tolerance)
        gpu = self.gpu_chart._nearest_sample(target, tolerance)
        samples = [sample for sample in (cpu, gpu) if sample is not None]
        if not samples:
            return None
        at, _ = min(samples, key=lambda sample: abs(sample[0] - target))
        cpu_value = f"{cpu[1]:.1f} {self.unit}" if cpu is not None and cpu[0] == at else "—"
        gpu_value = f"{gpu[1]:.1f} {self.unit}" if gpu is not None and gpu[0] == at else "—"
        return f"{self._sample_time(at)}\nCPU  {cpu_value}    GPU  {gpu_value}"

    def _draw_samples(self, painter, axis):
        maximum = self.maximum
        self.cpu_chart._draw_series(painter, axis, self.now, maximum)
        self.gpu_chart._draw_series(painter, axis, self.now, maximum, style=Qt.PenStyle.DashLine)


class DashboardWindow(QMainWindow):
    policy_requested = Signal(str, dict)
    apply_requested = Signal(int)
    restore_requested = Signal()
    exit_requested = Signal()
    settings_requested = Signal()
    controls_toggled = Signal(bool)

    def __init__(self, *, device_name="GPU"):
        super().__init__()
        self._connection = "starting"
        self._finish_close = False
        self._exit_sent = False
        self._close_trace = CloseTrace()
        self._before_minimize = Qt.WindowState.WindowNoState
        self._edit_snapshot = None
        self._replace_on_digit = False
        self._layout_state = None
        self._pending_frame = None
        self._metric_widgets = []
        self._chart_visibility = {}
        self._display_mode = "separate_fans"
        self.setWindowTitle("Laptop Thermal Panel")
        self._native_caption = _WindowsCaption() if QApplication.platformName() == "windows" else None
        self._caption_buttons_width = 134
        self._resize_border = 8
        if self._native_caption:
            # Qt 6.11's expanded caption can invoke close() during hit testing
            # and composites a white hover block. Keep only its title and icon.
            self.setWindowFlags(
                Qt.WindowType.Window | Qt.WindowType.CustomizeWindowHint | Qt.WindowType.WindowTitleHint
                | Qt.WindowType.WindowSystemMenuHint
                | Qt.WindowType.ExpandedClientAreaHint | Qt.WindowType.NoTitleBarBackgroundHint
            )
            self.setAttribute(Qt.WidgetAttribute.WA_ContentsMarginsRespectsSafeArea, False)
        icon = _chip_icon()
        self.setWindowIcon(QIcon(icon))
        self.setMinimumSize(590, 440)
        self.resize(1270, 780)
        font = QFont()
        font.setFamilies(["Segoe UI", "Microsoft YaHei UI"])
        font.setPixelSize(14)
        self.setFont(font)
        self.setPalette(dark_palette())
        self.setStyleSheet(STYLE)

        central = QWidget(self)
        central.setObjectName("dashboard")
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._header(device_name, icon))
        content = QHBoxLayout()
        content.setSpacing(0)
        charts = QWidget()
        self._chart_grid = QGridLayout(charts)
        self._chart_grid.setContentsMargins(0, 0, 0, 0)
        self._chart_grid.setSpacing(0)
        metrics = (
            ("CPU 温度（ACPI）", "cpu_temperature_c", "°C", 100, CPU_COLOR),
            ("GPU 温度", "gpu_temperature_c", "°C", 100, GPU_COLOR),
            ("CPU 功耗（APU）", "cpu_power_w", "W", 80, CPU_COLOR),
            ("GPU 功耗", "gpu_power_w", "W", 140, GPU_COLOR),
        )
        for metric in metrics:
            self._metric_widgets.append(self._new_metric(*metric))
        cpu_temp, gpu_temp, cpu_power, gpu_power = (chart for _, _, chart in self._metric_widgets)
        self._comparison_widgets = [
            self._new_comparison("温度", cpu_temp, gpu_temp),
            self._new_comparison("功耗", cpu_power, gpu_power),
        ]
        self._fan_widgets = [
            self._new_metric("CPU 风扇", "cpu_fan_rpm", "RPM", 5000, CPU_COLOR),
            self._new_metric("GPU 风扇", "gpu_fan_rpm", "RPM", 5000, GPU_COLOR),
        ]
        for card, _, _ in self._metric_widgets + self._comparison_widgets + self._fan_widgets:
            card.setParent(charts)
        self._chart_scroll = self._scrollable(charts)
        content.addWidget(self._chart_scroll, 1)
        self._empty = _label("未显示图表，请在设置中选择监控指标。", "muted")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setWordWrap(True)
        content.addWidget(self._empty, 1)
        self._sidebar_scroll = self._sidebar()
        self._inspector = Reveal(self._sidebar_scroll, horizontal=True)
        content.addWidget(self._inspector)
        outer.addLayout(content, 1)
        outer.addWidget(self._footer())
        self._arrange(self.width())
        self.set_connection("starting")
        QApplication.instance().installEventFilter(self)

    def _header(self, device_name, icon):
        frame = QFrame(self)
        self._titlebar_frame = frame
        frame.setObjectName("windowHeader")
        frame.setFixedHeight(40)
        outer = QHBoxLayout(frame)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._titlebar_layout = QHBoxLayout()
        outer.addLayout(self._titlebar_layout, 1)
        header = self._titlebar_layout
        header.setSpacing(6)
        self._titlebar_prefix = ()
        if self._native_caption:
            self._add_caption_controls(outer)
            self.windowTitleChanged.connect(self._update_caption_spacing)
        else:
            header.setContentsMargins(12, 0, 12, 0)
            chip = _label()
            chip.setPixmap(QIcon(icon).pixmap(16, 16))
            header.addWidget(chip)
            title = _label(self.windowTitle(), "brand")
            self.windowTitleChanged.connect(title.setText)
            self.windowTitleChanged.connect(self._fit_caption_device)
            header.addWidget(title)
            self._titlebar_prefix = (chip, title)
        self._device_divider = QFrame()
        self._device_divider.setObjectName("deviceDivider")
        self._device_divider.setFixedSize(1, 14)
        header.addWidget(self._device_divider)
        self._device = _label(device_name, "device")
        header.addWidget(self._device)
        header.addStretch()
        self._sidebar_description = "展开功率控制"
        self._sidebar_toggle = CommandButton(self._sidebar_description)
        self._sidebar_toggle.setObjectName("sidebarToggle")
        self._sidebar_toggle.setCheckable(True)
        self._sidebar_toggle.toggled.connect(self._toggle_sidebar)
        header.addWidget(self._sidebar_toggle)
        self._settings = CommandButton("设置")
        self._settings.setObjectName("settings")
        self._settings.setToolTip("监控设置")
        self._settings.setAccessibleName("监控设置")
        self._settings.clicked.connect(self.settings_requested)
        header.addWidget(self._settings)
        self._titlebar_buttons = (self._sidebar_toggle, self._settings)
        for button, symbol in zip(self._titlebar_buttons, ("power", "settings")):
            button.setIcon(command_icon(symbol))
            button.setIconSize(QSize(16, 16))
            button.setFixedHeight(26)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sidebar_toggle.setAccessibleName(self._sidebar_description)
        self._sidebar_toggle.setToolTip(self._sidebar_description)
        if self._native_caption:
            self._update_caption_spacing()
        return frame

    def _add_caption_controls(self, layout):
        self._caption_controls = QWidget()
        self._caption_controls.setFixedWidth(self._caption_buttons_width)
        buttons = QHBoxLayout(self._caption_controls)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(0)
        self._minimize = _CaptionButton("minimize", "最小化")
        self._maximize = _CaptionButton("maximize", "最大化")
        self._close_button = _CaptionButton("close", "关闭")
        self._minimize.clicked.connect(self.showMinimized)
        self._maximize.clicked.connect(self._toggle_maximized)
        self._close_button.clicked.connect(self._caption_close)
        for button in (self._minimize, self._maximize, self._close_button):
            buttons.addWidget(button, 1)
        layout.addWidget(self._caption_controls)

    def _toggle_maximized(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _caption_close(self):
        self._close_trace.record("caption_close_click")
        self.close()

    def _update_caption_spacing(self):
        font = QFont(QApplication.font())
        font.setPointSize(9)
        title_width = QFontMetrics(font, self._titlebar_frame).horizontalAdvance(self.windowTitle())
        reserve = 0 if self._native_caption else self._caption_buttons_width
        self._titlebar_layout.setContentsMargins(48 + title_width, 0, reserve + 12, 0)
        self._fit_caption_device()

    def _fit_caption_device(self):
        margins = self._titlebar_layout.contentsMargins()
        spacing = self._titlebar_layout.spacing()
        prefix = sum(item.sizeHint().width() + spacing for item in self._titlebar_prefix)
        available = self.width() - margins.left() - margins.right() - prefix
        if self._native_caption:
            available -= self._caption_buttons_width
        power = "控制面板"
        if not self._sidebar_toggle.isChecked() and self._connection == "disconnected":
            power = self._sidebar_description
        # Leave room for the native caption and a draggable gap at narrow widths.
        short_power = "离线" if self._connection == "disconnected" else "面板"
        for texts in ((power, "设置"), (short_power, "设置"), ("", "")):
            controls = 2 * spacing + sum(16 + b.iconSize().width() +
                         (b.fontMetrics().horizontalAdvance(t) + 6 if t else 0)
                         for b, t in zip(self._titlebar_buttons, texts))
            if available >= controls + 24:
                break
        icons_only = not any(texts)
        for button, text in zip(self._titlebar_buttons, texts):
            if icons_only != bool(button.styleSheet()):
                button.setStyleSheet("QPushButton { padding: 0 3px; }" if icons_only else "")
            if button.text() != text:
                button.setText(text)
        device = self._device.sizeHint().width() + self._device_divider.width()
        show_device = available >= controls + device + 3 * spacing + 40
        self._device.setVisible(show_device)
        self._device_divider.setVisible(show_device)

    def _sync_titlebar(self):
        self._native_caption.enable_system_commands(int(self.winId()))
        height, self._caption_buttons_width, self._resize_border = self._native_caption.dimensions(
            int(self.winId()), self.devicePixelRatioF()
        )
        self._titlebar_frame.setFixedHeight(max(32, height))
        self._caption_controls.setFixedWidth(self._caption_buttons_width)
        self._update_caption_spacing()

    def showEvent(self, event):
        super().showEvent(event)
        if self._native_caption:
            self._sync_titlebar()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() != QEvent.Type.WindowStateChange:
            return
        if hasattr(self, "_maximize"):
            name = "还原" if self.isMaximized() else "最大化"
            self._maximize.setToolTip(name)
            self._maximize.setAccessibleName(name)
            self._maximize.update()
        old = event.oldState()
        if self.isMinimized():
            if not old & Qt.WindowState.WindowMinimized:
                self._before_minimize = old & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen)
            return
        if old & Qt.WindowState.WindowMinimized:
            # Direct ShowWindow calls can bypass SC_RESTORE. Resolve the state
            # synchronously, before Qt can present or update the smaller frame.
            mode, self._before_minimize = self._before_minimize, Qt.WindowState.WindowNoState
            if not self._exit_sent and self.isVisible() and not self.isFullScreen():
                if mode & Qt.WindowState.WindowFullScreen:
                    self.showFullScreen()
                elif mode & Qt.WindowState.WindowMaximized and not self.isMaximized():
                    self.showMaximized()
        if not self._exit_sent and self._pending_frame is not None:
            self.update_telemetry(*self._pending_frame)

    def event(self, event):
        handled = super().event(event)
        if (event.type() == QEvent.Type.DevicePixelRatioChange
                and getattr(self, "_native_caption", None) and hasattr(self, "_titlebar_frame")):
            self._sync_titlebar()
        return handled

    def nativeEvent(self, event_type, message):
        if event_type == b"windows_generic_MSG" and getattr(self, "_native_caption", None):
            native = wintypes.MSG.from_address(int(message))
            if (native.message == WM_SYSCOMMAND and native.wParam & 0xFFF0 == SC_RESTORE
                    and not self._exit_sent and self.isMinimized()
                    and self._before_minimize == Qt.WindowState.WindowMaximized):
                # Restore directly to the requested size even when Windows lost
                # the maximize flag. A subsequent explicit restore passes through.
                self.showMaximized()
                return True, 0
            if native.message in (WM_SYSCOMMAND, WM_CLOSE, WM_NCLBUTTONDOWN, WM_SYSKEYDOWN,
                                   WM_QUERYENDSESSION, WM_ENDSESSION):
                self._close_trace.observe(native.message, native.wParam, native.lParam,
                                          bool(self._native_caption.in_send(None)))
            if native.message == WM_NCHITTEST and hasattr(self, "_titlebar_buttons"):
                point = self._native_caption.hit_position(native, self.devicePixelRatioF())
                if point is not None and self._titlebar_frame.geometry().contains(point):
                    local = self._titlebar_frame.mapFrom(self, point)
                    if self._caption_controls.geometry().contains(local):
                        if self.isMaximized() or min(point.y(), self.width() - 1 - point.x()) >= self._resize_border:
                            return True, HTCLIENT
                        return super().nativeEvent(event_type, message)
                    if any(button.geometry().contains(local) for button in self._titlebar_buttons):
                        return True, HTCLIENT
                    away_from_border = self.isMaximized() or min(point.x(), point.y()) >= self._resize_border
                    if away_from_border and point.x() < self.width() - self._caption_buttons_width:
                        return True, HTCAPTION
        return super().nativeEvent(event_type, message)

    @staticmethod
    def _scrollable(widget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(widget)
        scroll.viewport().setAutoFillBackground(False)
        widget.setAutoFillBackground(False)
        return scroll

    @staticmethod
    def _new_metric(title, field, unit, maximum, color):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 6, 8, 7)
        layout.setSpacing(2)
        header = QHBoxLayout()
        header.setContentsMargins(5, 0, 8, 0)
        header.setSpacing(7)
        symbol = _label()
        symbol.setPixmap(glyph(unit, color, 20))
        header.addWidget(symbol)
        name, _, source = title.partition("（")
        heading = _label(name, "sectionTitle")
        heading.setStyleSheet(f"color: {color};")
        header.addWidget(heading)
        if source:
            header.addWidget(_label(source.rstrip("）"), "source"))
        value = _LiveReading(title, unit, color)
        header.addWidget(value, 1)
        chart = HistoryChart(field, unit, maximum, color)
        chart.setAccessibleName(f"{title}历史")
        layout.addLayout(header)
        layout.addWidget(chart, 1)
        return card, value, chart

    @staticmethod
    def _new_comparison(title, cpu_chart, gpu_chart):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 6, 8, 7)
        layout.setSpacing(2)
        header = QHBoxLayout()
        header.setContentsMargins(5, 0, 8, 0)
        header.setSpacing(10)
        heading = _label(title, "sectionTitle")
        heading.setFixedHeight(40)
        header.addWidget(heading)
        header.addStretch()
        readings = []
        for device, color, source in (("CPU", CPU_COLOR, cpu_chart), ("GPU", GPU_COLOR, gpu_chart)):
            label = _label(f"{device}  —")
            label.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {color};")
            header.addWidget(label)
            readings.append((device, source.field, label))
        layout.addLayout(header)
        chart = ComparisonChart(cpu_chart, gpu_chart)
        chart.setAccessibleName(f"CPU 和 GPU {title}叠图")
        layout.addWidget(chart, 1)
        return card, readings, chart

    def _sidebar(self):
        self.panel = Inspector()
        self.panel.command.connect(self._dispatch)
        gpu = self.panel.gpu
        self._controls_toggle = gpu.disclose
        self._controls_toggle.toggled.connect(self.controls_toggled)
        self._controls = gpu.options
        self._disclosure = gpu.reveal
        self._editor = gpu.editor
        self._choices = gpu.presets
        self._apply = self.panel.apply
        return self.panel

    def _dispatch(self, section, data):
        if self._connection != "ready":
            return
        self._edit_snapshot = None
        self.set_connection("busy", "正在应用设置…")
        if section == "gpu" and (data.get("restore") or data.get("mode") == "auto"):
            self.restore_requested.emit()
        elif section == "gpu" and data["mode"] == "power":
            self.apply_requested.emit(data["value"])
        else:
            self.policy_requested.emit(section, data)

    def _toggle_sidebar(self, expanded):
        if expanded and self._display_mode != "separate":
            self.set_controls_expanded(True)
        self._update_sidebar_button()
        self._arrange(self.width(), force=True, animate=True)

    def _update_sidebar_button(self):
        if self._sidebar_toggle.isChecked():
            text = "收起右栏"
        else:
            status = {"disconnected": " · 未连接"}.get(self._connection, "")
            text = "展开控制面板" + status
        self._sidebar_description = text
        self._sidebar_toggle.setToolTip(text)
        self._sidebar_toggle.setAccessibleName(text)
        self._fit_caption_device()

    def set_controls_expanded(self, expanded):
        self._controls_toggle.setChecked(expanded)

    def _footer(self):
        bar = QFrame()
        bar.setObjectName("statusBar")
        bar.setFixedHeight(38)
        footer = QHBoxLayout(bar)
        footer.setContentsMargins(0, 0, 0, 0)
        self._fan_feedback = _FanFeedback()
        self._readings = FooterReadings(self._fan_feedback)
        self._cpu_util, self._gpu_util, self._gpu_clock = self._readings.fields[:3]
        self._refresh_label = self._readings.refresh
        footer.addWidget(self._readings)
        self._fan_feedback_timer = QTimer(self)
        self._fan_feedback_timer.setSingleShot(True)
        self._fan_feedback_timer.timeout.connect(lambda: self._readings.show_feedback(""))
        return bar

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_sidebar_scroll"):
            width = event.size().width()
            self._fit_caption_device()
            self._arrange(width)

    def configure_charts(self, axes, refresh_ms, visibility, display_mode):
        self._chart_visibility = dict(visibility)
        if self._display_mode != display_mode:
            self._display_mode = display_mode
            with QSignalBlocker(self._sidebar_toggle):
                self._sidebar_toggle.setChecked(display_mode == "separate")
            self._update_sidebar_button()
        self._readings.interval = refresh_ms
        self._readings.render_readings()
        for _, _, chart in self._metric_widgets + self._fan_widgets:
            chart.set_scale(*axes[chart.field])
        for _, _, chart in self._comparison_widgets:
            chart._trace = None
            chart.update()
        self._arrange(self.width(), force=True)

    def _arrange(self, width, *, force=False, animate=False):
        sidebar_visible = self._sidebar_toggle.isChecked()
        sidebar_width = 302 if width < 915 else 350 if width < 1410 else 382
        plot_width = width - (sidebar_width if sidebar_visible else 0)
        columns = 1
        if self._display_mode == "separate_fans" and plot_width >= 900:
            columns = 3
        elif plot_width >= 560:
            columns = 2
        layout_state = (columns, sidebar_visible, sidebar_width)
        if self._layout_state == layout_state and not force:
            return
        self._layout_state = layout_state
        self._sidebar_scroll.setFixedWidth(sidebar_width)
        self._inspector.set_open(sidebar_visible, animate=animate)

        metrics = self._metric_widgets + self._fan_widgets
        visible_cards = []
        overlay = self._display_mode == "overlay_fans"
        if columns == 3:
            # Keep each device on its own row in the six-chart view.
            for index in (0, 2, 4, 1, 3, 5):
                card, _, chart = metrics[index]
                if self._chart_visibility.get(chart.field, True):
                    visible_cards.append(card)
        else:
            pair_count = 2 if self._display_mode == "separate" else 3
            for pair in range(pair_count):
                subset = [card for card, _, chart in metrics[2 * pair:2 * pair + 2]
                          if self._chart_visibility.get(chart.field, True)]
                if overlay and pair < 2 and len(subset) == 2:
                    subset = [self._comparison_widgets[pair][0]]
                visible_cards.extend(subset)
        for card, _, _ in metrics + self._comparison_widgets:
            self._chart_grid.removeWidget(card)
            if card not in visible_cards:
                card.hide()
        self._chart_scroll.setVisible(bool(visible_cards))
        self._empty.setVisible(not visible_cards)
        columns = min(columns, len(visible_cards))
        for column in range(3):
            self._chart_grid.setColumnStretch(column, int(column < columns))
        for index, card in enumerate(visible_cards):
            row, column = divmod(index, columns)
            self._chart_grid.addWidget(card, row, column)
            card.show()
        for row in range(6):
            self._chart_grid.setRowStretch(row, int(row * columns < len(visible_cards)))

    def set_connection(self, state: str, message: str = ""):
        if self._exit_sent and state != "closing":
            return
        self._connection = state
        self._update_sidebar_button()
        self._settings.setEnabled(state != "closing")
        detail = message or {
            "starting": "正在连接控制器…",
            "busy": "正在应用设置…",
            "disconnected": "暂时无法读取遥测。",
            "closing": "正在还原设置…",
        }.get(state, "")
        self.panel.set_connection(state, detail)
        if state in ("terminal", "disconnected"):
            self._sidebar_toggle.setChecked(True)

    def show_message(self, text: str, error: bool = False):
        self.panel.message(text, error)

    def update_telemetry(self, status: dict, sensors: dict, samples: Sequence[dict]):
        # The controller owns the sample history. While minimized,
        # retain just its latest snapshot and skip all per-chart processing.
        if self.isMinimized():
            self._pending_frame = (status, sensors, samples)
            return
        self._pending_frame = None
        now = time.monotonic()
        wall_time = time.time()
        current = samples[-1] if samples and now - samples[-1]["at"] <= 3 else {}
        for _, label, chart in self._metric_widgets:
            label.setText(_reading(current.get(chart.field), chart.unit, 1))
            chart.set_history(samples, now, wall_time)
        fan_note = str(sensors.get("fan_note") or "")
        for _, label, chart in self._fan_widgets:
            label.setText(_reading(current.get(chart.field), chart.unit))
            label.setToolTip(fan_note)
            chart.set_history(samples, now, wall_time)
        for _, readings, chart in self._comparison_widgets:
            for device, field, label in readings:
                label.setText(f"{device}  {_reading(current.get(field), chart.unit, 1)}")
            chart.set_history(samples, now, wall_time)

        self.panel.update_readings(status, sensors, current)
        self._readings.update_data(status, sensors, current.get("gpu_temperature_c"))
        if status.get("device_name"):
            self._device.setText(str(status["device_name"]))
            self._fit_caption_device()

    def _start_editing(self):
        if self._edit_snapshot is None:
            self._edit_snapshot = (self.panel.gpu.mode, self._editor.text(), "gpu" in self.panel.dirty)
        self._sidebar_toggle.setChecked(True)
        self.panel.select_page("gpu")
        self.set_controls_expanded(True)
        self.panel.gpu.choose("power", edit=False)

    def _cancel_editing(self):
        if self._edit_snapshot is None:
            return False
        mode, text, dirty = self._edit_snapshot
        self._edit_snapshot = None
        self._editor.setText(text)
        self.panel.gpu.choose(mode, edit=False)
        if not dirty:
            self.panel.dirty.discard("gpu")
        self.panel._refresh_notice()
        self._editor.selectAll()
        return True

    def eventFilter(self, watched, event):
        if not isinstance(watched, QWidget) or watched.window() is not self:
            return False
        if QApplication.activeWindow() is not self or self._connection == "closing":
            return False
        event_type = event.type()
        if event_type == QEvent.Type.FocusIn and watched is self._editor:
            self._replace_on_digit = True
        if event_type != QEvent.Type.KeyPress or self._connection == "busy":
            return False
        if event.key() == Qt.Key.Key_Escape:
            if watched is self._editor and self._cancel_editing():
                return True
            if self.panel.section in self.panel.dirty:
                self.panel.revert_draft()
                return True
        if isinstance(watched, (QAbstractSpinBox, QComboBox)) or (
                isinstance(watched, QLineEdit) and watched is not self._editor):
            return False
        if self._sidebar_toggle.isChecked() and (self.panel.section != "gpu" or
                self.panel.gpu.mode in ("temperature", "clock")):
            return False
        modifiers = event.modifiers()
        reserved = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
        if modifiers & reserved:
            return False
        value = event.text()
        key = event.key()
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_9 and modifiers & Qt.KeyboardModifier.KeypadModifier:
            value = str(key - Qt.Key.Key_0)
        if len(value) == 1 and value in "0123456789":
            replace = watched is not self._editor or self._replace_on_digit or self._edit_snapshot is None
            self._start_editing()
            if watched is not self._editor:
                self._editor.setFocus(Qt.FocusReason.ShortcutFocusReason)
                self.panel.scrolls["gpu"].ensureWidgetVisible(self._editor, 0, 12)
            if replace:
                self._editor.selectAll()
            self._editor.insert(value)
            self._replace_on_digit = False
            return True
        if watched is self._editor:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.panel.submit()
                return True
            if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
                self._start_editing()
        return False

    def closeEvent(self, event):
        if self._finish_close:
            QApplication.instance().removeEventFilter(self)
            event.accept()
            return
        event.ignore()
        if not self._exit_sent:
            self._exit_sent = True
            self._close_trace.request(event.spontaneous(), self.isActiveWindow(), self.isMinimized(),
                                      self._connection)
            self.set_connection("closing")
            self.exit_requested.emit()

    def finish_exit(self):
        self._finish_close = True
        self.close()
