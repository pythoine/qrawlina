"""Cancellable local-file discovery, independent of Qt and the crawler."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from queue import Full, Queue
from threading import Event
import os
import stat

BATCH_SIZE = 128
QUEUE_BATCHES = 8


@dataclass(frozen=True, slots=True)
class FileRecord:
    parts: tuple[str, ...]
    path: str
    size: int | None
    mtime: float | None


@dataclass(frozen=True, slots=True)
class ScanResult:
    state: str
    files: int = 0
    errors: int = 0


def eligible_name(path: Path) -> bool:
    return (path.name not in {"crawlindo-errors.txt", "crawlindo-crawl-log.txt", "qrawlina-crawl-log.txt"}
            and not path.name.startswith(".crawlindo-part-"))


def file_record(path: Path, resolved_root: Path) -> tuple[FileRecord | None, bool]:
    """Return a contained record and whether a filesystem error was observed."""
    if not eligible_name(path):
        return None, False
    try:
        relative = path.resolve(strict=False).relative_to(resolved_root)
    except ValueError:  # outside selected root
        return None, False
    except (OSError, RuntimeError):  # inaccessible path or symlink loop
        return None, True
    if not relative.parts:
        return None, False
    try:
        info = path.stat()
        if stat.S_ISDIR(info.st_mode):  # includes directory symlinks
            return None, False
        return FileRecord(relative.parts, str(path), info.st_size, info.st_mtime), False
    except FileNotFoundError:  # deleted during enumeration or broken link
        return None, True
    except OSError:
        return FileRecord(relative.parts, str(path), None, None), True


def put_batch(queue: Queue, batch: tuple[FileRecord, ...], cancel: Event) -> bool:
    """Bound outstanding records; cancellation also interrupts queue backpressure."""
    while not cancel.is_set():
        try:
            queue.put(batch, timeout=0.05)
            return True
        except Full:
            continue
    return False


def scan(root: Path, cancel: Event, output: Queue, *, scope: tuple[str, ...] = ()) -> ScanResult:
    """Traverse without following directory symlinks; stream immutable batches."""
    if cancel.is_set():
        return ScanResult("cancelled")
    try:
        resolved = root.resolve(strict=True)
        if not stat.S_ISDIR(resolved.stat().st_mode):
            return ScanResult("missing")
    except (FileNotFoundError, NotADirectoryError):
        return ScanResult("missing")
    except (OSError, RuntimeError):
        return ScanResult("incomplete", errors=1)
    start = root
    if scope:
        if any(part in ("", ".", "..") or Path(part).name != part for part in scope):
            return ScanResult("incomplete", errors=1)
        try:
            for part in scope:
                start = start / part
                if start.is_symlink():
                    return ScanResult("incomplete", errors=1)
            if start.resolve(strict=True) != resolved.joinpath(*scope):
                return ScanResult("incomplete", errors=1)
            if not stat.S_ISDIR(start.stat().st_mode):
                return ScanResult("incomplete", errors=1)
        except (FileNotFoundError, NotADirectoryError):
            return ScanResult("missing")
        except (OSError, RuntimeError):
            return ScanResult("incomplete", errors=1)
    errors = count = 0
    batch: list[FileRecord] = []
    # Stack contains open directory iterators, not an unbounded list of paths.
    stack = []
    try:
        try:
            stack.append(os.scandir(start))
        except OSError:
            return ScanResult("incomplete", errors=1)
        while stack and not cancel.is_set():
            try:
                entry = next(stack[-1])
            except StopIteration:
                stack.pop().close()
                continue
            except OSError:
                errors += 1
                stack.pop().close()
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    # Recheck symlinks before descending (not a security sandbox).
                    if not entry.is_symlink():
                        stack.append(os.scandir(entry.path))
                    continue
            except OSError:
                errors += 1
                continue
            record, failed = file_record(Path(entry.path), resolved)
            errors += int(failed)
            if record is not None and record.parts[:len(scope)] == scope:
                batch.append(record)
                count += 1
            if len(batch) >= BATCH_SIZE:
                if not put_batch(output, tuple(batch), cancel):
                    return ScanResult("cancelled", count, errors)
                batch.clear()
        if cancel.is_set():
            return ScanResult("cancelled", count, errors)
        if batch and not put_batch(output, tuple(batch), cancel):
            return ScanResult("cancelled", count, errors)
        return ScanResult("incomplete" if errors else "complete", count, errors)
    finally:
        for iterator in reversed(stack):
            iterator.close()


def inspect_paths(root: Path, paths: tuple[Path, ...], cancel: Event, output: Queue) -> ScanResult:
    """Inspect only notified files; never enumerate a directory."""
    try:
        resolved = root.resolve(strict=True)
    except (OSError, RuntimeError):
        return ScanResult("incomplete", errors=1)
    count = errors = 0
    batch = []
    for path in paths:
        if cancel.is_set():
            return ScanResult("cancelled", count, errors)
        record, failed = file_record(path, resolved)
        errors += int(failed)
        if record is not None:
            batch.append(record)
            count += 1
        if len(batch) >= BATCH_SIZE:
            if not put_batch(output, tuple(batch), cancel):
                return ScanResult("cancelled", count, errors)
            batch.clear()
    if batch and not put_batch(output, tuple(batch), cancel):
        return ScanResult("cancelled", count, errors)
    return ScanResult("incomplete" if errors else "complete", count, errors)


MAX_PENDING_FILES = 1024
MAX_PENDING_SCOPES = 64


class PendingRequests:
    """GUI-owned, bounded and coalesced requests for a single lexical root."""
    def __init__(self):
        self.files: dict[Path, None] = {}
        self.scopes: dict[tuple[str, ...], None] = {}

    def clear(self):
        self.files.clear()
        self.scopes.clear()

    def add_scope(self, scope):
        if () in self.scopes:
            return
        if not scope or len(self.scopes) >= MAX_PENDING_SCOPES and scope not in self.scopes:
            self.scopes.clear()
            self.scopes[()] = None
        else:
            self.scopes[scope] = None

    def add_file(self, path, scope):
        if path in self.files:
            return
        if len(self.files) >= MAX_PENDING_FILES:
            self.add_scope(scope)
        else:
            self.files[path] = None

    def take_files(self):
        paths = tuple(list(self.files)[:BATCH_SIZE])
        for path in paths:
            del self.files[path]
        return paths

    def take_scope(self):
        scope = next(iter(self.scopes))
        del self.scopes[scope]
        return scope


class Freshness:
    """Request ordering for records and authoritative absence, including tombstones."""
    def __init__(self):
        self.sequence = 0
        self.keys = {}
        self.scopes = {}

    def next(self):
        self.sequence += 1
        return self.sequence

    def allows(self, key, sequence):
        return sequence >= max(self.keys.get(key, 0), *(self.scopes.get(key[:n], 0) for n in range(len(key)+1)))

    def commit(self, key, sequence):
        self.keys[key] = sequence

    def complete(self, scope, sequence):
        self.scopes[scope] = max(sequence, self.scopes.get(scope, 0))

    def reset_history(self):
        # Only when no older requests can still return results.
        self.keys.clear()
        self.scopes.clear()
