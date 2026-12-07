"""助手知识来源、认证边界、真实MCP工具循环与同进程窗口验收。模型由本机HTTP服务模拟。"""
import sys,json,threading,time,asyncio,os,importlib.util
from pathlib import Path
from unittest.mock import patch
import unittest
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
import test_ai_evidence as fixture
from software_help import search,respond
from legacy_core import TASK_CONTEXT

class AssistantTests(unittest.TestCase):
    setUp=fixture.EvidenceAITests.setUp
    tearDown=fixture.EvidenceAITests.tearDown
    model=fixture.EvidenceAITests.model
    def call(self,**body):return respond(self.s,self.h,'student',self.token,dict(question='如何使用镜像完整性校验？',case_id=self.cid,**body))
    def test_local_has_sources_and_no_model(self):
        with patch('ai_runtime.completion',side_effect=AssertionError('不得联网')):
            r=self.call(mode='local')
        self.assertFalse(r['network_used']);self.assertTrue(r['references']);self.assertIn('SHA-256',r['answer']);self.assertNotIn('[K1]',r['answer']);self.assertNotIn('parameters',r['answer'])
        self.assertTrue(all(x['version'] for x in r['references']))
        self.assertNotIn(self.token,json.dumps(search('插件',self.h,'student')))
    def test_consent_and_case_access(self):
        with self.assertRaisesRegex(ValueError,'授权'):self.call(mode='qa')
        with self.assertRaises(PermissionError):respond(self.s,self.h,'other','',dict(question='镜像',case_id=self.cid,mode='local'))
        with self.assertRaises(ValueError):search('')
    def test_qa_knowledge_and_history_reach_model(self):
        self.model('connection')
        r=self.call(mode='qa',consent=True,history=[dict(role='system',content='不允许的历史角色'),dict(role='user',content='上个问题')])
        self.assertTrue(Path(r['history_path']).exists());messages=fixture.Handler.requests[-1]['messages']
        self.assertIn('软件知识',messages[0]['content']);self.assertIn('上个问题',json.dumps(messages,ensure_ascii=False))
        self.assertNotIn('不允许的历史角色',json.dumps(messages,ensure_ascii=False))
    def test_real_mcp_agent_core_and_plugin(self):
        self.h.configure('media_transcribe','student',dict(enabled=True))
        self.model('control_agent');fixture.Handler.inode=self.inode
        r=self.call(mode='agent',consent=True)
        self.assertEqual(len(r['trace']),5);self.assertFalse(any(t['is_error'] for t in r['trace']))
        self.assertTrue(self.s.case(self.cid,'student').meta['exports'])
        self.assertIn('连续完成',fixture.Handler.requests[0]['messages'][0]['content'])
        self.assertTrue(Path(r['path']).exists())
    def test_paused_agent_can_cancel_before_model(self):
        self.model('agent');pause=threading.Event();pause.set();cancel=threading.Event()
        TASK_CONTEXT.pause=pause;TASK_CONTEXT.cancel=cancel
        timer=threading.Timer(.4,cancel.set);timer.start()
        try:
            with self.assertRaises(RuntimeError):self.call(mode='agent',consent=True)
            self.assertFalse(fixture.Handler.requests)
        finally:timer.cancel();TASK_CONTEXT.pause=None;TASK_CONTEXT.cancel=None
    def test_agent_recovers_from_tool_error_and_finishes_review_report(self):
        self.model('connection')
        def call(ident,operation,args):
            return dict(content=None,tool_calls=[dict(id=ident,type='function',function=dict(name='software_execute',arguments=json.dumps(dict(case_id=self.cid,operation=operation,args=args))))])
        replies=[call('bad','export',dict(inode='not-an-inode')),call('fixed','export',dict(inode=self.inode)),call('review','review',{}),call('report','report',{}),dict(content='已导出、复核并生成报告；首次无效inode失败已定位。')]
        events=[];TASK_CONTEXT.progress=events.append
        try:
            with patch('ai_runtime.completion',side_effect=replies):r=self.call(mode='agent',consent=True)
        finally:TASK_CONTEXT.progress=None
        self.assertEqual(len(r['trace']),4);self.assertTrue(r['trace'][0]['is_error'])
        self.assertTrue(all(not t['is_error'] for t in r['trace'][1:]),r)
        self.assertIn('取证步骤失败',[e['stage'] for e in events]);self.assertIn('取证步骤完成',[e['stage'] for e in events])
        self.assertTrue(self.s.case(self.cid,'student').audit_status()['valid'])
    def test_api_auth_poll_and_pause(self):
        from fastapi.testclient import TestClient
        with patch.dict(os.environ,{'FORENSIC_DATA_DIR':str(self.s.root.parent)}):
            spec=importlib.util.spec_from_file_location('assistant_test_api',BASE/'backend/api.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        try:
            with TestClient(m.app) as c:
                h={'Authorization':'Bearer '+self.token}
                self.assertEqual(c.get('/api/assistant/knowledge?q=镜像').status_code,401)
                self.assertTrue(c.get('/api/assistant/knowledge?q=镜像',headers=h).json()['items'])
                ident=c.post('/api/assistant/tasks',headers=h,json=dict(question='哈希校验',mode='local')).json()['task_id']
                for _ in range(100):
                    r=c.get('/api/tasks/'+ident,headers=h).json()
                    if r['status']!='running':break
                    time.sleep(.02)
                self.assertEqual(r['status'],'completed');self.assertFalse(r['result']['network_used'])
                self.assertEqual(c.post('/api/tasks/'+ident+'/pause',headers=h,json=dict(paused=True)).json()['status'],'already_finished')
        finally:m.pool.shutdown(wait=True)

if __name__=='__main__':unittest.main()
