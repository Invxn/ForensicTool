"""配置入口、卡片交互和正式界面文案回归。"""
import json,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import test_plugin_navigation as navigation
BASE=Path(__file__).resolve().parents[1]

class RedesignTests(unittest.TestCase):
    setUpClass=navigation.NavigationTests.__dict__['setUpClass']
    setUp=navigation.NavigationTests.setUp;tearDown=navigation.NavigationTests.tearDown
    def test_configuration_opens_from_management_without_navigation(self):
        from ai_workbench import defaults,PROMPTS,PERMISSIONS,LESSONS,GUARD,QA_FORMAT,REPORT_FORMAT
        data=defaults();data.update(default_prompts=PROMPTS,permission_labels=PERMISSIONS,lessons=LESSONS,protocols=dict(guard=GUARD,qa=QA_FORMAT,report=REPORT_FORMAT))
        self.w.api=lambda path,body=None:data;self.w.open_plugin('ai_assistant');self.w.open_ai_settings()
        end=time.monotonic()+4
        while time.monotonic()<end:
            self.app.processEvents();time.sleep(.02)
            if self.w.ai_settings.data and not self.w.busy:break
        self.assertIs(self.w.stackedWidget.currentWidget(),self.w.plugins_page)
        self.assertEqual(self.w.stackedWidget.indexOf(self.w.ai_settings_page),-1)
        self.assertTrue(self.w.ai_settings_page.isVisible());self.w.ai_settings_page.close()
    def test_action_search_is_independent(self):
        self.w.open_plugin('ai_assistant');self.w.plugin_action_search.setText('自检')
        self.assertEqual([b.text() for b in self.w.plugin_action_buttons if not b.isHidden()],['自检（离线）'])
        self.w.open_plugin('browser_traces');self.assertEqual(self.w.plugin_action_search.text(),'')
        self.w.open_plugin('ai_assistant');self.assertEqual(self.w.plugin_action_search.text(),'自检')
    def test_action_card_opens_correct_function(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        self.w.show();self.w.open_plugin('ai_assistant');self.app.processEvents()
        with patch.object(self.w,'ai_action_dialog') as opened:
            QTest.mouseClick(self.w.plugin_action_buttons[0],Qt.MouseButton.LeftButton)
        self.assertEqual(opened.call_args.args[0]['id'],'agent_analyze')
    def test_product_copy_excludes_recording_and_student_title(self):
        self.assertNotIn('0000000000000',self.w.windowTitle())
        for p in (BASE/'plugins').glob('*/manifest.json'):
            m=json.loads(p.read_text(encoding='utf8'))
            self.assertTrue(all('录屏' not in a['label'] for a in m['actions']))
            self.assertTrue(all('录屏' not in f['label'] for f in m.get('settings',[])))
    def test_custom_execution_button_text_is_preserved(self):
        from PySide6.QtWidgets import QDialog,QDialogButtonBox,QVBoxLayout
        dialog=QDialog(self.w);layout=QVBoxLayout(dialog);buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok);buttons.button(QDialogButtonBox.StandardButton.Ok).setText('开始');layout.addWidget(buttons)
        dialog.show();self.app.processEvents();self.assertEqual(buttons.button(QDialogButtonBox.StandardButton.Ok).text(),'开始');dialog.close()
