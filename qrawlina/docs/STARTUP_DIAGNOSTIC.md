# Qrawlina startup diagnostic — 0.3.5

## Historical startup delay and current behaviour

Until 0.2.5, settings restoration synchronously scanned the selected root before the window was shown. 0.2.6 introduced post-display asynchronous discovery. 0.2.7 retained it, moved individual metadata inspection to a second bounded lane, and replaced lifecycle historical scans with job-scoped reconciliation. Root changes supersede both lanes. Final sorting, large reconciliation snapshots, structural transitions and other GUI operations may still cause latency; a blocked filesystem call can delay cancellation and orderly close. Live Qt timings are not yet verified.

## Fixed import cost

Before `QApplication` or the main window can be created, Qrawlina imports the crawler module, which eagerly imports Requests, Beautiful Soup and urllib3. PyQt6/Qt itself also has normal shared-library, platform-plugin and style initialisation cost. No claim of platform-independent startup timing is made.

## Current crash coverage and limitations

`main.py` and direct `qrawlina/qrawlina.py` execution enter the shared standard-library `qrawlina.crash_diagnostics.launch()` before importing Qt or the crawler. The portable script delegates to main.py. The bootstrap uses a deferred relative package import of the GUI, maintaining a single diagnostic service. `--version` (including `python3 -S main.py --version`) reports the shared identity without diagnostics or dependencies. Importing the diagnostic module has no installation side effects. Importing GUI modules for tests does not initialise diagnostics.

The `~/.config/brunonlinespace/qrawlina/qrawlina-crash-diagnostic.log` is appended where available. The historical Crawlindo diagnostic file stays in its original location and is not copied. POSIX directory/file modes are set to 0700/0600 before writing; non-regular and, where supported, symlink targets are rejected. Failure to open/write the log degrades to best-effort console reporting. The session records process ID, Python/platform identity, reached import and Qt stages, smoke-test results and exit status. Python main/thread hooks delegate to the previous reporting mechanism and are restored during finalisation. A launcher exception is recorded before re-raising; a nonzero orderly exit is not a clean success. Unexpected caught `CrawlThread` failures retain a redacted traceback and an explicit failure flag with a concise user-facing message. The existing Activity/Error history behaviour is unchanged.

The native fault handler is enabled where available, unless already externally enabled; an owned handler is disabled before closing its stream. If disable fails, the stream is retained rather than leaving a handler on a closed descriptor. Python exceptions and native fault output cannot be guaranteed after forced termination, power loss, or before bootstrap executes. Redaction is best effort for identifiable credentials, URL query/fragment values and common secret patterns in Python diagnostic text; native fault output and ordinary console/GUI log output are not subject to this same filtering. Treat diagnostic files as potentially sensitive. No local-variable or environment dumps are added. External platform builders must independently verify frozen execution of the new launcher and its application module.

Unexpected `FilesystemThread` exceptions are recorded through the same diagnostic service; ordinary missing or inaccessible paths instead produce discovery outcomes. Discovery cancellation waits for the worker to return before normal shutdown. Both filesystem lanes use the same diagnostic service.
