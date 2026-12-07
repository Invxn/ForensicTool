"""AI资料包、DeepSeek协议与真实MCP工具循环；模型HTTP响应由测试服务模拟。"""
import json,os,sys,tempfile,threading,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BASE),str(BASE/'backend'),str(BASE/'tools')]
from service import Service
from plugin_host import PluginHost
from make_demo import make
from ai_runtime import completion
from ai_evidence import load_latest
from plugin_result_view import format_result

class Handler(BaseHTTPRequestHandler):
    mode='qa';requests=[];cid=''
    def log_message(self,*args):pass
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        type(self).requests.append(body)
        if self.mode=='control_agent' and not any(m['role']=='tool' for m in body['messages']):
            calls=[('software_catalog',dict(case_id=self.cid)),('software_execute',dict(case_id=self.cid,operation='export',args=dict(inode=self.inode))),('plugin_catalog',dict(case_id=self.cid)),('plugin_execute',dict(case_id=self.cid,plugin_id='media_transcribe',action='engine_status',args={})),('learning_material',dict(case_id=self.cid,lesson_id='integrity'))]
            message=dict(content=None,tool_calls=[dict(id='c'+str(i),type='function',function=dict(name=n,arguments=json.dumps(a))) for i,(n,a) in enumerate(calls)])
        elif self.mode=='control_agent':message=dict(content=json.dumps(dict(title='操作核查',summary='已实际导出文件并读取插件自检和教学材料。',findings=[],timeline=[],entities=[],followups=[]),ensure_ascii=False))
        elif self.mode in ('agent','context_agent') and not any(m['role']=='tool' for m in body['messages']):
            name='get_analysis_context' if self.mode=='context_agent' else 'search_evidence'
            args=dict(case_id=self.cid)
            if name=='search_evidence':args['query']='README'
            message=dict(content=None,reasoning_content='test-only protocol field',tool_calls=[dict(id='t1',type='function',function=dict(name=name,arguments=json.dumps(args)))])
        elif self.mode in ('agent','context_agent'):message=dict(content=json.dumps(dict(title='材料查询',summary='已读取所选工具返回的材料。',findings=[],timeline=[],entities=[],followups=[]),ensure_ascii=False))
        elif self.mode=='connection':message=dict(content='连接成功')
        else:
            evidence=json.loads(body['messages'][-1]['content'])['evidence']
            ref='NOT-EXISTS' if self.mode=='bad_ref' else evidence[0]['id']
            message=dict(content=json.dumps(dict(claims=[dict(text='材料包含测试文字，仅核对来源。',category='observation',evidence_ids=[ref])],next_steps=['回看原文核对。']),ensure_ascii=False))
        raw=json.dumps(dict(choices=[dict(message=message,finish_reason='stop')],usage=dict(prompt_tokens=123,completion_tokens=45,total_tokens=168))).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(raw)

class EvidenceAITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);data=self.root/'data';data.mkdir()
        self.token='isolated-ai-test-token';(data/'users.json').write_text(json.dumps({self.token:'student'}),encoding='utf8')
        self.s=Service(data/'cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin')
        self.cid=self.s.create('AI-QA','student','合成样本','初步判断，尚待核查')
        image=make(self.root/'evidence');self.s.operate(self.cid,'student','load',image=str(image));self.s.operate(self.cid,'student','index')
        self.h=PluginHost(BASE,self.s,'student');self.h.configure('ai_assistant','student',dict(enabled=True))
        self.server=None
        self.inode=next(r['inode'] for r in self.s.files(self.cid,'student')['items'] if r['path']=='/README.TXT')
    def tearDown(self):
        if self.server:self.server.shutdown();self.server.server_close();self.thread.join()
        self.tmp.cleanup()
    def call(self,action,args=None):return self.h.execute('ai_assistant',action,self.cid,'student',self.token,args or {})
    def model(self,mode='qa'):
        Handler.mode=mode;Handler.requests=[];Handler.cid=self.cid
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.h.configure('ai_assistant','student',dict(settings=dict(base_url=f'http://127.0.0.1:{self.server.server_port}/v1',model='mock-deepseek-protocol')))
    def prepare(self):return self.call('prepare_context',dict(inodes=[self.inode]))
    def test_offline_status_and_sources_without_key(self):
        result=self.call('engine_status');self.assertFalse(result['items'][0]['ready'])
        self.assertTrue(result['items'][1]['ready']);self.assertTrue(self.call('list_sources')['items'])
        self.assertEqual(self.call('qa_history')['count'],0)
    def test_prepare_provenance_and_audit(self):
        result=self.prepare();self.assertFalse(result['network_used'])
        self.assertTrue(Path(result['path']).is_file());self.assertTrue(result['sources'])
        bundle=json.loads(Path(result['context_path']).read_text(encoding='utf8'))
        self.assertEqual(bundle['case_id'],self.cid);self.assertEqual(bundle['evidence'][0]['source'],'/README.TXT')
        self.assertEqual(len(bundle['evidence'][0]['copy_sha256']),64)
        self.assertTrue(any(r['action']=='AI资料包登记' for r in self.s.case(self.cid,'student').audit_rows()))
    def test_unknown_or_internal_source_rejected(self):
        for inode in ('not-found','520180'):
            with self.assertRaises(ValueError):self.call('prepare_context',dict(inodes=[inode]))
    def test_cross_case_authorization(self):
        with self.assertRaises(PermissionError):self.h.execute('ai_assistant','prepare_context',self.cid,'other',self.token,dict(inodes=[self.inode]))
    def test_model_qa_references_usage_and_history(self):
        self.prepare();self.model()
        result=self.call('evidence_qa',dict(consent=True,prompt='请解释材料中有哪些线索。'))
        self.assertEqual(result['usage']['total_tokens'],168);self.assertEqual(result['references'][0]['source'],'/README.TXT')
        self.assertTrue(Path(result['path']).is_file());self.assertEqual(self.call('qa_history')['count'],1)
        self.assertNotIn(self.token,json.dumps(Handler.requests));self.assertNotIn('api_key',Path(result['record_path']).read_text(encoding='utf8'))
        _,sections=format_result('ai_assistant','evidence_qa',result)
        self.assertIn('/README.TXT',str(sections));self.assertIn('材料观察',str(sections))
    def test_missing_consent_does_not_request_model(self):
        self.prepare();self.model()
        with self.assertRaises(ValueError):self.call('evidence_qa',dict(prompt='测试'))
        self.assertFalse(Handler.requests)
    def test_bad_reference_is_not_saved(self):
        self.prepare();self.model('bad_ref')
        with self.assertRaisesRegex(ValueError,'引用'):self.call('evidence_qa',dict(consent=True,prompt='测试'))
        self.assertEqual(self.call('qa_history')['count'],0)
    def test_context_edit_is_blocked_before_network(self):
        result=self.prepare();Path(result['context_path']).write_text('{}',encoding='utf8');self.model()
        with self.assertRaisesRegex(ValueError,'摘要'):self.call('evidence_qa',dict(consent=True,prompt='测试'))
        self.assertFalse(Handler.requests)
    def test_rewritten_index_without_audit_marker_is_rejected(self):
        result=self.prepare();path=Path(result['context_path']);bundle=json.loads(path.read_text(encoding='utf8'));bundle['hypothesis']='changed'
        data=json.dumps(bundle,ensure_ascii=False).encode();path.write_bytes(data)
        import hashlib
        index=path.parent/'contexts.json';rows=json.loads(index.read_text(encoding='utf8'));rows[-1]['sha256']=hashlib.sha256(data).hexdigest();index.write_text(json.dumps(rows),encoding='utf8');self.model()
        with self.assertRaisesRegex(ValueError,'审计登记'):self.call('evidence_qa',dict(consent=True,prompt='测试'))
        self.assertFalse(Handler.requests)
    def test_missing_context_is_actionable(self):
        self.model()
        with self.assertRaisesRegex(ValueError,'资料包'):self.call('evidence_qa',dict(consent=True,prompt='测试'))
        self.assertFalse(Handler.requests)
    def test_real_mcp_replays_reasoning_protocol_field(self):
        self.model('agent')
        result=self.call('agent_analyze',dict(consent=True,prompt='查询README',tools=['search_evidence']))
        self.assertEqual(result['trace'][0]['tool'],'search_evidence')
        replay=next(m for m in Handler.requests[-1]['messages'] if m['role']=='assistant')
        self.assertEqual(replay['reasoning_content'],'test-only protocol field')
        self.assertNotIn('reasoning_content',Path(result['path']).read_text(encoding='utf8'))
        self.assertNotIn(self.token,json.dumps(Handler.requests))
    def test_connection_ui_reports_success(self):
        self.model('connection');result=self.call('test_connection')
        _,sections=format_result('ai_assistant','test_connection',result)
        self.assertIn('连接状态：可用',str(sections));self.assertIn('连接成功',str(sections))
    def test_real_mcp_reads_registered_context(self):
        self.prepare();self.model('context_agent')
        result=self.call('agent_analyze',dict(consent=True,prompt='读取已整理资料',tools=['get_analysis_context']))
        self.assertEqual(result['trace'][0]['tool'],'get_analysis_context')
        self.assertFalse(result['trace'][0]['is_error']);self.assertIn('/README.TXT',result['trace'][0]['result'])
        self.assertNotIn(self.token,json.dumps(Handler.requests))
    def test_docx_parser_from_backend_working_directory(self):
        import zipfile
        from ai_evidence import _text
        path=self.root/'sample.docx'
        with zipfile.ZipFile(path,'w') as z:z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>测试正文</w:t></w:r></w:p></w:body></w:document>')
        previous=Path.cwd()
        try:os.chdir(BASE/'backend');self.assertEqual(_text(path),'测试正文')
        finally:os.chdir(previous)
    def test_non_object_qa_is_rejected_cleanly(self):
        self.prepare();self.model()
        with patch('ai_runtime.completion',return_value={'content':'[]'}),self.assertRaisesRegex(ValueError,'JSON对象'):
            self.call('evidence_qa',dict(consent=True,prompt='测试'))

class DeepSeekProtocolTests(unittest.TestCase):
    def settings(self):return dict(base_url='https://api.deepseek.com',model='deepseek-flash',api_key='test-only-not-a-real-key')
    def test_missing_key_is_clear(self):
        from ai_runtime import model_options
        settings=self.settings();settings['api_key']=''
        with self.assertRaisesRegex(ValueError,'DeepSeek密钥'):model_options(settings)
    def test_non_thinking_parameter_and_json_mode(self):
        from unittest.mock import Mock
        client=Mock();client.__enter__=Mock(return_value=client);client.__exit__=Mock(return_value=False)
        response=Mock(status_code=200);response.json.return_value={'choices':[{'message':{'content':'{"claims":[]}'},'finish_reason':'stop'}]};client.post.return_value=response
        with patch('ai_runtime.httpx.Client',return_value=client):completion(self.settings(),[dict(role='user',content='JSON')],json_mode=True)
        body=client.post.call_args.kwargs['json']
        self.assertEqual(body['thinking'],{'type':'disabled'});self.assertEqual(body['response_format'],{'type':'json_object'})
    def test_auth_error_does_not_echo_secret_response(self):
        from unittest.mock import MagicMock
        client=MagicMock();client.__enter__.return_value=client
        client.post.return_value.status_code=401;client.post.return_value.text='secret-server-response'
        with patch('ai_runtime.httpx.Client',return_value=client):
            with self.assertRaises(ValueError) as caught:completion(self.settings(),[dict(role='user',content='test')])
        self.assertIn('401',str(caught.exception));self.assertNotIn('secret-server-response',str(caught.exception));self.assertNotIn('test-only-not-a-real-key',str(caught.exception))
    def test_empty_and_truncated_output_not_accepted(self):
        from unittest.mock import MagicMock
        for message,reason in [(dict(content='   '),'stop'),(dict(content='half'),'length')]:
            client=MagicMock();client.__enter__.return_value=client;client.post.return_value.status_code=200
            client.post.return_value.json.return_value=dict(choices=[dict(message=message,finish_reason=reason)])
            with patch('ai_runtime.httpx.Client',return_value=client),self.assertRaises(ValueError):completion(self.settings(),[dict(role='user',content='test')])

if __name__=='__main__':unittest.main()
