# Qrawlina 0.3.5

Qrawlina is a lightweight PyQt6 same-site website crawler from **brunonlinespace**. Qrawlina continues Crawlindo 0.2.7 under a new name and retains the approved workflow-first interface while deliberately retaining the **Crawlindo 0.1.1 crawler engine unchanged**.

## Workflow interface

The window has three stable zones:

1. **SOURCE** — always full-width at the top. Enter, paste, or drag an HTTP(S) website link from a browser. `Ctrl+S` opens the Source dialog.
2. **Configuration / Review** — the only movable middle workspace. Configuration and Review can be shown/hidden independently.
3. **PROGRESS** — always full-width immediately above the status bar, with the progress bar on the left and stateful Start/Stop Crawl button on the right.

**View → Layout** offers Configuration — Top, Bottom, Left Sidebar, and Right Sidebar. Top/Bottom use natural-height non-scrolling configuration. Left/Right are genuine draggable, remembered-width, top-aligned sidebars; when height is insufficient their Configuration content scrolls rather than crushing controls.

Top/Bottom Configuration uses two compact rows without subordinate headings: crawl options first, saving controls second. Left/Right sidebars show **CRAWL → SAVING → LOGS** directly.

## Review

The **REVIEW** workspace contains:

- **Downloaded Files** — searchable read-only tree with Name, Size, Type and Downloaded columns;
- **Errors** — recent failures for the current log (5,000-block display limit);
- **Activity** — recent crawl activity (5,000-block display limit). Complete retained Activity and Error histories are held separately in temporary storage when available.

Existing downloads are discovered in a dedicated background worker after the window is shown. The tree fills progressively and search applies during discovery. Folder changes cancel obsolete scans; incomplete discovery is indicated in the tree. Start does not request a historical scan. Completed downloads are inspected in a separate background lane; success, Stop and failure reconcile the finishing job directory. Choosing the same root updates existing items rather than clearing them; choosing another root invalidates and removes old items. Rare queue saturation may coalesce work into a full-root reconciliation. Live Qt behaviour remains to be validated.

The tab bar is user-draggable and its order persists. The default Review tab is independently selectable from View.

## Crawl options

Configuration exposes the same established crawler controls:

- **Workers** — concurrent downloads, 1–32;
- **Download Types…** — HTML/HTM, PDF, Images, Stylesheets, JavaScript, Text/Data, Media, Archives and Other linked files.

HTML traversal remains independent of HTML saving, exactly as in the stable engine.

## Saving and logs

The default root for fresh installations is `~/Downloads/Qrawlina/`. Existing Crawlindo installations retain their saved root (including the old default). Each crawl creates a timestamped `YYYYMMDD-HHMMSS` child folder. The selected root is shown as non-editable **Current save path** text.

**Crawl → Export Crawl Logs** provides persistent **Automatic Full Export**, **Export Full Log Now…**, and **Export Error Log Now…**. Automatic export writes `qrawlina-crawl-log.txt` to the crawl session folder after completion, stop, or failure. Both manual exports stream complete retained histories, including errors beyond the display limit, when temporary storage is healthy. If history is incomplete, manual export requires confirmation and labels the partial output; automatic full export fails explicitly rather than silently exporting partial data. Clear This Log resets both views and both temporary histories. The engine writes `crawlindo-errors.txt` inside the job folder when errors occur and the report can be written.

## Menus and shortcuts

Menu order remains **File → View → Crawl → Help**. Important shortcuts:

- Source… — `Ctrl+S`
- Open Downloads Folder — `Ctrl+O`
- Choose Downloads Folder… — `Ctrl+Shift+O`
- Configuration — `Ctrl+Alt+C`
- Review — `Ctrl+Alt+R`
- Status Bar — `Ctrl+Alt+S`
- Start Crawl — `F5`
- Stop Crawl — `Shift+F5`
- Clear This Log — `Ctrl+Del`
- Export Full Log Now… — `Ctrl+E`

## Drag and drop

HTTP(S) links dragged from a browser can be dropped onto the Source field or the application window. A drop fills the source field but does not automatically start crawling.

## Icons

Action icons use a Markopad-style teal Pad-family set in matching light/dark PNG variants, mapped to Qrawlina's closest comparable commands. Qrawlina now uses the approved black-roundel globe-chameleon branding.

## Stable crawler boundary

The 0.1.1 engine still provides same-site redirect preflight, bounded redirects/URL/HTML/download/link/crawl sizes, atomic download writes, `<base href>` support, malformed-link isolation, credential rejection, no implicit netrc authentication, retry bounds, query preservation, IPv6 and Windows filename handling, and concurrent HTML parse bounds. The application separately throttles progress signals and holds private temporary session logs.

The engine source and HTTP User-Agent (`crawlindo/0.1.1 (+https://github.com/brunonlinespace)`) intentionally retain their 0.1.1 identity for byte-for-byte engine preservation; the application release is 0.3.5.

## Migration from Crawlindo

On first window construction, the old `~/.config/brunonlinespace/crawlindo/crawlindo.conf` is copied into `~/.config/brunonlinespace/qrawlina/qrawlina.conf` if the new file does not already exist. All INI keys are copied; the old file and diagnostic history are retained. No downloads are moved. A legacy INI without a saved download root uses the old `~/Downloads/Crawlindo/` default. If migration fails, the window reports the failure and does not save new preferences during that session, so migration can be retried. Atomic no-overwrite publication requires hard-link support in the configuration filesystem. An abrupt process kill during migration can leave a private temporary staging file.

The engine and session log module are unchanged: `crawlindo-errors.txt`, `.crawlindo-part-*`, `.crawlindo-log-*` and the engine User-Agent are deliberate historical identifiers. Both old and new automatic full-log filenames are excluded from discovery.

## Running from source

```bash
python3 main.py
```

Use `python3 -S main.py --version` to report the version without GUI or crawler dependencies. Startup and unexpected worker exceptions are recorded where available in `~/.config/brunonlinespace/qrawlina/qrawlina-crash-diagnostic.log`; see `STARTUP_DIAGNOSTIC.md` for coverage and privacy limitations.

The smoke-test flag is `--qrawlina-smoke-test`; `--crawlindo-smoke-test` remains an alias. The repository URL is `https://github.com/pythoine/qrawlina`. The canonical entry point is root `main.py`, with normal package imports and a deferred diagnostic bootstrap. Direct internal-script execution remains a compatibility path. The root `suite-pythoine-component.json` declares the common component identity and non-document capabilities. The utility category remains subject to consumer acceptance; native frozen execution is not yet verified.

Requirements are in `qrawlina/requirements.txt`. The source root contains `README.md`, `main.py`, `suite-pythoine-component.json` and `qrawlina/`. From the source root, verify hashes with `sha256sum --check qrawlina/SOURCE_MANIFEST.sha256`; use static QA to check complete coverage and metadata. Platform packaging/build tooling is not bundled in this source release. See `QA_TEST_PLAN.md` for known limitations and verification steps.

GNU General Public License v3 or later.
