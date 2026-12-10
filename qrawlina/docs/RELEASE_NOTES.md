# Qrawlina release notes

## Qrawlina 0.3.5 — repository and About corrective

Based on issued Qrawlina 0.3.4. Corrects the repository to https://github.com/pythoine/qrawlina, updates the About tagline, Configuration label and linked publisher credit, and moves the public README publisher credit into the ordered Links section with Qrawlina, Issues, Suite Pythoine and Publisher. Version and checksum updates accompany these changes. No crawling, appearance layout, artwork, dependencies or operational-module changes. Native and consumer acceptance remain pending.

## Qrawlina 0.3.4 — component classification corrective

Based on issued Qrawlina 0.3.3. Corrects `component_kind` from `utility` to `extension` as directed by the user. Document-routing capabilities and the empty extensions list are unchanged. Updates version references, metadata QA and source checksums only; the public README changes only in version. Native and consumer acceptance remain pending.

## Qrawlina 0.3.3 — public README and repository identity

Based on issued Qrawlina 0.3.2. Introduces the public root README in the established application-family style, relocates the existing technical README into `qrawlina/docs/`, updates Help → Documentation to that location, and sets the user-confirmed repository to https://github.com/suite-pythoine/qrawlina. Publisher remains brunonlinespace. Updates source layout QA and checksums; preserves all four frozen implementation modules, launcher, assets and dependencies. Native and consumer acceptance remain pending.

## Qrawlina 0.3.2 — universal identity and metadata

Based on issued Qrawlina 0.3.1. Replaces the legacy package JSON with the common root component manifest, explicitly declares AppStream identity and non-document capabilities, migrates the sole checksum list to complete source-root-relative POSIX paths, and adds strict metadata/inventory validation and disposable-copy regression tests. Runtime change is limited to the version constant; launcher, GUI, operational modules, dependencies and artwork remain unchanged. Repository, component category consumer acceptance and native packaging/Suite integration remain unverified.

## Qrawlina 0.3.1 — universal entry point

Based on issued Qrawlina 0.3.0. Root main.py uses a normal deferred package import without a physical GUI source-file check or search-path mutation. The minimal package initialiser, relative internal imports and shared diagnostic bootstrap preserve version-only and early diagnostic behaviour. Legacy direct script execution and the portable helper remain supported. Four frozen implementation modules and all artwork are unchanged. Native packaging and Qt acceptance remain unverified; root component metadata and common checksum conventions are deferred to 0.3.2.

## Qrawlina 0.3.0 — official rebranding

Direct successor to Crawlindo 0.2.7. Renames the application, GUI module, metadata, portable launcher and application-specific asset filenames without changing artwork. Introduces non-destructive legacy INI migration, new fresh-install download default, application-owned log names, historical log exclusions and a legacy smoke-test alias. The engine and session storage are byte-identical. No universal architecture migration, native packaging validation or live Qt acceptance is claimed.

## Crawlindo historical releases

## 0.2.7 — filesystem efficiency and technical closure candidate

Based on issued 0.2.6. Start no longer triggers a historical scan. Success, Stop and failure queue job-scoped reconciliation; a separate bounded metadata lane handles completed-download notifications. Same-root updates retain existing items and remove absent entries only after reliable scoped discovery. Root changes invalidate old work and clear obsolete items progressively. Pending work is bounded; saturation can coalesce to full discovery. Engine, session logging, artwork, launcher and dependencies are unchanged; diagnostic code changes only in version. Cumulative audit and target-runtime limitations are recorded in TECHNICAL_CLOSURE_AUDIT.md. Full Qt and interactive acceptance remain pending.

## 0.2.6 — startup responsiveness and asynchronous filesystem discovery

Based on issued 0.2.5. Queues local discovery until after window display, streams immutable bounded batches from a dedicated cancellable worker, progressively inserts tree records with current search, rejects stale generations after folder changes, and coordinates worker shutdown. Missing and incomplete scans are distinguished; live download notifications retain precedence over scan results. Existing full refresh triggers at Start and normal completion, synchronous individual live metadata reads, tree clear and final sorting remain. Frozen crawler, session logs, diagnostics (apart from version), assets and runtime requirements preserved. Interactive acceptance and live Qt performance validation are pending.

## 0.2.5 — diagnostic reliability and exception integrity

Based on issued 0.2.4. Installs dependency-free diagnostics before GUI/crawler imports, records startup stages and worker tracebacks, handles empty exception messages, delegates/restores exception hooks, hardens POSIX permissions and finalises diagnostic sessions on ordinary and exceptional exits. Version reporting needs no GUI dependencies. The crawler engine, session log module, assets, settings, appearance and synchronous file scans are unchanged. Interactive acceptance is pending.

## 0.2.4 — logging correctness and session history integrity

Based on issued 0.2.3. Separates complete disk-backed Activity and Error histories from the unchanged bounded views. Streams manual and automatic full exports, preserves logical multiline error records and explicitly distinguishes partial history from complete exports. Manual partial exports require consent and include labelled available records; automatic incomplete exports fail explicitly. Clear/new crawl reset both histories. Export staging protects existing files from failed copies. No engine, diagnostic, appearance, settings or filesystem scanning changes. Interactive acceptance is pending.

## 0.2.3 — source integrity and documentation consolidation

Based on approved canonical 0.1.3 (original archive identity 0.1.3-exp1). Corrects active release metadata, removes bundled packaging and its dependent Windows builder, reconciles current documentation and static QA, and regenerates the source manifest. The crawler engine, interface, artwork, settings, logging, diagnostics and filesystem scanning behaviour remain unchanged. The historical engine User-Agent remains at 0.1.1. Interactive acceptance is pending; the logging, diagnostics and performance findings remain scheduled for 0.2.4–0.2.7.

## Historical release entries

The following entries describe their original releases; their packaging and interface descriptions are not current instructions.

## 0.1.3-exp1
UI-only sidebar minimum-width protection, menu-less Start/Stop control, and persistent crash diagnostics; crawler engine unchanged.
# Crawlindo 0.1.2 release notes

This is a UI-only workflow experiment based on stable Crawlindo 0.1.1. The crawler engine is byte-for-byte unchanged. The interface adopts fixed SOURCE and PROGRESS zones, independently hideable Configuration/Review, Top/Bottom/Left/Right layouts, resizable scroll-safe sidebars, movable persistent review tabs, browser-link drag/drop, Source dialog, compact crawl/saving/log controls and Markopad-style comparable action icons.

See `UI_BACKPORT_EXP1_AUDIT.md` for the exact scope.

---

# Crawlindo 0.1.1 release notes

## Reliability, security and optimisation review

0.1.1 is a stabilization release based on the canonical 0.1.0 application. It deliberately keeps the established interface, official black-roundel globe-chameleon branding, selectable download types, timestamped job folders, workers control, inspector tabs, menu order and preferences location while hardening the crawler and packaging paths.

### Network boundary and URL handling

- redirects are now followed manually so every redirect target is checked against Crawlindo's same-site boundary **before** another HTTP request is sent;
- redirect loops are detected and redirect chains are capped at 10 hops;
- malformed links and malformed redirect targets are isolated instead of aborting processing of the containing HTML page;
- `<base href>` is respected when resolving relative links;
- URLs are capped at 8,192 characters and URL text containing control characters is rejected;
- embedded URL credentials (`user:password@host`) are rejected rather than silently discarded or written to history/logs;
- IPv6 URLs are canonicalised with the required bracketed host syntax;
- query parameter order/content is preserved instead of being sorted or stripping tracking-like keys, avoiding breakage of signed/order-sensitive URLs;
- conventional `www`/non-`www` equivalence is no longer fabricated for IP-address targets;
- Requests is prevented from silently attaching matching `~/.netrc` credentials because Crawlindo has no authentication UI; environment proxy/CA behavior remains available;
- attacker-controlled `Retry-After` values cannot park a worker for minutes/hours: 429 is reported directly and transient 5xx retries use only the local short backoff.

### Resource and filesystem safety

- HTML bodies are streamed with a 25 MiB decoded-size ceiling before Beautiful Soup parsing;
- non-HTML downloads are streamed with a 2 GiB per-file ceiling;
- one crawl can queue at most 100,000 unique URLs and one HTML page contributes at most 10,000 discovered links;
- streamed files are written to hidden temporary siblings and atomically replaced only after a complete successful transfer, so stop/network failures do not leave corrupt final files;
- output-name collision handling now expands a SHA-256 suffix deterministically when necessary and avoids intentionally overwriting pre-existing files in a supplied engine output directory;
- Windows reserved device names such as `CON`, `NUL`, `COM1` and `LPT1` are made safe when used as URL path components;
- existing output-path containment checks continue to resolve path components before accepting a write target.

### GUI and session efficiency

- worker progress delivery is throttled to roughly 10 updates/second so very fast crawls cannot flood the Qt event queue;
- HTML buffering/parsing is limited to four concurrent pages even when network worker count is higher, bounding Beautiful Soup peak memory pressure;
- thread-local HTTP sessions use small per-thread connection pools instead of multiplying the full worker count into every adapter;
- the Downloaded Files tree suspends sorting while a full tree is rebuilt;
- live additions no longer re-walk the whole tree when the search box is empty;
- the full-session export log now uses anonymous/delete-on-close temporary storage rather than a named orphan-prone temporary log file;
- POSIX preference directories/files are hardened to mode `0700`/`0600` where the filesystem permits it;
- reaching the crawl URL ceiling is explicitly reported in the completion state.

### Dependency and packaging hygiene

- the Requests minimum is raised to `2.33` while retaining the `<3` compatibility ceiling;
- the canonical PyInstaller spec explicitly excludes unused Qt PDF, PrintSupport and WebEngine modules and disables UPX, leaving AppImage compression to AppImage itself;
- the Windows builder now uses the same canonical PyInstaller spec as Fedora, performs `pip check`, Python compilation, crawler-engine QA, source-manifest verification, writes a dependency lock/checksum, and runs the frozen GUI smoke test;
- CLI output is safe when a Windows GUI build has no attached stdout/stderr stream.

## Expanded regression QA

The dependency-light crawler regression suite now covers the existing default and selective-download paths plus:

- external redirect preflight (the external test server must receive **zero** requests);
- `<base href>` resolution;
- malformed-link isolation;
- incomplete streamed-file cleanup;
- oversized HTML rejection;
- per-crawl URL ceiling behavior;
- IPv6 URL canonicalisation;
- malformed-port rejection;
- Windows reserved-name output paths.

The Fedora builder retains the 0.1.0 hardened non-privileged build pipeline, AppDir/final-AppImage smoke gates and release-mode appimagetool SHA-256 requirement.
