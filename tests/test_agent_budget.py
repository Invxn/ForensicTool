"""调用预算用真实MCP复现；模型由本机mock替代，不使用用户密钥。"""
import sys,json,unittest,asyncio
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
import test_ai_evidence as fixture
from plugin_host import Context
from ai_runtime import agent
from ai_workbench import WorkbenchStore
class BudgetTests(unittest.TestCase):
 setUp=fixture.EvidenceAITests.setUp
 tearDown=fixture.EvidenceAITests.tearDown
 model=fixture.EvidenceAITests.model
 def test_budget_finishes_report_without_extra_tool_execution(self):
  self.model('connection');store=WorkbenchStore(self.s.root.parent);cfg=store.get('student',self.h.settings('ai_assistant','student'));cfg['max_calls']=1;store.save('student',cfg)
  calls=[dict(id='c'+str(i),type='function',function=dict(name='search_evidence',arguments=json.dumps(dict(case_id=self.cid,query='README')))) for i in range(2)]
  final=json.dumps(dict(title='阶段报告',summary='已检索README文件。',findings=[],timeline=[],entities=[],followups=['继续分析其余材料。']),ensure_ascii=False)
  with patch('ai_runtime.completion',side_effect=[dict(content=None,tool_calls=calls),dict(content=final)]) as model:
   result=asyncio.run(agent(Context(self.s,'student',self.cid,self.token,{},self.h),dict(prompt='检索资料',consent=True,tools=['search_evidence'])))
  self.assertEqual(len(result['trace']),1);self.assertTrue(result['budget_exhausted']);self.assertEqual(result['report_status'],'ready');self.assertEqual(result['completion_status'],'partial')
  self.assertEqual(model.call_count,2)
 def test_turn_budget_also_saves_partial_report(self):
  self.model('connection');store=WorkbenchStore(self.s.root.parent);cfg=store.get('student',self.h.settings('ai_assistant','student'));cfg.update(max_calls=5,max_turns=1);store.save('student',cfg)
  call=dict(content=None,tool_calls=[dict(id='t1',type='function',function=dict(name='search_evidence',arguments=json.dumps(dict(case_id=self.cid,query='README'))))])
  final=json.dumps(dict(title='阶段报告',summary='已查询文件。',findings=[],timeline=[],entities=[],followups=[]),ensure_ascii=False)
  with patch('ai_runtime.completion',side_effect=[call,dict(content=final)]):
   r=asyncio.run(agent(Context(self.s,'student',self.cid,self.token,{},self.h),dict(prompt='查询',consent=True,tools=['search_evidence'])))
  self.assertTrue(r['budget_exhausted']);self.assertIn('轮次',r['budget_reason']);self.assertEqual(r['report_status'],'ready')
 def test_nested_mcp_error_retains_leaf_cause(self):
  self.model('connection')
  with patch('ai_runtime.completion',side_effect=ValueError('模拟模型连接故障')):
   with self.assertRaisesRegex(RuntimeError,'模拟模型连接故障'):
    asyncio.run(agent(Context(self.s,'student',self.cid,self.token,{},self.h),dict(prompt='查询',consent=True,tools=['search_evidence'])))
  path=next((self.s.case(self.cid,'student').path/'reports').glob('agent_*.json'));saved=json.loads(path.read_text(encoding='utf8'))
  self.assertEqual(saved['status'],'failed');self.assertEqual(saved['errors'][0]['type'],'ValueError');self.assertIn('模拟模型连接故障',saved['errors'][0]['message'])
class ErrorDetailsTests(unittest.TestCase):
 def test_nested_details_redact_credentials(self):
  from ai_runtime import exception_details
  error=ExceptionGroup('outer',[ExceptionGroup('inner',[ValueError('failed key-secret-value')]),RuntimeError('具体故障')])
  rows=exception_details(error,['key-secret-value']);self.assertEqual(len(rows),2);self.assertNotIn('key-secret-value',str(rows));self.assertIn('具体故障',str(rows))
if __name__=='__main__':unittest.main()
