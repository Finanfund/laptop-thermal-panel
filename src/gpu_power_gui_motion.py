"""Short, interruptible Qt transitions. Hardware and sampling never wait on them."""
import ctypes
from ctypes import wintypes
import sys

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSignalBlocker, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QPushButton, QWidget


NORMAL, FAST, BRIEF = 250, 167, 83


def motion_enabled():
    if sys.platform != "win32":
        return True
    enabled = wintypes.BOOL()
    # SPI_GETCLIENTAREAANIMATION. Query on demand so a Windows preference change
    # also applies to the next interaction in an already-running panel.
    return bool(ctypes.windll.user32.SystemParametersInfoW(
        0x1042, 0, ctypes.byref(enabled), 0) and enabled.value)


def _curve(x1, y1, x2, y2):
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1, 1))
    return curve


ENTER = _curve(0, 0, 0.2, 1)
EXIT = _curve(0.4, 0, 1, 1)
MOVE = _curve(0.2, 0, 0, 1)


class Transition(QVariantAnimation):
    """Retarget in place, including a reversal before the previous end frame."""

    def __init__(self, owner, draw):
        super().__init__(owner)
        self.draw = draw
        self.setStartValue(0.0)
        self.setEndValue(1.0)
        self.valueChanged.connect(self._frame)

    def _frame(self, t):
        self.draw(self.origin + (self.target - self.origin) * t)

    def run(self, origin, target, duration=FAST, curve=MOVE):
        self.stop()
        self.origin, self.target = origin, target
        owner = self.parent()
        if (not duration or origin == target or not owner.isVisible()
                or owner.window().isMinimized() or not motion_enabled()):
            self.draw(target)
            return
        with QSignalBlocker(self):
            self.setDuration(duration)
            self.setEasingCurve(curve)
            self.setCurrentTime(0)
        self.draw(origin)
        self.start()


class Reveal(QWidget):
    """Clip a full-sized child instead of squeezing its text during disclosure."""

    def __init__(self, child, *, horizontal=False):
        super().__init__()
        self.child = child
        self.horizontal = horizontal
        self.amount = 0.0
        self.motion = Transition(self, self._place)
        child.setParent(self)
        self.hide()

    def set_open(self, opened, *, animate=True):
        if opened:
            self.show()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not opened)
        duration = NORMAL if opened else FAST
        distance = abs(float(opened) - self.amount)
        self.motion.run(self.amount, float(opened),
                        max(BRIEF, round(duration * distance)) if animate else 0,
                        ENTER if opened else EXIT)

    def _place(self, amount):
        self.amount = amount
        if self.horizontal:
            self.setFixedWidth(round(self.child.width() * amount))
        else:
            height = self.child.sizeHint().height()
            self.child.resize(self.width(), height)
            self.setFixedHeight(round(height * amount))
        if not amount and not self.motion.target:
            self.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.horizontal:
            self.child.resize(self.child.width(), self.height())
        else:
            self.child.resize(self.width(), self.child.sizeHint().height())


class CommandButton(QPushButton):
    """Fade the pointer highlight without repolishing or relaying out a toolbar."""

    def __init__(self, text):
        super().__init__(text)
        self.highlight = 0.0
        self.hover = Transition(self, self._tint)

    def _tint(self, value):
        self.highlight = value
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.hover.run(self.highlight, 1.0, BRIEF, ENTER)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hover.run(self.highlight, 0.0, FAST, ENTER)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.highlight and self.isEnabled() and not self.isDown():
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 255, 255, round(23 * self.highlight)))
                painter.drawRoundedRect(QRectF(self.rect()), 4, 4)


class SelectionPanel(QFrame):
    """Run a single selection surface beneath the real, keyboard-accessible radios."""

    def __init__(self):
        super().__init__()
        self.current = None
        self.position = None
        self.motion = Transition(self, self._slide)

    def select(self, row):
        if row is self.current:
            return
        first = self.current is None
        self.previous = self.position if self.position is not None else QRectF(
            row.geometry() if first else self.current.geometry())
        self.current = row
        self.motion.run(0.0, 1.0, 0 if first else FAST)

    def _slide(self, amount):
        if amount == 1:
            self.position = None
        else:
            dest = QRectF(self.current.geometry())
            self.position = QRectF(self.previous.topLeft() * (1 - amount) + dest.topLeft() * amount,
                                   self.previous.size() * (1 - amount) + dest.size() * amount)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.current is not None:
            rect = self.position if self.position is not None else QRectF(self.current.geometry())
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#263c52"))
                painter.drawRoundedRect(rect, 5, 5)
