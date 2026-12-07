import sys,json,sqlite3,tempfile,unittest,threading
from pathlib import Path
from unittest.mock import Mock,patch
BASE=Path(__file__).resolve().parents[1];sys.path[:0]=[str(BASE/'backend')]
from index_engine import stage_rows,SCHEMA,parse_row
from partitions import parse_partitions,probe
from legacy_core import Case,TASK_CONTEXT

GPT='''GUID Partition Table (EFI)
004: 000 0000002048 0000002303 0000000256 EFI system partition
005: 001 0000004096 0000006143 0000002048 Basic data partition
006: 002 0000006144 0000007167 0000001024 Basic data partition
'''
def line(path,inode,size=4):return ('0|%s|%s|r/rrwxrwxrwx|0|0|%d|100|101|102|103\n'%(path,inode,size)).encode()
class NTFSIndexTests(unittest.TestCase):
    def setUp(self):self.db=sqlite3.connect(':memory:');self.db.executescript(SCHEMA)
    def tearDown(self):self.db.close()
    def test_filename_variants_all_retained_and_not_catalog(self):
        rows=[line('/a.cat','12-128-2'),line('/a.cat ($FILE_NAME)','12-48-0',202),line('/a.cat ($FILE_NAME)','12-48-0',274)]
        r=stage_rows(self.db,rows,4096);self.assertEqual((r['indexed'],r['ntfs_metadata'],r['ntfs_variants']),(1,2,1))
        self.assertEqual(self.db.execute('SELECT count(*) FROM records').fetchone()[0],3)
        metadata=json.loads(self.db.execute("SELECT body FROM records WHERE seq=3").fetchone()[0]);self.assertEqual(metadata['file_path'],'/a.cat');self.assertEqual(metadata['size'],274)
    def test_ordinary_conflict_stops_instead_of_silent_ignore(self):
        with self.assertRaisesRegex(ValueError,'不同元数据'):stage_rows(self.db,[line('/a','1',4),line('/a','1',8)],0)
    def test_exact_catalog_repeat_and_hardlinks(self):
        r=stage_rows(self.db,[line('/a','1'),line('/a','1'),line('/b','1')],0)
        self.assertEqual(r['input_records'],3);self.assertEqual(r['indexed'],2);self.assertEqual(r['exact_catalog_duplicates'],1)
    def test_literal_filename_is_not_attribute(self):
        r,kind=parse_row(line('/real ($FILE_NAME)','1-128-2'),1,0);self.assertEqual(kind,'catalog')
    def test_unmodeled_raw_metadata_difference_not_discarded(self):
        first=line('/a','1');second=first.replace(b'|0|0|4|',b'|1000|0|4|')
        with self.assertRaisesRegex(ValueError,'不同元数据'):stage_rows(self.db,[first,second],0)
    def test_cancelled_staging_is_not_published(self):
        event=threading.Event();event.set();TASK_CONTEXT.cancel=event
        try:
            with self.assertRaisesRegex(RuntimeError,'取消'):stage_rows(self.db,[line('/a','1')],0)
            self.assertEqual(self.db.execute('SELECT count(*) FROM records').fetchone()[0],0)
        finally:TASK_CONTEXT.cancel=None

class GPTTests(unittest.TestCase):
    def test_gpt_and_mbr_bounds(self):
        rows=parse_partitions(GPT,8192*512);self.assertEqual([r['offset'] for r in rows],[2048,4096,6144])
        self.assertEqual(parse_partitions('002: 000:000 2048 4095 2048 NTFS',8192*512)[0]['offset'],2048)
        self.assertEqual(parse_partitions('002: 000 2048 99999 97952 NTFS',8192*512),[])
    def test_auto_prefers_main_readable_partition(self):
        with tempfile.TemporaryDirectory() as d:
            image=Path(d)/'gpt.dd';image.write_bytes(bytes(8192*512));tsk=Mock()
            def run(name,args):
                if name=='mmls':return GPT
                offset=int(args[args.index('-o')+1])
                if offset==2048:return 'File System Type: FAT16\n'
                if offset==4096:return 'File System Type: NTFS\n'
                raise RuntimeError('BitLocker Password required')
            tsk.run.side_effect=run;r=probe(image,tsk);self.assertEqual(r['recommended_offset'],4096);self.assertTrue(r['items'][2]['encrypted'])
            c=Case.create(Path(d)/'cases','GPT','student','synthetic',tsk);c.load(image)
            self.assertEqual(c.meta['evidence']['offset'],4096);self.assertEqual(len(c.meta['evidence']['partition_options']),3)
