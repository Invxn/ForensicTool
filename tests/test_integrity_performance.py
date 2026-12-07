import hashlib,io,os,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'backend'))
from stream_hash import digest_stream,sha256_file,PIPELINE_THRESHOLD
from verification_scope import verification_scope,protect,remember,inspect,fresh_verification


class StreamingHashTests(unittest.TestCase):
    def test_known_vectors_and_pipeline_boundary(self):
        for size in (0,1,4*1024**2-1,PIPELINE_THRESHOLD+19):
            with self.subTest(size=size):
                data=(b'forensic\x00\xff'*(size//10+1))[:size]
                events=[]
                actual=digest_stream(io.BytesIO(data),size,lambda n,t:events.append((n,t)),lambda:None)
                self.assertEqual(actual,hashlib.sha256(data).hexdigest())
                self.assertEqual(events[-1],(size,size))

    def test_cancellation_joins_reader(self):
        data=b'X'*(PIPELINE_THRESHOLD+1);cancel=threading.Event()
        def check():
            if cancel.is_set():raise RuntimeError('cancelled')
        def progress(n,total):cancel.set()
        with self.assertRaisesRegex(RuntimeError,'cancelled'):
            digest_stream(io.BytesIO(data),len(data),progress,check)
        self.assertFalse(any(t.name.startswith('evidence-read') for t in threading.enumerate()))

    def test_reader_failure_is_not_success(self):
        class Broken:
            def read(self,n):raise OSError('read failed')
        with self.assertRaisesRegex(OSError,'read failed'):
            digest_stream(Broken(),PIPELINE_THRESHOLD,lambda *a:None,lambda:None)
        self.assertFalse(any(t.name.startswith('evidence-read') for t in threading.enumerate()))


@unittest.skipUnless(os.name=='nt','拒写复用仅适用于Windows；其他平台完整重算')
class ProtectedVerificationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'source.dd';self.path.write_bytes(b'original')
        self.digest=hashlib.sha256(b'original').hexdigest()
    def tearDown(self):self.tmp.cleanup()

    def test_reuse_requires_live_guard_and_ends_at_scope_exit(self):
        with verification_scope() as scope:
            self.assertTrue(protect(self.path));remember(self.path,self.digest)
            self.assertEqual(inspect(self.path,self.digest)['verification_method'],'guarded_reuse')
            with self.assertRaises(PermissionError):self.path.write_bytes(b'changed!')
            with self.assertRaises(PermissionError):self.path.rename(self.path.with_name('renamed.dd'))
            self.assertEqual(scope.reused_checks,1)
        self.path.write_bytes(b'changed!')
        self.assertFalse(inspect(self.path,self.digest)['valid'],'跨调用不得复用旧摘要')

    def test_parent_rename_is_blocked(self):
        with verification_scope():
            self.assertTrue(protect(self.path))
            with self.assertRaises(PermissionError):self.path.parent.rename(self.path.parent.with_name(self.path.parent.name+'-renamed'))

    def test_fresh_verification_rehashes_and_wrong_expected_fails(self):
        with verification_scope() as scope:
            self.assertTrue(protect(self.path));remember(self.path,self.digest)
            with fresh_verification():
                self.assertEqual(inspect(self.path,self.digest)['verification_method'],'full_sha256')
            self.assertFalse(inspect(self.path,'0'*64)['valid'])
            self.assertEqual(scope.full_checks,2)

    def test_existing_writer_disables_reuse(self):
        with self.path.open('r+b'),verification_scope() as scope:
            self.assertFalse(protect(self.path));remember(self.path,self.digest)
            for _ in range(2):self.assertEqual(inspect(self.path,self.digest)['verification_method'],'full_sha256')
            self.assertEqual(scope.full_checks,2);self.assertEqual(scope.reused_checks,0)

    def test_existing_writable_mapping_disables_reuse(self):
        import mmap
        with self.path.open('r+b') as source:
            mapped=mmap.mmap(source.fileno(),0,access=mmap.ACCESS_WRITE)
        try:
            with verification_scope() as scope:
                self.assertFalse(protect(self.path));remember(self.path,self.digest)
                mapped[0]=ord('X');mapped.flush()
                self.assertFalse(inspect(self.path,self.digest)['valid'])
                self.assertEqual(scope.full_checks,1);self.assertEqual(scope.reused_checks,0)
        finally:mapped.close()

    def test_exception_releases_all_handles(self):
        with self.assertRaisesRegex(RuntimeError,'interrupted'):
            with verification_scope():
                self.assertTrue(protect(self.path));remember(self.path,self.digest)
                raise RuntimeError('interrupted')
        self.path.write_bytes(b'can edit after scope')

    def test_same_size_and_restored_mtime_does_not_reuse(self):
        with verification_scope():
            self.assertTrue(protect(self.path));remember(self.path,self.digest)
        stamp=self.path.stat();self.path.write_bytes(b'modified');os.utime(self.path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        with verification_scope():self.assertFalse(inspect(self.path,self.digest)['valid'])

    def test_unsupported_guard_falls_back_to_complete_hash(self):
        with patch('verification_scope.ReadGuard',side_effect=OSError('unsupported')),verification_scope() as scope:
            self.assertFalse(protect(self.path));remember(self.path,self.digest)
            self.assertTrue(inspect(self.path,self.digest)['valid']);self.assertTrue(inspect(self.path,self.digest)['valid'])
            self.assertEqual(scope.full_checks,2);self.assertEqual(scope.reused_checks,0)

    def test_explicit_service_verify_does_not_reuse_outer_proof(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        from service import Service
        case=Mock();case.meta={};case.verify=lambda:inspect(self.path,self.digest)
        service=Service.__new__(Service)
        service.access=lambda *a:None;service.case=lambda *a:case
        service.case_lock=lambda *a:nullcontext();service.io_slot=lambda *a:nullcontext()
        service.db=lambda:nullcontext(Mock())
        with verification_scope() as scope:
            self.assertTrue(protect(self.path));remember(self.path,self.digest)
            result=service.operate('test','student','verify')
            self.assertEqual(result['result']['verification_method'],'full_sha256')
            self.assertEqual(scope.full_checks,1);self.assertEqual(scope.reused_checks,0)

if __name__=='__main__':unittest.main()
