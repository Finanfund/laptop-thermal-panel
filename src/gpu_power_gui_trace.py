"""Rasterize dashboard sample traces on the transparent history layer."""

from math import ceil

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

from gpu_power_gui_theme import SURFACE

HISTORY_SECONDS = 600
_WIDTH = 1.65


def _fill(painter, points, bottom, fill):
    # Only the stroke exposes the upper boundary. Matching pixel boundaries
    # between strips keep the translucent gradient seamless.
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for i in range(0, len(points) - 1, 24):
        part = points[i:i + 25]
        area = QPainterPath()
        area.moveTo(*part[0])
        for x, y in part[1:]:
            area.lineTo(x, y)
        area.lineTo(part[-1][0], bottom)
        area.lineTo(part[0][0], bottom)
        painter.fillPath(area, fill)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)


def draw_series(painter, axis, segments, color, now, maximum, *, fill=None, style=Qt.PenStyle.SolidLine):
    if not segments:
        return
    start = now - HISTORY_SECONDS
    left, bottom = axis.left(), axis.bottom()
    sx, sy = axis.width() / HISTORY_SECONDS, axis.height() / maximum
    ratio = painter.device().devicePixelRatioF()
    # Qt can rasterize a one-device-pixel stroke directly, avoiding expensive
    # polygon joins on long, noisy traces. Offset copies approximate the round
    # stroke while retaining every vertex and the phase across each segment.
    pen = QPen(color, 0, style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    if style == Qt.PenStyle.DashLine:
        pen.setDashPattern([4 * _WIDTH * ratio, 2 * _WIDTH * ratio])
    painter.setPen(pen)
    radius = (_WIDTH - 1 / ratio) / 2
    # At high scale factors a single pair of offsets would leave gaps.
    steps = max(1, ceil(radius * ratio))
    for segment in segments:
        points = [(left + (at - start) * sx, bottom - value * sy) for at, value in segment]
        if len(points) == 1:
            if segment[0][1] <= maximum:
                painter.save()
                painter.setPen(QPen(color, _WIDTH, style, Qt.PenCapStyle.RoundCap))
                painter.drawPoint(QPointF(*points[0]))
                painter.restore()
            continue
        if fill is not None:
            _fill(painter, points, bottom, fill)
        path = QPainterPath()
        path.moveTo(*points[0])
        for x, y in points[1:]:
            path.lineTo(x, y)
        painter.drawPath(path)
        for step in range(1, steps + 1):
            offset = radius * step / steps
            for r in (offset, -offset):
                painter.drawPath(path.translated(r, 0))
                painter.drawPath(path.translated(0, r))

    at, value = segments[-1][-1]
    if now - at <= 3 and value <= maximum:
        end = QPointF(axis.right() - (now - at) * sx, bottom - value * sy)
        painter.save()
        painter.setClipping(False)
        painter.setPen(QPen(QColor(SURFACE), 1))
        painter.setBrush(color)
        painter.drawEllipse(end, 3.6, 3.6)
        painter.restore()
