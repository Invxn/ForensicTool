"""复现模型 finish_reason=length；模拟HTTP和模型，不调用真实账户。"""
import sys,json,unittest,asyncio,copy
from pathlib import Path
from unittest.mock import patch,MagicMock
import httpx
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend'),str(BASE/'tests')]
from ai_runtime import completion,OutputLengthError,agent
from agent_context import model_view
from plugin_host import Context
import test_ai_evidence as fixture

OPTIONS=dict(base_url='https://api.deepseek.com',model='deepseek-flash',api_key='mock-not-real',max_tokens=4096,thinking_mode='disabled')
DOCUMENT=json.dumps(dict(title='调查报告',summary='已核查文件清单。',findings=[],timeline=[],entities=[],followups=[]),ensure_ascii=False)

class CompletionRecoveryTests(unittest.TestCase):
    def test_http_length_retries_and_only_complete_message_returns(self):
        responses=[httpx.Response(200,json=dict(choices=[dict(finish_reason='length',message=dict(content='{"broken":',tool_calls=[dict(id='invalid')]))])),httpx.Response(200,json=dict(choices=[dict(finish_reason='stop',message=dict(content='{"complete":true}'))]))]
        messages=[dict(role='system',content='JSON report'),dict(role='user',content='核查')];original=copy.deepcopy(messages)
        with patch('ai_runtime.httpx.Client') as cls:
            client=cls.return_value.__enter__.return_value;client.post.side_effect=responses
            result=completion(OPTIONS,messages,json_mode=True)
        self.assertEqual(result['content'],'{"complete":true}');self.assertNotIn('tool_calls',result);self.assertEqual(client.post.call_count,2)
        sent=[call.kwargs['json'] for call in client.post.call_args_list];self.assertEqual([b['max_tokens'] for b in sent],[4096,8192]);self.assertEqual(messages,original);self.assertNotIn('broken',json.dumps(sent[1]));self.assertEqual(sent[1]['response_format']['type'],'json_object')
    def test_retries_bounded_and_obey_cap(self):
        with patch('ai_runtime._completion_once',side_effect=OutputLengthError('length')) as once:
            with self.assertRaises(OutputLengthError):completion(dict(OPTIONS,recovery_max_tokens=6000),[dict(role='user',content='Q')])
        self.assertEqual(once.call_count,3);self.assertTrue(all(call.args[0]['max_tokens']<=6000 for call in once.call_args_list))
    def test_disabled_recovery_and_other_errors_not_retried(self):
        for error in (OutputLengthError('length'),ValueError('HTTP 401')):
            with patch('ai_runtime._completion_once',side_effect=error) as once:
                with self.assertRaises(ValueError):completion(dict(OPTIONS,output_recovery=False),[])
            self.assertEqual(once.call_count,1)
    def test_custom_provider_does_not_guess_supported_token_limit(self):
        seen=[]
        def fake(options,*args):
            seen.append(options['max_tokens'])
            if len(seen)==1:raise OutputLengthError('length')
            return dict(content='OK')
        with patch('ai_runtime._completion_once',side_effect=fake):completion(dict(OPTIONS,base_url='http://localhost:1234/v1'),[])
        self.assertEqual(seen,[4096,4096])
    def test_compact_view_preserves_full_record_and_reference(self):
        raw=json.dumps([dict(type='text',text=json.dumps(dict(path='report.md',text='完整报告'*10000,report_html='<html>'*10000,findings=[dict(source='/receipt.png',amount=48600)]),ensure_ascii=False))],ensure_ascii=False)
        previous=raw;text,changed=model_view(raw,'T062');self.assertTrue(changed);self.assertLess(len(text),5000);self.assertIn('T062',text);self.assertIn('48600',text);self.assertEqual(raw,previous);json.loads(text)

class AgentRecoveryTests(unittest.TestCase):
    setUp=fixture.EvidenceAITests.setUp
    tearDown=fixture.EvidenceAITests.tearDown
    model=fixture.EvidenceAITests.model
    def invoke(self,responses):
        self.model('connection')
        call=dict(content=None,tool_calls=[dict(id='one',type='function',function=dict(name='search_evidence',arguments=json.dumps(dict(case_id=self.cid,query='README'))))])
        with patch('ai_runtime._completion_once',side_effect=[call,*responses]) as model:
            result=asyncio.run(agent(Context(self.s,'student',self.cid,self.token,OPTIONS,self.h),dict(prompt='核查文件',consent=True,tools=['search_evidence'])))
        return result,model.call_count
    def test_length_after_successful_tool_recovers_without_replay(self):
        result,calls=self.invoke([OutputLengthError('length'),dict(content=DOCUMENT)])
        self.assertEqual(calls,3);self.assertEqual(len(result['trace']),1);self.assertEqual(result['report_status'],'ready');self.assertEqual(result['completion_status'],'complete')
    def test_persistent_length_saves_honest_stage_report(self):
        result,calls=self.invoke([OutputLengthError('length') for _ in range(3)])
        self.assertEqual(calls,4);self.assertEqual(len(result['trace']),1);self.assertEqual(result['completion_status'],'partial');self.assertEqual(result['report_status'],'ready');self.assertTrue(Path(result['report_path']).is_file())
    def test_format_repair_length_also_preserves_stage_report(self):
        result,calls=self.invoke([dict(content='没有按JSON返回'),*[OutputLengthError('length') for _ in range(3)]])
        self.assertEqual(calls,5);self.assertEqual(result['completion_status'],'partial');self.assertEqual(result['report_status'],'ready')

if __name__=='__main__':unittest.main()
