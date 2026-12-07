"""托盘关窗、恢复及任务保护；不访问真实取证引擎。"""
import os,sys,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
from PySide6.QtWidgets import QApplication,QSystemTrayIcon
from desktop import ForensicWindow,configure_application
from desktop_tray import install_tray

class TrayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);configure_application(cls.app)
    def setUp(self):
        with patch.object(ForensicWindow,'initialize',lambda self:None):self.w=ForensicWindow()
        self.w.startup_complete=True
        with patch.object(QSystemTrayIcon,'isSystemTrayAvailable',return_value=True):self.tray=install_tray(self.w,BASE/'data')
        self.w.show();self.app.processEvents()
    def tearDown(self):
        self.tray.hide();self.w._explicit_quit=True;self.w.busy=False;self.w.software_assistant.running=False
        with patch('desktop.shutdown_engine'):self.w.close()
        self.app.setQuitOnLastWindowClosed(True);self.app.processEvents()
    def test_close_hides_without_stopping_engine(self):
        with patch('desktop.shutdown_engine') as stop,patch.object(self.tray,'showMessage'):
            self.w.close();self.app.processEvents();self.assertFalse(self.w.isVisible());self.assertTrue(self.tray.isVisible());stop.assert_not_called()
        self.w.tray_restore();self.app.processEvents();self.assertTrue(self.w.isVisible())
    def test_busy_task_can_hide_but_cannot_quit(self):
        self.w.busy=True
        with patch.object(self.tray,'showMessage'):self.w.close()
        self.assertFalse(self.w.isVisible())
        with patch('desktop_tray.QMessageBox.information') as message:self.w.tray_quit();message.assert_called_once()
        self.assertTrue(self.w.isVisible());self.assertFalse(getattr(self.w,'_explicit_quit',False))
    def test_ai_task_also_blocks_quit(self):
        self.w.software_assistant.running=True
        with patch('desktop_tray.QMessageBox.information') as message:self.w.tray_quit();message.assert_called_once()
        self.assertTrue(self.tray.isVisible())
    def test_no_tray_platform_keeps_normal_close(self):
        with patch.object(QSystemTrayIcon,'isSystemTrayAvailable',return_value=False):self.assertIsNone(install_tray(self.w,BASE/'data'))

if __name__=='__main__':unittest.main()
