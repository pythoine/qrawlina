#!/usr/bin/env python3
"""Standard-library regression tests for full and degraded session exports."""
import io
from pathlib import Path
import sys
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from qrawlina.session_logs import HistoryUnavailable, SessionLogs, LogHistory, CHUNK_SIZE


class FaultStream(io.BytesIO):
    def __init__(self, data=b'', fail_read=False, fail_write=False, short=False):
        super().__init__(data)
        self.fail_read, self.fail_write, self.short = fail_read, fail_write, short

    def read(self, n=-1):
        if self.fail_read:
            raise OSError('read fault')
        assert 0 <= n <= CHUNK_SIZE
        return super().read(n)

    def write(self, data):
        if self.fail_write:
            raise OSError('disk full')
        if self.short:
            return super().write(data[:2])
        return super().write(data)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'out.txt'
        self.logs = SessionLogs()
        self.addCleanup(self.logs.close)

    def text(self, history):
        history.export(self.path)
        return self.path.read_text(encoding='utf-8')

    def test_boundaries_and_12000_errors(self):
        for i in range(12000):
            self.logs.append(f'ERROR: {i}')
            self.logs.append(f'SKIP: error word {i}')
            if i + 1 in (1, 4999, 5000, 5001, 12000):
                self.assertEqual(self.text(self.logs.errors), ''.join(f'ERROR: {j}\n' for j in range(i+1)))
        self.assertEqual(self.text(self.logs.activity), ''.join(f'ERROR: {i}\nSKIP: error word {i}\n' for i in range(12000)))

    def test_100000_mixed_records_and_bounded_export_memory(self):
        import hashlib
        activity = hashlib.sha256(); errors = hashlib.sha256()
        for i in range(100000):
            record = ('ERROR: ' if i % 4 == 0 else 'HTML: ') + str(i) + 'x'*160
            self.logs.append(record)
            data = (record+'\n').encode()
            activity.update(data)
            if i % 4 == 0: errors.update(data)
        for history, expected in ((self.logs.activity, activity), (self.logs.errors, errors)):
            tracemalloc.start()
            try:
                history.export(self.path)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            print(f'{history.count} records, {self.path.stat().st_size} bytes, export peak Python allocation {peak} bytes')
            self.assertLess(peak, 2*1024*1024)
            with self.path.open('rb') as src:
                self.assertEqual(hashlib.file_digest(src, 'sha256').digest(), expected.digest())

    def test_multiline_unicode_and_classification(self):
        records = ['ERROR: café\nTraceback\nSKIP: part of error', 'Fatal error: 日本語\nsecond', 'SKIP: ERROR: ignored', 'Error report: x', 'HTML: café', 'ERROR: Automatic full log export failed — test']
        for record in records: self.logs.append(record)
        self.assertEqual(self.text(self.logs.errors), '\n'.join([records[i] for i in (0,1,5)])+'\n')
        self.assertEqual(self.text(self.logs.activity), '\n'.join(records)+'\n')

    def test_empty_repeated_snapshot_append_reset_and_close(self):
        self.assertEqual(self.logs.errors.count, 0)
        self.assertEqual(self.text(self.logs.errors), '')
        self.logs.append('ERROR: first')
        self.assertEqual(self.text(self.logs.errors), 'ERROR: first\n')
        self.logs.append('Fatal error: second')
        expected = 'ERROR: first\nFatal error: second\n'
        self.assertEqual(self.text(self.logs.errors), expected)
        self.assertEqual(self.text(self.logs.errors), expected)
        old = self.logs.errors.stream
        self.logs.reset()
        self.assertTrue(old.closed)
        self.assertEqual(self.path.read_text(), expected)
        self.assertEqual(self.logs.errors.count, 0)
        self.logs.append('ERROR: new')
        self.assertEqual(self.text(self.logs.errors), 'ERROR: new\n')
        stream = self.logs.activity.stream
        self.logs.close()
        self.assertTrue(stream.closed)

    def test_creation_failure_independent_stores_and_reset(self):
        with patch('qrawlina.session_logs.tempfile.TemporaryFile', side_effect=OSError('unavailable')):
            self.logs.reset()
        self.logs.append('ERROR: recent')
        with self.assertRaises(HistoryUnavailable): self.logs.errors.export(self.path)
        self.assertFalse(self.path.exists())
        self.logs.errors.export(self.path, recent='ERROR: recent')
        self.assertIn('[PARTIAL LOG:', self.path.read_text())
        self.assertIn('ERROR: recent', self.path.read_text())
        self.logs.reset()
        self.assertTrue(self.logs.errors.complete)

    def test_write_failure_and_short_write_preserve_committed_prefix(self):
        for short in (False, True):
            with self.subTest(short=short):
                self.logs.reset()
                history = self.logs.errors
                history.stream.close()
                history.stream = FaultStream()
                self.logs.append('ERROR: old')
                history.stream.short = short
                history.stream.fail_write = not short
                self.logs.append('ERROR: failed')
                self.logs.append('ERROR: recent')
                self.assertFalse(history.complete)
                self.assertTrue(self.logs.activity.complete)
                with self.assertRaises(HistoryUnavailable): history.export(self.path)
                history.export(self.path, recent='ERROR: failed\nERROR: recent')
                result = self.path.read_text()
                self.assertIn('[Retained storage prefix]\nERROR: old\n', result)
                self.assertIn('[Recent visible records; may overlap retained prefix]\nERROR: failed\nERROR: recent\n', result)

    def test_read_failure_and_unexpected_eof_preserve_destination(self):
        for fail_read in (True, False):
            self.logs.reset(); h = self.logs.errors
            self.logs.append('ERROR: old')
            h.stream.close(); h.stream = FaultStream(b'ER', fail_read=fail_read)
            self.path.write_text('original')
            with self.assertRaises(HistoryUnavailable): h.export(self.path)
            self.assertEqual(self.path.read_text(), 'original')
            self.assertFalse(h.complete)
            self.assertFalse(h.readable)
            h.export(self.path, recent='ERROR: old')
            self.assertIn('[Recent visible records only]', self.path.read_text())
            self.assertFalse(list(self.path.parent.glob('.crawlindo-log-*')))

    def test_closed_stream(self):
        self.logs.append('ERROR: old')
        self.logs.errors.stream.close()
        with self.assertRaises(HistoryUnavailable): self.logs.errors.export(self.path)
        self.logs.append('ERROR: new')
        self.logs.errors.export(self.path, recent='ERROR: new')
        self.assertIn('ERROR: new', self.path.read_text())

    def test_destination_failure_does_not_degrade_history(self):
        self.logs.append('ERROR: old')
        with self.assertRaises(OSError): self.logs.errors.export(self.path/'missing'/'out.txt')
        self.path.write_text('old destination')
        with patch('qrawlina.session_logs.os.replace', side_effect=OSError('destination failure')):
            with self.assertRaises(OSError): self.logs.errors.export(self.path)
        self.assertEqual(self.path.read_text(), 'old destination')
        self.assertTrue(self.logs.errors.complete)
        self.assertFalse(list(self.path.parent.glob('.crawlindo-log-*')))
        self.logs.append('ERROR: new')
        self.assertEqual(self.text(self.logs.errors), 'ERROR: old\nERROR: new\n')

    def test_destination_directory_not_replaced(self):
        self.path.mkdir()
        with self.assertRaises(OSError): self.logs.errors.export(self.path)
        self.assertTrue(self.path.is_dir())


if __name__ == '__main__': unittest.main(verbosity=2)
