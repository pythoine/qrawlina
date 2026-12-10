#!/usr/bin/env bash
set -euo pipefail
PROGRAM_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="$(cd -- "$PROGRAM_DIR/.." && pwd)"
CACHE="$(mktemp -d)"
trap 'rm -rf "$CACHE"' EXIT

PYTHONPYCACHEPREFIX="$CACHE" python3 -m py_compile \
  "$ROOT/main.py" "$PROGRAM_DIR/__init__.py" "$PROGRAM_DIR/qa/test-universal-entry-point.py" "$PROGRAM_DIR/qa/test-universal-metadata.py" "$PROGRAM_DIR/qrawlina.py" "$PROGRAM_DIR/crawler_engine.py" "$PROGRAM_DIR/qa/test-crawler-engine.py" \
  "$PROGRAM_DIR/crash_diagnostics.py" "$PROGRAM_DIR/qa/test-crash-diagnostics.py" "$PROGRAM_DIR/qa/test-crash-diagnostics-qt.py" \
  "$PROGRAM_DIR/session_logs.py" "$PROGRAM_DIR/qa/test-session-logs.py" "$PROGRAM_DIR/qa/test-session-logs-qt.py" \
  "$PROGRAM_DIR/filesystem_discovery.py" "$PROGRAM_DIR/qa/test-filesystem-discovery.py" "$PROGRAM_DIR/qa/test-filesystem-discovery-qt.py" \
  "$PROGRAM_DIR/qa/test-filesystem-reconciliation.py" "$PROGRAM_DIR/qa/test-filesystem-reconciliation-qt.py" \
  "$PROGRAM_DIR/config_migration.py" "$PROGRAM_DIR/qa/test-config-migration.py" "$PROGRAM_DIR/qa/test-config-migration-qt.py"

mapfile -t outer < <(find "$ROOT" -mindepth 1 -maxdepth 1 ! -name '__pycache__' -printf '%f\n' | sort)
expected=(README.md main.py qrawlina suite-pythoine-component.json)
[[ "${outer[*]}" == "${expected[*]}" ]] || { printf 'Unexpected outer tree: %s\n' "${outer[*]}" >&2; exit 1; }

# The crawling engine is the frozen 0.1.1 engine, byte-for-byte.
[[ "$(sha256sum "$PROGRAM_DIR/crawler_engine.py" | awk '{print $1}')" == "5df7c74a0e2328301c065fcc39cfc846945b75cce85333e3851eb099fb300f26" ]]
grep -q 'APP_USER_AGENT = "crawlindo/0.1.1' "$PROGRAM_DIR/crawler_engine.py"
grep -q 'APP_VERSION = "0.3.5"' "$PROGRAM_DIR/crash_diagnostics.py"
grep -q '"version": "0.3.5"' "$ROOT/suite-pythoine-component.json"

# Workflow-first interface contract.
python3 - "$PROGRAM_DIR/qrawlina.py" <<'PY'
from pathlib import Path
import ast, sys
s=Path(sys.argv[1]).read_text(encoding='utf-8')
ast.parse(s)
need = [
    'class WebsiteLinkEdit(QLineEdit):',
    'class QrawlinaWindow(_QrawlinaLegacyWindow):',
    'self._section_heading("SOURCE"',
    'QLabel("Insert website link:"',
    'self._section_heading("CONFIGURATION"',
    'self._section_heading("REVIEW"',
    'self._section_heading("PROGRESS"',
    'self.log_tabs.setMovable(True)',
    '"Configuration", self.toggle_configuration, "Ctrl+Alt+C"',
    '"Review", self.toggle_review, "Ctrl+Alt+R"',
    '"Status Bar", self.toggle_status_bar, "Ctrl+Alt+S"',
    '"Source…", self.show_source_dialog, "Ctrl+S"',
    '"Configuration — Top"', '"Configuration — Bottom"',
    '"Configuration — Left Sidebar"', '"Configuration — Right Sidebar"',
    'self.configuration_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)',
    'self._configuration_scrollbar_reserve',
    'WebsiteLinkEdit._website_link_from_mime',
    '"Downloaded Files"', '"Errors"', '"Activity"',
    '"Clear This Log"', '"Export Crawl Logs"', '"Automatic Full Export"',
    '"Export Full Log Now…"', '"Export Error Log Now…"',
    'self.destination_heading = self._section_heading("SAVING"',
    'self.logs_heading = self._section_heading("LOGS"',
    'self.output_heading = self._section_heading("CRAWL"',
]
for token in need:
    assert token in s, token
# New shell is the class used by main/smoke, while legacy implementation stays only as a behavior reservoir.
assert s.index('class QrawlinaWindow(_QrawlinaLegacyWindow):') < s.index('def _run_gui_smoke_test')
PY

# Sidebar safety, stateful-button and post-crash diagnostics.
grep -q 'SIDEBAR_MIN_WIDTH = 320' "$PROGRAM_DIR/qrawlina.py"
grep -q 'def _sidebar_minimum_width(self) -> int:' "$PROGRAM_DIR/qrawlina.py"
grep -q 'self.configuration_slot.setMinimumWidth(sidebar_min)' "$PROGRAM_DIR/qrawlina.py"
grep -q 'QToolButton#crawlStartStopButton::menu-indicator' "$PROGRAM_DIR/qrawlina.py"
grep -q 'self.crawl_toggle_button.setMenu(None)' "$PROGRAM_DIR/qrawlina.py"
grep -q 'CRASH_DIAGNOSTIC_NAME = "qrawlina-crash-diagnostic.log"' "$PROGRAM_DIR/crash_diagnostics.py"
grep -q 'faulthandler.enable(file=self.stream, all_threads=True)' "$PROGRAM_DIR/crash_diagnostics.py"
grep -q 'sys.excepthook, threading.excepthook = main_hook, thread_hook' "$PROGRAM_DIR/crash_diagnostics.py"
[[ -f "$PROGRAM_DIR/docs/SIDEBAR_CRASH_DIAGNOSTICS_EXP1_AUDIT.md" ]]

# Markopad-style comparable icon family is complete for all bundled Qrawlina glyphs.
[[ -d "$PROGRAM_DIR/assets/markopad-icons/light" ]]
[[ -d "$PROGRAM_DIR/assets/markopad-icons/dark" ]]
for name in about delete-text documentation exit find github insert-link issue new open-folder open properties save-as shortcuts; do
  [[ -f "$PROGRAM_DIR/assets/markopad-icons/light/$name.png" ]]
  [[ -f "$PROGRAM_DIR/assets/markopad-icons/dark/$name.png" ]]
done
grep -q 'ASSET_DIR / "markopad-icons"' "$PROGRAM_DIR/qrawlina.py"
grep -q 'self.source_action.setIcon(self._custom_icon("insert-link"))' "$PROGRAM_DIR/qrawlina.py"
grep -q 'self.download_types_action.setIcon(self._custom_icon("new"))' "$PROGRAM_DIR/qrawlina.py"
grep -q 'self.workers_action.setIcon(self._custom_icon("find"))' "$PROGRAM_DIR/qrawlina.py"

# Existing crawler security/resource invariants remain present in untouched engine.
grep -q 'MAX_URL_LENGTH = 8192' "$PROGRAM_DIR/crawler_engine.py"
grep -q 'MAX_REDIRECTS = 10' "$PROGRAM_DIR/crawler_engine.py"
grep -q 'MAX_HTML_BYTES = 25 \* 1024 \* 1024' "$PROGRAM_DIR/crawler_engine.py"
grep -q 'MAX_DOWNLOAD_BYTES = 2 \* 1024 \* 1024 \* 1024' "$PROGRAM_DIR/crawler_engine.py"
grep -q 'DEFAULT_MAX_URLS = 100_000' "$PROGRAM_DIR/crawler_engine.py"
grep -q 'allow_redirects=False' "$PROGRAM_DIR/crawler_engine.py"
grep -q 'os.replace(part_path, local_path)' "$PROGRAM_DIR/crawler_engine.py"
grep -q 'URLs containing embedded credentials are not supported' "$PROGRAM_DIR/crawler_engine.py"
grep -q '_NoImplicitNetrcAuth' "$PROGRAM_DIR/crawler_engine.py"

# Timestamped jobs and current download-type/worker settings are still wired to the stable CrawlThread.
grep -q 'job_started_at = datetime.now()' "$PROGRAM_DIR/qrawlina.py"
grep -Fq 'job_started_at.strftime("%Y%m%d-%H%M%S")' "$PROGRAM_DIR/qrawlina.py"
grep -q 'CrawlThread(url, str(job_folder)' "$PROGRAM_DIR/qrawlina.py"
grep -q 'download_types=self.download_types' "$PROGRAM_DIR/qrawlina.py"
grep -q 'spin.setRange(1, 32)' "$PROGRAM_DIR/qrawlina.py"

# Source-only distribution: do not leave a broken platform builder behind.
[[ ! -e "$PROGRAM_DIR/packaging" ]]
[[ ! -e "$PROGRAM_DIR/windows" ]]

# Syntax, dependency and application metadata gates.
bash -n "$PROGRAM_DIR/portable/run-qrawlina.sh"
bash -n "$PROGRAM_DIR/tools/print-tree.sh"
python3 - "$PROGRAM_DIR" <<'META'
import ast, json, sys
from pathlib import Path
p = Path(sys.argv[1])
assert not (p / 'qrawlina.json').exists()
m = json.loads((p.parent / 'suite-pythoine-component.json').read_text(encoding='utf-8'))
assert m['version'] == '0.3.5'
tree = ast.parse((p / 'crash_diagnostics.py').read_text(encoding='utf-8'))
app = (p / 'qrawlina.py').read_text(encoding='utf-8')
assert app.index('raise SystemExit(launch())') < app.index('from PyQt6.QtCore')
assert 'from .crash_diagnostics import APP_VERSION,' in app
assert 'from . import qrawlina as module' in (p / 'crash_diagnostics.py').read_text()
assert (p / '__init__.py').is_file()
launcher = (p.parent / 'main.py').read_text()
assert 'from qrawlina.crash_diagnostics import launch' in launcher
assert 'sys.path' not in launcher and '.is_file(' not in launcher
assert app.count('failed = worker.failed') == 2
assert 'class FilesystemThread(QThread):' in app
assert 'Queue(maxsize=QUEUE_BATCHES)' in app
assert 'worker.generation != self._discovery_generation' in app
assert 'worker.cancel.set()' in app
assert 'self._metadata_worker' in app
assert 'self._queue_job_reconciliation(job_folder)' in app
assert 'os.walk(' not in app
assert 'scan(self.root, self.cancel, self.output)' in app
assert (p / 'filesystem_discovery.py').is_file()
assert 'DIAGNOSTICS.record(type(exc), exc, exc.__traceback__,' in app
versions = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'APP_VERSION' for t in n.targets)]
assert versions == ['0.3.5']
assert (p / 'requirements.txt').read_text().splitlines() == ['PyQt6>=6.9,<7','requests>=2.33,<3','beautifulsoup4>=4.13,<5']
assert (p / 'docs/README.md').read_text().startswith('# Qrawlina 0.3.5\n')
public = (p.parent / 'README.md').read_text()
assert '# Qrawlina\n' in public and 'Current release: **0.3.5**' in public
assert m['repository'] == 'https://github.com/pythoine/qrawlina'
assert m['publisher_id'] == 'brunonlinespace'
assert m['repository'] in public and m['repository'] in app
assert 'Publisher: **brunonlinespace**' not in public
assert public.split('## Links\n\n', 1)[1].split('\n\n', 1)[0] == (
    '- Qrawlina: <https://github.com/pythoine/qrawlina>\n'
    '- Issues: <https://github.com/pythoine/qrawlina/issues>\n'
    '- Suite Pythoine: <https://github.com/pythoine/suite>\n'
    '- Publisher: <https://github.com/brunonlinespace/>')
assert 'tagline = QLabel("<b>Friendly. Fast. Focused</b>", dialog)' in app
assert 'f"<b>Configuration:</b> {html.escape(str(self.config_file))}<br><br>"' in app
assert 'Copyright © 2026 Bruno Machado (<a href="{PROFILE_URL}">brunonlinespace</a>)<br>' in app
assert 'github.com/suite-pythoine/qrawlina' not in app and 'github.com/suite-pythoine/qrawlina' not in public
assert 'github.com/brunonlinespace</a>' not in app
assert 'readme = PROGRAM_DIR / "docs" / "README.md"' in app
assert (p / 'assets/hicolor/256x256/apps/qrawlina.png').is_file()
assert not (p / 'README.md').exists()
assert (p / 'OFFICIAL_SOURCE.md').read_text().startswith('# Qrawlina 0.3.5 ')
for f in [p / 'qrawlina.py', p.parent / 'suite-pythoine-component.json', p / 'portable/run-qrawlina.sh', p.parent / 'main.py']:
    t=f.read_text()
    assert '0.1.3-exp1' not in t and 'packaging/' not in t, f
META

# No cache debris in deliverable tree.
if find "$ROOT" \( -path "$PROGRAM_DIR/build" -o -path "$PROGRAM_DIR/dist" \) -prune \
  -o \( -type d -name '__pycache__' -o -type f \( -name '*.pyc' -o -name '*.pyo' \) \) -print -quit | grep -q .; then
  echo 'Python cache debris detected.' >&2; exit 1
fi

# Verify complete clean source and metadata before running external hash check.
PYTHONDONTWRITEBYTECODE=1 python3 "$PROGRAM_DIR/qa/test-universal-metadata.py" --verify
(cd "$ROOT" && sha256sum --check --status qrawlina/SOURCE_MANIFEST.sha256)
# Run dependency-free logging regression tests as part of the release gate.
PYTHONDONTWRITEBYTECODE=1 python3 "$PROGRAM_DIR/qa/test-session-logs.py"
PYTHONDONTWRITEBYTECODE=1 python3 "$PROGRAM_DIR/qa/test-crash-diagnostics.py"
PYTHONDONTWRITEBYTECODE=1 python3 "$PROGRAM_DIR/qa/test-filesystem-discovery.py"
PYTHONDONTWRITEBYTECODE=1 python3 "$PROGRAM_DIR/qa/test-filesystem-reconciliation.py"
PYTHONDONTWRITEBYTECODE=1 python3 "$PROGRAM_DIR/qa/test-config-migration.py"
PYTHONDONTWRITEBYTECODE=1 python3 "$PROGRAM_DIR/qa/test-universal-entry-point.py"
PYTHONDONTWRITEBYTECODE=1 python3 "$PROGRAM_DIR/qa/test-universal-metadata.py"
printf 'Static QA: PASS\n' 
