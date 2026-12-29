"""Settings dialog for the LocalAI GPU power dashboard."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from gpu_power_gui_theme import Choice, INPUT_STYLE, dark_palette
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QSpinBox, QVBoxLayout,
)


REFRESH_INTERVALS = (500, 1000, 2000, 5000)
DEFAULT_REFRESH_MS = 1000
DISPLAY_MODES = ("separate", "separate_fans", "overlay_fans")
DEFAULT_DISPLAY_MODE = "separate_fans"
_DISPLAY_MODE_LABELS = {
    "separate": "分图",
    "separate_fans": "分图 + 风扇",
    "overlay_fans": "叠放 + 风扇",
}
AXIS_DEFAULTS = {
    "cpu_temperature_c": 100,
    "gpu_temperature_c": 100,
    "cpu_power_w": 80,
    "gpu_power_w": 140,
    "cpu_fan_rpm": 5000,
    "gpu_fan_rpm": 5000,
}
_AXIS_LABELS = {
    "cpu_temperature_c": ("CPU 温度", "°C"),
    "gpu_temperature_c": ("GPU 温度", "°C"),
    "cpu_power_w": ("CPU 功率", "W"),
    "gpu_power_w": ("GPU 功率", "W"),
    "cpu_fan_rpm": ("CPU 风扇", "RPM"),
    "gpu_fan_rpm": ("GPU 风扇", "RPM"),
}


class SettingsDialog(QDialog):
    def __init__(
        self, parent, axes: dict[str, tuple[int, bool]], refresh_ms: int,
        visibility: dict[str, bool], display_mode: str = DEFAULT_DISPLAY_MODE,
    ):
        super().__init__(parent)
        self.setWindowTitle("监控设置")
        self.setModal(True)
        font = QFont()
        font.setFamilies(["Segoe UI", "Microsoft YaHei UI"])
        font.setPixelSize(14)
        self.setFont(font)
        self._axis_inputs: dict[str, tuple[QSpinBox, QCheckBox]] = {}
        self._visibility_inputs: dict[str, QCheckBox] = {}

        self.setPalette(dark_palette())
        self.setStyleSheet(INPUT_STYLE + """
            QDialog { background: #181b20; }
            QLabel[secondary="true"] { color: #a4adba; font-size: 13px; }
            QFrame[rule="true"] { background: #343a43; }
            QPushButton {
                background: #21252b; border: 1px solid #414954;
                border-radius: 5px; min-width: 82px; min-height: 30px;
            }
            QPushButton:hover { background: #343a43; }
            QPushButton:focus { border-color: #80bfff; }
            QPushButton#save { background: #80bfff; color: #102235; border-color: #80bfff; }
            QPushButton#save:hover { background: #9bceff; }
            QPushButton#save:focus { border-color: #f1f4f8; }
            QPushButton:pressed, QPushButton#save:pressed { background: #649dd6; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        self._display_mode = QComboBox(self)
        self._display_mode.setAccessibleName("图表布局")
        for mode in DISPLAY_MODES:
            self._display_mode.addItem(_DISPLAY_MODE_LABELS[mode], mode)
        if display_mode not in DISPLAY_MODES:
            display_mode = DEFAULT_DISPLAY_MODE
        self._display_mode.setCurrentIndex(self._display_mode.findData(display_mode))

        self._refresh = QComboBox(self)
        self._refresh.setAccessibleName("刷新间隔")
        for interval in REFRESH_INTERVALS:
            self._refresh.addItem(f"{interval / 1000:g} 秒", interval)
        if refresh_ms not in REFRESH_INTERVALS:
            refresh_ms = DEFAULT_REFRESH_MS
        self._refresh.setCurrentIndex(self._refresh.findData(refresh_ms))

        options = QHBoxLayout()
        options.setSpacing(10)
        for combo in (self._display_mode, self._refresh):
            label = QLabel(combo.accessibleName(), self)
            label.setBuddy(combo)
            options.addWidget(label)
            options.addWidget(combo, 1)
            if combo is self._display_mode:
                options.addSpacing(12)
        layout.addLayout(options)

        table = QGridLayout()
        table.setHorizontalSpacing(18)
        table.setVerticalSpacing(6)
        table.setColumnMinimumWidth(0, 105)
        table.setColumnMinimumWidth(1, 152)
        table.setColumnStretch(1, 1)
        for column, title in enumerate(("监控指标", "纵轴上限", "自适应", "显示")):
            header = QLabel(title, self)
            header.setProperty("secondary", True)
            if column >= 2:
                header.setMinimumWidth(54)
                header.setAlignment(Qt.AlignCenter)
            table.addWidget(header, 0, column)

        for row, (field, default) in enumerate(AXIS_DEFAULTS.items(), 1):
            name, unit = _AXIS_LABELS[field]
            maximum, adaptive = axes.get(field, (default, False))
            fixed = QSpinBox(self)
            fixed.setAccessibleName(f"{name}固定上限")
            fixed.setRange(1, 9999)
            fixed.setSuffix(f" {unit}")
            fixed.setValue(maximum)
            fixed.setEnabled(not adaptive)

            automatic = Choice(parent=self)
            automatic.setAccessibleName(f"{name}自适应")
            automatic.setChecked(adaptive)
            automatic.toggled.connect(fixed.setDisabled)
            visible = Choice(parent=self)
            visible.setAccessibleName(f"显示{name}图")
            visible.setChecked(visibility.get(field, True))
            name_label = QLabel(name, self)
            name_label.setBuddy(fixed)
            table.addWidget(name_label, row, 0)
            table.addWidget(fixed, row, 1)
            table.addWidget(automatic, row, 2, Qt.AlignCenter)
            table.addWidget(visible, row, 3, Qt.AlignCenter)
            self._axis_inputs[field] = (fixed, automatic)
            self._visibility_inputs[field] = visible

        rule = QFrame(self)
        rule.setProperty("rule", True)
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        layout.addLayout(table)
        hint = QLabel("自适应时，纵轴上限取记录峰值的 120%。", self)
        hint.setProperty("secondary", True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setObjectName("save")
        save.setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[dict[str, tuple[int, bool]], int, dict[str, bool], str]:
        """Return chart axes, refresh interval, visibility, and layout."""
        axes = {
            field: (fixed.value(), automatic.isChecked())
            for field, (fixed, automatic) in self._axis_inputs.items()
        }
        visibility = {field: checkbox.isChecked() for field, checkbox in self._visibility_inputs.items()}
        return axes, self._refresh.currentData(), visibility, self._display_mode.currentData()
