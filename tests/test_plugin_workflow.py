"""桌面插件完整参数收集和空候选分流，使用真实Qt异步任务与模拟业务响应。"""
import os,json,unittest
from pathlib import Path
from unittest.mock import patch,Mock
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication,QDialog
from PySide6.QtTest import QTest
from desktop import ForensicWindow,configure_application,PluginArgsDialog

class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);configure_application(cls.app)
    def setUp(self):
        self.initial=patch.object(ForensicWindow,'initialize',lambda self:None);self.initial.start();self.w=ForensicWindow();self.w.cid='synthetic';self.w.actor='qa';self.w.token='qa'
        m=json.loads((Path(__file__).resolve().parents[1]/'plugins/media_transcribe/manifest.json').read_text(encoding='utf8'));m.update(enabled=True,settings={},settings_schema=[]);self.w.fill_plugins([m]);self.errors=[]
        self.w.fail=lambda error:(self.errors.append(str(error)),self.w.finish('failed'))
    def tearDown(self):self.w.close();self.app.processEvents();self.initial.stop()
    def run_action(self,items):
        calls=[]
        def api(path,body=None):
            calls.append((path,body))
            if path.endswith('/list_media'):return dict(task_id='scan')
            if path=='tasks/scan':return dict(status='completed',result=dict(items=items,scanned=260,count=len(items),reason='全部扫描完成，没有匹配文件' if not items else '全部扫描完成'))
            if path.endswith('/transcribe'):return dict(task_id='ocr')
            if path=='tasks/ocr':return dict(status='completed',result=dict(added=[dict(status='ok',source='/z.png',segments=1,preview='识别出的中文正文')],skipped=[]))
            raise AssertionError(path)
        self.w.api=Mock(side_effect=api);self.w.run_plugin(dict(id='transcribe',label='OCR'))
        for _ in range(150):
            QTest.qWait(20)
            if not self.w.busy:break
        self.assertFalse(self.w.busy);self.assertFalse(self.errors,self.errors);return calls
    def test_normal_candidates_submit_once_without_second_dialog(self):
        def accept(dialog):dialog.fields['inodes'][1][0][0].setChecked(True);return QDialog.DialogCode.Accepted
        with patch.object(PluginArgsDialog,'exec',accept),patch('desktop.QMessageBox.question',side_effect=AssertionError('不应重复确认')):
            calls=self.run_action([dict(inode='263',path='/z.png',size=12)])
        submitted=[b for p,b in calls if p.endswith('/transcribe')];self.assertEqual(submitted,[dict(inodes=['263'])]);self.assertIn('识别出的中文正文',self.w.plugin_output.toPlainText())
    def test_empty_candidates_explain_instead_of_blank_picker(self):
        with patch.object(PluginArgsDialog,'exec',side_effect=AssertionError('不应弹出空表单')):
            calls=self.run_action([])
        self.assertFalse(any(p.endswith('/transcribe') for p,b in calls));self.assertIn('全部扫描完成，没有匹配文件',self.w.plugin_output.toPlainText())
    def test_large_picker_stays_lightweight_and_validates_batch(self):
        from desktop import PLUGIN_ACTION_INPUTS
        from PySide6.QtWidgets import QWidget
        rows=[dict(path='/image%05d.png'%i,inode=str(i)) for i in range(7850)]
        dialog=PluginArgsDialog('large',PLUGIN_ACTION_INPUTS[('media_transcribe','transcribe')],rows)
        self.assertLess(len(dialog.findChildren(QWidget)),100);checks=dialog.fields['inodes'][1];checks[-1][0].setChecked(True);self.assertEqual(dialog.collect()['inodes'],['7849'])
        for item,_ in checks[:50]:item.setChecked(True)
        dialog.validate_and_accept();self.assertIn('最多选择50项',dialog.error.text());dialog.close()
    def select_ai(self):
        m=json.loads((Path(__file__).resolve().parents[1]/'plugins/ai_assistant/manifest.json').read_text(encoding='utf8'))
        m.update(enabled=True,settings={f['id']:f.get('default','') for f in m['settings']},settings_schema=m['settings'])
        self.w.fill_plugins([m]);return m
    def test_deepseek_preset_and_masked_key(self):
        self.select_ai();self.w.plugin_fields['api_key'].setText('test-only-secret')
        self.w.set_deepseek_defaults()
        self.assertEqual(self.w.plugin_fields['base_url'].text(),'https://api.deepseek.com')
        self.assertEqual(self.w.plugin_fields['model'].text(),'deepseek-flash')
        self.assertEqual(self.w.plugin_fields['api_key'].text(),'test-only-secret')
        self.assertEqual(self.w.plugin_fields['api_key'].echoMode(),self.w.plugin_fields['api_key'].EchoMode.Password)
        self.assertEqual(len(self.w.plugin_action_buttons),11)
        self.assertTrue({'read_tool_result','media_capabilities','analyze_media','software_help'}<=set(self.w.plugin_tool_boxes))
        self.w.ai_prompt_presets.setCurrentIndex(2);self.assertIn('来源编号',self.w.plugin_prompt.toPlainText())
    def test_ai_answer_keeps_citations_and_is_not_overwritten(self):
        self.select_ai();self.w.plugin_prompt.setPlainText('请核查材料')
        result=dict(claims=[dict(text='仅合成文字',category='observation',evidence_ids=['E01'])],references=[dict(id='E01',source='/README.TXT',locator='第1行',excerpt='测试正文',method='正文')],next_steps=['核对原件'],usage={})
        self.w.api=Mock(side_effect=lambda path,body=None:dict(task_id='answer') if path.endswith('/evidence_qa') else dict(status='completed',result=result))
        with patch('desktop.QMessageBox.question',return_value=__import__('desktop').QMessageBox.StandardButton.Yes):
            self.w.run_plugin(dict(id='evidence_qa',label='证据问答',consent=True,prompt=True))
            for _ in range(150):
                QTest.qWait(20)
                if not self.w.busy:break
        self.assertFalse(self.w.busy);self.assertFalse(self.errors,self.errors)
        self.assertIn('/README.TXT',self.w.ai_results.sources.toPlainText());self.assertIn('材料观察',self.w.plugin_output.toPlainText())

class EngineCompatibilityTests(unittest.TestCase):
    def test_old_backend_is_not_reused_after_upgrade(self):
        import desktop
        old=dict(application='ForensicTool-V2',version='2.4.0')
        with patch('desktop._engine_metadata',return_value=old),patch('desktop.subprocess.Popen') as start:
            self.assertFalse(desktop._engine_healthy(desktop.APP_VERSION))
            with self.assertRaisesRegex(RuntimeError,'旧版取证引擎2.4.0'):desktop.engine_ready()
            start.assert_not_called()
