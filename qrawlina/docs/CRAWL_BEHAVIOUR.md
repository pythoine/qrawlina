# Crawl behaviour — 0.3.5

Qrawlina follows resources only when they remain on the starting hostname, treating equivalent `www` and non-`www` forms as the same site.

## Traversal versus saving

HTML is the traversal layer. Qrawlina fetches and parses same-site HTML pages needed for discovery regardless of whether **HTML / HTM** is selected for saving. This separation means a user can select only PDF, Images or another resource class and still discover files linked from deeper pages.

The selected save classes are:

- HTML / HTM
- PDF
- Images
- Stylesheets
- JavaScript
- Text / Data
- Media
- Archives
- Other linked files

HTML/HTM and PDF are selected by default. The selection is stored in `qrawlina.conf`.

Common resource-bearing HTML attributes are inspected: `href`, `src`, `data`, `poster`, and `srcset` on relevant elements such as links, images, scripts, frames, embedded objects and audio/video/source tags. Unrelated external hosts are never enqueued.

Responses are classified primarily from their final Content-Type and URL suffix after redirects. Selected non-HTML resources are streamed to disk in chunks. Extensionless resources receive a sensible suffix from Content-Type where possible.

URL canonicalisation preserves query contents and order byte-for-byte, including `utm_*`, `fbclid`, `gclid`, repeated keys and signed parameters. Non-empty queries receive a short hash in the local filename to help avoid collisions. Fragments are removed; scheme/host case and default ports are normalised. Embedded credentials and control characters are rejected. Redirect targets are checked before a request is sent; implicit `.netrc` authentication is disabled. Redirects, retries, URL length, discovery, HTML and download sizes are bounded. Downloads are committed atomically after successful writes; interrupted temporary files are cleaned up and existing files are not intentionally overwritten.

## Errors

`Errors` counts attempted URLs that failed, including HTTP 4xx/5xx responses after retry policy, timeouts/connection failures, TLS/request exceptions, file-write failures and unexpected per-URL exceptions. A resource skipped because its download type is unchecked is not an error.

Per-URL failures are sent to **Review → Errors** and **Review → Activity**, both capped at 5,000 blocks. Complete Activity and Error histories are held separately in temporary storage when available. Manual error export includes all retained error/fatal records, including multiline continuations and records beyond the visible cap. Retention starts at the most recent Clear This Log or new-crawl reset. Manual partial exports require consent and are labelled; incomplete automatic full exports report failure. When at least one per-URL error occurs, the engine attempts to write `crawlindo-errors.txt` incrementally inside the timestamped `YYYYMMDD-HHMMSS` job folder, beneath the chosen download root. This separate report is not the manual GUI error export.

Unexpected exceptions escaping the crawler into `CrawlThread` are separate from routine per-URL failures. The application marks the worker failed even for an empty exception message, keeps the existing concise fatal error record and failure dialogue, and records a technical traceback in the crash diagnostic file where available. Stop-and-exit retains its existing no-dialogue behaviour.

## Local downloaded-file review

Downloaded Files discovers the selected root in the background after display and folder selection. Start does not request a historical scan. Completed-download metadata is collected in a separate background lane; success, Stop and failure schedule reconciliation of the finishing job while the application stays open. Same-root reconciliation updates the existing tree; only complete or confirmed missing scans permit removal of absent keys within scope. Incomplete or cancelled scans retain uncertain entries. Folder changes invalidate old-root results. Request overflow can exceptionally coalesce to full-root discovery. Directory symlinks are not intentionally followed; escaping resolved paths and report/export/part names are excluded. Loading and incomplete discovery are indicated in the tree. Request ordering protects against older records, but concurrent filesystem mutation is not transactional. Qt behaviour and responsiveness require target-runtime verification. This is a local review change, not a network-engine change.

Both `crawlindo-crawl-log.txt` and `qrawlina-crawl-log.txt` are excluded from local discovery, along with the frozen engine report and partial-file names. Manual export defaults are `qrawlina-crawl-log.txt` and `qrawlina-error-log.txt`. Existing download roots and files are retained during migration.
