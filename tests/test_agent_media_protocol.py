"""真实MCP分页/报告与媒体请求协议；HTTP用桩替代，不使用用户密钥。"""
import json,re,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,MagicMock
BASE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BASE),str(BASE/'backend'),str(BASE/'tests')]
import test_ai_evidence as fixture
from ai_media import analyze

class AgentContractTests(unittest.TestCase):
    setUp=fixture.EvidenceAITests.setUp
    tearDown=fixture.EvidenceAITests.tearDown
    model=fixture.EvidenceAITests.model
    def test_real_mcp_audit_pagination_and_structured_report(self):
        self.model('connection')
        case=self.s.case(self.cid,'student')
        for i in range(110):case.audit('测试分页','记录%03d：'%i,'核查资料。'*140)
        turn=0
        def response(settings,messages,*args):
            nonlocal turn
            turn+=1
            name='get_audit_log';params=dict(case_id=self.cid,offset=0,limit=100)
            if turn==2:
                name='read_tool_result';params=dict(case_id=self.cid,report_id=re.search(r'完整工具记录文件名：(agent_[a-f0-9]+\.json)',messages[0]['content']).group(1),ref='T001',offset=24000,limit=1000)
            if turn==3:params.update(offset=100,limit=100)
            if turn<=3:return dict(content=None,tool_calls=[dict(id='p'+str(turn),type='function',function=dict(name=name,arguments=json.dumps(params)))])
            return dict(content=json.dumps(dict(title='审计核查',summary='已分页读取审计记录。',findings=[dict(title='完整记录',detail='审计记录可继续分页读取，显示裁剪不会丢失已保存的工具返回。',category='fact',refs=['T001','T002','T003'])],timeline=[],entities=[],followups=[])))
        with patch('ai_runtime.completion',side_effect=response):
            result=self.h.execute('ai_assistant','agent_analyze',self.cid,'student',self.token,dict(consent=True,prompt='分页核查审计',tools=['get_audit_log','read_tool_result']))
        self.assertEqual(result['report_status'],'ready');self.assertEqual(len(result['trace']),3)
        self.assertFalse(any(t['is_error'] for t in result['trace']),result['trace'])
        self.assertGreater(len(result['trace'][0]['result']),24000)
        self.assertTrue(result['trace'][0]['truncated'])
        self.assertIn('核查资料',result['trace'][1]['result'])
        self.assertTrue(Path(result['report_path']).exists())
        self.assertIn(str(self.s.case(self.cid,'student').meta['evidence']['path']),result['report_html'])
        self.assertNotIn('核查资料。'*10,result['report_html'])

class MediaProtocolTests(unittest.TestCase):
    def test_official_asr_uses_multipart_audio_endpoint(self):
        import wave
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);audio=root/'speech.wav'
            with wave.open(str(audio),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(b'\x00\x00'*16000)
            ctx=MagicMock(case_id='case',actor='student');ctx.service.operate.return_value={'result':str(audio)};ctx.service.case.return_value=SimpleNamespace(path=root)
            settings=dict(base_url='https://api.deepseek.com',model='deepseek-flash',media_mode='cloud',api_key='test-only')
            client=MagicMock();client.__enter__.return_value=client;client.post.return_value.status_code=200;client.post.return_value.json.return_value=dict(text='核对收款账户',duration_ms=1000)
            with patch('ai_workbench.model_settings',return_value=settings),patch('ai_control.check'),patch('plugin_support.scan_candidates',return_value={'items':[dict(inode='4',path='/speech.wav',size=audio.stat().st_size)]}),patch('httpx.Client',return_value=client),patch('ai_media.local',side_effect=AssertionError('不应启动本地ASR')):
                result=analyze(ctx,'4','transcribe')
            self.assertEqual(client.post.call_args.args[0],'https://api.deepseek.com/v1/tools/asr')
            self.assertIn('file',client.post.call_args.kwargs['files']);self.assertNotIn('json',client.post.call_args.kwargs)
            self.assertEqual(result['segments'][0]['text'],'核对收款账户');self.assertEqual(result['engine'],'DeepSeek ASR API')

    def test_model_ocr_sends_actual_image_without_enabling_local_plugin(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);image=root/'photo.png';Image.new('RGB',(20,20),'white').save(image)
            ctx=MagicMock(case_id='case',actor='student');ctx.service.operate.return_value={'result':str(image)}
            ctx.service.case.return_value=SimpleNamespace(path=root)
            settings=dict(base_url='https://api.deepseek.com',model='deepseek-flash',media_mode='auto')
            with patch('ai_workbench.model_settings',return_value=settings),patch('ai_control.check'),patch('plugin_support.scan_candidates',return_value={'items':[dict(inode='3',path='/photo.png',size=image.stat().st_size)]}),patch('ai_runtime.completion',return_value={'content':'收款账户 48600'}) as model,patch('ai_media.local',side_effect=AssertionError('不应启动本地OCR')):
                result=analyze(ctx,'3','ocr')
            packet=model.call_args.args[1][-1]['content'][1]
            self.assertTrue(packet['image_url']['url'].startswith('data:image/png;base64,'))
            self.assertEqual(result['route'],'model_api');self.assertEqual(result['segments'][0]['text'],'收款账户 48600')
            self.assertEqual(len(result['copy_sha256']),64);self.assertTrue(Path(result['path']).is_file())

    def test_cloud_failure_auto_falls_back_but_cloud_only_reports_error(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            image=Path(temp)/'photo.png';Image.new('RGB',(20,20),'white').save(image)
            ctx=MagicMock(case_id='case',actor='student');ctx.service.operate.return_value={'result':str(image)}
            settings=dict(base_url='https://api.deepseek.com',model='deepseek-flash',media_mode='auto')
            with patch('ai_workbench.model_settings',return_value=settings),patch('ai_control.check'),patch('plugin_support.scan_candidates',return_value={'items':[dict(inode='3',path='/photo.png',size=100)]}),patch('ai_runtime.completion',side_effect=ValueError('token secret should not echo')),patch('ai_media.local',return_value={'route':'local_plugin'}) as local:
                result=analyze(ctx,'3','ocr');self.assertEqual(result['route'],'local_plugin');self.assertNotIn('token secret',result['fallback_reason'])
                settings['media_mode']='cloud'
                with self.assertRaisesRegex(ValueError,'模型媒体识别失败'):analyze(ctx,'3','ocr')
                self.assertEqual(local.call_count,1)

if __name__=='__main__':unittest.main()
