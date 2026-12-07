"""插件启停/安装隔离、密钥、真实MCP与模拟模型接口集成测试。"""
import json,sys,tempfile,threading,unittest,zipfile,shutil
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'backend'));sys.path.insert(0,str(BASE/'tools'))
from service import Service
from plugin_host import PluginHost
from make_demo import make

class ModelHandler(BaseHTTPRequestHandler):
    mode='agent';requests=[];cid=''
    def log_message(self,*args):pass
    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers['Content-Length'])));type(self).requests.append(data)
        if self.mode=='connection':msg={'content':'连接成功'}
        elif self.mode=='report':
            evidence=json.loads(data['messages'][-1]['content'])['evidence']
            msg={'content':json.dumps({'claims':[{'text':'测试线索已登记','category':'fact','evidence_ids':[evidence[0]['id']]}]})}
        elif self.mode=='bad_ref':msg={'content':json.dumps({'claims':[{'text':'不存在','category':'fact','evidence_ids':['FAKE']} ]})}
        elif not any(m['role']=='tool' for m in data['messages']):
            args={'case_id':self.cid,'query':'NOTE'}
            if self.mode=='escape':args['case_id']='other-case'
            msg={'content':None,'tool_calls':[{'id':'call1','type':'function','function':{'name':'search_evidence','arguments':json.dumps(args)}}]}
            if self.mode=='audit':msg={'content':None,'tool_calls':[{'id':'audit_'+str(i),'type':'function','function':{'name':name,'arguments':json.dumps({'case_id':self.cid})}} for i,name in enumerate(['verify_case','get_audit_log'])]}
        else:msg={'content':json.dumps(dict(title='文件查询',summary='已读取文件列表。',findings=[],timeline=[],entities=[],followups=[]),ensure_ascii=False)}
        raw=json.dumps({'choices':[{'message':msg}]}).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(raw)

class PluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        shutil.copytree(BASE/'plugins',self.root/'plugins')
        self.s=Service(self.root/'data/cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin');self.host=PluginHost(self.root,self.s,'student')
        self.cid=self.s.create('PLUGIN-TEST','student','合成样本','仅测试假设')
        image=make(self.root/'evidence');self.s.operate(self.cid,'student','load',image=str(image));self.s.operate(self.cid,'student','index')
    def tearDown(self):self.tmp.cleanup()
    def test_enable_authorization_and_secret(self):
        with self.assertRaises(ValueError):self.host.execute('ai_assistant','test_connection',self.cid,'student','',{})
        result=self.host.configure('ai_assistant','student',{'settings':{'api_key':'unit-test-secret'}})
        self.assertTrue(result['settings']['key_configured']);self.assertNotIn('unit-test-secret',self.host.statefile.read_text())
        self.assertEqual(self.host.settings('ai_assistant','student')['api_key'],'unit-test-secret')
        self.assertNotIn('api_key',result['settings'])
        self.assertFalse(self.host.settings('ai_assistant','outsider',True)['key_configured'])
        with self.assertRaises(PermissionError):self.host.execute('git_snapshot','history',self.cid,'outsider','',{})
    def test_install_is_disabled_and_does_not_execute(self):
        archive=self.root/'example.zip';m=dict(id='developer_demo',name='开发测试',version='1.0.0',api_version=1,entry='plugin.py',actions=[dict(id='inspect_case',label='检查')])
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('manifest.json',json.dumps(m));z.writestr('plugin.py','raise AssertionError("安装时不应执行")')
        result=self.host.install(archive,'student',True);self.assertFalse(result['enabled'])
        with self.assertRaises(ValueError):self.host.execute('developer_demo','inspect_case',self.cid,'student','',{})
        with self.assertRaises(PermissionError):self.host.install(archive,'outsider',True)
        with zipfile.ZipFile(archive,'w') as z:z.writestr('../escape.py','bad')
        with self.assertRaises(ValueError):self.host.install(archive,'student',True)
        self.assertFalse((self.root/'data/escape.py').exists())
    def test_developer_example_installs_and_executes(self):
        archive=self.root/'example.zip';example=BASE/'examples/plugins/case_summary'
        with zipfile.ZipFile(archive,'w') as z:
            for path in example.glob('*'):
                if path.is_file():z.write(path,path.name)
        self.host.install(archive,'student',True)
        self.host.configure('case_summary','student',{'enabled':True})
        result=self.host.execute('case_summary','inspect_case',self.cid,'student','',{})
        self.assertEqual(result['case_id'],self.cid);self.assertEqual(len(result['registered_sha256']),64)
        self.assertIn('未重算',result['limitation'])
    def test_git_snapshot_history_verify_and_handoff(self):
        def call(action):return self.host.execute('git_snapshot',action,self.cid,'student','',{})
        created=call('create_snapshot');self.assertEqual(len(created['commit']),40)
        self.assertIn(created['commit'],call('history')['history'])
        self.assertTrue(call('verify_latest')['signature_valid'])
        handoff=call('anchor_payload');self.assertFalse(handoff['anchored']);self.assertTrue(Path(handoff['path']).exists())
        (self.s.case(self.cid,'student').path/'versions/manifest.json').write_text('changed')
        with self.assertRaises(ValueError):call('verify_latest')
    def test_model_report_through_http_and_bad_reference(self):
        source=next(r['path'] for r in self.s.files(self.cid,'student')['items'] if r['path'].endswith('README.TXT'))
        self.s.clue(self.cid,'student','account','DEMO',source,'第1行')
        server=ThreadingHTTPServer(('127.0.0.1',0),ModelHandler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            self.host.configure('ai_assistant','student',{'enabled':True,'settings':{'base_url':f'http://127.0.0.1:{server.server_port}/v1','model':'mock-model'}})
            ModelHandler.mode='report'
            r=self.host.execute('ai_assistant','report_draft',self.cid,'student','',{'consent':True})
            self.assertTrue(r['llm_used']);self.assertTrue(Path(r['path']).with_suffix('.json').exists())
            ModelHandler.mode='bad_ref'
            with self.assertRaises(ValueError):self.host.execute('ai_assistant','report_draft',self.cid,'student','',{'consent':True})
        finally:server.shutdown();server.server_close();thread.join()

class ActualMCPIntegration(unittest.TestCase):
    def test_model_tool_loop_real_mcp_and_case_boundary(self):
        # 独立账户与案件；MCP继承该数据目录，绝不导入正式api或复用正式案例。
        temporary=tempfile.TemporaryDirectory();root=Path(temporary.name);data=root/'data';data.mkdir()
        token='isolated-qa-token';user='student'
        (data/'users.json').write_text(json.dumps({token:user}),encoding='utf-8')
        service=Service(data/'cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin')
        image=make(root/'evidence');cid=service.create('MCP-QA',user,'合成样本')
        service.operate(cid,user,'load',image=str(image));service.operate(cid,user,'index')
        host=PluginHost(BASE,service,user)
        ModelHandler.cid=cid;ModelHandler.requests=[];ModelHandler.mode='agent'
        server=ThreadingHTTPServer(('127.0.0.1',0),ModelHandler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        host.configure('ai_assistant',user,{'enabled':True,'settings':dict(base_url=f'http://127.0.0.1:{server.server_port}/v1',model='mock-model')})
        call=lambda **args:host.execute('ai_assistant','agent_analyze',cid,user,token,args)
        try:
            result=call(prompt='检查当前案件文件',consent=True,tools=['search_evidence'])
            self.assertEqual(result['trace'][0]['tool'],'search_evidence');self.assertFalse(result['trace'][0]['is_error'])
            self.assertTrue(any(m['role']=='tool' for m in ModelHandler.requests[-1]['messages']))
            ModelHandler.mode='audit'
            audited=call(prompt='检查交付与审计',consent=True,tools=['verify_case','get_audit_log'])
            self.assertEqual([r['tool'] for r in audited['trace']],['verify_case','get_audit_log'])
            self.assertTrue(all(not r['is_error'] for r in audited['trace']))
            ModelHandler.mode='escape'
            with self.assertRaises(RuntimeError):call(prompt='越界测试',consent=True,tools=['search_evidence'])
            ModelHandler.mode='connection'
            connected=host.execute('ai_assistant','test_connection',cid,user,token,{})
            self.assertIn('连接成功',connected['message'])
            self.assertTrue(all(token not in json.dumps(r) for r in ModelHandler.requests))
        finally:server.shutdown();server.server_close();thread.join();temporary.cleanup()

if __name__=='__main__':unittest.main()
