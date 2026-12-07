"""中文FAT长文件名、阶段进度与隐藏子进程的回归验证。"""
import json,os,struct,sys,tempfile,time,unittest,importlib.util,threading
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'backend'),str(BASE/'tools')]
from make_demo import make
from service import Service

def chinese_image(root):
    image=make(root);data=bytearray(image.read_bytes());short=b'CHINESE DOC';checksum=0
    for value in short:checksum=((checksum&1)<<7)+(checksum>>1)+value;checksum&=255
    name='中文资料.doc';units=list(struct.unpack('<'+'H'*len(name),name.encode('utf-16le')))+[0]
    units += [65535]*(13-len(units));lfn=bytearray(32);lfn[0]=0x41;lfn[11]=15;lfn[13]=checksum
    for i,at in enumerate([1,3,5,7,9,14,16,18,20,22,24,28,30]):struct.pack_into('<H',lfn,at,units[i])
    entry=bytearray(data[257*512:257*512+32]);entry[:11]=short;entry[11]=32
    at=257*512+4*32;data[at:at+32]=lfn;data[at+32:at+64]=entry;image.write_bytes(data);return image

class FeedbackTests(unittest.TestCase):
    def test_hash_phase_labels_and_restores(self):
        from legacy_core import sha256,TASK_CONTEXT,hash_phase
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'source';path.write_bytes(b'synthetic');events=[];previous=getattr(TASK_CONTEXT,'progress',None);TASK_CONTEXT.progress=events.append
            try:
                with hash_phase('索引后置完整校验'):sha256(path)
                self.assertTrue(all(x['stage']=='索引后置完整校验' for x in events));events.clear();sha256(path);self.assertEqual(events[-1]['stage'],'计算文件 SHA-256')
            finally:TASK_CONTEXT.progress=previous
    def test_chinese_long_name_real_tsk(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);s=Service(root/'cases',BASE/'vendor/sleuthkit-4.15.0-win32/bin')
            image=chinese_image(root/'evidence');cid=s.create('中文测试','qa','合成镜像')
            s.operate(cid,'qa','load',image=str(image));s.operate(cid,'qa','index')
            self.assertIn('/中文资料.doc',[r['path'] for r in s.files(cid,'qa')['items']])
            self.assertFalse(s.files(cid,'qa')['needs_reindex'])
    def test_sha_progress_is_real_bytes(self):
        from legacy_core import sha256,TASK_CONTEXT
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'test';p.write_bytes(b'x'*(3*1024*1024));records=[]
            previous=getattr(TASK_CONTEXT,'progress',None);TASK_CONTEXT.progress=records.append
            try:sha256(p)
            finally:TASK_CONTEXT.progress=previous
            self.assertEqual(records[0]['completed'],0)
            self.assertEqual(records[-1]['completed'],p.stat().st_size)
            self.assertEqual(records[-1]['percent'],100)
            from file_preview import file_sha256
            preview=[];self.assertTrue(file_sha256(p,progress=lambda n,total:preview.append((n,total))))
            self.assertEqual(preview[-1],(p.stat().st_size,p.stat().st_size))
    def test_task_progress_api(self):
        from fastapi.testclient import TestClient
        from task_feedback import report
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'FORENSIC_DATA_DIR':folder}):
            spec=importlib.util.spec_from_file_location('feedback_api',BASE/'backend/api.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            user=next(iter(module.USERS.values()));token=next(iter(module.USERS));cid=module.service.create('进度API',user,'合成')
            signal=threading.Event();release=threading.Event()
            def fake(*args,**kw):report('测试阶段',1,4,'files');signal.set();release.wait(3);return {'result':True}
            with TestClient(module.app) as client,patch.object(module.service,'operate',side_effect=fake):
                headers={'Authorization':'Bearer '+token}
                task=client.post(f'/api/cases/{cid}/tasks/verify',headers=headers,json={}).json()['task_id'];self.assertTrue(signal.wait(2))
                status=client.get('/api/tasks/'+task,headers=headers).json();self.assertEqual(status['progress']['percent'],25)
                release.set()
                for _ in range(50):
                    status=client.get('/api/tasks/'+task,headers=headers).json()
                    if status['status']=='completed':break
                    time.sleep(.02)
                self.assertEqual(status['progress']['percent'],100)
            module.pool.shutdown(wait=True)
    def test_hidden_tsk_process_and_decode(self):
        from legacy_core import TSK
        import subprocess
        with patch('legacy_core.subprocess.run',return_value=subprocess.CompletedProcess([],0,'中文'.encode('gb18030'),b'')) as run,patch.dict(os.environ,{'FORENSIC_TSK_ENCODING':'gb18030'}):
            self.assertEqual(TSK(BASE/'vendor/sleuthkit-4.15.0-win32/bin').run('fsstat',[]),'中文')
            self.assertEqual(run.call_args.kwargs['creationflags'],getattr(subprocess,'CREATE_NO_WINDOW',0))
