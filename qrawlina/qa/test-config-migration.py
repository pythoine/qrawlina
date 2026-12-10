#!/usr/bin/env python3
"""Identity and non-destructive legacy configuration migration gates."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PROGRAM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAM.parent))
from qrawlina.config_migration import migrate_config
from qrawlina.filesystem_discovery import eligible_name


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.source = self.home / '.config/brunonlinespace/crawlindo/crawlindo.conf'
        self.target = self.home / '.config/brunonlinespace/qrawlina/qrawlina.conf'
        self.data = b'[General]\nlast_url=https://example.test\ndownload_folder=/some/custom/path\nworkers=7\nunknown_key=keep\n[Future]\noption=true\n'

    def legacy(self, data=None):
        self.source.parent.mkdir(parents=True, exist_ok=True)
        self.source.write_bytes(self.data if data is None else data)

    def test_fresh_install_no_files(self):
        self.assertFalse(migrate_config(self.source, self.target))
        self.assertFalse(self.target.parent.exists())

    def test_raw_copy_all_preferences_and_privacy(self):
        self.legacy()
        self.assertTrue(migrate_config(self.source, self.target))
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual(self.target.read_bytes(), self.data)
        if os.name == 'posix':
            self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.target.parent.stat().st_mode & 0o777, 0o700)
        self.target.write_bytes(b'new settings')
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertFalse(migrate_config(self.source, self.target))
        self.assertEqual(self.target.read_bytes(), b'new settings')

    def test_saved_legacy_default_and_old_diagnostics(self):
        root = self.home / 'Downloads/Crawlindo'
        root.mkdir(parents=True)
        (root / 'test.html').write_text('keep')
        data = ('[General]\ndownload_folder=' + str(root) + '\n').encode()
        self.legacy(data)
        log = self.source.parent / 'crawlindo-crash-diagnostic.log'
        log.write_text('historical')
        self.assertTrue(migrate_config(self.source, self.target))
        self.assertEqual(self.target.read_bytes(), data)
        self.assertEqual(log.read_text(), 'historical')
        self.assertEqual((root / 'test.html').read_text(), 'keep')
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_existing_target_wins_even_if_empty(self):
        self.legacy()
        self.target.parent.mkdir(parents=True)
        self.target.touch()
        self.assertFalse(migrate_config(self.source, self.target))
        self.assertEqual(self.target.read_bytes(), b'')

    def test_concurrent_target_creation(self):
        self.legacy()
        def race(src, dst):
            Path(dst).write_bytes(b'other process')
            raise FileExistsError()
        with patch('qrawlina.config_migration.os.link', side_effect=race):
            self.assertFalse(migrate_config(self.source, self.target))
        self.assertEqual(self.target.read_bytes(), b'other process')
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_failed_publication_can_retry(self):
        self.legacy()
        with patch('qrawlina.config_migration.os.link', side_effect=PermissionError('injected')):
            with self.assertRaises(PermissionError):
                migrate_config(self.source, self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertFalse(list(self.target.parent.iterdir()))
        self.assertTrue(migrate_config(self.source, self.target))

    def test_interrupted_copy_cleans_stage(self):
        self.legacy()
        def fail(src, dst):
            dst.write(b'incomplete')
            raise OSError('interrupted')
        with patch('qrawlina.config_migration.shutil.copyfileobj', side_effect=fail):
            with self.assertRaises(OSError):
                migrate_config(self.source, self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertFalse(list(self.target.parent.iterdir()))

    def test_destination_parent_not_directory(self):
        self.legacy()
        self.target.parent.write_text('not a directory')
        with self.assertRaises(OSError):
            migrate_config(self.source, self.target)
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_version_with_legacy_configuration(self):
        self.legacy()
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), PYTHONDONTWRITEBYTECODE='1')
        for script in (PROGRAM.parent / 'main.py', PROGRAM / 'qrawlina.py'):
            proc = subprocess.run([sys.executable, '-S', str(script), '--version'], env=env, capture_output=True, text=True, check=True)
            self.assertEqual(proc.stdout.strip(), 'Qrawlina 0.3.5')
            self.assertEqual(proc.stderr, '')
            self.assertFalse(self.target.parent.exists())
            self.assertEqual(self.source.read_bytes(), self.data)

    def test_both_automatic_log_names_excluded(self):
        for name in ('crawlindo-crawl-log.txt','qrawlina-crawl-log.txt','crawlindo-errors.txt','.crawlindo-part-1'):
            self.assertFalse(eligible_name(Path(name)))
        self.assertTrue(eligible_name(Path('document.html')))

if __name__ == '__main__':
    unittest.main(verbosity=2)
