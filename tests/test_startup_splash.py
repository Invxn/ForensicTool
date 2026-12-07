"""启动页由真实初始化完成信号控制；隔离测试不启动取证引擎或访问真实案件。"""
import os,sys,time,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from startup_splash import StartupSplash
from desktop import ForensicWindow,configure_application

class SplashTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([]);configure_application(cls.app)
    def setUp(self):
        with patch.object(ForensicWindow,'initialize',lambda self:None):self.w=ForensicWindow()
        self.w.startup_gate=True;self.s=StartupSplash('2.11.0');self.s.show()
        self.w.startup_stage.connect(self.s.set_stage);self.w.startup_failed.connect(self.s.failed)
        self.w.startup_ready.connect(lambda:(self.w.show(),self.s.close()))
    def tearDown(self):
        self.w.busy=False;self.w.software_assistant.shutdown();self.w.hide();self.s.close();self.w.deleteLater();self.app.processEvents()
    def wait(self,predicate):
        end=time.monotonic()+5
        while not predicate():
            QTest.qWait(20)
            if time.monotonic()>end:raise AssertionError('启动状态未按预期变化')
    def test_only_reveal_after_engine_and_catalog_ready(self):
        def api(path,body=None):return []
        self.w.api=api
        with patch('desktop.engine_ready',return_value={'test-token':'student'}):
            self.w.initialize();self.assertFalse(self.w.isVisible());self.wait(lambda:self.w.startup_complete)
        self.assertTrue(self.w.isVisible());self.assertFalse(self.s.isVisible())
    def test_pending_file_job_prevents_early_reveal(self):
        self.w._startup_catalog_loaded=True;self.w.busy=True;self.w.check_startup_ready()
        self.assertFalse(self.w.startup_complete);self.assertFalse(self.w.isVisible())
        self.w.busy=False;self.w.check_startup_ready();self.assertTrue(self.w.startup_complete)
    def test_failure_stays_on_splash_and_can_retry(self):
        with patch('desktop.engine_ready',side_effect=RuntimeError('本地引擎不可用')):
            self.w.initialize();self.wait(lambda:self.s.error)
        self.assertFalse(self.w.isVisible());self.assertTrue(self.s.retry_button.isVisible());self.assertIn('不可用',self.s.detail.text())
        self.w.api=lambda *a,**k:[]
        with patch('desktop.engine_ready',return_value={'test-token':'student'}):self.w.initialize();self.wait(lambda:self.w.startup_complete)
        self.assertTrue(self.w.isVisible())
    def test_failed_initial_file_load_cannot_reveal_on_later_signal(self):
        self.w._startup_catalog_loaded=True
        self.w.fail('初始文件读取失败')
        self.w.check_startup_ready()
        self.assertFalse(self.w.startup_complete);self.assertFalse(self.w.isVisible());self.assertTrue(self.s.error)
    def test_animation_and_stage_text(self):
        first=self.s.grab().toImage();QTest.qWait(120);second=self.s.grab().toImage();self.assertNotEqual(first,second)
        self.s.set_stage('读取插件');self.assertIn('读取插件',self.s.caption.text());self.assertFalse(self.s.error)

if __name__=='__main__':unittest.main()
