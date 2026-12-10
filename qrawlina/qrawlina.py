#!/usr/bin/env python3
"""Workflow-first graphical shell for Qrawlina."""
from __future__ import annotations

from pathlib import Path
from threading import Event
from queue import Empty, Queue
from datetime import datetime
from itertools import repeat
from time import monotonic, sleep
import html
import os
import re
import sys

# Legacy direct-script invocation only: establish the source-root import path.
# Canonical main.py and frozen execution never enter this compatibility branch.
if __name__ == "__main__":
    if not __package__:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from qrawlina.crash_diagnostics import launch
    raise SystemExit(launch())

from .crash_diagnostics import APP_VERSION, DIAGNOSTICS, exception_message, format_exception, write_console

from PyQt6.QtCore import QSettings, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QDesktopServices, QIcon, QIntValidator, QKeySequence, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QStyle,
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .config_migration import migrate_config
from .session_logs import HistoryUnavailable, SessionLogs, is_error_record
from .filesystem_discovery import (FileRecord, ScanResult, QUEUE_BATCHES, eligible_name, scan,
                                  inspect_paths, PendingRequests, Freshness)

from .crawler_engine import (
    DEFAULT_DOWNLOAD_TYPES,
    DEFAULT_MAX_URLS,
    DOWNLOAD_TYPE_KEYS,
    DOWNLOAD_TYPE_LABELS,
    SiteCrawler,
    normalise_start_url,
)

APP_NAME = "Qrawlina"
APP_ID = "qrawlina"
ORGANISATION = "brunonlinespace"
DESKTOP_ID = "io.github.brunonlinespace.qrawlina"
PROJECT_URL = "https://github.com/pythoine/qrawlina"
PROFILE_URL = "https://github.com/brunonlinespace"
RIBBON_BUTTON_SIZE = 52
RIBBON_ICON_SIZE = 32
DEFAULT_DOWNLOAD_FOLDER = Path.home() / "Downloads" / APP_NAME
CONFIG_DIRECTORY = Path.home() / ".config" / ORGANISATION / "qrawlina"
CONFIG_FILE = CONFIG_DIRECTORY / "qrawlina.conf"
LEGACY_EXP9_CONFIG_FILE = Path.home() / ".config" / ORGANISATION / "Crawlindo" / "crawlindo.conf"

PROGRAM_DIR = Path(__file__).resolve().parent
ASSET_DIR = PROGRAM_DIR / "assets"
APP_ICON = ASSET_DIR / "hicolor" / "256x256" / "apps" / "qrawlina.png"
ABOUT_LOGO = ASSET_DIR / "branding" / "qrawlina-icon-master-1024.png"
SIDEBAR_MIN_WIDTH = 320
SIDEBAR_REVIEW_MIN_WIDTH = 420


class CrawlThread(QThread):
    """Own only the long-running crawl; dialogs are shown after this thread finishes."""

    log_line = pyqtSignal(str)
    progress = pyqtSignal(dict)

    def __init__(self, url: str, folder: str, workers: int, download_types: set[str], parent=None) -> None:
        super().__init__(parent)
        self.url = url
        self.folder = folder
        self.workers = workers
        self.download_types = set(download_types)
        self.stop_event = Event()
        self.summary: dict | None = None
        self.error_message = ""
        self.failed = False
        self.error_traceback = ""

    def stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        try:
            crawler = SiteCrawler(
                self.url,
                self.folder,
                max_workers=self.workers,
                download_types=self.download_types,
            )
            last_progress = 0.0

            def emit_progress(value) -> None:
                nonlocal last_progress
                now = monotonic()
                if now - last_progress >= 0.10:
                    last_progress = now
                    self.progress.emit(value.to_dict())

            summary = crawler.crawl(
                stop_event=self.stop_event,
                on_log=self.log_line.emit,
                on_progress=emit_progress,
            )
            self.summary = summary.to_dict()
            self.progress.emit(self.summary)
        except Exception as exc:
            self.failed = True
            self.error_message = exception_message(exc)
            self.error_traceback = format_exception(type(exc), exc, exc.__traceback__)
            DIAGNOSTICS.record(type(exc), exc, exc.__traceback__,
                               context="CrawlThread unexpected failure", formatted=self.error_traceback)


class FilesystemThread(QThread):
    """One generation of discovery; only the GUI thread consumes the queue."""

    def __init__(self, root: Path, generation: int, parent=None, *, scope=(), paths=(), sequence=0) -> None:
        super().__init__(parent)
        self.root = root
        self.generation = generation
        self.scope = scope
        self.paths = paths
        self.sequence = sequence
        self.seen = set()
        self.batch = iter(())
        self.cancel = Event()
        self.output = Queue(maxsize=QUEUE_BATCHES)
        self.result = ScanResult("incomplete", errors=1)

    def run(self) -> None:
        try:
            if self.paths:
                self.result = inspect_paths(self.root, self.paths, self.cancel, self.output)
            elif self.scope:
                self.result = scan(self.root, self.cancel, self.output, scope=self.scope)
            else:
                self.result = scan(self.root, self.cancel, self.output)
        except Exception as exc:
            DIAGNOSTICS.record(type(exc), exc, exc.__traceback__,
                               context="FilesystemThread unexpected failure")


class WebsiteLinkEdit(QLineEdit):
    """Website URL entry that accepts HTTP(S) links dragged from a browser."""

    linkDropped = pyqtSignal(str)

    @staticmethod
    def _website_link_from_mime(mime_data) -> str | None:
        candidates: list[str] = []
        if mime_data.hasUrls():
            candidates.extend(url.toString().strip() for url in mime_data.urls())
        if mime_data.hasText():
            text = mime_data.text().strip()
            if text:
                candidates.append(text)
                candidates.extend(
                    match.rstrip(".,;:)]}>'\"")
                    for match in re.findall(r"https?://\S+", text)
                )
        for candidate in candidates:
            try:
                return normalise_start_url(candidate)
            except (TypeError, ValueError):
                continue
        return None

    def dragEnterEvent(self, event) -> None:
        if self._website_link_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._website_link_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        url = self._website_link_from_mime(event.mimeData())
        if not url:
            event.ignore()
            return
        self.setText(url)
        self.setFocus()
        self.linkDropped.emit(url)
        event.acceptProposedAction()


class _QrawlinaLegacyWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self._settings_init_error = ""
        self._migration_failed = False
        migrated_config = False
        try:
            migrated_config = migrate_config(CONFIG_DIRECTORY.parent / "crawlindo" / "crawlindo.conf", CONFIG_FILE)
        except OSError as exc:
            self._migration_failed = True
            self._settings_init_error = f"Crawlindo preference migration failed: {exc}"
            write_console(self._settings_init_error, error=True)
        self._config_existed_at_start = CONFIG_FILE.is_file()
        try:
            CONFIG_DIRECTORY.mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError as exc:
            if not self._settings_init_error:
                self._settings_init_error = str(exc)
        self.config_directory = CONFIG_DIRECTORY
        self.config_file = CONFIG_FILE
        self.settings = QSettings(str(self.config_file), QSettings.Format.IniFormat)
        # A migrated legacy INI without a saved root used Crawlindo’s default.
        if migrated_config and not self.settings.value("download_folder", None):
            self.settings.setValue("download_folder", str(Path.home() / "Downloads" / "Crawlindo"))
            self.settings.sync()
        self._harden_config_permissions()
        self.worker: CrawlThread | None = None
        self._close_when_worker_finishes = False
        self.layout_mode = 1
        self.default_tab_index = 0
        self.download_types = set(DEFAULT_DOWNLOAD_TYPES)
        self.download_folder = str(DEFAULT_DOWNLOAD_FOLDER)
        self._download_tree_items: dict[tuple[str, ...], QTreeWidgetItem] = {}
        self._discovery_generation = 0
        self._discovery_pending: tuple[int, Path] | None = None
        self._discovery_worker: FilesystemThread | None = None
        self._discovery_enabled = False
        self._discovery_closing = False
        self._discovery_sorting: bool | None = None
        self._metadata_worker: FilesystemThread | None = None
        self._requests = PendingRequests()
        self._freshness = Freshness()
        self._discovery_root: Path | None = None
        self._file_keys: dict[str, set[tuple[str, ...]]] = {}
        self._remove_pending = iter(())
        self._removing = False
        self._clear_tree_pending = False
        self._filter_matches: set[tuple[str, ...]] = set()
        self._filter_counts: dict[tuple[str, ...], int] = {}
        self._discovery_notice: QTreeWidgetItem | None = None
        self._discovery_notice_kind = ""
        self._filter_query = ""
        self._filter_pending = iter(())
        self._filter_timer = QTimer(self)
        self._filter_timer.setInterval(10)
        self._filter_timer.timeout.connect(self._apply_filter_batch)
        self._discovery_timer = QTimer(self)
        self._discovery_timer.setInterval(10)
        self._discovery_timer.timeout.connect(self._poll_discovery)
        self.shortcuts_dialog: QDialog | None = None
        self._session_logs = SessionLogs()

        self.setWindowTitle(APP_NAME)
        if APP_ICON.is_file():
            self.setWindowIcon(QIcon(str(APP_ICON)))
        self.resize(1080, 720)
        self.setMinimumSize(760, 520)
        self._build_ui()
        self._restore_settings()
        self._set_running(False)
        self._set_progress_idle()
        if self._settings_init_error:
            self.status_message.setText(
                f"Preferences are not writable: {self._settings_init_error}"
            )

    # ---------- UI ----------
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)
        self.main_layout = QVBoxLayout(central)
        self.main_layout.setContentsMargins(6, 6, 6, 6)
        self.main_layout.setSpacing(6)

        self.app_menu_bar = self.menuBar()
        self.app_menu_bar.clear()
        self._make_file_menu()
        self._make_view_menu()
        self._make_crawl_menu()
        self._make_help_menu()

        self._build_retro_toolbar()
        self._build_split_target_host()
        self._build_log_panel()
        self._build_progress_strip()
        self._build_status_bar()

    def _build_retro_toolbar(self) -> None:
        self.retro_toolbar = QScrollArea(self.centralWidget())
        self.retro_toolbar.setObjectName("qrawlinaRetroToolbar")
        self.retro_toolbar.setWidgetResizable(True)
        self.retro_toolbar.setFrameShape(QFrame.Shape.NoFrame)
        self.retro_toolbar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.retro_toolbar.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.retro_toolbar.setMinimumHeight(78)
        self.retro_toolbar.setMaximumHeight(78)

        self.retro_body = QWidget(self.retro_toolbar)
        self.retro_layout = QHBoxLayout(self.retro_body)
        self.retro_layout.setContentsMargins(4, 4, 4, 18)
        self.retro_layout.setSpacing(4)
        self.retro_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.retro_toolbar.setWidget(self.retro_body)
        self.main_layout.addWidget(self.retro_toolbar)

        self._add_retro_action(self.retro_layout, self.retro_body, self.open_folder_action, "open")
        self._add_retro_action(self.retro_layout, self.retro_body, self.choose_folder_action, "open-folder")
        self._add_retro_separator(self.retro_layout, self.retro_body)
        self._add_retro_action(self.retro_layout, self.retro_body, self.download_types_action, "new")
        self._add_retro_action(self.retro_layout, self.retro_body, self.export_log_action, "save-as")

        self._add_retro_separator(self.retro_layout, self.retro_body)
        self._add_retro_action(self.retro_layout, self.retro_body, self.documentation_action, "documentation")
        self._add_retro_action(self.retro_layout, self.retro_body, self.about_action, "about")

        self._add_retro_separator(self.retro_layout, self.retro_body)
        self.inline_target_host = QWidget(self.retro_body)
        self.inline_target_host.setObjectName("inlineTargetUrlHost")
        self.inline_target_host.setMinimumWidth(390)
        self.inline_target_host.setFixedHeight(RIBBON_BUTTON_SIZE)
        self.inline_target_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.inline_target_layout = QHBoxLayout(self.inline_target_host)
        self.inline_target_layout.setContentsMargins(6, 0, 6, 0)
        self.inline_target_layout.setSpacing(0)
        self.inline_target_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.retro_layout.addWidget(self.inline_target_host, 1)

        self._build_target_controls(self.inline_target_host, self.inline_target_layout)

    def _build_target_controls(self, parent: QWidget, host_layout: QHBoxLayout) -> None:
        # Keep this compact unit together in every layout, mirroring Ricopad's
        # Ribbon Find Bar. Qrawlina's order is Workers -> URL -> Start/Stop.
        self.target_controls = QWidget(parent)
        self.target_controls.setObjectName("targetUrlControls")
        self.target_controls.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self.target_controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.speed_combo = QComboBox(self.target_controls)
        self.speed_combo.setObjectName("workersCombo")
        self.speed_combo.setEditable(True)
        self.speed_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.speed_combo.addItems(["1", "2", "4", "6", "8", "10", "12", "16", "20", "24", "28", "32"])
        self.speed_combo.setFixedWidth(RIBBON_BUTTON_SIZE)
        self.speed_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.speed_combo.setAccessibleName("Workers")
        self.speed_combo.setToolTip("Workers — concurrent downloads (1–32)")
        self.speed_combo.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        speed_edit = self.speed_combo.lineEdit()
        if speed_edit is not None:
            speed_edit.setValidator(QIntValidator(1, 32, self.speed_combo))
            speed_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
            speed_edit.setMaxLength(2)

        self.url_edit = QLineEdit(self.target_controls)
        self.url_edit.setObjectName("targetUrlEntry")
        self.url_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.url_edit.setPlaceholderText("Target URL: https://example.com/")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.returnPressed.connect(self.start_crawl)

        self.start_action.setIcon(self._custom_icon("find"))
        self.stop_action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaStop))
        self.crawl_toggle_button = QToolButton(self.target_controls)
        self.crawl_toggle_button.setObjectName("crawlStartStopButton")
        self.crawl_toggle_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.crawl_toggle_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.crawl_toggle_button.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self._sync_crawl_toggle_button(False)

        # As in Ricopad's Find Bar, the stateful Start/Stop control uses the
        # native theme's compact button geometry rather than a 52x52 Retrobar button.
        layout.addWidget(self.speed_combo)
        layout.addWidget(self.url_edit, 1)
        layout.addWidget(self.crawl_toggle_button)
        host_layout.addWidget(self.target_controls, 1)

    def _sync_crawl_toggle_button(self, running: bool) -> None:
        action = self.stop_action if running else self.start_action
        self.crawl_toggle_button.setDefaultAction(action)
        if running:
            self.crawl_toggle_button.setAccessibleName("Stop Crawl")
            self.crawl_toggle_button.setToolTip("Stop Crawl (Shift+F5)")
        else:
            self.crawl_toggle_button.setAccessibleName("Start Crawl")
            self.crawl_toggle_button.setToolTip("Start Crawl (F5)")

    def _add_retro_action(self, layout: QHBoxLayout, parent: QWidget, action: QAction, icon_name: str | None) -> None:
        button = QToolButton(parent)
        button.setDefaultAction(action)
        if icon_name:
            action.setIcon(self._custom_icon(icon_name))
        self._normalise_retro_button(button, action.text().replace("&", ""))
        layout.addWidget(button)

    def _add_retro_separator(self, layout: QHBoxLayout, parent: QWidget) -> None:
        separator = QFrame(parent)
        separator.setFrameShape(QFrame.Shape.VLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        separator.setFixedHeight(RIBBON_BUTTON_SIZE)
        layout.addWidget(separator)

    def _build_split_target_host(self) -> None:
        self.split_target_host = QFrame(self.centralWidget())
        self.split_target_host.setObjectName("splitTargetUrlHost")
        self.split_target_host.setFrameShape(QFrame.Shape.StyledPanel)
        self.split_target_layout = QHBoxLayout(self.split_target_host)
        self.split_target_layout.setContentsMargins(8, 5, 8, 5)
        self.split_target_layout.setSpacing(0)
        self.split_target_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.main_layout.addWidget(self.split_target_host)

    def _place_target_controls(self, *, split: bool) -> None:
        self.inline_target_layout.removeWidget(self.target_controls)
        self.split_target_layout.removeWidget(self.target_controls)
        if split:
            self.target_controls.setParent(self.split_target_host)
            self.split_target_layout.addWidget(self.target_controls, 1)
        else:
            self.target_controls.setParent(self.inline_target_host)
            self.inline_target_layout.addWidget(self.target_controls, 1)
        self.target_controls.show()

    def _build_log_panel(self) -> None:
        self.log_frame = QFrame(self)
        self.log_frame.setObjectName("crawlLogPanel")
        self.log_frame.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self.log_frame)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.log_tabs = QTabWidget(self.log_frame)
        self.log_tabs.setObjectName("crawlLogTabs")

        self.log = QPlainTextEdit(self.log_tabs)
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setPlaceholderText("Crawl activity will appear here.")
        self.log.document().setMaximumBlockCount(5000)
        self.log_tabs.addTab(self.log, "Crawl Log")

        self.error_log = QPlainTextEdit(self.log_tabs)
        self.error_log.setReadOnly(True)
        self.error_log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.error_log.setPlaceholderText("Errors from the current crawl will appear here.")
        self.error_log.document().setMaximumBlockCount(5000)
        self.log_tabs.addTab(self.error_log, "Errors")

        self.downloaded_files_page = QWidget(self.log_tabs)
        downloaded_layout = QVBoxLayout(self.downloaded_files_page)
        downloaded_layout.setContentsMargins(4, 4, 4, 4)
        downloaded_layout.setSpacing(4)

        self.download_search = QLineEdit(self.downloaded_files_page)
        self.download_search.setObjectName("downloadedFilesSearch")
        self.download_search.setPlaceholderText("Search downloaded files…")
        self.download_search.setClearButtonEnabled(True)
        self.download_search.setAccessibleName("Search downloaded files")
        self.download_search.textChanged.connect(self._filter_download_tree)
        downloaded_layout.addWidget(self.download_search)

        self.download_tree = QTreeWidget(self.downloaded_files_page)
        self.download_tree.setObjectName("downloadedFilesTree")
        self.download_tree.setColumnCount(4)
        self.download_tree.setHeaderLabels(["Name", "Size", "Type", "Downloaded"])
        self.download_tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.download_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.download_tree.setUniformRowHeights(True)
        self.download_tree.setSortingEnabled(True)
        self.download_tree.sortItems(0, Qt.SortOrder.AscendingOrder)
        self.download_tree.setColumnWidth(0, 440)
        self.download_tree.setColumnWidth(1, 100)
        self.download_tree.setColumnWidth(2, 90)
        self.download_tree.setColumnWidth(3, 175)
        downloaded_layout.addWidget(self.download_tree, 1)
        self.log_tabs.addTab(self.downloaded_files_page, "Downloaded Files")

        layout.addWidget(self.log_tabs, 1)
        self.main_layout.addWidget(self.log_frame, 1)

    def _build_progress_strip(self) -> None:
        # Exp3 moved progress into the status bar, which made it too easy to miss
        # and caused it to disappear when Status Bar was hidden. Keep it separate.
        self.progress_frame = QFrame(self.centralWidget())
        self.progress_frame.setObjectName("crawlProgressStrip")
        progress_layout = QHBoxLayout(self.progress_frame)
        progress_layout.setContentsMargins(4, 0, 4, 0)
        progress_layout.setSpacing(8)
        self.progress_label = QLabel("Progress", self.progress_frame)
        self.busy_bar = QProgressBar(self.progress_frame)
        self.busy_bar.setObjectName("crawlProgressBar")
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setRange(0, 1)
        self.busy_bar.setValue(0)
        self.busy_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.busy_bar.setMaximumHeight(16)
        progress_layout.addWidget(self.progress_label)
        progress_layout.addWidget(self.busy_bar, 1)
        self.main_layout.addWidget(self.progress_frame)

    def _build_status_bar(self) -> None:
        status = QStatusBar(self)
        self.setStatusBar(status)
        self.status_message = QLabel("Ready", status)
        self.download_count = QLabel("Downloaded Files: 0", status)
        self.error_count = QLabel("Errors: 0", status)
        status.addWidget(self.status_message, 1)
        status.addPermanentWidget(self.download_count)
        status.addPermanentWidget(self.error_count)

    def _normalise_retro_button(self, button: QToolButton, label: str) -> None:
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setIconSize(QSize(RIBBON_ICON_SIZE, RIBBON_ICON_SIZE))
        button.setFixedSize(RIBBON_BUTTON_SIZE, RIBBON_BUTTON_SIZE)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAccessibleName(label)
        button.setToolTip(label)
        button.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)

    # ---------- Menus/actions ----------
    def _action(self, text: str, slot, shortcut: str | None = None, *, checkable=False) -> QAction:
        action = QAction(text, self)
        action.setCheckable(checkable)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(slot)
        return action

    def _make_file_menu(self) -> None:
        menu = self.app_menu_bar.addMenu("&File")
        self.choose_folder_action = self._action("Choose Downloads Folder…", self.choose_folder, "Ctrl+Shift+O")
        self.open_folder_action = self._action("Open Downloads Folder", self.open_download_folder, "Ctrl+O")
        self.exit_action = self._action("Exit", self.close, "Ctrl+Q")
        self.exit_action.setIcon(self._custom_icon("exit"))
        menu.addAction(self.open_folder_action)
        menu.addAction(self.choose_folder_action)
        menu.addSeparator()
        menu.addAction(self.exit_action)

    def _make_crawl_menu(self) -> None:
        menu = self.app_menu_bar.addMenu("&Crawl")
        self.download_types_action = self._action("Download Types…", self.show_download_types_dialog)
        self.download_types_action.setIcon(self._custom_icon("new"))
        self.workers_action = self._action("Workers…", self.show_workers_dialog)
        self.workers_action.setIcon(self._custom_icon("find"))
        self.start_action = self._action("Start Crawl", self.start_crawl, "F5")
        self.stop_action = self._action("Stop Crawl", self.stop_crawl, "Shift+F5")
        self.clear_log_action = self._action("Clear Log", self.clear_log, "Ctrl+Del")
        self.export_log_action = self._action("Export Crawl Log…", self.export_crawl_log, "Ctrl+E")
        self.export_log_action.setIcon(self._custom_icon("save-as"))

        menu.addAction(self.download_types_action)
        menu.addSeparator()
        menu.addAction(self.workers_action)
        menu.addAction(self.start_action)
        menu.addAction(self.stop_action)
        menu.addSeparator()
        menu.addAction(self.clear_log_action)
        menu.addAction(self.export_log_action)

    def _make_view_menu(self) -> None:
        menu = self.app_menu_bar.addMenu("&View")

        self.show_status_action = self._action("Status Bar", self.toggle_status_bar, checkable=True)
        self.show_status_action.setChecked(True)
        menu.addAction(self.show_status_action)
        menu.addSeparator()

        default_tab_menu = menu.addMenu("Default")
        self.default_tab_action_group = QActionGroup(self)
        self.default_tab_action_group.setExclusive(True)
        self.default_tab_actions: dict[int, QAction] = {}
        for index, label in enumerate(("Crawl Log", "Errors", "Downloaded Files")):
            action = QAction(label, self, checkable=True)
            action.setData(index)
            action.triggered.connect(
                lambda _checked=False, selected=index: self.set_default_tab(selected)
            )
            self.default_tab_action_group.addAction(action)
            default_tab_menu.addAction(action)
            self.default_tab_actions[index] = action
        self.default_tab_actions[0].setChecked(True)

        layout_menu = menu.addMenu("Layout")
        self.layout_action_group = QActionGroup(self)
        self.layout_action_group.setExclusive(True)
        self.layout_actions: dict[int, QAction] = {}
        layout_labels = {
            1: "Inline — Top",
            2: "Inline — Bottom",
            3: "Split — Toolbar Up / Target URL Down",
            4: "Split — Toolbar Down / Target URL Top",
        }
        for mode, label in layout_labels.items():
            action = QAction(label, self, checkable=True)
            action.setData(mode)
            action.triggered.connect(lambda _checked=False, selected=mode: self.set_layout_mode(selected))
            self.layout_action_group.addAction(action)
            layout_menu.addAction(action)
            self.layout_actions[mode] = action
        self.layout_actions[1].setChecked(True)

    def _make_help_menu(self) -> None:
        """Pad-family Help menu, matching Ricopad minus its Tutorial Wizard."""
        menu = self.app_menu_bar.addMenu("&Help")
        self.documentation_action = self._action("Documentation", self.show_documentation, "F1")
        self.shortcuts_action = self._action(
            "Keyboard Shortcuts", self.show_keyboard_shortcuts, "Ctrl+Shift+/"
        )
        self.github_action = self._action(
            "GitHub Repository", self.open_github_repository
        )
        self.issue_action = self._action(
            "Report an Issue", self.report_an_issue
        )
        self.about_action = self._action(
            f"About {APP_NAME}", self.show_about
        )
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)

        for action, icon_name in (
            (self.documentation_action, "documentation"),
            (self.shortcuts_action, "shortcuts"),
            (self.github_action, "github"),
            (self.issue_action, "issue"),
            (self.about_action, "about"),
        ):
            action.setIcon(self._custom_icon(icon_name))

        menu.addAction(self.documentation_action)
        menu.addAction(self.shortcuts_action)
        menu.addSeparator()
        menu.addAction(self.github_action)
        menu.addAction(self.issue_action)
        menu.addSeparator()
        menu.addAction(self.about_action)

    # ---------- Nuxpad-style layout controller ----------
    def set_layout_mode(self, mode: int) -> None:
        if mode not in (1, 2, 3, 4):
            mode = 1
        self.layout_mode = mode
        action = self.layout_actions.get(mode)
        if action is not None and not action.isChecked():
            action.setChecked(True)
        self.apply_layout_mode()
        self._save_settings()

    def apply_layout_mode(self) -> None:
        """Move the same Target URL control group without splitting its controls."""
        for widget in (self.retro_toolbar, self.log_frame, self.split_target_host, self.progress_frame):
            self.main_layout.removeWidget(widget)

        split = self.layout_mode in (3, 4)
        self.inline_target_host.setVisible(not split)
        self.split_target_host.setVisible(split)
        self._place_target_controls(split=split)

        if self.layout_mode == 1:
            self.main_layout.addWidget(self.retro_toolbar)
            self.main_layout.addWidget(self.log_frame, 1)
        elif self.layout_mode == 2:
            self.main_layout.addWidget(self.log_frame, 1)
            self.main_layout.addWidget(self.retro_toolbar)
        elif self.layout_mode == 3:
            self.main_layout.addWidget(self.retro_toolbar)
            self.main_layout.addWidget(self.log_frame, 1)
            self.main_layout.addWidget(self.split_target_host)
        else:
            self.main_layout.addWidget(self.split_target_host)
            self.main_layout.addWidget(self.log_frame, 1)
            self.main_layout.addWidget(self.retro_toolbar)

        # The progress strip is deliberately outside the four toolbar/URL layout
        # permutations and remains visible even when View -> Status Bar is off.
        self.main_layout.addWidget(self.progress_frame)

    def _set_url_text(self, text: str) -> None:
        self.url_edit.setText(text)

    def show_download_types_dialog(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self._dialog_title("Download Types"))
        dialog.setWindowIcon(self.windowIcon())
        dialog.setModal(True)
        dialog.setMinimumWidth(390)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        explanation = QLabel(
            "Choose which same-site files Qrawlina should save. HTML pages are "
            "always traversed for link discovery, even when HTML / HTM is unchecked.",
            dialog,
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)

        checkboxes: dict[str, QCheckBox] = {}
        labels = {
            "html": "HTML / HTM",
            "pdf": "PDF",
            "images": "Images — PNG, JPG/JPEG, GIF, WebP, SVG, ICO, etc.",
            "stylesheets": "Stylesheets — CSS",
            "javascript": "JavaScript — JS / MJS / CJS",
            "text_data": "Text / Data — TXT, CSV, JSON, XML, YAML, etc.",
            "media": "Media — audio and video",
            "archives": "Archives — ZIP, TAR, GZ, 7Z, RAR, etc.",
            "other": "Other linked files",
        }
        for key in DOWNLOAD_TYPE_KEYS:
            checkbox = QCheckBox(labels[key], dialog)
            checkbox.setChecked(key in self.download_types)
            checkboxes[key] = checkbox
            layout.addWidget(checkbox)

        preset_row = QHBoxLayout()
        select_all = QPushButton("Select All", dialog)
        defaults = QPushButton("Defaults", dialog)
        clear_all = QPushButton("Clear All", dialog)

        def set_all_checked(checked: bool) -> None:
            for box in checkboxes.values():
                box.setChecked(checked)

        def restore_default_checks() -> None:
            for key, box in checkboxes.items():
                box.setChecked(key in DEFAULT_DOWNLOAD_TYPES)

        select_all.clicked.connect(lambda _checked=False: set_all_checked(True))
        defaults.clicked.connect(lambda _checked=False: restore_default_checks())
        clear_all.clicked.connect(lambda _checked=False: set_all_checked(False))
        preset_row.addWidget(select_all)
        preset_row.addWidget(defaults)
        preset_row.addWidget(clear_all)
        preset_row.addStretch(1)
        layout.addLayout(preset_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.download_types = {key for key, box in checkboxes.items() if box.isChecked()}
            self._save_settings()
            selected = ", ".join(
                DOWNLOAD_TYPE_LABELS[key] for key in DOWNLOAD_TYPE_KEYS if key in self.download_types
            )
            self.status_message.setText(f"Download types: {selected or 'none'}")

    def show_workers_dialog(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self._dialog_title("Workers"))
        dialog.setWindowIcon(self.windowIcon())
        dialog.setModal(True)
        dialog.setMinimumWidth(320)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        label = QLabel("Concurrent downloads (1–32):", dialog)
        layout.addWidget(label)

        spin = QSpinBox(dialog)
        spin.setRange(1, 32)
        spin.setValue(self._speed_value())
        spin.setAccelerated(True)
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(spin)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._set_speed_value(spin.value())
            self._save_settings()
            self.status_message.setText(f"Workers: {spin.value()}")

    @staticmethod
    def _parse_download_types_setting(value: object) -> set[str]:
        if value is None:
            return set(DEFAULT_DOWNLOAD_TYPES)
        if isinstance(value, (list, tuple, set)):
            raw_values = [str(item).strip() for item in value]
        else:
            text = str(value).strip()
            raw_values = [] if not text else [part.strip() for part in text.split(",")]
        return {key for key in raw_values if key in DOWNLOAD_TYPE_KEYS}

    # ---------- Crawl ----------
    def start_crawl(self) -> None:
        if self._discovery_closing or (self.worker and self.worker.isRunning()):
            return
        try:
            url = normalise_start_url(self.url_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, self._dialog_title("Target URL"), str(exc))
            self._focus_target_url()
            return

        folder_text = self.download_folder.strip() or str(DEFAULT_DOWNLOAD_FOLDER)
        download_root = Path(folder_text).expanduser()
        try:
            download_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(
                self,
                self._dialog_title("Download Folder"),
                f"Cannot create the selected download folder:\n{exc}",
            )
            return

        # Every crawl owns a fresh child directory named for the local job-start
        # time.  The parent preference remains stable so subsequent crawls are
        # siblings rather than nested inside the previous job.
        job_started_at = datetime.now()
        job_folder = download_root / job_started_at.strftime("%Y%m%d-%H%M%S")
        try:
            job_folder.mkdir(parents=False, exist_ok=False)
        except FileExistsError:
            QMessageBox.warning(
                self,
                self._dialog_title("Crawl Folder"),
                "A crawl folder for this exact second already exists. "
                "Please wait one second and start the crawl again.",
            )
            return
        except OSError as exc:
            QMessageBox.critical(
                self,
                self._dialog_title("Crawl Folder"),
                f"Cannot create the crawl folder:\n{exc}",
            )
            return

        self.download_folder = str(download_root)
        self._set_url_text(url)
        self._save_settings()
        self.clear_log()
        self._reset_counts()
        self._append_log(f"{APP_NAME} {APP_VERSION}")
        self._append_log(f"Job folder: {job_folder}")
        worker = CrawlThread(url, str(job_folder), self._speed_value(), set(self.download_types), self)
        self.worker = worker
        worker.log_line.connect(self._append_log)
        worker.progress.connect(self._update_progress)
        worker.finished.connect(self._worker_finished)
        self._set_running(True)
        self._set_progress_running()
        worker.start()

    def stop_crawl(self) -> None:
        if self.worker and self.worker.isRunning():
            self.status_message.setText("Stopping…")
            self.stop_action.setEnabled(False)
            self.worker.stop()

    def _update_progress(self, summary: dict) -> None:
        downloaded_files = int(summary.get("downloaded_files", 0) or 0)
        errors = int(summary.get("errors", 0) or 0)
        self.download_count.setText(f"Downloaded Files: {downloaded_files}")
        self.error_count.setText(f"Errors: {errors}")
        self.log_tabs.setTabText(1, f"Errors ({errors})" if errors else "Errors")
        self.status_message.setText(
            f"Crawled: {summary.get('visited', 0)}   Downloaded: {summary.get('downloaded_files', 0)}"
        )

    def _worker_finished(self) -> None:
        """Finalize only after QThread.run() has returned; avoids dialog/thread teardown races."""
        worker = self.worker
        if worker is None:
            return

        summary = worker.summary
        error_message = worker.error_message
        failed = worker.failed
        job_folder = Path(worker.folder)
        self.worker = None
        self._set_running(False)
        worker.deleteLater()

        if self._close_when_worker_finishes:
            self._close_when_worker_finishes = False
            QTimer.singleShot(0, self.close)
            return

        self._queue_job_reconciliation(job_folder)
        if failed:
            self._crawl_failed(error_message)
            return
        if summary is None:
            self._crawl_failed("The crawl worker finished without returning a result.")
            return
        self._crawl_completed(summary)

    def _crawl_completed(self, summary: dict) -> None:
        self._update_progress(summary)
        stopped = bool(summary.get("stopped"))
        folder = summary.get("output_dir", self.download_folder)
        errors = int(summary.get("errors", 0) or 0)
        if stopped:
            self.status_message.setText("Stopped")
            self._set_progress_idle()
            QMessageBox.information(
                self,
                self._dialog_title("Crawl Stopped"),
                "The crawl was stopped. Files already completed remain in the download folder.",
            )
            return

        limit_reached = bool(summary.get("limit_reached"))
        self.status_message.setText("Finished — URL safety limit reached" if limit_reached else "Finished")
        self._set_progress_finished()
        details = (
            "Crawl finished.\n\n"
            f"Files downloaded: {summary.get('downloaded_files', 0)}\n"
        )
        if limit_reached:
            details += (
                f"Safety limit: stopped discovering new URLs after {DEFAULT_MAX_URLS:,} unique URLs.\n"
            )
        type_counts = summary.get("type_counts", {}) or {}
        for key in DOWNLOAD_TYPE_KEYS:
            count = int(type_counts.get(key, 0) or 0)
            if count:
                details += f"{DOWNLOAD_TYPE_LABELS[key]}: {count}\n"
        details += f"Errors: {errors}\n"
        if errors:
            details += "\nSee Crawl Log → Errors for the failed URLs and reasons.\n"
        details += f"\nSaved in:\n{folder}"
        QMessageBox.information(self, self._dialog_title("Finished"), details)

    def _crawl_failed(self, message: str) -> None:
        self.status_message.setText("Failed")
        self._set_progress_idle()
        self._append_log(f"Fatal error: {message}")
        QMessageBox.critical(self, self._dialog_title("Crawl Failed"), message)

    def _set_running(self, running: bool) -> None:
        self.start_action.setEnabled(not running)
        self.stop_action.setEnabled(running)
        self.choose_folder_action.setEnabled(not running)
        self.download_types_action.setEnabled(not running)
        self.workers_action.setEnabled(not running)
        self.url_edit.setEnabled(not running)
        self.speed_combo.setEnabled(not running)
        self._sync_crawl_toggle_button(running)
        if running:
            self.status_message.setText("Crawling…")

    def _set_progress_running(self) -> None:
        self.busy_bar.setRange(0, 0)

    def _set_progress_finished(self) -> None:
        self.busy_bar.setRange(0, 1)
        self.busy_bar.setValue(1)

    def _set_progress_idle(self) -> None:
        self.busy_bar.setRange(0, 1)
        self.busy_bar.setValue(0)

    # ---------- UI helpers ----------
    def _focus_target_url(self) -> None:
        self.url_edit.setFocus()
        self.url_edit.selectAll()

    def _speed_value(self) -> int:
        text = self.speed_combo.currentText().strip()
        try:
            value = int(text)
        except ValueError:
            value = min(12, max(4, (os.cpu_count() or 4) * 2))
        value = max(1, min(value, 32))
        if self.speed_combo.currentText() != str(value):
            self.speed_combo.setCurrentText(str(value))
        return value

    def _set_speed_value(self, value: object) -> None:
        try:
            workers = max(1, min(int(value), 32))
        except (TypeError, ValueError):
            workers = min(12, max(4, (os.cpu_count() or 4) * 2))
        self.speed_combo.setCurrentText(str(workers))

    def choose_folder(self) -> None:
        initial = self.download_folder.strip() or str(Path.home() / "Downloads")
        selected = QFileDialog.getExistingDirectory(self, self._dialog_title("Choose Downloads Folder"), initial)
        if selected:
            self.download_folder = selected
            self.status_message.setText(f"Download folder: {selected}")
            self._refresh_download_tree()
            self._save_settings()

    def open_download_folder(self) -> None:
        folder = Path(self.download_folder.strip()).expanduser()
        if not folder.is_dir():
            QMessageBox.information(self, self._dialog_title("Download Folder"), "Choose a valid download folder first.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))

    def clear_log(self) -> None:
        self.log.clear()
        self.error_log.clear()
        self.log_tabs.setTabText(1, "Errors")
        self._session_logs.reset()

    def export_crawl_log(self) -> None:
        self._export_session_log(False, "qrawlina-crawl-log.txt", "Export Crawl Log")

    def _export_session_log(self, errors: bool, default_name: str, dialog_name: str) -> None:
        history = self._session_logs.errors if errors else self._session_logs.activity
        if errors and history.count == 0:
            QMessageBox.information(
                self, self._dialog_title("Error Log"), "There are no errors in the current crawl log."
            )
            return
        default_dir = Path(self.download_folder).expanduser()
        if not default_dir.is_dir():
            default_dir = Path.home() / "Downloads"
        selected, _ = QFileDialog.getSaveFileName(
            self, self._dialog_title(dialog_name), str(default_dir / default_name),
            "Text Files (*.txt);;Log Files (*.log);;All Files (*)",
        )
        if not selected:
            return
        target = Path(selected).expanduser()
        # Dialogs run nested event loops: reselect the current history after
        # confirmation. Actual copying runs without processing GUI events.
        history = self._session_logs.errors if errors else self._session_logs.activity
        try:
            history.export(target)
        except HistoryUnavailable:
            answer = QMessageBox.question(
                self, self._dialog_title(dialog_name),
                "Complete session history is unavailable. Export a labelled partial log "
                "containing available stored records and recent visible records? "
                "These sections may overlap.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            history = self._session_logs.errors if errors else self._session_logs.activity
            recent = (self.error_log if errors else self.log).toPlainText()
            try:
                try:
                    history.export(target, recent=recent)
                except HistoryUnavailable:
                    # The retained prefix became unreadable; export the visible
                    # records only, still explicitly labelled as partial.
                    history.export(target, recent=recent)
            except (OSError, ValueError) as exc:
                QMessageBox.critical(self, self._dialog_title(dialog_name), str(exc))
                return
            self.status_message.setText(f"Partial {dialog_name.lower()} exported")
            return
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, self._dialog_title(dialog_name), str(exc))
            return
        self.status_message.setText(f"{dialog_name} exported")

    @staticmethod
    def _format_file_size(size: int) -> str:
        value = float(max(0, size))
        units = ("B", "KiB", "MiB", "GiB")
        for unit in units:
            if value < 1024.0 or unit == units[-1]:
                if unit == "B":
                    return f"{int(value)} {unit}"
                return f"{value:.1f} {unit}"
            value /= 1024.0
        return f"{int(size)} B"

    @staticmethod
    def _download_type(path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix == ".html":
            return "HTML"
        if suffix == ".htm":
            return "HTM"
        if suffix == ".pdf":
            return "PDF"
        if suffix in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp", ".avif", ".tif", ".tiff"}:
            return "Image"
        if suffix == ".css":
            return "CSS"
        if suffix in {".js", ".mjs", ".cjs"}:
            return "JavaScript"
        if suffix in {".txt", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".yaml", ".yml", ".rss", ".atom"}:
            return "Text / Data"
        if suffix in {".mp3", ".mp4", ".m4a", ".m4v", ".wav", ".ogg", ".oga", ".ogv", ".webm", ".mov", ".mkv", ".flac", ".aac", ".opus"}:
            return "Media"
        if suffix in {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".zst"}:
            return "Archive"
        return suffix.lstrip(".").upper() or "File"

    @staticmethod
    def _is_download_tree_file(path: Path) -> bool:
        return eligible_name(path)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API name
        super().showEvent(event)
        self._discovery_enabled = True
        if self._discovery_pending is not None and not self._discovery_closing:
            self._discovery_timer.start()

    def _set_discovery_notice(self, text: str, kind: str = "") -> None:
        if self._discovery_notice is not None:
            index = self.download_tree.indexOfTopLevelItem(self._discovery_notice)
            if index >= 0:
                self.download_tree.takeTopLevelItem(index)
            self._discovery_notice = None
        self._discovery_notice_kind = kind
        if text:
            item = QTreeWidgetItem([text, "", "", ""])
            item.setDisabled(True)
            self.download_tree.addTopLevelItem(item)
            self._discovery_notice = item

    @staticmethod
    def _lexical_path(path: Path) -> Path:
        # No resolve/stat on the GUI thread; containment is checked by workers.
        return Path(os.path.abspath(os.path.expanduser(str(path))))

    def _refresh_download_tree(self) -> None:
        if self._discovery_closing:
            return
        root = self._lexical_path(Path(self.download_folder))
        if root != self._discovery_root:
            self._discovery_generation += 1
            self._discovery_root = root
            for worker in (self._discovery_worker, self._metadata_worker):
                if worker is not None:
                    worker.cancel.set()
            self._requests.clear()
            self._freshness.reset_history()
            self._removing = False
            self._remove_pending = iter(())
            self._filter_timer.stop()
            self._filter_pending = iter(())
            self._filter_matches.clear()
            self._filter_counts.clear()
            self._clear_tree_pending = bool(self._download_tree_items)
            if self._clear_tree_pending and self._discovery_sorting is None:
                self._discovery_sorting = self.download_tree.isSortingEnabled()
                self.download_tree.setSortingEnabled(False)
        self._filter_query = self.download_search.text().strip().casefold()
        self.download_tree.setToolTip(str(root))
        self._set_discovery_notice("Discovering downloaded files…", "loading")
        self._requests.add_scope(())
        self._discovery_pending = (self._discovery_generation, root)
        if self._discovery_enabled:
            self._discovery_timer.start()

    def _queue_job_reconciliation(self, folder: Path) -> None:
        if self._discovery_closing or self._discovery_root is None:
            return
        try:
            scope = self._lexical_path(folder).relative_to(self._discovery_root).parts
        except ValueError:
            return
        if not scope:
            return
        self._requests.add_scope(scope)
        self._discovery_pending = (self._discovery_generation, self._discovery_root)
        if self._discovery_enabled:
            self._discovery_timer.start()

    def _start_scan(self):
        scope = self._requests.take_scope()
        self._discovery_pending = ((self._discovery_generation, self._discovery_root)
                                   if self._requests.scopes else None)
        worker = FilesystemThread(self._discovery_root, self._discovery_generation, self,
                                  scope=scope, sequence=self._freshness.next())
        self._discovery_worker = worker
        if not scope and self._discovery_sorting is None:
            self._discovery_sorting = self.download_tree.isSortingEnabled()
            self.download_tree.setSortingEnabled(False)
        worker.start()

    def _drain_worker(self, worker, deadline):
        if worker.generation != self._discovery_generation or self._discovery_closing:
            worker.cancel.set()
            return worker.isFinished()
        for _ in range(128):
            if monotonic() >= deadline:
                return False
            try:
                record = next(worker.batch)
            except StopIteration:
                try:
                    worker.batch = iter(worker.output.get_nowait())
                except Empty:
                    return worker.isFinished() and worker.output.empty()
                record = next(worker.batch)
            if not worker.paths:
                worker.seen.add(record.parts)
            if self._record_is_current(record.parts, worker.sequence):
                self._insert_download_record(record, sequence=worker.sequence)
                self._freshness.commit(record.parts, worker.sequence)
        return False

    def _record_is_current(self, key, sequence):
        if not self._freshness.allows(key, sequence):
            return False
        for i in range(1, len(key)):
            prefix = key[:i]
            if not self._freshness.allows(prefix, sequence):
                return False
        item = self._download_tree_items.get(key)
        if item is not None and item.text(2) == "Folder":
            return all(self._freshness.allows(k, sequence) for k in self._file_keys.get(key[0], ())
                       if k[:len(key)] == key)
        return True

    def _scan_removals(self, worker):
        scope = worker.scope
        if scope:
            keys = self._file_keys.get(scope[0], set())
            return [k for k in keys if k[:len(scope)] == scope and k not in worker.seen]
        return [k for keys in self._file_keys.values() for k in keys if k not in worker.seen]

    def _poll_discovery(self) -> None:
        deadline = monotonic() + 0.006
        if not self._discovery_closing and self._clear_tree_pending:
            # Reverse insertion order normally visits leaves before their parents.
            for _ in range(128):
                if monotonic() >= deadline:
                    return
                if not self._download_tree_items:
                    self._clear_tree_pending = False
                    self._file_keys.clear()
                    break
                self._remove_tree_key(next(reversed(self._download_tree_items)), prune=False)
            if self._clear_tree_pending:
                return
        if not self._discovery_closing and self._removing:
            for _ in range(128):
                if monotonic() >= deadline:
                    return
                try:
                    key, sequence = next(self._remove_pending)
                except StopIteration:
                    self._removing = False
                    break
                # A newer record may have converted this old file key to a folder.
                if (key in self._file_keys.get(key[0], ()) and
                        self._freshness.allows(key, sequence)):
                    self._remove_tree_key(key)
                    self._freshness.commit(key, sequence)
        # Separate bounded metadata lane, so notifications need not wait for a historical scan.
        for attr in ("_metadata_worker", "_discovery_worker"):
            # Each lane gets a turn even under continuous download notifications.
            deadline = monotonic() + 0.003
            worker = getattr(self, attr)
            if worker is None:
                continue
            if not self._drain_worker(worker, deadline):
                continue
            if worker.generation == self._discovery_generation and not self._discovery_closing:
                if not worker.paths:
                    if worker.result.state in ("complete", "missing"):
                        keys = self._scan_removals(worker)
                        self._freshness.complete(worker.scope, worker.sequence)
                        self._remove_pending = iter(zip(keys, repeat(worker.sequence)))
                        self._removing = bool(keys)
                    self._finish_discovery(worker.result, worker.scope)
                elif worker.result.state == "incomplete":
                    self._set_discovery_notice("Downloaded file inspection incomplete.", "incomplete")
            worker.wait()
            worker.deleteLater()
            setattr(self, attr, None)
        if self._discovery_closing:
            if self._discovery_worker is None and self._metadata_worker is None:
                self._discovery_timer.stop()
                if self.worker is None:
                    QTimer.singleShot(0, self.close)
            return
        if self._metadata_worker is None and self._requests.files:
            worker = FilesystemThread(self._discovery_root, self._discovery_generation, self,
                                      paths=self._requests.take_files(), sequence=self._freshness.next())
            self._metadata_worker = worker
            worker.start()
        if self._discovery_worker is None and not self._removing and self._requests.scopes:
            self._start_scan()
        if (self._discovery_worker is None and self._metadata_worker is None
                and not self._requests.scopes and not self._requests.files and not self._removing):
            self._discovery_pending = None
            self._freshness.reset_history()
            self._discovery_timer.stop()
            if self._discovery_sorting is not None:
                self.download_tree.setSortingEnabled(self._discovery_sorting)
                self._discovery_sorting = None
            if self._discovery_notice_kind not in ("incomplete", "empty"):
                self._set_discovery_notice("" if self._download_tree_items else "No downloaded files yet.",
                                           "" if self._download_tree_items else "empty")

    def _finish_discovery(self, result: ScanResult, scope=()) -> None:
        if result.state == "incomplete":
            self._set_discovery_notice("Downloaded file discovery incomplete.", "incomplete")
            self.download_tree.setToolTip(
                f"{self.download_folder}\nDiscovery incomplete ({result.errors} filesystem errors).")
        elif not scope and result.state == "missing":
            self._set_discovery_notice("No download folder selected.", "empty")
        elif not scope:
            self.download_tree.setToolTip(str(self._discovery_root))
            self._set_discovery_notice("")

    def _add_download_tree_path(self, path: Path, *, apply_filter: bool = True) -> None:
        if self._discovery_closing or self._discovery_root is None or not self._is_download_tree_file(path):
            return
        path = self._lexical_path(path)
        try:
            parts = path.relative_to(self._discovery_root).parts
            scope = parts[:1] if len(parts) > 1 else ()
        except ValueError:
            # The engine reports resolved paths even for a symlinked root.
            # Let the worker validate the path; use the active job for overflow.
            scope = ()
            if self.worker is not None:
                try:
                    scope = self._lexical_path(Path(self.worker.folder)).relative_to(self._discovery_root).parts
                except ValueError:
                    pass
        self._requests.add_file(path, scope)
        if self._discovery_enabled:
            self._discovery_timer.start()

    def _remove_tree_key(self, key, *, prune=True):
        item = self._download_tree_items.get(key)
        if item is None:
            return
        # File/directory transitions can remove a subtree. Ordinary reconciliation
        # removes leaf files in bounded batches.
        while item.childCount():
            child = item.child(item.childCount()-1)
            child_key = key + (child.text(0),)
            self._remove_tree_key(child_key, prune=False)
        self._update_filter_match(key, False)
        self._download_tree_items.pop(key, None)
        keys = self._file_keys.get(key[0])
        if keys is not None:
            keys.discard(key)
            if not keys:
                self._file_keys.pop(key[0], None)
        parent = item.parent()
        if parent is not None:
            parent.takeChild(parent.indexOfChild(item))
        else:
            self.download_tree.takeTopLevelItem(self.download_tree.indexOfTopLevelItem(item))
        if prune and parent is not None and not parent.childCount():
            self._remove_tree_key(key[:-1])
        elif parent is not None and key[:-1] in self._download_tree_items:
            parent.setHidden(bool(self._filter_query) and not self._filter_counts.get(key[:-1]))

    def _insert_download_record(self, record: FileRecord, *, sequence=0) -> None:
        if self._discovery_notice_kind == "empty":
            self._set_discovery_notice("")
        size_text = self._format_file_size(record.size) if record.size is not None else "—"
        try:
            downloaded_text = (datetime.fromtimestamp(record.mtime).astimezone().strftime("%Y-%m-%d %H:%M:%S")
                               if record.mtime is not None else "—")
        except (OSError, OverflowError, ValueError):
            downloaded_text = "—"
        type_text = self._download_type(Path(record.path))
        parent = self.download_tree.invisibleRootItem()
        for index, part in enumerate(record.parts):
            key = record.parts[:index + 1]
            is_file = index == len(record.parts) - 1
            item = self._download_tree_items.get(key)
            if item is not None and (item.text(2) == "Folder") == is_file:
                self._remove_tree_key(key, prune=False)
                self._freshness.commit(key, sequence)
                item = None
            if item is None:
                values = [part, size_text, type_text, downloaded_text] if is_file else [part, "", "Folder", ""]
                item = QTreeWidgetItem(values)
                icon = QStyle.StandardPixmap.SP_FileIcon if is_file else QStyle.StandardPixmap.SP_DirIcon
                item.setIcon(0, self.style().standardIcon(icon))
                item.setData(0, Qt.ItemDataRole.UserRole, str(Path(*key)))
                parent.addChild(item)
                self._download_tree_items[key] = item
            elif is_file:
                for column, value in ((1, size_text), (2, type_text), (3, downloaded_text)):
                    if item.text(column) != value:
                        item.setText(column, value)
            if is_file:
                self._file_keys.setdefault(key[0], set()).add(key)
                if item.toolTip(0) != record.path:
                    item.setToolTip(0, record.path)
            parent = item
        # Incremental filtering: never walk the accumulated tree per arrival.
        self._apply_filter_key(record.parts)
        for i in range(1, len(record.parts)):
            self._apply_filter_key(record.parts[:i])

    def _update_filter_match(self, key, matches):
        previous = key in self._filter_matches
        if previous == matches:
            return
        if matches:
            self._filter_matches.add(key)
        else:
            self._filter_matches.discard(key)
        for i in range(1, len(key)+1):
            prefix = key[:i]
            count = self._filter_counts.get(prefix, 0) + (1 if matches else -1)
            if count:
                self._filter_counts[prefix] = count
            else:
                self._filter_counts.pop(prefix, None)
            item = self._download_tree_items.get(prefix)
            if item is not None:
                item.setHidden(bool(self._filter_query) and not count)

    def _apply_filter_key(self, key, *, expand=False) -> None:
        item = self._download_tree_items.get(key)
        if item is None:
            return
        query = self._filter_query
        matches = False
        if query:
            for i in range(1, len(key)+1):
                ancestor = self._download_tree_items[key[:i]]
                haystack = " ".join((ancestor.text(0), str(ancestor.data(0, Qt.ItemDataRole.UserRole) or ""), ancestor.text(2))).casefold()
                if query in haystack:
                    matches = True
                    break
        self._update_filter_match(key, matches)
        item.setHidden(bool(query) and not self._filter_counts.get(key))
        if query and matches and expand:
            for i in range(1, len(key)):
                self._download_tree_items[key[:i]].setExpanded(True)

    def _filter_download_tree(self, _text: str | None = None) -> None:
        self._filter_query = self.download_search.text().strip().casefold()
        self._filter_matches.clear()
        self._filter_counts.clear()
        self._filter_pending = iter(reversed(list(self._download_tree_items)))
        self._filter_timer.start()

    def _apply_filter_batch(self) -> None:
        deadline = monotonic() + 0.006
        for _ in range(128):
            if monotonic() >= deadline:
                return
            try:
                key = next(self._filter_pending)
            except StopIteration:
                self._filter_timer.stop()
                return
            self._apply_filter_key(key, expand=True)

    def _cancel_discovery_for_close(self) -> None:
        self._discovery_closing = True
        self._discovery_generation += 1
        self._discovery_pending = None
        self._requests.clear()
        self._removing = False
        self._clear_tree_pending = False
        self._remove_pending = iter(())
        self._filter_timer.stop()
        self._filter_pending = iter(())
        if self._discovery_worker is not None or self._metadata_worker is not None:
            for worker in (self._discovery_worker, self._metadata_worker):
                if worker is not None:
                    worker.cancel.set()
            self._discovery_timer.start()
        else:
            self._discovery_timer.stop()

    def _wait_discovery_on_exit(self) -> None:
        # Fallback for an externally ended event loop. Normal window close
        # waits asynchronously, without blocking user interaction.
        self._cancel_discovery_for_close()
        self._discovery_timer.stop()
        for attr in ("_discovery_worker", "_metadata_worker"):
            worker = getattr(self, attr)
            if worker is not None:
                worker.wait()
                setattr(self, attr, None)

    @staticmethod
    def _dialog_title(label: str) -> str:
        return f"{label} — {APP_NAME}"

    def set_default_tab(self, index: int) -> None:
        try:
            selected = max(0, min(int(index), self.log_tabs.count() - 1))
        except (TypeError, ValueError):
            selected = 0
        self.default_tab_index = selected
        action = self.default_tab_actions.get(selected)
        if action is not None:
            action.setChecked(True)
        self.log_tabs.setCurrentIndex(selected)
        self._save_settings()

    def toggle_status_bar(self, checked: bool) -> None:
        self.statusBar().setVisible(checked)
        self._save_settings()

    def show_documentation(self) -> None:
        readme = PROGRAM_DIR / "docs" / "README.md"
        if readme.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(readme)))
        else:
            QMessageBox.information(self, self._dialog_title("Documentation"), "README.md was not found.")

    def show_keyboard_shortcuts(self) -> None:
        if self.shortcuts_dialog is not None:
            self.shortcuts_dialog.show()
            self.shortcuts_dialog.raise_()
            self.shortcuts_dialog.activateWindow()
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(self._dialog_title("Keyboard Shortcuts"))
        dialog.setWindowIcon(self.windowIcon())
        dialog.setModal(False)
        dialog.setMinimumWidth(460)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        title = QLabel("<h3>Keyboard Shortcuts</h3>", dialog)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        def key_text(action: QAction, fallback: str = "—") -> str:
            value = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            return value or fallback

        rows = (
            ("<b>File</b>", ""),
            ("Open Downloads Folder", key_text(self.open_folder_action)),
            ("Choose Downloads Folder", key_text(self.choose_folder_action)),
            ("Exit", key_text(self.exit_action)),
            ("<br><b>Crawl</b>", ""),
            ("Start Crawl", key_text(self.start_action)),
            ("Stop Crawl", key_text(self.stop_action)),
            ("Clear Log", key_text(self.clear_log_action)),
            ("Export Crawl Log", key_text(self.export_log_action)),
            ("Target URL — start", "Enter / Return"),
            ("<br><b>Help</b>", ""),
            ("Documentation", key_text(self.documentation_action)),
            ("Keyboard Shortcuts", key_text(self.shortcuts_action)),
        )
        body = "<table cellspacing='4' cellpadding='2' width='100%'>"
        for label, shortcut in rows:
            body += f"<tr><td>{label}</td><td align='right'>{shortcut}</td></tr>"
        body += "</table>"
        shortcuts = QLabel(body, dialog)
        shortcuts.setTextFormat(Qt.TextFormat.RichText)
        shortcuts.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(shortcuts)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, parent=dialog)
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button is not None:
            ok_button.setText("OK")
        buttons.accepted.connect(dialog.close)
        layout.addWidget(buttons)

        dialog.finished.connect(lambda _result: setattr(self, "shortcuts_dialog", None))
        self.shortcuts_dialog = dialog
        dialog.show()

    def open_github_repository(self) -> None:
        QDesktopServices.openUrl(QUrl(PROJECT_URL))

    def report_an_issue(self) -> None:
        QDesktopServices.openUrl(QUrl(f"{PROJECT_URL}/issues/new"))

    def show_about(self) -> None:
        """Nuxpad 2-style About dialog, adapted to Qrawlina."""
        dialog = QDialog(self)
        dialog.setWindowTitle(self._dialog_title("About"))
        dialog.setModal(True)
        dialog.setMinimumWidth(390)
        dialog.setWindowIcon(self.windowIcon())

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(10)

        pixmap = QPixmap(str(ABOUT_LOGO)) if ABOUT_LOGO.is_file() else self.windowIcon().pixmap(112, 112)
        if not pixmap.isNull():
            logo_label = QLabel(dialog)
            logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            logo_label.setPixmap(
                pixmap.scaled(
                    112,
                    112,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            layout.addWidget(logo_label)

        title = QLabel(f"<h2>{APP_NAME}</h2>", dialog)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        version = QLabel(f"Version {APP_VERSION}", dialog)
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(version)

        tagline = QLabel("<b>Friendly. Fast. Focused</b>", dialog)
        tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(tagline)

        description = QLabel(
            "A lightweight graphical website crawler for traversing a site and "
            "downloading the same-site file types you choose.",
            dialog,
        )
        description.setWordWrap(True)
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(description)

        details = QLabel(
            f'<a href="{PROJECT_URL}">github.com/pythoine/qrawlina</a><br>'
            "Built with Python, PyQt6, Requests and Beautiful Soup.<br>"
            f"<b>Configuration:</b> {html.escape(str(self.config_file))}<br><br>"
            f'Copyright © 2026 Bruno Machado (<a href="{PROFILE_URL}">brunonlinespace</a>)<br>'
            "Licensed under the GNU General Public License v3 or later.",
            dialog,
        )
        details.setAlignment(Qt.AlignmentFlag.AlignCenter)
        details.setOpenExternalLinks(True)
        details.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        layout.addWidget(details)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, parent=dialog)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    def _append_log(self, text: str) -> None:
        self._session_logs.append(text)

        self.log.appendPlainText(text)
        bar = self.log.verticalScrollBar()
        bar.setValue(bar.maximum())

        if is_error_record(text):
            self.error_log.appendPlainText(text)
            error_bar = self.error_log.verticalScrollBar()
            error_bar.setValue(error_bar.maximum())

        download_prefixes = ("HTML:", "PDF:", "IMAGE:", "CSS:", "JS:", "DATA:", "MEDIA:", "ARCHIVE:", "FILE:")
        if text.startswith(download_prefixes):
            _kind, _separator, path_text = text.partition(":")
            if path_text.strip():
                self._add_download_tree_path(Path(path_text.strip()))

    def _reset_counts(self) -> None:
        self.download_count.setText("Downloaded Files: 0")
        self.error_count.setText("Errors: 0")
        self.log_tabs.setTabText(1, "Errors")

    def _custom_icon(self, name: str) -> QIcon:
        palette_colour = self.palette().color(self.backgroundRole())
        theme = "light" if palette_colour.lightness() >= 128 else "dark"
        candidate = ASSET_DIR / "markopad-icons" / theme / f"{name}.png"
        if candidate.is_file():
            return QIcon(str(candidate))
        fallback = ASSET_DIR / "markopad-icons" / "light" / f"{name}.png"
        return QIcon(str(fallback)) if fallback.is_file() else QIcon()

    def _harden_config_permissions(self) -> None:
        """Keep URL/history preferences private on POSIX systems where possible."""
        if os.name == "nt":
            return
        try:
            if self.config_directory.exists():
                self.config_directory.chmod(0o700)
            if self.config_file.exists():
                self.config_file.chmod(0o600)
        except OSError:
            # A read-only/unusual filesystem should not prevent Qrawlina starting.
            pass

    def _close_session_log_stream(self) -> None:
        self._session_logs.close()

    def _restore_settings(self) -> None:
        last_url = self.settings.value("last_url", None)
        download_folder = self.settings.value("download_folder", None)
        workers = self.settings.value("workers", None)
        download_types = self.settings.value("download_types", None)
        geometry = self.settings.value("geometry")
        layout_mode = self.settings.value("layout_mode", 1)
        default_tab = self.settings.value("default_tab", 0)
        show_status = self.settings.value("show_status", True)

        # Legacy Crawlindo experimental fallback (base shell only).
        if not self._config_existed_at_start and last_url is None and download_folder is None:
            legacy_settings = []
            if LEGACY_EXP9_CONFIG_FILE.is_file() and LEGACY_EXP9_CONFIG_FILE != CONFIG_FILE:
                legacy_settings.append(
                    QSettings(str(LEGACY_EXP9_CONFIG_FILE), QSettings.Format.IniFormat)
                )
            legacy_settings.extend((
                QSettings(ORGANISATION, "Crawlindo"),
                QSettings(ORGANISATION, "WebCrawlerExperimental"),
            ))
            for legacy in legacy_settings:
                legacy_url = legacy.value("last_url", None)
                legacy_folder = legacy.value("download_folder", None)
                if legacy_url is None and legacy_folder is None:
                    continue
                last_url = legacy_url or ""
                if legacy_folder:
                    old_default = Path.home() / "Downloads" / "downloaded_site"
                    try:
                        legacy_path = Path(str(legacy_folder)).expanduser()
                    except (TypeError, ValueError):
                        legacy_path = old_default
                    download_folder = (
                        str(DEFAULT_DOWNLOAD_FOLDER)
                        if legacy_path == old_default
                        else str(legacy_folder)
                    )
                workers = legacy.value("workers", workers)
                download_types = legacy.value("download_types", download_types)
                layout_mode = legacy.value("layout_mode", layout_mode)
                default_tab = legacy.value("default_tab", default_tab)
                show_status = legacy.value("show_status", show_status)
                if geometry is None:
                    geometry = legacy.value("geometry")
                break

        self._set_url_text(str(last_url or ""))
        self.download_folder = str(download_folder or self.download_folder)
        self._set_speed_value(workers)
        self.download_types = self._parse_download_types_setting(download_types)

        try:
            self.layout_mode = max(1, min(int(layout_mode), 4))
        except (TypeError, ValueError):
            self.layout_mode = 1
        self.layout_actions[self.layout_mode].setChecked(True)

        try:
            self.default_tab_index = max(0, min(int(default_tab), self.log_tabs.count() - 1))
        except (TypeError, ValueError):
            self.default_tab_index = 0
        self.default_tab_actions[self.default_tab_index].setChecked(True)
        self.log_tabs.setCurrentIndex(self.default_tab_index)

        def as_bool(value: object, default: bool = True) -> bool:
            if isinstance(value, bool):
                return value
            if value is None:
                return default
            return str(value).strip().lower() not in {"0", "false", "no", "off"}

        self.show_status_action.setChecked(as_bool(show_status))
        self.log_frame.setVisible(True)
        self.statusBar().setVisible(self.show_status_action.isChecked())
        self.apply_layout_mode()
        self._refresh_download_tree()

        if geometry is not None:
            self.restoreGeometry(geometry)

    def _save_settings(self) -> None:
        if self._migration_failed:
            return
        self.settings.setValue("last_url", self.url_edit.text().strip())
        self.settings.setValue("download_folder", self.download_folder.strip())
        self.settings.setValue("workers", self._speed_value())
        self.settings.setValue("download_types", ",".join(key for key in DOWNLOAD_TYPE_KEYS if key in self.download_types))
        self.settings.setValue("layout_mode", self.layout_mode)
        self.settings.setValue("default_tab", self.default_tab_index)
        self.settings.remove("show_log")
        self.settings.setValue("show_status", self.show_status_action.isChecked())
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.sync()
        self._harden_config_permissions()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        self._save_settings()
        if self._close_when_worker_finishes and self.worker is not None:
            event.ignore()
            return
        if self.worker and self.worker.isRunning():
            answer = QMessageBox.question(
                self,
                self._dialog_title("Crawl in Progress"),
                "A crawl is still running. Stop it and exit when cleanup is complete?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._close_when_worker_finishes = True
            self._cancel_discovery_for_close()
            self.status_message.setText("Stopping before exit…")
            self.worker.stop()
            event.ignore()
            return
        if self.worker is not None:
            # The crawler may have returned while its finished signal is queued.
            self._close_when_worker_finishes = True
            self._cancel_discovery_for_close()
            event.ignore()
            return
        self._cancel_discovery_for_close()
        if self._discovery_worker is not None or self._metadata_worker is not None:
            self.status_message.setText("Finishing file discovery before exit…")
            event.ignore()
            return
        self._close_session_log_stream()
        event.accept()


class QrawlinaWindow(_QrawlinaLegacyWindow):
    """Workflow-first Qrawlina shell; the stable crawler engine remains unchanged."""

    def __init__(self) -> None:
        self.default_tab_key = "results"
        self.review_tab_order = ["results", "errors", "activity"]
        self.sidebar_width = 320
        self.automatic_full_export = False
        self._restoring_settings = False
        self._initial_layout_finalized = False
        self._configuration_scrollbar_reserve = 0
        self._current_job_folder: Path | None = None
        super().__init__()
        # The legacy constructor owns behavioural state, but this experimental
        # interface derives its minimum from visible content instead of carrying
        # the former fixed 760x520 minimum forward.
        self.setMinimumSize(0, 0)
        self.setAcceptDrops(True)
        QTimer.singleShot(
            0,
            lambda: self._update_adaptive_window_constraints(
                compact=not self.show_review_action.isChecked()
            ),
        )

    @staticmethod
    def _section_heading(text: str, parent: QWidget) -> QLabel:
        label = QLabel(f"<b>{html.escape(text)}</b>", parent)
        label.setObjectName("workflowSectionHeading")
        return label

    # ---------- New workflow interface ----------
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)
        self.main_layout = QVBoxLayout(central)
        self.main_layout.setContentsMargins(6, 6, 6, 6)
        self.main_layout.setSpacing(6)

        self.app_menu_bar = self.menuBar()
        self.app_menu_bar.clear()
        self._make_file_menu()
        self._make_view_menu()
        self._make_crawl_menu()
        self._make_help_menu()
        self.app_menu_bar.show()

        self._build_workflow_panel()
        self._build_log_panel()
        self._build_status_bar()

        # SOURCE and PROGRESS are permanent full-width zones. Only the middle
        # Configuration/Review workspace changes with View -> Layout.
        self.main_layout.addWidget(self.source_section, 0, Qt.AlignmentFlag.AlignTop)

        self.workspace_splitter = QSplitter(Qt.Orientation.Vertical, central)
        self.workspace_splitter.setObjectName("configurationReviewSplitter")
        self.workspace_splitter.setChildrenCollapsible(False)
        self.workspace_splitter.splitterMoved.connect(self._sidebar_splitter_moved)

        self.configuration_slot = QWidget(central)
        self.configuration_slot.setObjectName("configurationSlot")
        self.configuration_slot_layout = QVBoxLayout(self.configuration_slot)
        self.configuration_slot_layout.setContentsMargins(0, 0, 0, 0)
        self.configuration_slot_layout.setSpacing(0)
        self.configuration_slot_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.configuration_scroll = QScrollArea(self.configuration_slot)
        self.configuration_scroll.setObjectName("configurationScrollArea")
        self.configuration_scroll.setWidgetResizable(True)
        self.configuration_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.configuration_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.configuration_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.configuration_scroll.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.configuration_scroll.setWidget(self.configuration_panel)
        self.configuration_scroll.verticalScrollBar().rangeChanged.connect(
            self._configuration_scroll_range_changed
        )
        self.configuration_slot_layout.addWidget(self.configuration_scroll)

        self.workspace_splitter.addWidget(self.configuration_slot)
        self.workspace_splitter.addWidget(self.review_panel)
        self.main_layout.addWidget(self.workspace_splitter, 1)
        self.main_layout.addWidget(self.action_section, 0, Qt.AlignmentFlag.AlignBottom)

    def _build_workflow_panel(self) -> None:
        # SOURCE -----------------------------------------------------------------
        self.source_section = QFrame(self)
        self.source_section.setObjectName("crawlSourceSection")
        self.source_section.setFrameShape(QFrame.Shape.StyledPanel)
        self.source_section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        source_layout = QVBoxLayout(self.source_section)
        source_layout.setContentsMargins(8, 6, 8, 8)
        source_layout.setSpacing(4)
        source_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        source_layout.addWidget(self._section_heading("SOURCE", self.source_section))

        source_hint = QLabel("Insert website link:", self.source_section)
        source_hint.setObjectName("workflowFieldLabel")
        source_layout.addWidget(source_hint)
        self.url_edit = WebsiteLinkEdit(self.source_section)
        self.url_edit.setObjectName("websiteUrlEntry")
        self.url_edit.setPlaceholderText("https://example.com/")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.returnPressed.connect(self.start_crawl)
        self.url_edit.linkDropped.connect(self._source_link_dropped)
        self.url_edit.setToolTip("Type, paste, or drag an HTTP(S) website link here")
        self.url_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        source_layout.addWidget(self.url_edit)

        # CONFIGURATION ----------------------------------------------------------
        self.configuration_panel = QFrame(self)
        self.configuration_panel.setObjectName("crawlConfigurationPanel")
        self.configuration_panel.setFrameShape(QFrame.Shape.StyledPanel)
        self.configuration_layout = QVBoxLayout(self.configuration_panel)
        self.configuration_layout.setContentsMargins(8, 6, 8, 8)
        self.configuration_layout.setSpacing(6)
        self.configuration_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.configuration_heading = self._section_heading("CONFIGURATION", self.configuration_panel)
        self.configuration_layout.addWidget(self.configuration_heading)

        self.configuration_sections_host = QWidget(self.configuration_panel)
        self.configuration_sections_layout = QBoxLayout(
            QBoxLayout.Direction.TopToBottom, self.configuration_sections_host
        )
        self.configuration_sections_layout.setContentsMargins(0, 0, 0, 0)
        self.configuration_sections_layout.setSpacing(8)
        self.configuration_sections_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.configuration_sections_host.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum
        )
        self.configuration_layout.addWidget(self.configuration_sections_host)
        self.configuration_layout.addStretch(1)

        # CRAWL options ----------------------------------------------------------
        self.output_section = QFrame(self.configuration_sections_host)
        self.output_section.setObjectName("configurationCrawlSection")
        self.output_section.setFrameShape(QFrame.Shape.NoFrame)
        self.output_layout = QVBoxLayout(self.output_section)
        self.output_layout.setContentsMargins(0, 0, 0, 0)
        self.output_layout.setSpacing(4)
        self.output_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.output_heading = self._section_heading("CRAWL", self.output_section)
        self.output_layout.addWidget(self.output_heading)

        self.output_controls_host = QWidget(self.output_section)
        self.output_controls_layout = QBoxLayout(
            QBoxLayout.Direction.LeftToRight, self.output_controls_host
        )
        self.output_controls_layout.setContentsMargins(0, 0, 0, 0)
        self.output_controls_layout.setSpacing(6)
        self.output_controls_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.output_layout.addWidget(self.output_controls_host)
        self.output_field_hosts: list[QWidget] = []

        def output_field(label_text: str) -> tuple[QWidget, QVBoxLayout]:
            host = QWidget(self.output_controls_host)
            host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            layout = QVBoxLayout(host)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(2)
            layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            field_label = QLabel(label_text, host)
            field_label.setObjectName("workflowFieldLabel")
            layout.addWidget(field_label)
            self.output_controls_layout.addWidget(host)
            self.output_field_hosts.append(host)
            return host, layout

        workers_host, workers_layout = output_field("Workers")
        self.speed_combo = QComboBox(workers_host)
        self.speed_combo.setObjectName("workersCombo")
        self.speed_combo.setEditable(True)
        self.speed_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.speed_combo.addItems(["1", "2", "4", "6", "8", "10", "12", "16", "20", "24", "28", "32"])
        self.speed_combo.setAccessibleName("Workers")
        self.speed_combo.setToolTip("Concurrent downloads (1–32)")
        speed_edit = self.speed_combo.lineEdit()
        if speed_edit is not None:
            speed_edit.setValidator(QIntValidator(1, 32, self.speed_combo))
            speed_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
            speed_edit.setMaxLength(2)
        workers_layout.addWidget(self.speed_combo)

        types_host, types_layout = output_field("Download Types")
        self.download_types_button = QToolButton(types_host)
        self.download_types_button.setDefaultAction(self.download_types_action)
        self.download_types_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.download_types_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        types_layout.addWidget(self.download_types_button)

        # SAVING -----------------------------------------------------------------
        self.destination_section = QFrame(self.configuration_sections_host)
        self.destination_section.setObjectName("configurationSavingSection")
        self.destination_section.setFrameShape(QFrame.Shape.NoFrame)
        self.destination_layout = QVBoxLayout(self.destination_section)
        self.destination_layout.setContentsMargins(0, 0, 0, 0)
        self.destination_layout.setSpacing(4)
        self.destination_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.destination_heading = self._section_heading("SAVING", self.destination_section)
        self.destination_layout.addWidget(self.destination_heading)

        self.destination_field_row = QWidget(self.destination_section)
        self.destination_field_row_layout = QHBoxLayout(self.destination_field_row)
        self.destination_field_row_layout.setContentsMargins(0, 0, 0, 0)
        self.destination_field_row_layout.setSpacing(4)
        self.destination_field_row_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.destination_field_label = QLabel("Current save path:", self.destination_field_row)
        self.destination_field_label.setObjectName("workflowFieldLabel")
        self.destination_field_row_layout.addWidget(self.destination_field_label)
        self.folder_display = QLabel(self.destination_field_row)
        self.folder_display.setObjectName("downloadFolderDisplay")
        self.folder_display.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.folder_display.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.destination_field_row_layout.addWidget(self.folder_display, 1)
        self.destination_layout.addWidget(self.destination_field_row)

        self.destination_buttons_host = QWidget(self.destination_section)
        self.destination_buttons_layout = QBoxLayout(
            QBoxLayout.Direction.LeftToRight, self.destination_buttons_host
        )
        self.destination_buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.destination_buttons_layout.setSpacing(4)
        self.destination_buttons_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.destination_layout.addWidget(self.destination_buttons_host)
        self.open_folder_button = QToolButton(self.destination_buttons_host)
        self.open_folder_button.setDefaultAction(self.open_folder_action)
        self.open_folder_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.destination_buttons_layout.addWidget(self.open_folder_button)
        self.choose_folder_button = QToolButton(self.destination_buttons_host)
        self.choose_folder_button.setDefaultAction(self.choose_folder_action)
        self.choose_folder_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.destination_buttons_layout.addWidget(self.choose_folder_button)

        # LOGS sidebar convenience ----------------------------------------------
        self.logs_section = QFrame(self.configuration_sections_host)
        self.logs_section.setObjectName("configurationLogsSection")
        self.logs_section.setFrameShape(QFrame.Shape.StyledPanel)
        self.logs_layout = QVBoxLayout(self.logs_section)
        self.logs_layout.setContentsMargins(8, 6, 8, 8)
        self.logs_layout.setSpacing(4)
        self.logs_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.logs_heading = self._section_heading("LOGS", self.logs_section)
        self.logs_layout.addWidget(self.logs_heading)
        self.logs_buttons_host = QWidget(self.logs_section)
        self.logs_buttons_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.logs_buttons_host)
        self.logs_buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.logs_buttons_layout.setSpacing(4)
        self.logs_buttons_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.logs_layout.addWidget(self.logs_buttons_host)
        self.clear_log_button = QToolButton(self.logs_buttons_host)
        self.clear_log_button.setDefaultAction(self.clear_log_action)
        self.clear_log_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.logs_buttons_layout.addWidget(self.clear_log_button)
        self.export_log_button = QToolButton(self.logs_buttons_host)
        self.export_log_button.setText("Export Crawl Logs")
        self.export_log_button.setIcon(self._custom_icon("save-as"))
        self.export_log_button.setMenu(self.export_crawl_logs_menu)
        self.export_log_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.export_log_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.logs_buttons_layout.addWidget(self.export_log_button)

        self.configuration_sections_layout.addWidget(self.output_section)
        self.configuration_sections_layout.addWidget(self.destination_section)
        self.configuration_sections_layout.addWidget(self.logs_section)
        self._sync_folder_display()

        # PROGRESS ---------------------------------------------------------------
        self.action_section = QFrame(self)
        self.action_section.setObjectName("crawlActionStrip")
        self.action_section.setFrameShape(QFrame.Shape.StyledPanel)
        self.action_section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        action_layout = QVBoxLayout(self.action_section)
        action_layout.setContentsMargins(8, 6, 8, 6)
        action_layout.setSpacing(4)
        action_layout.setAlignment(Qt.AlignmentFlag.AlignBottom)
        self.progress_heading = self._section_heading("PROGRESS", self.action_section)
        action_layout.addWidget(self.progress_heading)
        self.progress_controls_host = QWidget(self.action_section)
        self.progress_controls_layout = QHBoxLayout(self.progress_controls_host)
        self.progress_controls_layout.setContentsMargins(0, 0, 0, 0)
        self.progress_controls_layout.setSpacing(8)
        self.progress_controls_layout.setAlignment(Qt.AlignmentFlag.AlignBottom)
        action_layout.addWidget(self.progress_controls_host)
        self.busy_bar = QProgressBar(self.progress_controls_host)
        self.busy_bar.setObjectName("crawlProgressBar")
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setRange(0, 1)
        self.busy_bar.setValue(0)
        self.busy_bar.setMaximumHeight(18)
        self.busy_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.progress_controls_layout.addWidget(self.busy_bar, 1)
        self.crawl_toggle_button = QToolButton(self.progress_controls_host)
        self.crawl_toggle_button.setObjectName("crawlStartStopButton")
        self.crawl_toggle_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.crawl_toggle_button.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
        self.crawl_toggle_button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.crawl_toggle_button.setMinimumWidth(135)
        self.crawl_toggle_button.setPopupMode(QToolButton.ToolButtonPopupMode.DelayedPopup)
        self.crawl_toggle_button.setMenu(None)
        self.crawl_toggle_button.setStyleSheet(
            "QToolButton#crawlStartStopButton::menu-indicator { image: none; width: 0px; }"
        )
        self.progress_controls_layout.addWidget(self.crawl_toggle_button)
        self._sync_crawl_toggle_button(False)
        self._normalise_primary_control_sizes()

    def _build_log_panel(self) -> None:
        self.review_panel = QFrame(self)
        self.review_panel.setObjectName("crawlReviewPanel")
        self.review_panel.setFrameShape(QFrame.Shape.StyledPanel)
        review_layout = QVBoxLayout(self.review_panel)
        review_layout.setContentsMargins(8, 8, 8, 8)
        review_layout.setSpacing(6)
        self.review_heading = self._section_heading("REVIEW", self.review_panel)
        review_layout.addWidget(self.review_heading)

        self.log_tabs = QTabWidget(self.review_panel)
        self.log_tabs.setObjectName("crawlInspectorTabs")
        self.log_tabs.setMovable(True)
        self.log_tabs.tabBar().tabMoved.connect(self._review_tab_moved)
        review_layout.addWidget(self.log_tabs, 1)

        self.downloaded_files_page = QWidget(self.log_tabs)
        downloaded_layout = QVBoxLayout(self.downloaded_files_page)
        downloaded_layout.setContentsMargins(0, 0, 0, 0)
        downloaded_layout.setSpacing(4)
        self.download_search = QLineEdit(self.downloaded_files_page)
        self.download_search.setObjectName("downloadedFilesSearch")
        self.download_search.setPlaceholderText("Search downloaded files…")
        self.download_search.setClearButtonEnabled(True)
        self.download_search.textChanged.connect(self._filter_download_tree)
        downloaded_layout.addWidget(self.download_search)
        self.download_tree = QTreeWidget(self.downloaded_files_page)
        self.download_tree.setObjectName("downloadedFilesTree")
        self.download_tree.setColumnCount(4)
        self.download_tree.setHeaderLabels(["Name", "Size", "Type", "Downloaded"])
        self.download_tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.download_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.download_tree.setUniformRowHeights(True)
        self.download_tree.setSortingEnabled(True)
        self.download_tree.sortItems(0, Qt.SortOrder.AscendingOrder)
        self.download_tree.setColumnWidth(0, 440)
        self.download_tree.setColumnWidth(1, 100)
        self.download_tree.setColumnWidth(2, 90)
        self.download_tree.setColumnWidth(3, 175)
        downloaded_layout.addWidget(self.download_tree, 1)
        self.results_page = self.downloaded_files_page
        self.log_tabs.addTab(self.results_page, "Downloaded Files")

        self.error_log = QPlainTextEdit(self.log_tabs)
        self.error_log.setReadOnly(True)
        self.error_log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.error_log.setPlaceholderText("Errors from the current crawl will appear here.")
        self.error_log.document().setMaximumBlockCount(5000)
        self.log_tabs.addTab(self.error_log, "Errors")

        self.log = QPlainTextEdit(self.log_tabs)
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setPlaceholderText("Crawl activity will appear here.")
        self.log.document().setMaximumBlockCount(5000)
        self.log_tabs.addTab(self.log, "Activity")
        self.review_pages = {
            "results": self.results_page,
            "errors": self.error_log,
            "activity": self.log,
        }

    # ---------- Menus/actions ----------
    def _make_file_menu(self) -> None:
        self.file_menu = self.app_menu_bar.addMenu("&File")
        self.open_folder_action = self._action("Open Downloads Folder", self.open_download_folder, "Ctrl+O")
        self.choose_folder_action = self._action("Choose Downloads Folder…", self.choose_folder, "Ctrl+Shift+O")
        self.exit_action = self._action("Exit", self.close, "Ctrl+Q")
        self.open_folder_action.setIcon(self._custom_icon("open"))
        self.choose_folder_action.setIcon(self._custom_icon("open-folder"))
        self.exit_action.setIcon(self._custom_icon("exit"))
        self.file_menu.addAction(self.open_folder_action)
        self.file_menu.addAction(self.choose_folder_action)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.exit_action)

    def _make_view_menu(self) -> None:
        self.view_menu = self.app_menu_bar.addMenu("&View")
        self.show_configuration_action = self._action(
            "Configuration", self.toggle_configuration, "Ctrl+Alt+C", checkable=True
        )
        self.show_configuration_action.setChecked(True)
        self.show_review_action = self._action("Review", self.toggle_review, "Ctrl+Alt+R", checkable=True)
        self.show_review_action.setChecked(True)
        self.show_status_action = self._action("Status Bar", self.toggle_status_bar, "Ctrl+Alt+S", checkable=True)
        self.show_status_action.setChecked(True)
        self.view_menu.addAction(self.show_configuration_action)
        self.view_menu.addAction(self.show_review_action)
        self.view_menu.addAction(self.show_status_action)
        self.view_menu.addSeparator()

        default_menu = self.view_menu.addMenu("Default Review")
        self.default_tab_action_group = QActionGroup(self)
        self.default_tab_action_group.setExclusive(True)
        self.default_tab_actions: dict[str, QAction] = {}
        for key, label in (("results", "Downloaded Files"), ("errors", "Errors"), ("activity", "Activity")):
            action = QAction(label, self, checkable=True)
            action.triggered.connect(lambda _checked=False, selected=key: self.set_default_tab(selected))
            self.default_tab_action_group.addAction(action)
            default_menu.addAction(action)
            self.default_tab_actions[key] = action
        self.default_tab_actions["results"].setChecked(True)

        layout_menu = self.view_menu.addMenu("Layout")
        self.layout_action_group = QActionGroup(self)
        self.layout_action_group.setExclusive(True)
        self.layout_actions: dict[int, QAction] = {}
        labels = {
            1: "Configuration — Top",
            2: "Configuration — Bottom",
            3: "Configuration — Left Sidebar",
            4: "Configuration — Right Sidebar",
        }
        for mode, label in labels.items():
            if mode == 3:
                layout_menu.addSeparator()
            action = QAction(label, self, checkable=True)
            action.triggered.connect(lambda _checked=False, selected=mode: self.set_layout_mode(selected))
            self.layout_action_group.addAction(action)
            layout_menu.addAction(action)
            self.layout_actions[mode] = action
        self.layout_actions[1].setChecked(True)

    def _make_crawl_menu(self) -> None:
        self.crawl_menu = self.app_menu_bar.addMenu("&Crawl")
        self.source_action = self._action("Source…", self.show_source_dialog, "Ctrl+S")
        self.download_types_action = self._action("Download Types…", self.show_download_types_dialog)
        self.workers_action = self._action("Workers…", self.show_workers_dialog)
        self.start_action = self._action("Start Crawl", self.start_crawl, "F5")
        self.stop_action = self._action("Stop Crawl", self.stop_crawl, "Shift+F5")
        self.clear_log_action = self._action("Clear This Log", self.clear_log, "Ctrl+Del")
        self.export_log_action = self._action("Export Full Log Now…", self.export_full_log_now, "Ctrl+E")
        self.export_error_log_action = self._action("Export Error Log Now…", self.export_error_log_now)
        self.automatic_full_export_action = self._action(
            "Automatic Full Export", self.toggle_automatic_full_export, checkable=True
        )
        self.source_action.setIcon(self._custom_icon("insert-link"))
        self.download_types_action.setIcon(self._custom_icon("new"))
        self.workers_action.setIcon(self._custom_icon("find"))
        self.start_action.setIcon(self._custom_icon("find"))
        self.stop_action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaStop))
        self.clear_log_action.setIcon(self._custom_icon("delete-text"))

        self.crawl_menu.addAction(self.source_action)
        self.crawl_menu.addSeparator()
        self.crawl_menu.addAction(self.download_types_action)
        self.crawl_menu.addAction(self.workers_action)
        self.crawl_menu.addSeparator()
        self.crawl_menu.addAction(self.start_action)
        self.crawl_menu.addAction(self.stop_action)
        self.crawl_menu.addSeparator()
        self.crawl_menu.addAction(self.clear_log_action)
        self.export_crawl_logs_menu = self.crawl_menu.addMenu("Export Crawl Logs")
        self.export_crawl_logs_menu.setIcon(self._custom_icon("save-as"))
        self.export_crawl_logs_menu.addAction(self.automatic_full_export_action)
        self.export_crawl_logs_menu.addSeparator()
        self.export_crawl_logs_menu.addAction(self.export_log_action)
        self.export_crawl_logs_menu.addAction(self.export_error_log_action)

    def _make_help_menu(self) -> None:
        self.help_menu = self.app_menu_bar.addMenu("&Help")
        self.documentation_action = self._action("Documentation", self.show_documentation, "F1")
        self.shortcuts_action = self._action("Keyboard Shortcuts", self.show_keyboard_shortcuts, "Ctrl+Shift+/")
        self.github_action = self._action("GitHub Repository", self.open_github_repository)
        self.issue_action = self._action("Report an Issue", self.report_an_issue)
        self.about_action = self._action(f"About {APP_NAME}", self.show_about)
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)
        for action, icon_name in (
            (self.documentation_action, "documentation"),
            (self.shortcuts_action, "shortcuts"),
            (self.github_action, "github"),
            (self.issue_action, "issue"),
            (self.about_action, "about"),
        ):
            action.setIcon(self._custom_icon(icon_name))
        self.help_menu.addAction(self.documentation_action)
        self.help_menu.addSeparator()
        self.help_menu.addAction(self.shortcuts_action)
        self.help_menu.addSeparator()
        self.help_menu.addAction(self.github_action)
        self.help_menu.addAction(self.issue_action)
        self.help_menu.addSeparator()
        self.help_menu.addAction(self.about_action)

    # ---------- Drag/drop + source ----------
    def _source_link_dropped(self, _url: str) -> None:
        self.status_message.setText("Website link inserted")
        self._save_settings()

    def dragEnterEvent(self, event) -> None:
        if WebsiteLinkEdit._website_link_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if WebsiteLinkEdit._website_link_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        url = WebsiteLinkEdit._website_link_from_mime(event.mimeData())
        if not url:
            super().dropEvent(event)
            return
        self.url_edit.setText(url)
        self.url_edit.setFocus()
        self._source_link_dropped(url)
        event.acceptProposedAction()

    def show_source_dialog(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(self._dialog_title("Source"))
        dialog.setWindowIcon(self.windowIcon())
        dialog.setMinimumWidth(520)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(8)
        label = QLabel("Insert website link:", dialog)
        label.setObjectName("workflowFieldLabel")
        layout.addWidget(label)
        source_edit = WebsiteLinkEdit(dialog)
        source_edit.setPlaceholderText("https://example.com/")
        source_edit.setClearButtonEnabled(True)
        source_edit.setText(self.url_edit.text())
        source_edit.selectAll()
        layout.addWidget(source_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        source_edit.returnPressed.connect(dialog.accept)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            text = source_edit.text().strip()
            try:
                text = normalise_start_url(text) if text else ""
            except ValueError as exc:
                QMessageBox.warning(self, self._dialog_title("Source"), str(exc))
                return
            self.url_edit.setText(text)
            self.url_edit.setFocus()
            self._save_settings()

    # ---------- Layout controller ----------
    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._initial_layout_finalized:
            return
        self._initial_layout_finalized = True
        QTimer.singleShot(0, self._finalize_initial_layout_geometry)

    def _finalize_initial_layout_geometry(self) -> None:
        if not self.isVisible():
            return
        for widget in (
            self.source_section,
            self.configuration_panel,
            self.configuration_slot,
            self.review_panel,
            self.action_section,
            self.workspace_splitter,
        ):
            widget.ensurePolished()
            widget.updateGeometry()
        for layout in (
            self.main_layout,
            self.configuration_layout,
            self.configuration_sections_layout,
            self.output_layout,
            self.output_controls_layout,
            self.destination_layout,
            self.destination_field_row_layout,
            self.destination_buttons_layout,
        ):
            layout.invalidate()
            layout.activate()
        self.apply_layout_mode()
        self.centralWidget().updateGeometry()
        self.centralWidget().layout().activate()
        self._update_adaptive_window_constraints(compact=not self.show_review_action.isChecked())

    def _normalise_primary_control_sizes(self) -> None:
        controls = [
            self.speed_combo,
            self.download_types_button,
            self.open_folder_button,
            self.choose_folder_button,
            self.clear_log_button,
            self.export_log_button,
            self.crawl_toggle_button,
            self.url_edit,
        ]
        control_height = max(30, *(widget.sizeHint().height() for widget in controls))
        self.speed_combo.setMinimumHeight(control_height)
        self.speed_combo.setMinimumWidth(110)
        self.speed_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for button in (
            self.download_types_button,
            self.open_folder_button,
            self.choose_folder_button,
            self.clear_log_button,
            self.export_log_button,
            self.crawl_toggle_button,
        ):
            button.setMinimumHeight(control_height)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.url_edit.setMinimumHeight(control_height)

    def _configuration_natural_height(self) -> int:
        self.configuration_panel.ensurePolished()
        for layout in (
            self.configuration_layout,
            self.configuration_sections_layout,
            self.output_layout,
            self.output_controls_layout,
            self.destination_layout,
            self.destination_field_row_layout,
            self.destination_buttons_layout,
        ):
            layout.invalidate()
            layout.activate()
        return max(
            1,
            self.configuration_panel.minimumSizeHint().height(),
            self.configuration_panel.sizeHint().height(),
        )

    def _update_adaptive_window_constraints(self, *, compact: bool = False) -> None:
        if not hasattr(self, "source_section"):
            return
        configuration_visible = self.show_configuration_action.isChecked()
        review_visible = self.show_review_action.isChecked()
        sidebar = self.layout_mode in (3, 4)
        if configuration_visible and not sidebar:
            self.configuration_layout.activate()
            natural_width = self.configuration_panel.minimumSizeHint().width() + 36
            minimum_width = max(700, min(1080, natural_width))
        elif configuration_visible and sidebar and review_visible:
            minimum_width = 660
        else:
            minimum_width = 560

        menu_h = self.menuBar().sizeHint().height()
        source_h = max(1, self.source_section.sizeHint().height())
        action_h = max(1, self.action_section.sizeHint().height())
        status_h = self.statusBar().sizeHint().height() if self.statusBar().isVisible() else 0
        chrome_h = menu_h + source_h + action_h + status_h + 34
        config_h = self._configuration_natural_height() if configuration_visible else 0
        middle_min = target_middle = 0
        if sidebar:
            if configuration_visible or review_visible:
                middle_min = 190
                target_middle = 360 if review_visible else min(460, max(280, config_h))
        else:
            review_min = 170 if review_visible else 0
            splitter_gap = self.workspace_splitter.handleWidth() if configuration_visible and review_visible else 0
            middle_min = config_h + review_min + splitter_gap
            target_middle = (
                config_h + max(280, review_min) + splitter_gap if review_visible else config_h
            )
        minimum_h = chrome_h + middle_min
        target_h = chrome_h + target_middle
        central_min_h = self.centralWidget().minimumSizeHint().height()
        minimum_h = max(minimum_h, menu_h + status_h + central_min_h)
        target_h = max(target_h, minimum_h)
        screen = self.screen()
        if screen is not None:
            available = screen.availableGeometry()
            minimum_width = min(minimum_width, max(480, available.width() - 40))
            available_h = max(260, available.height() - 40)
            minimum_h = min(minimum_h, available_h)
            target_h = min(max(minimum_h, target_h), available_h)
        self.setMinimumSize(int(minimum_width), int(max(220, minimum_h)))
        if self.isMaximized() or self.isFullScreen():
            QTimer.singleShot(0, self._apply_workspace_splitter_sizes)
            return
        current = self.size()
        target_width = max(current.width(), self.minimumWidth())
        if compact:
            self.resize(target_width, int(max(self.minimumHeight(), target_h)))
        elif current.height() < self.minimumHeight():
            self.resize(target_width, self.minimumHeight())
        QTimer.singleShot(0, self._apply_workspace_splitter_sizes)

    def set_layout_mode(self, mode: int) -> None:
        if mode not in (1, 2, 3, 4):
            mode = 1
        self.layout_mode = mode
        action = self.layout_actions.get(mode)
        if action is not None and not action.isChecked():
            action.setChecked(True)
        self.apply_layout_mode()
        self._save_settings()
        QTimer.singleShot(0, lambda: self._update_adaptive_window_constraints(compact=not self.show_review_action.isChecked()))

    def toggle_configuration(self, *_args) -> None:
        self.apply_layout_mode()
        self._save_settings()
        QTimer.singleShot(0, lambda: self._update_adaptive_window_constraints(compact=not self.show_review_action.isChecked()))

    def toggle_review(self, *_args) -> None:
        self.apply_layout_mode()
        self._save_settings()
        QTimer.singleShot(0, lambda: self._update_adaptive_window_constraints(compact=not self.show_review_action.isChecked()))

    def toggle_status_bar(self, *_args) -> None:
        self.statusBar().setVisible(self.show_status_action.isChecked())
        self._save_settings()
        QTimer.singleShot(0, lambda: self._update_adaptive_window_constraints(compact=not self.show_review_action.isChecked()))

    def _configuration_scroll_range_changed(self, minimum: int, maximum: int) -> None:
        self._sync_configuration_scrollbar_reserve(maximum > minimum)

    def _sync_configuration_scrollbar_reserve(self, scrollbar_needed: bool | None = None) -> None:
        sidebar = self.layout_mode in (3, 4)
        bar = self.configuration_scroll.verticalScrollBar()
        if scrollbar_needed is None:
            scrollbar_needed = bar.maximum() > bar.minimum()
        reserve = 0
        if sidebar and self.configuration_scroll.isVisible() and scrollbar_needed:
            style_extent = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
            reserve = max(0, style_extent, bar.sizeHint().width()) + 6
        if reserve == self._configuration_scrollbar_reserve:
            return
        self._configuration_scrollbar_reserve = reserve
        self.configuration_layout.setContentsMargins(8, 6, 8 + reserve, 8)
        self.configuration_layout.invalidate()
        self.configuration_panel.updateGeometry()

    def _set_configuration_container(self, sidebar: bool) -> None:
        if sidebar:
            if self.configuration_scroll.widget() is not self.configuration_panel:
                self.configuration_slot_layout.removeWidget(self.configuration_panel)
                self.configuration_scroll.setWidget(self.configuration_panel)
            self.configuration_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.configuration_scroll.show()
            QTimer.singleShot(0, self._sync_configuration_scrollbar_reserve)
            self.configuration_slot.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
            self.configuration_slot.setMinimumHeight(0)
            self.configuration_slot.setMaximumHeight(16777215)
        else:
            if self.configuration_scroll.widget() is self.configuration_panel:
                panel = self.configuration_scroll.takeWidget()
                if panel is not None:
                    self.configuration_slot_layout.addWidget(panel)
            self.configuration_scroll.hide()
            self._sync_configuration_scrollbar_reserve(False)
            self.configuration_panel.show()
            self.configuration_slot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

    def _set_configuration_reflow(self, sidebar: bool) -> None:
        self.configuration_sections_layout.setDirection(QBoxLayout.Direction.TopToBottom)
        self.output_controls_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if sidebar else QBoxLayout.Direction.LeftToRight
        )
        self.destination_buttons_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if sidebar else QBoxLayout.Direction.LeftToRight
        )
        self.logs_buttons_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if sidebar else QBoxLayout.Direction.LeftToRight
        )
        self.configuration_heading.setVisible(not sidebar)
        self.output_heading.setVisible(sidebar)
        self.destination_heading.setVisible(sidebar)
        self.destination_field_label.setVisible(not sidebar)
        self.logs_section.setVisible(sidebar)
        self.folder_display.setWordWrap(sidebar)
        self.folder_display.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.folder_display.setMinimumWidth(0)
        self.folder_display.setMaximumHeight(16777215)
        self.folder_display.setSizePolicy(
            QSizePolicy.Policy.Expanding if sidebar else QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        self.destination_field_row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._sync_folder_display()
        if sidebar:
            self.output_section.setFrameShape(QFrame.Shape.StyledPanel)
            self.destination_section.setFrameShape(QFrame.Shape.StyledPanel)
            self.logs_section.setFrameShape(QFrame.Shape.StyledPanel)
            self.output_layout.setContentsMargins(8, 6, 8, 8)
            self.destination_layout.setContentsMargins(8, 6, 8, 8)
            self.logs_layout.setContentsMargins(8, 6, 8, 8)
            self.configuration_panel.setMinimumWidth(0)
            self.configuration_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            sidebar_min = self._sidebar_minimum_width()
            self.configuration_slot.setMinimumWidth(sidebar_min)
            self.configuration_slot.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
            self.configuration_scroll.setMinimumWidth(sidebar_min)
            self.configuration_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.review_panel.setMinimumWidth(360)
            self.output_section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            self.destination_section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self.logs_section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        else:
            self.output_section.setFrameShape(QFrame.Shape.NoFrame)
            self.destination_section.setFrameShape(QFrame.Shape.NoFrame)
            self.output_layout.setContentsMargins(0, 0, 0, 0)
            self.destination_layout.setContentsMargins(0, 0, 0, 0)
            self.configuration_panel.setMinimumWidth(0)
            self.configuration_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            self.configuration_slot.setMinimumWidth(0)
            self.configuration_slot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            self.review_panel.setMinimumWidth(0)
            self.output_section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            self.destination_section.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        for index in range(len(self.output_field_hosts)):
            self.output_controls_layout.setStretch(index, 0 if sidebar else 1)
        for layout in (
            self.configuration_layout,
            self.configuration_sections_layout,
            self.output_controls_layout,
            self.destination_buttons_layout,
            self.logs_buttons_layout,
        ):
            layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.configuration_panel.setMinimumHeight(0)
        self.configuration_layout.activate()
        self.configuration_panel.setMinimumHeight(max(1, self.configuration_layout.sizeHint().height()))
        if sidebar:
            QTimer.singleShot(0, self._sync_configuration_scrollbar_reserve)

    def _put_splitter_widgets(self, first: QWidget, second: QWidget) -> None:
        self.workspace_splitter.insertWidget(0, first)
        self.workspace_splitter.insertWidget(1, second)

    def apply_layout_mode(self) -> None:
        sidebar = self.layout_mode in (3, 4)
        self._set_configuration_container(sidebar)
        self._set_configuration_reflow(sidebar)
        if sidebar:
            self.workspace_splitter.setOrientation(Qt.Orientation.Horizontal)
            self.workspace_splitter.setHandleWidth(6)
            if self.layout_mode == 3:
                self._put_splitter_widgets(self.configuration_slot, self.review_panel)
            else:
                self._put_splitter_widgets(self.review_panel, self.configuration_slot)
        else:
            self.workspace_splitter.setOrientation(Qt.Orientation.Vertical)
            self.workspace_splitter.setHandleWidth(0)
            if self.layout_mode == 1:
                self._put_splitter_widgets(self.configuration_slot, self.review_panel)
            else:
                self._put_splitter_widgets(self.review_panel, self.configuration_slot)

        configuration_visible = self.show_configuration_action.isChecked()
        review_visible = self.show_review_action.isChecked()
        workspace_visible = configuration_visible or review_visible
        self.configuration_slot.setVisible(configuration_visible)
        self.review_panel.setVisible(review_visible)
        self.workspace_splitter.setVisible(workspace_visible)
        if sidebar:
            workspace_min_height = 190 if workspace_visible else 0
        else:
            config_height = self._configuration_natural_height() if configuration_visible else 0
            review_height = 170 if review_visible else 0
            workspace_min_height = config_height + review_height
        self.workspace_splitter.setMinimumHeight(workspace_min_height)
        self.main_layout.setStretchFactor(self.workspace_splitter, 1 if workspace_visible else 0)
        if configuration_visible and not sidebar:
            config_height = self._configuration_natural_height()
            self.configuration_slot.setMinimumHeight(config_height)
            self.configuration_slot.setMaximumHeight(config_height)
        else:
            self.configuration_slot.setMinimumHeight(0)
            self.configuration_slot.setMaximumHeight(16777215)
        self.review_panel.setMinimumHeight(0 if sidebar or not review_visible else 170)
        self.review_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        for index in range(self.workspace_splitter.count()):
            self.workspace_splitter.setStretchFactor(index, 0)
        config_index = self.workspace_splitter.indexOf(self.configuration_slot)
        review_index = self.workspace_splitter.indexOf(self.review_panel)
        if review_visible and review_index >= 0:
            self.workspace_splitter.setStretchFactor(review_index, 1)
        elif configuration_visible and config_index >= 0:
            self.workspace_splitter.setStretchFactor(config_index, 1)
        QTimer.singleShot(0, lambda: self._update_adaptive_window_constraints(compact=not review_visible))
        QTimer.singleShot(0, self._apply_workspace_splitter_sizes)

    def _apply_workspace_splitter_sizes(self) -> None:
        configuration_visible = self.show_configuration_action.isChecked()
        review_visible = self.show_review_action.isChecked()
        if not self.workspace_splitter.isVisible():
            return
        if self.layout_mode in (3, 4):
            if configuration_visible and review_visible:
                self._apply_sidebar_width()
            return
        if not (configuration_visible and review_visible):
            return
        configuration_height = self._configuration_natural_height()
        total = max(0, self.workspace_splitter.height())
        review_height = max(170, total - configuration_height)
        self.workspace_splitter.setSizes(
            [configuration_height, review_height]
            if self.layout_mode == 1
            else [review_height, configuration_height]
        )

    def _sidebar_minimum_width(self) -> int:
        """Return a usable sidebar floor based on Qrawlina's real controls."""
        controls = [
            *self.output_field_hosts,
            self.open_folder_button,
            self.choose_folder_button,
            self.clear_log_button,
            self.export_log_button,
        ]
        widest = SIDEBAR_MIN_WIDTH
        for control in controls:
            try:
                widest = max(widest, int(control.minimumSizeHint().width()) + 40)
            except RuntimeError:
                pass
        return max(SIDEBAR_MIN_WIDTH, min(widest, 380))

    def _apply_sidebar_width(self) -> None:
        if (
            self.layout_mode not in (3, 4)
            or not self.configuration_slot.isVisible()
            or not self.review_panel.isVisible()
        ):
            return
        sidebar_min = self._sidebar_minimum_width()
        total = max(self.workspace_splitter.width(), self.sidebar_width + SIDEBAR_REVIEW_MIN_WIDTH)
        sidebar = max(sidebar_min, min(int(self.sidebar_width), max(sidebar_min, total - SIDEBAR_REVIEW_MIN_WIDTH)))
        review = max(SIDEBAR_REVIEW_MIN_WIDTH, total - sidebar)
        self.workspace_splitter.setSizes(
            [sidebar, review] if self.layout_mode == 3 else [review, sidebar]
        )

    def _sidebar_splitter_moved(self, _pos: int, _index: int) -> None:
        if (
            self.layout_mode not in (3, 4)
            or not self.configuration_slot.isVisible()
            or not self.review_panel.isVisible()
        ):
            return
        sizes = self.workspace_splitter.sizes()
        if len(sizes) < 2:
            return
        sidebar = sizes[0] if self.layout_mode == 3 else sizes[1]
        if sidebar >= self._sidebar_minimum_width():
            self.sidebar_width = sidebar
            self._save_settings()

    # ---------- Review tabs ----------
    def _review_index(self, key: str) -> int:
        widget = self.review_pages.get(key)
        return self.log_tabs.indexOf(widget) if widget is not None else -1

    def _review_tab_moved(self, _from: int, _to: int) -> None:
        order: list[str] = []
        for index in range(self.log_tabs.count()):
            widget = self.log_tabs.widget(index)
            for key, page in self.review_pages.items():
                if page is widget:
                    order.append(key)
                    break
        if len(order) == len(self.review_pages):
            self.review_tab_order = order
            self._save_settings()

    def _restore_review_tab_order(self) -> None:
        for target_index, key in enumerate(self.review_tab_order):
            current_index = self._review_index(key)
            if current_index >= 0 and current_index != target_index:
                self.log_tabs.tabBar().moveTab(current_index, target_index)

    def set_default_tab(self, key: str) -> None:
        if key not in self.review_pages:
            key = "results"
        self.default_tab_key = key
        action = self.default_tab_actions.get(key)
        if action is not None:
            action.setChecked(True)
        index = self._review_index(key)
        if index >= 0:
            self.log_tabs.setCurrentIndex(index)
        self._save_settings()

    # ---------- Crawl integration ----------
    def _sync_crawl_toggle_button(self, running: bool) -> None:
        action = self.stop_action if running else self.start_action
        self.crawl_toggle_button.setDefaultAction(action)
        self.crawl_toggle_button.setMenu(None)
        self.crawl_toggle_button.setPopupMode(QToolButton.ToolButtonPopupMode.DelayedPopup)
        self.crawl_toggle_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.crawl_toggle_button.setAccessibleName(action.text())
        self.crawl_toggle_button.setToolTip(
            "Stop Crawl (Shift+F5)" if running else "Start Crawl (F5)"
        )

    def start_crawl(self) -> None:
        super().start_crawl()
        if self.worker is not None:
            self._current_job_folder = Path(self.worker.folder)

    def _update_progress(self, summary: dict) -> None:
        downloaded_files = int(summary.get("downloaded_files", 0) or 0)
        errors = int(summary.get("errors", 0) or 0)
        self.download_count.setText(f"Downloaded Files: {downloaded_files}")
        self.error_count.setText(f"Errors: {errors}")
        error_index = self._review_index("errors")
        if error_index >= 0:
            self.log_tabs.setTabText(error_index, f"Errors ({errors})" if errors else "Errors")
        self.status_message.setText(
            f"Crawled: {summary.get('visited', 0)}   Downloaded: {downloaded_files}"
        )

    def _worker_finished(self) -> None:
        worker = self.worker
        if worker is None:
            return
        summary = worker.summary
        error_message = worker.error_message
        failed = worker.failed
        job_folder = Path(worker.folder)
        self.worker = None
        self._set_running(False)
        worker.deleteLater()

        if self._close_when_worker_finishes:
            # Preserve the stable close path: do not raise completion/failure
            # dialogs while the user is already waiting for Stop-and-exit.
            if failed:
                self._append_log(f"Fatal error: {error_message}")
            elif summary is None:
                self._append_log("Fatal error: The crawl worker finished without returning a result.")
            self._automatic_export_session_log(job_folder)
            self._current_job_folder = None
            self._close_when_worker_finishes = False
            QTimer.singleShot(0, self.close)
            return

        self._queue_job_reconciliation(job_folder)
        if failed:
            self._crawl_failed(error_message)
        elif summary is None:
            self._crawl_failed("The crawl worker finished without returning a result.")
        else:
            self._crawl_completed(summary)
        self._automatic_export_session_log(job_folder)
        self._current_job_folder = None

    def _crawl_completed(self, summary: dict) -> None:
        self._update_progress(summary)
        stopped = bool(summary.get("stopped"))
        folder = summary.get("output_dir", self.download_folder)
        errors = int(summary.get("errors", 0) or 0)
        if stopped:
            self.status_message.setText("Stopped")
            self._set_progress_idle()
            QMessageBox.information(
                self,
                self._dialog_title("Crawl Stopped"),
                "The crawl was stopped. Files already completed remain in the download folder.",
            )
            return
        limit_reached = bool(summary.get("limit_reached"))
        self.status_message.setText("Finished — URL safety limit reached" if limit_reached else "Finished")
        self._set_progress_finished()
        details = "Crawl finished.\n\n" f"Files downloaded: {summary.get('downloaded_files', 0)}\n"
        if limit_reached:
            details += f"Safety limit: stopped discovering new URLs after {DEFAULT_MAX_URLS:,} unique URLs.\n"
        type_counts = summary.get("type_counts", {}) or {}
        for key in DOWNLOAD_TYPE_KEYS:
            count = int(type_counts.get(key, 0) or 0)
            if count:
                details += f"{DOWNLOAD_TYPE_LABELS[key]}: {count}\n"
        details += f"Errors: {errors}\n"
        if errors:
            details += "\nSee Review → Errors for the failed URLs and reasons.\n"
        details += f"\nSaved in:\n{folder}"
        QMessageBox.information(self, self._dialog_title("Finished"), details)

    def _set_running(self, running: bool) -> None:
        super()._set_running(running)
        self.source_action.setEnabled(not running)
        self.open_folder_action.setEnabled(True)

    # ---------- Folder/log commands ----------
    def _sync_folder_display(self) -> None:
        if not hasattr(self, "folder_display"):
            return
        path_text = str(Path(self.download_folder).expanduser())
        sidebar = self.layout_mode in (3, 4)
        self.folder_display.setText(f"Current save path: {path_text}" if sidebar else path_text)
        self.folder_display.setToolTip(path_text)
        self.folder_display.setWordWrap(sidebar)

    def choose_folder(self) -> None:
        initial = self.download_folder.strip() or str(Path.home() / "Downloads")
        selected = QFileDialog.getExistingDirectory(
            self, self._dialog_title("Choose Downloads Folder"), initial
        )
        if selected:
            self.download_folder = selected
            self._sync_folder_display()
            self.status_message.setText(f"Download folder: {selected}")
            self._refresh_download_tree()
            self._save_settings()

    def clear_log(self) -> None:
        self.log.clear()
        self.error_log.clear()
        self._reset_counts()
        self._session_logs.reset()

    def export_full_log_now(self) -> None:
        self._export_session_log(False, "qrawlina-crawl-log.txt", "Full Crawl Log")

    def export_error_log_now(self) -> None:
        self._export_session_log(True, "qrawlina-error-log.txt", "Error Crawl Log")

    def toggle_automatic_full_export(self, *_args) -> None:
        self.automatic_full_export = self.automatic_full_export_action.isChecked()
        self._save_settings()

    def _automatic_export_session_log(self, job_folder: Path) -> None:
        if not self.automatic_full_export_action.isChecked():
            return
        target = job_folder / "qrawlina-crawl-log.txt"
        try:
            job_folder.mkdir(parents=True, exist_ok=True)
            self._session_logs.activity.export(target)
            self.status_message.setText(f"Full crawl log saved: {target.name}")
        except OSError as exc:
            self._append_log(f"ERROR: Automatic full log export failed — {exc}")

    def _reset_counts(self) -> None:
        self.download_count.setText("Downloaded Files: 0")
        self.error_count.setText("Errors: 0")
        error_index = self._review_index("errors")
        if error_index >= 0:
            self.log_tabs.setTabText(error_index, "Errors")

    # ---------- Dialog/help ----------
    def show_keyboard_shortcuts(self) -> None:
        if self.shortcuts_dialog is not None:
            self.shortcuts_dialog.show()
            self.shortcuts_dialog.raise_()
            self.shortcuts_dialog.activateWindow()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self._dialog_title("Keyboard Shortcuts"))
        dialog.setWindowIcon(self.windowIcon())
        dialog.setModal(False)
        dialog.setMinimumWidth(500)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        title = QLabel("<h3>Keyboard Shortcuts</h3>", dialog)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        def key_text(action: QAction, fallback: str = "—") -> str:
            value = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            return value or fallback

        rows = (
            ("<b>File</b>", ""),
            ("Open Downloads Folder", key_text(self.open_folder_action)),
            ("Choose Downloads Folder", key_text(self.choose_folder_action)),
            ("Exit", key_text(self.exit_action)),
            ("<br><b>View</b>", ""),
            ("Configuration", key_text(self.show_configuration_action)),
            ("Review", key_text(self.show_review_action)),
            ("Status Bar", key_text(self.show_status_action)),
            ("<br><b>Crawl</b>", ""),
            ("Source", key_text(self.source_action)),
            ("Start Crawl", key_text(self.start_action)),
            ("Stop Crawl", key_text(self.stop_action)),
            ("Clear This Log", key_text(self.clear_log_action)),
            ("Export Full Log Now", key_text(self.export_log_action)),
            ("Source field — start", "Enter / Return"),
            ("<br><b>Help</b>", ""),
            ("Documentation", key_text(self.documentation_action)),
            ("Keyboard Shortcuts", key_text(self.shortcuts_action)),
        )
        body = "<table cellspacing='4' cellpadding='2' width='100%'>"
        for label, shortcut in rows:
            body += f"<tr><td>{label}</td><td align='right'>{shortcut}</td></tr>"
        body += "</table>"
        shortcuts = QLabel(body, dialog)
        shortcuts.setTextFormat(Qt.TextFormat.RichText)
        shortcuts.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(shortcuts)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, parent=dialog)
        buttons.accepted.connect(dialog.close)
        layout.addWidget(buttons)
        dialog.finished.connect(lambda _result: setattr(self, "shortcuts_dialog", None))
        self.shortcuts_dialog = dialog
        dialog.show()

    # ---------- Settings ----------
    def _restore_settings(self) -> None:
        self._restoring_settings = True
        last_url = self.settings.value("last_url", "")
        download_folder = self.settings.value("download_folder", str(DEFAULT_DOWNLOAD_FOLDER))
        workers = self.settings.value("workers", min(12, max(4, (os.cpu_count() or 4) * 2)))
        download_types = self.settings.value("download_types", None)
        layout_mode = self.settings.value("layout_mode", 1)
        default_tab = self.settings.value("default_tab", "results")
        review_tab_order = self.settings.value("review_tab_order", "results,errors,activity")
        show_configuration = self.settings.value("show_configuration", True)
        show_review = self.settings.value("show_review", True)
        show_status = self.settings.value("show_status", True)
        automatic_full_export = self.settings.value("automatic_full_export", False)
        sidebar_width = self.settings.value("sidebar_width", 320)
        geometry = self.settings.value("geometry")

        def as_bool(value: object, default: bool = False) -> bool:
            if isinstance(value, bool):
                return value
            if value is None:
                return default
            return str(value).strip().lower() in {"1", "true", "yes", "on"}

        self._set_url_text(str(last_url or ""))
        self.download_folder = str(download_folder or self.download_folder)
        self._set_speed_value(workers)
        self.download_types = self._parse_download_types_setting(download_types)
        self.show_configuration_action.setChecked(as_bool(show_configuration, True))
        self.show_review_action.setChecked(as_bool(show_review, True))
        self.show_status_action.setChecked(as_bool(show_status, True))
        self.statusBar().setVisible(self.show_status_action.isChecked())
        self.automatic_full_export = as_bool(automatic_full_export, False)
        self.automatic_full_export_action.setChecked(self.automatic_full_export)
        try:
            self.layout_mode = max(1, min(int(layout_mode), 4))
        except (TypeError, ValueError):
            self.layout_mode = 1
        try:
            self.sidebar_width = max(SIDEBAR_MIN_WIDTH, int(sidebar_width))
        except (TypeError, ValueError):
            self.sidebar_width = 320
        self.layout_actions[self.layout_mode].setChecked(True)

        order_text = str(review_tab_order or "results,errors,activity")
        candidate = [part.strip().lower() for part in order_text.split(",") if part.strip()]
        if set(candidate) == {"results", "errors", "activity"} and len(candidate) == 3:
            self.review_tab_order = candidate
        else:
            self.review_tab_order = ["results", "errors", "activity"]
        self._restore_review_tab_order()

        if geometry is not None:
            self.restoreGeometry(geometry)
        self.apply_layout_mode()

        default_text = str(default_tab or "results").strip().lower()
        if default_text not in self.review_pages:
            try:
                legacy_index = max(0, min(int(default_tab), 2))
            except (TypeError, ValueError):
                legacy_index = 0
            # Legacy stable order was Activity, Errors, Downloaded Files.
            default_text = ("activity", "errors", "results")[legacy_index]
        self.default_tab_key = default_text
        self.default_tab_actions[self.default_tab_key].setChecked(True)
        index = self._review_index(self.default_tab_key)
        if index >= 0:
            self.log_tabs.setCurrentIndex(index)
        self._sync_folder_display()
        self._refresh_download_tree()
        self._restoring_settings = False

    def _save_settings(self) -> None:
        if self._restoring_settings or self._migration_failed:
            return
        self.settings.setValue("last_url", self.url_edit.text().strip())
        self.settings.setValue("download_folder", self.download_folder.strip())
        self.settings.setValue("workers", self._speed_value())
        self.settings.setValue(
            "download_types",
            ",".join(key for key in DOWNLOAD_TYPE_KEYS if key in self.download_types),
        )
        self.settings.setValue("layout_mode", self.layout_mode)
        self.settings.setValue("default_tab", self.default_tab_key)
        self.settings.setValue("review_tab_order", ",".join(self.review_tab_order))
        self.settings.setValue("show_configuration", self.show_configuration_action.isChecked())
        self.settings.setValue("show_review", self.show_review_action.isChecked())
        self.settings.setValue("show_status", self.show_status_action.isChecked())
        self.settings.setValue("automatic_full_export", self.automatic_full_export_action.isChecked())
        self.settings.setValue("sidebar_width", int(self.sidebar_width))
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.sync()
        self._harden_config_permissions()

    # ---------- Markopad-style action icons ----------
    def _custom_icon(self, name: str) -> QIcon:
        palette_colour = self.palette().color(self.backgroundRole())
        theme = "light" if palette_colour.lightness() >= 128 else "dark"
        candidate = ASSET_DIR / "markopad-icons" / theme / f"{name}.png"
        if candidate.is_file():
            return QIcon(str(candidate))
        fallback = ASSET_DIR / "markopad-icons" / "light" / f"{name}.png"
        return QIcon(str(fallback)) if fallback.is_file() else QIcon()


def _run_gui_smoke_test(app: QApplication) -> int:
    """Construct the real GUI off-screen and verify packaging-critical controls."""
    DIAGNOSTICS.stage("QT constructing main window")
    window = QrawlinaWindow()
    window.show()
    DIAGNOSTICS.stage("QT main window shown")
    app.processEvents()
    checks = {
        "window title": window.windowTitle() == APP_NAME,
        "three review tabs": window.log_tabs.count() == 3,
        "downloaded files review": window._review_index("results") >= 0,
        "errors review": window._review_index("errors") >= 0,
        "activity review": window._review_index("activity") >= 0,
        "movable review tabs": window.log_tabs.isMovable(),
        "website source": window.url_edit.placeholderText() == "https://example.com/",
        "worker selector": window.speed_combo.count() >= 1,
        "configuration toggle": window.show_configuration_action.shortcut().toString() != "",
        "review toggle": window.show_review_action.shortcut().toString() != "",
        "progress strip": window.action_section.objectName() == "crawlActionStrip",
        "sidebar scroll": window.configuration_scroll.objectName() == "configurationScrollArea",
    }
    failed = [name for name, ok in checks.items() if not ok]
    window.close()
    while window.isVisible():
        app.processEvents()
        sleep(0.005)
    app.processEvents()
    if failed:
        write_console("GUI smoke test failed: " + ", ".join(failed), error=True)
        return 2
    write_console("GUI smoke test passed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--version" in args:
        write_console(f"{APP_NAME} {APP_VERSION}")
        return 0

    smoke_flags = {"--qrawlina-smoke-test", "--crawlindo-smoke-test"}
    smoke_test = any(arg in smoke_flags for arg in args)
    qt_args = [sys.argv[0]] + [arg for arg in args if arg not in smoke_flags]
    DIAGNOSTICS.stage("QT constructing QApplication")
    app = QApplication(qt_args)
    DIAGNOSTICS.stage("QT QApplication constructed")
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(ORGANISATION)
    app.setDesktopFileName(DESKTOP_ID)
    if APP_ICON.is_file():
        app.setWindowIcon(QIcon(str(APP_ICON)))
    if smoke_test:
        DIAGNOSTICS.stage("SMOKE TEST starting")
        result = _run_gui_smoke_test(app)
        DIAGNOSTICS.stage(f"SMOKE TEST completed code={result}")
        return result
    DIAGNOSTICS.stage("QT constructing main window")
    window = QrawlinaWindow()
    window.show()
    DIAGNOSTICS.stage("QT main window shown")
    DIAGNOSTICS.stage("RUNTIME entering event loop")
    try:
        return app.exec()
    finally:
        window._wait_discovery_on_exit()

