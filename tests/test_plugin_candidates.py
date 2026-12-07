"""完整索引扫描、无候选解释、阈值显示的回归。"""
import json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE),str(BASE/'backend')]
from service import Service
from plugin_support import scan_candidates
from plugin_result_view import format_result

class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Service(Path(self.tmp.name)/'cases');self.cid=self.s.create('scan','student','synthetic')
        self.context=SimpleNamespace(service=self.s,case_id=self.cid,actor='student')
    def tearDown(self):self.tmp.cleanup()
    def test_plugin_minimum_host_version(self):
        from plugin_host import PluginHost
        path=Path(self.tmp.name)/'manifest.json';m=dict(id='sample',name='sample',version='1.0.0',api_version=1,entry='plugin.py',actions=[dict(id='inspect',label='inspect')],min_host_version='2.4.0')
        path.write_text(json.dumps(m),encoding='utf8');PluginHost.manifest(None,path)
        m['min_host_version']='99.0.0';path.write_text(json.dumps(m),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'需要宿主'):PluginHost.manifest(None,path)
    def test_no_index_has_specific_action(self):
        result=scan_candidates(self.context,{'.png'});self.assertEqual(result['status'],'not_indexed');self.assertIn('建立索引',result['reason'])
    def test_beyond_200_and_directories_excluded(self):
        with self.s.db() as db:
            for i in range(1205):
                row=dict(inode=str(i),path='/a%05d.txt'%i,size=1,mode='r/rr');db.execute('INSERT INTO files VALUES(?,?,?,?)',(self.cid,row['inode'],row['path'],json.dumps(row)))
            for i,mode in [(2000,'r/rr'),(2001,'d/dr')]:
                row=dict(inode=str(i),path='/zzz%d.PNG'%i,size=8,mode=mode);db.execute('INSERT INTO files VALUES(?,?,?,?)',(self.cid,row['inode'],row['path'],json.dumps(row)))
        result=scan_candidates(self.context,{'.png'});self.assertEqual(result['scanned'],1207);self.assertEqual(result['count'],1);self.assertEqual(result['items'][0]['inode'],'2000')
        self.s.case(self.cid,'student').path.joinpath('files.json').write_text('[]')
        result=scan_candidates(self.context,{'.wav'});self.assertEqual(result['status'],'no_match');self.assertIn('.txt',result['extensions'])
    def test_score_uses_configured_threshold(self):
        _,sections=format_result('media_deepfake','detect',dict(added=[dict(source='/test.wav',kind='audio',status='ok',score=.7,threshold=.9)],skipped=[]))
        text=str(sections);self.assertIn('暂未发现',text);self.assertIn('90.0%',text)
    def test_missing_audio_engine_not_reported_as_video(self):
        _,sections=format_result('media_deepfake','detect',dict(added=[dict(source='/test.wav',kind='audio',status='needs_engine',reason='缺少音频权重')],skipped=[]))
        self.assertIn('缺少音频权重',str(sections));self.assertNotIn('视频模型未安装',str(sections))
    def test_index_health_invalidates_on_changes(self):
        self.assertFalse(self.s.files(self.cid,'student')['needs_reindex'])
        row=dict(path='/bad\ufffd.txt',inode='1',mode='r/rr',size=0)
        with self.s.db() as db:db.execute('INSERT INTO files VALUES(?,?,?,?)',(self.cid,'1',row['path'],json.dumps(row)))
        self.assertTrue(self.s.files(self.cid,'student')['needs_reindex'])
        with self.s.db() as db:db.execute('DELETE FROM files WHERE case_id=?',(self.cid,))
        self.assertFalse(self.s.files(self.cid,'student')['needs_reindex'])
    def test_git_history_shows_actual_commit(self):
        _,sections=format_result('git_snapshot','history',dict(history='abcdef123 | synthetic version'))
        self.assertIn('abcdef123',str(sections))
    def test_redaction_zero_tail_and_overlapping_keeps(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('mask_test',BASE/'plugins/report_redact/plugin.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        for head,tail in [(6,6),(3,0),(0,0)]:
            masked=m._mask('phone','13812345678','*',head,tail)
            self.assertNotIn('13812345678',masked);self.assertGreaterEqual(masked.count('*'),4);self.assertEqual(len(masked),11)
    def test_browser_without_optional_title_column(self):
        import importlib.util,sqlite3
        spec=importlib.util.spec_from_file_location('browser_test',BASE/'plugins/browser_traces/plugin.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        path=Path(self.tmp.name)/'History';db=sqlite3.connect(path);db.execute('CREATE TABLE urls(id INTEGER,url TEXT,last_visit_time INTEGER)');db.execute('INSERT INTO urls VALUES(1,?,0)',('https://example.org',));db.commit();db.close()
        self.assertEqual(m._read_sqlite(path,10)[0]['url'],'https://example.org')
