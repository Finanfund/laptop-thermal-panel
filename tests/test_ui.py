"""Offline UI workflow and original telemetry view. No desktop events, no native GPU."""
import os,sys,unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
try:
    from PySide6.QtWidgets import QApplication,QDialogButtonBox
    from PySide6.QtCore import QEvent,QCoreApplication
    from app import Desktop,Demo
except ImportError:
    QApplication=None

@unittest.skipUnless(QApplication,"Install requirements.txt to run the Qt cases.")
class UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication(["test-thermal-panel"])
    def setUp(self):
        self.d=Desktop(Demo());self.w=self.d.win;self.w.resize(1256,740);self.w.show()
        if not self.w._sidebar_toggle.isChecked():self.w._sidebar_toggle.click()
        self.app.processEvents()
        self.p=self.w.panel
    def tearDown(self):self.d.close();self.app.processEvents()
    def test_confirm_then_restore(self):
        self.assertTrue(self.d.demo);self.assertGreaterEqual(len(self.d.points),600)
        self.assertEqual(self.p.gpu.mode,"auto")
        self.p.gpu.rows["power"].click();self.p.gpu.presets.button(50).click()
        self.assertFalse(self.d.gov.owned);self.p.apply.click()
        self.assertTrue(self.d.gov.owned);self.assertEqual(self.d.gov.policy.value,50)
        self.p.restore.click();self.assertFalse(self.d.gov.owned);self.assertEqual(self.p.gpu.mode,"auto")
    def test_memory_explorer_only(self):
        self.p.tabs["memory"].click();self.assertFalse(self.p.apply.isVisible())
        self.p.memory_box.setCurrentIndex(self.p.memory_box.findData(7001))
        self.assertFalse(self.p.mem_slider.isEnabled());self.assertEqual(self.p.mem_value.text(),"7001 MHz")
        self.p.memory_box.setCurrentIndex(self.p.memory_box.findData(8001))
        self.p.mem_slider.setValue(5);self.assertEqual(self.p.mem_value.text(),"7251 MHz")
        self.d.tick(force=True);self.assertEqual(self.d.src.mem,7251);self.assertFalse(self.d.gov.owned)
    def test_layout_save(self):
        self.w._settings.click();d=self.d.dialog;self.assertIsNotNone(d)
        combo=d._display_mode;combo.setCurrentIndex(combo.findData("separate_fans"))
        d.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        self.app.processEvents();self.assertEqual(self.d.layout,"separate_fans");self.assertIsNone(self.d.dialog)

    def test_titlebar_close_finishes_after_close_event(self):
        self.assertTrue(self.w.isVisible());self.w.close()
        self.app.processEvents();self.app.processEvents()
        self.assertFalse(self.w.isVisible());self.assertTrue(self.d.closing)
