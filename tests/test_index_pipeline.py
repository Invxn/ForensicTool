import sys,tempfile,unittest,json,threading,time,os
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'backend'),str(BASE/'tools')]
from service import Service
from legacy_core import Case
from make_demo import make
from index_engine import build_index

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.s=Service(self.root/'cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin');self.image=make(self.root/'evidence');self.cid=self.s.create('PIPE','student','synthetic')
    def tearDown(self):self.tmp.cleanup()
    def hashes(self,fn):
        import legacy_core
        original=legacy_core.sha256;calls=[]
        def tracked(path):
            if Path(path).resolve()==self.image.resolve():calls.append(str(path))
            return original(path)
        with patch.object(legacy_core,'sha256',tracked):value=fn()
        return len(calls),value
    def test_continuous_guarded_hashes_separate_four(self):
        count,value=self.hashes(lambda:self.s.operate(self.cid,'student','load_index',image=str(self.image)))
        self.assertEqual(count,2 if os.name=='nt' else 3);self.assertIn('index',value['result'])
        other=self.s.create('SEPARATE','student','synthetic')
        count,_=self.hashes(lambda:(self.s.operate(other,'student','load',image=str(self.image)),self.s.operate(other,'student','index',continuous=True,preverified=True)))
        self.assertEqual(count,4,'HTTP参数不能免掉独立建索引的前置校验')
    def test_final_verification_failure_preserves_publication(self):
        self.s.operate(self.cid,'student','load_index',image=str(self.image));old=self.s.files(self.cid,'student')['items'];stats=self.s.index_stats(self.cid,'student');original=Case.verify;calls=[]
        def fail_last(case):
            calls.append(1)
            if len(calls)==2:raise ValueError('模拟末次完整校验不通过')
            return original(case)
        with patch.object(Case,'verify',fail_last),self.assertRaisesRegex(ValueError,'末次完整校验'):self.s.operate(self.cid,'student','index')
        self.assertEqual(self.s.files(self.cid,'student')['items'],old);self.assertEqual(self.s.index_stats(self.cid,'student'),stats)
    def test_boundary_expiry_falls_back_to_full_verification(self):
        case=self.s.case(self.cid,'student');case.load(self.image);case._load_boundary['created']-=6
        count,_=self.hashes(lambda:build_index(self.s,case,continuous=True));self.assertEqual(count,2)
    def test_tamper_prevents_boundary_reuse(self):
        case=self.s.case(self.cid,'student');case.load(self.image);self.image.write_bytes(self.image.read_bytes()[:-1]+b'Q')
        with self.assertRaisesRegex(ValueError,'哈希改变'):build_index(self.s,case,continuous=True)
        self.assertEqual(self.s.index_stats(self.cid,'student'),{})
    def test_other_case_reads_and_writes_not_blocked(self):
        other=self.s.create('OTHER','student','synthetic');entered=threading.Event();release=threading.Event()
        def hold():
            with self.s.case_lock(self.cid):entered.set();release.wait(3)
        thread=threading.Thread(target=hold);thread.start();self.assertTrue(entered.wait(1));start=time.perf_counter()
        try:
            self.assertEqual(self.s.files(other,'student')['items'],[]);self.s.share(other,'student','reader');self.assertLess(time.perf_counter()-start,1)
        finally:release.set();thread.join()
    def test_metadata_record_authorization(self):
        self.s.operate(self.cid,'student','load_index',image=str(self.image))
        with self.assertRaises(PermissionError):self.s.records(self.cid,'outsider')
        self.assertEqual(self.s.records(self.cid,'student')['items'],[])
    def test_timeline_preview_keeps_full_file(self):
        self.s.operate(self.cid,'student','load_index',image=str(self.image));result=self.s.operate(self.cid,'student','timeline',limit=2)
        self.assertEqual(len(result['result']),2);self.assertGreater(result['timeline_info']['total'],2)
        path=Path(result['timeline_info']['path']);self.assertEqual(len(json.loads(path.read_text(encoding='utf8'))),result['timeline_info']['total'])
    def test_record_view_rejects_tampered_original(self):
        self.s.operate(self.cid,'student','load_index',image=str(self.image));self.assertIn('raw_sha256',self.s.record(self.cid,'student',1))
        with self.s.db() as db:db.execute('UPDATE index_records SET raw=? WHERE case_id=? AND seq=1',(b'changed',self.cid))
        with self.assertRaisesRegex(ValueError,'摘要不一致'):self.s.record(self.cid,'student',1)
