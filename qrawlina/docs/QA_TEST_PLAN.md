# Qrawlina 0.3.5 QA test plan

## Automated source checks

From the directory containing `main.py`, run:

```bash
bash qrawlina/qa/static-qa.sh
PYTHONDONTWRITEBYTECODE=1 python3 qrawlina/qa/test-crawler-engine.py
PYTHONDONTWRITEBYTECODE=1 python3 qrawlina/qa/test-session-logs.py
PYTHONDONTWRITEBYTECODE=1 python3 qrawlina/qa/test-crash-diagnostics.py
PYTHONDONTWRITEBYTECODE=1 python3 qrawlina/qa/test-filesystem-discovery.py
PYTHONDONTWRITEBYTECODE=1 python3 qrawlina/qa/test-filesystem-reconciliation.py
```

Static QA checks Python syntax, the four-entry outer source layout, 0.3.5 application/common manifest identity, absence of bundled platform build directories, the frozen engine SHA-256 and User-Agent exception, the active workflow and sidebar contract, icon resources, worker and timestamped job wiring, dependency declarations, source cleanliness and exact root-relative manifest coverage including `README.md`, `main.py` and `suite-pythoine-component.json`. The original engine test assertions are unchanged; only the import path was adapted to the package namespace. It exercises default and selective saving, redirect preflight, base href, malformed links, query preservation, implicit netrc suppression, bounded retries, interrupted downloads, output collisions, oversized HTML, URL ceilings, IPv6, malformed ports and unsafe URLs.

With the declared dependencies installed, run the real application checks:

```bash
python3 -S main.py --version
QT_QPA_PLATFORM=offscreen python3 main.py --qrawlina-smoke-test
PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen python3 qrawlina/qa/test-session-logs-qt.py
PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen python3 qrawlina/qa/test-crash-diagnostics-qt.py
PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen python3 qrawlina/qa/test-filesystem-discovery-qt.py
PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen python3 qrawlina/qa/test-filesystem-reconciliation-qt.py
PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen python3 qrawlina/qa/test-config-migration-qt.py
```

Expected output is `Qrawlina 0.3.5` and `GUI smoke test passed.` respectively. Use an isolated HOME for smoke tests. Static source assertions and storage-only tests are not substitutes for executing Qt; an unavailable PyQt6 runtime skips the Qt integration tests and is not a pass. Platform packaging is maintained externally; no AppImage/Windows build is supplied here. External builders must independently validate metadata, dependencies, smoke tests and generated binaries.

## Interactive Fedora KDE regression checks

1. Main menu order: File → View → Crawl → Help. File: Open Downloads Folder (Ctrl+O), Choose Downloads Folder… (Ctrl+Shift+O), separator, Exit (Ctrl+Q).
2. View: Configuration (Ctrl+Alt+C), Review (Ctrl+Alt+R), Status Bar (Ctrl+Alt+S), separator, Default Review (Downloaded Files, Errors, Activity), Layout (Configuration — Top, Bottom, separator, Left Sidebar, Right Sidebar). Check exclusive selection in both submenus.
3. Crawl: Source… (Ctrl+S), separator, Download Types…, Workers…, separator, Start Crawl (F5), Stop Crawl (Shift+F5), separator, Clear This Log (Ctrl+Del), Export Crawl Logs (Automatic Full Export, separator, Export Full Log Now… Ctrl+E, Export Error Log Now…). Check existing Markopad-style icons, including Exit. Help: Documentation (F1), separator, Keyboard Shortcuts (Ctrl+Shift+/), separator, GitHub Repository, Report an Issue, separator, About Qrawlina.
4. SOURCE and PROGRESS remain fixed; Configuration/Review independently hideable. Test all four layouts, short-window vertical sidebar scrolling, sidebar floor and remembered width, and the menu-less Start/Stop button. Source field accepts HTTP(S) drag/drop without auto-start; Enter starts a crawl.
5. Workers accepts 1–32; dialog and selector agree. Download types persist; HTML discovery works without saving HTML. Check Start/Stop, completion, safety-limit messaging and closing during a crawl.
6. Review tabs can be reordered and persist. Default Review selection is independent of ordering. Downloaded Files is read-only/searchable with Name, Size, Type, Downloaded columns; file timestamps represent mtime. Check live additions and folder changes.
7. Activity and Errors display at most 5,000 blocks each. Both exports use complete temporary session storage when healthy. Verify 12,000 errors export in order despite the widget cap; 100,000 mixed records, multiline and Unicode preservation, repeated exports, cancellation, snapshot after destination confirmation, clear/new-crawl reset of both histories, and automatic full export on completion/stop/failure/stop-and-exit. Inject creation/write/read/destination faults; require explicit partial warnings and no silent automatic partial output. Verify normal close releases both temporary streams. Measure large-export latency on the target system.
8. About reports 0.3.5. Help → Documentation opens `qrawlina/docs/README.md`; verify keyboard shortcuts and unchanged branding. Confirm existing settings are retained, including root, geometry, layout, visibility, worker count, types, sidebar width and Review preferences.
9. Configuration path: `~/.config/brunonlinespace/qrawlina/qrawlina.conf`; POSIX modes 0700/0600 attempted. Fresh-install default download root: `~/Downloads/Qrawlina/`. Migrated roots remain unchanged. Each run uses a local-time `YYYYMMDD-HHMMSS` job folder (if it already exists, the app asks the user to wait a second and retry); the selected root stays the persistent parent. The engine attempts to write `crawlindo-errors.txt` inside the job folder on per-URL failure.
10. Verify diagnostic session header reports 0.3.5, and normal event-loop shutdown records CLEAN EXIT when the diagnostic stream is available. Verify early import and Qt-construction errors, worker traceback capture, empty-message failure handling, hook delegation/restoration, permissions, redaction, write faults and successful/failed smoke-test finalisation. Native faults are best effort; use an isolated process for destructive fault tests.

## Filesystem discovery gates

The headless suite exercises real 1,000, 10,000, 50,000 and 100,000-file temporary datasets, immutable bounded batches, full-queue and traversal cancellation, exclusions, Unicode, missing/empty roots, symlink containment, permissions and disappearing files. It records scan-to-first-batch and total scan times, not window startup or GUI responsiveness. The Qt suite exercises startup while discovery is gated, progressive insertion, live-update precedence, current search, rapid folder selection with stale batches, missing/incomplete notices, crawl Start/Stop concurrently, closing during discovery and a 100,000-file tree/heartbeat measurement. Measure actual time to visible/usable window, first file, full population, folder switch, p95 event-loop latency (target <100 ms on documented reference system), peak process memory and cancellation latency. Check sort order, selection, tab/focus, and Stop-and-exit with both workers active. Do not treat skipped Qt tests as passes. Final sorting, full reconciliation key snapshots, large structural transitions and blocked filesystem calls remain latency risks.

## Reconciliation and closure gates

Verify no full scan is requested on Start; success/stop/failure reconcile only the actual job. Test 100 completed files with 100,000 historical files, individual inspection without enumeration, scope validation, symlink safety, bounded/coalesced requests and request freshness. Real Qt tests verify same-root item identity, selection/expansion, scoped deletion, incomplete-scan preservation, file/directory transitions and completion scopes. Further interactive tests must measure scroll/focus preservation, queue overflow recovery, two-lane shutdown, cancellation and p95 heartbeat. The source-level lifecycle checks are not a substitute for real Qt. See TECHNICAL_CLOSURE_AUDIT.md for dispositions and outstanding validation.

The HTTP User-Agent remains `crawlindo/0.1.1 (+https://github.com/brunonlinespace)` deliberately to preserve engine byte identity. This is not a claim that the application is 0.1.1. Interactive acceptance remains pending until tested by the user.

## Rebranding gates

Run `PYTHONDONTWRITEBYTECODE=1 python3 qrawlina/qa/test-config-migration.py`. Verify all configuration keys (including unknown ones), existing Qrawlina preference protection, legacy path retention, failure/retry and no writes from version queries. Verify both smoke flags and migrated/default roots in real Qt. Check all 43 original asset byte hashes against Crawlindo 0.2.7. Repository destination remains proposed; native acceptance remains deferred.

## Universal entry-point validation (introduced in 0.3.1)

Run `PYTHONDONTWRITEBYTECODE=1 python3 qrawlina/qa/test-universal-entry-point.py`. Verify import safety, canonical normal imports, all version launch paths, side-effect-free version reporting, spaces/Unicode paths and source-independent package import. The package test does not certify native freezing. Validate generic PyInstaller analysis of root main.py, resource collection, native OneFile/OneDir, AppImage and Flatpak builds separately; record unavailable targets. The root component manifest and common checksum paths are supplied by 0.3.2; native acceptance remains pending.

## Universal metadata validation (0.3.2)

From the source root, run `sha256sum --check qrawlina/SOURCE_MANIFEST.sha256` and `PYTHONDONTWRITEBYTECODE=1 python3 qrawlina/qa/test-universal-metadata.py --verify`. Run the same test script without `--verify` for disposable-copy fault injection. Verify exactly one root component manifest, no legacy JSON, matching runtime identity and version, owned PNG, false document capabilities, and complete safe checksum paths. The strict verifier rejects symlinks, duplicate/case-ambiguous paths, malformed digests, extra/missing files and conflicting manifests; it expects a clean immutable staged source tree. Do not mistake hash verification for authenticity. Repository destination and consumer acceptance of `utility` and `appstream_id` remain open. Validate actual generic desktop/AppStream generation (including `appstreamcli validate --no-net`), Windows resources, Flatpak installation/upgrade and Suite recognition/restore/routing separately; no factory changes are included.
