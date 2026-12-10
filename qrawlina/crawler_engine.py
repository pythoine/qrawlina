"""Fast, same-site selectable-download crawler used by Crawlindo."""
from __future__ import annotations

from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock, get_ident, local
from typing import Callable, Iterable, TextIO
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
import ipaddress
import mimetypes
import os
import re

import requests
from bs4 import BeautifulSoup, SoupStrainer
from requests.adapters import HTTPAdapter
from requests.auth import AuthBase
from urllib3.util.retry import Retry

APP_USER_AGENT = "crawlindo/0.1.1 (+https://github.com/brunonlinespace)"
MAX_URL_LENGTH = 8192
MAX_REDIRECTS = 10
MAX_HTML_BYTES = 25 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
MAX_LINKS_PER_PAGE = 10_000
DEFAULT_MAX_URLS = 100_000
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
HTML_MIME_TYPES = {"text/html", "application/xhtml+xml"}
HTML_NAV_EXTENSIONS = {
    "", ".html", ".htm", ".xhtml", ".shtml", ".shtm",
    ".php", ".asp", ".aspx", ".jsp", ".jspx", ".cgi",
}
DOWNLOAD_TYPE_KEYS = (
    "html",
    "pdf",
    "images",
    "stylesheets",
    "javascript",
    "text_data",
    "media",
    "archives",
    "other",
)
DEFAULT_DOWNLOAD_TYPES = frozenset({"html", "pdf"})
DOWNLOAD_TYPE_LABELS = {
    "html": "HTML / HTM",
    "pdf": "PDF",
    "images": "Images",
    "stylesheets": "Stylesheets",
    "javascript": "JavaScript",
    "text_data": "Text / Data",
    "media": "Media",
    "archives": "Archives",
    "other": "Other linked files",
}

IMAGE_EXTENSIONS = {
    ".avif", ".bmp", ".gif", ".ico", ".jpeg", ".jpg", ".jxl", ".png", ".svg", ".tif", ".tiff", ".webp",
}
STYLESHEET_EXTENSIONS = {".css"}
JAVASCRIPT_EXTENSIONS = {".js", ".mjs", ".cjs"}
TEXT_DATA_EXTENSIONS = {
    ".txt", ".text", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".rss", ".atom", ".yaml", ".yml",
}
MEDIA_EXTENSIONS = {
    ".aac", ".flac", ".m4a", ".m4v", ".mkv", ".mov", ".mp3", ".mp4", ".mpeg", ".mpg", ".oga", ".ogg",
    ".ogv", ".opus", ".wav", ".webm",
}
ARCHIVE_EXTENSIONS = {
    ".7z", ".bz2", ".cab", ".gz", ".rar", ".tar", ".tgz", ".xz", ".zip", ".zst",
}
PDF_EXTENSIONS = {".pdf"}
IGNORED_SCHEMES = {"mailto", "javascript", "data", "tel", "ftp", "file"}
_INVALID_FILENAME = re.compile(r'[<>:"\\|?*\x00-\x1f]')
_LINK_TAGS = ("a", "area", "iframe", "frame", "embed", "object", "img", "source", "video", "audio", "script", "link", "base")
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


class _NoImplicitNetrcAuth(AuthBase):
    """Prevent Requests from silently applying ~/.netrc credentials."""

    def __call__(self, request):
        return request


@dataclass(slots=True)
class FetchResult:
    requested_url: str
    final_url: str
    kind: str = "ignored"  # selected type key, traversed_html, ignored, error
    local_path: str = ""
    links: tuple[str, ...] = ()
    bytes_written: int = 0
    status_code: int = 0
    error: str = ""


@dataclass(slots=True)
class CrawlSummary:
    start_url: str
    output_dir: str
    visited: int = 0
    downloaded_files: int = 0
    html_files: int = 0
    pdf_files: int = 0
    ignored: int = 0
    errors: int = 0
    bytes_written: int = 0
    stopped: bool = False
    error_report: str = ""
    limit_reached: bool = False
    type_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class SiteCrawler:
    """Concurrent crawler with a strict same-site boundary and bounded worker pool.

    HTML is always fetched and parsed when encountered so the crawler can discover
    deeper links. Whether that HTML is written to disk is controlled independently
    by ``download_types``.
    """

    def __init__(
        self,
        start_url: str,
        output_dir: str | os.PathLike[str],
        *,
        max_workers: int = 12,
        download_types: Iterable[str] | None = None,
        connect_timeout: float = 8.0,
        read_timeout: float = 30.0,
        user_agent: str = APP_USER_AGENT,
        max_urls: int = DEFAULT_MAX_URLS,
    ) -> None:
        self.start_url = normalise_start_url(start_url)
        self.output_dir = Path(output_dir).expanduser().resolve()
        self.max_workers = max(1, min(int(max_workers), 32))
        self.download_types = normalise_download_types(download_types)
        self.timeout = (max(1.0, connect_timeout), max(1.0, read_timeout))
        self.user_agent = user_agent
        self.max_urls = max(1, int(max_urls))
        self._thread_state = local()
        self._path_lock = Lock()
        self._claimed_paths: dict[Path, str] = {}
        self._final_url_lock = Lock()
        self._claimed_final_urls: set[str] = set()
        self._session_lock = Lock()
        self._sessions: list[requests.Session] = []
        # Beautiful Soup can use several times the source HTML size in memory.
        # Keep high network concurrency without allowing 32 huge pages to be
        # buffered/parsed simultaneously.
        self._html_slots = BoundedSemaphore(min(4, self.max_workers))

        parsed = urlsplit(self.start_url)
        hostname = (parsed.hostname or "").lower()
        self.allowed_hosts = {hostname} if hostname else set()
        if hostname and not _is_ip_address(hostname) and "." in hostname:
            if hostname.startswith("www."):
                self.allowed_hosts.add(hostname[4:])
            else:
                self.allowed_hosts.add("www." + hostname)

    def crawl(
        self,
        *,
        stop_event: Event | None = None,
        on_log: Callable[[str], None] | None = None,
        on_progress: Callable[[CrawlSummary], None] | None = None,
    ) -> CrawlSummary:
        stop_event = stop_event or Event()
        log = on_log or (lambda _message: None)
        progress = on_progress or (lambda _summary: None)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        summary = CrawlSummary(self.start_url, str(self.output_dir))
        frontier: deque[str] = deque([self.start_url])
        queued: set[str] = {self.start_url}
        visited: set[str] = set()
        futures: dict[Future[FetchResult], str] = {}
        error_path = self.output_dir / "crawlindo-errors.txt"
        try:
            error_path.unlink(missing_ok=True)
        except OSError:
            pass
        error_file: TextIO | None = None

        def record_error(url: str, message: str) -> None:
            nonlocal error_file
            summary.errors += 1
            line = f"{url}\t{message}"
            log(f"ERROR: {url} — {message}")
            try:
                if error_file is None:
                    error_file = error_path.open("w", encoding="utf-8", buffering=1)
                    error_file.write(
                        "Crawlindo error report\n"
                        f"Start URL: {self.start_url}\n"
                        f"Download folder: {self.output_dir}\n\n"
                    )
                    summary.error_report = str(error_path)
                error_file.write(line + "\n")
                error_file.flush()
            except OSError as exc:
                log(f"Could not write error report: {exc}")

        selected_text = ", ".join(DOWNLOAD_TYPE_LABELS[key] for key in DOWNLOAD_TYPE_KEYS if key in self.download_types)
        log(f"Starting crawl: {self.start_url}")
        log(f"Download folder: {self.output_dir}")
        log(f"Concurrent workers: {self.max_workers}")
        log(f"Download types: {selected_text or 'None (HTML traversal only)'}")

        executor = ThreadPoolExecutor(
            max_workers=self.max_workers,
            thread_name_prefix="crawlindo-fetch",
        )
        try:
            while (frontier or futures) and not stop_event.is_set():
                capacity = self.max_workers * 2
                while frontier and len(futures) < capacity and not stop_event.is_set():
                    url = frontier.popleft()
                    if url in visited:
                        continue
                    visited.add(url)
                    future = executor.submit(self._fetch_one, url, stop_event)
                    futures[future] = url

                if not futures:
                    continue

                done, _pending = wait(
                    tuple(futures), timeout=0.20, return_when=FIRST_COMPLETED
                )
                if not done:
                    continue

                for future in done:
                    requested_url = futures.pop(future)
                    summary.visited += 1
                    try:
                        result = future.result()
                    except Exception as exc:
                        record_error(requested_url, f"Worker failure: {exc}")
                        progress(summary)
                        continue

                    summary.bytes_written += result.bytes_written
                    if result.local_path and result.kind in DOWNLOAD_TYPE_KEYS:
                        summary.downloaded_files += 1
                        summary.type_counts[result.kind] = summary.type_counts.get(result.kind, 0) + 1
                        if result.kind == "html":
                            summary.html_files += 1
                        elif result.kind == "pdf":
                            summary.pdf_files += 1
                        log(f"{_log_prefix(result.kind)}: {result.local_path}")
                    elif result.kind == "error":
                        record_error(requested_url, result.error or "Unknown fetch error")
                    elif result.kind != "traversed_html":
                        summary.ignored += 1
                        if result.error:
                            log(f"SKIP: {requested_url} — {result.error}")

                    for discovered in result.links:
                        if discovered in queued:
                            continue
                        if len(queued) >= self.max_urls:
                            if not summary.limit_reached:
                                summary.limit_reached = True
                                log(
                                    f"Safety limit reached: no more than {self.max_urls:,} unique URLs "
                                    "will be queued for one crawl."
                                )
                            continue
                        queued.add(discovered)
                        frontier.append(discovered)
                    progress(summary)
        finally:
            if stop_event.is_set():
                summary.stopped = True
                for future in futures:
                    future.cancel()
            executor.shutdown(wait=True, cancel_futures=True)
            self._close_sessions()
            if error_file is not None:
                try:
                    error_file.close()
                except OSError:
                    pass
            progress(summary)

        if summary.stopped:
            log("Crawl stopped by user.")
        else:
            log(
                "Finished — "
                f"{summary.downloaded_files} file(s) downloaded, "
                f"{summary.errors} error(s)."
            )
            if summary.error_report:
                log(f"Error report: {summary.error_report}")
        return summary

    def _session(self) -> requests.Session:
        session = getattr(self._thread_state, "session", None)
        if session is not None:
            return session

        retry = Retry(
            total=2,
            connect=2,
            read=1,
            status=2,
            backoff_factor=0.25,
            # Do not let a hostile/misconfigured Retry-After header park a
            # worker for minutes or hours. 429 is reported to the user rather
            # than retried; transient 5xx responses use the short backoff.
            status_forcelist=(500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            raise_on_status=False,
            respect_retry_after_header=False,
        )
        # Sessions are thread-local, so each adapter services only one worker at
        # a time. Large per-session pools multiply memory without adding concurrency.
        adapter = HTTPAdapter(
            max_retries=retry,
            pool_connections=2,
            pool_maxsize=1,
        )
        session = requests.Session()
        # Crawlindo has no authentication UI. A truthy no-op auth handler prevents
        # Requests from silently loading matching credentials from ~/.netrc while
        # preserving environment proxy and CA-certificate behavior.
        session.auth = _NoImplicitNetrcAuth()
        session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
                "Accept-Encoding": "gzip, deflate",
                "Connection": "keep-alive",
            }
        )
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        self._thread_state.session = session
        with self._session_lock:
            self._sessions.append(session)
        return session

    def _close_sessions(self) -> None:
        with self._session_lock:
            sessions, self._sessions = self._sessions, []
        for session in sessions:
            try:
                session.close()
            except Exception:
                pass

    def _claim_final_url(self, url: str) -> bool:
        with self._final_url_lock:
            if url in self._claimed_final_urls:
                return False
            self._claimed_final_urls.add(url)
            return True

    def _release_final_url(self, url: str) -> None:
        with self._final_url_lock:
            self._claimed_final_urls.discard(url)

    def _open_same_site_response(
        self, url: str, stop_event: Event
    ) -> tuple[requests.Response | None, FetchResult | None]:
        current = canonicalise_url(url)
        seen: set[str] = set()
        for redirect_count in range(MAX_REDIRECTS + 1):
            if stop_event.is_set():
                return None, FetchResult(url, current)
            if current in seen:
                return None, FetchResult(
                    url, current, kind="error", error="Redirect loop detected."
                )
            seen.add(current)

            response = self._session().get(
                current,
                timeout=self.timeout,
                allow_redirects=False,
                stream=True,
            )
            try:
                final_url = canonicalise_url(response.url)
            except Exception:
                response.close()
                raise
            status = response.status_code
            location = response.headers.get("Location", "").strip()
            if status in _REDIRECT_STATUSES and location:
                if redirect_count >= MAX_REDIRECTS:
                    response.close()
                    return None, FetchResult(
                        url,
                        final_url,
                        kind="error",
                        status_code=status,
                        error=f"Too many redirects (>{MAX_REDIRECTS}).",
                    )
                try:
                    target = canonicalise_url(urljoin(final_url, location))
                except (TypeError, ValueError, UnicodeError) as exc:
                    response.close()
                    return None, FetchResult(
                        url,
                        final_url,
                        kind="error",
                        status_code=status,
                        error=f"Invalid redirect target: {exc}",
                    )
                response.close()
                if len(target) > MAX_URL_LENGTH:
                    return None, FetchResult(
                        url,
                        target,
                        status_code=status,
                        error="Blocked redirect with an overlong target URL.",
                    )
                if not self._same_site(target):
                    return None, FetchResult(
                        url,
                        target,
                        status_code=status,
                        error=f"Blocked redirect outside the same-site boundary: {target}",
                    )
                current = target
                continue

            return response, None

        return None, FetchResult(url, current, kind="error", error="Redirect handling failed.")

    @staticmethod
    def _declared_content_length(response: requests.Response) -> int | None:
        raw = response.headers.get("Content-Length", "").strip()
        if not raw:
            return None
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return None
        return value if value >= 0 else None

    @staticmethod
    def _part_path(local_path: Path) -> Path:
        return local_path.with_name(
            f".crawlindo-part-{get_ident()}-{local_path.name}"
        )

    @classmethod
    def _write_bytes_atomically(cls, local_path: Path, content: bytes) -> None:
        part_path = cls._part_path(local_path)
        try:
            part_path.unlink(missing_ok=True)
            with part_path.open("wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(part_path, local_path)
        finally:
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _read_html_content(
        self, response: requests.Response, stop_event: Event
    ) -> tuple[bytes | None, str]:
        declared = self._declared_content_length(response)
        if declared is not None and declared > MAX_HTML_BYTES:
            return None, f"HTML response exceeds the {MAX_HTML_BYTES // (1024 * 1024)} MiB safety limit."

        content = bytearray()
        for chunk in response.iter_content(chunk_size=256 * 1024):
            if stop_event.is_set():
                return None, ""
            if not chunk:
                continue
            content.extend(chunk)
            if len(content) > MAX_HTML_BYTES:
                return None, f"HTML response exceeds the {MAX_HTML_BYTES // (1024 * 1024)} MiB safety limit."
        return bytes(content), ""

    def _fetch_one(self, url: str, stop_event: Event) -> FetchResult:
        if stop_event.is_set():
            return FetchResult(url, url)

        response: requests.Response | None = None
        final_url = url
        final_claimed = False
        try:
            response, early_result = self._open_same_site_response(url, stop_event)
            if early_result is not None:
                return early_result
            if response is None:
                return FetchResult(url, url, kind="error", error="No HTTP response was returned.")

            final_url = canonicalise_url(response.url)
            status = response.status_code
            if not self._same_site(final_url):
                return FetchResult(
                    url,
                    final_url,
                    status_code=status,
                    error=f"Blocked response outside the same-site boundary: {final_url}",
                )
            if status >= 400:
                return FetchResult(
                    url,
                    final_url,
                    kind="error",
                    status_code=status,
                    error=f"HTTP {status}",
                )
            if not self._claim_final_url(final_url):
                return FetchResult(
                    url,
                    final_url,
                    status_code=status,
                    error=f"Duplicate redirect target already handled: {final_url}",
                )
            final_claimed = True

            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            final_path = urlsplit(final_url).path.lower()
            category = self._classify_response(content_type, final_path)

            if category == "html":
                with self._html_slots:
                    content, read_error = self._read_html_content(response, stop_event)
                    if content is None:
                        if stop_event.is_set():
                            return FetchResult(url, final_url)
                        self._release_final_url(final_url)
                        final_claimed = False
                        return FetchResult(
                            url, final_url, kind="error", status_code=status, error=read_error or "Could not read HTML response."
                        )
                    links = tuple(self._extract_links(content, final_url))
                    if "html" not in self.download_types:
                        return FetchResult(
                            url,
                            final_url,
                            kind="traversed_html",
                            links=links,
                            status_code=status,
                        )
                    local_path, reserved = self._reserve_local_path(final_url, "html", content_type)
                    if not reserved:
                        return FetchResult(
                            url, final_url, links=links, status_code=status,
                            error=f"Duplicate local target already handled: {local_path}",
                        )
                    local_path.parent.mkdir(parents=True, exist_ok=True)
                    self._write_bytes_atomically(local_path, content)
                    return FetchResult(
                        url,
                        final_url,
                        kind="html",
                        local_path=str(local_path),
                        links=links,
                        bytes_written=len(content),
                        status_code=status,
                    )

            if category not in self.download_types:
                return FetchResult(url, final_url, status_code=status)

            declared = self._declared_content_length(response)
            if declared is not None and declared > MAX_DOWNLOAD_BYTES:
                self._release_final_url(final_url)
                final_claimed = False
                return FetchResult(
                    url,
                    final_url,
                    kind="error",
                    status_code=status,
                    error=f"Download exceeds the {MAX_DOWNLOAD_BYTES // (1024 * 1024 * 1024)} GiB safety limit.",
                )

            local_path, reserved = self._reserve_local_path(final_url, category, content_type)
            if not reserved:
                return FetchResult(
                    url, final_url, status_code=status,
                    error=f"Duplicate local target already handled: {local_path}",
                )
            local_path.parent.mkdir(parents=True, exist_ok=True)
            part_path = self._part_path(local_path)
            written = 0
            try:
                part_path.unlink(missing_ok=True)
                with part_path.open("wb") as handle:
                    for chunk in response.iter_content(chunk_size=256 * 1024):
                        if stop_event.is_set():
                            break
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > MAX_DOWNLOAD_BYTES:
                            self._release_final_url(final_url)
                            final_claimed = False
                            return FetchResult(
                                url,
                                final_url,
                                kind="error",
                                status_code=status,
                                error=f"Download exceeds the {MAX_DOWNLOAD_BYTES // (1024 * 1024 * 1024)} GiB safety limit.",
                            )
                        handle.write(chunk)
                    if stop_event.is_set():
                        return FetchResult(url, final_url)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(part_path, local_path)
            finally:
                try:
                    part_path.unlink(missing_ok=True)
                except OSError:
                    pass

            return FetchResult(
                url,
                final_url,
                kind=category,
                local_path=str(local_path),
                bytes_written=written,
                status_code=status,
            )
        except requests.RequestException as exc:
            if final_claimed:
                self._release_final_url(final_url)
            return FetchResult(url, final_url, kind="error", error=str(exc))
        except OSError as exc:
            if final_claimed:
                self._release_final_url(final_url)
            return FetchResult(url, final_url, kind="error", error=f"File error: {exc}")
        except (TypeError, ValueError, UnicodeError) as exc:
            if final_claimed:
                self._release_final_url(final_url)
            return FetchResult(url, final_url, kind="error", error=f"Invalid URL or response: {exc}")
        except Exception as exc:
            if final_claimed:
                self._release_final_url(final_url)
            return FetchResult(url, final_url, kind="error", error=f"Unexpected error: {exc}")
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

    def _extract_links(self, content: bytes, base_url: str) -> Iterable[str]:
        soup = BeautifulSoup(content, "html.parser", parse_only=SoupStrainer(_LINK_TAGS))
        effective_base = base_url
        base_tag = soup.find("base", href=True)
        if base_tag is not None:
            try:
                base_candidate = urljoin(base_url, str(base_tag.get("href") or "").strip())
                if base_candidate:
                    effective_base = base_candidate
            except (TypeError, ValueError, UnicodeError):
                effective_base = base_url

        seen: set[str] = set()
        yielded = 0
        for tag in soup.find_all(_LINK_TAGS):
            candidates: list[str] = []
            tag_name = str(getattr(tag, "name", "") or "").lower()
            if tag_name == "base":
                continue
            if tag_name in {"a", "area", "link"}:
                value = tag.get("href")
                if value:
                    candidates.append(str(value))
            elif tag_name == "object":
                value = tag.get("data")
                if value:
                    candidates.append(str(value))
            else:
                value = tag.get("src")
                if value:
                    candidates.append(str(value))

            # Responsive images/media can expose additional same-site resources.
            srcset = tag.get("srcset")
            if srcset:
                for entry in str(srcset).split(","):
                    candidate = entry.strip().split(None, 1)[0] if entry.strip() else ""
                    if candidate:
                        candidates.append(candidate)

            if tag_name == "video":
                poster = tag.get("poster")
                if poster:
                    candidates.append(str(poster))

            for raw in candidates:
                raw = raw.strip()
                if not raw or raw.startswith("#") or len(raw) > MAX_URL_LENGTH:
                    continue
                try:
                    parsed_raw = urlsplit(raw)
                    if parsed_raw.scheme.lower() in IGNORED_SCHEMES:
                        continue
                    absolute = canonicalise_url(urljoin(effective_base, raw))
                except (TypeError, ValueError, UnicodeError):
                    continue
                if len(absolute) > MAX_URL_LENGTH:
                    continue
                if not self._same_site(absolute) or not self._worth_visiting(absolute):
                    continue
                if absolute in seen:
                    continue
                seen.add(absolute)
                yield absolute
                yielded += 1
                if yielded >= MAX_LINKS_PER_PAGE:
                    return

    def _same_site(self, url: str) -> bool:
        parsed = urlsplit(url)
        return parsed.scheme in {"http", "https"} and (parsed.hostname or "").lower() in self.allowed_hosts

    def _worth_visiting(self, url: str) -> bool:
        suffix = Path(urlsplit(url).path).suffix.lower()
        if suffix in HTML_NAV_EXTENSIONS:
            return True
        category = category_for_suffix(suffix)
        if category is not None:
            return category in self.download_types
        return "other" in self.download_types

    @staticmethod
    def _classify_response(content_type: str, final_path: str) -> str:
        suffix = Path(final_path).suffix.lower()
        if content_type in HTML_MIME_TYPES or (
            not content_type and suffix in {".html", ".htm"}
        ):
            return "html"
        if content_type == "application/pdf" or suffix in PDF_EXTENSIONS:
            return "pdf"
        if content_type.startswith("image/") or suffix in IMAGE_EXTENSIONS:
            return "images"
        if content_type == "text/css" or suffix in STYLESHEET_EXTENSIONS:
            return "stylesheets"
        if content_type in {
            "application/javascript", "application/x-javascript", "text/javascript", "text/ecmascript", "application/ecmascript"
        } or suffix in JAVASCRIPT_EXTENSIONS:
            return "javascript"
        if (
            content_type.startswith("audio/")
            or content_type.startswith("video/")
            or suffix in MEDIA_EXTENSIONS
        ):
            return "media"
        if content_type in {
            "application/zip", "application/x-7z-compressed", "application/x-bzip2", "application/x-gzip",
            "application/gzip", "application/x-rar-compressed", "application/vnd.rar", "application/x-tar", "application/zstd",
        } or suffix in ARCHIVE_EXTENSIONS:
            return "archives"
        if (
            content_type.startswith("text/")
            or content_type in {"application/json", "application/ld+json", "application/xml", "application/rss+xml", "application/atom+xml"}
            or suffix in TEXT_DATA_EXTENSIONS
        ):
            return "text_data"
        return "other"

    def _reserve_local_path(
        self, url: str, kind: str, content_type: str = ""
    ) -> tuple[Path, bool]:
        candidate = local_path_for_url(self.output_dir, url, kind, content_type)
        with self._path_lock:
            owner = self._claimed_paths.get(candidate)
            if owner is None and not candidate.exists():
                self._claimed_paths[candidate] = url
                return candidate, True
            if owner == url:
                return candidate, False

            # Never intentionally overwrite a pre-existing file in a supplied
            # output directory. The GUI normally creates a fresh job directory,
            # but the engine is also usable independently.
            digest = sha256(url.encode("utf-8", "surrogatepass")).hexdigest()
            for width in (8, 12, 16, 24, 32, 64):
                alternate = candidate.with_name(
                    f"{candidate.stem}__{digest[:width]}{candidate.suffix}"
                )
                alternate_owner = self._claimed_paths.get(alternate)
                if alternate_owner is None and not alternate.exists():
                    self._claimed_paths[alternate] = url
                    return alternate, True
                if alternate_owner == url:
                    return alternate, False

            raise OSError(f"Could not allocate a unique output path for {url}")


def normalise_download_types(download_types: Iterable[str] | None) -> frozenset[str]:
    if download_types is None:
        return DEFAULT_DOWNLOAD_TYPES
    return frozenset(str(value) for value in download_types if str(value) in DOWNLOAD_TYPE_KEYS)


def category_for_suffix(suffix: str) -> str | None:
    lower = suffix.lower()
    if lower in PDF_EXTENSIONS:
        return "pdf"
    if lower in IMAGE_EXTENSIONS:
        return "images"
    if lower in STYLESHEET_EXTENSIONS:
        return "stylesheets"
    if lower in JAVASCRIPT_EXTENSIONS:
        return "javascript"
    if lower in TEXT_DATA_EXTENSIONS:
        return "text_data"
    if lower in MEDIA_EXTENSIONS:
        return "media"
    if lower in ARCHIVE_EXTENSIONS:
        return "archives"
    return None


def _log_prefix(kind: str) -> str:
    return {
        "html": "HTML",
        "pdf": "PDF",
        "images": "IMAGE",
        "stylesheets": "CSS",
        "javascript": "JS",
        "text_data": "DATA",
        "media": "MEDIA",
        "archives": "ARCHIVE",
        "other": "FILE",
    }.get(kind, "FILE")


def _is_ip_address(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return True


def _reject_unsafe_url_text(url: str) -> None:
    if any(ord(char) < 32 or ord(char) == 127 for char in url):
        raise ValueError("URL contains control characters.")


def normalise_start_url(url: str) -> str:
    text = url.strip()
    if not text:
        raise ValueError("Enter a target URL.")
    _reject_unsafe_url_text(text)
    if len(text) > MAX_URL_LENGTH:
        raise ValueError(f"Target URL is too long (maximum {MAX_URL_LENGTH:,} characters).")
    if "://" not in text:
        text = "https://" + text
    try:
        parsed = urlsplit(text)
    except ValueError as exc:
        raise ValueError(f"Enter a valid HTTP or HTTPS URL: {exc}") from exc
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Enter a valid HTTP or HTTPS URL.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing embedded credentials are not supported.")
    path = parsed.path or "/"
    return canonicalise_url(urlunsplit((parsed.scheme.lower(), parsed.netloc, path, parsed.query, "")))


def canonicalise_url(url: str) -> str:
    _reject_unsafe_url_text(url)
    if len(url) > MAX_URL_LENGTH:
        raise ValueError(f"URL exceeds the {MAX_URL_LENGTH:,}-character safety limit.")
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()
    if scheme not in {"http", "https"}:
        raise ValueError("URL must use HTTP or HTTPS.")
    if not hostname:
        raise ValueError("URL has no hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing embedded credentials are not supported.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"Invalid URL port: {exc}") from exc

    host_for_netloc = f"[{hostname}]" if ":" in hostname else hostname
    if port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        netloc = host_for_netloc
    else:
        netloc = f"{host_for_netloc}:{port}"

    # Preserve the query byte-for-byte. Sorting/removing parameters can alter
    # signed URLs and endpoints where duplicate-parameter order is meaningful.
    path = parsed.path or "/"
    canonical = urlunsplit((scheme, netloc, path, parsed.query, ""))
    if len(canonical) > MAX_URL_LENGTH:
        raise ValueError(f"URL exceeds the {MAX_URL_LENGTH:,}-character safety limit.")
    return canonical


def _safe_component(component: str) -> str:
    component = _INVALID_FILENAME.sub("_", component).strip().strip(".")
    if not component:
        return "_"
    stem = component.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        component = "_" + component
    if len(component) > 180:
        digest = sha256(component.encode("utf-8", "surrogatepass")).hexdigest()[:10]
        component = component[:160] + "__" + digest
    return component


def _default_extension(kind: str, content_type: str) -> str:
    explicit = {
        "pdf": ".pdf",
        "stylesheets": ".css",
        "javascript": ".js",
    }
    if kind in explicit:
        return explicit[kind]
    mime = content_type.split(";", 1)[0].strip().lower()
    if mime:
        guessed = mimetypes.guess_extension(mime, strict=False)
        if guessed:
            return guessed
    return {
        "html": ".html",
        "images": ".img",
        "text_data": ".txt",
        "media": ".media",
        "archives": ".archive",
        "other": ".bin",
    }.get(kind, ".bin")


def local_path_for_url(output_dir: Path, url: str, kind: str, content_type: str = "") -> Path:
    parsed = urlsplit(url)
    decoded_path = unquote(parsed.path or "/")
    raw_parts = [part for part in decoded_path.split("/") if part not in {"", ".", ".."}]
    parts = [_safe_component(part) for part in raw_parts]

    if kind == "html":
        if not parts or decoded_path.endswith("/"):
            parts.append("index.html")
        else:
            suffix = Path(parts[-1]).suffix.lower()
            if suffix not in {".html", ".htm"}:
                if suffix in HTML_NAV_EXTENSIONS - {""}:
                    parts[-1] = str(Path(parts[-1]).with_suffix(".html"))
                else:
                    parts[-1] += ".html"
    else:
        extension = _default_extension(kind, content_type)
        if not parts or decoded_path.endswith("/"):
            parts.append("download" + extension)
        elif not Path(parts[-1]).suffix:
            parts[-1] += extension
        elif kind == "pdf" and Path(parts[-1]).suffix.lower() != ".pdf":
            parts[-1] += ".pdf"

    if parsed.query:
        digest = sha256(parsed.query.encode("utf-8", "surrogatepass")).hexdigest()[:10]
        leaf = Path(parts[-1])
        parts[-1] = f"{leaf.stem}__q_{digest}{leaf.suffix}"

    target = output_dir.joinpath(*parts)
    output_resolved = output_dir.resolve()
    target_resolved = target.resolve()
    try:
        target_resolved.relative_to(output_resolved)
    except ValueError as exc:
        raise OSError(f"Refusing unsafe output path for {url}") from exc
    return target_resolved
