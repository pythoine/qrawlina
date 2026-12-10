# Crawlindo 0.1.2 — workflow UI audit

> Historical audit retained from the original development baseline. This is not an audit of 0.2.3. See the current QA test plan for outstanding limitations.


Baseline: canonical Crawlindo 0.1.1.

## Scope

This experiment changes the **application interface only**. `crawler_engine.py` is retained byte-for-byte from 0.1.1 (SHA-256 `5df7c74a0e2328301c065fcc39cfc846945b75cce85333e3851eb099fb300f26`). Crawling, same-site policy, resource ceilings, redirect handling, download classification, atomic writes and engine retry behaviour are not redesigned.

## Interface backport

- fixed full-width SOURCE at the top; Source dialog is Ctrl+S; browser HTTP(S) links support drag/drop;
- fixed full-width PROGRESS + stateful Start/Stop Crawl immediately above the status bar;
- independently hideable Configuration (`Ctrl+Alt+C`) and Review (`Ctrl+Alt+R`);
- Top/Bottom natural-height Configuration plus genuine Left/Right draggable sidebars;
- sidebars are top-aligned, vertically scroll when short, reserve live scrollbar width, and remember their width;
- REVIEW heading with movable/persistent Downloaded Files / Errors / Activity tabs;
- compact saving path presentation and sidebar CRAWL → SAVING → LOGS structure;
- Crawl menu Source first, Clear This Log, and Export Crawl Logs submenu with persistent automatic full-session export plus full/error manual exports.

## Icons

Crawlindo's application branding is unchanged. Action icons are mapped to the closest existing Pad-family command glyphs and presented as light/dark Markopad-style teal PNG variants.

## Startup diagnostic note

No startup optimisation is included in this UI backport. The diagnostic remains separate so crawler or persistence behaviour is not silently changed while evaluating the interface.
