"""验证发布扫描器能发现凭据/缓存/压缩包残留，以及首次启动的匿名默认值。"""
import importlib.util,json,os,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'backend'),str(BASE/'tools')]
import audit_release_privacy as scanner

class ScannerTests(unittest.TestCase):
    def test_plain_and_utf16_credentials_detected_without_echo(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);secret='fake-secret-for-scanner-test-only'
            (p/'settings.txt').write_bytes(secret.encode('utf-16-le'))
            with patch.object(scanner,'signatures',return_value=({secret.encode('utf-16-le'):'actual_credential'},{'decryption_failures':0})):
                result=scanner.audit(p)
            self.assertFalse(result['passed']);self.assertNotIn(secret,json.dumps(result));self.assertIn('actual_credential',result['findings'][0]['categories'])
    def test_compressed_member_inspected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            with zipfile.ZipFile(p/'library.zip','w',zipfile.ZIP_DEFLATED) as z:z.writestr('config.txt','fake-private-marker')
            with patch.object(scanner,'signatures',return_value=({b'fake-private-marker':'actual_credential'},{'decryption_failures':0})):result=scanner.audit(p)
            self.assertFalse(result['passed']);self.assertTrue(any('!config.txt' in f['file'] for f in result['findings']))
    def test_caches_and_live_settings_are_forbidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);(p/'module.pyc').write_bytes(b'cache');(p/'users.json').write_text('{}')
            with patch.object(scanner,'signatures',return_value=({b'missing':'actual_credential'},{'decryption_failures':0})):result=scanner.audit(p)
            self.assertEqual(len(result['findings']),2);self.assertFalse(result['passed'])
    def test_clean_file_passes_and_unreadable_credentials_block_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);(p/'public.txt').write_text('generic documentation')
            for failures in (0,1):
                with patch.object(scanner,'signatures',return_value=({b'private-marker':'actual_credential'},{'decryption_failures':failures})):result=scanner.audit(p)
                self.assertEqual(result['passed'],not failures)

class FirstRunTests(unittest.TestCase):
    def test_new_user_accounts_are_generic_and_keys_empty(self):
        from ai_workbench import WorkbenchStore
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'FORENSIC_DATA_DIR':tmp}):
            spec=importlib.util.spec_from_file_location('privacy_first_run_api',BASE/'backend/api.py');api=importlib.util.module_from_spec(spec);spec.loader.exec_module(api)
            try:
                self.assertEqual(set(api.USERS.values()),{'本机用户','协作用户'})
                config=WorkbenchStore(tmp).get('本机用户',public=True)
                self.assertTrue(all(not p['key_configured'] for p in config['profiles']))
            finally:api.pool.shutdown(wait=True)

if __name__=='__main__':unittest.main()
