"""双击分流、排序后的对象身份与弹窗样式回归，不读取真实案件。"""
import os,sys,unittest,tempfile,hashlib
from pathlib import Path
from unittest.mock import patch,Mock
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from desktop import ForensicWindow,configure_application,populate

class FileSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);configure_application(cls.app)
    def setUp(self):
        self.init=patch.object(ForensicWindow,'initialize',lambda self:None);self.init.start();self.window=ForensicWindow()
        self.window.cid='synthetic';self.window.token='test';self.window.api=Mock(side_effect=AssertionError('不应调用导出API'));self.window.files=Mock()
    def tearDown(self):self.window.close();self.app.processEvents();self.init.stop()
    def fill(self,rows):
        self.window.file_rows=rows
        populate(self.window.files_table,[(r['path'],r['inode'],r['size'],'','','') for r in rows],records=rows)
    def test_sorted_selection_follows_displayed_object(self):
        rows=[dict(path='/a目录',inode='1',size=0,mode='d/dr'),dict(path='/z文件',inode='2',size=4,mode='r/rr')];self.fill(rows)
        table=self.window.files_table;table.setSortingEnabled(True);table.sortItems(0,Qt.SortOrder.DescendingOrder);table.selectRow(0)
        self.assertEqual(self.window.selected_files()[0]['inode'],'2')
    def test_directory_double_click_navigates_without_export(self):
        self.fill([dict(path='/资料',inode='1',size=512,mode='d/dr')]);self.window.preview_clicked_item(self.window.files_table.item(0,0))
        self.window.files.assert_called_once_with(1);self.assertEqual(self.window.query.text(),'/资料/');self.window.api.assert_not_called()
        from PySide6.QtWidgets import QTreeWidgetItem
        self.window.directory_selected(QTreeWidgetItem(['镜像根目录']),0)
        self.assertEqual(self.window.query.text(),'');self.assertEqual(self.window.files.call_count,2)
    def test_internal_record_shows_explanation_without_export(self):
        self.fill([dict(path='/$FAT1',inode='9',size=65536,mode='v/v')])
        with patch('desktop.QMessageBox.information') as message:self.window.preview_clicked_item(self.window.files_table.item(0,0))
        message.assert_called_once();self.assertIn('不是普通文件',message.call_args.args[2]);self.window.api.assert_not_called()
    def test_legacy_filename_attribute_not_exported(self):
        self.fill([dict(path='/document ($FILE_NAME)',inode='12-48-0',size=202,mode='r/rr')])
        with patch('desktop.QMessageBox.information') as message:self.window.preview_clicked_item(self.window.files_table.item(0,0))
        self.assertIn('不是文件正文',message.call_args.args[2]);self.window.api.assert_not_called()
    def test_modified_cached_copy_is_reexported(self):
        self.fill([dict(path='/document.txt',inode='2',size=8,mode='r/rr')])
        with tempfile.TemporaryDirectory() as folder:
            old=Path(folder)/'old.txt';fresh=Path(folder)/'fresh.txt';old.write_bytes(b'changed');fresh.write_bytes(b'original')
            def api(path,body=None):
                if path.endswith('/exports'):return {'items':[dict(inode='2',copy=str(old),sha256=hashlib.sha256(b'original').hexdigest())]}
                if path.endswith('/tasks/export_batch'):self.assertEqual(body['inodes'],['2']);return {'task_id':'qa-task'}
                if path=='tasks/qa-task':return {'status':'completed','result':{'result':{'exports':[dict(inode='2',source='/document.txt',copy=str(fresh))]},'seconds':0.1}}
                raise AssertionError(path)
            self.window.api=Mock(side_effect=api);self.window.preview_path=Mock()
            self.window.preview_clicked_item(self.window.files_table.item(0,0))
            for _ in range(100):
                QTest.qWait(20)
                if not self.window.busy:break
            self.assertFalse(self.window.busy);self.window.preview_path.assert_called_once()
            self.assertEqual(self.window.preview_path.call_args.args[0],str(fresh))
            self.assertEqual(old.read_bytes(),b'changed')
