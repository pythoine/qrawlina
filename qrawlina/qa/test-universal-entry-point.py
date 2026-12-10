#!/usr/bin/env python3
"""Source-level entry contract tests; not native freezer certification."""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PROGRAM = ROOT / 'qrawlina'
EXPECTED = 'Qrawlina 0.3.5\n'


class EntryPointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / 'home'
        self.home.mkdir()
        self.env = {**os.environ, 'HOME': str(self.home), 'USERPROFILE': str(self.home),
                    'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': ''}
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'PYTHONFAULTHANDLER', 'PYTHONDEVMODE'):
            self.env.pop(key, None)

    def run_child(self, *args, cwd=None, env=None):
        return subprocess.run(args, cwd=cwd or self.home, env=env or self.env,
                              capture_output=True, text=True, timeout=20)

    def assert_version(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, EXPECTED)
        self.assertEqual(result.stderr, '')
        self.assertEqual(list(self.home.iterdir()), [])

    def test_imports_are_safe_and_namespaced(self):
        code = f'''import sys, threading
sys.path.insert(0, {str(ROOT)!r})
before = list(sys.path)
hooks = sys.excepthook, threading.excepthook
import main, qrawlina
from qrawlina import crash_diagnostics as cd
assert sys.path == before
assert hooks == (sys.excepthook, threading.excepthook)
assert not cd.DIAGNOSTICS.active
assert 'qrawlina.qrawlina' not in sys.modules
assert not any(x in sys.modules for x in ('PyQt6','requests','bs4','crawler_engine','crash_diagnostics'))
assert cd is sys.modules['qrawlina.crash_diagnostics']
assert callable(main.main)
'''
        result = self.run_child(sys.executable, '-S', '-c', code)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')
        self.assertEqual(list(self.home.iterdir()), [])

    def test_canonical_import_contract(self):
        launcher = ast.parse((ROOT / 'main.py').read_text())
        imports = [n for n in ast.walk(launcher) if isinstance(n, ast.ImportFrom)]
        self.assertTrue(any(n.module == 'qrawlina.crash_diagnostics' and n.level == 0 and
                            any(a.name == 'launch' for a in n.names) for n in imports))
        self.assertFalse(any(isinstance(n, ast.Attribute) and n.attr in {'is_file','path','exec','run_path'}
                             for n in ast.walk(launcher)))
        gui = ast.parse((PROGRAM / 'qrawlina.py').read_text())
        owned = {'crash_diagnostics','crawler_engine','session_logs','config_migration','filesystem_discovery'}
        qualified = {n.module for n in ast.walk(gui) if isinstance(n, ast.ImportFrom) and n.level == 1}
        self.assertTrue(owned <= qualified)
        self.assertFalse(any(n.level == 0 and n.module in owned for n in ast.walk(gui) if isinstance(n, ast.ImportFrom)))
        cd = ast.parse((PROGRAM / 'crash_diagnostics.py').read_text())
        launch = next(n for n in cd.body if isinstance(n, ast.FunctionDef) and n.name == 'launch')
        self.assertTrue(any(n.level == 1 and any(a.name == 'qrawlina' for a in n.names)
                            for n in ast.walk(launch) if isinstance(n, ast.ImportFrom)))

    def test_version_root_direct_and_module(self):
        for script in (ROOT / 'main.py', PROGRAM / 'qrawlina.py'):
            with self.subTest(script=script):
                self.assert_version(self.run_child(sys.executable, '-S', str(script), '--version'))
        env = {**self.env, 'PYTHONPATH': str(ROOT)}
        self.assert_version(self.run_child(sys.executable, '-S', '-m', 'qrawlina.qrawlina', '--version', env=env))

    @unittest.skipUnless(os.name == 'posix', 'POSIX executable and shell')
    def test_executable_and_portable(self):
        self.assertTrue(os.access(ROOT / 'main.py', os.X_OK))
        self.assert_version(self.run_child(str(ROOT / 'main.py'), '--version'))
        self.assert_version(self.run_child('sh', str(PROGRAM / 'portable/run-qrawlina.sh'), '--version'))

    def test_unicode_and_spaces(self):
        target = Path(self.temp.name) / 'Qrawlina — café source'
        shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        self.assert_version(self.run_child(sys.executable, '-S', str(target / 'main.py'), '--version'))
        self.assert_version(self.run_child(sys.executable, '-S', str(target / 'qrawlina/qrawlina.py'), '--version'))

    def test_version_with_archive_imported_package(self):
        # Python zip import verifies no physical package .py files are needed;
        # it does not certify PyInstaller or any native package.
        target = Path(self.temp.name) / 'launcher'
        target.mkdir()
        shutil.copy2(ROOT / 'main.py', target / 'main.py')
        archive = target / 'modules.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            for source in PROGRAM.glob('*.py'):
                z.write(source, f'qrawlina/{source.name}')
        self.assertFalse((target / 'qrawlina').exists())
        env = {**self.env, 'PYTHONPATH': str(archive)}
        self.assert_version(self.run_child(sys.executable, '-S', str(target / 'main.py'), '--version', env=env))
        result = self.run_child(sys.executable, '-S', str(target / 'main.py'), env=env)
        self.assertNotEqual(result.returncode, 0)
        log = (self.home / '.config/brunonlinespace/qrawlina/qrawlina-crash-diagnostic.log').read_text()
        self.assertIn('ModuleNotFoundError', log)
        self.assertIn('PyQt6', log)
        self.assertIn('FAILED EXIT code=1', log)
        self.assertEqual(log.count('=== Qrawlina 0.3.5 session'), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
