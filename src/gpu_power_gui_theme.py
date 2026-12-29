"""Desktop monitor colors, command glyphs and Qt widget styling."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QCheckBox


CPU_COLOR = "#ffb470"
GPU_COLOR = "#75bcff"
TEXT = "#f1f4f8"
SECONDARY = "#a7b1bf"
SURFACE = "#181b20"

# A common 24-unit stroke grid keeps metric markers and title-bar commands legible at 125–200%.
_GLYPHS = {
    "°C": '<path d="M9 13.4V5a3 3 0 0 1 6 0v8.4a5 5 0 1 1-6 0Z M12 9v8"/>'
          '<circle cx="12" cy="17.4" r="1.4" fill="currentColor"/>',
    "W": '<path d="M14.2 2 4 13.5h6.7L9.8 22 20 10.5h-6.7Z"/>',
    "RPM": '<circle cx="12" cy="12" r="2.1"/>' + "".join(
        f'<path transform="rotate({angle} 12 12)" d="M10.5 10.5C7 6.5 9 2 13.4 2c3.9 0 5.5 3 2.5 4.8'
        'C14.5 7.5 13.5 8.8 13 10.1"/>' for angle in (0, 120, 240)),
    "power": '<path d="M3 6h10m4 0h4M3 18h4m4 0h10M3 12h5m4 0h9"/>'
             '<circle cx="15" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="9" cy="18" r="2"/>',
    "restart": '<path d="M4 4v5h5M4.4 9a8.2 8.2 0 1 1-.2 5"/>',
    "settings": '<circle cx="12" cy="12" r="3.3"/>'
                '<path d="m10 2-.6 2.4-2 .9L5 4.2 2.8 8l2 1.7v4.6l-2 1.7L5 19.8l2.4-1.1 2 .9L10 22h4'
                'l.6-2.4 2-.9 2.4 1.1 2.2-3.8-2-1.7V9.7l2-1.7L19 4.2l-2.4 1.1-2-.9L14 2Z"/>',
    "down": '<path d="m5 9 7 7 7-7"/>',
    "right": '<path d="m9 5 7 7-7 7"/>',
}


def glyph(name, color=TEXT, size=16):
    """Supply oversampled pixmaps for fractional Windows display scaling."""
    paths = _GLYPHS[name].replace("currentColor", color)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'
           f'{paths}</svg>')
    image = QPixmap(size * 3, size * 3)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        QSvgRenderer(svg.encode("ascii")).render(painter)
    image.setDevicePixelRatio(3)
    return image


def command_icon(name):
    icon = QIcon(glyph(name))
    icon.addPixmap(glyph(name, "#7d8795"), QIcon.Mode.Disabled)
    return icon


def dark_palette():
    palette = QPalette()
    for role, color in (
        (QPalette.Window, SURFACE), (QPalette.Base, "#181c22"),
        (QPalette.AlternateBase, "#232931"), (QPalette.Button, "#282e36"),
        (QPalette.ToolTipBase, "#272d36"), (QPalette.ToolTipText, TEXT),
        (QPalette.Text, TEXT), (QPalette.ButtonText, TEXT), (QPalette.WindowText, TEXT),
        (QPalette.Light, "#48505c"), (QPalette.Midlight, "#393f49"),
        (QPalette.Mid, "#333943"), (QPalette.Dark, "#161a1e"),
        (QPalette.Highlight, "#305679"), (QPalette.HighlightedText, TEXT),
        (QPalette.PlaceholderText, SECONDARY),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.ButtonText, QPalette.Text):
        palette.setColor(QPalette.Disabled, role, QColor("#96a1af"))
    return palette


class Choice(QCheckBox):
    def __init__(self, title='', parent=None):
        super().__init__(title, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(24)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(0, (self.height() - 17) / 2)
            checked = self.isChecked()
            painter.setPen(QPen(QColor("#8dccff" if checked or self.hasFocus() or self.underMouse()
                                      else "#8895a4"), 1.3))
            painter.setBrush(QColor("#82c4ff" if checked else "#1c2026"))
            painter.drawRoundedRect(QRectF(1, 1, 15, 15), 3, 3)
            if checked:
                painter.setPen(QPen(QColor("#102235"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawLine(4, 9, 7, 12)
                painter.drawLine(7, 12, 13, 5)


INPUT_STYLE = """
QSpinBox, QComboBox { min-height: 30px; font-size: 14px; background: #181c22;
    color: #edf1f7; selection-background-color: #326290; }
QSpinBox:disabled, QComboBox:disabled { color: #909baa; background: #20242a; }
QComboBox { padding-left: 8px; }
QComboBox:focus, QSpinBox:focus { selection-background-color: #345774; }
QComboBox QAbstractItemView { background: #272c33; color: #edf1f7; selection-background-color: #315578; }
QLineEdit#customPower { min-height: 27px; font-size: 15px; padding: 1px 5px; }
QCheckBox { color: #edf1f7; font-size: 14px; spacing: 8px; }
QCheckBox::indicator { width: 17px; height: 17px; background: transparent; }
QSpinBox QLineEdit { background: transparent; color: #edf1f7; }
QSpinBox:disabled QLineEdit { color: #909baa; }
QComboBox QAbstractItemView::item { min-height: 28px; padding: 0 8px; }
QComboBox QAbstractItemView::item:selected { background: #315578; color: #edf1f7; }
QToolTip { background: #272d36; color: #edf1f7; border: 1px solid #4e5866; padding: 4px; }
"""


STYLE = INPUT_STYLE + """
QMessageBox { background: #181b20; color: #edf1f7; }
QWidget#dashboard, QFrame#card { background: #181b20; color: #f1f4f8; }
QFrame#card { border: 0; border-right: 1px solid #343a43; border-bottom: 1px solid #343a43; }
QFrame#windowHeader { background: #14171c; border-bottom: 1px solid #383e47; }
QFrame#statusBar { background: #14171c; }
QLabel { color: #f1f4f8; background: transparent; }
QLabel#device, QLabel#muted, QLabel#hint, QLabel#footer { color: #a7b1bf; font-size: 13px; }
QLabel#brand { font-size: 14px; font-weight: 600; }
QLabel#sectionTitle { font-size: 16px; font-weight: 600; }
QLabel#source { font-size: 12px; color: #a7b1bf; }
QLabel#readingValue { font-weight: 600; }
QLabel#readingName { color: #c5cdd7; }
QWidget#inspector { background: #21252b; }
QFrame#divider { background: #3a414b; max-height: 1px; min-height: 1px; }
QFrame#deviceDivider { background: #464e58; max-width: 1px; }
QRadioButton, QPushButton, QLineEdit { color: #f1f4f8; }
QRadioButton { spacing: 10px; }
QRadioButton#presetRow, QFrame#customRow {
    border: 1px solid transparent; border-radius: 5px; background: transparent;
}
QRadioButton#presetRow { padding: 0 10px; }
QRadioButton#presetRow:hover { background: #2c323a; }
QRadioButton#presetRow:checked { background: transparent; }
QRadioButton#presetRow:focus, QPushButton:focus, QLineEdit:focus { border: 1px solid #80bfff; }
QRadioButton::indicator {
    width: 14px; height: 14px; background: transparent; border: 1px solid #bac4cf; border-radius: 8px;
}
QRadioButton::indicator:checked { border: 1px solid #80bfff; background: qradialgradient(
    cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0.41 #142135, stop:0.49 #80bfff); }
QPushButton { background: #2b3038; border: 1px solid #444c57; border-radius: 5px; padding: 5px 8px; }
QPushButton:pressed { background: #242a31; }
QPushButton#powerControlsToggle {
    background: transparent; border: 1px solid transparent; text-align: left;
    padding-left: 2px; font-size: 16px; font-weight: 600;
}
QPushButton#powerControlsToggle:focus { border-color: #80bfff; }
QPushButton#apply { color: #102235; background: #80bfff; border-color: #80bfff; font-size: 15px; font-weight: 600; }
QPushButton#apply:pressed { background: #649dd6; }
QPushButton#apply:focus { border-color: #f1f4f8; }
QPushButton#step { border-radius: 4px; font-size: 16px; padding: 0; }
QPushButton:disabled, QPushButton#apply:disabled { color: #98a2af; background: #292e35; border-color: #383e47; }
QFrame#windowHeader QPushButton { background: transparent; border: 1px solid transparent;
    border-radius: 4px; font-size: 13px; padding: 0 7px; }
QFrame#windowHeader QPushButton:checked { background: #263c52; border-color: #45607b; }
QFrame#windowHeader QPushButton:pressed { background: #222b34; }
QFrame#windowHeader QPushButton:disabled { color: #858d99; background: transparent; }
QFrame#windowHeader QPushButton#fanBoost[active="true"] { background: #24513e; border-color: #468568; }
QFrame#windowHeader QPushButton#fanBoost[active="true"]:disabled { color: #b5c7bc; }
QFrame#windowHeader QPushButton:focus, QFrame#windowHeader QPushButton#fanBoost:focus { border-color: #80bfff; }
QLabel#fanFeedback, QLabel#feedback { color: #a6d3ff; font-size: 13px; }
QLabel#fanFeedback[error="true"], QLabel#feedback[error="true"] { color: #ffad9c; }
QLineEdit#customPower { background: #181b20; border: 1px solid #525d69; border-radius: 4px; padding: 2px; }
QLineEdit#customPower:focus { border-color: #80bfff; }
QLabel#connection { color: #ffca76; }
QScrollArea { background: transparent; border: 0; }
QScrollBar:vertical { background: #1b1f24; width: 8px; margin: 0; }
QScrollBar::handle:vertical { background: #525b67; border-radius: 3px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""
