# Crawlindo 0.1.3-exp1 — sidebar and crash diagnostics audit

> Historical audit retained from the original development baseline. This is not an audit of 0.2.3. See the current QA test plan for outstanding limitations.


- The 0.1.2 crawling engine remains byte-for-byte unchanged (the frozen 0.1.1 engine file).
- Left/Right Configuration now enforces a content-aware 320–380 px usable minimum, and restored splitter widths are clamped to the same floor.
- Start/Stop Crawl is explicitly menu-less and suppresses the QToolButton menu indicator, eliminating the stray down arrow.
- `~/.config/brunonlinespace/crawlindo/crawlindo-crash-diagnostic.log` records session markers, uncaught Python main/thread exceptions and Python faulthandler fatal-signal tracebacks; normal event-loop exits are marked CLEAN EXIT.
- No crawl algorithm/network/download behavior is changed.
