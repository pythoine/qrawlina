#!/usr/bin/env python3
"""Real Qt integration gates; no network and isolated configuration."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PyQt6.QtWidgets import QApplication, QMessageBox
except ImportError:
    QApplication = None
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@unittest.skipIf(QApplication is None, 'PyQt6 unavailable')
class QtDiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.env = patch.dict(os.environ, {'HOME': cls.home.name, 'USERPROFILE': cls.home.name})
        cls.env.start()
        from qrawlina import qrawlina
        from qrawlina import crash_diagnostics
        cls.module, cls.cd = qrawlina, crash_diagnostics
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.home.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'diagnostic.log'
        self.diag = self.cd.Diagnostics(self.path)
        for module in (self.cd, self.module):
            p = patch.object(module, 'DIAGNOSTICS', self.diag)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.diag.finish, 1)

    def launch(self):
        return self.cd.launch(['--qrawlina-smoke-test'], loader=lambda: self.module)

    def test_qapplication_construction_failure(self):
        with patch.object(self.module, 'QApplication', side_effect=RuntimeError('injected Qt failure')):
            with self.assertRaisesRegex(RuntimeError, 'injected Qt failure'):
                self.launch()
        text = self.path.read_text()
        self.assertIn('QT constructing QApplication', text)
        self.assertNotIn('QT QApplication constructed', text)
        self.assertIn('Traceback', text)
        self.assertIn('FAILED EXIT code=1', text)

    def test_window_construction_failure(self):
        with patch.object(self.module, 'QApplication', return_value=self.app), patch.object(self.module, 'QrawlinaWindow', side_effect=RuntimeError('injected window failure')):
            with self.assertRaisesRegex(RuntimeError, 'injected window failure'):
                self.launch()
        text = self.path.read_text()
        self.assertIn('QT constructing main window', text)
        self.assertIn('injected window failure', text)
        self.assertIn('FAILED EXIT code=1', text)

    def test_smoke_exit_markers(self):
        with patch.object(self.module, 'QApplication', return_value=self.app):
            self.assertEqual(self.launch(), 0)
            with patch.object(self.module, '_run_gui_smoke_test', return_value=2):
                self.assertEqual(self.launch(), 2)
        text = self.path.read_text()
        self.assertIn('SMOKE TEST completed code=0', text)
        self.assertIn('CLEAN EXIT code=0', text)
        self.assertIn('SMOKE TEST completed code=2', text)
        self.assertIn('ORDERLY EXIT code=2', text)

    def test_worker_failure_and_single_fatal_log(self):
        self.diag.install()
        window = self.module.QrawlinaWindow()
        self.addCleanup(window.close)
        window.clear_log()
        worker = self.module.CrawlThread('https://example.org/', self.temp.name, 1, {'html'})
        with patch.object(self.module, 'SiteCrawler', side_effect=RuntimeError()):
            worker.run()
        self.assertTrue(worker.failed)
        self.assertEqual(worker.error_message, 'RuntimeError')
        self.assertIn('Traceback', worker.error_traceback)
        window.worker = worker
        window.automatic_full_export_action.setChecked(True)
        with patch.object(QMessageBox, 'critical') as failure:
            window._worker_finished()
            failure.assert_called_once()
        self.assertIsNone(window.worker)
        self.assertEqual(window.error_log.toPlainText().count('Fatal error: RuntimeError'), 1)
        self.assertEqual((Path(self.temp.name) / 'qrawlina-crawl-log.txt').read_text().count('Fatal error: RuntimeError'), 1)
        self.assertIn('CrawlThread unexpected failure', self.path.read_text())


if __name__ == '__main__':
    unittest.main(verbosity=2)
