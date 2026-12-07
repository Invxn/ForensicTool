import sys,tempfile,unittest,json,hashlib,time
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/'backend'))
from service import Service
WORKSPACE=BASE.parents[1]
sys.path.insert(0,str(BASE/'tools'))
from make_demo import make

class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.image=make(self.root/'evidence')
        self.s=Service(self.root/'cases',BASE/'vendor'/'sleuthkit-4.15.0-win32'/'bin')
    def tearDown(self): self.tmp.cleanup()
    def create(self,user='student'):
        cid=self.s.create('DEMO',user,'合成镜像','怀疑为冒充诈骗，仅作为假设')
        self.s.operate(cid,user,'load',image=str(self.image))
        self.s.operate(cid,user,'index')
        return cid
    def test_authorization(self):
        cid=self.create()
        with self.assertRaises(PermissionError):self.s.files(cid,'outsider')
        self.s.share(cid,'student','reviewer')
        self.assertTrue(self.s.files(cid,'reviewer')['items'])
        self.s.operate(cid,'reviewer','review')
        self.assertEqual(self.s.case(cid,'reviewer').audit_rows()[-1]['operator'],'reviewer')
        with self.assertRaises(PermissionError):self.s.share(cid,'reviewer','outsider')
        with self.assertRaises(PermissionError):self.s.case('../escape','student')
    def test_cross_case_provenance_and_visibility(self):
        a=self.create(); b=self.create('reviewer')
        source=next(r['path'] for r in self.s.files(a,'student')['items'] if r['path'].endswith('README.TXT'))
        self.s.clue(a,'student','account','DEMO-123',source,'第1行')
        self.s.clue(b,'reviewer','account','DEMO-123',source,'第1行')
        self.assertFalse(self.s.related(a,'student')['candidates'])
        self.s.share(b,'reviewer','student')
        hits=self.s.related(a,'student')['candidates']; self.assertEqual(hits[0]['case_id'],b)
        self.assertTrue(hits[0]['right_locator'])
        link=self.s.confirm_link(a,b,'student','合成测试：账号重合')
        self.assertTrue(link)
        self.assertEqual(self.s.revoke_link(a,link,'student','演示撤销')['revoked'],link)
        with self.assertRaises(ValueError):self.s.clue(a,'student','account','x','/notfound','第1行')
    def test_tampering_blocks_delivery(self):
        cid=self.create(); r=next(r for r in self.s.files(cid,'student')['items'] if r['path'].endswith('README.TXT'))
        out=self.s.operate(cid,'student','export',inode=r['inode'])['result']
        Path(out).write_text('modified',encoding='utf-8')
        result=self.s.operate(cid,'student','review')['result']
        self.assertFalse(result['valid']); self.assertIn('未通过',self.s.report(cid,'student')['text'])
    def test_index_query_does_not_rehash(self):
        from unittest.mock import patch
        cid=self.create()
        with patch('legacy_core.sha256',side_effect=AssertionError('索引查询不得重读原件')):
            self.assertTrue(self.s.files(cid,'student','README')['items'])
        self.assertTrue(self.s.operate(cid,'student','review')['result']['valid'])
    def test_report_separates_hypothesis(self):
        cid=self.create(); report=self.s.report(cid,'student')
        self.assertFalse(report['llm_used']); self.assertIn('初步判断',report['text'])
        self.assertIn('未经大语言模型处理',report['text'])
    def test_signed_snapshot(self):
        cid=self.create(); result=self.s.snapshot(cid,'student')
        self.assertEqual(len(result['commit']),40)
        self.assertFalse(result['anchored'])
        repo=self.root/'cases'/cid/'versions'
        self.assertTrue((repo/'manifest.json').exists())
    def test_batch_exports_match_registered_hashes(self):
        cid=self.create(); rows=[r for r in self.s.files(cid,'student')['items'] if r['mode'].startswith('r/') and not r['path'].startswith('/$')]
        result=self.s.operate(cid,'student','export_batch',inodes=[r['inode'] for r in rows])['result']
        self.assertEqual(len(result['exports']),4)
        for r in result['exports']:self.assertEqual(hashlib.sha256(Path(r['copy']).read_bytes()).hexdigest(),r['sha256'])
        self.assertTrue(self.s.operate(cid,'student','review')['result']['valid'])
    def test_model_report_persists_provenance(self):
        from unittest.mock import patch
        cid=self.create();source=next(r['path'] for r in self.s.files(cid,'student')['items'] if r['path'].endswith('README.TXT'))
        ident=self.s.clue(cid,'student','account','DEMO',source,'第1行')
        mock_result={'draft':{'claims':[{'text':'合成测试线索','evidence_ids':[ident],'category':'fact'}]},'model':'mock-only','input_sha256':'mock'}
        with patch('enrichment.narrative_from_model',return_value=mock_result):
            report=self.s.report(cid,'student',use_model=True,consent=True)
        self.assertTrue(report['llm_used']);self.assertTrue(Path(report['path']).with_suffix('.json').exists())
        self.assertIn(ident,report['text'])
    def test_rule_extraction_is_idempotent_and_provenanced(self):
        sys.path.insert(0,str(BASE/'tools'))
        from make_scenario import make as scenario
        image=scenario(self.root/'ai_evidence','TEST')
        cid=self.s.create('AI','student','合成AI诈骗案例')
        self.s.operate(cid,'student','load',image=str(image));self.s.operate(cid,'student','index')
        one=self.s.extract_clues(cid,'student');two=self.s.extract_clues(cid,'student')
        self.assertEqual(len(one['items']),2)
        self.assertEqual({r['id'] for r in one['items']},{r['id'] for r in two['items']})
        report=self.s.report(cid,'student');self.assertIn('规则提取',report['text'])
    def test_hash_can_cancel_without_modifying_evidence(self):
        import threading
        from legacy_core import TASK_CONTEXT,sha256
        before=self.image.read_bytes();event=threading.Event();event.set();TASK_CONTEXT.cancel=event
        try:
            with self.assertRaisesRegex(RuntimeError,'取消'):sha256(self.image)
        finally:del TASK_CONTEXT.cancel
        self.assertEqual(before,self.image.read_bytes())
    def test_model_requires_consent_and_rejects_unknown_reference(self):
        from unittest.mock import patch,Mock
        from enrichment import narrative_from_model
        evidence=[dict(id='E1',text='合成账号')]
        with self.assertRaises(ValueError):narrative_from_model(evidence,'假设')
        response=Mock();response.json.return_value={'choices':[{'message':{'content':json.dumps({'claims':[{'text':'无依据','evidence_ids':['E999'],'category':'fact'}]})}}]}
        with patch.dict('os.environ',{'FORENSIC_LLM_URL':'https://example.invalid/v1','FORENSIC_LLM_KEY':'test','FORENSIC_LLM_MODEL':'test'}),patch('enrichment.httpx.post',return_value=response):
            with self.assertRaises(ValueError):narrative_from_model(evidence,'假设',consent=True)

if __name__=='__main__':unittest.main(verbosity=2)
