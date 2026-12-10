# Crawlindo 0.2.7 — cumulative technical closure audit

**Disposition: technical closure candidate, not fully closed.** Source inspection and headless gates cover the original audit and the five corrective scopes; real Qt execution and interactive acceptance are outstanding. No claim of zero residual defects is made. Parent: issued 0.2.6 (`34cbdb3540c657916668cce3bd31d62a5878020ba658abb16c192f6f6a4d25e3`).

## Original findings and evidence

| Finding | Disposition | Evidence / remaining gate |
|---|---|---|
| Experimental release identity | Corrected, source verified | shared APP_VERSION, JSON, launcher and docs; version-only test; About runtime pending |
| Bundled packaging | Corrected, source verified | no packaging or dependent Windows builder; static QA and inventory |
| README and official source | Corrected, source reviewed | current release and parent, candid limitations; Help opening pending |
| Obsolete architecture | Corrected, source reviewed | active subclass, review, worker and storage descriptions reconciled |
| False query filtering | Corrected, verified | frozen canonicalise_url and original regression tests preserve query |
| Obsolete QA | Corrected, source reviewed | current test plan and real Qt gates; unexecuted gates identified |
| Truncated error export | Corrected at storage level | SessionLogs error stream, stress/short-write tests; widget export pending |
| Synchronous startup discovery | Corrected in source | restore queues request, showEvent enables polling, scan runs in QThread; real startup/heartbeat pending |
| Blocking folder selection discovery | Corrected in source | lexical root identity, cancellation, deferred worker; Qt pending |
| Redundant Start scan | Corrected in source | no refresh call in either Start method; source-wiring test; Qt pending |
| Redundant completion scan | Corrected in source/headless scope verified | finishing worker folder, scoped enumeration; stop/failure also reconcile; Qt pending; queue overflow fallback disclosed |
| Early crash diagnostic gap | Corrected, headless verified | both launch paths enter diagnostic bootstrap before third-party imports; real Qt failures pending |
| Worker traceback loss | Corrected in source | explicit failure flag and formatted traceback, diagnostic record; worker Qt test pending |
| Historical User-Agent | Deliberate documented exception | frozen 0.1.1 engine; exact hash |
| Error location and terminology | Corrected, source reviewed | timestamped job report, distinct manual export, current active Review terminology |
| Historical release/audit drift | Corrected, source reviewed | historical records unchanged; current release notes clearly distinguished |
| Markopad attribution | No defect; unchanged | attribution and all assets frozen |

## Cumulative scope completeness and correctness

- 0.2.3: identity, package removal, source inventory, corrected current docs and preserved historical records. Outer `main.py + crawlindo/` remains intentionally unchanged; no universal architecture migration claimed.
- 0.2.4: both temporary histories retain complete logical records when healthy; errors classified by exact prefixes; copy uses bounded chunks and atomic replacement; partial history is explicitly labelled and consented to; new crawl/clear reset both. Existing export can still block the GUI and abrupt termination can leave staging files. Application-level Qt integration unverified. Hard-linked export destinations may be replaced rather than updating all aliases (inherited 0.2.4 atomic replacement semantics); not changed here.
- 0.2.5: dependency-free launch/version, early hook and fault-handler setup, redacted tracebacks and finalisation reviewed; diagnostics are best effort and cannot capture every native crash or guarantee redaction. Qt constructor, worker and smoke integration remain unverified. Diagnostic file may grow without rotation (inherited, outside scope).
- 0.2.6: scanner cancellation/backpressure, missing and incomplete outcomes, symlink policy, immutable batches and post-display scheduling retained. Original nine headless discovery tests remain; actual Qt throughput, state and lifetime unverified.
- 0.2.7: both normal finishing paths use captured job folder and schedule work before completion/failure dialogue unless exiting; Start no longer scans. Separate inspection lane never walks history. Bounded pending paths/scopes coalesce, with full-root fallback if 64 distinct scopes overflow or root-level work is requested. Request sequence and generation checks reject older deliveries. Deletion only follows a complete/missing scope and checks key freshness; an incomplete scan retains uncertain absent records. Tree code reuses unchanged item objects and updates ancestor match counts on removal. A different lexical root invalidates both lanes; alias-equivalent roots may be treated as different. Both lanes are cancelled on close. The seven new headless tests exercise actual scoped enumeration, bounds, containment, freshness and AST lifecycle wiring, not Qt widgets. Five additional real Qt tests cover same-root item retention, scoped deletion/search, incomplete scans, structural transitions and three completion outcomes. Prior Qt tests adapted for async waiting. Scroll stability, real Qt ordering/reentrancy, actual thread teardown, queued-signal timing and p95 heartbeat remain unverified. Full reconciliation sets/snapshots, final Qt sorting, exceptional subtree removal and synchronous non-discovery operations may still block. Request ordering is not a transactional snapshot of a changing filesystem; this is not a race-proof sandbox.

## Documentation truthfulness

Reviewed the README, source declaration, architecture, crawl behaviour, startup diagnostic, QA plan and current release notes against the active shell and operational modules. Query preservation, redirect checks, download bounds, report location, storage and diagnostic limits, source layout, supported menu labels, keyboard shortcuts and layouts are described as implemented; platform and interactive claims remain conditional. Historical records and original assets are unchanged. The old inactive legacy shell still contains some historical UI terminology; it is not represented as the active interface. GUI source inspection is not runtime proof.

## Source completeness and validation

The distribution retains the original licence, assets, portable helper, requirements, source layout and original engine QA. Engine SHA-256 `5df7c74a0e2328301c065fcc39cfc846945b75cce85333e3851eb099fb300f26`; session logging SHA-256 `d744c0adc131cf357c3be6db1db9d52793b8f46374d0e44dce68b9cdb9f16e73`. Diagnostics change only in APP_VERSION. Static QA checks the manifest (including outer launcher) and source policy. Actual execution results, counts, archive checksum and changed-file inventory are in the separate release validation report; do not infer a pass from a listed test. The declared PyQt6 runtime was unavailable during preparation; the installed Requests version is below the declared minimum. Native Fedora KDE, Windows, external builders, GUI smoke and interactive acceptance are not closed. No source-only result can certify those environments.
