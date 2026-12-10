#!/usr/bin/env python3
"""Offscreen integration tests; requires the declared Qt runtime."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox
except ImportError:
    QApplication = None

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@unittest.skipIf(QApplication is None, 'PyQt6 unavailable')
class QtLogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.env = patch.dict(os.environ, {'HOME': cls.home.name, 'USERPROFILE': cls.home.name})
        cls.env.start()
        from qrawlina import qrawlina
        cls.module = qrawlina
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.home.cleanup()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.target = Path(self.directory.name) / 'log.txt'
        self.window = self.module.QrawlinaWindow()
        self.addCleanup(self.window.close)
        self.window.download_folder = self.directory.name
        self.window.clear_log()

    def export(self, action):
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.target), '')):
            action()

    def test_actual_widgets_and_complete_actions(self):
        w = self.window
        for i in range(12000):
            w._append_log(f'ERROR: {i}')
            w._append_log(f'SKIP: {i}')
        self.assertLessEqual(w.log.document().blockCount(), 5000)
        self.assertLessEqual(w.error_log.document().blockCount(), 5000)
        self.export(w.export_error_log_now)
        self.assertEqual(self.target.read_text(), ''.join(f'ERROR: {i}\n' for i in range(12000)))
        w.log_tabs.tabBar().moveTab(w._review_index('errors'), 0)
        self.export(w.export_full_log_now)
        self.assertEqual(self.target.read_text(), ''.join(f'ERROR: {i}\nSKIP: {i}\n' for i in range(12000)))
        with patch.object(QFileDialog, 'getSaveFileName', return_value=('', '')):
            w.export_error_log_now()
        self.assertEqual(w._session_logs.errors.count, 12000)
        w.clear_log()
        self.assertEqual(w._session_logs.errors.count, 0)
        self.assertEqual(w.log.toPlainText(), '')
        self.assertEqual(w.error_log.toPlainText(), '')
        with patch.object(QMessageBox, 'information') as info:
            w.export_error_log_now()
            info.assert_called_once()

    def test_snapshot_after_dialog_and_automatic_export(self):
        w = self.window
        w._append_log('ERROR: first')
        def save_dialog(*args):
            w._append_log('Fatal error: second\ncontinuation')
            return str(self.target), ''
        with patch.object(QFileDialog, 'getSaveFileName', side_effect=save_dialog):
            w.export_error_log_now()
        self.assertEqual(self.target.read_text(), 'ERROR: first\nFatal error: second\ncontinuation\n')
        job = Path(self.directory.name) / 'job'
        w.automatic_full_export_action.setChecked(False)
        w._automatic_export_session_log(job)
        self.assertFalse(job.exists())
        w.automatic_full_export_action.setChecked(True)
        w._automatic_export_session_log(job)
        target = job / 'qrawlina-crawl-log.txt'
        self.assertEqual(target.read_text(), self.target.read_text())
        w._session_logs.activity.close()
        w._automatic_export_session_log(job)
        self.assertIn('ERROR: Automatic full log export failed', w.error_log.toPlainText())
        self.assertEqual(target.read_text(), self.target.read_text())

    def test_partial_warning_and_decline(self):
        w = self.window
        w._session_logs.errors.close()
        w._append_log('ERROR: recent')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as warning:
            self.export(w.export_error_log_now)
            warning.assert_called_once()
        self.assertFalse(self.target.exists())
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.export(w.export_error_log_now)
        self.assertIn('[PARTIAL LOG:', self.target.read_text())
        self.assertIn('ERROR: recent', self.target.read_text())


if __name__ == '__main__':
    unittest.main(verbosity=2)
