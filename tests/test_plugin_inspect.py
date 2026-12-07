"""插件包只读预览（inspect）与说明书交付测试。

验证：安装前能预览清单+说明书、不安装不执行代码、越权/损坏包拒绝、
四个交付 ZIP 均含 USAGE.md 使用说明书。只用临时目录与仓库内 ZIP，不改案件数据。
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'backend'))
from service import Service
from plugin_host import PluginHost

FOUR = ('media_transcribe', 'browser_traces', 'report_redact', 'media_deepfake')


class PluginInspectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'plugins').mkdir()
        (self.root / 'data' / 'cases').mkdir(parents=True)
        src = BASE / 'plugins' / 'media_deepfake'
        dst = self.root / 'plugins' / 'media_deepfake'
        dst.mkdir()
        for p in src.glob('*'):
            if p.is_file():
                dst.joinpath(p.name).write_bytes(p.read_bytes())
        self.s = Service(self.root / 'data' / 'cases', BASE / 'vendor/sleuthkit-4.15.0-win32/bin')
        self.host = PluginHost(self.root, self.s, '本机用户')
        self.zip = self._make_zip('media_deepfake')

    def tearDown(self):
        self.tmp.cleanup()

    def _make_zip(self, pid):
        target = self.root / (pid + '.zip')
        with zipfile.ZipFile(target, 'w') as z:
            for name in ('manifest.json', 'plugin.py', 'README.md', 'USAGE.md'):
                z.write(BASE / 'plugins' / pid / name, name)
        return target

    def test_inspect_returns_metadata_and_usage(self):
        info = self.host.inspect(str(self.zip), '本机用户')
        self.assertEqual(info['id'], 'media_deepfake')
        self.assertEqual(info['name'], '音视频鉴伪筛查')
        self.assertTrue(info['actions'])
        self.assertTrue(info['capabilities'])
        self.assertIn('USAGE.md', info['docs'])
        self.assertIn('使用说明书', info['docs']['USAGE.md'])
        self.assertIn('README.md', info['docs'])
        names = {f['name'] for f in info['files']}
        self.assertEqual(names, {'manifest.json', 'plugin.py', 'README.md', 'USAGE.md'})

    def test_inspect_does_not_install_or_execute(self):
        before = set(p.name for p in (self.root / 'plugins').iterdir())
        info = self.host.inspect(str(self.zip), '本机用户')
        after = set(p.name for p in (self.root / 'plugins').iterdir())
        self.assertEqual(before, after)
        self.assertTrue(info['already_installed'])  # 同名包已存在，仅提示，不改动
        self.assertIn('尚未安装', info['notes'])

    def test_inspect_rejects_non_admin(self):
        with self.assertRaises(PermissionError):
            self.host.inspect(str(self.zip), '协作演示员')

    def test_inspect_rejects_bad_zip(self):
        bad = self.root / 'bad.zip'
        bad.write_bytes(b'not a zip')
        with self.assertRaises(ValueError):
            self.host.inspect(str(bad), '本机用户')

    def test_inspect_rejects_missing_manifest(self):
        bad = self.root / 'nomf.zip'
        with zipfile.ZipFile(bad, 'w') as z:
            z.writestr('plugin.py', 'x = 1\n')
        with self.assertRaises(ValueError):
            self.host.inspect(str(bad), '本机用户')

    def test_generated_builtin_packages_include_usage(self):
        for pid in FOUR:
            zpath = self.root / (pid + '.zip')
            subprocess.run(
                [sys.executable, '-B', str(BASE / 'tools' / 'plugin_dev.py'),
                 'pack', str(BASE / 'plugins' / pid), str(zpath)],
                check=True, capture_output=True,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            with zipfile.ZipFile(zpath) as z:
                names = set(z.namelist())
                self.assertIn('manifest.json', names, pid)
                self.assertIn('plugin.py', names, pid)
                self.assertIn('USAGE.md', names, pid)
                self.assertIn('README.md', names, pid)
                usage = z.read('USAGE.md').decode('utf-8')
                self.assertIn('使用说明书', usage, pid)


if __name__ == '__main__':
    unittest.main()
