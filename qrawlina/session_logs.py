"""Private, disk-backed session logs. Owned exclusively by the GUI thread."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import stat
from typing import Callable, BinaryIO

CHUNK_SIZE = 256 * 1024


class HistoryUnavailable(OSError):
    """The full retained history cannot be guaranteed."""


def is_error_record(text: str) -> bool:
    return text.startswith(("ERROR:", "Fatal error:"))


def _write_all(stream: BinaryIO, data: bytes) -> None:
    if stream.write(data) != len(data):
        raise OSError("Short log write")


def _atomic_export(path: Path, writer: Callable[[BinaryIO], None]) -> None:
    # Stage beside the destination; a failed read/write must not destroy an
    # existing export. Resolve symlinks as the former direct write did.
    try:
        path = path.expanduser().resolve()
    except RuntimeError as exc:
        raise OSError("Invalid export destination") from exc
    existing_mode = None
    try:
        info = path.stat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(info.st_mode):
            raise OSError("Export destination is not a regular file")
        # Preserve existing write permission checks and ordinary file mode.
        os.close(os.open(path, os.O_WRONLY))
        existing_mode = stat.S_IMODE(info.st_mode) & 0o777
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, prefix=".crawlindo-log-", delete=False) as out:
            temporary = Path(out.name)
            writer(out)
            out.flush()
        if existing_mode is not None:
            temporary.chmod(existing_mode)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class LogHistory:
    def __init__(self) -> None:
        self.stream: BinaryIO | None = None
        self.complete = True
        self.readable = True
        self.size = 0
        self.count = 0
        try:
            self.stream = tempfile.TemporaryFile(mode="w+b", buffering=0)
        except OSError:
            self.complete = self.readable = False

    def append(self, text: str) -> None:
        self.count += 1
        if not self.complete or self.stream is None:
            return
        try:
            data = (text + "\n").encode("utf-8")
            self.stream.seek(self.size)
            _write_all(self.stream, data)
            self.size += len(data)
        except (OSError, ValueError, UnicodeError):
            # Keep the committed prefix; never include an unfinished record.
            self.complete = False

    def _copy_prefix(self, out: BinaryIO) -> None:
        stream = self.stream
        if stream is None or not self.readable:
            raise HistoryUnavailable("Session storage is unavailable.")
        remaining = self.size
        try:
            stream.seek(0)
        except (OSError, ValueError) as exc:
            self.complete = self.readable = False
            raise HistoryUnavailable("Session storage cannot be read.") from exc
        while remaining:
            try:
                data = stream.read(min(CHUNK_SIZE, remaining))
                if not data:
                    raise OSError("Unexpected end of session storage")
            except (OSError, ValueError) as exc:
                self.complete = self.readable = False
                raise HistoryUnavailable("Session storage cannot be read.") from exc
            _write_all(out, data)
            remaining -= len(data)
        # Each append seeks to the committed end, even after export failure.

    def export(self, path: Path, recent: str | None = None) -> None:
        """Export synchronously, without pumping the GUI event loop.

        recent=None requires full history. A supplied recent view explicitly
        authorises a labelled partial export, potentially with overlap.
        """
        if recent is None and not self.complete:
            raise HistoryUnavailable("Complete session history is unavailable.")

        def write(out: BinaryIO) -> None:
            if recent is None:
                self._copy_prefix(out)
                return
            _write_all(out, b"[PARTIAL LOG: complete session history unavailable]\n")
            if self.readable and self.size:
                _write_all(out, b"[Retained storage prefix]\n")
                self._copy_prefix(out)
                _write_all(out, b"\n[Recent visible records; may overlap retained prefix]\n")
            else:
                _write_all(out, b"[Recent visible records only]\n")
            _write_all(out, recent.encode("utf-8"))
            if recent and not recent.endswith("\n"):
                _write_all(out, b"\n")

        _atomic_export(path, write)

    def close(self) -> None:
        stream, self.stream = self.stream, None
        self.complete = self.readable = False
        if stream is not None:
            try:
                stream.close()
            except (OSError, ValueError):
                pass


class SessionLogs:
    def __init__(self) -> None:
        self.activity = LogHistory()
        self.errors = LogHistory()

    def append(self, text: str) -> None:
        self.activity.append(text)
        if is_error_record(text):
            self.errors.append(text)

    def reset(self) -> None:
        self.close()
        self.activity = LogHistory()
        self.errors = LogHistory()

    def close(self) -> None:
        self.activity.close()
        self.errors.close()
