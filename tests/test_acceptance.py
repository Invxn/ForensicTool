"""2026-12 验收补充：合成数据、真实音频推理、错误路径与引擎协议。"""
import importlib.util,json,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'backend'));sys.path.insert(0,str(BASE))
import test_new_plugins as nx
import test_media_deepfake as dx

class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.fixture=nx.NewPluginIntegration();self.fixture.setUp()
    def tearDown(self):self.fixture.tearDown()
    def test_configure_rejection_is_atomic(self):
        f=self.fixture;before=json.dumps(f.host.state,sort_keys=True)
        with self.assertRaises(ValueError):f.host.configure('media_transcribe','student',{'enabled':False,'settings':{'unknown':'x'}})
        self.assertEqual(json.dumps(f.host.state,sort_keys=True),before)
    def test_manifest_defaults_are_used_by_business(self):
        f=self.fixture
        values=f.host.settings('media_transcribe','student')
        self.assertEqual(values['ocr_lang'],'chi_sim+eng')
        self.assertEqual(values['asr_model'],'base')
    def test_bad_model_score_is_rejected(self):
        f=dx.MediaDeepfakeTest();f.setUp()
        try:
            script=f.root/'invalid_model.py'
            script.write_text('print(\'{"status":"ok","score":999}\')',encoding='utf-8')
            f.host.configure('media_deepfake','student',{'enabled':True,'settings':{'detector_cmd':str(script)}})
            result=f.call('detect',{'inodes':[f.paths['/CALL.WAV']]})
            self.assertEqual(result['added'][0]['status'],'error')
        finally:f.tearDown()
    def test_remaining_plugin_actions(self):
        f=self.fixture
        self.assertTrue(f.call('media_transcribe','list_media')['items'])
        self.assertTrue(f.call('browser_traces','list_sources')['items'])
        self.assertEqual(f.call('report_redact','history')['count'],0)
    def test_git_ignores_incomplete_launcher_config(self):
        from git_runtime import signed_snapshot
        f=self.fixture
        # 保留PATH，显式移除VALUE模拟残缺启动器注入。
        import os
        environment=dict(os.environ);environment.pop('GIT_CONFIG_VALUE_0',None)
        environment.update(GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='test.key')
        with patch.dict('os.environ',environment,clear=True):
            self.assertEqual(len(signed_snapshot(f.s,f.cid,'student')['commit']),40)
    def test_whisper_cli_contract(self):
        f=self.fixture;f.call('media_transcribe','list_media');module=f.host.modules['media_transcribe']
        def execute(argv,timeout):
            self.assertNotIn('--output_name',argv,'Whisper CLI不支持output_name')
            output=Path(argv[argv.index('--output_dir')+1]);output.mkdir(exist_ok=True)
            (output/(Path(argv[1]).stem+'.srt')).write_text('1\n00:00:00,000 --> 00:00:01,000\n测试文字\n',encoding='utf-8')
            return ''
        with patch.object(module,'_resolve_engine',return_value='whisper'),patch.object(module,'_exec',side_effect=execute):
            self.assertEqual(module._asr(f.root/'source.wav',f.root,str(f.root/'missing.pt'),'whisper',30)['status'],'needs_engine')
            self.assertEqual(module._asr(f.root/'source.wav',f.root,'base','',30)['status'],'needs_engine')
            local_model=f.root/'test-model.pt';local_model.write_bytes(b'stub model for mocked CLI contract only')
            result=module._asr(f.root/'source.wav',f.root,str(local_model),'whisper',30)
        self.assertEqual(result['status'],'ok');self.assertTrue(result['segments'])
    def test_magic_zip_without_extension(self):
        from file_preview import kind_of
        p=self.fixture.root/'unknown'
        with zipfile.ZipFile(p,'w') as z:z.writestr('a.txt','a')
        self.assertEqual(kind_of(p),'zip')
    def test_real_audio_model(self):
        f=dx.MediaDeepfakeTest();f.setUp()
        try:
            f.host.configure('media_deepfake','student',{'enabled':True,'settings':{'detector_cmd':str(BASE/'tools/engine/rawdetect.py'),'model':'finetuned_for_rerecorded'}})
            result=f.call('detect',{'inodes':[f.paths['/CALL.WAV']]})
            item=result['added'][0];self.assertEqual(item['status'],'ok',item)
            self.assertTrue(0<=item['score']<=1)
            record=f.call('history')['items'][0]
            self.assertEqual(len(record['model_sha256']),64);self.assertTrue(record['requires_human_review'])
            # 合成音调只验证推理链路，不用于计算真实性准确率。
            (BASE/'docs/qa-real-model.json').write_text(json.dumps({'input':'synthetic 220Hz PCM tone','status':item['status'],'score':item['score'],'model_sha256':record['model_sha256'],'accuracy_evaluated':False},indent=2),encoding='utf-8')
        finally:f.tearDown()
