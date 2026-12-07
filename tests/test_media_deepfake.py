"""media_deepfake 插件的合成数据测试：授权、状态逻辑、视频预留、报告与边界。

只用合成样本；语音真推理在副本真实环境通过 debug 脚本验证（见 docs/新增插件交付说明.md）。
本文件不联网、不改原镜像、不依赖真实案件。
"""
import json
import os
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'backend'))
sys.path.insert(0, str(BASE / 'tools'))
from service import Service
from plugin_host import PluginHost

PID = 'media_deepfake'


def _make_wav(path, seconds=3, freq=220):
    with wave.open(str(path), 'w') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        frames = b''.join(struct.pack('<h', int(12000 * __import__('math').sin(
            2 * __import__('math').pi * freq * i / 16000))) for i in range(16000 * seconds))
        wf.writeframes(frames)
    return path


def make_audio_image(root):
    """合成 FAT16 镜像：含一个 WAV 录音、一个 MP4 视频、一个说明文件。"""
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

    def entry(name, ext, cluster, size):
        e = bytearray(32)
        e[:11] = name.encode().ljust(8) + ext.encode().ljust(3)
        e[11] = 0x20
        date = ((2026 - 1980) << 9) | (9 << 5) | 1; time = (10 << 11) | (30 << 5)
        struct.pack_into('<HHH', e, 14, time, date, date)
        struct.pack_into('<HHHI', e, 22, time, date, cluster, size)
        return e

    def file_at(index, name, ext, content):
        nonlocal next_cluster
        start = next_cluster; n = max(1, (len(content) + 511) // 512)
        for i in range(n):
            cl = start + i
            for fat in (512, 512 + 128 * 512):
                struct.pack_into('<H', b, fat + cl * 2, 0xffff if i == n - 1 else cl + 1)
            off = (data_sector + cl - 2) * 512
            chunk = content[i * 512:(i + 1) * 512]
            b[off:off + len(chunk)] = chunk
        next_cluster += n
        off = root_sector * 512 + index * 32
        b[off:off + 32] = entry(name, ext, start, len(content))

    wav_tmp = root / '_probe.wav'
    _make_wav(wav_tmp)
    file_at(0, 'CALL', 'WAV', wav_tmp.read_bytes())
    file_at(1, 'CLIP', 'MP4', b'\x00\x00\x00\x18ftypmp42' + b'fake-video-bytes' * 20)
    file_at(2, 'README', 'TXT', '合成取证样本，无真实个人数据。\n'.encode())
    wav_tmp.unlink()
    raw = root / 'audio.dd'
    raw.write_bytes(img)
    return raw


class MediaDeepfakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'plugins').mkdir()
        src = BASE / 'plugins' / PID
        dst = self.root / 'plugins' / PID
        dst.mkdir()
        for path in src.glob('*'):
            if path.is_file():
                dst.joinpath(path.name).write_bytes(path.read_bytes())
        self.s = Service(self.root / 'data/cases', BASE / 'vendor/sleuthkit-4.15.0-win32/bin')
        self.host = PluginHost(self.root, self.s, 'student')
        self.cid = self.s.create('DEEPFAKE-TEST', 'student', '合成样本', '测试假设')
        image = make_audio_image(self.root / 'evidence')
        self.s.operate(self.cid, 'student', 'load', image=str(image))
        self.s.operate(self.cid, 'student', 'index')
        self.paths = {r['path']: r['inode'] for r in self.s.files(self.cid, 'student', limit=200)['items']}

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, action, args=None, actor='student'):
        return self.host.execute(PID, action, self.cid, actor, '', args or {})

    def test_default_disabled_and_authorization(self):
        with self.assertRaises(ValueError):
            self.call('list_media')
        with self.assertRaises(PermissionError):
            self.host.execute(PID, 'list_media', self.cid, 'outsider', '', {})
        self.host.configure(PID, 'student', {'enabled': True})
        self.assertEqual(self.call('list_media')['count'], 2)

    def test_list_media_classifies_audio_and_video(self):
        self.host.configure(PID, 'student', {'enabled': True})
        self.assertEqual(len(self.call('engine_status')['items']),2)
        items = self.call('list_media')['items']
        by_path = {i['path']: i for i in items}
        self.assertEqual(by_path['/CALL.WAV']['kind'], 'audio')
        self.assertEqual(by_path['/CLIP.MP4']['kind'], 'video')
        self.assertNotIn('/README.TXT', by_path)

    def test_video_reserved_interface_returns_needs_engine(self):
        self.host.configure(PID, 'student', {'enabled': True})
        inode = self.paths['/CLIP.MP4']
        result = self.call('detect', {'inodes': [inode]})
        self.assertEqual(len(result['added']), 1)
        item = result['added'][0]
        self.assertEqual(item['kind'], 'video')
        self.assertEqual(item['status'], 'needs_engine')
        self.assertIn('未安装', item['reason'])
        self.assertIsNone(item['score'])

    def test_audio_engine_missing_returns_needs_engine(self):
        self.host.configure(PID, 'student', {'enabled': True})
        inode = self.paths['/CALL.WAV']
        # 指向不存在的适配器，模拟未安装引擎
        self.host.configure(PID, 'student', {'enabled': True,
                                             'settings': {'detector_cmd': str(self.root / 'no_such.py')}})
        result = self.call('detect', {'inodes': [inode]})
        item = result['added'][0]
        self.assertEqual(item['status'], 'needs_engine')

    def test_audio_detect_with_stub_engine(self):
        """用伪适配器验证插件解析逻辑（不依赖 torch）。"""
        self.host.configure(PID, 'student', {'enabled': True})
        stub = self.root / 'stub_detector.py'
        payload = {'status': 'ok', 'score': 0.73, 'verdict': '疑似伪造', 'model': 'rawnet_lite',
                   'model_sha256': 'abc', 'audio_sha256': 'def', 'threshold': 0.5,
                   'requires_human_review': True}
        stub.write_text('# stub\nimport sys,json\nprint(json.dumps(%r))\n' % payload, encoding='utf-8')
        self.host.configure(PID, 'student', {'enabled': True,
                                             'settings': {'detector_cmd': str(stub)}})
        inode = self.paths['/CALL.WAV']
        result = self.call('detect', {'inodes': [inode]})
        item = result['added'][0]
        self.assertEqual(item['status'], 'ok')
        self.assertEqual(item['score'], 0.73)
        self.assertEqual(item['verdict'], '疑似伪造')
        history = self.call('history')['items']
        self.assertEqual(len(history), 1)
        self.assertTrue(history[0]['requires_human_review'])

    def test_human_review_does_not_change_engine_score(self):
        self.host.configure(PID, 'student', {'enabled': True})
        stub = self.root / 'stub_detector2.py'
        payload = {'status': 'ok', 'score': 0.73, 'verdict': '疑似伪造', 'model': 'rawnet_lite'}
        stub.write_text('# stub\nimport sys,json\nprint(json.dumps(%r))\n' % payload, encoding='utf-8')
        self.host.configure(PID, 'student', {'enabled': True,
                                             'settings': {'detector_cmd': str(stub)}})
        result = self.call('detect', {'inodes': [self.paths['/CALL.WAV']]})
        rid = result['added'][0]['id']
        reviewed = self.call('review', {'id': rid, 'verdict': '听辨无异常', 'note': '人工试听'})
        self.assertEqual(reviewed['verdict'], '听辨无异常')
        items = self.call('history')['items']
        record = next(r for r in items if r['id'] == rid)
        self.assertEqual(record['score'], 0.73)  # 引擎分数未被人工复核改写
        self.assertEqual(record['human_review']['verdict'], '听辨无异常')
        self.assertEqual(record['human_review']['reviewer'], 'student')
        report = self.call('report')
        self.assertIn('人工复核：听辨无异常', Path(report['path']).read_text(encoding='utf-8'))
        with self.assertRaises(ValueError):
            self.call('review', {'id': '不存在', 'verdict': 'x'})

    def test_import_verdict_and_report(self):
        self.host.configure(PID, 'student', {'enabled': True})
        imported = self.call('import_verdict', {
            'source': '/CALL.WAV', 'verdict': '外部工具判定疑似拼接',
            'tool': '某取证工具', 'score': 0.8})
        self.assertTrue(Path(imported['record_file']).exists())
        report = self.call('report')
        text = Path(report['path']).read_text(encoding='utf-8')
        self.assertIn('概率性提示', text)
        self.assertIn('人工复核', text)
        self.assertIn('/CALL.WAV', text)

    def test_import_rejects_foreign_source_and_bad_score(self):
        self.host.configure(PID, 'student', {'enabled': True})
        with self.assertRaises(ValueError):
            self.call('import_verdict', {'source': '/不在清单.FLV', 'verdict': 'x'})
        with self.assertRaises(ValueError):
            self.call('import_verdict', {'source': '/CALL.WAV', 'verdict': 'x', 'score': 1.5})

    def test_detect_rejects_bad_inodes(self):
        self.host.configure(PID, 'student', {'enabled': True})
        with self.assertRaises(ValueError):
            self.call('detect', {'inodes': []})
        with self.assertRaises(ValueError):
            self.call('detect', {'inodes': [str(i) for i in range(40)]})

    def test_threshold_validation(self):
        self.host.configure(PID, 'student', {'enabled': True,
                                             'settings': {'threshold': '2.0'}})
        with self.assertRaises(ValueError):
            self.call('detect', {'inodes': [self.paths['/CALL.WAV']]})


if __name__ == '__main__':
    unittest.main()
