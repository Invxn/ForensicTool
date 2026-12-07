"""完整文字、失败留痕、跨插件报告与副本回放校验。"""
import json,sys,tempfile,unittest,shutil,hashlib
from pathlib import Path
from types import SimpleNamespace
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'backend'),str(BASE/'tools'),str(BASE)]
from service import Service
from plugin_host import PluginHost
from plugin_reporting import snapshot,markdown,html_appendix,write_run
from make_demo import make

class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        shutil.copytree(BASE/'plugins',self.root/'plugins',ignore=shutil.ignore_patterns('.runtime','.uninstalled','__pycache__'))
        self.s=Service(self.root/'data/cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin');self.host=PluginHost(self.root,self.s,'student');self.cid=self.s.create('REPORT-TEST','student','调查目标','核查付款记录')
        image=make(self.root/'image');self.s.operate(self.cid,'student','load',image=str(image));self.s.operate(self.cid,'student','index');self.case=self.s.case(self.cid,'student')
        self.host.configure('media_transcribe','student',dict(enabled=True));self.source=next(r['path'] for r in self.case.files() if r['mode'].startswith('r/') and not r['path'].startswith('/$'))
    def tearDown(self):self.tmp.cleanup()
    def test_full_text_persisted_and_in_both_final_reports(self):
        text='转账记录与账户核查。'*500+'末尾唯一验证文字'
        self.host.execute('media_transcribe','import_transcript',self.cid,'student','',dict(source=self.source,text=text,locator='第1页'))
        records=self.host.execute('media_transcribe','history',self.cid,'student','',{})['items'];self.assertEqual(Path(records[0]['text_path']).read_text(encoding='utf8'),text)
        report=self.s.report(self.cid,'student');self.assertIn('末尾唯一验证文字',report['text']);self.assertTrue(Path(report['plugin_snapshot_path']).is_file());self.assertIn('import_transcript',report['text'])
        from agent_report import save
        value=dict(title='调查报告',summary='付款情况梳理',findings=[],timeline=[],entities=[],followups=[])
        result=save(json.dumps(value),SimpleNamespace(service=self.s,case_id=self.cid,actor='student'),[],self.case.path/'reports/agent_test.json')
        self.assertIn('末尾唯一验证文字',result['report_html']);self.assertIn('plugin_snapshot',json.loads(Path(result['report_data_path']).read_text(encoding='utf8')))
    def test_failed_actions_are_recorded(self):
        with self.assertRaises(ValueError):self.host.execute('media_transcribe','import_transcript',self.cid,'student','',dict(source='NOT-IN-CASE',text='text'))
        data=snapshot(self.case);self.assertEqual(data['runs'][-1]['status'],'failed');self.assertIn('插件失败',markdown(data));self.assertTrue(self.s.case(self.cid,'student').audit_valid())
    def test_secret_keys_not_retained_and_runs_do_not_nest_reports(self):
        row=dict(id='f'*32,plugin='third_party',action='analyze',status='completed',time='2026',result=dict(api_key='SECRET',nested=dict(authorization='BearerSECRET'),report_html='A'*20000))
        path,digest=write_run(self.case,row);raw=path.read_text(encoding='utf8');self.assertNotIn('SECRET',raw);self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),digest)
        data=snapshot(self.case);self.assertNotIn('A'*20000,json.dumps(data));self.assertIn('result_file',data['runs'][0]);self.assertIn('third_party',markdown(data))
    def test_html_escape_and_missing_scores_remain_missing(self):
        base=self.case.path/'plugin_outputs/media_deepfake';base.mkdir(parents=True)
        (base/'verdicts.json').write_text(json.dumps([dict(source='<script>bad</script>',status='needs_engine',score=None,reason='未安装视频模型')]),encoding='utf8')
        markup=html_appendix(snapshot(self.case));self.assertIn('&lt;script&gt;',markup);self.assertNotIn('<script>',markup);self.assertIn('未配置引擎',markup);self.assertNotIn('模型伪造分数：0',markup)
    def test_file_playback_rejects_changed_and_outside_copies(self):
        from plugin_records_ui import verified_file
        target=self.case.path/'exports'/'clip.wav';target.write_bytes(b'audio');row=dict(copy=str(target),copy_sha256=hashlib.sha256(b'audio').hexdigest())
        self.assertEqual(verified_file(row,'copy',self.case.path),str(target));target.write_bytes(b'changed')
        with self.assertRaises(ValueError):verified_file(row,'copy',self.case.path)
        other=self.root/'outside.wav';other.write_bytes(b'audio');row['copy']=str(other)
        with self.assertRaises(ValueError):verified_file(row,'copy',self.case.path)

if __name__=='__main__':unittest.main()
