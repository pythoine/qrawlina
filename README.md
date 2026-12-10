<p align="center">
  <a href="https://github.com/pythoine/qrawlina">
    <img
      src="qrawlina/assets/hicolor/256x256/apps/qrawlina.png"
      alt="Qrawlina"
      width="256"
    >
  </a>
</p>

# Qrawlina

**Friendly. Fast. Focused.**

Qrawlina is a lightweight standalone website crawler and file downloader built with Python and PyQt6. It combines same-site link discovery, selective file downloading, configurable concurrency, and a searchable review of downloaded files in a focused desktop interface.

Current release: **0.3.5**

Repository: <https://github.com/pythoine/qrawlina>

## What Qrawlina is

Qrawlina is designed for people who want to collect files linked from a website without having to visit each page and download each file individually.

Enter an HTTP or HTTPS website address, choose the file types to save, select a download location, and start the crawl. Qrawlina follows links within the starting site and saves selected resources as ordinary files in a timestamped folder.

HTML pages are fetched for link discovery even when HTML saving is disabled. This makes it possible to collect PDFs, images, or other selected files from deeper pages without saving every page visited.

Qrawlina continues the earlier Crawlindo application under its new name.

## Highlights

- Same-site HTTP and HTTPS website crawling with concurrent downloads.
- Selective saving of **HTML / HTM, PDF, Images, Stylesheets, JavaScript, Text / Data, Media, Archives, and Other linked files**.
- Configurable **1–32 workers**.
- Explicit Start and Stop controls with crawl progress and status information.
- Configurable download location and timestamped folders for individual crawls.
- Searchable **Downloaded Files** tree with Name, Size, Type, and Downloaded columns.
- Background discovery of existing downloads and targeted updates after crawling.
- Separate **Errors** and **Activity** tabs with manual log exports and optional automatic full-log export.
- Four persistent Configuration layouts and independently configurable Review and Status Bar visibility.
- Browser-link drag and drop, bundled documentation, Keyboard Shortcuts, GitHub and issue links.
- Application-owned artwork and native Qt appearance.

## Interface

Qrawlina uses four top-level menus:

**File · View · Crawl · Help**

The window is arranged around three main areas:

- **SOURCE** — the website address to crawl;
- **CONFIGURATION / REVIEW** — crawl options, saving controls, and downloaded-file review;
- **PROGRESS** — the progress bar and Start / Stop Crawl control.

SOURCE remains at the top of the window and PROGRESS remains below the main workspace.

### File

File provides commands to open the current downloads folder, choose another downloads folder, and exit Qrawlina.

### View

View controls Configuration, Review, Status Bar, the default Review tab, and the application layout.

### Crawl

Crawl provides Source…, Download Types…, Workers…, Start Crawl, Stop Crawl, Clear This Log, and Export Crawl Logs.

### Help

Help provides bundled documentation, the Keyboard Shortcuts dialog, GitHub and issue links, and About Qrawlina.

## Layouts

Qrawlina provides four persistent Configuration layouts under **View → Layout**:

1. **Configuration — Top**
2. **Configuration — Bottom**
3. **Configuration — Left Sidebar**
4. **Configuration — Right Sidebar**

The Top and Bottom layouts use compact control rows. The sidebar layouts group crawl, saving, and log controls vertically and allow their width to be adjusted.

Configuration and Review can be shown or hidden independently. Review tabs can be reordered, and **View → Default Review** selects which tab is shown by default.

## Crawling and download types

**Crawl → Download Types…** controls which resources are saved:

| Type | Resources |
| --- | --- |
| HTML / HTM | Web pages |
| PDF | PDF documents |
| Images | Image files |
| Stylesheets | CSS resources |
| JavaScript | JavaScript files |
| Text / Data | Text and data files |
| Media | Audio and video files |
| Archives | Archive files |
| Other linked files | Other eligible linked resources |

HTML / HTM and PDF are selected by default. The selection is remembered between sessions.

The crawler follows resources on the starting hostname, treating equivalent `www` and non-`www` forms as the same site. Redirects outside that boundary are blocked. HTML is parsed for links and resource references; JavaScript is not executed to discover dynamically generated content.

**Crawl → Workers…** controls the number of concurrent workers, from 1 to 32. Start Crawl begins the selected operation and Stop Crawl requests cooperative cancellation.

## Saving and downloaded files

The default download location for a fresh installation is:

```text
~/Downloads/Qrawlina/
```

Use **File → Choose Downloads Folder…** to select another location. Each crawl creates a separate timestamped child folder:

```text
YYYYMMDD-HHMMSS/
```

Downloaded files remain ordinary files on disk. They can be accessed through **File → Open Downloads Folder** and managed with the normal desktop file manager.

### Downloaded Files

**Review → Downloaded Files** presents the selected download folder as a searchable, read-only file tree with four columns:

- Name
- Size
- Type
- Downloaded

Existing files are discovered in the background. Completed downloads are added during crawling, and the affected crawl folder is reconciled when the crawl completes, stops, or fails while the application remains open.

The search field matches file names, relative paths, and file types. Qrawlina does not maintain a private download database or a permanent filesystem watcher.

## Errors and Activity

The **Errors** tab displays crawl failures, while **Activity** displays the broader crawl history.

Both visible logs retain up to 5,000 text blocks. Separate temporary session histories allow exports to include older records when storage is available.

**Crawl → Export Crawl Logs** provides:

- Automatic Full Export;
- Export Full Log Now…;
- Export Error Log Now….

Automatic full export writes `qrawlina-crawl-log.txt` inside the crawl folder. Incomplete manual exports require confirmation and are labelled; incomplete automatic exports report failure rather than silently writing partial history.

**Clear This Log** clears both visible logs and their retained session histories.

## Drag and drop

HTTP and HTTPS links can be dragged from a browser onto the Source field or the application window.

A dropped link fills the Source field without automatically starting a crawl.

## Download safety

Qrawlina applies bounded crawling, redirect, retry, HTML, and download limits. URL fragments are removed during normalisation, while query contents and order are preserved.

Downloads are written through temporary files and committed after successful completion. Interrupted temporary downloads are cleaned up during normal error and cancellation handling, and existing files are not intentionally overwritten.

The same-site boundary limits traversal; it does not establish permission to collect content. Users should respect the site's access rules and the rights associated with downloaded material.

## Appearance

Source and Portable runs use the active host Qt appearance. Qrawlina includes its own globe-chameleon branding and matching light and dark action glyphs.

## Useful keyboard shortcuts

| Command | Shortcut |
| --- | --- |
| Source… | `Ctrl+S` |
| Open Downloads Folder | `Ctrl+O` |
| Choose Downloads Folder… | `Ctrl+Shift+O` |
| Exit | `Ctrl+Q` |
| Configuration | `Ctrl+Alt+C` |
| Review | `Ctrl+Alt+R` |
| Status Bar | `Ctrl+Alt+S` |
| Start Crawl | `F5` |
| Stop Crawl | `Shift+F5` |
| Clear This Log | `Ctrl+Del` |
| Export Full Log Now… | `Ctrl+E` |
| Documentation | `F1` |
| Keyboard Shortcuts | `Ctrl+Shift+/` |

## Running from source

Qrawlina requires Python, PyQt6, Requests, and Beautiful Soup.

From the source root, install the declared runtime dependencies in a Python environment:

```bash
python3 -m pip install -r qrawlina/requirements.txt
```

Run Qrawlina using the canonical entry point:

```bash
python3 main.py
```

The Linux Portable helper can also be invoked with:

```bash
sh qrawlina/portable/run-qrawlina.sh
```

To report the application version without loading the GUI or crawler dependencies:

```bash
python3 -S main.py --version
```

Platform packaging is maintained separately from the application source.

## Validation

The source includes crawler regression tests and application QA. From the source root, verify the issued files with:

```bash
sha256sum --check qrawlina/SOURCE_MANIFEST.sha256
```

Run the source and metadata checks with:

```bash
bash qrawlina/qa/static-qa.sh
```

Live GUI and native packaging checks require the corresponding runtime and platform. See [`qrawlina/docs/QA_TEST_PLAN.md`](qrawlina/docs/QA_TEST_PLAN.md) for the validation procedure.

## Configuration

Qrawlina stores its preferences in:

```text
~/.config/brunonlinespace/qrawlina/qrawlina.conf
```

Preferences include the source address, worker count, download types and location, window geometry, Configuration layout, sidebar width, Review tab order and visibility settings, and automatic log export.

Existing Crawlindo preferences are migrated without overwriting an existing Qrawlina configuration. The original preferences, diagnostic history, and downloaded files remain in place.

## Scope

Qrawlina is a **same-site website crawler and selective file downloader**. It focuses on discovering linked resources and saving ordinary files into user-controlled folders, with a straightforward desktop interface for controlling and reviewing the operation.

It is not a browser, a JavaScript rendering engine, a general-purpose download manager, or a document editor. It does not claim to reproduce a complete interactive website for offline browsing.

Further technical documentation is available in [`qrawlina/docs/README.md`](qrawlina/docs/README.md).

## License

Qrawlina is licensed under the **GNU General Public License v3.0 or later**.

See `qrawlina/LICENSE` for the complete license text.

## Links

- Qrawlina: <https://github.com/pythoine/qrawlina>
- Issues: <https://github.com/pythoine/qrawlina/issues>
- Suite Pythoine: <https://github.com/pythoine/suite>
- Publisher: <https://github.com/brunonlinespace/>

Copyright © 2026 Bruno Machado.
