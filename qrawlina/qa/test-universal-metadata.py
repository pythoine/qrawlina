"""Application-owned source contract QA; never imported at runtime."""
from __future__ import annotations

import ast
import hashlib
import json
import re
import shutil
import struct
import sys
import tempfile
import unittest
import unicodedata
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPONENT = 'suite-pythoine-component.json'
CHECKSUMS = 'qrawlina/SOURCE_MANIFEST.sha256'
ICON = 'qrawlina/assets/hicolor/1024x1024/apps/qrawlina.png'
VERSION = '0.3.5'
EXPECTED = {
    'id': 'qrawlina', 'name': 'Qrawlina', 'version': VERSION,
    'publisher_id': 'brunonlinespace', 'portable_command': ['main.py'],
    'icon': ICON, 'description': 'A lightweight same-site website crawler and file downloader.',
    'repository': 'https://github.com/pythoine/qrawlina',
    'desktop_id': 'io.github.brunonlinespace.qrawlina',
    'appstream_id': 'io.github.brunonlinespace.qrawlina',
    'component_kind': 'extension',
    'capabilities': {'routing': False, 'open': False, 'create': False},
    'extensions': [],
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_path(path):
    parts = path.split('/')
    require(all(p and p not in ('.', '..') and not p.endswith((' ', '.'))
                and not any(ord(c) < 32 or ord(c) == 127 or c in '\\:<>"|?*' for c in p)
                and not re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])', p.split('.')[0])
                for p in parts), f'Unsafe or ambiguous path: {path!r}')
    return unicodedata.normalize('NFC', path).casefold()


def unique_json(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def literal_constant(file, name):
    tree = ast.parse(file.read_text(encoding='utf-8'))
    values = [ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)]
    require(len(values) == 1, f'Expected one constant {name} in {file.name}')
    return values[0]


def check_png(path):
    # Check the owned PNG's signature, chunk lengths, CRC, required image
    # chunks and dimensions without adding a runtime image-library dependency.
    data = path.read_bytes()
    require(data.startswith(b'\x89PNG\r\n\x1a\n'), 'Invalid PNG signature')
    pos, seen = 8, []
    while pos < len(data):
        require(pos + 12 <= len(data), 'Truncated PNG chunk')
        size, kind = struct.unpack_from('>I4s', data, pos)
        end = pos + 12 + size
        require(end <= len(data), 'Truncated PNG data')
        chunk = data[pos+8:end-4]
        require(zlib.crc32(kind + chunk) == struct.unpack_from('>I', data, end-4)[0], 'Invalid PNG CRC')
        if not seen:
            require(kind == b'IHDR' and size == 13, 'Invalid PNG header')
            require(struct.unpack_from('>II', chunk) == (1024, 1024), 'Unexpected icon dimensions')
        else:
            require(kind != b'IHDR', 'Duplicate PNG header')
        seen.append(kind)
        pos = end
        if kind == b'IEND':
            require(size == 0 and pos == len(data), 'Invalid PNG end')
            break
    require(b'IDAT' in seen and seen[-1:] == [b'IEND'], 'Incomplete PNG')


def verify_source(root):
    """Strictly verify an immutable clean staged release, including exact coverage."""
    require({p.name for p in root.iterdir()} == {'README.md', 'main.py', 'qrawlina', COMPONENT}, 'Incorrect root layout')
    files, names = {}, set()
    for path in root.rglob('*'):
        rel = path.relative_to(root).as_posix()
        key = safe_path(rel)
        require(key not in names, f'Case/Unicode-ambiguous source path: {rel}')
        names.add(key)
        require(not path.is_symlink(), f'Symlink in issued source: {rel}')
        require(not any(part in {'__pycache__', 'packaging', 'build', 'dist', '.git'} for part in path.relative_to(root).parts)
                and path.suffix not in ('.pyc', '.pyo'), f'Non-release artifact: {rel}')
        if path.is_dir():
            continue
        require(path.is_file(), f'Nonregular source file: {rel}')
        files[rel] = path
    require({k for k in files if Path(k).name == 'SOURCE_MANIFEST.sha256'} == {CHECKSUMS}, 'Expected one authoritative checksum manifest')
    require({k for k in files if Path(k).name == COMPONENT} == {COMPONENT}, 'Expected one common component manifest')
    require(not any(Path(k).name in {'qrawlina.json', 'suite-pythoine.json'} for k in files), 'Legacy metadata remains')
    entries, seen = {}, set()
    for line in files[CHECKSUMS].read_text(encoding='utf-8').splitlines():
        match = re.fullmatch(r'([0-9a-fA-F]{64})  (.+)', line)
        require(match is not None, 'Malformed checksum entry')
        digest, rel = match.groups()
        key = safe_path(rel)
        require(key not in seen, f'Duplicate or ambiguous checksum path: {rel}')
        seen.add(key)
        entries[rel] = digest.lower()
    expected = set(files) - {CHECKSUMS}
    require(set(entries) == expected, f'Checksum inventory mismatch: missing={sorted(expected-set(entries))}, extra={sorted(set(entries)-expected)}')
    for rel, digest in entries.items():
        require(hashlib.sha256(files[rel].read_bytes()).hexdigest() == digest, f'Checksum mismatch: {rel}')
    meta = json.loads(files[COMPONENT].read_text(encoding='utf-8'), object_pairs_hook=unique_json)
    require(isinstance(meta, dict) and set(meta) == set(EXPECTED), 'Incorrect common metadata fields')
    for key, value in EXPECTED.items():
        require(meta[key] == value and type(meta[key]) is type(value), f'Incorrect metadata: {key}')
    require(all(value is False for value in meta['capabilities'].values()), 'Capabilities must be JSON false, not numeric zero')
    require(re.fullmatch(r'[a-z0-9_-]+', meta['id']) is not None, 'Unsafe component ID')
    require(meta['version'] == literal_constant(root/'qrawlina/crash_diagnostics.py', 'APP_VERSION'), 'Runtime version mismatch')
    require(meta['name'] == literal_constant(root/'qrawlina/qrawlina.py', 'APP_NAME'), 'Runtime name mismatch')
    require(meta['desktop_id'] == literal_constant(root/'qrawlina/qrawlina.py', 'DESKTOP_ID'), 'Runtime desktop ID mismatch')
    safe_path(meta['icon'])
    require(meta['icon'] in entries, 'Icon not covered')
    check_png(files[meta['icon']])
    return len(entries)


class UniversalMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'source'
        shutil.copytree(ROOT, self.root)
        self.manifest = self.root / CHECKSUMS
        self.component = self.root / COMPONENT

    def rewrite_hashes(self):
        self.manifest.write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(self.root).as_posix()}\n'
            for p in sorted(self.root.rglob('*')) if p.is_file() and p != self.manifest), encoding='utf-8')

    def reject(self, pattern):
        with self.assertRaisesRegex(ValueError, pattern):
            verify_source(self.root)

    def test_clean_source(self):
        self.assertEqual(verify_source(self.root), sum(p.is_file() for p in self.root.rglob('*'))-1)

    def test_modified_file(self):
        (self.root/'main.py').write_text('# altered\n')
        self.reject('Checksum mismatch')

    def test_missing_file(self):
        (self.root/'qrawlina/LICENSE').unlink()
        self.reject('inventory mismatch')

    def test_unlisted_file(self):
        (self.root/'qrawlina/extra.txt').touch()
        self.reject('inventory mismatch')

    def test_partial_manifest(self):
        self.manifest.write_text('\n'.join(self.manifest.read_text().splitlines()[1:])+'\n')
        self.reject('inventory mismatch')

    def test_duplicate_entry(self):
        text = self.manifest.read_text()
        self.manifest.write_text(text+text.splitlines()[0]+'\n')
        self.reject('Duplicate or ambiguous')

    def test_unsafe_paths(self):
        text = self.manifest.read_text()
        for path in ['/main.py', '../main.py', './main.py', 'qrawlina//x', 'qrawlina/../main.py', 'C:/main.py', 'qrawlina\\x', 'qrawlina/main.py.', 'qrawlina/CON.txt']:
            with self.subTest(path=path):
                self.manifest.write_text(text+'0'*64+'  '+path+'\n')
                self.reject('Unsafe or ambiguous path')

    def test_wrong_case_and_case_alias(self):
        text = self.manifest.read_text()
        self.manifest.write_text(text.replace('  main.py\n','  Main.py\n'))
        self.reject('inventory mismatch')
        self.manifest.write_text(text+'0'*64+'  Main.py\n')
        self.reject('Duplicate or ambiguous')

    def test_invalid_digest(self):
        text = self.manifest.read_text()
        self.manifest.write_text('z'+text[1:])
        self.reject('Malformed checksum')

    def test_conflicting_checksum_manifest(self):
        (self.root/'qrawlina/qa/SOURCE_MANIFEST.sha256').touch()
        self.reject('one authoritative')

    def test_duplicate_component_manifest(self):
        shutil.copy2(self.component, self.root/'qrawlina'/COMPONENT)
        self.reject('one common component')

    def test_legacy_metadata(self):
        (self.root/'qrawlina/qrawlina.json').write_text('{}')
        self.reject('Legacy metadata')

    def test_duplicate_json_key(self):
        self.component.write_text(self.component.read_text().replace('"id": "qrawlina",','"id": "qrawlina", "id": "qrawlina",'))
        self.rewrite_hashes()
        self.reject('Duplicate JSON key')

    def test_invalid_metadata(self):
        for key, value in [('component_kind', 'utility'), ('portable_command', ['python', 'main.py']), ('version', '0.0.0'), ('extensions', ['.pdf']), ('capabilities', {'routing': True, 'open': False, 'create': False}), ('icon', '../outside.png')]:
            with self.subTest(key=key):
                self.component.write_text(json.dumps({**EXPECTED, key: value}))
                self.rewrite_hashes()
                self.reject('Incorrect metadata')
        self.component.write_text(json.dumps({k:v for k,v in EXPECTED.items() if k != 'publisher_id'}))
        self.rewrite_hashes()
        self.reject('Incorrect common metadata fields')

    def test_runtime_identity_mismatch(self):
        path = self.root/'qrawlina/crash_diagnostics.py'
        path.write_text(path.read_text().replace('APP_VERSION = "0.3.5"', 'APP_VERSION = "0.0.0"'))
        self.rewrite_hashes()
        self.reject('Runtime version mismatch')

    def test_invalid_png(self):
        path = self.root/ICON
        data = bytearray(path.read_bytes())
        data[29] ^= 1
        path.write_bytes(data)
        self.rewrite_hashes()
        self.reject('Invalid PNG CRC')

    def test_symlink(self):
        path = self.root/'qrawlina/link.txt'
        try:
            path.symlink_to(self.root/'main.py')
        except (OSError, NotImplementedError):
            self.skipTest('Symlink creation unavailable')
        self.reject('Symlink')


if __name__ == '__main__':
    if sys.argv[1:] == ['--verify']:
        print(f'Universal metadata and checksum verification: PASS ({verify_source(ROOT)} covered files)')
    else:
        unittest.main(verbosity=2)
