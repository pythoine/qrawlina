#!/usr/bin/env python3
"""Real Qt configuration and smoke flag tests (isolated home)."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication
except ImportError:
    QApplication = None
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

@unittest.skipIf(QApplication is None, 'PyQt6 unavailable')
class QtMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from qrawlina import qrawlina
        cls.module = qrawlina
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.home = Path(temp.name); root = self.home / '.config/brunonlinespace'
        self.source = root / 'crawlindo/crawlindo.conf'; self.target = root / 'qrawlina/qrawlina.conf'
        for name, value in [('CONFIG_DIRECTORY', self.target.parent), ('CONFIG_FILE', self.target), ('DEFAULT_DOWNLOAD_FOLDER', self.home / 'Downloads/Qrawlina'), ('LEGACY_EXP9_CONFIG_FILE', root / 'Crawlindo/crawlindo.conf')]:
            p = patch.object(self.module, name, value); p.start(); self.addCleanup(p.stop)
        p = patch.dict(os.environ, {'HOME': str(self.home), 'USERPROFILE': str(self.home)}); p.start(); self.addCleanup(p.stop)

    def window(self):
        w = self.module.QrawlinaWindow()
        def close():
            w._wait_discovery_on_exit(); w.close(); self.app.processEvents()
        self.addCleanup(close)
        return w

    def test_migrated_custom_root_and_unknown_keys(self):
        self.source.parent.mkdir(parents=True)
        s = QSettings(str(self.source), QSettings.Format.IniFormat)
        s.setValue('download_folder', str(self.home / 'custom')); s.setValue('workers', 7)
        s.setValue('future/key', 'keep'); s.sync(); before = self.source.read_bytes()
        w = self.window(); self.assertEqual(w.download_folder, str(self.home / 'custom'))
        self.assertEqual(w._speed_value(), 7); w._save_settings()
        self.assertEqual(w.settings.value('future/key'), 'keep'); self.assertEqual(self.source.read_bytes(), before)

    def test_missing_legacy_root_uses_old_default(self):
        self.source.parent.mkdir(parents=True); self.source.write_text('[General]\nworkers=7\n')
        w = self.window(); self.assertEqual(w.download_folder, str(self.home / 'Downloads/Crawlindo'))
        self.assertEqual(w.settings.value('download_folder'), w.download_folder)

    def test_failed_migration_does_not_shadow_legacy(self):
        self.source.parent.mkdir(parents=True); self.source.write_text('[General]\nworkers=7\n')
        with patch.object(self.module, 'migrate_config', side_effect=OSError('injected')): w = self.window()
        self.assertTrue(w._migration_failed); w._save_settings(); self.assertFalse(self.target.exists())
        self.assertIn('workers=7', self.source.read_text())

    def test_both_smoke_flags(self):
        for flag in ('--qrawlina-smoke-test', '--crawlindo-smoke-test'):
            with patch.object(self.module, 'QApplication', return_value=self.app) as construct, patch.object(self.module, '_run_gui_smoke_test', return_value=0) as smoke:
                self.assertEqual(self.module.main([flag]), 0); self.assertEqual(construct.call_args.args[0], [sys.argv[0]])
                smoke.assert_called_once_with(self.app)

if __name__ == '__main__': unittest.main(verbosity=2)
