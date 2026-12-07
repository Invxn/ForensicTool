"""三个新增插件的合成数据测试：纯逻辑 + 真实 Service/Host 集成。

只用合成样本；不访问真实案件、不联网、不调用真实 OCR/ASR 引擎。
"""
import json
import os
import sqlite3
import struct
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'backend'))
sys.path.insert(0, str(BASE / 'tools'))
from service import Service
from plugin_host import PluginHost


def _chrome_time(value):
    return int((value - datetime(1601, 1, 1, tzinfo=timezone.utc)).total_seconds() * 1000000)


def _make_history_db():
    fd, name = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    conn = sqlite3.connect(name)
    conn.execute('CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT, title TEXT, visit_count INT, last_visit_time INT)')
    conn.execute('INSERT INTO urls VALUES(1,?,?,?,?)',
                 ('https://verify-paypal-secure.tk/login', 'PayPal Login', 1,
                  _chrome_time(datetime(2026, 9, 9, 10, 0, tzinfo=timezone.utc))))
    conn.execute('INSERT INTO urls VALUES(2,?,?,?,?)',
                 ('https://example.com/news', 'News', 3,
                  _chrome_time(datetime(2026, 9, 9, 11, 0, tzinfo=timezone.utc))))
    conn.execute('CREATE TABLE downloads(id INTEGER PRIMARY KEY, target_path TEXT, start_time INT)')
    conn.execute('INSERT INTO downloads VALUES(1,?,?)',
                 ('C:/tmp/paypa1-verify.zip', _chrome_time(datetime(2026, 9, 9, 12, 0, tzinfo=timezone.utc))))
    conn.commit()
    conn.close()
    data = Path(name).read_bytes()
    os.unlink(name)
    return data


def make_rich_image(root):
    """扩展版合成 FAT16：含浏览器历史 CSV、SQLite 与一个占位图片，供插件集成测试。"""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    sectors = 32768
    img = bytearray(sectors * 512)
    b = img
    b[:3] = b'\xeb\x3c\x90'; b[3:11] = b'MSDOS5.0'
    struct.pack_into('<HBHBHHBHHHII', b, 11, 512, 1, 1, 2, 512, sectors, 0xf8, 128, 32, 64, 0, 0)
    b[36] = 0x80; b[38] = 0x29; struct.pack_into('<I', b, 39, 20260101)
    b[43:54] = b'FTDEMO     '; b[54:62] = b'FAT16   '; b[510:512] = b'\x55\xaa'
    for base in (512, 512 + 128 * 512):
        struct.pack_into('<HH', b, base, 0xfff8, 0xffff)
    root_sector = 257; data_sector = 289; next_cluster = 2

    def entry(name, ext, attr, cluster, size):
        e = bytearray(32)
        e[:11] = name.encode().ljust(8) + ext.encode().ljust(3)
        e[11] = attr
        date = ((2026 - 1980) << 9) | (9 << 5) | 1; time = (10 << 11) | (30 << 5)
        struct.pack_into('<HHH', e, 14, time, date, date)
        struct.pack_into('<HHHI', e, 22, time, date, cluster, size)
        return e

    def file_at(directory, index, name, ext, content):
        nonlocal next_cluster
        start = next_cluster; n = (len(content) + 511) // 512
        for i in range(n):
            cl = start + i
            for fat in (512, 512 + 128 * 512):
                struct.pack_into('<H', b, fat + cl * 2, 0xffff if i == n - 1 else cl + 1)
            off = (data_sector + cl - 2) * 512
            b[off:off + len(content[i * 512:(i + 1) * 512])] = content[i * 512:(i + 1) * 512]
        next_cluster += n
        off = directory + index * 32
        b[off:off + 32] = entry(name, ext, 0x20, start, len(content))

    directory = root_sector * 512
    file_at(directory, 0, 'README', 'TXT', '本机用户 0000000000000\n合成取证样本，无真实个人数据。\n'.encode())
    history_csv = (b'url,title,visit_time\n'
                   b'https://secure-account-verify.xyz/confirm,Confirm,2026-09-09T13:00:00Z\n'
                   b'https://example.org/,Home,2026-09-09T14:00:00Z\n')
    file_at(directory, 1, 'HISTORY', 'CSV', history_csv)
    file_at(directory, 2, 'PLACES', 'DB', _make_history_db())
    file_at(directory, 3, 'SCREEN', 'PNG', b'\x89PNG\r\n\x1a\n' + b'fake-image-bytes' * 40)
    raw = root / 'rich.dd'
    raw.write_bytes(img)
    return raw


class NewPluginIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'plugins').mkdir()
        for pid in ('media_transcribe', 'browser_traces', 'report_redact'):
            src = BASE / 'plugins' / pid
            dst = self.root / 'plugins' / pid
            dst.mkdir()
            for path in src.glob('*'):
                if path.is_file():
                    dst.joinpath(path.name).write_bytes(path.read_bytes())
        self.s = Service(self.root / 'data/cases', BASE / 'vendor/sleuthkit-4.15.0-win32/bin')
        self.host = PluginHost(self.root, self.s, 'student')
        self.cid = self.s.create('NEW-PLUGIN-TEST', 'student', '合成样本', '测试假设')
        image = make_rich_image(self.root / 'evidence')
        self.s.operate(self.cid, 'student', 'load', image=str(image))
        self.s.operate(self.cid, 'student', 'index')
        for pid in ('media_transcribe', 'browser_traces', 'report_redact'):
            self.host.configure(pid, 'student', {'enabled': True})
        self.paths = {r['path']: r['inode'] for r in self.s.files(self.cid, 'student', limit=200)['items']}

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, pid, action, args=None):
        return self.host.execute(pid, action, self.cid, 'student', '', args or {})

    def test_media_transcribe_pipeline(self):
        self.assertEqual(len(self.call('media_transcribe','engine_status')['items']),2)
        source = '/README.TXT'
        self.assertIn(source, self.paths)
        text = '联系 13812345678 或 zhang@example.com，网站 pay-fraud.tk，账号 account:Shanghai2026'
        imported = self.call('media_transcribe', 'import_transcript',
                             {'source': source, 'text': text, 'locator': '第1页'})
        self.assertTrue(Path(imported['record_file']).exists())
        clues = self.call('media_transcribe', 'extract_clues')['registered']
        kinds = {c['kind'] for c in clues}
        self.assertTrue({'phone', 'email', 'domain', 'account'}.issubset(kinds))
        indexed = self.call('media_transcribe', 'index')
        idx = Path(indexed['path']).read_text(encoding='utf-8')
        self.assertIn('第1页', idx)
        self.assertIn(source, idx)
        self.assertEqual(self.call('media_transcribe', 'history')['count'], 1)

    def test_media_transcribe_engine_degradation(self):
        inode = self.paths['/SCREEN.PNG']
        self.host.configure('media_transcribe', 'student', {'settings': {'ocr_cmd': '', 'asr_cmd': ''}})
        with patch('shutil.which', return_value=None):
            result = self.call('media_transcribe', 'transcribe', {'inodes': [inode]})
        self.assertEqual(len(result['added']), 1)
        self.assertEqual(result['added'][0]['status'], 'needs_engine')
        self.assertEqual(result['added'][0]['segments'], 0)

    def test_media_transcribe_missing_command_no_crash(self):
        """配置里写了引擎命令名但本机未安装时，须降级为 needs_engine，不得抛 FileNotFoundError。"""
        inode = self.paths['/SCREEN.PNG']
        self.host.configure('media_transcribe', 'student',
                            {'settings': {'ocr_cmd': 'tesseract', 'asr_cmd': ''}})
        with patch('shutil.which', return_value=None):
            result = self.call('media_transcribe', 'transcribe', {'inodes': [inode]})
        self.assertEqual(len(result['added']), 1)
        self.assertEqual(result['added'][0]['status'], 'needs_engine')
        self.assertEqual(result['added'][0]['segments'], 0)

    def test_browser_analyze_and_report(self):
        inodes = [self.paths['/HISTORY.CSV'], self.paths['/PLACES.DB']]
        result = self.call('browser_traces', 'analyze', {'inodes': inodes, 'register_high': True})
        self.assertGreaterEqual(result['added_total'], 4)
        risks = {a['risk'] for a in result['added']}
        self.assertIn('high', risks)
        high = [a for a in result['added'] if a['risk'] == 'high']
        self.assertTrue(any('secure-account-verify' in (a['host'] or '') for a in high))
        with self.s.db() as db:
            domains = [r[0] for r in db.execute("SELECT value FROM clues WHERE kind='domain'")]
        self.assertTrue(any('verify' in d or 'paypa' in d for d in domains))
        report = self.call('browser_traces', 'report')
        text = Path(report['path']).read_text(encoding='utf-8')
        self.assertIn('浏览器痕迹分析报告', text)
        self.assertGreaterEqual(self.call('browser_traces', 'history')['count'], 4)

    def test_browser_mark_domain_guard(self):
        source = '/README.TXT'
        result = self.call('browser_traces', 'mark_domain',
                           {'domain': 'HTTPS://Suspicious-Site.TK/Path', 'source': source, 'locator': '第1行'})
        self.assertEqual(result['domain'], 'suspicious-site.tk')
        with self.assertRaises(ValueError):
            self.call('browser_traces', 'mark_domain',
                      {'domain': 'evil.tk', 'source': 'C:/outside/file.txt'})

    def test_report_redact_pipeline(self):
        report_dir = self.s.case(self.cid, 'student').path / 'reports'
        report_dir.mkdir(exist_ok=True)
        original = report_dir / 'synthetic.md'
        content = ('# 报告\n手机号 13812345678；邮箱 zhang.li@example.com；'
                   '身份证 110101199003071234；账号 account:Shanghai2026\n')
        original.write_text(content, encoding='utf-8')
        before = original.read_bytes()
        listed = self.call('report_redact', 'list_reports')
        self.assertTrue(any(r['name'] == 'synthetic.md' for r in listed['items']))
        preview = self.call('report_redact', 'preview', {'report': 'synthetic.md'})
        self.assertEqual(preview['counts']['phone'], 1)
        self.assertNotIn('13812345678', preview['preview'])
        redacted = self.call('report_redact', 'redact', {'report': 'synthetic.md'})
        self.assertEqual(original.read_bytes(), before)
        out = Path(redacted['redacted_path']).read_text(encoding='utf-8')
        self.assertNotIn('13812345678', out)
        self.assertNotIn('zhang.li@example.com', out)
        self.assertNotIn('110101199003071234', out)
        history_file = Path(redacted['redacted_path']).parent / 'history.json'
        record_text = history_file.read_text(encoding='utf-8')
        self.assertNotIn('13812345678', record_text)
        self.assertEqual(self.call('report_redact', 'history')['count'], 1)

    def test_authorization_and_default_state(self):
        fresh = tempfile.TemporaryDirectory()
        root = Path(fresh.name)
        (root / 'plugins').mkdir()
        for pid in ('media_transcribe', 'browser_traces', 'report_redact'):
            src = BASE / 'plugins' / pid
            dst = root / 'plugins' / pid
            dst.mkdir()
            for path in src.glob('*'):
                if path.is_file():
                    dst.joinpath(path.name).write_bytes(path.read_bytes())
        service = Service(root / 'data/cases', BASE / 'vendor/sleuthkit-4.15.0-win32/bin')
        host = PluginHost(root, service, 'student')
        cid = service.create('AUTH-TEST', 'student', '合成样本')
        image = make_rich_image(root / 'evidence')
        service.operate(cid, 'student', 'load', image=str(image))
        service.operate(cid, 'student', 'index')
        for pid in ('media_transcribe', 'browser_traces', 'report_redact'):
            # 默认关闭：未启用时执行应被拒绝
            with self.assertRaises(ValueError):
                host.execute(pid, 'history', cid, 'student', '', {})
            host.configure(pid, 'student', {'enabled': True})
            # 越权账户：无权访问案件
            with self.assertRaises(PermissionError):
                host.execute(pid, 'history', cid, 'outsider', '', {})
        fresh.cleanup()


class PureLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import importlib.util
        def load(pid):
            spec = importlib.util.spec_from_file_location('pure_' + pid, BASE / 'plugins' / pid / 'plugin.py')
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            return module
        cls.browser = load('browser_traces')
        cls.redact = load('report_redact')
        cls.media = load('media_transcribe')

    def test_risk_rules(self):
        keywords = ['verify', 'pay']
        tlds = ['tk', 'xyz']
        level, reasons = self.browser._risk('secure-paypal.tk', keywords, tlds)
        self.assertEqual(level, 'high')
        self.assertTrue(any('顶级域' in r for r in reasons))
        self.assertTrue(any('关键词' in r for r in reasons))
        level, reasons = self.browser._risk('paypa1.com', keywords, tlds)
        self.assertEqual(level, 'high')
        self.assertTrue(any('同形字' in r for r in reasons))
        level, _ = self.browser._risk('example.com', keywords, tlds)
        self.assertEqual(level, 'low')

    def test_read_delimited(self):
        tmp = Path(tempfile.mkdtemp())
        csv_file = tmp / 'h.csv'
        csv_file.write_text('url,title,visit_time\nhttps://a.tk/x,A,2026-09-09T10:00:00Z\n', encoding='utf-8')
        rows = self.browser._read_delimited(csv_file, 100)
        self.assertEqual(len(rows), 1)
        self.assertEqual(self.browser._host(rows[0]['url']), 'a.tk')
        json_file = tmp / 'h.json'
        json_file.write_text(json.dumps([{'url': 'https://b.com/', 'time': '2026-09-09T11:00:00Z'}]), encoding='utf-8')
        self.assertEqual(len(self.browser._read_delimited(json_file, 100)), 1)

    def test_srt_parse(self):
        srt = '1\n00:00:01,000 --> 00:00:03,000\n你好\n\n2\n00:00:04,500 --> 00:00:06,000\n世界\n'
        segments = self.media._parse_asr_text(srt, Path(tempfile.mkdtemp()))
        self.assertEqual([s['locator'] for s in segments], ['00:00:01.000', '00:00:04.500'])

    def test_redact_mask_and_counts(self):
        text = '手机13912345678 邮箱 a.b@test.com 卡号6222021234567890123'
        masked, counts = self.redact._redact(text, '*', 3, 4)
        self.assertEqual(counts['phone'], 1)
        self.assertEqual(counts['email'], 1)
        self.assertEqual(counts['bankcard'], 1)
        self.assertNotIn('13912345678', masked)
        self.assertNotIn('a.b@test.com', masked)
        self.assertTrue(masked.startswith('手机139****5678'))


if __name__ == '__main__':
    unittest.main()
