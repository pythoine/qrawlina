#!/usr/bin/env python3
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
import os
import sys

sys.dont_write_bytecode = True

PROGRAM_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROGRAM_DIR.parent))
from qrawlina.crawler_engine import (  # noqa: E402
    MAX_HTML_BYTES,
    SiteCrawler,
    canonicalise_url,
    local_path_for_url,
)

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


class ExternalHandler(BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        type(self).hits += 1
        body = b"external target should never be requested"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        pass


class Handler(BaseHTTPRequestHandler):
    external_url = ""
    auth_headers: list[str | None] = []
    retry_after_hits = 0

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            body = b'''<html><head>
            <link rel="stylesheet" href="/assets/site.css">
            <script src="/assets/app.js"></script>
            </head><body>
            <a href="/page.htm">page</a>
            <a href="/about">about</a>
            <a href="/docs/guide.html">guide</a>
            <a href="/base-page.html">base</a>
            <a href="/files/manual.pdf">pdf</a>
            <a href="/files/data.json">data</a>
            <a href="/files/archive.zip">archive</a>
            <a href="/redirect-external">external redirect</a>
            <a href="http://127.0.0.1:bad/oops">malformed link</a>
            <a href="/missing.html">missing</a>
            <img src="/image.png">
            </body></html>'''
            self._send(200, "text/html; charset=utf-8", body)
        elif path == "/page.htm":
            self._send(200, "text/html", b"<html><body>page</body></html>")
        elif path == "/about":
            self._send(200, "text/html", b"<html><body>about</body></html>")
        elif path == "/docs/guide.html":
            self._send(200, "text/html", b"<html><body>guide</body></html>")
        elif path == "/base-page.html":
            self._send(
                200,
                "text/html",
                b'<html><head><base href="/nested/"></head><body><a href="deep.html">deep</a></body></html>',
            )
        elif path == "/nested/deep.html":
            self._send(200, "text/html", b"<html><body>deep</body></html>")
        elif path == "/redirect-external":
            self.send_response(302)
            self.send_header("Location", self.external_url)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/files/manual.pdf":
            self._send(200, "application/pdf", PDF)
        elif path == "/retry-after":
            type(self).retry_after_hits += 1
            self.send_response(503)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Retry-After", "3600")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/auth-check":
            type(self).auth_headers.append(self.headers.get("Authorization"))
            self._send(200, "text/html", b"<html><body>auth check</body></html>")
        elif path == "/broken.pdf":
            # Deliberately advertise more bytes than are sent. Requests should
            # raise while streaming and Crawlindo must remove its temporary file.
            body = b"%PDF-partial"
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            self.close_connection = True
        elif path == "/oversize.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(MAX_HTML_BYTES + 1))
            self.end_headers()
        elif path == "/image.png":
            self._send(200, "image/png", b"not-a-real-png")
        elif path == "/assets/site.css":
            self._send(200, "text/css", b"body { color: black; }")
        elif path == "/assets/app.js":
            self._send(200, "application/javascript", b"console.log('crawlindo');")
        elif path == "/files/data.json":
            self._send(200, "application/json", b'{"ok": true}')
        elif path == "/files/archive.zip":
            self._send(200, "application/zip", b"PK\x03\x04dummy")
        else:
            self._send(404, "text/plain", b"not found")

    def _send(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        pass


def main() -> int:
    external_server = ThreadingHTTPServer(("127.0.0.1", 0), ExternalHandler)
    external_thread = Thread(target=external_server.serve_forever, daemon=True)
    external_thread.start()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Handler.external_url = f"http://localhost:{external_server.server_address[1]}/trap"
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        start_url = f"http://127.0.0.1:{port}/"

        # Default policy remains HTML/HTM + PDF. The test also proves that a
        # malicious cross-host redirect is rejected before the external request.
        ExternalHandler.hits = 0
        with TemporaryDirectory() as tmp:
            crawler = SiteCrawler(start_url, tmp, max_workers=4)
            summary = crawler.crawl()
            root = Path(tmp)
            assert summary.html_files == 6, summary
            assert summary.pdf_files == 1, summary
            assert summary.downloaded_files == 7, summary
            assert summary.errors == 1, summary
            assert summary.ignored >= 1, summary
            assert (root / "index.html").is_file()
            assert (root / "page.htm").is_file()
            assert (root / "about.html").is_file()
            assert (root / "docs" / "guide.html").is_file()
            assert (root / "base-page.html").is_file()
            assert (root / "nested" / "deep.html").is_file()
            assert (root / "files" / "manual.pdf").read_bytes().startswith(b"%PDF")
            assert not (root / "image.png").exists()
            assert not (root / "assets" / "site.css").exists()
            assert not (root / "assets" / "app.js").exists()
            assert not (root / "files" / "data.json").exists()
            assert not (root / "files" / "archive.zip").exists()
            report = root / "crawlindo-errors.txt"
            assert report.is_file(), summary
            report_text = report.read_text(encoding="utf-8")
            assert "/missing.html" in report_text, report_text
            assert "HTTP 404" in report_text, report_text
            assert summary.error_report == str(report), summary
            assert not list(root.rglob(".crawlindo-part-*"))
        assert ExternalHandler.hits == 0, "external redirect target was requested"

        # HTML can be traversal-only while selected non-HTML resources are saved.
        ExternalHandler.hits = 0
        with TemporaryDirectory() as tmp:
            selected = {"pdf", "images", "stylesheets", "javascript", "text_data", "archives"}
            crawler = SiteCrawler(start_url, tmp, max_workers=4, download_types=selected)
            summary = crawler.crawl()
            root = Path(tmp)
            assert summary.html_files == 0, summary
            assert summary.pdf_files == 1, summary
            assert summary.downloaded_files == 6, summary
            assert summary.type_counts == {
                "pdf": 1,
                "images": 1,
                "stylesheets": 1,
                "javascript": 1,
                "text_data": 1,
                "archives": 1,
            }, summary
            assert not (root / "index.html").exists()
            assert not (root / "page.htm").exists()
            assert not (root / "base-page.html").exists()
            assert not (root / "nested" / "deep.html").exists()
            assert (root / "files" / "manual.pdf").is_file()
            assert (root / "image.png").is_file()
            assert (root / "assets" / "site.css").is_file()
            assert (root / "assets" / "app.js").is_file()
            assert (root / "files" / "data.json").is_file()
            assert (root / "files" / "archive.zip").is_file()
        assert ExternalHandler.hits == 0, "external redirect target was requested"

        # Requests normally consults ~/.netrc. Crawlindo must not silently send
        # credentials merely because a matching machine entry exists.
        with TemporaryDirectory() as tmp, TemporaryDirectory() as home:
            netrc_path = Path(home) / "netrc"
            netrc_path.write_text("machine 127.0.0.1 login injected password secret\n", encoding="utf-8")
            if os.name != "nt":
                netrc_path.chmod(0o600)
            previous_netrc = os.environ.get("NETRC")
            os.environ["NETRC"] = str(netrc_path)
            Handler.auth_headers.clear()
            try:
                auth_url = f"http://127.0.0.1:{port}/auth-check"
                summary = SiteCrawler(auth_url, tmp, max_workers=1).crawl()
                assert summary.errors == 0, summary
            finally:
                if previous_netrc is None:
                    os.environ.pop("NETRC", None)
                else:
                    os.environ["NETRC"] = previous_netrc
            assert Handler.auth_headers == [None], Handler.auth_headers

        # Retry-After must not be able to freeze a worker for an attacker-chosen
        # duration. Transient 5xx retries use Crawlindo's short local backoff.
        with TemporaryDirectory() as tmp:
            Handler.retry_after_hits = 0
            retry_url = f"http://127.0.0.1:{port}/retry-after"
            started = monotonic()
            summary = SiteCrawler(retry_url, tmp, max_workers=1).crawl()
            elapsed = monotonic() - started
            assert summary.errors == 1, summary
            assert Handler.retry_after_hits == 3, Handler.retry_after_hits
            assert elapsed < 10.0, elapsed

        # A short/incomplete streamed response must never leave a final or part file.
        with TemporaryDirectory() as tmp:
            broken = f"http://127.0.0.1:{port}/broken.pdf"
            summary = SiteCrawler(broken, tmp, max_workers=1).crawl()
            root = Path(tmp)
            assert summary.errors == 1, summary
            assert summary.downloaded_files == 0, summary
            assert not (root / "broken.pdf").exists()
            assert not list(root.rglob(".crawlindo-part-*"))

        # Supplying an existing output directory must not overwrite unrelated
        # pre-existing files; a deterministic collision suffix is used instead.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / "files" / "manual.pdf"
            existing.parent.mkdir(parents=True)
            existing.write_bytes(b"keep-existing")
            pdf_url = f"http://127.0.0.1:{port}/files/manual.pdf"
            summary = SiteCrawler(pdf_url, tmp, max_workers=1).crawl()
            assert summary.downloaded_files == 1, summary
            assert existing.read_bytes() == b"keep-existing"
            alternatives = list(existing.parent.glob("manual__*.pdf"))
            assert len(alternatives) == 1, alternatives
            assert alternatives[0].read_bytes().startswith(b"%PDF")

        # Declared oversized HTML is rejected before its body is loaded into memory.
        with TemporaryDirectory() as tmp:
            oversized = f"http://127.0.0.1:{port}/oversize.html"
            summary = SiteCrawler(oversized, tmp, max_workers=1).crawl()
            assert summary.errors == 1, summary
            assert summary.downloaded_files == 0, summary
            report_text = (Path(tmp) / "crawlindo-errors.txt").read_text(encoding="utf-8")
            assert "safety limit" in report_text.lower(), report_text

        # Discovery is bounded independently of the worker count.
        with TemporaryDirectory() as tmp:
            summary = SiteCrawler(start_url, tmp, max_workers=2, max_urls=2).crawl()
            assert summary.limit_reached is True, summary
            assert summary.visited <= 2, summary

        # URL/path correctness regressions found during the 0.1.1 audit.
        assert canonicalise_url("http://[::1]:8080/a") == "http://[::1]:8080/a"
        assert (
            canonicalise_url("https://EXAMPLE.com:443/path?b=2&utm_source=x&a=1&b=1#fragment")
            == "https://example.com/path?b=2&utm_source=x&a=1&b=1"
        )
        try:
            canonicalise_url("http://example.com:bad/")
        except ValueError:
            pass
        else:
            raise AssertionError("malformed port was accepted")
        for unsafe in ("http://user:secret@example.com/", "http://example.com/\nInjected"):
            try:
                canonicalise_url(unsafe)
            except ValueError:
                pass
            else:
                raise AssertionError(f"unsafe URL was accepted: {unsafe!r}")
        with TemporaryDirectory() as tmp:
            reserved = local_path_for_url(Path(tmp), "http://example.com/CON.txt", "text_data", "text/plain")
            assert reserved.name.startswith("_CON"), reserved

        print("Crawler engine QA: PASS")
        return 0
    finally:
        server.shutdown()
        server.server_close()
        external_server.shutdown()
        external_server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
