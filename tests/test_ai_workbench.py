"""AI模型配置、控制面、插件契约、搜索与教学的独立验收。"""
import json,sys,unittest,threading
from pathlib import Path
from unittest.mock import patch,MagicMock
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
import test_ai_evidence as fixture
Handler=fixture.Handler
from ai_workbench import WorkbenchStore,model_settings,prompt
from plugin_host import Context
from ai_control import execute,invoke,manage,catalog,learning
from ai_runtime import completion

class WorkbenchTests(unittest.TestCase):
    setUp=fixture.EvidenceAITests.setUp;tearDown=fixture.EvidenceAITests.tearDown
    call=fixture.EvidenceAITests.call;model=fixture.EvidenceAITests.model;prepare=fixture.EvidenceAITests.prepare
    def context(self):return Context(self.s,'student',self.cid,self.token,{},self.h)
    def store(self):return WorkbenchStore(self.s.root.parent)
    def config(self):return self.store().get('student',self.h.settings('ai_assistant','student'))
    def save(self,value):return self.store().save('student',value,self.h.settings('ai_assistant','student'))
    def test_secret_roundtrip_and_explicit_clear(self):
        c=self.config();c['profiles'][0]['api_key']='test-only-secret-abc';r=self.save(c)
        self.assertTrue(r['profiles'][0]['key_configured']);self.assertNotIn('test-only-secret-abc',json.dumps(r));self.assertNotIn('test-only-secret-abc',self.store().path.read_text(encoding='utf8'))
        self.save(r);self.assertEqual(self.store().get('student',public=False)['profiles'][0]['api_key'],'test-only-secret-abc')
        r['profiles'][0]['clear_key']=True;self.save(r);self.assertFalse(self.config()['profiles'][0]['key_configured'])
    def test_invalid_save_is_atomic(self):
        c=self.config();self.save(c);before=self.store().path.read_bytes();c['profiles'][0]['extra_body']={'messages':[]}
        with self.assertRaises(ValueError):self.save(c)
        self.assertEqual(before,self.store().path.read_bytes())
    def test_editable_prompt_reaches_model_and_format_remains(self):
        self.prepare();self.model();c=self.config();c['prompts']['qa']='请用我的专属测试表达，只分析付款状态。';self.save(c)
        self.call('evidence_qa',dict(consent=True,prompt='测试'))
        system=Handler.requests[-1]['messages'][0]['content'];self.assertIn('专属测试表达',system);self.assertIn('evidence_ids',system)
    def test_profile_switch_and_parameters(self):
        c=self.config();c['active_profile']='local';c['profiles'][2]['model']='local-test';self.save(c)
        settings=model_settings(self.context());self.assertEqual(settings['model'],'local-test')
        client=MagicMock();client.__enter__.return_value=client;client.post.return_value.status_code=200;client.post.return_value.json.return_value={'choices':[{'message':{'content':'ok'}}]}
        settings.update(temperature=.7,top_p=.8,max_tokens=777,timeout=55,supports_json=False,extra_body={'seed':42})
        with patch('ai_runtime.httpx.Client',return_value=client):completion(settings,[dict(role='user',content='test')],json_mode=True)
        body=client.post.call_args.kwargs['json'];self.assertEqual(body['max_tokens'],777);self.assertEqual(body['seed'],42);self.assertNotIn('response_format',body)
    def test_readonly_policy_blocks_write(self):
        c=self.config();c['permissions']=['core.read','plugin.read','teaching'];self.save(c)
        with self.assertRaises(PermissionError):execute(self.context(),'export',dict(inode=self.inode))
        self.assertTrue(execute(self.context(),'files',{})['items'])
        self.assertNotIn('export',[r['id'] for r in catalog(self.context())['operations']])
    def test_scope_and_account_authorization(self):
        other=self.s.create('other','student','test');c=self.config();c['case_scope']='current';self.save(c)
        with self.assertRaises(PermissionError):execute(self.context(),'summary',{},other)
        c['case_scope']='authorized';self.save(c);self.assertIn('number',execute(self.context(),'summary',{},other))
        denied=self.s.create('denied','someone-else','test')
        with self.assertRaises(PermissionError):execute(self.context(),'summary',{},denied)
    def test_plugin_contract_and_recursion(self):
        self.h.configure('media_transcribe','student',dict(enabled=True))
        result=invoke(self.context(),'media_transcribe','engine_status',{});self.assertTrue(result['items'])
        with self.assertRaises(ValueError):invoke(self.context(),'media_transcribe','engine_status',dict(unknown='x'))
        with self.assertRaises(ValueError):invoke(self.context(),'ai_assistant','agent_analyze',{})
        with self.assertRaises(PermissionError):manage(self.context(),'configure',dict(plugin_id='ai_assistant',body=dict(enabled=False)))
    def test_core_export_uses_normal_integrity_chain(self):
        r=execute(self.context(),'export',dict(inode=self.inode));self.assertTrue(Path(r['result']).is_file())
        self.assertTrue(self.s.case(self.cid,'student').audit_status()['valid'])
    def test_tutorial_progress_is_account_scoped_and_local(self):
        r=learning(self.context(),'integrity',True);self.assertTrue(r['progress']['integrity']['completed']);self.assertEqual(r['progress']['integrity']['method'],'用户自评')
        result=self.call('learning_status');self.assertEqual(len(result['lessons']),4)
    def test_tutor_uses_editable_teaching_prompt(self):
        self.model('connection');c=self.config();c['prompts']['tutor']='按三个步骤讲解，专属教学测试。';self.save(c)
        result=self.call('tutor',dict(consent=True,prompt='如何校验镜像？'))
        self.assertTrue(Path(result['path']).exists());self.assertIn('专属教学测试',Handler.requests[-1]['messages'][0]['content'])
    def test_search_filters_and_no_secret_in_record(self):
        c=self.config();c['search'].update(enabled=True,api_key='test-search-key',include_domains=['example.org'],exclude_domains=['bad.example.org']);self.save(c)
        client=MagicMock();client.__enter__.return_value=client;client.post.return_value.status_code=200
        client.post.return_value.json.return_value={'results':[dict(title='allowed',url='https://example.org/help',summary='test'),dict(title='blocked',url='https://bad.example.org/a',summary='test')]}
        with patch('ai_web.httpx.Client',return_value=client):result=self.call('web_search',dict(consent=True,prompt='SHA-256原理'))
        self.assertEqual(result['count'],1);self.assertEqual(client.post.call_args.kwargs['json']['query'],'SHA-256原理')
        self.assertNotIn('test-search-key',Path(result['path']).read_text(encoding='utf8'))
    def test_search_disabled_does_not_request(self):
        with patch('ai_web.httpx.Client') as request,self.assertRaises(ValueError):self.call('web_search',dict(consent=True,prompt='test'))
        request.assert_not_called()
    def test_real_mcp_controls_core_plugins_and_courses(self):
        self.h.configure('media_transcribe','student',dict(enabled=True));self.model('control_agent');Handler.inode=self.inode
        r=self.call('agent_analyze',dict(consent=True,prompt='实际导出并检查插件和教学',tools=['software_catalog','software_execute','plugin_catalog','plugin_execute','learning_material']))
        self.assertEqual(len(r['trace']),5);self.assertTrue(all(not t['is_error'] for t in r['trace']),r)
        self.assertTrue(self.s.case(self.cid,'student').meta['exports']);self.assertNotIn(self.token,json.dumps(Handler.requests))
    def test_configuration_http_authorization_and_preview(self):
        import os,importlib.util
        from fastapi.testclient import TestClient
        with patch.dict(os.environ,{'FORENSIC_DATA_DIR':str(self.s.root.parent)}):
            spec=importlib.util.spec_from_file_location('ai_config_test_api',BASE/'backend/api.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        try:
            with TestClient(module.app) as client:
                self.assertEqual(client.get('/api/ai/config').status_code,401)
                headers={'Authorization':'Bearer '+self.token};r=client.get('/api/ai/config',headers=headers);self.assertEqual(r.status_code,200)
                data=r.json();data['prompts']['agent']='测试的操作策略';self.assertEqual(client.post('/api/ai/config',headers=headers,json=data).status_code,200)
                text=client.get('/api/ai/prompts/agent',headers=headers).json()['text'];self.assertIn('测试的操作策略',text);self.assertIn('原始镜像',text)
        finally:module.pool.shutdown(wait=True)
    def test_plugin_changes_propagate_between_hosts(self):
        from plugin_host import PluginHost
        other=PluginHost(BASE,self.s,'student');other.configure('browser_traces','student',dict(enabled=True))
        self.assertTrue(next(r for r in self.h.listing('student') if r['id']=='browser_traces')['enabled'])
        other.configure('browser_traces','student',dict(enabled=False))
        with self.assertRaises(ValueError):self.h.execute('browser_traces','history',self.cid,'student',self.token,{})

class WorkbenchUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from desktop import configure_application
        cls.app=QApplication.instance() or QApplication([]);configure_application(cls.app)
    def test_settings_and_result_separation(self):
        from desktop import ForensicWindow
        from ai_workbench import defaults,PROMPTS,PERMISSIONS,LESSONS,GUARD,QA_FORMAT,REPORT_FORMAT
        with patch.object(ForensicWindow,'initialize',lambda self:None):w=ForensicWindow()
        try:
            data=defaults();data.update(default_prompts=PROMPTS,permission_labels=PERMISSIONS,lessons=LESSONS,protocols=dict(guard=GUARD,qa=QA_FORMAT,report=REPORT_FORMAT))
            w.ai_settings.render(data);w.ai_settings.prompt_fields['agent'].setPlainText('用户自己的代理模板');cfg=w.ai_settings.collect()
            self.assertEqual(cfg['prompts']['agent'],'用户自己的代理模板');self.assertEqual(w.ai_settings.tabs.count(),5)
            w.ai_settings.permission_preset('read');self.assertNotIn('plugin.run',w.ai_settings.collect()['permissions'])
            w.ai_results.render('agent_analyze',dict(answer='简明回答',trace=[dict(tool='software_execute',arguments={'operation':'files'},result='底层JSON内容')]))
            self.assertIn('简明回答',w.plugin_output.toPlainText());self.assertNotIn('底层JSON内容',w.plugin_output.toPlainText())
            self.assertEqual(w.ai_results.calls.topLevelItemCount(),1)
        finally:w.close();self.app.processEvents()
