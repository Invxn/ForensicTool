"""用合成数据验证Word正文分段、字符编码与未知二进制分流。"""
import io,os,struct,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from word_preview import extract_doc,extract_word,clean_text
from file_preview import kind_of,_read_text

class WordPreviewTests(unittest.TestCase):
    def test_doc_piece_table_chinese_and_compressed_text(self):
        word=bytearray(1100);struct.pack_into('<H',word,0,0xA5EC)
        struct.pack_into('<H',word,32,0);struct.pack_into('<H',word,34,4)
        struct.pack_into('<I',word,48,5);struct.pack_into('<H',word,52,34)
        chinese='正文'.encode('utf-16le');word[1000:1004]=chinese;word[1020:1023]=b'ABC'
        plc=struct.pack('<III',0,2,5)+b'\x00\x00'+struct.pack('<I',1000)+b'\x00\x00'+b'\x00\x00'+struct.pack('<I',0x40000000|2040)+b'\x00\x00'
        table=b'\x02'+struct.pack('<I',len(plc))+plc
        struct.pack_into('<II',word,54+33*8,0,len(table))
        streams={'WordDocument':bytes(word),'0Table':table}
        class OLE:
            def __init__(self,*a,**k):pass
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def exists(self,name):return name in streams
            def get_size(self,name):return len(streams[name])
            def openstream(self,name):return io.BytesIO(streams[name])
        with patch('olefile.OleFileIO',OLE):self.assertEqual(extract_doc('synthetic.doc'),'正文ABC')
        struct.pack_into('<H',word,10,0x100);streams['WordDocument']=bytes(word)
        with patch('olefile.OleFileIO',OLE),self.assertRaisesRegex(ValueError,'已加密'):extract_doc('synthetic.doc')
    def test_docx_paragraph_and_table_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'test.docx'
            with zipfile.ZipFile(path,'w') as z:z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>中文正文</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>表格</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
            self.assertEqual(extract_word(path),'中文正文\n表格');self.assertEqual(kind_of(path),'word')
    def test_bom_text_and_binary(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'unknown'
            for encoding in ('utf-16','utf-32','utf-8-sig'):
                path.write_bytes('中文配置'.encode(encoding));self.assertEqual(kind_of(path),'text');self.assertEqual(_read_text(path)[0],'中文配置')
            for encoding in ('utf-16le','utf-16be'):
                path.write_bytes('{6A2704B3-GUID}'.encode(encoding));self.assertEqual(kind_of(path),'text');self.assertEqual(_read_text(path)[0],'{6A2704B3-GUID}')
            path.write_bytes(b'\x01\x00\x00\x00\x03');self.assertEqual(kind_of(path),'binary')
    def test_fields_hide_codes_keep_results(self):
        self.assertEqual(clean_text('正文\r\x13HYPERLINK hidden\x14显示文字\x15\x07结束'),'正文\n显示文字\t结束')
    def test_ole_with_embedded_zip_is_not_docx(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'embedded.doc';path.write_bytes(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'+bytes(504))
            with zipfile.ZipFile(path,'a') as z:z.writestr('embedded.txt','附件')
            self.assertTrue(zipfile.is_zipfile(path))
            with patch('word_preview.extract_doc',return_value='旧版正文') as read:
                self.assertEqual(extract_word(path),'旧版正文');read.assert_called_once_with(path)
