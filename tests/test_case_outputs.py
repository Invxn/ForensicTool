"""统一成果目录的实际副本、摘要、增量与权限边界验收。"""
import sys,json,tempfile,hashlib,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'backend')]
from service import Service
from case_outputs import collect
class OutputsTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.s=Service(Path(self.tmp.name)/'cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin');self.cid=self.s.create('RESULTS','student','synthetic');self.case=self.s.case(self.cid,'student')
 def tearDown(self):self.tmp.cleanup()
 def test_all_outputs_collected_without_changing_registered_data(self):
  files={'reports/report.md':'报告正文','exports/file.txt':'证据副本','plugin_outputs/browser_traces/report.md':'访问记录','timeline.json':'[]','versions/manifest.json':'{}'}
  for name,text in files.items():p=self.case.path/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf8')
  before=(self.case.path/'audit.jsonl').read_bytes();result=collect(self.s,self.cid,'student');root=Path(result['directory']);self.assertTrue((root/'报告/report.md').exists());self.assertTrue((root/'导出副本/file.txt').exists());self.assertTrue((root/'插件结果/browser_traces/report.md').exists());self.assertTrue((root/'审计与时间线/timeline.json').exists());self.assertTrue((root/'签名快照/manifest.json').exists())
  self.assertEqual((self.case.path/'audit.jsonl').read_bytes(),before)
  ledger=json.loads(Path(result['manifest_path']).read_text(encoding='utf8'))
  for item in ledger['items']:self.assertEqual(hashlib.sha256((root/item['relative_path']).read_bytes()).hexdigest(),item['sha256'])
 def test_no_keys_or_git_internal_config_and_no_duplicate_copy(self):
  for name in ['users.json','ai_workbench.json','plugins.json']:(self.case.path/name).write_text('PRIVATE-KEY-MARKER',encoding='utf8')
  p=self.case.path/'versions/.git/config';p.parent.mkdir(parents=True,exist_ok=True);p.write_text('PRIVATE-KEY-PATH',encoding='utf8')
  first=collect(self.s,self.cid,'student');second=collect(self.s,self.cid,'student',force=False);self.assertEqual(second['copied'],0)
  for p in Path(first['directory']).rglob('*'):
   if p.is_file():self.assertNotIn('PRIVATE-KEY',p.read_text(encoding='utf8'))
 def test_manual_collection_repairs_modified_published_copy(self):
  src=self.case.path/'reports/a.md';src.write_text('原始报告',encoding='utf8');first=collect(self.s,self.cid,'student');dest=Path(first['directory'])/'报告/a.md';dest.write_text('错误修改',encoding='utf8');collect(self.s,self.cid,'student',force=True);self.assertEqual(dest.read_bytes(),src.read_bytes());self.assertTrue(any(p.read_text(encoding='utf8')=='错误修改' for p in (Path(first['directory'])/'保留修改副本').rglob('*.md')))
 def test_access_is_checked_before_folder_creation(self):
  with self.assertRaises(PermissionError):collect(self.s,self.cid,'other')
  self.assertFalse((self.case.path/'成果').exists())
 def test_user_saved_report_stays_in_directory_index(self):
  result=collect(self.s,self.cid,'student');p=Path(result['directory'])/'报告/另存报告.html';p.parent.mkdir(exist_ok=True);p.write_text('<p>报告</p>',encoding='utf8');updated=collect(self.s,self.cid,'student');ledger=json.loads(Path(updated['manifest_path']).read_text(encoding='utf8'));self.assertTrue(any(x['relative_path']=='报告/另存报告.html' for x in ledger['items']))
if __name__=='__main__':unittest.main()
