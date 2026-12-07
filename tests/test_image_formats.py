"""镜像接入边界测试；真实各格式端到端对照见tools/validate_images.py。"""
import hashlib,json,sys,tempfile,unittest
from pathlib import Path
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'backend'))
from image_formats import family,checks
class ImageFormatTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def test_unknown_format_rejected(self):
        with self.assertRaises(ValueError):family(self.root/'disk.unknown')
    def test_numeric_split_gap_rejected(self):
        for ext in ['001','003']:(self.root/('disk.'+ext)).write_bytes(b'x')
        with self.assertRaisesRegex(ValueError,'不连续'):family(self.root/'disk.001')
    def test_alpha_split_gap_rejected(self):
        for ext in ['aa','ac']:(self.root/('disk.'+ext)).write_bytes(b'x')
        with self.assertRaises(ValueError):family(self.root/'disk.aa')
    def test_added_segment_changes_registered_set(self):
        primary=self.root/'disk.001';primary.write_bytes(b'x');digest=hashlib.sha256(b'x').hexdigest()
        e={'path':str(primary),'sha256':digest,'format':'split_raw','sources':[{'path':str(primary),'sha256':digest}]}
        self.assertTrue(all(r['valid'] for r in checks(e)))
        (self.root/'disk.002').write_bytes(b'y')
        self.assertFalse(all(r['valid'] for r in checks(e)))
    def test_legacy_raw_metadata_remains_supported(self):
        p=self.root/'old.dd';p.write_bytes(b'old')
        e={'path':str(p),'sha256':hashlib.sha256(b'old').hexdigest()}
        self.assertTrue(checks(e)[0]['valid'])
