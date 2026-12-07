"""插件独立页面、动态导航与可恢复卸载；只操作隔离的插件包与合成案件。"""
import json,sys,threading,unittest,zipfile,importlib.util,os
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
import test_plugins as fixtures

class LifecycleTests(unittest.TestCase):
    setUp=fixtures.PluginTests.setUp;tearDown=fixtures.PluginTests.tearDown
    def test_uninstall_removes_package_and_settings_preserves_case(self):
        self.host.configure('browser_traces','student',dict(enabled=True));self.host.configure('browser_traces','other',dict(enabled=True))
        artifact=self.s.case(self.cid,'student').path/'plugin_outputs/browser_traces/result.txt';artifact.parent.mkdir(parents=True);artifact.write_text('preserved',encoding='utf8')
        result=self.host.uninstall('browser_traces','student')
        self.assertNotIn('browser_traces',self.host.discover());self.assertTrue(Path(result['backup_path']).is_dir())
        self.assertTrue(all('browser_traces' not in slots for slots in self.host.state.values()))
        self.assertEqual(artifact.read_text(encoding='utf8'),'preserved');self.assertTrue(self.s.case(self.cid,'student').audit_status()['valid'])
        with self.assertRaises(ValueError):self.host.execute('browser_traces','history',self.cid,'student','',{})
    def test_uninstall_admin_boundary_and_missing(self):
        with self.assertRaises(PermissionError):self.host.uninstall('git_snapshot','guest')
        with self.assertRaises(ValueError):self.host.uninstall('../outside','student')
        with self.assertRaises(ValueError):self.host.uninstall('not_installed','student')
        self.assertIn('git_snapshot',self.host.discover())
    def test_running_plugin_cannot_be_uninstalled(self):
        guard=self.host.runtime_guard('git_snapshot');ready=threading.Event();release=threading.Event()
        def hold():
            with guard:ready.set();release.wait(5)
        thread=threading.Thread(target=hold);thread.start()
        try:
            self.assertTrue(ready.wait(2))
            with self.assertRaisesRegex(ValueError,'正在运行'):self.host.uninstall('git_snapshot','student')
        finally:release.set();thread.join()
    def test_uninstall_failed_state_save_rolls_back(self):
        with patch.object(self.host,'save',side_effect=OSError('test-only disk error')):
            with self.assertRaises(OSError):self.host.uninstall('git_snapshot','student')
        self.assertTrue((self.host.root/'git_snapshot/plugin.py').is_file());self.assertIn('git_snapshot',self.host.discover())
    def test_reinstall_uses_new_code_in_other_host(self):
        from plugin_host import PluginHost
        archive=self.root/'sample.zip'
        def pack():
            with zipfile.ZipFile(archive,'w') as z:
                for p in (BASE/'examples/plugins/case_summary').glob('*'):
                    if p.is_file():z.write(p,p.name)
        pack();self.host.install(archive,'student',True);self.host.configure('case_summary','student',dict(enabled=True))
        other=PluginHost(self.root,self.s,'student');self.assertIn('case_id',other.execute('case_summary','inspect_case',self.cid,'student','',{}))
        self.host.uninstall('case_summary','student')
        with zipfile.ZipFile(archive,'w') as z:
            z.write(BASE/'examples/plugins/case_summary/manifest.json','manifest.json');z.writestr('plugin.py',"def execute(context,action,args):return {'reinstalled':True}\n")
        self.host.install(archive,'student',True);self.host.configure('case_summary','student',dict(enabled=True))
        self.assertTrue(other.execute('case_summary','inspect_case',self.cid,'student','',{})['reinstalled'])
    def test_uninstall_http_authorization_and_listing(self):
        from fastapi.testclient import TestClient
        data=self.root/'http';data.mkdir();(data/'users.json').write_text(json.dumps({'admin-token':'student','guest-token':'guest'}),encoding='utf8')
        with patch.dict(os.environ,{'FORENSIC_DATA_DIR':str(data)}):
            spec=importlib.util.spec_from_file_location('plugin_uninstall_api',BASE/'backend/api.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        module.plugins=self.host
        try:
            with TestClient(module.app) as client:
                url='/api/plugins/browser_traces/uninstall'
                self.assertEqual(client.post(url,json={}).status_code,401)
                self.assertEqual(client.post(url,headers={'Authorization':'Bearer guest-token'},json={}).status_code,403)
                self.assertEqual(client.post(url,headers={'Authorization':'Bearer admin-token'},json={}).status_code,200)
                rows=client.get('/api/plugins',headers={'Authorization':'Bearer admin-token'}).json();self.assertNotIn('browser_traces',[r['id'] for r in rows])
        finally:module.pool.shutdown(wait=True)

class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from desktop import configure_application
        cls.app=QApplication.instance() or QApplication([]);configure_application(cls.app)
    def setUp(self):
        from desktop import ForensicWindow
        self.initial=patch.object(ForensicWindow,'initialize',lambda self:None);self.initial.start();self.w=ForensicWindow();self.w.token='synthetic';self.w.actor='qa'
        self.rows=[]
        for pid in ('ai_assistant','browser_traces','report_redact'):
            row=json.loads((BASE/'plugins'/pid/'manifest.json').read_text(encoding='utf8'));row.update(enabled=True,settings={},settings_schema=row.get('settings',[]));self.rows.append(row)
        self.w.fill_plugins(self.rows)
    def tearDown(self):self.w.close();self.app.processEvents();self.initial.stop()
    def test_management_has_no_function_controls(self):
        self.w.open_plugin('browser_traces');self.assertIs(self.w.stackedWidget.currentWidget(),self.w.plugin_workspaces['browser_traces']['page'])
        self.assertFalse(self.w.plugins_page.isAncestorOf(self.w.plugin_tabs))
        self.assertTrue(self.w.plugin_workspaces['browser_traces']['page'].isAncestorOf(self.w.plugin_tabs))
    def test_independent_results_survive_switch(self):
        self.w.open_plugin('browser_traces');self.w.plugin_output.setPlainText('browser result')
        self.w.open_plugin('report_redact');self.w.plugin_output.setPlainText('redaction result')
        self.w.open_plugin('browser_traces');self.assertEqual(self.w.plugin_output.toPlainText(),'browser result')
        self.w.open_plugin('report_redact');self.assertEqual(self.w.plugin_output.toPlainText(),'redaction result')
    def test_navigation_removed_and_reinstalled(self):
        old=self.w.plugin_workspaces['browser_traces']['page'];self.w.open_plugin('browser_traces')
        self.w.fill_plugins([r for r in self.rows if r['id']!='browser_traces'])
        self.assertNotIn('browser_traces',self.w.plugin_workspaces);self.assertEqual(self.w.stackedWidget.indexOf(old),-1)
        self.assertIs(self.w.stackedWidget.currentWidget(),self.w.plugins_page)
        self.w.fill_plugins(self.rows);self.assertIn('browser_traces',self.w.plugin_workspaces)
    def test_ai_removes_configuration_entry(self):
        self.assertEqual(self.w.stackedWidget.indexOf(self.w.ai_settings_page),-1)
        self.w.fill_plugins([r for r in self.rows if r['id']!='ai_assistant'])
        self.assertFalse(self.w._ai_settings_available);self.assertEqual(self.w.stackedWidget.indexOf(self.w.ai_settings_page),-1)
        self.w.fill_plugins(self.rows);self.assertTrue(self.w._ai_settings_available);self.assertEqual(self.w.stackedWidget.indexOf(self.w.ai_settings_page),-1)
    def test_disabled_plugin_page_is_present_but_actions_disabled(self):
        self.rows[1]['enabled']=False;self.w.fill_plugins(self.rows);self.w.open_plugin('browser_traces')
        self.assertTrue(all(not b.isEnabled() for b in self.w.plugin_action_buttons));self.assertIn('未启用',self.w.plugin_state.text())
    def test_uninstall_button_refreshes_navigation(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox
        self.w.manage_plugin('browser_traces');remaining=[r for r in self.rows if r['id']!='browser_traces'];calls=[]
        def api(path,body=None):
            calls.append(path)
            return remaining if path=='plugins' else dict(uninstalled='browser_traces',note='已卸载，产物保留')
        self.w.api=api
        with patch('desktop.QMessageBox.question',return_value=QMessageBox.StandardButton.Yes):self.w.uninstall_plugin()
        for _ in range(100):
            QTest.qWait(25)
            if not self.w.busy:break
        self.assertNotIn('browser_traces',self.w.plugin_workspaces);self.assertIn('plugins/browser_traces/uninstall',calls)
