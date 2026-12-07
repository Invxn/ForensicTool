"""业务入口覆盖、动态插件/参数、弹窗菜单及隐私的离线验收。"""
import os,sys,json,tempfile,socket,time,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend'),str(BASE/'tools')]
from PySide6.QtWidgets import QApplication,QLineEdit,QPushButton,QDialog,QMenu,QTabBar,QTextEdit,QSlider,QSplitter,QScrollBar
from PySide6.QtCore import QPoint,Qt,QEvent
from ui_help import describe,target,catalog,coverage,annotate_owner
from audit_ui_help import construct,source_inventory

class HelpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);cls.w,cls.plugins=construct();cls.w.show();cls.app.processEvents()
    @classmethod
    def tearDownClass(cls):cls.w.software_assistant.shutdown();cls.w.hide();cls.w.deleteLater()
    def test_source_buttons_and_form_labels_all_registered(self):
        rows=source_inventory();self.assertGreater(len(rows),80);self.assertFalse([r for r in rows if not r['registered']])
    def test_every_runtime_interactive_has_explanation(self):
        rows=coverage(self.w);self.assertGreater(len(rows),300)
        self.assertTrue(all(len(r['description'])>=8 for r in rows));self.assertTrue(describe(self.w.image_path)['specific'])
    def test_all_plugin_actions_have_qualified_help(self):
        for pid,view in self.w.plugin_workspaces.items():
            # 逐页检查实际工作区，避免仅验证目录中存在动作名称。
            self.w.open_plugin(pid)
            for b in self.w.plugin_action_buttons:
                info=describe(b);self.assertTrue(info['specific'],(pid,b.text()));self.assertGreater(len(info['description']),20)
    def test_secret_and_input_content_never_become_help(self):
        e=QLineEdit(self.w);e.setEchoMode(QLineEdit.EchoMode.Password);e.setText('TOP-SECRET-KEY-DO-NOT-READ')
        info=describe(e);self.assertNotIn('TOP-SECRET',json.dumps({k:v for k,v in info.items() if k!='widget'}));self.assertIn('密钥',info['description']);e.deleteLater()
        self.w.query.setText('PRIVATE-CASE-INPUT');self.assertNotIn('PRIVATE-CASE',describe(self.w.query)['description']);self.w.query.clear()
    def test_ai_models_prompts_and_permissions_described(self):
        a=self.w.ai_settings
        for fields in a.profile_fields.values():
            for w in fields.values():self.assertIsNotNone(describe(w))
        self.assertTrue(all(describe(w)['specific'] for w in a.prompt_fields.values()))
        self.assertTrue(all(describe(w)['specific'] for w in a.permission_boxes.values()))
    def test_dialog_controls_and_dynamic_plugin_parameters(self):
        from desktop import PluginArgsDialog
        d=PluginArgsDialog('OCR识别',[dict(kind='files',key='inodes',label='图片文件',help='勾选待OCR的图片文件。'),dict(kind='text',key='lang',label='识别语言',help='填写安装好的OCR语言标识。')],[dict(path='/demo.png',inode='3')],self.w)
        d.show();self.app.processEvents();edit=d.fields['lang'][1];self.assertIn('OCR语言',describe(edit)['description'])
        pet=self.w.software_assistant.pet
        with patch.object(QApplication,'widgetAt',return_value=edit):self.assertIs(pet.near_control(edit.mapToGlobal(QPoint(1,1))),edit)
        d.close()
    def test_menu_and_tabs_change_subitem_help(self):
        m=QMenu(self.w);a=m.addAction('生成时间线');b=m.addAction('查看审计日志');m.show();self.app.processEvents()
        for action,word in [(a,'UTC'),(b,'审计')]:
            p=m.mapToGlobal(m.actionGeometry(action).center());self.assertIn(word,describe(m,p)['description'])
        m.close();tabs=QTabBar(self.w);tabs.addTab('执行过程');tabs.addTab('依据与来源');tabs.show();self.app.processEvents()
        self.assertIn('真实工具',describe(tabs,tabs.mapToGlobal(tabs.tabRect(0).center()))['description']);tabs.hide();tabs.deleteLater()
    def test_fluent_menu_action_help(self):
        from qfluentwidgets import RoundMenu,Action
        m=RoundMenu(parent=self.w);action=Action('复制完整路径',m);m.addAction(action);m.show();self.app.processEvents()
        item=m.view.item(0);p=m.view.viewport().mapToGlobal(m.view.visualItemRect(item).center())
        self.assertIn('剪贴板',describe(m.view,p)['description']);m.close()
    def test_disabled_button_help_explains_unavailable(self):
        b=QPushButton('执行案件交付复核',self.w);b.setEnabled(False);self.assertIn('当前不可用',describe(b)['description']);b.deleteLater()
    def test_slider_scrollbar_text_and_splitter_have_type_help(self):
        for widget in (QSlider(self.w),QScrollBar(self.w),QTextEdit(self.w)):
            self.assertGreater(len(describe(widget)['description']),12);widget.deleteLater()
    def test_help_does_not_request_network_or_trigger_actions(self):
        calls=[];b=QPushButton('生成时间线',self.w);b.clicked.connect(lambda:calls.append(1))
        with patch.object(socket.socket,'connect',side_effect=AssertionError('帮助不可联网')):
            for _ in range(10):self.assertIn('UTC',describe(b)['description'])
        self.assertEqual(calls,[]);b.deleteLater()
    def test_offline_model_knowledge_contains_frontend_entries(self):
        from software_help import search
        result=search('切换操作身份')
        self.assertTrue(any('ui_controls.json' in r['source'] for r in result['items']));self.assertFalse(result['network_used'])

    def test_status_area_is_multiline_and_deleted_pages_are_released(self):
        from workflow_ui import TaskLog
        import shiboken6
        self.assertTrue(all(p.minimumHeight()>=210 for p in self.w.page_statuses))
        log=TaskLog(self.w);self.w.page_statuses.append(log);shiboken6.delete(log)
        self.w.log_task('销毁页面后仍可记录任务')
        self.assertNotIn(log,self.w.page_statuses)
        self.assertTrue(all('销毁页面后' in p.text.toPlainText() for p in self.w.page_statuses))
    def test_workflow_selection_tracks_uninstalled_plugins(self):
        hub=self.w.workflow_hub;hub.inventory([r for r in self.plugins if r['id']=='browser_traces'])
        self.assertFalse(hub.boxes['browser_traces'].isHidden());self.assertTrue(hub.boxes['media_transcribe'].isHidden())
        hub.inventory(self.plugins)

if __name__=='__main__':unittest.main()
