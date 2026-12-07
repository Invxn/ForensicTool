"""确定性流水线的授权、批次、失败保留、取消、脱敏与签名回归。"""
import os,sys,json,tempfile,shutil,threading,unittest
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'backend'),str(BASE/'tools')]
from service import Service
from plugin_host import PluginHost
from plugin_pipeline import run
from legacy_core import TASK_CONTEXT
from make_demo import make
class PipelineTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);shutil.copytree(BASE/'plugins',self.root/'plugins',ignore=shutil.ignore_patterns('__pycache__','.runtime','.uninstalled'))
  self.s=Service(self.root/'data/cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin');self.h=PluginHost(self.root,self.s,'student');self.cid=self.s.create('PIPELINE','student','synthetic');image=make(self.root/'evidence');self.s.operate(self.cid,'student','load_index',image=str(image))
 def tearDown(self):TASK_CONTEXT.cancel=None;self.tmp.cleanup()
 def run_flow(self,plugins,**kwargs):return run(self.s,self.h,self.cid,'student','',dict(plugins=plugins,auto_enable=True,**kwargs))
 def test_access_and_unknown_plugin_fail_before_changes(self):
  before=self.h.state.copy()
  with self.assertRaises(PermissionError):run(self.s,self.h,self.cid,'other','',dict(plugins=['browser_traces'],auto_enable=True))
  with self.assertRaises(ValueError):self.run_flow(['../../outside'])
  self.assertEqual(self.h.state,before)
 def test_disabled_requires_explicit_auto_enable(self):
  with self.assertRaisesRegex(ValueError,'尚未启用'):run(self.s,self.h,self.cid,'student','',dict(plugins=['browser_traces'],auto_enable=False))
 def test_no_browser_candidate_is_skip_not_fake_finding(self):
  r=self.run_flow(['browser_traces']);self.assertEqual(r['status'],'completed');self.assertEqual(r['counts']['browser_traces'],0);self.assertTrue(any(x['status']=='skipped' for x in r['steps']));self.assertTrue(Path(r['path']).is_file())
 def test_media_batches_and_automatic_followup_steps(self):
  calls=[]
  def fake(pid,action,cid,actor,token,args):
   calls.append((action,args))
   if action=='list_media':return dict(items=[dict(inode=str(i),path='/image%d.png'%i) for i in range(101)])
   if action=='transcribe':return dict(added=[dict(status='ok') for _ in args['inodes']],skipped=[])
   return {}
  with patch.object(self.h,'execute',side_effect=fake):r=self.run_flow(['media_transcribe'],media_kind='image')
  self.assertEqual([len(a['inodes']) for action,a in calls if action=='transcribe'],[50,50,1]);self.assertIn('extract_clues',[x[0] for x in calls]);self.assertIn('index',[x[0] for x in calls]);self.assertEqual(r['processed_files'],101)
 def test_failures_preserve_actionable_details(self):
  def fake(pid,action,cid,actor,token,args):
   if action=='list_media':return dict(items=[dict(inode='3',path='/scan.png')])
   if action=='transcribe':raise ValueError('模拟引擎失败：缺少模型文件')
   return {}
  with patch.object(self.h,'execute',side_effect=fake):r=self.run_flow(['media_transcribe'])
  self.assertEqual(r['status'],'partial');self.assertIn('缺少模型文件',Path(r['path']).read_text(encoding='utf8'));self.assertTrue(Path(r['record_path']).is_file())
 def test_cancel_stops_before_plugin_actions(self):
  TASK_CONTEXT.cancel=threading.Event();TASK_CONTEXT.cancel.set()
  with patch.object(self.h,'execute') as call:
   with self.assertRaises(RuntimeError):self.run_flow(['browser_traces'])
   call.assert_not_called()
 def test_redaction_and_signed_snapshot_complete(self):
  if not shutil.which('git'):self.skipTest('requires Git for Windows')
  r=self.run_flow(['report_redact','git_snapshot']);self.assertEqual(r['status'],'completed',r['steps']);self.assertTrue(any('脱敏副本' in x['title'] and x['status']=='completed' for x in r['steps']));self.assertTrue(any('核验快照' in x['title'] and x['status']=='completed' for x in r['steps']))
 def test_http_pipeline_auth_and_completion(self):
  import importlib.util,time
  from fastapi.testclient import TestClient
  config=self.root/'data/users.json';config.write_text(json.dumps({'pipeline-test-token':'student','other-test-token':'other'}),encoding='utf8')
  with patch.dict(os.environ,{'FORENSIC_DATA_DIR':str(self.root/'data')}):
   spec=importlib.util.spec_from_file_location('pipeline_api_test',BASE/'backend/api.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
  try:
   with TestClient(m.app) as c:
    route='/api/cases/'+self.cid+'/pipelines/run';body=dict(plugins=['browser_traces'],auto_enable=True)
    self.assertEqual(c.post(route,json=body).status_code,401)
    self.assertEqual(c.post(route,json=body,headers={'Authorization':'Bearer other-test-token'}).status_code,403)
    headers={'Authorization':'Bearer pipeline-test-token'};task=c.post(route,json=body,headers=headers).json()['task_id']
    for _ in range(100):
     result=c.get('/api/tasks/'+task,headers=headers).json()
     if result['status']!='running':break
     time.sleep(.05)
    self.assertEqual(result['status'],'completed',result);self.assertFalse(result['result']['network_used'])
  finally:m.pool.shutdown(wait=True)
if __name__=='__main__':unittest.main()
