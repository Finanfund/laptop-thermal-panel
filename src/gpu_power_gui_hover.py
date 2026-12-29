"""Compact, plain-text history readout for the power dashboard."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QLabel

from gpu_power_gui_theme import SECONDARY, TEXT


class HoverReadout(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._caption = QFont("Segoe UI")
        self._caption.setPixelSize(13)
        self._caption.setWeight(QFont.Weight.DemiBold)
        self._number = QFont(self._caption)
        self._number.setPixelSize(26)
        self._small = QFontMetrics(self._caption, self)
        self._large = QFontMetrics(self._number, self)
        self._rows = []

    def setText(self, text):
        super().setText(text)
        chart = self.parentWidget()
        self._time = text[:8]
        self._rows = []
        if not text:
            return
        if "\n" in text:
            cpu, gpu = text.split("\n", 1)[1].removeprefix("CPU  ").split("    GPU  ")
            self._rows = [("CPU", cpu, chart.cpu_chart.color), ("GPU", gpu, chart.gpu_chart.color)]
        else:
            self._rows = [("", text[8:].strip(), chart.color)]

    def sizeHint(self):
        if not self._rows:
            return QSize()
        widths = [self._large.horizontalAdvance(value.split()[0]) for _, value, _ in self._rows]
        unit_width = self._small.horizontalAdvance(self.parentWidget().unit) + 4
        width = sum(widths) + len(widths) * unit_width + 20
        if len(widths) == 2:
            width = max(164, width + 20)
        return QSize(min(self.parentWidget().width() - 12, max(90, width)), 62)

    def paintEvent(self, event):
        if not self._rows:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor("#546479"))
        painter.setBrush(QColor("#10151d"))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 9, 9)
        painter.setFont(self._caption)
        painter.setPen(QColor(TEXT))
        painter.drawText((self.width() - self._small.horizontalAdvance(self._time)) // 2, 19, self._time)
        paired = len(self._rows) == 2
        if paired:
            painter.setPen(QColor("#394452"))
            painter.drawLine(self.width() // 2, 27, self.width() // 2, 53)
        column = self.width() // len(self._rows)
        for index, (label, value, color) in enumerate(self._rows):
            if label:
                painter.setPen(color)
                painter.setFont(self._caption)
                x = 10 if index == 0 else self.width() - 10 - self._small.horizontalAdvance(label)
                painter.drawText(x, 19, label)
            number, _, unit = value.partition(" ")
            unit_width = self._small.horizontalAdvance(unit) + 4 if unit else 0
            width = self._large.horizontalAdvance(number)
            available = column - 16 - unit_width
            shown_width = min(width, available)
            left = index * column + (column - shown_width - unit_width) // 2
            painter.save()
            painter.translate(left, 50)
            painter.setPen(color if unit else QColor(SECONDARY))
            painter.setFont(self._number)
            if width > available:
                painter.scale(available / width, 1)
            painter.drawText(0, 0, number)
            painter.restore()
            if unit:
                painter.setFont(self._caption)
                painter.setPen(QColor(TEXT))
                painter.drawText(left + shown_width + 4, 50, unit)
