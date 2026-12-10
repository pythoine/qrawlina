#!/usr/bin/env python3
"""Dependency-free diagnostics regression and isolated launcher fault tests."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

PROGRAM = Path(__file__).resolve().parents[1]
ROOT = PROGRAM.parent
sys.path.insert(0, str(PROGRAM.parent))
from qrawlina import crash_diagnostics as cd


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'config' / cd.CRASH_DIAGNOSTIC_NAME
        self.diag = cd.Diagnostics(self.path)
        self.addCleanup(self.diag.finish, 1)

    def read(self):
        return self.path.read_text()

    def test_permissions_hooks_idempotence_and_clean_exit(self):
        self.path.parent.mkdir()
        self.path.write_text('old\n')
        self.path.chmod(0o644)
        old_main, old_thread = sys.excepthook, threading.excepthook
        self.diag.install()
        stream = self.diag.stream
        self.diag.install()
        self.assertIs(stream, self.diag.stream)
        self.diag.finish(0)
        self.diag.finish(0)
        self.assertTrue(stream.closed)
        self.assertIs(sys.excepthook, old_main)
        self.assertIs(threading.excepthook, old_thread)
        self.assertEqual(self.read().count('=== Qrawlina 0.3.5 session'), 1)
        self.assertEqual(self.read().count('CLEAN EXIT code=0'), 1)
        if os.name == 'posix':
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_hooks_delegate_and_record(self):
        with patch.object(sys, 'excepthook') as main, patch.object(threading, 'excepthook') as thread:
            self.diag.install()
            try:
                raise ValueError('https://alice:pw@example.org/p?token=private')
            except ValueError as exc:
                sys.excepthook(type(exc), exc, exc.__traceback__)
                main.assert_called_once()
                args = SimpleNamespace(exc_type=type(exc), exc_value=exc, exc_traceback=exc.__traceback__, thread=SimpleNamespace(name='test'))
                threading.excepthook(args)
                thread.assert_called_once_with(args)
            self.diag.finish(0)
        text = self.read()
        self.assertIn('unhandled main thread', text)
        self.assertIn('Python thread test', text)
        self.assertIn('Traceback (most recent call last)', text)
        self.assertNotIn('alice:pw', text)
        self.assertNotIn('token=private', text)
        self.assertNotIn('CLEAN EXIT', text)
        self.assertIn('EXIT AFTER UNHANDLED EXCEPTION', text)

    def test_storage_failure_and_truthful_console(self):
        with patch.object(self.diag, '_open', side_effect=PermissionError), contextlib.redirect_stderr(io.StringIO()) as console:
            self.diag.install()
            self.assertFalse(self.diag.record(ValueError, ValueError('bad'), None, context='test'))
            self.diag.finish(0)
        self.assertIn('could not record', console.getvalue())
        self.assertNotIn('Exception recorded in', console.getvalue())

    def test_short_write_and_closed_stream(self):
        self.diag.install()
        with patch.object(self.diag.stream, 'write', return_value=0):
            self.assertFalse(self.diag.write('record'))
        self.diag.finish(0)
        self.assertFalse(self.diag.write('record'))

    def test_write_and_flush_failure(self):
        self.diag.install()
        with patch.object(self.diag.stream, 'write', side_effect=OSError('full')):
            self.assertFalse(self.diag.write('record'))
        with patch.object(self.diag.stream, 'flush', side_effect=OSError('full')):
            self.assertFalse(self.diag.write('record'))

    def test_native_enable_failure_preserves_python_recording(self):
        with patch.object(cd.faulthandler, 'is_enabled', return_value=False), patch.object(cd.faulthandler, 'enable', side_effect=RuntimeError):
            self.diag.install()
        self.assertTrue(self.diag.record(RuntimeError, RuntimeError('test'), None, context='test'))
        self.diag.finish(0)
        self.assertIn('Native fault handler unavailable', self.read())

    def test_disable_failure_keeps_stream_until_retry(self):
        self.diag.install()
        if not self.diag.native_owned:
            self.skipTest('native handler externally enabled')
        stream = self.diag.stream
        with patch.object(cd.faulthandler, 'disable', side_effect=RuntimeError):
            self.diag.finish(1)
        self.assertFalse(stream.closed)
        self.diag.finish(1)
        self.assertTrue(stream.closed)

    def test_console_failure(self):
        with patch.object(sys, 'stderr', None), patch.object(sys, 'stdout', None):
            cd.write_console('test', error=True)
            cd.write_console('test')
        with patch.object(sys, 'stderr', io.StringIO()) as stream:
            stream.close()
            cd.write_console('test', error=True)

    def test_empty_exception_and_redaction(self):
        self.assertEqual(cd.exception_message(RuntimeError()), 'RuntimeError')
        self.assertEqual(cd.exception_message(ValueError('   ')), 'ValueError')
        self.assertEqual(cd.exception_message(ValueError('bad')), 'bad')
        for url in ['https://u:p@example.org?secret=123', 'https://example.org/x?sig=123#abc', 'https://u:p@example.org/path']:
            value = cd.redact(url)
            self.assertNotIn('123', value)
            self.assertNotIn('u:p', value)
        self.assertNotIn('private', cd.redact('Authorization: Bearer private'))

    def test_launch_failure_and_orderly_failure_code(self):
        with patch.object(cd, 'DIAGNOSTICS', self.diag):
            def broken():
                raise ImportError('injected dependency failure')
            with self.assertRaises(ImportError):
                cd.launch([], loader=broken)
            self.assertIn('FAILED EXIT code=1', self.read())
            self.assertIn('injected dependency failure', self.read())
            self.assertNotIn('CLEAN EXIT', self.read())
            self.assertEqual(cd.launch([], loader=lambda: SimpleNamespace(main=lambda _: 2)), 2)
            self.assertIn('ORDERLY EXIT code=2', self.read())

    def test_interrupted_launch(self):
        with patch.object(cd, 'DIAGNOSTICS', self.diag):
            def interrupted():
                raise KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                cd.launch([], loader=interrupted)
        self.assertIn('INTERRUPTED EXIT code=130', self.read())

    @unittest.skipUnless(os.name == 'posix', 'POSIX no-follow check')
    def test_symlink_target_rejected(self):
        self.path.parent.mkdir()
        victim = Path(self.temp.name) / 'victim'
        victim.write_text('untouched')
        self.path.symlink_to(victim)
        self.diag.install()
        self.assertIsNone(self.diag.stream)
        self.assertEqual(victim.read_text(), 'untouched')


class LauncherTests(unittest.TestCase):
    def invoke(self, command, home):
        env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home), 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': ''}
        env.pop('PYTHONFAULTHANDLER', None)
        env.pop('PYTHONDEVMODE', None)
        return subprocess.run(command, cwd=home, env=env, capture_output=True, text=True, timeout=20)

    def test_version_all_launchers_no_dependencies_or_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for script in [ROOT / 'main.py', PROGRAM / 'qrawlina.py']:
                result = self.invoke([sys.executable, '-S', str(script), '--version'], home)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), 'Qrawlina 0.3.5')
                self.assertFalse((home / '.config').exists())

    def test_missing_dependencies_both_launchers(self):
        for script in [ROOT / 'main.py', PROGRAM / 'qrawlina.py']:
            with tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp)
                result = self.invoke([sys.executable, '-S', str(script)], home)
                self.assertNotEqual(result.returncode, 0)
                log = (home / '.config/brunonlinespace/qrawlina' / cd.CRASH_DIAGNOSTIC_NAME).read_text()
                self.assertIn('ModuleNotFoundError', log)
                self.assertIn('PyQt6', log)
                self.assertIn('Traceback', log)
                self.assertIn('FAILED EXIT code=1', log)
                self.assertNotIn('CLEAN EXIT', log)
                self.assertEqual(log.count('=== Qrawlina 0.3.5 session'), 1)

    def test_real_thread_exception_in_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            code = f"import sys, threading; sys.path.insert(0, {str(PROGRAM.parent)!r}); from qrawlina import crash_diagnostics as c; c.DIAGNOSTICS.install(); t=threading.Thread(target=lambda: 1/0, name='fault-test'); t.start(); t.join(); c.DIAGNOSTICS.finish(0)"
            result = self.invoke([sys.executable, '-S', '-c', code], home)
            self.assertEqual(result.returncode, 0, result.stderr)
            log = (home / '.config/brunonlinespace/qrawlina' / cd.CRASH_DIAGNOSTIC_NAME).read_text()
            self.assertIn('Python thread fault-test', log)
            self.assertIn('ZeroDivisionError', log)
            self.assertIn('ZeroDivisionError', result.stderr)

    @unittest.skipUnless(os.name == 'posix', 'POSIX fault signal')
    def test_native_abort_in_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            code = f"import sys, os, resource; resource.setrlimit(resource.RLIMIT_CORE,(0,0)); sys.path.insert(0, {str(PROGRAM.parent)!r}); from qrawlina import crash_diagnostics as c; c.DIAGNOSTICS.install(); os.abort()"
            result = self.invoke([sys.executable, '-S', '-c', code], home)
            self.assertNotEqual(result.returncode, 0)
            log = (home / '.config/brunonlinespace/qrawlina' / cd.CRASH_DIAGNOSTIC_NAME).read_text()
            self.assertIn('Fatal Python error', log)
            self.assertNotIn('CLEAN EXIT', log)

    def test_module_import_no_side_effects(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            code = f'import sys, threading; sys.path.insert(0, {str(PROGRAM.parent)!r}); a=sys.excepthook; b=threading.excepthook; from qrawlina import crash_diagnostics; assert a is sys.excepthook and b is threading.excepthook'
            result = self.invoke([sys.executable, '-S', '-c', code], home)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((home / '.config').exists())

    @unittest.skipUnless(os.name == 'posix', 'portable shell launcher')
    def test_portable_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = self.invoke(['sh', str(PROGRAM / 'portable/run-qrawlina.sh'), '--version'], home)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'Qrawlina 0.3.5')
            self.assertFalse((home / '.config').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
