import sys,json,unittest,tempfile
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'backend')]
from agent_report import parse,render,save
from ai_media import capabilities,analyze
from unittest.mock import patch

def document():
    return dict(title='案件分析',summary='账户变更通知与台账存在差异。',findings=[dict(title='账户变更',detail='邮件中的账户与台账记录不一致。',category='fact',refs=['T001'])],timeline=[dict(time='2026-10-12 09:21',event='收到账户变更通知',refs=['T001'])],entities=[dict(name='账户A',role='通知收款账户',relation='与邮件附件关联',refs=['T001'])],followups=[])
TRACE=[dict(id='T001',tool='software_execute',arguments=dict(operation='summary'),result='RAW-TECHNICAL-DETAIL',is_error=False)]
class ReportTests(unittest.TestCase):
    def test_fixed_format_and_evidence_reference(self):
        d,error=parse(json.dumps(document()),TRACE);self.assertFalse(error);self.assertEqual(d['title'],'案件分析')
    def test_bad_reference_and_failed_tool_rejected(self):
        for trace in ([],[dict(TRACE[0],is_error=True)]):self.assertIsNone(parse(json.dumps(document()),trace)[0])
    def test_missing_fields_not_silently_accepted(self):self.assertIsNone(parse('{"title":"empty"}',TRACE)[0])
    def test_safe_local_html_and_no_raw_log_wall(self):
        d=document();d['summary']='<script>alert(1)</script>';html=render(d,dict(path='disk.dd',sha256='abc'),TRACE)
        self.assertIn('&lt;script&gt;',html);self.assertNotIn('<script>',html);self.assertNotIn('RAW-TECHNICAL-DETAIL',html)
        self.assertIn('事件时间线',html);self.assertNotIn('核查事项',html)
    def test_unknown_categories_rejected(self):
        d=document();d['findings'][0]['category']='confirmed_guilty';self.assertIsNone(parse(json.dumps(d),TRACE)[0])
    def test_model_routes_vision_and_independent_asr(self):
        self.assertTrue(capabilities(dict(base_url='https://api.deepseek.com',model='deepseek-flash'))['image_reading'])
        pro=capabilities(dict(base_url='https://api.deepseek.com',model='deepseek-v4-pro'));self.assertFalse(pro['image_reading']);self.assertTrue(pro['speech_transcription_api'])
        self.assertFalse(pro['audio_authenticity_model']);self.assertFalse(capabilities(dict(base_url='http://localhost:1234',model='unknown'))['image_reading'])
    def test_authenticity_always_calls_local_detector(self):
        with patch('ai_workbench.model_settings',return_value=dict(base_url='https://api.deepseek.com',model='deepseek-flash',media_mode='cloud')),patch('ai_control.check'),patch('ai_media.local',return_value={'route':'local_plugin'}) as local:
            result=analyze(object(),'3','authenticity')
        self.assertEqual(result['route'],'local_plugin');local.assert_called_once()
    def test_local_mode_never_calls_cloud(self):
        with patch('ai_workbench.model_settings',return_value=dict(media_mode='local')),patch('ai_control.check'),patch('ai_media.local',return_value={'route':'local_plugin'}) as local,patch('ai_runtime.completion',side_effect=AssertionError('不应访问模型')):
            analyze(object(),'3','ocr')
        local.assert_called_once()

if __name__=='__main__':unittest.main()
